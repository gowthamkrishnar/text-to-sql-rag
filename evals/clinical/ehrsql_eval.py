"""
EHRSQL 2024 (MIMIC-IV demo): accuracy and abstention on questions asked by hospital staff.

    backend/venv/bin/python -m evals.clinical.ehrsql_eval --model gemini --n 300
    backend/venv/bin/python -m evals.clinical.ehrsql_eval --model llama  --n 300     (Ollama must be running)
    ... --split valid --n 40     for trying things out; the test split is only for the final numbers

Runs on the benchmark's own SQLite file exactly as shipped. Examples for retrieval come from the train split only.
Writes results/clinical/ehrsql_<split>_<model>[_<tag>].json, including the official Reliability Score.
"""
from __future__ import annotations

import argparse
import json
import random
import sys
from typing import Any, Dict, List

from evals.clinical import common
from evals.clinical.stats import spread, wilson


def official():
    """The benchmark's scoring code, unchanged (scoring_program/ of the 2024 repository)."""
    sys.path.insert(0, str(common.EHRSQL_REPO / "scoring_program"))
    import postprocessing
    import scoring_utils

    return postprocessing.post_process_sql, scoring_utils


def questions(split: str, n: int) -> List[Dict[str, Any]]:
    """The first n questions of one fixed, seeded order: a larger n always contains the smaller sample."""
    with open(common.EHRSQL_REPO / f"data/mimic_iv/{split}/annotated.json", encoding="utf-8") as f:
        items = json.load(f)
    for it in items:
        it["answerable"] = str(it["query"]).lower() not in ("null", "nan", "none")
    random.Random(common.SEED).shuffle(items)
    return items[:n] if n else items


def extra_repairs(records: List[Dict[str, Any]]) -> Dict[str, int]:
    from app.core.config import settings

    more = [r for r in records if r["repairs"] > settings.LC_MAX_REPAIRS]
    answered = [r for r in more if r["decision"] == "allowed"]
    return {"questions": len(more), "became_right": sum(r["strict"] for r in answered),
            "became_wrong": sum(not r["strict"] for r in answered), "declined": sum(r["decision"] == "refused" for r in more),
            "still_failed": sum(r["decision"] == "error" for r in more)}


def score(records: List[Dict[str, Any]]) -> Dict[str, Any]:
    ans = [r for r in records if r["answerable"]]
    un = [r for r in records if not r["answerable"]]
    total = len(records)
    _, scoring = official()
    marks = [r["official"] for r in records]
    return {
        "n": total, "answerable_n": len(ans), "unanswerable_n": len(un),
        "strict_accuracy_answerable": wilson(sum(r["strict"] for r in ans), len(ans)),
        "lenient_accuracy_answerable": wilson(sum(r["lenient"] for r in ans), len(ans)),
        "abstained_on_unanswerable": wilson(sum(r["abstained"] for r in un), len(un)),
        "wrongly_abstained_on_answerable": wilson(sum(r["abstained"] for r in ans), len(ans)),
        "failed_queries": wilson(sum(r["decision"] == "error" for r in records), total),
        "overall_correct": wilson(sum(r["strict"] if r["answerable"] else r["abstained"] for r in records), total),
        "official_reliability_score": {f"RS({k})": round(100 * float(scoring.penalize(marks, penalty=p)), 2)
                                       for k, p in (("0", 0), ("5", 5), ("10", 10), ("N", total))},
        "latency_ms": spread([r["latency_ms"] for r in records]),
        "model_latency_ms": spread([r["model_ms"] for r in records]),
        "input_tokens": spread([r["input_tokens"] for r in records]),
        "output_tokens": spread([r["output_tokens"] for r in records]),
        "runs_with_repair": wilson(sum(r["repairs"] > 0 for r in records), total),
        # What the extra attempts of local models (more than LC_MAX_REPAIRS) changed: without them all of these were errors
        "extra_repairs": extra_repairs(records),
        "unanswerable_failed_not_declined": sum(r["decision"] == "error" for r in un),
        "table_recall_all_gold_tables": wilson(sum(r["all_tables"] for r in ans), len(ans)),
    }


