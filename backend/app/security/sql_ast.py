"""
Small sqlglot helpers shared by retrieval (which tables does an example use?) and the permission checker.

Why sqlglot and not regular expressions: a regex sees text, so `SELECT "salary"`, `e.salary`, a column inside a
sub-query, a CTE that renames a table, or a keyword hidden in a comment can all fool it. sqlglot parses the SQL
into a syntax tree (AST), and we walk the real Table and Column nodes.
"""
from __future__ import annotations

from typing import Set

import sqlglot
from sqlglot import exp
from sqlglot.errors import ParseError, TokenError

DIALECT = "postgres"


def parse(sql: str, dialect: str = DIALECT) -> exp.Expression:
    """Parse exactly one statement. Raises sqlglot.errors.ParseError (or ValueError for 0 / 2+ statements)."""
    try:
        statements = [s for s in sqlglot.parse(sql.strip().rstrip(";"), read=dialect) if s is not None]
    except TokenError as exc:  # e.g. a quote that is never closed; sqlglot does not count this as a ParseError
        raise ParseError(str(exc)) from exc
    if len(statements) != 1:
        raise ValueError(f"expected one SQL statement, found {len(statements)}")
    return statements[0]


def cte_names(tree: exp.Expression) -> Set[str]:
    return {cte.alias_or_name.lower() for cte in tree.find_all(exp.CTE)}


def tables_in_sql(sql: str, dialect: str = DIALECT) -> Set[str]:
    """Real tables a query reads (CTE names are not tables). Empty set if the SQL does not parse."""
    try:
        tree = parse(sql, dialect)
    except Exception:
        return set()
    ctes = cte_names(tree)
    return {t.name.lower() for t in tree.find_all(exp.Table) if t.name and t.name.lower() not in ctes}
