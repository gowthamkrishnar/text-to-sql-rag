"""
RBAC layer 2: the SQL permission checker. Deterministic Python on the parsed query (sqlglot AST), no LLM.

`check_query(sql, policy, schema)` answers three questions:
  1. May this role run this query at all?  -> CheckResult.kind "ok" / "security" / "invalid"
  2. Which output columns come from masked columns? -> CheckResult.mask_positions (used by layer 4, masking)
  3. Which tables does it read? (for the audit log)

"security" means a rule was broken (forbidden table/column, SELECT * on a protected table, a row-level query
for an aggregate-only role, a write statement, a dangerous function). The graph refuses and never retries
these: asking the model again would just be asking it to find a way around the rule.
"invalid" means the SQL is broken (syntax error, unknown column). The graph sends that back to the model.

Why an AST and not regular expressions: aliases (`e.salary`, `x AS y`), CTEs, sub-queries, quoting and `*`
all hide what a query really reads. sqlglot's `qualify` resolves every column to the table it comes from
and expands `*` into real columns, so the checks below look at what the database will actually read.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional, Set, Tuple

import sqlglot
from sqlglot import exp
from sqlglot.errors import OptimizeError, ParseError
from sqlglot.optimizer.qualify import qualify
from sqlglot.optimizer.scope import Scope, build_scope, traverse_scope

from app.security.policy import Policy
from app.security.sql_ast import DIALECT, cte_names, parse
from app.services.sql_validator import SQLValidationError, sanitize_and_validate_sql

# Aggregates an aggregate-only role may use. STRING_AGG / ARRAY_AGG are left out on purpose: they glue
# individual row values into one cell, which is row-level data in disguise.
SAFE_AGGREGATES = (exp.Count, exp.Sum, exp.Avg, exp.Min, exp.Max)

# Functions sqlglot does not know by type ("Anonymous") are refused unless listed here. This blocks things like
# query_to_xml('select * from employees'), dblink(...), pg_read_file(...), current_setting(...), which can read
# data or settings that the table checks never see (the table name hides inside a string).
ALLOWED_UNKNOWN_FUNCTIONS = {
    "to_char", "date_part", "date_trunc", "age", "initcap", "nullif", "greatest", "least", "now",
    "strftime", "julianday", "ifnull", "printf", "format", "split_part", "concat_ws", "length", "char_length",
    "position", "replace", "lpad", "rpad", "btrim", "ltrim", "rtrim", "abs", "ceil", "ceiling", "floor",
    "power", "sqrt", "mod", "sign", "trunc", "round", "log", "ln", "exp", "random", "justify_days", "to_date",
    "make_date", "date", "datetime", "time", "iif", "instr", "substr", "substring", "extract", "percentile_cont", "percentile_disc", "stddev", "variance",
}
SYSTEM_SCHEMAS = {"pg_catalog", "information_schema", "sqlite_master", "sqlite_schema"}


@dataclass
class CheckResult:
    kind: str                                   # "ok" | "security" | "invalid"
    reason: str = ""
    tables: Set[str] = field(default_factory=set)
    mask_positions: List[int] = field(default_factory=list)   # output column positions to mask
    output_names: List[str] = field(default_factory=list)

    @property
    def allowed(self) -> bool:
        return self.kind == "ok"


def _security(reason: str, tables: Optional[Set[str]] = None) -> CheckResult:
    return CheckResult("security", reason, tables or set())


def _invalid(reason: str, tables: Optional[Set[str]] = None) -> CheckResult:
    return CheckResult("invalid", reason, tables or set())


def schema_mapping(schema: Dict[str, Dict]) -> Dict[str, Dict[str, str]]:
    """{table: {column: type}} as sqlglot wants it; types do not matter for these checks."""
    return {t.lower(): {c.lower(): "TEXT" for c in (info.get("columns") or [])} for t, info in schema.items()}


def check_query(sql: str, policy: Policy, schema: Dict[str, Dict], dialect: str = DIALECT,
                db_schema: str = "public") -> CheckResult:
    """`db_schema` is the only schema name a query may write in front of a table (usually it writes none)."""
    # 1. The existing read-only guardrail: one statement, SELECT/WITH only, no write keywords
    try:
        sanitize_and_validate_sql(sql)
    except SQLValidationError as exc:
        return _security(f"Read-only guardrail: {exc}")

    # 2. Parse into a syntax tree
    try:
        tree = parse(sql, dialect)
    except (ParseError, ValueError) as exc:
        return _invalid(f"SQL could not be parsed: {str(exc)[:200]}")
    if not isinstance(tree, exp.Query):
        return _security("Only SELECT queries are allowed.")
    if tree.find(exp.Into) or tree.find(exp.Lock):
        return _security("SELECT ... INTO and FOR UPDATE are not allowed (they write or lock data).")

    mapping = schema_mapping(schema)
    ctes = cte_names(tree)

    # 3. Tables: must exist, must be allowed for this role
    tables: Set[str] = set()
    for t in tree.find_all(exp.Table):
        name = (t.name or "").lower()
        if not name or name in ctes:
            continue
        schema_name = (t.db or "").lower()
        if schema_name in SYSTEM_SCHEMAS or name.startswith("pg_") or name in SYSTEM_SCHEMAS:
            return _security(f"System catalog '{schema_name + '.' if schema_name else ''}{name}' is not accessible.",
                             tables)
        if t.catalog or (schema_name and schema_name != db_schema):
            # `ehrsql.patients` is not this dataset's `patients`: the name check below would look at the wrong table
            return _security(f"Table '{t.sql()}' is outside the selected database.", tables)
        tables.add(name)
    unknown = sorted(t for t in tables if t not in mapping)
    forbidden = sorted(t for t in tables if t in mapping and not policy.allows_table(t))
    if forbidden:
        return _security(f"Role '{policy.role}' may not read table(s): {', '.join(forbidden)}.", tables)
    if unknown:
        return _invalid(f"Unknown table(s): {', '.join(unknown)}. Use only tables from the schema.", tables)

    # 4. Functions that can reach data or settings behind the table checks
    for fn in tree.find_all(exp.Anonymous):
        if str(fn.name).lower() not in ALLOWED_UNKNOWN_FUNCTIONS:
            return _security(f"Function '{fn.name}' is not allowed.", tables)

    if not policy.is_unrestricted:
        # 5. UNION / INTERSECT / EXCEPT can put a protected column under an innocent column name
        if tree.find(exp.Union, exp.Intersect, exp.Except):
            return _security(f"Set operations (UNION/INTERSECT/EXCEPT) are not allowed for role '{policy.role}'.",
                             tables)
        # 6. SELECT * (or t.*) on a table with denied or masked columns
        protected = policy.restricted_tables() & tables
        if protected and any(not isinstance(s.parent, exp.Count) for s in tree.find_all(exp.Star)):
            return _security(f"SELECT * is not allowed on table(s) with protected columns: "
                             f"{', '.join(sorted(protected))}. Name the columns you need.", tables)

    # 7. Resolve every column to its real table (also expands * into columns)
    try:
        qualified = qualify(tree.copy(), schema=mapping, dialect=dialect, validate_qualify_columns=True,
                            quote_identifiers=False)
    except OptimizeError as exc:
        return _invalid(f"Column check failed: {str(exc)[:200]}", tables)

    # 8. Denied columns, anywhere in the query (every scope: CTEs, sub-queries, WHERE, JOIN, ORDER BY ...)
    for table, column in _base_columns(qualified):
        if column in policy.denied_columns.get(table, ()):
            return _security(f"Role '{policy.role}' may not use column {table}.{column}.", tables)

    # 8b. strict_masks: a masked value must not be guessable through a filter ("WHERE ssn LIKE '999-1%'") or a sort order
    if policy.strict_masks:
        hit = _masked_outside_output(qualified, policy)
        if hit:
            return _security(f"Role '{policy.role}' may see {hit} only in masked form, so it cannot be used to filter, "
                             "join, group or sort.", tables)

    root = build_scope(qualified)
    select = root.expression if root else None
    if not isinstance(select, exp.Select):
        if policy.is_unrestricted:
            return CheckResult("ok", "", tables)
        return _security("Only plain SELECT queries are allowed for this role.", tables)

    # 9. Aggregate-only roles: the answer must be counts / sums / averages, never individual rows
    if policy.aggregate_only:
        problem = _aggregate_problem(select)
        if problem:
            return _security(f"Role '{policy.role}' may only run aggregate queries (COUNT, SUM, AVG, MIN, MAX "
                             f"with GROUP BY): {problem}", tables)

    # 10. Which output columns must be masked
    masks: List[int] = []
    if policy.masked_columns:
        for i, projection in enumerate(select.expressions):
            if _is_count(projection):
                continue  # a count reveals how many, not who
            try:
                sources = _sources(projection, root)
            except _Unresolved:
                masks.append(i)  # cannot prove where it comes from: mask it (fail closed)
                continue
            if any(col in policy.masked_columns.get(tbl, ()) for tbl, col in sources):
                masks.append(i)
    names = [p.alias_or_name for p in select.expressions]
    return CheckResult("ok", "", tables, masks, names)


# --------------------------------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------------------------------
class _Unresolved(Exception):
    pass


def _base_columns(qualified: exp.Expression) -> Iterable[Tuple[str, str]]:
    """(table, column) for every column read directly from a real table, in every scope of the query."""
    for scope in traverse_scope(qualified):
        for col in scope.columns:
            source = scope.sources.get(col.table)
            if isinstance(source, exp.Table):
                yield source.name.lower(), col.name.lower()


def _masked_outside_output(qualified: exp.Expression, policy: Policy) -> Optional[str]:
    """
    First masked column used anywhere but as a plain output column. Follows the value through CTEs, sub-queries and output
    aliases: "ORDER BY birthdate" on a masked output column would still reveal who is older than whom.
    """
    def masked(e: exp.Expression, scope: Scope) -> Optional[str]:
        try:
            hits = [f"{t}.{c}" for t, c in sorted(_sources(e, scope)) if c in policy.masked_columns.get(t, ())]
        except _Unresolved:
            return "a value that could not be traced"
        return hits[0] if hits else None

    for scope in traverse_scope(qualified):
        select = scope.expression
        if not isinstance(select, exp.Select):
            continue
        outputs = {id(c): p for p in select.expressions for c in p.find_all(exp.Column)}
        for col in scope.columns:
            if scope.sources.get(col.table) is None:
                continue
            hit = masked(col, scope)
            # inside an output expression, a CASE or comparison would turn the hidden value into a visible yes/no
            if hit and (id(col) not in outputs or col.find_ancestor(exp.Case, exp.If, exp.Predicate, exp.AggFunc, exp.Window)):
                return hit
        # ORDER BY / GROUP BY may name an output column by its alias or its position
        aliases = {p.alias_or_name.lower(): p for p in select.expressions}
        for part in (select.args.get("order"), select.args.get("group"), select.args.get("having")):
            for item in part.find_all(exp.Column, exp.Literal) if part else ():
                target = None
                if isinstance(item, exp.Column) and not item.table:
                    target = aliases.get(item.name.lower())
                elif isinstance(item, exp.Literal) and item.is_int and isinstance(item.parent, (exp.Ordered, exp.Group)):
                    index = int(item.name) - 1
                    target = select.expressions[index] if 0 <= index < len(select.expressions) else None
                hit = masked(target, scope) if target is not None else None
                if hit:
                    return hit
    return None


def _sources(expression: exp.Expression, scope: Scope, depth: int = 0) -> Set[Tuple[str, str]]:
    """Real (table, column) pairs an output expression is computed from, following CTEs and derived tables."""
    if depth > 20:
        raise _Unresolved()
    found: Set[Tuple[str, str]] = set()
    if expression.find(exp.Subquery, exp.Exists) or (expression.find(exp.Select) is not None):
        raise _Unresolved()  # scalar sub-query in the select list: not traced, so treated as sensitive
    for col in expression.find_all(exp.Column):
        source = scope.sources.get(col.table)
        if isinstance(source, exp.Table):
            found.add((source.name.lower(), col.name.lower()))
        elif isinstance(source, Scope) and isinstance(source.expression, exp.Select):
            match = [p for p in source.expression.expressions if p.alias_or_name.lower() == col.name.lower()]
            if not match:
                raise _Unresolved()
            for p in match:
                found |= _sources(p, source, depth + 1)
        else:
            raise _Unresolved()
    return found


def _unalias(e: exp.Expression) -> exp.Expression:
    return e.this if isinstance(e, exp.Alias) else e


def _is_count(projection: exp.Expression) -> bool:
    return isinstance(_unalias(projection), exp.Count)


def _aggregate_problem(select: exp.Select) -> Optional[str]:
    group = select.args.get("group")
    group_sql = {g.sql() for g in (group.expressions if group else [])}
    has_aggregate = False
    for projection in select.expressions:
        inner = _unalias(projection)
        if inner.find(exp.Window):
            return "window functions return one value per row."
        aggregates = list(inner.find_all(exp.AggFunc))
        bad = [a for a in aggregates if not isinstance(a, SAFE_AGGREGATES)]
        if bad:
            return f"{type(bad[0]).__name__.upper()} returns individual values."
        if aggregates:
            has_aggregate = True
            # columns outside the aggregate must be GROUP BY keys
            for col in inner.find_all(exp.Column):
                if not col.find_ancestor(exp.AggFunc) and col.sql() not in group_sql:
                    return f"column {col.sql()} is neither aggregated nor grouped."
            continue
        if inner.sql() in group_sql or (inner.find(exp.Column) and
                                        all(c.sql() in group_sql for c in inner.find_all(exp.Column))):
            continue
        return f"'{projection.alias_or_name}' is a row-level value, not an aggregate."
    if not has_aggregate:
        return "the query has no COUNT/SUM/AVG/MIN/MAX."
    return None
