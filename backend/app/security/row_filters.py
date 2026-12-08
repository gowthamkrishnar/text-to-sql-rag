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

from typing import Dict

import sqlglot
from sqlglot import exp

from app.security.sql_ast import DIALECT, cte_names, parse


def apply_row_filters(sql: str, row_filters: Dict[str, str], write_dialect: str = DIALECT) -> str:
    """Return the SQL with each filtered table wrapped in a filtered sub-query (unchanged if no filters apply)."""
    if not row_filters:
        return sql
    tree = parse(sql)
    ctes = cte_names(tree)
    changed = False
    for table in list(tree.find_all(exp.Table)):  # list() first: we must not visit the sub-queries we insert
        name = (table.name or "").lower()
        if name not in row_filters or name in ctes:
            continue
        condition = row_filters[name]
        inner = sqlglot.parse_one(f"SELECT * FROM {name} WHERE {condition}", read=DIALECT)
        alias = table.alias_or_name
        table.replace(exp.Subquery(this=inner, alias=exp.TableAlias(this=exp.to_identifier(alias))))
        changed = True
    if not changed:
        return sql
    return tree.sql(dialect="sqlite" if write_dialect == "sqlite" else DIALECT)
