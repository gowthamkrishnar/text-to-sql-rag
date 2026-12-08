"""
How expensive a query is, read from PostgreSQL's query planner.

* `explain(connection, sql)` runs `EXPLAIN (FORMAT JSON)`: the planner's estimate, without running the query.
  Used before every query to catch ones that would read far too much (a cross join, a missing filter).
* `explain(connection, sql, analyze=True)` runs `EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON)`: this DOES run the
  query, and adds the real time and the pages read. Only used by the benchmark, inside a read-only transaction.
* `summarize_plan(...)` and `valid_efficiency_score(...)` are pure functions (no database), so they are tested directly.

On SQLite (the offline fallback) there is no cost model, so `explain` returns None and callers skip the check.

Why planner cost and not only milliseconds: the demo database is tiny, so two queries that differ a lot in
how much work they do can both finish in ~1 ms. The planner's cost and the buffers read show the difference
even when the clock does not.
"""
from __future__ import annotations

import json
import math
from typing import Any, Dict, Iterable, List, Optional, Tuple

from sqlalchemy import text

SCAN_NODES = {"Seq Scan", "Index Scan", "Index Only Scan", "Bitmap Heap Scan", "Bitmap Index Scan",
              "Tid Scan", "Subquery Scan", "CTE Scan", "Function Scan", "Values Scan"}


def _walk(node: Dict[str, Any]) -> Iterable[Dict[str, Any]]:
    yield node
    for child in node.get("Plans") or []:
        yield from _walk(child)


def summarize_plan(explain_output: Any) -> Optional[Dict[str, Any]]:
    """
    Turns PostgreSQL's EXPLAIN JSON (a list with one {"Plan": ...} object, or that object, or its JSON text)
    into a few numbers. Returns None if the input is not a plan.
    """
    data = explain_output
    if isinstance(data, str):
        try:
            data = json.loads(data)
        except ValueError:
            return None
    if isinstance(data, list):
        data = data[0] if data else None
    if not isinstance(data, dict) or not isinstance(data.get("Plan"), dict):
        return None

    root = data["Plan"]
    nodes = list(_walk(root))
    seq_scans = sorted({n["Relation Name"] for n in nodes if n.get("Node Type") == "Seq Scan" and n.get("Relation Name")})
    index_scans = sorted({n.get("Relation Name") or n.get("Index Name") for n in nodes
                          if n.get("Node Type") in {"Index Scan", "Index Only Scan", "Bitmap Index Scan"}
                          and (n.get("Relation Name") or n.get("Index Name"))})

    summary: Dict[str, Any] = {
        "total_cost": round(float(root.get("Total Cost", 0.0)), 2),
        "estimated_rows": int(root.get("Plan Rows", 0)),
        # The biggest row count any step of the plan expects; a cross join shows up here even when
        # an aggregate on top makes the final result one row.
        "largest_step_rows": max(int(n.get("Plan Rows", 0)) for n in nodes),
        "node_count": len(nodes),
        "scan_count": sum(1 for n in nodes if n.get("Node Type") in SCAN_NODES),
        "seq_scans": seq_scans,
        "index_scans": index_scans,
        "top_node": root.get("Node Type"),
    }
    if "Execution Time" in data:  # EXPLAIN ANALYZE
        summary["execution_ms"] = round(float(data["Execution Time"]), 3)
        summary["planning_ms"] = round(float(data.get("Planning Time", 0.0)), 3)
        summary["actual_rows"] = int(root.get("Actual Rows", 0))
        # Buffers on the root include every child: the total pages this query touched
        summary["buffers"] = int(root.get("Shared Hit Blocks", 0)) + int(root.get("Shared Read Blocks", 0))
    return summary


def explain(connection, sql: str, analyze: bool = False) -> Optional[Dict[str, Any]]:
    """
    Plan summary for one already-validated SELECT/WITH query, or None when the database has no cost model
    (SQLite) or EXPLAIN fails. With analyze=True the query is executed, so the caller must hold a read-only
    transaction.
    """
    if connection.dialect.name != "postgresql":
        return None
    statement = sql.strip().rstrip(";").strip()
    options = "ANALYZE, BUFFERS, FORMAT JSON" if analyze else "FORMAT JSON"
    raw = connection.execute(text(f"EXPLAIN ({options}) {statement}")).scalar()
    return summarize_plan(raw)


