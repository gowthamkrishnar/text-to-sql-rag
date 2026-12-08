"""Query efficiency: plan summaries, the Valid Efficiency Score and the pre-run cost check (no database server)."""
import json
import math

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.pool import StaticPool

from app.api import endpoints
from app.core.config import settings
from app.services import executor_service as executor_module
from app.services import query_cost
from app.services.executor_service import executor_service

# Shape of PostgreSQL's EXPLAIN (FORMAT JSON) for: SELECT COUNT(*) FROM students, products
CROSS_JOIN_PLAN = [{
    "Plan": {
        "Node Type": "Aggregate", "Total Cost": 1520.4, "Plan Rows": 1,
        "Plans": [{
            "Node Type": "Nested Loop", "Total Cost": 1270.4, "Plan Rows": 2400000,
            "Plans": [
                {"Node Type": "Seq Scan", "Relation Name": "students", "Total Cost": 12.0, "Plan Rows": 2000},
                {"Node Type": "Materialize", "Total Cost": 30.0, "Plan Rows": 1200, "Plans": [
                    {"Node Type": "Seq Scan", "Relation Name": "products", "Total Cost": 24.0, "Plan Rows": 1200},
                ]},
            ],
        }],
    }
}]

ANALYZED_PLAN = [{
    "Plan": {
        "Node Type": "Index Scan", "Relation Name": "students", "Index Name": "students_pkey",
        "Total Cost": 8.29, "Plan Rows": 1, "Actual Rows": 1,
        "Shared Hit Blocks": 3, "Shared Read Blocks": 1,
    },
    "Planning Time": 0.081,
    "Execution Time": 0.034,
}]


# --- plan summaries ----------------------------------------------------------

def test_cross_join_is_visible_even_under_an_aggregate():
    s = query_cost.summarize_plan(CROSS_JOIN_PLAN)
    assert s["estimated_rows"] == 1                 # the final answer is one row...
    assert s["largest_step_rows"] == 2_400_000      # ...but one step handles 2.4M
    assert s["seq_scans"] == ["products", "students"]
    assert s["total_cost"] == 1520.4 and s["node_count"] == 5 and s["scan_count"] == 2
    assert "execution_ms" not in s


def test_analyzed_plan_adds_time_and_pages_read():
    s = query_cost.summarize_plan(json.dumps(ANALYZED_PLAN))
    assert s["execution_ms"] == 0.034 and s["planning_ms"] == 0.081
    assert s["buffers"] == 4 and s["actual_rows"] == 1
    assert s["index_scans"] == ["students"] and s["seq_scans"] == []


@pytest.mark.parametrize("bad", [None, "", "not json", [], [{}], {"Plan": "x"}])
def test_non_plans_give_none(bad):
    assert query_cost.summarize_plan(bad) is None


# --- Valid Efficiency Score ----------------------------------------------------

def test_ves_matches_the_bird_formula():
    cases = [
        (True, 100.0, 100.0),    # same cost       -> 1
        (True, 100.0, 25.0),     # 4x cheaper      -> sqrt(4) = 2
        (True, 100.0, 400.0),    # 4x dearer       -> sqrt(1/4) = 0.5
        (False, 100.0, 1.0),     # wrong but fast  -> 0
    ]
    assert query_cost.valid_efficiency_score(cases) == pytest.approx((1 + 2 + 0.5 + 0) / 4)


def test_ves_counts_a_correct_case_without_costs_as_one_and_handles_empty():
    assert query_cost.valid_efficiency_score([(True, None, None), (False, None, None)]) == 0.5
    assert query_cost.valid_efficiency_score([]) is None


@pytest.mark.parametrize("gold, gen, expected", [(10, 5, 2.0), (5, 10, 0.5), (0, 5, None), (5, None, None)])
def test_efficiency_ratio(gold, gen, expected):
    assert query_cost.efficiency_ratio(gold, gen) == expected


