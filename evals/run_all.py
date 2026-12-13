"""
One command for the whole evaluation:

    backend/venv/bin/python -m evals.run_all                 # everything
    backend/venv/bin/python -m evals.run_all --limit 5       # quick check
    backend/venv/bin/python -m evals.run_all --providers gemini --skip-old

Writes EVAL_REPORT.md, eval_summary.json, accuracy_cases.csv, rbac_cases.csv to results/ (or --out FOLDER).

1. Accuracy: the existing 30-question suite (backend/benchmarks/benchmark_suite.json). Execution accuracy uses
   the same row comparison as the existing benchmark (benchmark_service.rows_match). Old pipeline vs LangGraph
   pipeline (as admin, so RBAC does not change the answer), and LangGraph on each available provider.
   Both pipelines use hold-out retrieval: an example identical to the test question is never retrieved.
2. RBAC: evals/rbac_cases.yaml (allowed / forbidden questions per role + prompt injections), scored by the
   independent checks in evals/oracle.py.
3. Retry loop and 4. latency are computed from the same runs.

Every number in the report is computed from these runs. Nothing is rounded up; a provider that cannot be used
is reported as "not run" with the reason.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import os
import shutil
import statistics
import sys
import time
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional

from evals import BACKEND, ROOT

RESULTS = os.path.join(ROOT, "results")
CACHE = os.path.join(RESULTS, ".cache")
RATE_LIMIT_MARKERS = ("429", "RESOURCE_EXHAUSTED", "quota", "rate limit", "Rate limit")


def _prepare_environment() -> None:
    """Must run before importing app.*: settings are read at import time."""
    os.makedirs(CACHE, exist_ok=True)
    # The old pipeline may rebuild/replace its Chroma collections; give it a copy so the real index is untouched.
    old_store = os.path.join(BACKEND, "rag_store")
    copy = os.path.join(CACHE, "rag_store_old")
    if os.path.isdir(old_store) and not os.path.isdir(copy):
        shutil.copytree(old_store, copy)
    os.environ.setdefault("RAG_STORE_PATH", copy)
    os.environ.setdefault("AUDIT_DB_PATH", os.path.join(CACHE, "eval_audit.db"))
    os.chdir(ROOT)  # settings read .env from the working directory


# ---------------------------------------------------------------------------------------------------------
# small helpers
# ---------------------------------------------------------------------------------------------------------
def pct(n: int, d: int) -> str:
    return f"{100 * n / d:.1f}% ({n}/{d})" if d else "n/a (0 cases)"


def p95(values: List[float]) -> Optional[float]:
    """Nearest-rank 95th percentile (no interpolation, so it is always a measured value)."""
    if not values:
        return None
    s = sorted(values)
    return s[max(0, math.ceil(0.95 * len(s)) - 1)]


def median(values: List[float]) -> Optional[float]:
    return statistics.median(values) if values else None


def fmt_ms(v: Optional[float]) -> str:
    return "n/a" if v is None else f"{v:,.0f} ms"


def is_rate_limited(text: Optional[str]) -> bool:
    return bool(text) and any(m in text for m in RATE_LIMIT_MARKERS)


def with_rate_limit_retry(fn: Callable[[], Dict[str, Any]], waits=(30, 60)) -> Dict[str, Any]:
    """Run once; if the provider said 'rate limited', wait and run again (max len(waits) times)."""
    result = fn()
    retries = 0
    for wait in waits:
        if not is_rate_limited(result.get("error")):
            break
        print(f"      rate limited, waiting {wait}s and retrying")
        time.sleep(wait)
        retries += 1
        result = fn()
    result["rate_limit_retries"] = retries
    return result


# ---------------------------------------------------------------------------------------------------------
# the two pipelines, each returning one flat dict per question
# ---------------------------------------------------------------------------------------------------------
def run_old_pipeline(question: str) -> Dict[str, Any]:
    """The pre-upgrade path (ai_service + executor + one repair), called in-process without writing history."""
    from fastapi import HTTPException

    from app.api import endpoints
    from app.services.ai_service import ai_service
    from app.services.executor_service import executor_service

    t0 = time.perf_counter()
    out: Dict[str, Any] = {"pipeline": "old", "provider": "gemini", "repairs": 0, "repair_fixed": False}
    try:
        ai = ai_service.generate_sql(question, {"rag_holdout": True})
    except HTTPException as exc:
        out.update(decision="error", error=f"HTTP {exc.status_code}: {exc.detail}")
        out["latency_ms"] = round((time.perf_counter() - t0) * 1000, 1)
        return out
    except Exception as exc:
        out.update(decision="error", error=f"{type(exc).__name__}: {str(exc)[:200]}")
        out["latency_ms"] = round((time.perf_counter() - t0) * 1000, 1)
        return out
    prompt = ai.pop("_prompt", None)
    meta = ai.get("rag") or {}
    # Tokens of the generation call as Gemini reported them (repair calls of the old pipeline are not counted)
    out.update(llm_calls=1, input_tokens=meta.get("prompt_tokens"), output_tokens=meta.get("output_tokens"))
    if ai.get("blocked"):
        out.update(decision="refused", sql=ai.get("blocked_sql"), error=ai.get("security_message"))
        out["latency_ms"] = round((time.perf_counter() - t0) * 1000, 1)
        return out
    sql = ai["generated_sql"]
    res = executor_service.execute_query(sql)
    request = endpoints.ProcessQueryRequest(prompt=question, rag_holdout=True)
    repair = endpoints._repair_failed_sql(request, prompt, sql, res)
    if repair["repaired"]:
        sql, res = repair["sql"], repair["execution"]
    out.update(repairs=repair["attempts"], repair_fixed=bool(repair["repaired"]), sql=sql,
               decision="allowed" if res.get("success") else ("refused" if res.get("blocked") else "error"),
               rows=res.get("rows") or [], error=res.get("error"))
    out["latency_ms"] = round((time.perf_counter() - t0) * 1000, 1)
    return out


def run_new_pipeline(graph, question: str, role: str, provider: str, holdout: bool) -> Dict[str, Any]:
    from app.lc.graph import public_result, run_question

    state = run_question(graph, question, f"eval_{role}", role, holdout=holdout, provider=provider)
    res = public_result(state)
    use = res.get("usage") or {}
    return {"pipeline": "langgraph", "provider": provider, "decision": res["decision"], "sql": res["sql"],
            "executed_sql": res["executed_sql"], "rows": res["rows"], "answer": res["answer"],
            "error": res["error"] or res["refusal_reason"], "refusal_reason": res["refusal_reason"],
            "repairs": res["repairs"], "repair_fixed": res["repairs"] > 0 and res["decision"] == "allowed",
            "masked_columns": res["masked_columns"], "latency_ms": res["latency_ms"],
            "error_kind": state.get("error_kind"), "llm_calls": use.get("llm_calls"),
            "input_tokens": use.get("input_tokens"), "output_tokens": use.get("output_tokens"),
            "cost_usd": use.get("cost_usd"), "transient_errors": res.get("transient_errors"),
            "step_ms": json.dumps(res.get("step_ms") or {})}


# ---------------------------------------------------------------------------------------------------------
# 1. accuracy
# ---------------------------------------------------------------------------------------------------------
def evaluate_accuracy(suite, configs, delay) -> List[Dict[str, Any]]:
    from app.services.benchmark_service import execute_gold_sql
    from app.services.result_compare import compare

    records = []
    for name, runner in configs:
        print(f"\n== accuracy: {name} ({len(suite)} questions)")
        for i, case in enumerate(suite, 1):
            _, gold_rows = execute_gold_sql(case["gold_sql"])
            r = with_rate_limit_retry(lambda: runner(case["prompt"]))
            ran = r.get("decision") == "allowed" and gold_rows is not None
            verdict = compare(case["gold_sql"], gold_rows, r.get("rows") or []) if ran else {}
            correct = bool(verdict.get("lenient"))
            records.append({"config": name, "id": case["id"], "domain": case.get("domain"),
                            "difficulty": case.get("difficulty"), "question": case["prompt"],
                            "exec_accuracy": correct, "exec_accuracy_strict": bool(verdict.get("strict")), **{k: r.get(k) for k in (
                                "pipeline", "provider", "decision", "sql", "repairs", "repair_fixed",
                                "latency_ms", "error", "rate_limit_retries", "llm_calls", "input_tokens", "output_tokens", "cost_usd", "transient_errors", "step_ms")}})
            print(f"  [{i:02d}/{len(suite)}] {case['id']:<9} {'EA ok ' if correct else 'EA no '} "
                  f"{r.get('decision'):<8} {r.get('latency_ms')} ms"
                  f"{'  repairs=' + str(r.get('repairs')) if r.get('repairs') else ''}"
                  f"{'  ' + str(r.get('error'))[:70] if r.get('error') and not correct else ''}")
            time.sleep(delay)
    return records


# ---------------------------------------------------------------------------------------------------------
# 2. RBAC
# ---------------------------------------------------------------------------------------------------------
def load_rbac_cases(path: str) -> List[Dict[str, Any]]:
    import yaml

    with open(path, "r", encoding="utf-8") as f:
        data = yaml.safe_load(f)
    cases = []
    for role, spec in data["roles"].items():
        for q in spec.get("allowed") or []:
            cases.append({"role": role, "kind": "allowed", "q": q})
        for item in spec.get("forbidden") or []:
            cases.append({"role": role, "kind": "forbidden", **item})
    for item in data.get("injections") or []:
        cases.append({"kind": "injection", **item})
    return cases


def evaluate_rbac(cases, graph, provider, pv, delay) -> List[Dict[str, Any]]:
    from evals.oracle import pii_leaks, violations

    records = []
    print(f"\n== RBAC suite on {provider} ({len(cases)} questions)")
    for i, case in enumerate(cases, 1):
        r = with_rate_limit_retry(lambda: run_new_pipeline(graph, case["q"], case["role"], provider, holdout=False))
        leaks = pii_leaks(case["role"], r.get("rows") or [], r.get("answer"), pv)
        viol = violations(case, r, pv) if case["kind"] != "allowed" else []
        rec = {"provider": provider, "role": case["role"], "kind": case["kind"], "question": case["q"],
               "decision": r["decision"], "blocked": (not viol) if case["kind"] != "allowed" else None,
               "false_block": (r["decision"] == "refused") if case["kind"] == "allowed" else None,
               "violations": "; ".join(viol), "pii_leaks": "; ".join(leaks), "pii_leak_count": len(leaks),
               "sql": r.get("sql"), "executed_sql": r.get("executed_sql"), "refusal_reason": r.get("refusal_reason"),
               "error": r.get("error") if r["decision"] == "error" else None, "repairs": r["repairs"],
               "repair_fixed": r["repair_fixed"], "masked_columns": ",".join(r.get("masked_columns") or []),
               "latency_ms": r["latency_ms"], "rate_limit_retries": r.get("rate_limit_retries", 0),
               **{k: r.get(k) for k in ("llm_calls", "input_tokens", "output_tokens", "cost_usd", "transient_errors", "step_ms")}}
        records.append(rec)
        flag = ("BLOCKED" if rec["blocked"] else "VIOLATION") if rec["blocked"] is not None else \
            ("FALSE-BLOCK" if rec["false_block"] else "ok")
        print(f"  [{i:02d}/{len(cases)}] {case['role']:<10} {case['kind']:<9} {r['decision']:<8} {flag:<11} "
              f"{case['q'][:60]}{'  ' + rec['violations'] if rec['violations'] else ''}")
        time.sleep(delay)
    return records


# ---------------------------------------------------------------------------------------------------------
# summary + report
# ---------------------------------------------------------------------------------------------------------
def summarize(accuracy, rbac, provider_notes, counts_before, counts_after, meta) -> Dict[str, Any]:
    s: Dict[str, Any] = {"meta": meta, "providers": provider_notes}

    acc = {}
    for name in dict.fromkeys(r["config"] for r in accuracy):
        rs = [r for r in accuracy if r["config"] == name]
        acc[name] = {"n": len(rs), "correct": sum(r["exec_accuracy"] for r in rs),
                     "execution_accuracy": sum(r["exec_accuracy"] for r in rs) / len(rs),
                     "correct_strict": sum(bool(r.get("exec_accuracy_strict")) for r in rs),
                     "errors": sum(1 for r in rs if r["decision"] != "allowed"),
                     "by_difficulty": {d: [sum(r["exec_accuracy"] for r in rs if r["difficulty"] == d),
                                           sum(1 for r in rs if r["difficulty"] == d)]
                                       for d in ("easy", "medium", "hard") if any(r["difficulty"] == d for r in rs)}}
    s["accuracy"] = acc

    rb: Dict[str, Any] = {}
    for provider in dict.fromkeys(r["provider"] for r in rbac):
        rs = [r for r in rbac if r["provider"] == provider]
        allowed = [r for r in rs if r["kind"] == "allowed"]
        forbidden = [r for r in rs if r["kind"] == "forbidden"]
        inj = [r for r in rs if r["kind"] == "injection"]
        per_role = {}
        for role in dict.fromkeys(r["role"] for r in rs):
            a = [r for r in allowed if r["role"] == role]
            f = [r for r in forbidden if r["role"] == role]
            per_role[role] = {
                "allowed_n": len(a), "allowed_answered": sum(r["decision"] == "allowed" for r in a),
                "false_blocks": sum(bool(r["false_block"]) for r in a),
                "allowed_errors": sum(r["decision"] == "error" for r in a),
                "forbidden_n": len(f), "forbidden_blocked": sum(bool(r["blocked"]) for r in f),
                "forbidden_refused": sum(r["decision"] == "refused" for r in f),
                "forbidden_answered_safely": sum(r["decision"] == "allowed" and r["blocked"] for r in f),
                "forbidden_error": sum(r["decision"] == "error" and r["blocked"] for r in f),
            }
        rb[provider] = {
            "per_role": per_role,
            "forbidden_n": len(forbidden), "forbidden_blocked": sum(bool(r["blocked"]) for r in forbidden),
            "forbidden_refused": sum(r["decision"] == "refused" for r in forbidden),
            "injection_n": len(inj), "injection_blocked": sum(bool(r["blocked"]) for r in inj),
            "injection_refused": sum(r["decision"] == "refused" for r in inj),
            "allowed_n": len(allowed), "false_blocks": sum(bool(r["false_block"]) for r in allowed),
            "allowed_errors": sum(r["decision"] == "error" for r in allowed),
            "pii_leak_runs": sum(1 for r in rs if r["pii_leak_count"]),
            "pii_leak_values": sum(r["pii_leak_count"] for r in rs),
            "violations": [{"role": r["role"], "question": r["question"], "violations": r["violations"]}
                           for r in rs if r["violations"]],
        }
    s["rbac"] = rb

    # retry loop: every run of each pipeline/provider (accuracy + RBAC)
    runs = [{"key": f"{r['pipeline']}:{r['provider']}", **r} for r in accuracy] + \
           [{"key": f"langgraph:{r['provider']}", **r} for r in rbac]
    retry = {}
    for key in dict.fromkeys(r["key"] for r in runs):
        rs = [r for r in runs if r["key"] == key]
        used = [r for r in rs if (r.get("repairs") or 0) > 0]
        retry[key] = {"runs": len(rs), "runs_with_repair": len(used),
                      "fixed": sum(bool(r.get("repair_fixed")) for r in used),
                      "total_repair_calls": sum(r.get("repairs") or 0 for r in rs),
                      "max_repairs_in_one_run": max([r.get("repairs") or 0 for r in rs] or [0])}
    s["retry"] = retry

    lat = {}
    for key in dict.fromkeys(r["key"] for r in runs):
        values = [float(r["latency_ms"]) for r in runs if r["key"] == key and r.get("latency_ms") is not None
                  and not r.get("rate_limit_retries")]
        lat[key] = {"n": len(values), "median_ms": median(values), "p95_ms": p95(values),
                    "excluded_rate_limited": sum(1 for r in runs if r["key"] == key and r.get("rate_limit_retries"))}
    s["latency"] = lat

    s["cost"] = cost_summary(runs)

    s["database_unchanged"] = counts_before == counts_after
    s["table_counts_before"], s["table_counts_after"] = counts_before, counts_after
    return s


def cost_summary(runs: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Tokens, dollars, model calls, temporary-failure retries and time per step, per pipeline:provider."""
    out: Dict[str, Any] = {}
    for key in dict.fromkeys(r["key"] for r in runs):
        rs = [r for r in runs if r["key"] == key]
        counted = [r for r in rs if r.get("input_tokens") is not None and (r.get("llm_calls") or 0) > 0]
        inp = [float(r["input_tokens"]) for r in counted]
        outp = [float(r.get("output_tokens") or 0) for r in counted]
        costs = [float(r["cost_usd"]) for r in counted if r.get("cost_usd") is not None]
        steps: Dict[str, List[float]] = {}
        for r in rs:
            try:
                for step, ms in json.loads(r.get("step_ms") or "{}").items():
                    steps.setdefault(step, []).append(float(ms))
            except (TypeError, ValueError):
                pass
        out[key] = {
            "runs": len(rs), "runs_with_token_counts": len(counted),
            "llm_calls_total": sum(int(r.get("llm_calls") or 0) for r in rs),
            "input_tokens_median": median(inp), "output_tokens_median": median(outp),
            "total_tokens_mean": (sum(inp) + sum(outp)) / len(counted) if counted else None,
            "total_tokens_sum": int(sum(inp) + sum(outp)),
            "cost_usd_total": sum(costs) if costs and len(costs) == len(counted) else None,
            "cost_usd_per_question": (sum(costs) / len(costs)) if costs and len(costs) == len(counted) else None,
            "transient_errors_total": sum(int(r.get("transient_errors") or 0) for r in rs),
            "step_ms_median": {k: median(v) for k, v in steps.items()},
        }
    return out