def measure(engine, sql: str, timeout_ms: int = 10000) -> Optional[Dict[str, Any]]:
    """
    EXPLAIN ANALYZE one query in its own read-only transaction with a time limit, for the benchmarks.
    Returns None on SQLite or on any error (a benchmark case is then scored without a cost).
    """
    if engine is None or engine.dialect.name != "postgresql":
        return None
    try:
        with engine.connect() as conn:
            conn.execute(text("SET TRANSACTION READ ONLY"))
            conn.execute(text(f"SET LOCAL statement_timeout = {int(timeout_ms)}"))
            plan = explain(conn, sql, analyze=True)
            conn.rollback()
            return plan
    except Exception:
        return None


def efficiency_fields(gold_sql: str, generated_sql: Optional[str], engine) -> Dict[str, Any]:
    """The per-case efficiency record both benchmark runners store."""
    gold = measure(engine, gold_sql)
    gen = measure(engine, generated_sql) if generated_sql else None
    return {
        "gold_plan": gold,
        "generated_plan": gen,
        "cost_ratio": efficiency_ratio(gold and gold["total_cost"], gen and gen["total_cost"]),
        "time_ratio": efficiency_ratio(gold and gold.get("execution_ms"), gen and gen.get("execution_ms")),
        "buffer_ratio": efficiency_ratio(gold and gold.get("buffers"), gen and gen.get("buffers")),
    }


def efficiency_metrics(cases: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Suite-level numbers from cases that carry efficiency_fields and exec_accuracy."""
    def ves(key: str) -> Optional[float]:
        pairs = []
        for c in cases:
            g, p = c.get("gold_plan") or {}, c.get("generated_plan") or {}
            pairs.append((bool(c.get("exec_accuracy")), g.get(key), p.get(key)))
        return valid_efficiency_score(pairs)

    measured = [c for c in cases if c.get("exec_accuracy") and c.get("cost_ratio") is not None]
    dearer = [c["id"] for c in measured if c["cost_ratio"] < 0.5]  # more than twice the reference's cost
    return {
        "ves_cost": ves("total_cost"),
        "ves_time": ves("execution_ms"),
        "ves_buffers": ves("buffers"),
        "cost_measured_cases": len(measured),
        "much_dearer_than_gold": dearer,
    }


def efficiency_ratio(gold_value: Optional[float], generated_value: Optional[float]) -> Optional[float]:
    """gold / generated: above 1 means the generated query was cheaper than the reference, below 1 dearer."""
    if gold_value is None or generated_value is None or gold_value <= 0 or generated_value <= 0:
        return None
    return gold_value / generated_value


def valid_efficiency_score(cases: Iterable[Tuple[bool, Optional[float], Optional[float]]]) -> Optional[float]:
    """
    Valid Efficiency Score (VES) as defined by the BIRD benchmark (Li et al., 2023):
        VES = (1/N) * sum over cases of [correct] * sqrt(cost_gold / cost_generated)
    A wrong answer scores 0 however fast it was; a correct one scores 1 when it costs the same as the reference,
    more when cheaper, less when dearer. Each case is (correct, gold_cost, generated_cost); a correct case whose
    costs are missing counts as 1 (no evidence either way). Returns None for no cases.
    """
    items = list(cases)
    if not items:
        return None
    total = 0.0
    for correct, gold_cost, gen_cost in items:
        if not correct:
            continue
        ratio = efficiency_ratio(gold_cost, gen_cost)
        total += math.sqrt(ratio) if ratio is not None else 1.0
    return total / len(items)


def describe_for_user(summary: Dict[str, Any], limit: int) -> str:
    """One plain sentence for the confirmation prompt."""
    rows = summary.get("largest_step_rows", 0)
    scans = summary.get("seq_scans") or []
    where = f", reading all of {', '.join(scans)}" if scans else ""
    return (f"The database estimates this query will work through about {rows:,} rows at one step{where}. "
            f"That is above the {limit:,}-row limit, so it was not run.")
