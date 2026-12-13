"""
Spider 2.0-Lite, local SQLite tasks only: real, larger schemas and hard analytical questions. (Phase 3d)

    backend/venv/bin/python -m evals.clinical.spider2_eval --n 40          # 2 model calls per task (two arms)

Setup (datasets/spider2/): db/*.sqlite from the Google Drive link in the benchmark's README, suite/ = its evaluation_suite,
spider2-lite.jsonl, documents/. Compares retrieval (top 8 tables + foreign-key neighbours, at most 12) with the full schema.
Accuracy uses the benchmark's own comparison functions (evaluate.py) on its gold result files. Table recall needs gold SQL,
which the benchmark publishes for only 24 of the 135 local tasks. One call per task, no examples, no repair loop.
Writes results/clinical/spider2_lite.json (with --recall-only: spider2_lite_recall.json, all 24 tasks with gold SQL).
"""
from __future__ import annotations

import argparse
import ast
import json
import math
import random
import re
import sqlite3
from pathlib import Path
from typing import Any, Dict, List

from evals.clinical import common
from evals.clinical.stats import paired, spread, wilson

HOME = common.ROOT / "datasets" / "spider2"
GOLD = HOME / "suite" / "gold"


def official_compare():
    """compare_multi_pandas_table from the benchmark's evaluate.py, unchanged. The file itself cannot be imported without a
    BigQuery client, so only these two functions are loaded from its source."""
    import pandas as pd

    source = (HOME / "suite" / "evaluate.py").read_text(encoding="utf-8")
    wanted = {"compare_multi_pandas_table", "compare_pandas_table"}
    body = [n for n in ast.parse(source).body if isinstance(n, ast.FunctionDef) and n.name in wanted]
    scope: Dict[str, Any] = {"pd": pd, "math": math}
    exec(compile(ast.Module(body=body, type_ignores=[]), "evaluate.py", "exec"), scope)  # noqa: S102
    return scope["compare_multi_pandas_table"]


def tasks(n: int) -> List[Dict[str, Any]]:
    rows = [json.loads(x) for x in open(HOME / "spider2-lite.jsonl", encoding="utf-8")]
    rows = [r for r in rows if r["instance_id"].startswith("local") and db_file(r["db"])]
    random.Random(common.SEED).shuffle(rows)
    return rows[:n] if n else rows


def db_file(name: str) -> Path | None:
    return next((p for p in (HOME / "db").glob("*.sqlite") if p.stem.lower() == name.lower()), None)


def read_schema(path: Path) -> Dict[str, Dict]:
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    q = lambda name: '"' + name.replace('"', '""') + '"'  # noqa: E731
    out = {}
    for (t,) in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'").fetchall():
        info = conn.execute(f"PRAGMA table_info({q(t)})").fetchall()
        fks = conn.execute(f"PRAGMA foreign_key_list({q(t)})").fetchall()
        out[t] = {"columns": [c[1] for c in info], "detailed_columns": [f"{c[1]} {c[2]}".strip() for c in info],
                  "primary_keys": [c[1] for c in info if c[5]],
                  "foreign_keys_struct": [{"columns": [f[3]], "ref_table": f[2], "ref_columns": [f[4] or f[3]]} for f in fks]}
        try:        # one example row helps with date formats and codes
            row = conn.execute(f"SELECT * FROM {q(t)} LIMIT 1").fetchone()
            out[t]["description"] = "Example row: " + ", ".join(str(v)[:30] for v in row or [])[:400].replace("\n", " ")
        except sqlite3.Error:
            pass
    return out


