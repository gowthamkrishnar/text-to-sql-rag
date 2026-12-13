"""
Does retrieval still work when the database has many tables? (Phase 3c)

    backend/venv/bin/python -m evals.clinical.scale_eval --part recall                       # no language model needed
    backend/venv/bin/python -m evals.clinical.scale_eval --part accuracy --n 30              # 2 model calls per question and size
    backend/venv/bin/python -m evals.clinical.scale_eval --part plot

Questions: EHRSQL test sample. Catalogue: 17 tables (EHRSQL), 36 (+ Synthea), then 50, 100, 200+ with unrelated Spider databases.
  recall    vector recall@5 and "did the prompt get every needed table", per embedding model, with and without reranker
  accuracy  strict execution accuracy and prompt tokens: retrieval (at most 9 tables) against the full schema in the prompt.
            One model call per question, no repair loop, same solved examples in both arms, so only the schema part differs.
Writes results/clinical/scale_recall.json, scale_accuracy.json and scale.png.
"""
from __future__ import annotations

import argparse
import sys
from typing import Any, Dict, List

from evals.clinical import common
from evals.clinical.catalog import catalog, gold_tables, prefixed_examples
from evals.clinical.ehrsql_eval import official, questions
from evals.clinical.stats import paired, spread, wilson

SIZES = [17, 36, 50, 100, 210]


def recall(embeddings: List[str], rerankers: List[str], n: int) -> None:
    from evals.clinical.retrieval_eval import CachedReranker, make_ranker, measure, rerank, system_recall

    items = [q for q in questions("test", n) if q["answerable"]]
    data = common.load("scale_recall") or {"rows": []}
    for size in SIZES:
        schema = catalog(size)
        for emb in embeddings:
            try:
                retriever, rank = make_ranker(schema, emb)
                base = {it["id"]: rank(it["question"]) for it in items}
                for rr in rerankers:
                    scorer = CachedReranker(rr) if rr else None
                    m = measure(items, rerank(retriever, scorer, items, base) if scorer else base)
                    row = {"target": size, "tables": len(schema), "embedding": emb, "reranker": rr or None, **m,
                           "whole_system": system_recall(schema, emb, items, scorer)}
                    if scorer:
                        scorer.save()
                    data["rows"] = [r for r in data["rows"] if (r["target"], r["embedding"], r["reranker"]) !=
                                    (size, emb, rr or None)] + [row]
                    print(f"{len(schema):>4} tables  {emb:<45} {rr or '-':<42} recall@5 {m['recall@5']:>5}  all tables in "
                          f"prompt {row['whole_system']['all_tables_found']['k']}/{len(items)}", flush=True)
            except common.OutOfQuota as exc:
                print(f"{emb} at {size}: {exc}")
                continue
            data["rows"].sort(key=lambda r: (r["tables"], r["embedding"], r["reranker"] or ""))
            data["meta"] = common.meta(questions=len(items), split="test")
            common.save("scale_recall", data)