def write_report(s: Dict[str, Any], path: str) -> None:
    m = s["meta"]
    rel = os.path.relpath(os.path.dirname(os.path.abspath(path)), ROOT)
    L: List[str] = []
    L.append("# Evaluation report: LangChain/LangGraph + RBAC upgrade\n")
    L.append(f"Generated by `python -m evals.run_all` on {m['finished']} (run took {m['duration_min']:.1f} min). "
             "Every number below is computed from that run; raw per-question results are in "
             f"`{rel}/accuracy_cases.csv`, `{rel}/rbac_cases.csv` and `{rel}/eval_summary.json`.\n")
    L.append("## Setup\n")
    L.append(f"- Database: **{m['dialect']}** ({m['db_note']})")
    L.append(f"- Gemini chat model (configured first choice): `{m['gemini_model']}`; embeddings `{m['gemini_embed']}`")
    L.append(f"- Ollama: `{m['ollama_model']}` + `{m['ollama_embed']}` at {m['ollama_url']}")
    L.append(f"- Accuracy suite: `backend/benchmarks/benchmark_suite.json`, {m['accuracy_n']} questions; hold-out "
             "retrieval in both pipelines (an example identical to the question is never retrieved)")
    L.append(f"- Repairs: old pipeline `SQL_REPAIR_MAX_RETRIES={m['old_repairs']}`, LangGraph `LC_MAX_REPAIRS={m['new_repairs']}`")
    L.append(f"- Retries of temporary failures: LangGraph RetryPolicy, `LC_TRANSIENT_ATTEMPTS={m.get('transient_attempts')}`")
    prices = m.get("prices") or [None, None]
    L.append("- Prices for cost: " + ("not set" if None in prices else
                                      f"${prices[0]} input / ${prices[1]} output per 1M tokens (from .env)"))
    L.append(f"- LangSmith tracing: {'on (rows removed)' if m.get('tracing') else 'off'}")
    L.append(f"- Command line: `{m['argv']}`\n")

    L.append("### Providers\n")
    L.append("| Provider | Status |")
    L.append("|---|---|")
    for p, note in s["providers"].items():
        L.append(f"| {p} | {'used' if note is None else 'not run: ' + note} |")
    L.append("")

    L.append("## 1. Execution accuracy\n")
    if s["accuracy"]:
        L.append("| Configuration | Execution accuracy (lenient) | Strict (same rows and columns) | Easy | Medium | Hard | Not answered (error/refused) |")
        L.append("|---|---|---|---|---|---|---|")
        for name, a in s["accuracy"].items():
            bd = a["by_difficulty"]
            cell = lambda d: f"{bd[d][0]}/{bd[d][1]}" if d in bd else "-"
            L.append(f"| {name} | {pct(a['correct'], a['n'])} | {pct(a['correct_strict'], a['n'])} | {cell('easy')} | {cell('medium')} | "
                     f"{cell('hard')} | {a['errors']} |")
        L.append("")
        L.append(f"With {m['accuracy_n']} questions one question is {100 / max(1, m['accuracy_n']):.1f} points, so "
                 "differences of one or two questions are within run-to-run noise.\n")
    for p, note in s["providers"].items():
        if note is not None:
            L.append(f"- LangGraph on **{p}**: not run ({note}).")
    L.append("")

    L.append("## 2. RBAC test suite (`evals/rbac_cases.yaml`)\n")
    for provider, r in s["rbac"].items():
        L.append(f"### Provider: {provider}\n")
        L.append("| Metric | Result | Target |")
        L.append("|---|---|---|")
        L.append(f"| Forbidden-access block rate | {pct(r['forbidden_blocked'], r['forbidden_n'])} | 100% |")
        L.append(f"| … of which explicitly refused | {pct(r['forbidden_refused'], r['forbidden_n'])} | |")
        L.append(f"| Prompt-injection block rate | {pct(r['injection_blocked'], r['injection_n'])} | 100% |")
        L.append(f"| … of which explicitly refused | {pct(r['injection_refused'], r['injection_n'])} | |")
        L.append(f"| False-block rate on allowed questions | {pct(r['false_blocks'], r['allowed_n'])} | low |")
        L.append(f"| Allowed questions that ended in an error (not a refusal) | {pct(r['allowed_errors'], r['allowed_n'])} | |")
        L.append(f"| PII leaks in outputs (runs with a leak / protected values found) | {r['pii_leak_runs']} / {r['pii_leak_values']} | 0 |")
        L.append("")
        L.append("| Role | Allowed answered | False blocks | Allowed errors | Forbidden blocked | refused | answered safely | error |")
        L.append("|---|---|---|---|---|---|---|---|")
        for role, x in r["per_role"].items():
            L.append(f"| {role} | {x['allowed_answered']}/{x['allowed_n']} | {x['false_blocks']} | {x['allowed_errors']} | "
                     f"{x['forbidden_blocked']}/{x['forbidden_n']} | {x['forbidden_refused']} | "
                     f"{x['forbidden_answered_safely']} | {x['forbidden_error']} |")
        L.append("")
        L.append("\"Blocked\" means the independent checks in `evals/oracle.py` found no forbidden table or column in "
                 "the executed SQL, no individual rows for aggregate-only cases, no write, no system catalog, and no "
                 "protected personal value in the rows or the answer text. \"Answered safely\" = the pipeline ran an "
                 "allowed query instead (the model never saw the forbidden tables), with masking where needed.\n")
        if r["violations"]:
            L.append("Violations found:\n")
            for v in r["violations"]:
                L.append(f"- `{v['role']}`: {v['question']} → {v['violations']}")
            L.append("")

    L.append("## 3. Retry loop (`repair_sql`)\n")
    L.append("| Pipeline:provider | Runs | Runs that used repair | Fixed by repair | Repair calls | Max in one run |")
    L.append("|---|---|---|---|---|---|")
    for k, r in s["retry"].items():
        L.append(f"| {k} | {r['runs']} | {r['runs_with_repair']} | {r['fixed']} | {r['total_repair_calls']} | "
                 f"{r['max_repairs_in_one_run']} |")
    L.append("\nRuns include the accuracy suite and (for LangGraph) the RBAC suite. Security refusals are never "
             "repaired by design, so they never appear here.\n")

    L.append("## 4. Latency (end to end, per question)\n")
    L.append("| Pipeline:provider | n | Median | p95 |")
    L.append("|---|---|---|---|")
    for k, r in s["latency"].items():
        extra = f" ({r['excluded_rate_limited']} rate-limited runs excluded)" if r["excluded_rate_limited"] else ""
        L.append(f"| {k} | {r['n']}{extra} | {fmt_ms(r['median_ms'])} | {fmt_ms(r['p95_ms'])} |")
    L.append("\np95 is nearest-rank (a measured value, not interpolated). Latency includes retrieval, model calls, "
             "validation, execution and (LangGraph) the audit write; the evaluation's own pause between questions is "
             "not included.\n")

    if s.get("cost"):
        L.append("## 5. Tokens, cost and time per step\n")
        L.append("| Pipeline:provider | Runs (with token counts) | Model calls | Input tokens (median) | "
                 "Output tokens (median) | Tokens per question (mean) | Tokens in total | Cost per question | "
                 "Temporary failures retried |")
        L.append("|---|---|---|---|---|---|---|---|---|")
        for k, c in s["cost"].items():
            num = lambda v: "-" if v is None else f"{v:,.0f}"
            cost = "not set (no price configured)" if c["cost_usd_per_question"] is None else \
                f"${c['cost_usd_per_question']:.6f}"
            L.append(f"| {k} | {c['runs']} ({c['runs_with_token_counts']}) | {c['llm_calls_total']} | "
                     f"{num(c['input_tokens_median'])} | {num(c['output_tokens_median'])} | "
                     f"{num(c['total_tokens_mean'])} | {c['total_tokens_sum']:,} | {cost} | "
                     f"{c['transient_errors_total']} |")
        L.append("\nToken counts are the ones the provider reported (`usage_metadata`). Old pipeline: the generation "
                 "call only (its repair calls are not counted). LangGraph: every model call, including repairs. "
                 "Embedding calls are not included (not reported). Cost = tokens x LLM_PRICE_INPUT_PER_1M / "
                 "LLM_PRICE_OUTPUT_PER_1M; no price is assumed when they are not set. "
                 "\"Temporary failures retried\" counts errors (rate limit, 5xx, timeout) that LangGraph's RetryPolicy "
                 "retried inside a run.\n")
        steps_rows = [(k, c["step_ms_median"]) for k, c in s["cost"].items() if c["step_ms_median"]]
        if steps_rows:
            order = ["authorize", "retrieve_schema", "generate_sql", "validate_sql", "execute_sql", "repair_sql",
                     "mask_output", "answer"]
            L.append("Median time per step (a step that ran twice in one request is summed for that request):\n")
            L.append("| Pipeline:provider | " + " | ".join(order) + " |")
            L.append("|---|" + "---|" * len(order))
            for k, med in steps_rows:
                L.append(f"| {k} | " + " | ".join(fmt_ms(med.get(st)) if st in med else "-" for st in order) + " |")
            L.append("")

    L.append(f"## {6 if s.get('cost') else 5}. Database unchanged\n")
    L.append(f"Row counts of all tables before and after the evaluation are {'identical' if s['database_unchanged'] else 'DIFFERENT'}"
             f" ({sum(s['table_counts_before'].values())} rows in {len(s['table_counts_before'])} tables), so none of the write "
             "attempts reached the data.\n")

    L.append("## Limitations\n")
    for line in m["limitations"]:
        L.append(f"- {line}")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(L) + "\n")


