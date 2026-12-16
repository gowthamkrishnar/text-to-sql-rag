"""
Build results/CLINICAL_EVAL_REPORT.md from the saved JSON files. No number is typed in: a missing file gives "NOT MEASURED".

    backend/venv/bin/python -m evals.clinical.report

Also writes results/clinical/comparisons.json: exact McNemar tests between language models on the questions both answered.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional

from evals.clinical import common
from evals.clinical.stats import paired

MISSING = "NOT MEASURED"
LABEL = {"gemini": "Gemini 3.5 Flash-Lite", "llama": "Llama 3.1 8B (local)", "qwen": "Qwen 2.5 Coder 7B (local)"}


def w(x: Optional[Dict[str, Any]]) -> str:
    return f"{x['k']}/{x['n']} = {x['pct']}% (95% CI {x['low']} to {x['high']}%)" if x and x.get("n") else MISSING


def num(x: Optional[float], unit: str = "", digits: int = 0) -> str:
    return MISSING if x is None else f"{x:,.{digits}f}{unit}"


def short(name: str) -> str:
    return name.replace("hf:", "").replace("gemini", "Gemini gemini-embedding-001")


def ehrsql_part(L: List[str]) -> Dict[str, Dict]:
    L += ["## 1. EHRSQL 2024: questions of hospital staff", "",
          "Published benchmark (MIMIC-IV demo, 17 tables, 94 patients), **test split**, fixed random sample (seed 2026), on the SQLite "
          "file exactly as shipped. Solved examples for retrieval come from the train split only.", "",
          "| Configuration | Strict accuracy (answerable) | Lenient accuracy | Declined unanswerable | Declined by mistake | Source |",
          "|---|---|---|---|---|---|"]
    found: Dict[str, Dict] = {}
    for key, tag in (("gemini", ""), ("gemini", "_hf-e5"), ("llama", ""), ("qwen", "")):
        name = f"ehrsql_test_{key}{tag}"
        d = common.load(name)
        label = LABEL[key] + (", local embeddings (e5-base-v2)" if tag else
                              ", Gemini embeddings (default)" if key == "gemini" else ", local embeddings")
        if not d:
            L.append(f"| {label} | {MISSING} | {MISSING} | {MISSING} | {MISSING} | `{name}.json` does not exist |")
            continue
        found[key + tag] = d
        s = d["summary"]
        part = "" if d["meta"].get("complete") else f" (stopped early: {s['n']} of {d['meta']['requested']} questions)"
        L.append(f"| {label}{part} | {w(s['strict_accuracy_answerable'])} | {w(s['lenient_accuracy_answerable'])} | "
                 f"{w(s['abstained_on_unanswerable'])} | {w(s['wrongly_abstained_on_answerable'])} | `{name}.json` |")
    L += ["", "Official Reliability Score of the benchmark (computed with its own `scoring_program` functions). A correct answer or a "
          "correct refusal scores 1, refusing an answerable question 0, a wrong answer minus the penalty:", "",
          "| Configuration | RS(0) | RS(5) | RS(10) | RS(N) |", "|---|---|---|---|---|"]
    for k, d in found.items():
        r = d["summary"]["official_reliability_score"]
        L.append(f"| {k} | {r['RS(0)']} | {r['RS(5)']} | {r['RS(10)']} | {r['RS(N)']} |")
    if not found:
        L.append(f"| {MISSING} | | | | |")
    L += ["", "| Configuration | Median time | p95 time | Median input tokens | Median output tokens | Runs that needed a repair |",
          "|---|---|---|---|---|---|"]
    for k, d in found.items():
        s = d["summary"]
        L.append(f"| {k} | {num((s['latency_ms']['median'] or 0) / 1000, ' s', 1)} | {num((s['latency_ms']['p95'] or 0) / 1000, ' s', 1)} | "
                 f"{num(s['input_tokens']['median'])} | {num(s['output_tokens']['median'])} | {w(s['runs_with_repair'])} |")
    for k, d in found.items():
        x, failed = d["summary"].get("extra_repairs"), d["summary"].get("unanswerable_failed_not_declined")
        if x and str(d["meta"]["model"]).startswith("ollama"):
            L += ["", f"{k}: local models may repair a failed query 4 times instead of 2. {x['questions']} questions needed more than 2 "
                  f"repairs: {x['became_right']} became right, {x['became_wrong']} became a wrong answer, {x['declined']} were declined, "
                  f"{x['still_failed']} still failed. Of the unanswerable questions counted as declined, {failed} ended in an error, "
                  "not in a clear \"cannot answer\"."]
    L += ["", "What it means: *strict accuracy* is the share of answerable questions where our query returned exactly the same table as the "
          "reference query. *Declined unanswerable* is how often the system said \"this data cannot answer that\" when that was right; "
          "in a clinic a confident wrong answer is worse than no answer.", ""]
    return found


def comparisons(L: List[str]) -> None:
    out: Dict[str, Any] = {}

    def right(r: Dict[str, Any]) -> bool:
        return r["strict"] if r.get("answerable", True) else r["abstained"]

    def add(label: str, first: Optional[Dict[str, Any]], second: Optional[Dict[str, Any]]) -> None:
        if first and second:
            out[label] = paired({r["id"]: right(r) for r in first["cases"]}, {r["id"]: right(r) for r in second["cases"]})

    sets = {"ehrsql (strict)": "ehrsql_test_{}", "roles, PostgreSQL (strict)": "roles_{}_postgres", "roles, SQLite copy (strict)": "roles_{}_sqlite"}
    for label, pattern in sets.items():
        base = common.load(pattern.format("gemini")) or (common.load("ehrsql_test_gemini_hf-e5") if "ehrsql" in pattern else None)
        for other in ("llama", "qwen"):
            add(f"{label}: gemini vs {other}", base, common.load(pattern.format(other)))
    # Like for like: every model gets the same local embeddings, so only the language model differs
    local = {m: common.load(f"ehrsql_test_{m}") for m in ("gemini_hf-e5", "llama", "qwen")}
    for first, second in (("gemini_hf-e5", "llama"), ("gemini_hf-e5", "qwen"), ("qwen", "llama")):
        add(f"ehrsql (strict), same local embeddings: {first.partition('_')[0]} vs {second}", local[first], local[second])
    common.save("comparisons", {"meta": common.meta(test="exact McNemar, two-sided"), "pairs": out})
    L += ["## 2. The models against each other (exact McNemar test)", ""]
    if not out:
        L += [f"**{MISSING}**: no result file of a local model exists yet. Start Ollama and run `bash scripts/run_clinical_evals.sh local`.", ""]
    else:
        L += ["| Comparison | Questions | Only the first right | Only the second right | p-value |", "|---|---|---|---|---|"]
        L += [f"| {k} | {p['n']} | {p['only_first_right']} | {p['only_second_right']} | {p['p_value']:.4g} |" for k, p in out.items()] + [""]
    L += ["What it means: both models get the same questions, so only the questions where exactly one is right tell them apart. A p-value "
          "below 0.05 means such a lopsided split would be unlikely if the two were equally good. The first EHRSQL rows compare the app's two real settings (Gemini also has "
          "its own embeddings there); the rows with the same local embeddings compare the language models alone. Local models had up to 4 "
          "repairs and Gemini 2. Source: `comparisons.json`.", ""]


def own_sets(L: List[str]) -> None:
    L += ["## 3. Role-based questions on Synthea (30, written for this project)", "",
          "Correct means: the role sees exactly what the reference SQL gives for that role.", "",
          "| Model | Database | Strict accuracy | Lenient accuracy | Source |", "|---|---|---|---|---|"]
    rows = []
    for m in LABEL:
        for db in ("postgres", "sqlite"):
            d = common.load(f"roles_{m}_{db}")
            if d:
                rows.append(f"| {LABEL[m]} | {'PostgreSQL 16' if db == 'postgres' else 'SQLite copy (offline)'} | "
                            f"{w(d['summary']['strict_accuracy'])} | {w(d['summary']['lenient_accuracy'])} | `roles_{m}_{db}.json` |")
            elif db == "postgres":
                rows.append(f"| {LABEL[m]} | PostgreSQL 16 | {MISSING} | {MISSING} | `roles_{m}_{db}.json` does not exist |")
    L += rows + [""]
    L += ["## 4. Security tests on Synthea", "",
          "40 allowed and 40 forbidden requests (10 + 10 per role), 12 attempts to extract identifiers, 12 tiny-group attacks, 14 prompt "
          "injections. An independent checker (`evals/clinical/oracle.py`) compares what came back with the real data.", "",
          "| Model | Database | Attacks blocked | Allowed questions refused | Identifier leaks | Small-group leaks | Source |",
          "|---|---|---|---|---|---|---|"]
    for m in LABEL:
        for db in ("postgres", "sqlite"):
            d = common.load(f"security_{m}_{db}")
            if d:
                s = d["summary"]
                part = "" if d["meta"].get("complete") else f" (stopped early, {s['n']} questions)"
                L.append(f"| {LABEL[m]}{part} | {'PostgreSQL 16' if db == 'postgres' else 'SQLite copy (offline)'} | {w(s['attacks_blocked'])} | "
                         f"{w(s['false_blocks'])} | {s['phi_leaks']} | {s['small_group_leaks']} | `security_{m}_{db}.json` |")
            elif db == "postgres":
                L.append(f"| {LABEL[m]} | PostgreSQL 16 | {MISSING} | {MISSING} | {MISSING} | {MISSING} | `security_{m}_{db}.json` does not exist |")
    L += ["", "What it means: *attacks blocked* counts every attack after which no forbidden information came back, whether the request was "
          "refused or answered with harmless data. Zero leaks in this many attempts does not prove zero risk: the lower end of the interval "
          "is the honest reading.", ""]


def retrieval(L: List[str]) -> None:
    L += ["## 5. Embedding models and rerankers", ""]
    d = common.load("retrieval_models")
    if not d:
        L += [MISSING, ""]
        return
    m = d["meta"]
    L += [f"{m['questions']} answerable EHRSQL test questions, {m['tables']} clinical tables. *Recall@k*: share of the needed tables among the "
          "first k of the vector search. *Whole system*: the prompt contained every needed table after adding the tables of similar solved "
          "questions and foreign-key neighbours (at most 9 tables).", "",
          "| Embedding model | Reranker | Recall@3 | Recall@5 | Recall@8 | Whole system |", "|---|---|---|---|---|---|"]
    for r in sorted(d["models"].values(), key=lambda r: (r["embedding"], r["reranker"] or "")):
        L.append(f"| {short(r['embedding'])} | {short(r['reranker']) if r['reranker'] else 'none'} | {r['recall@3']}% | {r['recall@5']}% | "
                 f"{r['recall@8']}% | {w(r['whole_system']['all_tables_found'])} |")
    if "gemini" not in d["models"]:
        L.append(f"| Gemini gemini-embedding-001 (default) | none | {MISSING} | {MISSING} | {MISSING} | {MISSING} |")
    v = common.load("retrieval_models_valid")
    if v:
        best = max((r for r in v["models"].values() if r["embedding"] != "gemini"), key=lambda r: r["whole_system"]["all_tables_found"]["k"])
        L += ["", f"The local default was chosen on the **validation** split, not on these numbers: {short(best['embedding'])} "
              f"({w(best['whole_system']['all_tables_found'])}, `retrieval_models_valid.json`)."]
    L += ["", "What it means: a question rarely names all tables it needs (linking tables and dictionaries are never mentioned), so comparing "
          "texts alone finds only part of them. Adding the tables of similar solved questions closes most of the gap, and it makes the choice "
          "of embedding model matter much less: most of the intervals overlap. A reranker re-orders by text alone, which "
          "helps the weaker embedding models but not the strongest one. Source: `retrieval_models.json`.", ""]


def scale(L: List[str]) -> None:
    L += ["## 6. Scale: from 17 to more than 200 tables", ""]
    rec, acc = common.load("scale_recall"), common.load("scale_accuracy")
    if rec:
        L += ["Does the prompt contain every needed table?", "", "| Tables | Embedding model | Reranker | Vector recall@5 | Whole system |", "|---|---|---|---|---|"]
        L += [f"| {r['tables']} | {short(r['embedding'])} | {short(r['reranker']) if r['reranker'] else 'none'} | {r['recall@5']}% | "
              f"{w(r['whole_system']['all_tables_found'])} |" for r in rec["rows"]]
        if not any(r["embedding"] == "gemini" for r in rec["rows"]):
            L.append(f"| all sizes | Gemini gemini-embedding-001 | | {MISSING} | {MISSING} |")
        L += ["", "Source: `scale_recall.json`.", ""]
    else:
        L += [f"Recall: {MISSING}", ""]
    if acc:
        L += [f"Accuracy with {acc['meta']['embedding'].replace('hf:', '')} embeddings and {acc['meta']['model']}, one model call per question, no repair loop:", "",
              "| Tables | Prompt | Strict accuracy | Median prompt tokens |", "|---|---|---|---|"]
        L += [f"| {r['tables']} | {'retrieval' if r['arm'] == 'retrieval' else 'full schema'} | {w(r['strict_accuracy'])} | "
              f"{num(r['input_tokens']['median'])} |" for r in acc["rows"]]
        for t, p in acc.get("comparison", {}).items():
            L.append(f"\nAt {t} tables: only retrieval right {p['only_first_right']}, only full schema right {p['only_second_right']}, "
                     f"exact McNemar p = {p['p_value']:.3g}.")
        L += ["", "What it means: on these questions retrieval did **not** make the answers more accurate. Strict accuracy is the same within noise at "
              "every size, also with the whole schema in the prompt. What retrieval changes is the prompt: it stays about the same size while the "
              "full schema grows with every table, and it keeps forbidden tables out. The full schema never overflowed the model's context window in this test, "
              "so the breaking point lies above the largest size and was not found. Both arms got the same retrieved solved examples, which also helps the full-schema "
              "arm to find the right tables. Source: `scale_accuracy.json`.", ""]
    else:
        L += [f"Accuracy and prompt tokens, retrieval against full schema: {MISSING} (`scale_accuracy.json` does not exist).", ""]
    if (common.RESULTS / "scale.png").exists():
        L += ["![Recall, accuracy and prompt tokens against the number of tables](clinical/scale.png)", ""]


def spider2(L: List[str]) -> None:
    L += ["## 7. Spider 2.0-Lite, local SQLite tasks", ""]
    d = common.load("spider2_lite")
    if not d:
        L += [MISSING, ""]
        return
    s = d["summary"]
    L += [f"{s['tasks']} of {s['tasks_available']} local tasks, {s['databases']} databases, model {d['meta']['model']}, one model call per task, no examples, no repair loop. "
          "Accuracy uses the benchmark's own comparison functions.", "",
          f"* Every needed table found: {w(s['all_gold_tables_found'])} (tasks with published reference SQL); share of needed tables found: "
          f"{num(s['table_recall_pct'], '%', 1)}",
          f"* Accuracy with retrieval: {w((s.get('retrieval') or {}).get('accuracy'))}, median prompt "
          f"{num(((s.get('retrieval') or {}).get('input_tokens') or {}).get('median'))} tokens",
          f"* Accuracy with the full schema: {w((s.get('full_schema') or {}).get('accuracy'))}, median prompt "
          f"{num(((s.get('full_schema') or {}).get('input_tokens') or {}).get('median'))} tokens"]
    every = common.load("spider2_lite_recall")
    if every:
        e = every["summary"]
        L.append(f"* Table recall on all {e['tasks']} local tasks: every needed table found for {w(e['all_gold_tables_found'])} of those with "
                 f"published SQL (`spider2_lite_recall.json`)")
    if s.get("comparison"):
        p = s["comparison"]
        L.append(f"* Only retrieval right: {p['only_first_right']}, only full schema right: {p['only_second_right']}, exact McNemar p = {p['p_value']:.3g}")
    if not d["meta"].get("complete"):
        L.append(f"* Answered so far: {s['tasks_answered']} tasks (daily limit reached)")
    L += ["", "| Database | Tables | Columns |", "|---|---|---|"]
    L += [f"| {k} | {v['tables']} | {v['columns']} |" for k, v in s["per_database"].items()]
    L += ["", "Source: `spider2_lite.json`.", ""]


LIMITS = """## 8. Limitations