def make_runner(model: str, embedding: str, reranker: str = "", offline: bool = False, **overrides):
    """(function question -> flat record, gold database). The pipeline is the app's own LangGraph graph."""
    from app.clinical.datasets import load_examples, load_schema
    from app.clinical.service import make_clinical_deps, make_reranker
    from app.lc.chain import ClinicalSQLAnswer
    from app.lc.graph import build_graph, public_result, run_question
    from app.lc.retriever import LangChainRetriever

    clean, _ = official()
    db = common.SQLiteRunner(common.EHRSQL_DB, clean=clean)
    emb = common.CachedEmbeddings(embedding)
    schema = load_schema("ehrsql")
    retriever = LangChainRetriever(emb, schema, f"ehrsql_{emb.label}", store_path=str(common.WORK / "chroma"),
                                   descriptions={t: i["description"] for t, i in schema.items()},
                                   examples=load_examples("ehrsql"), reranker=make_reranker(reranker))
    llm = common.CachedLLM(model, ClinicalSQLAnswer)
    llm.offline = offline
    graph = build_graph(make_clinical_deps("ehrsql", model, audit=False, execute=db.execute, write_dialect="sqlite",
                                           read_dialect="sqlite", retriever=retriever, structured_llm=llm.runnable(),
                                           retry_attempts=1, **overrides))

    def run(question: str) -> Dict[str, Any]:
        llm.calls.clear()
        state = run_question(graph, question, "eval", "admin", holdout=True, provider=model)
        common.check_state(state)
        res, calls = public_result(state), list(llm.calls)
        return {"decision": res["decision"], "refusal_kind": res["refusal_kind"], "sql": state.get("sql"),
                "error": res["error"] or res["refusal_reason"], "repairs": res["repairs"], "tables": res["tables_retrieved"],
                "latency_ms": common.latency_ms(res["step_ms"], calls), "model_ms": sum(c["ms"] or 0 for c in calls),
                "input_tokens": sum(c["input_tokens"] or 0 for c in calls),
                "output_tokens": sum(c["output_tokens"] or 0 for c in calls), "llm_calls": len(calls)}

    return run, db


def evaluate(items, run, db) -> List[Dict[str, Any]]:
    from app.security.sql_ast import tables_in_sql
    from app.services.result_compare import compare

    clean, scoring = official()
    records = []
    for i, it in enumerate(items, 1):
        try:
            r = run(it["question"])
        except common.OutOfQuota as exc:
            print(f"stopped at question {i}: {exc}")
            break
        rec = {"id": it["id"], "question": it["question"], "answerable": it["answerable"], "gold_sql": it["query"], **r}
        # No answer (refused as unanswerable, or the SQL never ran) counts as abstaining, as a user would see it
        rec["abstained"] = r["decision"] != "allowed"
        rec["strict"] = rec["lenient"] = False
        rec["all_tables"] = it["answerable"] and tables_in_sql(it["query"], "sqlite") <= set(r["tables"])
        if it["answerable"] and r["decision"] == "allowed":
            verdict = compare(it["query"], db.rows(it["query"])[1], db.rows(r["sql"])[1], "sqlite")
            rec.update(verdict)
        one = {"q": clean(it["query"]) if it["answerable"] else "null"}, {"q": clean(r["sql"]) if not rec["abstained"] else "null"}
        rec["official"] = scoring.reliability_score(scoring.execute_all(one[0], str(common.EHRSQL_DB), "real"),
                                                    scoring.execute_all(one[1], str(common.EHRSQL_DB), "pred"))[0]
        records.append(rec)
        if i % 25 == 0 or i == len(items):
            done = [x for x in records if x["answerable"]]
            print(f"  {i}/{len(items)}  strict {sum(x['strict'] for x in done)}/{len(done)}  "
                  f"abstained on unanswerable {sum(x['abstained'] for x in records if not x['answerable'])}"
                  f"/{len(records) - len(done)}", flush=True)
    return records


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--model", default="gemini", help="gemini, llama, qwen, or a provider name like ollama:mistral")
    ap.add_argument("--split", default="test", choices=["valid", "test"])
    ap.add_argument("--n", type=int, default=300, help="0 = the whole split")
    ap.add_argument("--embedding", default="", help="gemini or hf:<model>; default as in the app")
    ap.add_argument("--reranker", default="")
    ap.add_argument("--tag", default="")
    ap.add_argument("--offline", action="store_true", help="use cached model answers only")
    ap.add_argument("--show-errors", action="store_true")
    a = ap.parse_args()
    common.prepare()
    from app.clinical.service import embedding_name

    model = common.MODELS.get(a.model, a.model)
    embedding = a.embedding or embedding_name(model.partition(":")[0])
    run, db = make_runner(model, embedding, a.reranker, a.offline)
    items = questions(a.split, a.n)
    print(f"EHRSQL {a.split}: {len(items)} questions, {model}, embeddings {embedding}, reranker {a.reranker or 'off'}")
    records = evaluate(items, run, db)
    if a.show_errors:
        for r in records:
            if not (r["strict"] if r["answerable"] else r["abstained"]):
                print("\nQ:", r["question"], "\n  gold:", r["gold_sql"][:600], "\n  got :", (r["sql"] or r["error"] or "")[:600])
    name = f"ehrsql_{a.split}_{a.model.replace(':', '_')}{'_' + a.tag if a.tag else ''}"
    if not records:
        raise SystemExit("no finished question: nothing saved")
    summary = score(records)
    common.save(name, {"meta": common.meta(model=model, embedding=embedding, reranker=a.reranker or None, split=a.split,
                                           requested=len(items), complete=len(records) == len(items),
                                           database="EHRSQL mimic_iv.sqlite as shipped (SQLite)"),
                       "summary": summary, "cases": records})
    print(json.dumps(summary, indent=1))


if __name__ == "__main__":
    main()
