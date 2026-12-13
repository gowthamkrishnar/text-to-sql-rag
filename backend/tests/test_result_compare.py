"""Strict vs lenient comparison, the statistics helpers, and the benchmark service's "no results" state."""
import os
import sys

import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from app.services import benchmark_service as bs
from app.services.result_compare import compare, has_outer_order_by, strict_match
from evals.clinical.stats import mcnemar_exact, paired, wilson


def test_strict_ignores_row_order_names_and_column_order():
    assert strict_match([(1, "a"), (2, "b")], [(2, "b"), (1, "a")])
    assert strict_match([{"n": 1, "x": "a"}], [{"x": "a", "count": 1.0}])


def test_strict_keeps_row_order_when_gold_is_ordered():
    assert not strict_match([(1,), (2,)], [(2,), (1,)], ordered=True)
    assert has_outer_order_by("SELECT a FROM t ORDER BY a")
    assert not has_outer_order_by("SELECT a FROM (SELECT a FROM t ORDER BY a LIMIT 3) s")


def test_strict_rejects_extra_columns_and_lenient_accepts_them():
    v = compare("SELECT name FROM t", [{"name": "x"}], [{"name": "x", "id": 4}])
    assert v == {"strict": False, "lenient": True}


def test_strict_counts_duplicate_rows_and_rejects_mixed_columns():
    assert not strict_match([(1,), (1,), (2,)], [(1,), (2,), (2,)])
    # same values per row but no single column order explains both rows
    assert not strict_match([(1, 2), (1, 2)], [(1, 2), (2, 1)])


def test_failed_query_is_never_correct():
    assert compare("SELECT 1", None, [(1,)]) == {"strict": False, "lenient": False}
    assert strict_match([], [])


def test_wilson_known_values():
    w = wilson(24, 30)
    assert (w["pct"], w["low"], w["high"]) == (80.0, 62.7, 90.5)
    assert wilson(0, 0)["pct"] is None
    assert wilson(10, 10)["high"] == 100.0 and wilson(10, 10)["low"] < 75


def test_mcnemar_exact():
    assert mcnemar_exact(0, 0) == 1.0
    assert mcnemar_exact(5, 0) == pytest.approx(0.0625)
    assert mcnemar_exact(10, 2) == pytest.approx(0.03857, abs=1e-4)
    assert paired({1: True, 2: False}, {1: False, 2: False})["only_first_right"] == 1


def test_no_results_state_has_no_metrics(monkeypatch, tmp_path):
    monkeypatch.setattr(bs, "APP_BENCHMARK_JSON", str(tmp_path / "a.json"))
    monkeypatch.setattr(bs, "LATEST_BACKEND_JSON", str(tmp_path / "b.json"))
    res = bs.BenchmarkService.get_latest_results()
    assert res["status"] == "no_results" and res["metrics"] is None and res["cases"] == []
