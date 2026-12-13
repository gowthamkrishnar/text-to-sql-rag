"""
Small-cell suppression: no result row may describe fewer than k different patients (k = 10 for researchers).

Why: "average HbA1c of patients born in 1929 in town X" is an aggregate, but if only one such patient exists it is that
person's lab result. Removing names does not help; the size of the group is what matters.

How it works (deterministic code on the parsed SQL, the model is never asked):
  1. guard_query() checks that the query has a shape whose group sizes can be counted. Anything else is refused
     ("fail closed"): a refused harmless query is an annoyance, an answered harmful one is a leak.
  2. It then adds hidden columns to the query, for every result row:
        how many different patients the whole row is built from, and
        how many different patients each single COUNT / SUM / AVG is built from.
     The second one matters because AVG(CASE WHEN <one person> THEN hba1c END) sits in a row about everybody.
  3. suppress() reads those columns after execution, hides every row where any count is below k, and drops them.

A patient is identified by the dataset's patient_keys (app/clinical/datasets.py), for example observations.patient.
What this does NOT stop: subtracting two large allowed answers ("all patients" minus "all except town X"). That needs a
query budget or differential privacy; see docs/PHI_POLICY.md, "What is not covered".
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Dict, FrozenSet, List, Optional, Sequence, Set, Tuple

from sqlglot import exp
from sqlglot.errors import OptimizeError, ParseError
from sqlglot.optimizer.qualify import qualify
from sqlglot.optimizer.scope import Scope, build_scope, traverse_scope

from app.security.permissions import schema_mapping
from app.security.sql_ast import DIALECT, parse

PREFIX = "k_guard_"
SUPPRESSED = "suppressed (n < {k})"

Column = Tuple[str, str]                      # (table, column)


class CannotGuard(Exception):
    """The group size cannot be established for this query: refuse it."""


@dataclass
class PatientLinks:
    """Which columns identify a patient directly (keys) or imply one (an encounter belongs to one patient)."""
    keys: Dict[str, str]
    same_patient: Sequence[FrozenSet[Column]] = ()
    dates: FrozenSet[Column] = frozenset()             # date / timestamp columns, filled in by guard_query

    def is_key(self, c: Optional[Column]) -> bool:
        return c is not None and self.keys.get(c[0]) == c[1]

    def group_of(self, c: Optional[Column]) -> Optional[int]:
        """Number of the ID family: 0 = patient keys, 1.. = encounter ids, claim ids ... None = an ordinary column."""
        if c is None:
            return None
        if self.is_key(c):
            return 0
        for i, group in enumerate(self.same_patient, 1):
            if c in group:
                return i
        return None


@dataclass
class Guard:
    sql: str                                  # the query with the hidden count columns added
    hidden: List[str] = field(default_factory=list)   # empty = the query reads no patient data


def guard_query(sql: str, schema: Dict[str, Dict], links: PatientLinks, dialect: str = DIALECT) -> Guard:
    """Add the hidden patient counts, or raise CannotGuard with a reason the user can understand."""
    try:
        tree = parse(sql, dialect)
        _name_outputs(tree)
        tree = qualify(tree, schema=schema_mapping(schema), dialect=dialect, quote_identifiers=False)
    except (ParseError, OptimizeError, ValueError) as exc:
        raise CannotGuard(f"the query could not be analysed ({str(exc)[:120]})") from exc

    known = {t.lower() for t in schema}
    for t in tree.find_all(exp.Table):
        if t.name.lower() in known and t.name.lower() not in links.keys and _looks_patient_linked(schema, t.name):
            raise CannotGuard(f"table {t.name} has no known patient column")
    links = PatientLinks(links.keys, links.same_patient, frozenset(
        (t.lower(), c.split(" ", 1)[0].lower()) for t, info in schema.items() for c in info.get("detailed_columns") or []
        if re.search(r" (DATE|TIMESTAMP)", c)))
    if not any(t.name.lower() in links.keys for t in tree.find_all(exp.Table)):
        return Guard(sql, [])                 # dictionaries, payers, organisations: nobody to protect

    root = build_scope(tree)
    if root is None or not isinstance(root.expression, exp.Select):
        raise CannotGuard("only a single SELECT can be checked")
    if any(True for _ in tree.find_all(exp.Union, exp.Intersect, exp.Except, exp.Lateral)):
        raise CannotGuard("set operations and LATERAL joins cannot be checked")
    select = root.expression
    if select.args.get("distinct"):
        raise CannotGuard("SELECT DISTINCT cannot be combined with group checks; use GROUP BY")
    if select.find(exp.Window) and any(w.find_ancestor(exp.Select) is select for w in select.find_all(exp.Window)):
        raise CannotGuard("window functions return one value per row")

    for scope in traverse_scope(tree):
        _check_ids(scope, links, top=scope.expression is select)
        _check_subqueries(scope, links)

    keys = _scope_keys(root, links)
    if not keys:
        raise CannotGuard("the patients behind the result cannot be identified")
    person = keys[0].copy() if len(keys) == 1 else exp.Coalesce(this=keys[0].copy(), expressions=[k.copy() for k in keys[1:]])

    group = select.args.get("group")
    if group is not None:
        if any(group.args.get(a) for a in ("grouping_sets", "cube", "rollup")):
            raise CannotGuard("GROUPING SETS / ROLLUP cannot be checked")
        for g in group.expressions:
            if g.find(exp.Query):
                raise CannotGuard("a sub-query in GROUP BY cannot be checked")

    # One count for the row, and one for every aggregate in SELECT, HAVING and ORDER BY
    conditions: List[Optional[exp.Expression]] = [None]
    seen: Set[str] = set()
    places = list(select.expressions) + [select.args.get("having"), select.args.get("order")]
    for place in filter(None, places):
        for agg in place.find_all(exp.AggFunc):
            if agg.find_ancestor(exp.Select) is not select:
                continue
            wrapper = agg.parent if isinstance(agg.parent, exp.Filter) else agg
            if wrapper.sql() in seen:
                continue
            seen.add(wrapper.sql())
            conditions.append(_contributes(agg, wrapper, root, links))

    hidden = []
    for i, cond in enumerate(c for j, c in enumerate(conditions) if j == 0 or c is not None):
        inner = person.copy() if cond is None else exp.Case(ifs=[exp.If(this=cond, true=person.copy())])
        name = f"{PREFIX}{i}"
        select.append("expressions", exp.alias_(exp.Count(this=exp.Distinct(expressions=[inner])), name))
        hidden.append(name)
    return Guard(tree.sql(dialect=dialect), hidden)


def suppress(columns: List[str], rows: List[Dict[str, Any]], hidden: Sequence[str], k: int
             ) -> Tuple[List[str], List[Dict[str, Any]], bool]:
    """
    (visible columns, visible rows, was anything suppressed). Rows below k become ONE placeholder row at the end, so the
    number of small groups stays hidden. No row at all gives the same placeholder: "nobody matches" and "1 to 9
    people match" must look the same, or the empty answer itself would tell who is not in the data.
    """
    if not hidden:
        return columns, rows, False
    visible = [c for c in columns if c not in hidden]
    if any(h not in columns for h in hidden):
        return visible, [{c: SUPPRESSED.format(k=k) for c in visible}], True      # counts missing: hide everything
    safe = []
    for row in rows:
        counts = [row.get(h) for h in hidden]
        if all(isinstance(n, (int, float)) and not isinstance(n, bool) and n >= k for n in counts):
            safe.append({c: row.get(c) for c in visible})
    something_hidden = len(safe) < len(rows) or not rows
    if something_hidden:
        safe.append({c: SUPPRESSED.format(k=k) for c in visible})
    return visible, safe, something_hidden


# --------------------------------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------------------------------
def _looks_patient_linked(schema: Dict[str, Dict], table: str) -> bool:
    cols = {c.lower() for c in (schema.get(table.lower()) or {}).get("columns") or []}
    return bool(cols & {"patient", "patientid", "subject_id", "hadm_id", "patient_id"})


def _name_outputs(tree: exp.Expression) -> None:
    """COUNT(*) without an alias would come back as _col_0; give it the name PostgreSQL would use."""
    if not isinstance(tree, exp.Select):
        return
    used = {p.alias_or_name.lower() for p in tree.expressions if p.alias_or_name}
    for i, p in enumerate(list(tree.expressions)):
        if p.alias_or_name.lower().startswith(PREFIX):
            raise ValueError("reserved column name")
        if isinstance(p, (exp.Alias, exp.Column, exp.Star)):
            continue
        inner = p.this if isinstance(p, exp.Filter) else p
        base = inner.key if isinstance(inner, exp.AggFunc) else "value"
        name, n = base, 2
        while name in used:
            name, n = f"{base}_{n}", n + 1
        used.add(name)
        tree.expressions[i].replace(exp.alias_(p.copy(), name))


def _base(col: exp.Expression, scope: Scope, depth: int = 0) -> Optional[Column]:
    """The real (table, column) a plain column stands for, followed through CTEs and derived tables; None if computed."""
    if not isinstance(col, exp.Column) or depth > 20:
        return None
    source = scope.sources.get(col.table)
    outer = scope
    while source is None and outer.parent is not None:      # a column of the surrounding query (correlated sub-query)
        outer = outer.parent
        source = outer.sources.get(col.table)
    if isinstance(source, exp.Table):
        return source.name.lower(), col.name.lower()
    if isinstance(source, Scope) and isinstance(source.expression, exp.Select):
        for p in source.expression.expressions:
            if p.alias_or_name.lower() == col.name.lower():
                return _base(p.this if isinstance(p, exp.Alias) else p, source, depth + 1)
    return None


def _conjuncts(e: Optional[exp.Expression]) -> List[exp.Expression]:
    if e is None:
        return []
    e = e.unnest()
    return _conjuncts(e.left) + _conjuncts(e.right) if isinstance(e, exp.And) else [e]


def _scope_keys(scope: Scope, links: PatientLinks) -> List[exp.Column]:
    """
    One patient-key column per patient-linked source in this FROM clause. All of them must be joined on the patient (or on an
    encounter / claim / stay, which implies the patient), so that one row is always about one patient.
    """
    select = scope.expression
    keys: Dict[str, exp.Column] = {}
    for alias, (_, source) in scope.selected_sources.items():
        if isinstance(source, exp.Table):
            key = links.keys.get(source.name.lower())
            if key:
                keys[alias] = exp.column(key, table=alias)
        elif isinstance(source, Scope):
            name = _derived_key(source, links)
            if name:
                keys[alias] = exp.column(name, table=alias)
        else:
            raise CannotGuard("an unknown table source cannot be checked")
    if len(keys) > 1:
        parent = {a: a for a in keys}

        def find(a: str) -> str:
            while parent[a] != a:
                a = parent[a]
            return a

        tests = _conjuncts(select.args["where"].this) if select.args.get("where") else []
        for join in select.args.get("joins") or []:
            tests += _conjuncts(join.args.get("on"))
        for t in tests:
            if isinstance(t, exp.EQ) and isinstance(t.left, exp.Column) and isinstance(t.right, exp.Column):
                a, b = t.left.table, t.right.table
                ga, gb = (links.group_of(_base(c, scope)) for c in (t.left, t.right))
                if a in keys and b in keys and ga is not None and ga == gb:
                    parent[find(a)] = find(b)
        if len({find(a) for a in keys}) > 1:
            raise CannotGuard("patient tables must be joined on the patient")
    return list(keys.values())


def _derived_key(scope: Scope, links: PatientLinks) -> Optional[str]:
    """
    For a sub-query or CTE in FROM: the output column holding the patient key. None if it reads no patient data at all.
    It must keep one patient per row: grouped by patient if it aggregates, no LIMIT, windows partitioned by patient.
    """
    select = scope.expression
    if not any(t.name.lower() in links.keys for t in select.find_all(exp.Table)) and not any(
            isinstance(s, Scope) and _derived_key(s, links) for _, s in scope.selected_sources.values()):
        return None
    if not isinstance(select, exp.Select):
        raise CannotGuard("only plain SELECT sub-queries can be checked")
    if select.args.get("limit") or select.args.get("offset"):
        raise CannotGuard("LIMIT inside a sub-query picks single patients")
    if not _scope_keys(scope, links):
        raise CannotGuard("a sub-query hides which patients it reads")

    def is_key(e: exp.Expression) -> bool:
        return links.is_key(_base(e, scope))

    group = select.args.get("group")
    own = [a for a in select.find_all(exp.AggFunc) if a.find_ancestor(exp.Select) is select
           and not isinstance(a.parent, exp.Window)]
    if group is not None or own:
        if group is None or not any(is_key(g) for g in group.expressions):
            raise CannotGuard("a sub-query that aggregates must be grouped by patient")
    for w in select.find_all(exp.Window):
        if w.find_ancestor(exp.Select) is select and not any(is_key(p) for p in w.args.get("partition_by") or []):
            raise CannotGuard("a window function must be partitioned by patient")
    for p in select.expressions:
        if p.find(exp.Query):
            raise CannotGuard("a sub-query in a SELECT list cannot be checked")
        _check_nested_case(p)
    for p in select.expressions:
        if is_key(p.this if isinstance(p, exp.Alias) else p):
            return p.alias_or_name
    raise CannotGuard("a sub-query must also return the patient column")


def _check_nested_case(projection: exp.Expression) -> None:
    """
    A sub-query may compute a per-patient flag (CASE ... THEN 1 ELSE 0) or a label (age band). Other numbers, or arithmetic
    around the CASE, could mark one patient inside a large sum without being visible to the non-zero test in _contributes.
    """
    for case in projection.find_all(exp.Case, exp.If):
        if isinstance(case, exp.If) and isinstance(case.parent, exp.Case):
            continue
        if case.find_ancestor(exp.Add, exp.Sub, exp.Mul, exp.Div):
            raise CannotGuard("arithmetic around CASE in a sub-query cannot be checked")
        default = case.args.get("default") if isinstance(case, exp.Case) else case.args.get("false")
        results = [i.args["true"] for i in case.args.get("ifs") or []] if isinstance(case, exp.Case) else [case.args["true"]]
        for value in results + [default]:
            literal = value is None or isinstance(value, (exp.Null, exp.Boolean)) or (
                isinstance(value, exp.Literal) and (value.is_string or value.name in ("0", "1", "0.0", "1.0")))
            if not literal and (value is default or not isinstance(value, exp.Column)):
                raise CannotGuard("CASE in a sub-query may only return 0, 1, NULL, a text label or a column")


def _check_ids(scope: Scope, links: PatientLinks, top: bool) -> None:
    """Patient, encounter and claim ids may join, be counted or be grouped inside a sub-query; never compared with a value."""
    for col in scope.columns:
        if links.group_of(_base(col, scope)) is None:
            continue
        node: exp.Expression = col
        while isinstance(node.parent, (exp.Paren, exp.Cast)):
            node = node.parent
        parent = node.parent
        if isinstance(parent, exp.EQ):
            other = parent.right if parent.left is node else parent.left
            if isinstance(other, exp.Column):
                continue
        elif isinstance(parent, exp.In) and parent.this is node and parent.args.get("query") is not None:
            continue
        elif isinstance(parent, (exp.Distinct, exp.Count)):
            continue
        elif isinstance(parent, exp.If) and parent.args.get("true") is node and node.find_ancestor(exp.Count):
            continue
        elif isinstance(parent, exp.Is):
            continue
        elif not top and isinstance(parent, (exp.Select, exp.Alias, exp.Group, exp.Window, exp.Ordered)):
            continue
        raise CannotGuard(f"{col.name} identifies single patients; it may only be used to join or to count patients")


def _check_subqueries(scope: Scope, links: PatientLinks) -> None:
    """
    Sub-queries in WHERE / HAVING / JOIN conditions. Allowed: look-ups in tables without patient data, and
    'patient IN (SELECT patient ...)' / 'EXISTS (... WHERE x.patient = outer.patient)'. Anything else could turn a fact
    about one patient into a yes/no for the whole table.
    """
    for sub in scope.subquery_scopes:
        node = sub.expression
        if not any(t.name.lower() in links.keys for t in node.find_all(exp.Table)) and not any(
                isinstance(s, Scope) and _derived_key(s, links) for _, s in sub.selected_sources.values()):
            continue
        if not isinstance(node, exp.Select) or node.args.get("limit") or node.args.get("offset"):
            raise CannotGuard("this kind of sub-query cannot be checked")
        parent = node.parent
        if isinstance(parent, exp.Subquery):
            parent = parent.parent
        if isinstance(parent, exp.In):
            outer = links.group_of(_base(parent.this, scope))
            name = node.expressions[0].alias_or_name if len(node.expressions) == 1 else None
            first = node.expressions[0]
            inner = links.group_of(_base(first.this if isinstance(first, exp.Alias) else first, sub))
            if name and outer is not None and outer == inner:
                _scope_keys(sub, links)
                _check_grouping(sub, links)
                continue
        if isinstance(parent, exp.Exists):
            tests = _conjuncts(node.args["where"].this) if node.args.get("where") else []
            own = set(sub.selected_sources)
            for t in tests:
                if isinstance(t, exp.EQ) and isinstance(t.left, exp.Column) and isinstance(t.right, exp.Column):
                    inside = {c.table in own for c in (t.left, t.right)}
                    groups = {links.group_of(_base(c, sub)) for c in (t.left, t.right)}
                    if inside == {True, False} and len(groups) == 1 and None not in groups:
                        break
            else:
                raise CannotGuard("EXISTS must be linked to the same patient")
            _scope_keys(sub, links)
            _check_grouping(sub, links)
            continue
        raise CannotGuard("a sub-query on patient data may only select patients (patient IN (SELECT patient ...))")


def _check_grouping(scope: Scope, links: PatientLinks) -> None:
    select = scope.expression
    group = select.args.get("group")
    aggregates = [a for a in select.find_all(exp.AggFunc) if a.find_ancestor(exp.Select) is select]
    if select.find(exp.Window):
        raise CannotGuard("window functions in this sub-query cannot be checked")
    if (aggregates or group is not None) and not (group is not None and any(
            links.group_of(_base(g, scope)) is not None for g in group.expressions)):
        raise CannotGuard("a sub-query that aggregates must be grouped by patient")


# What may stand inside COUNT / SUM / AVG: a column, or a linear formula of columns and numbers. Rounding, powers, CASE
# tricks and division by a column are refused because they can switch single patients on and off.
_PLAIN = (exp.Column, exp.Identifier, exp.Literal, exp.Paren, exp.Add, exp.Sub, exp.Mul, exp.Neg, exp.Extract, exp.Var,
          exp.Interval, exp.Boolean, exp.CurrentDate, exp.DataType, exp.TsOrDsToDate, exp.TsOrDsToTimestamp, exp.Date,
          exp.DateDiff, exp.TimestampTrunc, exp.DateTrunc)
_DATE_FUNCTIONS = {"age", "date_part", "strftime", "julianday", "date_trunc", "date", "datetime"}


def _check_plain(e: exp.Expression) -> None:
    for node in e.walk():
        if isinstance(node, exp.Cast):
            if node.to.this in exp.DataType.INTEGER_TYPES and not node.this.find(exp.Extract, exp.Anonymous, exp.TimeToStr):
                raise CannotGuard("rounding inside an aggregate cannot be checked")
            continue
        if isinstance(node, exp.Div):
            number = node.expression.unnest()
            if isinstance(number, exp.Literal) and "." in number.name and float(number.name) != 0:
                continue
            if isinstance(node.this.unnest(), (exp.Cast, exp.Extract)) and isinstance(number, exp.Literal):
                continue
            raise CannotGuard("division inside an aggregate cannot be checked; divide the aggregates instead")
        if isinstance(node, exp.TimeToStr) or (isinstance(node, exp.Anonymous) and node.name.lower() in _DATE_FUNCTIONS):
            continue
        if not isinstance(node, _PLAIN):
            raise CannotGuard(f"'{node.key.upper()}' inside an aggregate cannot be checked")


def _contributes(agg: exp.AggFunc, wrapper: exp.Expression, scope: Scope, links: PatientLinks) -> Optional[exp.Expression]:
    """Condition under which a patient really adds something to this aggregate; None = every patient of the row does."""
    if not isinstance(agg, (exp.Count, exp.Sum, exp.Avg)):
        raise CannotGuard(f"{agg.key.upper()} shows the value of a single patient; use COUNT, SUM or AVG")
    tests: List[exp.Expression] = []
    if isinstance(wrapper, exp.Filter):
        condition = wrapper.expression.this
        _check_condition(condition)
        tests.append(condition.copy())
    arg = agg.this
    if isinstance(arg, exp.Distinct):
        if len(arg.expressions) != 1 or agg.expressions:
            raise CannotGuard("COUNT(DISTINCT a, b) cannot be checked")
        arg = arg.expressions[0]
    arg = arg.unnest()
    if isinstance(arg, exp.Star) or (isinstance(arg, exp.Literal) and isinstance(agg, exp.Count)):
        return exp.and_(*tests) if tests else None
    if isinstance(arg, exp.Case):
        branches = arg.args.get("ifs") or []
        default = arg.args.get("default")
        harmless = default is None or isinstance(default, exp.Null) or (isinstance(default, exp.Literal) and default.name in
                                                                         ("0", "0.0"))
        if arg.this is not None or len(branches) != 1 or not harmless:
            raise CannotGuard("CASE inside an aggregate must be: CASE WHEN condition THEN value [ELSE 0] END")
        if isinstance(agg, exp.Count) and isinstance(default, exp.Literal):
            raise CannotGuard("COUNT(CASE ... ELSE 0) counts every row; leave out the ELSE")
        _check_condition(branches[0].this)
        tests.append(branches[0].this.copy())
        arg = branches[0].args["true"].unnest()
    elif isinstance(arg, exp.Coalesce) and all(isinstance(x, exp.Literal) for x in arg.expressions):
        arg = arg.this.unnest()
    _check_plain(arg)
    if arg.find(exp.Column):
        tests.append(exp.Not(this=exp.Is(this=exp.paren(arg.copy()), expression=exp.Null())))
        # (a difference of two dates is a duration; PostgreSQL cannot compare it with the number 0)
        duration = all(_base(c, scope) in links.dates for c in arg.find_all(exp.Column)) and not arg.find(exp.Extract)
        if isinstance(agg, (exp.Sum, exp.Avg)) and not duration:
            # A patient who adds 0 is not part of the number: SUM over a 0/1 flag counts only the flagged patients
            tests.append(exp.NEQ(this=exp.paren(arg.copy()), expression=exp.Literal.number(0)))
    return exp.and_(*[exp.paren(t) for t in tests]) if tests else None


def _check_condition(e: exp.Expression) -> None:
    if e.find(exp.Query, exp.AggFunc, exp.Window):
        raise CannotGuard("a sub-query inside an aggregate cannot be checked")