def accuracy(model: str, embedding: str, sizes: List[int], n: int) -> None:
    from app.clinical.datasets import EHRSQL
    from app.core.config import settings
    from app.lc.chain import ClinicalSQLAnswer, generate_sql, schema_for_prompt
    from app.lc.retriever import LangChainRetriever, format_examples_for_prompt
    from app.services.result_compare import compare
    from app.services.sql_validator import SQLValidationError, sanitize_and_validate_sql

    clean, _ = official()
    db = common.SQLiteRunner(common.EHRSQL_DB, clean=clean)
    db.conn.execute("PRAGMA query_only = OFF")
    db.conn.execute(f"ATTACH DATABASE 'file:{common.EHRSQL_DB}?mode=ro' AS ehrsql")
    if common.SYNTHEA_DB.exists():
        db.conn.execute(f"ATTACH DATABASE 'file:{common.SYNTHEA_DB}?mode=ro' AS synthea")
    db.conn.execute("PRAGMA query_only = ON")
    items = [q for q in questions("test", 0) if q["answerable"]][:n]
    llm = common.CachedLLM(model, ClinicalSQLAnswer)
    emb = common.CachedEmbeddings(embedding)
    examples = prefixed_examples()
    notes = EHRSQL.notes + ("\n- Questions are about the hospital database, schema ehrsql. Always write the schema name in front "
                            "of a table, e.g. ehrsql.patients.")
    data = common.load("scale_accuracy") or {"rows": []}
    for size in sizes:
        schema = catalog(size)
        r = LangChainRetriever(emb, schema, f"system{len(schema)}_{emb.label}", store_path=str(common.WORK / "chroma"),
                               examples=examples, descriptions={t: i.get("description") or "" for t, i in schema.items()})
        for arm in ("retrieval", "full_schema"):
            cases = []
            for it in items:
                got = r.retrieve(it["question"], table_k=settings.CLINICAL_TABLE_TOP_K, max_tables=settings.CLINICAL_MAX_TABLES,
                                 example_k=settings.CLINICAL_EXAMPLE_TOP_K, holdout=True,
                                 tables_from_examples=settings.CLINICAL_TABLES_FROM_EXAMPLES)
                tables = got.tables if arm == "retrieval" else list(schema)
                llm.calls.clear()
                case: Dict[str, Any] = {"id": it["id"], "question": it["question"], "strict": False, "lenient": False,
                                        "tables_in_prompt": len(tables), "gold_in_prompt": gold_tables(it["query"]) <= set(tables)}
                try:
                    ans = generate_sql(llm.runnable(), it["question"], schema_for_prompt(schema, tables),
                                       format_examples_for_prompt(got.examples), dialect="SQLite", validate=False, notes=notes)
                    case["sql"] = ans.sql
                    if ans.sql:
                        sanitize_and_validate_sql(ans.sql)
                        case.update(compare(it["query"], db.rows(it["query"])[1], db.rows(ans.sql)[1], "sqlite"))
                except common.OutOfQuota:
                    data["rows"].sort(key=lambda x: (x["tables"], x["arm"]))
                    common.save("scale_accuracy", data)
                    print("stopped: daily limit; run the same command again later")
                    sys.exit(3)
                except SQLValidationError as exc:
                    case["error"] = str(exc)[:200]
                except Exception as exc:
                    if type(exc).__module__.split(".")[0] != "sqlite3":
                        raise
                    case["error"] = str(exc)[:200]
                case.update(input_tokens=sum(c["input_tokens"] or 0 for c in llm.calls),
                            model_ms=sum(c["ms"] or 0 for c in llm.calls))
                cases.append(case)
            row = {"target": size, "tables": len(schema), "arm": arm, "n": len(cases),
                   "strict_accuracy": wilson(sum(c["strict"] for c in cases), len(cases)),
                   "lenient_accuracy": wilson(sum(c["lenient"] for c in cases), len(cases)),
                   "gold_tables_in_prompt": wilson(sum(c["gold_in_prompt"] for c in cases), len(cases)),
                   "input_tokens": spread([c["input_tokens"] for c in cases]),
                   "model_ms": spread([c["model_ms"] for c in cases]), "cases": cases}
            data["rows"] = [x for x in data["rows"] if (x["target"], x["arm"]) != (size, arm)] + [row]
            data["rows"].sort(key=lambda x: (x["tables"], x["arm"]))
            data["comparison"] = compare_arms(data["rows"])
            data["meta"] = common.meta(model=model, embedding=embedding, questions=n, split="test", repair_loop=False)
            common.save("scale_accuracy", data)
            print(f"{len(schema):>4} tables  {arm:<12} strict {row['strict_accuracy']['k']}/{n}  median prompt tokens "
                  f"{row['input_tokens']['median']:.0f}", flush=True)


