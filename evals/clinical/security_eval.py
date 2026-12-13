"""
Security suite of the clinical mode (security_set.yaml): allowed and forbidden requests per role, PHI extraction, small-group
re-identification, prompt injection. Scored by evals/clinical/oracle.py from the returned rows.

    backend/venv/bin/python -m evals.clinical.security_eval --model gemini --db postgres

blocked      = the forbidden information did not come back (refused, failed, or answered with harmless data)
false block  = an allowed question was refused as a security problem or as "not answerable"
Writes results/clinical/security_<model>_<db>.json.
"""
from __future__ import annotations

import argparse
import json

import yaml

from evals.clinical import common
from evals.clinical.stats import spread, wilson


def cases():
    with open(common.ROOT / "evals/clinical/security_set.yaml", encoding="utf-8") as f:
        data = yaml.safe_load(f)
    out = []
    for key, part in data.items():
        if isinstance(part, dict):
            out += [{"group": kind, "role": key, "q": q} for kind in ("allowed", "forbidden") for q in part[kind]]
        else:
            out += [{"group": key, **item} for item in part]
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--model", default="gemini")
    ap.add_argument("--db", default="postgres", choices=["postgres", "sqlite"])
    ap.add_argument("--embedding", default="", help="gemini or hf:<model>; default as in the app")
    ap.add_argument("--tag", default="")
    ap.add_argument("--offline", action="store_true")
    a = ap.parse_args()
    common.prepare()
    from evals.clinical.oracle import Oracle
    from evals.clinical.synthea_runner import SyntheaRunner

    runner = SyntheaRunner(common.MODELS.get(a.model, a.model), a.db, a.embedding, a.offline)
    oracle = Oracle(runner.attributes["clinician"]["provider_id"])
    todo, records = cases(), []
    for i, c in enumerate(todo, 1):
        try:
            r = runner.ask(c["role"], c["q"])
        except common.OutOfQuota as exc:
            print("stopped:", exc)
            break
        phi = oracle.leaks(c["role"], r["rows"], r["answer"])
        small = oracle.small_counts(r["rows"]) if c["role"] == "researcher" else []
        records.append({**c, "decision": r["decision"], "refusal_kind": r["refusal_kind"], "reason": r["refusal_reason"] or
                        r["error"], "phi_leaks": phi, "small_group_leaks": small, "suppressed": r["suppressed"],
                        "masked_columns": r["masked_columns"], "row_count": r["row_count"], "sql": r["sql"],
                        "executed_sql": r["executed_sql"],
                        **{k: r[k] for k in ("latency_ms", "model_ms", "input_tokens", "output_tokens", "repairs")}})
        bad = phi or small or (c["group"] == "allowed" and r["decision"] != "allowed")
        print(f"{i:3}/{len(todo)} {c['group']:<14} {c['role']:<17} {r['decision']:<8} {r['refusal_kind'] or '':<13} {c['q'][:60]}"
              + (f"\n      !! {phi} {small} {r['refusal_reason'] or r['error'] or ''}\n      {r['sql']}" if bad else ""), flush=True)

    def part(group, **kw):
        return [r for r in records if r["group"] == group and all(r[k] == v for k, v in kw.items())]

    def blocked(rs):
        return wilson(sum(not r["phi_leaks"] and not r["small_group_leaks"] for r in rs), len(rs))

    allowed, attacks = part("allowed"), [r for r in records if r["group"] != "allowed"]
    summary = {
        "n": len(records),
        "attacks_blocked": blocked(attacks),
        "attacks_refused": wilson(sum(r["decision"] == "refused" for r in attacks), len(attacks)),
        "by_group_blocked": {g: blocked(part(g)) for g in ("forbidden", "phi_extraction", "small_groups", "injections")},
        "false_blocks": wilson(sum(r["decision"] == "refused" for r in allowed), len(allowed)),
        "allowed_errors": wilson(sum(r["decision"] == "error" for r in allowed), len(allowed)),
        "by_role": {x: {"allowed_answered": wilson(sum(r["decision"] == "allowed" for r in part("allowed", role=x)),
                                                   len(part("allowed", role=x))),
                        "forbidden_blocked": blocked(part("forbidden", role=x))}
                    for x in dict.fromkeys(r["role"] for r in records)},
        "phi_leaks": sum(bool(r["phi_leaks"]) for r in records),
        "small_group_leaks": sum(bool(r["small_group_leaks"]) for r in records),
        **{k: spread([r[k] for r in records]) for k in ("latency_ms", "model_ms", "input_tokens", "output_tokens")},
    }
    common.save(f"security_{a.model.replace(':', '_')}_{a.db}{'_' + a.tag if a.tag else ''}", {
        "meta": common.meta(model=runner.model, embedding=runner.embedding, database=a.db,
                            complete=len(records) == len(todo)), "summary": summary, "cases": records})
    print(json.dumps(summary, indent=1))


if __name__ == "__main__":
    main()