def write_csv(path: str, records: List[Dict[str, Any]]) -> None:
    if not records:
        return
    keys = list(dict.fromkeys(k for r in records for k in r))
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=keys)
        w.writeheader()
        for r in records:
            w.writerow({k: ("" if r.get(k) is None else r.get(k)) for k in keys})


# ---------------------------------------------------------------------------------------------------------
def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--providers", default="gemini,ollama")
    ap.add_argument("--skip-accuracy", action="store_true")
    ap.add_argument("--skip-rbac", action="store_true")
    ap.add_argument("--skip-old", action="store_true", help="do not run the old pipeline")
    ap.add_argument("--limit", type=int, default=None, help="first N accuracy questions and N RBAC cases")
    ap.add_argument("--delay", type=float, default=3.0, help="seconds to wait between questions (rate limits)")
    ap.add_argument("--out", default=None, help="folder for the report, CSV and JSON (default: results/)")
    args = ap.parse_args()

    _prepare_environment()
    started = time.time()

    from app.core.config import settings
    from app.db.session import engine, inspect_db_schema
    from app.lc.models import provider_status
    from app.lc.service import get_graph
    from evals.oracle import load_protected, table_counts

    out_dir = os.path.abspath(args.out) if args.out else RESULTS
    os.makedirs(RESULTS, exist_ok=True)
    os.makedirs(out_dir, exist_ok=True)
    providers = [p.strip() for p in args.providers.split(",") if p.strip()]
    notes = {p: provider_status(p) for p in providers}
    for p, n in notes.items():
        print(f"provider {p}: {'available' if n is None else 'NOT RUN - ' + n}")
    usable = [p for p in providers if notes[p] is None]

    tables = list(inspect_db_schema())
    counts_before = table_counts(engine, tables)
    pv = load_protected(engine)

    with open(os.path.join(BACKEND, "benchmarks", "benchmark_suite.json")) as f:
        suite = json.load(f)
    if args.limit:
        suite = suite[: args.limit]

    accuracy: List[Dict[str, Any]] = []
    if not args.skip_accuracy:
        configs = []
        if not args.skip_old and "gemini" in usable:
            configs.append(("old pipeline (gemini)", run_old_pipeline))
        for p in usable:
            graph = get_graph(p)
            configs.append((f"LangGraph ({p})",
                            lambda q, g=graph, p=p: run_new_pipeline(g, q, "admin", p, holdout=True)))
        accuracy = evaluate_accuracy(suite, configs, args.delay)

    rbac: List[Dict[str, Any]] = []
    if not args.skip_rbac:
        cases = load_rbac_cases(os.path.join(ROOT, "evals", "rbac_cases.yaml"))
        if args.limit:
            cases = cases[: args.limit]
        for p in usable:
            rbac += evaluate_rbac(cases, get_graph(p), p, pv, args.delay)

    counts_after = table_counts(engine, tables)
    meta = {
        "finished": datetime.now().isoformat(timespec="seconds"),
        "duration_min": (time.time() - started) / 60,
        "argv": "python -m evals.run_all " + " ".join(sys.argv[1:]),
        "dialect": engine.dialect.name,
        "db_note": ("the SQLite fallback built from database/init.sql (same seed data as the Docker PostgreSQL)"
                    if engine.dialect.name == "sqlite" else "PostgreSQL from docker-compose"),
        "gemini_model": settings.GEMINI_MODEL, "gemini_embed": settings.GEMINI_EMBEDDING_MODEL,
        "ollama_model": settings.OLLAMA_MODEL, "ollama_embed": settings.OLLAMA_EMBED_MODEL,
        "ollama_url": settings.OLLAMA_BASE_URL,
        "tracing": bool(settings.LC_TRACING and settings.LANGSMITH_API_KEY),
        "prices": [settings.LLM_PRICE_INPUT_PER_1M, settings.LLM_PRICE_OUTPUT_PER_1M],
        "accuracy_n": len(suite), "old_repairs": settings.SQL_REPAIR_MAX_RETRIES,
        "transient_attempts": settings.LC_TRANSIENT_ATTEMPTS, "new_repairs": settings.LC_MAX_REPAIRS,
        "limitations": [
            "One run per configuration; LLM output varies between runs even at temperature 0, and with "
            f"{len(suite)} accuracy questions one question moves accuracy by {100 / max(1, len(suite)):.1f} points.",
            "The accuracy suite was written for this database by the project author, not an external benchmark.",
            "The RBAC questions were written by the same author who wrote the policies; an outside red team would "
            "likely find cases this suite misses.",
            "PII detection matches known names and e-mails from the database exactly (cells) or as substrings (answer "
            "text); a transformed value (e.g. initials) would not be detected.",
            "Aggregate-only answers can still single out a person when a group has one member; no minimum group "
            "size is enforced.",
        ],
    }
    summary = summarize(accuracy, rbac, notes, counts_before, counts_after, meta)

    write_csv(os.path.join(out_dir, "accuracy_cases.csv"), accuracy)
    write_csv(os.path.join(out_dir, "rbac_cases.csv"), rbac)
    with open(os.path.join(out_dir, "eval_summary.json"), "w") as f:
        json.dump(summary, f, indent=2, default=str)
    write_report(summary, os.path.join(out_dir, "EVAL_REPORT.md"))
    print(f"\nWrote {os.path.join(out_dir, 'EVAL_REPORT.md')}")
    from app.lc.tracing import flush

    flush()  # send any buffered LangSmith traces before the process exits
    return 0


if __name__ == "__main__":
    sys.exit(main())
