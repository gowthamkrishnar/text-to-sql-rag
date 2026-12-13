"""
Table catalogues of growing size for the retrieval and scale tests.

EHRSQL (17 tables) is always there because the questions are about it. Then Synthea (19) is added, then unrelated databases of
the Spider 1.0 benchmark (schools, concerts, airlines ...) in a fixed random order until the wanted size is reached. Every table
is named schema.table, so `ehrsql.patients` and `synthea.patients` are two different candidates.
"""
from __future__ import annotations

import json
import random
from typing import Any, Dict, List

from evals.clinical import common

SPIDER = common.ROOT / "datasets" / "spider"
# Spider databases that are about health or labs are left out: "distractor" should mean unrelated
MEDICAL = ("hospital", "medicine", "protein", "allergy", "doctor", "patient", "pharma", "student_assessment", "gas_", "behavior")


def _prefixed(schema: Dict[str, Dict], name: str) -> Dict[str, Dict]:
    out = {}
    for t, info in schema.items():
        info = json.loads(json.dumps(info))
        for fk in info.get("foreign_keys_struct") or []:
            fk["ref_table"] = f"{name}.{fk['ref_table']}"
        out[f"{name}.{t}"] = info
    return out


def spider_databases() -> List[Dict[str, Any]]:
    dbs = json.loads((SPIDER / "tables.json").read_text(encoding="utf-8"))
    dbs = sorted((d for d in dbs if not any(m in d["db_id"].lower() for m in MEDICAL)), key=lambda d: d["db_id"])
    random.Random(common.SEED).shuffle(dbs)
    return dbs


def spider_schema(db: Dict[str, Any]) -> Dict[str, Dict]:
    names = db["table_names_original"]
    cols = db["column_names_original"]
    out: Dict[str, Dict] = {}
    for i, t in enumerate(names):
        mine = [(c[1], k) for c, k in zip(cols, db["column_types"]) if c[0] == i]
        out[t.lower()] = {
            "columns": [c for c, _ in mine], "detailed_columns": [f"{c} {k}" for c, k in mine],
            "primary_keys": [cols[p][1] for p in db["primary_keys"] if isinstance(p, int) and cols[p][0] == i],
            "foreign_keys_struct": [{"columns": [cols[a][1]], "ref_table": names[cols[b][0]].lower(), "ref_columns": [cols[b][1]]}
                                    for a, b in db["foreign_keys"] if cols[a][0] == i]}
    return _prefixed(out, db["db_id"].lower())


def catalog(size: int) -> Dict[str, Dict]:
    """17 = EHRSQL, 36 = + Synthea, larger = + whole Spider databases until at least `size` tables."""
    from app.clinical.datasets import load_schema

    schema = _prefixed(load_schema("ehrsql"), "ehrsql")
    if size > 17:
        schema.update(_prefixed(load_schema("synthea"), "synthea"))
    for db in spider_databases():
        if len(schema) >= size:
            break
        schema.update(spider_schema(db))
    return schema


def prefixed_examples() -> List[Dict[str, Any]]:
    """The EHRSQL train examples with `ehrsql.` written in front of every table."""
    import sqlglot
    from sqlglot import exp
    from app.clinical.datasets import load_examples

    out = []
    for ex in load_examples("ehrsql"):
        sql = ex["sql"]
        if sql:
            tree = sqlglot.parse_one(sql, read="sqlite")
            ctes = {c.alias_or_name for c in tree.find_all(exp.CTE)}
            for t in tree.find_all(exp.Table):
                if t.name not in ctes:
                    t.set("db", exp.to_identifier("ehrsql"))
            sql = tree.sql(dialect="sqlite")
        out.append({**ex, "sql": sql})
    return out


def gold_tables(sql: str) -> set:
    from app.security.sql_ast import tables_in_sql

    return {f"ehrsql.{t}" for t in tables_in_sql(sql, "sqlite")}
