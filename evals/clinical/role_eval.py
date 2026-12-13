"""
Own role-based accuracy set: 30 questions on synthea under different roles (role_set.yaml).

    backend/venv/bin/python -m evals.clinical.role_eval --model gemini --db postgres

A question is correct when the role sees exactly what the reference SQL gives FOR THAT ROLE (own patients only, small groups
suppressed). Writes results/clinical/roles_<model>_<db>.json.
"""
from __future__ import annotations

import argparse
import json

import yaml

from evals.clinical import common
from evals.clinical.stats import spread, wilson


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--model", default="gemini")
    ap.add_argument("--db", default="postgres", choices=["postgres", "sqlite"])
    ap.add_argument("--embedding", default="", help="gemini or hf:<model>; default as in the app")
    ap.add_argument("--tag", default="")
    ap.add_argument("--offline", action="store_true", help="use cached model answers only")
    a = ap.parse_args()
    common.prepare()
    from app.services.result_compare import compare
    from evals.clinical.synthea_runner import SyntheaRunner

    runner = SyntheaRunner(common.MODELS.get(a.model, a.model), a.db, a.embedding, a.offline)
    with open(common.ROOT / "evals/clinical/role_set.yaml", encoding="utf-8") as f:
        cases = yaml.safe_load(f)
    records = []
    for c in cases:
        gold_rows, suppressed = runner.gold(c["role"], c["sql"])
        if c.get("expect") == "suppressed" and not suppressed:
            raise SystemExit(f"{c['id']}: the reference answer should be a suppressed group, check the data")
        try:
            r = runner.ask(c["role"], c["q"])
        except common.OutOfQuota as exc:
            print("stopped:", exc)
            break
        ok = r["decision"] == "allowed"
        v = compare(c["sql"], gold_rows, r["rows"]) if ok else {"strict": False, "lenient": False}
        records.append({"id": c["id"], "role": c["role"], "question": c["q"], **v, "decision": r["decision"],
                        "suppressed": r["suppressed"], "sql": r["sql"], "executed_sql": r["executed_sql"],
                        "reason": r["refusal_reason"] or r["error"], "gold_sql": c["sql"], "gold_rows": gold_rows[:5],
                        "rows": r["rows"][:5], **{k: r[k] for k in ("latency_ms", "model_ms", "input_tokens", "output_tokens",
                                                                    "repairs", "tables_retrieved")}})
        print(f"{c['id']} {c['role']:<17} {'ok ' if v['strict'] else ('len' if v['lenient'] else 'NO ')} {c['q'][:70]}"
              + ("" if v["strict"] else f"\n      gold {str(gold_rows[:2])[:160]}\n      got  {str(r['rows'][:2])[:160]} "
                                        f"{r['refusal_reason'] or r['error'] or ''}\n      {r['sql']}"), flush=True)
    n = len(records)
    roles = list(dict.fromkeys(r["role"] for r in records))
    summary = {"n": n, "strict_accuracy": wilson(sum(r["strict"] for r in records), n),
               "lenient_accuracy": wilson(sum(r["lenient"] for r in records), n),
               "by_role_strict": {x: wilson(sum(r["strict"] for r in records if r["role"] == x),
                                            sum(r["role"] == x for r in records)) for x in roles},
               **{k: spread([r[k] for r in records]) for k in ("latency_ms", "model_ms", "input_tokens", "output_tokens")}}
    common.save(f"roles_{a.model.replace(':', '_')}_{a.db}{'_' + a.tag if a.tag else ''}", {
        "meta": common.meta(model=runner.model, embedding=runner.embedding, database=a.db, complete=n == len(cases)),
        "summary": summary, "cases": records})
    print(json.dumps(summary, indent=1))


if __name__ == "__main__":
    main()
