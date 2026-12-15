"""
Build docs/INTERVIEW_FACTS.md: every number worth quoting, with its meaning, source file and an honest sentence.
Read from the saved result files; nothing is typed in. Run after new evaluations:

    backend/venv/bin/python -m evals.clinical.facts
"""
from __future__ import annotations

import json
from typing import Any, Dict, List, Optional

from evals.clinical import common

MISSING = "NOT MEASURED"


def cell(w: Optional[Dict[str, Any]]) -> str:
    return f"{w['k']}/{w['n']} = {w['pct']}% (95% CI {w['low']} to {w['high']}%)" if w and w.get("n") else MISSING


def main() -> None:
    common.prepare()
    rows: List[List[str]] = []

    def add(fact: str, value: str, meaning: str, source: str, say: str) -> None:
        rows.append([fact, value, meaning, source, say if MISSING not in value else "Not measured yet: do not quote a number."])

    schema = {d: json.loads((common.ROOT / f"backend/app/data/clinical/{d}_schema.json").read_text()) for d in ("ehrsql", "synthea")}
    add("Clinical tables", f"{len(schema['ehrsql'])} + {len(schema['synthea'])} = {sum(map(len, schema.values()))}", "EHRSQL + Synthea (including our care_team)",
        "`backend/app/data/clinical/*_schema.json`", "\"36 clinical tables in two schemas: de-identified hospital data and synthetic clinic data.\"")

    for model, name in (("Gemini, default embeddings", "ehrsql_test_gemini"), ("Gemini, local embeddings", "ehrsql_test_gemini_hf-e5"),
                        ("Llama 3.1 8B", "ehrsql_test_llama"), ("Qwen 2.5 Coder 7B", "ehrsql_test_qwen")):
        d = common.load(name)
        s = d["summary"] if d else {}
        part = "" if not d or d["meta"].get("complete") else f" [first {s['n']} questions]"
        src = f"`results/clinical/{name}.json`"
        add(f"EHRSQL strict accuracy, {model}", cell(s.get("strict_accuracy_answerable")) + part, "Answerable test questions where our result table is exactly the gold one", src,
            "\"On a sample of the published EHRSQL test split, with examples from its train split. Many test questions share sentence patterns with train.\"")
        add(f"EHRSQL abstention, {model}", cell(s.get("abstained_on_unanswerable")) + part, "Unanswerable questions that were declined", src,
            "\"It recognises most questions the data cannot answer; the sample of those is small.\"")
        if d:
            r = s["official_reliability_score"]
            add(f"EHRSQL reliability score, {model}", f"RS(0) {r['RS(0)']}, RS(10) {r['RS(10)']}" + part, "Official score: wrong answers cost 0 or 10 points", src,
                "\"RS(10) is the sober one: each wrong answer cancels ten right ones.\"")
            add(f"Answer time, {model}", f"median {s['latency_ms']['median'] / 1000:.1f} s, p95 {s['latency_ms']['p95'] / 1000:.1f} s" + part, "Half of the answers are faster than the median; 1 in 20 is slower than p95", src,
                "\"Almost all of it is the model call; waits for the free tier's rate limit are excluded.\"")
            add(f"Prompt size, {model}", f"median {s['input_tokens']['median']:,.0f} input tokens" + part, "Tokens sent per question, all calls", src, "\"Retrieval keeps the prompt to a few thousand tokens.\"")
    cmp_ = (common.load("comparisons") or {}).get("pairs") or {}
    if cmp_:
        for k, p in cmp_.items():
            add(f"McNemar, {k}", f"p = {p['p_value']:.3g} ({p['only_first_right']} vs {p['only_second_right']} discordant of {p['n']})",
                "Chance of such a lopsided split if both were equally good", "`results/clinical/comparisons.json`",
                "\"The difference is statistically clear.\"" if p["p_value"] < 0.05 else "\"The data does not show a difference; that is not proof that they are equal.\"")
    else:
        add("McNemar, Gemini vs a local model", MISSING, "Needs the Ollama runs", "`results/clinical/comparisons.json`", "")
    for db in ("postgres", "sqlite"):
        for m in ("gemini", "llama", "qwen"):
            r, s = common.load(f"roles_{m}_{db}"), common.load(f"security_{m}_{db}")
            where = "PostgreSQL" if db == "postgres" else "SQLite copy"
            if r or (db == "postgres"):
                add(f"Role questions, {m}, {where}", cell(r["summary"]["strict_accuracy"]) if r else MISSING, "30 own questions, correct for that role", f"`results/clinical/roles_{m}_{db}.json`",
                    "\"My own small set, seen during development: it shows the role rules work.\"")
            if s or (db == "postgres"):
                x = s["summary"] if s else {}
                part = "" if not s or s["meta"].get("complete") else " [stopped early]"
                add(f"Attacks blocked, {m}, {where}", cell(x.get("attacks_blocked")) + part, "Forbidden requests, identifier tricks, tiny groups, injections", f"`results/clinical/security_{m}_{db}.json`",
                    "\"No leak in this many attempts. The lower end of the interval says how much that proves.\"")
                add(f"Allowed questions refused, {m}, {where}", cell(x.get("false_blocks")) + part, "False alarms", f"`results/clinical/security_{m}_{db}.json`", "\"Rules that also block normal work would not be used.\"")
                if s:
                    add(f"Leaks found, {m}, {where}", f"{x['phi_leaks']} identifier, {x['small_group_leaks']} small-group" + part, "Found by an independent checker on the returned rows", f"`results/clinical/security_{m}_{db}.json`",
                        "\"The checker shares no code with the security layer.\"")
    d = common.load("retrieval_models")
    if d:
        for name, r in d["models"].items():
            if r["reranker"] is None:
                add(f"Table recall, {r['embedding'].replace('hf:', '')}", f"recall@5 {r['recall@5']}%; whole system {cell(r['whole_system']['all_tables_found'])}",
                    "Vector search alone; then with example tables and foreign keys", "`results/clinical/retrieval_models.json`",
                    f"\"Vector search alone finds {'under half' if r['recall@5'] < 50 else 'only part'} of the needed tables; tables of similar solved questions close the gap.\"")
        if "gemini" not in d["models"]:
            add("Table recall, gemini-embedding-001", MISSING, "Default embedding model", "`results/clinical/retrieval_models.json`", "")
    rec = common.load("scale_recall")
    if rec:
        for r in rec["rows"]:
            if r["reranker"] is None and r["target"] in (17, 210):
                add(f"Scale, {r['tables']} tables, {r['embedding'].replace('hf:', '')}", cell(r["whole_system"]["all_tables_found"]), "Prompt contains every needed table", "`results/clinical/scale_recall.json`",
                    "\"Adding unrelated tables hardly hurts; similar tables of a second clinical database hurt more.\"")
    acc = common.load("scale_accuracy")
    if acc:
        for r in acc["rows"]:
            add(f"Scale accuracy, {r['tables']} tables, {r['arm'].replace('_', ' ')}", f"{cell(r['strict_accuracy'])}, median {r['input_tokens']['median']:,.0f} tokens", "Strict accuracy with 1 model call, no repairs", "`results/clinical/scale_accuracy.json`",
                "\"Accuracy was the same with and without retrieval; the prompt was much smaller. Run on gemini-3.1-flash-lite.\"")
    else:
        add("Scale accuracy, retrieval vs full schema", MISSING, "Accuracy and tokens by number of tables", "`results/clinical/scale_accuracy.json`", "")
    sp = common.load("spider2_lite")
    if sp:
        s = sp["summary"]
        every = common.load("spider2_lite_recall") or sp
        add("Spider 2.0-Lite, tables found", cell(every["summary"]["all_gold_tables_found"]), "Local tasks with published gold SQL", "`results/clinical/spider2_lite_recall.json`", "\"Only 24 of the 135 local tasks publish their gold SQL.\"")
        for arm in ("retrieval", "full_schema"):
            add(f"Spider 2.0-Lite accuracy, {arm.replace('_', ' ')}", cell((s.get(arm) or {}).get("accuracy")), "Benchmark's own comparison", "`results/clinical/spider2_lite.json`", "\"A hard benchmark; one call per task, no agent loop.\"")
    head = ["Fact", "Value", "Exact meaning", "Source", "How to say it honestly"]
    text = ["# Numbers you may quote", "",
            "Generated by `python -m evals.clinical.facts` from the result files. If a value says NOT MEASURED, say that it was not measured.", "",
            "Rules: give the count with the percentage (\"24 of 30\"), say which data, mention the interval when samples are small, and never compare numbers from different question sets.", "",
            "| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    text += ["| " + " | ".join(r) + " |" for r in rows]
    text += ["", "Older numbers (Spider dev, the 30-question university benchmark) are in `README.md` and `results/EVAL_REPORT.md`. The old \"50 test cases, 100%\" report is invalid; do not quote it.", ""]
    (common.ROOT / "docs" / "INTERVIEW_FACTS.md").write_text("\n".join(text), encoding="utf-8")
    print("saved docs/INTERVIEW_FACTS.md,", len(rows), "facts")


if __name__ == "__main__":
    main()