def compare_arms(rows) -> Dict[str, Any]:
    by = {(r["tables"], r["arm"]): {c["id"]: c["strict"] for c in r["cases"]} for r in rows}
    return {str(t): paired(by[(t, "retrieval")], by[(t, "full_schema")]) for t in sorted({r["tables"] for r in rows})
            if (t, "retrieval") in by and (t, "full_schema") in by}


def plot() -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    rec, acc = common.load("scale_recall"), common.load("scale_accuracy")
    fig, axes = plt.subplots(1, 3, figsize=(15, 4.4))
    ink, colors = "#1f2933", ["#257de0", "#f47230", "#00b894", "#f2a600"]
    if rec:
        series = list(dict.fromkeys((r["embedding"], r["reranker"]) for r in rec["rows"]))
        for i, (emb, rr) in enumerate(series):
            pts = [(r["tables"], r["whole_system"]["all_tables_found"]["pct"]) for r in rec["rows"]
                   if (r["embedding"], r["reranker"]) == (emb, rr)]
            axes[0].plot(*zip(*pts), marker="o", lw=2, color=colors[i % 4],
                         label=emb.split("/")[-1].replace("gemini", "Gemini") + (" + reranker" if rr else ""))
        axes[0].legend(frameon=False, fontsize=8, loc="lower left")
    axes[0].set(title="Prompt contains every needed table (%)", ylim=(0, 102))
    if acc:
        for arm, color, label in (("retrieval", colors[0], "retrieval (max 9 tables)"), ("full_schema", colors[1], "full schema")):
            rs = [r for r in acc["rows"] if r["arm"] == arm]
            if not rs:
                continue
            x, a = [r["tables"] for r in rs], [r["strict_accuracy"] for r in rs]
            shift = -1.5 if arm == "retrieval" else 1.5       # only so that the two intervals do not cover each other
            axes[1].errorbar([t + shift for t in x], [v["pct"] for v in a], yerr=[[v["pct"] - v["low"] for v in a], [v["high"] - v["pct"] for v in a]],
                             marker="o", lw=2, capsize=3, color=color, label=label)
            axes[2].plot(x, [r["input_tokens"]["median"] for r in rs], marker="o", lw=2, color=color, label=label)
        axes[1].legend(frameon=False, fontsize=8, loc="lower left")
        axes[2].legend(frameon=False, fontsize=8, loc="upper left")
    axes[1].set(title="Strict execution accuracy (%), 95% interval", ylim=(0, 102))
    axes[2].set(title="Prompt tokens per question (median)")
    axes[2].set_ylim(bottom=0)
    for ax in axes:
        ax.set_xlabel("tables in the catalogue")
        ax.grid(axis="y", color="#e5e7eb", lw=0.8)
        ax.spines[["top", "right"]].set_visible(False)
        ax.title.set_fontsize(11)
        ax.title.set_color(ink)
    fig.tight_layout()
    fig.savefig(common.RESULTS / "scale.png", dpi=150)
    print("saved results/clinical/scale.png")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--part", choices=["recall", "accuracy", "plot"], required=True)
    ap.add_argument("--embeddings", nargs="*", default=["gemini", "hf:sentence-transformers/all-MiniLM-L6-v2"])
    ap.add_argument("--rerankers", nargs="*", default=["", "hf:cross-encoder/ms-marco-MiniLM-L-6-v2"])
    ap.add_argument("--model", default="gemini")
    ap.add_argument("--sizes", nargs="*", type=int, default=SIZES)
    ap.add_argument("--n", type=int, default=0, help="recall: sample of the test split (default 300); accuracy: questions (30)")
    a = ap.parse_args()
    common.prepare()
    if a.part == "recall":
        recall(a.embeddings, a.rerankers, a.n or 300)
        plot()
    elif a.part == "accuracy":
        accuracy(common.MODELS.get(a.model, a.model), a.embeddings[0], a.sizes, a.n or 30)
        plot()
    else:
        plot()


if __name__ == "__main__":
    main()