def test_suite_metrics_flag_queries_far_dearer_than_the_reference():
    cases = [
        {"id": "A", "exec_accuracy": True, "gold_plan": {"total_cost": 10, "execution_ms": 1.0, "buffers": 4},
         "generated_plan": {"total_cost": 10, "execution_ms": 1.0, "buffers": 4}, "cost_ratio": 1.0},
        {"id": "B", "exec_accuracy": True, "gold_plan": {"total_cost": 10, "execution_ms": 1.0, "buffers": 4},
         "generated_plan": {"total_cost": 90, "execution_ms": 9.0, "buffers": 36}, "cost_ratio": 10 / 90},
    ]
    m = query_cost.efficiency_metrics(cases)
    assert m["ves_cost"] == pytest.approx((1 + math.sqrt(10 / 90)) / 2)
    assert m["much_dearer_than_gold"] == ["B"] and m["cost_measured_cases"] == 2


def test_measure_skips_databases_without_a_cost_model():
    assert query_cost.measure(create_engine("sqlite://"), "SELECT 1") is None
    assert query_cost.measure(None, "SELECT 1") is None


def test_user_message_names_the_size_and_the_full_scans():
    summary = query_cost.summarize_plan(CROSS_JOIN_PLAN)
    msg = query_cost.describe_for_user(summary, 1_000_000)
    assert "2,400,000" in msg and "products, students" in msg and "1,000,000" in msg


# --- the pre-run check in the executor ------------------------------------------

@pytest.fixture
def sqlite_db(monkeypatch):
    engine = create_engine("sqlite://", poolclass=StaticPool)
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE t (x INTEGER)"))
        conn.execute(text("INSERT INTO t VALUES (1), (2)"))
    monkeypatch.setattr(executor_module, "reader_engine", engine)
    monkeypatch.setattr(settings, "QUERY_COST_CHECK", True)
    monkeypatch.setattr(settings, "QUERY_MAX_ESTIMATED_ROWS", 1_000_000)
    return engine


def _fake_estimate(summary):
    return staticmethod(lambda connection, sql: summary)


def test_query_over_the_estimate_is_held_not_run(monkeypatch, sqlite_db):
    monkeypatch.setattr(executor_module.SQLExecutorService, "_estimate",
                        _fake_estimate(query_cost.summarize_plan(CROSS_JOIN_PLAN)))
    result = executor_service.execute_query("SELECT x FROM t")
    assert result["needs_confirmation"] is True and result["success"] is False and result["blocked"] is False
    assert result["rows"] == [] and "2,400,000" in result["error"]


def test_confirmed_query_runs_and_carries_its_plan(monkeypatch, sqlite_db):
    plan = query_cost.summarize_plan(CROSS_JOIN_PLAN)
    monkeypatch.setattr(executor_module.SQLExecutorService, "_estimate", _fake_estimate(plan))
    result = executor_service.execute_query("SELECT x FROM t", confirm_expensive=True)
    assert result["success"] is True and result["row_count"] == 2 and result["plan"] == plan


def test_small_query_runs_without_asking(monkeypatch, sqlite_db):
    small = dict(query_cost.summarize_plan(CROSS_JOIN_PLAN), largest_step_rows=10)
    monkeypatch.setattr(executor_module.SQLExecutorService, "_estimate", _fake_estimate(small))
    assert executor_service.execute_query("SELECT x FROM t")["success"] is True


def test_check_can_be_switched_off(monkeypatch, sqlite_db):
    monkeypatch.setattr(settings, "QUERY_COST_CHECK", False)
    monkeypatch.setattr(executor_module.SQLExecutorService, "_estimate",
                        _fake_estimate(query_cost.summarize_plan(CROSS_JOIN_PLAN)))
    assert executor_service.execute_query("SELECT x FROM t")["success"] is True


def test_sqlite_has_no_estimate_so_queries_run_as_before(sqlite_db):
    result = executor_service.execute_query("SELECT x FROM t")
    assert result["success"] is True and result["plan"] is None


def test_a_held_query_is_not_sent_for_repair(monkeypatch):
    called = []
    monkeypatch.setattr(endpoints.ai_service, "repair_sql", lambda *a: called.append(a) or "SELECT 1;")
    request = endpoints.ProcessQueryRequest(prompt="q")
    held = {"success": False, "blocked": False, "needs_confirmation": True, "error": "too big"}
    info = endpoints._repair_failed_sql(request, "PROMPT", "SELECT 1;", held)
    assert info["attempted"] is False and called == []
