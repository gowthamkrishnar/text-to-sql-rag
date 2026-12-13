"""
The statistics used in every clinical report, written out so they can be read and checked (no SciPy needed).

wilson(k, n)        95% confidence interval for a proportion such as "24 of 30 correct". Better than the textbook
                    p +/- 1.96*sqrt(p(1-p)/n) for small n and for results near 0% or 100% (it never leaves 0..1).
mcnemar_exact(b, c) Two systems answered the SAME questions. Only the questions where exactly one of them was right
                    carry information: b = only A right, c = only B right. If the systems were equally good, each
                    of these would be a fair coin flip. The p-value is how surprising the observed split is.
"""
from __future__ import annotations

import math
import statistics
from typing import Any, Dict, List, Optional, Sequence

Z95 = 1.959963984540054


def wilson(k: int, n: int, z: float = Z95) -> Dict[str, Any]:
    """{"k", "n", "pct", "low", "high"}; percentages. n = 0 gives None values ("NOT MEASURED")."""
    if n == 0:
        return {"k": 0, "n": 0, "pct": None, "low": None, "high": None}
    p = k / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return {"k": k, "n": n, "pct": round(100 * p, 1), "low": round(100 * max(0.0, centre - half), 1),
            "high": round(100 * min(1.0, centre + half), 1)}


def mcnemar_exact(b: int, c: int) -> float:
    """Two-sided exact McNemar p-value (binomial test of b out of b+c with p = 0.5)."""
    n = b + c
    if n == 0:
        return 1.0
    tail = sum(math.comb(n, i) for i in range(min(b, c) + 1)) / 2 ** n
    return min(1.0, 2 * tail)


def paired(a: Dict[Any, bool], b: Dict[Any, bool]) -> Dict[str, Any]:
    """Compare two systems on the question ids both answered. a / b map question id -> correct?"""
    ids = sorted(set(a) & set(b), key=str)
    both = sum(a[i] and b[i] for i in ids)
    only_a = sum(a[i] and not b[i] for i in ids)
    only_b = sum(b[i] and not a[i] for i in ids)
    return {"n": len(ids), "both_right": both, "only_first_right": only_a, "only_second_right": only_b,
            "both_wrong": len(ids) - both - only_a - only_b, "p_value": mcnemar_exact(only_a, only_b)}


def p95(values: Sequence[float]) -> Optional[float]:
    """Nearest-rank 95th percentile: always a value that was really measured."""
    s = sorted(values)
    return s[max(0, math.ceil(0.95 * len(s)) - 1)] if s else None


def median(values: Sequence[float]) -> Optional[float]:
    return statistics.median(values) if values else None


def spread(values: List[float]) -> Dict[str, Any]:
    v = [float(x) for x in values if x is not None]
    return {"n": len(v), "median": median(v), "p95": p95(v)}
