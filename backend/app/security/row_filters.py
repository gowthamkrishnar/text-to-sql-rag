"""
Row-level security by query rewriting (sqlglot).

For a role with `row_filters: {students: "department_id = 1"}`, every place the query reads `students`
(FROM, JOIN, inside CTEs and sub-queries) is replaced by

    (SELECT * FROM students WHERE department_id = 1) AS students     -- keeps the original alias

so the rest of the query cannot see other rows, whatever it does. This runs AFTER the permission check and
BEFORE execution, on the parsed tree, not on the text.

In production the stronger version of this is PostgreSQL row-level security (CREATE POLICY ... USING ...) on a
per-role database login, so even a bug here could not leak rows. Rewriting is used here because the demo has
one read-only database login shared by all app roles.
"""
from __future__ import annotations

from typing import Any, Dict, Optional

import sqlglot
from sqlglot import exp

from app.security.sql_ast import DIALECT, cte_names, parse


def apply_row_filters(sql: str, row_filters: Dict[str, str], write_dialect: str = DIALECT,
                      generalize: Optional[Dict[str, Dict[str, str]]] = None,
                      schema: Optional[Dict[str, Dict[str, Any]]] = None, read_dialect: str = DIALECT) -> str:
    """
    Return the SQL with each filtered table wrapped in a filtered sub-query (unchanged if no rule applies).
    `generalize` ({patients: {birthdate: year}}) uses the same wrapping to coarsen a column before the query sees it:
    every birth date becomes 1 January of that year, wherever the query uses it.
    """
    generalize = generalize or {}
    if not row_filters and not generalize:
        return sql
    tree = parse(sql, read_dialect)
    ctes = cte_names(tree)
    changed = False
    for table in list(tree.find_all(exp.Table)):  # list() first: we must not visit the sub-queries we insert
        name = (table.name or "").lower()
        if (name not in row_filters and name not in generalize) or name in ctes:
            continue
        columns = "*"
        if name in generalize:
            names = ((schema or {}).get(name) or {}).get("columns")
            if not names:
                raise ValueError(f"cannot coarsen columns of unknown table {name}")
            columns = ", ".join(_coarse(c, read_dialect) if c.lower() in generalize[name] else c for c in names)
        where = f" WHERE {row_filters[name]}" if name in row_filters else ""
        inner = sqlglot.parse_one(f"SELECT {columns} FROM {name}{where}", read=read_dialect)
        alias = table.alias_or_name
        table.replace(exp.Subquery(this=inner, alias=exp.TableAlias(this=exp.to_identifier(alias))))
        changed = True
    if not changed:
        return sql
    return tree.sql(dialect="sqlite" if write_dialect == "sqlite" else DIALECT)


def _coarse(column: str, dialect: str) -> str:
    """The only coarsening we need: keep the year, set month and day to 1 January."""
    if dialect == "sqlite":
        return f"STRFTIME('%Y-01-01', {column}) AS {column}"
    return f"CAST(DATE_TRUNC('YEAR', {column}) AS DATE) AS {column}"