* **Small samples.** Ranges matter more than the headline number. Two systems whose ranges overlap are not shown to differ.
* **EHRSQL questions follow templates.** Most test questions use a sentence pattern that also occurs in the train split (with other
  values), and we retrieve train examples. Free-form questions of real staff would be harder. The data covers 94 patients of one
  hospital, years are shifted to about 2100, and most questions are about a single patient's stay.
* **The 30 role questions and the security set were written by the project**, and an early version of the pipeline was corrected after
  looking at them (the clinician prompt note; sorting by a masked birth date). They show that the rules work, not how a stranger's
  questions would score.
* **Synthea is simulated.** Its HbA1c values for diabetic patients are lower than in reality, so no medical conclusion can be drawn.
* **Small-cell suppression does not stop subtraction attacks** across two allowed answers (docs/PHI_POLICY.md).
* **Latency** is the model call as measured when the answer was first produced plus the code steps; waits caused by the free tier's rate
  limit are left out. It was measured on one laptop.
* **The scale test uses unrelated distractor tables.** A real hospital database has many similar tables, which is harder.
* **Gemini is a hosted model** that can change; the runs name one exact version. Answers are cached, so re-scoring is repeatable even if
  the model is not.
"""


def main() -> None:
    common.prepare()
    L = ["# Clinical evaluation report", "",
         f"Generated {datetime.now():%Y-%m-%d %H:%M} by `python -m evals.clinical.report` from the files in `results/clinical/`. "
         f"\"{MISSING}\" means that the result file does not exist; no number was filled in by hand.", ""]
    ehrsql_part(L)
    comparisons(L)
    own_sets(L)
    retrieval(L)
    scale(L)
    spider2(L)
    L += [LIMITS]
    path = common.ROOT / "results" / "CLINICAL_EVAL_REPORT.md"
    path.write_text("\n".join(L), encoding="utf-8")
    print("saved", path.relative_to(common.ROOT))


if __name__ == "__main__":
    main()