def gold_tables(task: str, schema: Dict[str, Dict]) -> set | None:
    path = GOLD / "sql" / f"{task}.sql"
    if not path.exists():
        return None
    words = {w.lower() for w in re.findall(r"[\w]+", path.read_text(encoding="utf-8"))}
    from app.security.sql_ast import tables_in_sql

    names = {t.lower(): t for t in schema}
    parsed = tables_in_sql(path.read_text(encoding="utf-8"), "sqlite") or words
    return {names[t] for t in parsed if t in names}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--n", type=int, default=0, help="seeded sample; 0 = all local tasks")
    ap.add_argument("--model", default="gemini")
    ap.add_argument("--embedding", default="hf:sentence-transformers/all-MiniLM-L6-v2")
    ap.add_argument("--recall-only", action="store_true", help="no language model calls")
    a = ap.parse_args()
    common.prepare()
    import pandas as pd

    from app.lc.chain import ClinicalSQLAnswer, generate_sql, schema_for_prompt
    from app.lc.retriever import LangChainRetriever
    from app.services.sql_validator import sanitize_and_validate_sql

    compare = official_compare()
    spec = {json.loads(x)["instance_id"]: json.loads(x) for x in open(GOLD / "spider2lite_eval.jsonl", encoding="utf-8")}
    llm = common.CachedLLM(common.MODELS.get(a.model, a.model), ClinicalSQLAnswer)
    emb = common.CachedEmbeddings(a.embedding)
    todo, schemas, retrievers, cases = tasks(a.n), {}, {}, []
    stopped = False
    for i, t in enumerate(todo, 1):
        db, iid = t["db"], t["instance_id"]
        if db not in schemas:
            schemas[db] = read_schema(db_file(db))
            retrievers[db] = LangChainRetriever(emb, schemas[db], f"sp2_{db}_{emb.label}", examples=[],
                                                store_path=str(common.WORK / "chroma"),
                                                descriptions={k: v.get("description", "") for k, v in schemas[db].items()})
        schema = schemas[db]
        got = retrievers[db].retrieve(t["question"], table_k=8, example_k=0, max_tables=12)
        gold = gold_tables(iid, schema)
        rec: Dict[str, Any] = {"id": iid, "db": db, "question": t["question"], "tables": len(schema),
                               "columns": sum(len(v["columns"]) for v in schema.values()), "sent_tables": len(got.tables),
                               "gold_tables": sorted(gold) if gold else None,
                               "gold_found": gold <= set(got.tables) if gold else None,
                               "gold_share": len(gold & set(got.tables)) / len(gold) if gold else None}
        doc = HOME / "documents" / t["external_knowledge"] if t.get("external_knowledge") else None
        notes = "No further notes." + (f"\nReference document:\n{doc.read_text(encoding='utf-8')[:8000]}" if doc and doc.exists() else "")
        if not a.recall_only and not stopped:
            golds = [pd.read_csv(p) for p in sorted((GOLD / "exec_result").glob(f"{iid}*.csv"))
                     if re.fullmatch(rf"{iid}(_[a-z])?", p.stem)]
            runner = common.SQLiteRunner(db_file(db), timeout_s=60)
            for arm, tables in (("retrieval", got.tables), ("full_schema", list(schema))):
                llm.calls.clear()
                out: Dict[str, Any] = {"correct": False}
                try:
                    ans = generate_sql(llm.runnable(), t["question"], schema_for_prompt(schema, tables), "(none)",
                                       dialect="SQLite", validate=False, notes=notes)
                    out["sql"] = ans.sql
                    if ans.sql:
                        names, rows = runner.rows(sanitize_and_validate_sql(ans.sql))
                        out["correct"] = bool(compare(pd.DataFrame(rows, columns=names), golds, spec[iid]["condition_cols"],
                                                      spec[iid]["ignore_order"])) if rows else False
                except common.OutOfQuota:
                    stopped = True
                    break
                except Exception as exc:     # broken SQL or an unreadable answer counts as wrong
                    out["error"] = f"{type(exc).__name__}: {str(exc)[:150]}"
                out.update(input_tokens=sum(c["input_tokens"] or 0 for c in llm.calls))
                rec[arm] = out
            if not stopped:
                print(f"{i}/{len(todo)} {iid} {db:<26} {len(schema):>3} tables  retrieval {rec['retrieval']['correct']}  "
                      f"full {rec['full_schema']['correct']}", flush=True)
        cases.append(rec)
    done = [c for c in cases if "full_schema" in c]
    with_gold = [c for c in cases if c["gold_tables"]]
    summary: Dict[str, Any] = {
        "tasks_available": 135, "tasks": len(cases), "databases": len({c["db"] for c in cases}),
        "per_database": {d: {"tables": len(s), "columns": sum(len(v["columns"]) for v in s.values())}
                         for d, s in sorted(schemas.items(), key=lambda x: -len(x[1]))},
        "all_gold_tables_found": wilson(sum(c["gold_found"] for c in with_gold), len(with_gold)),
        "table_recall_pct": round(100 * sum(c["gold_share"] for c in with_gold) / len(with_gold), 1) if with_gold else None,
        "tasks_answered": len(done)}
    for arm in ("retrieval", "full_schema"):
        if done:
            summary[arm] = {"accuracy": wilson(sum(c[arm]["correct"] for c in done), len(done)),
                            "input_tokens": spread([c[arm]["input_tokens"] for c in done])}
    if done:
        summary["comparison"] = paired({c["id"]: c["retrieval"]["correct"] for c in done},
                                       {c["id"]: c["full_schema"]["correct"] for c in done})
    common.save("spider2_lite_recall" if a.recall_only else "spider2_lite", {"meta": common.meta(model=None if a.recall_only else llm.provider, embedding=a.embedding, complete=not stopped),
                                 "summary": summary, "cases": cases})
    print(json.dumps({k: v for k, v in summary.items() if k != "per_database"}, indent=1))


if __name__ == "__main__":
    main()
