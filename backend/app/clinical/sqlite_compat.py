"""
Run PostgreSQL-flavoured SQL on the offline SQLite copy of the synthea data.

Only for tests and for `--db sqlite` evaluation runs on a machine without PostgreSQL. The app always uses PostgreSQL.
sqlglot translates most syntax; the date functions it leaves alone are rewritten here.
"""
from __future__ import annotations

import sqlglot
from sqlglot import exp

_FORMAT = {"YEAR": "%Y", "MONTH": "%m", "DAY": "%d", "DOW": "%w", "HOUR": "%H"}
_TRUNC = {"YEAR": "%Y-01-01", "MONTH": "%Y-%m-01", "DAY": "%Y-%m-%d"}


def _fn(name: str, *args: exp.Expression) -> exp.Expression:
    return exp.Anonymous(this=name, expressions=list(args))


def _rewrite(node: exp.Expression) -> exp.Expression:
    if isinstance(node, exp.Extract):
        unit = node.this.name.upper()
        if unit in _FORMAT:
            value = node.expression.unnest()
            if isinstance(value, exp.Anonymous) and value.name.upper() == "AGE" and unit == "YEAR":
                return _age(value.expressions)
            return exp.cast(_fn("STRFTIME", exp.Literal.string(_FORMAT[unit]), node.expression), "INTEGER")
    if isinstance(node, (exp.TimestampTrunc, exp.DateTrunc)):
        unit = node.args["unit"].name.upper()
        if unit in _TRUNC:
            return _fn("STRFTIME", exp.Literal.string(_TRUNC[unit]), node.this)
    if isinstance(node, exp.Cast):
        kind = node.to.this
        if kind in (exp.DataType.Type.DATE,):
            return _fn("DATE", node.this)
        if kind in (exp.DataType.Type.TIMESTAMP, exp.DataType.Type.TIMESTAMPTZ):
            return _fn("DATETIME", node.this)
    if isinstance(node, (exp.Add, exp.Sub)) and isinstance(node.expression, exp.Interval):
        sign = "-" if isinstance(node, exp.Sub) else "+"
        amount, unit = node.expression.this.name, node.expression.text("unit")
        return _fn("DATE", node.this, exp.Literal.string(f"{sign}{amount} {unit}".lower()))
    if isinstance(node, exp.CurrentDate):
        return exp.Literal.string("2026-12-01")
    return node


def _age(args) -> exp.Expression:
    """EXTRACT(YEAR FROM AGE(a, b)) = completed years between b and a."""
    end, start = (args[0], args[1]) if len(args) == 2 else (exp.Literal.string("2026-12-01"), args[0])
    part = "CAST(STRFTIME('{f}', {x}) AS INTEGER)"
    e, b = (x.transform(_rewrite).sql(dialect="sqlite") for x in (end, start))
    return sqlglot.parse_one(f"({part.format(f='%Y', x=e)} - {part.format(f='%Y', x=b)} - "
                             f"CASE WHEN STRFTIME('%m-%d', {e}) < STRFTIME('%m-%d', {b}) THEN 1 ELSE 0 END)", read="sqlite")


def to_sqlite(sql: str, read_dialect: str = "postgres") -> str:
    tree = sqlglot.parse_one(sql, read=read_dialect)
    if read_dialect != "sqlite":
        tree = tree.transform(_rewrite)
    return tree.sql(dialect="sqlite")
