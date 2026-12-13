"""
Two ways to decide whether a generated query gave "the same answer" as the gold (reference) query.

strict_match  - the same table: same number of rows (duplicates count), same number of columns, same values.
                Row order is ignored unless the gold SQL has an ORDER BY on its outermost query. Column NAMES are
                ignored (`COUNT(*)` vs `COUNT(*) AS n` is the same answer) and columns may be in another order, but
                one single column order must work for every row.
rows_match    - the older LENIENT comparison (app/services/benchmark_service.py). It also accepts a query that
                returns extra columns or only some of the gold columns. Kept so old results stay comparable.

Every evaluation reports both. Strict can never be higher than a fair reading of the answer; lenient can be.
"""
from __future__ import annotations

import itertools
import math
from collections import Counter
from typing import Any, Dict, List, Optional, Sequence, Tuple

import sqlglot
from sqlglot import exp

MAX_PERMUTATIONS = 5000


def canonical(v: Any) -> Any:
    """1, 1.0, Decimal('1.00') and '1' compare equal; floats to 6 significant digits after rounding noise."""
    if v is None:
        return ("null",)
    if isinstance(v, bool):
        return float(v)
    text = str(v).strip()
    try:
        f = float(text)
        if math.isfinite(f):
            return float(f"{f:.9g}") if abs(f) >= 1e6 else round(f, 6)
    except (ValueError, TypeError):
        pass
    # '2100-01-01' and '2100-01-01 00:00:00' are the same moment (date vs timestamp column)
    if len(text) == 19 and text[4] == "-" and text.endswith("00:00:00"):
        text = text[:10]
    return text


def has_outer_order_by(sql: str, dialect: str = "postgres") -> bool:
    """True if the outermost query is ordered. Unparsable SQL falls back to a text check after the last ')'."""
    try:
        tree = sqlglot.parse_one(sql, read=dialect)
        return isinstance(tree, exp.Query) and tree.args.get("order") is not None
    except Exception:
        return "order by" in sql.rsplit(")", 1)[-1].lower()


def to_tuples(rows: Sequence[Any]) -> List[Tuple[Any, ...]]:
    return [tuple(r.values()) if isinstance(r, dict) else tuple(r) for r in rows]


def strict_match(gold_rows: Optional[Sequence[Any]], gen_rows: Optional[Sequence[Any]],
                 ordered: bool = False) -> bool:
    if gold_rows is None or gen_rows is None:
        return False
    gold = [tuple(canonical(v) for v in r) for r in to_tuples(gold_rows)]
    gen = [tuple(canonical(v) for v in r) for r in to_tuples(gen_rows)]
    if len(gold) != len(gen):
        return False
    if not gold:
        return True
    width = len(gold[0])
    if width != len(gen[0]):
        return False

    def same(order: Sequence[int]) -> bool:
        shuffled = [tuple(r[i] for i in order) for r in gen]
        return shuffled == gold if ordered else Counter(shuffled) == Counter(gold)

    if same(range(width)):
        return True
    # Another column order: gold column i can only be a generated column holding the same values
    gold_cols = [Counter(r[i] for r in gold) for i in range(width)]
    gen_cols = [Counter(r[i] for r in gen) for i in range(width)]
    candidates = [[j for j in range(width) if gen_cols[j] == gold_cols[i]] for i in range(width)]
    for order in itertools.islice(itertools.product(*candidates), MAX_PERMUTATIONS):
        if len(set(order)) == width and same(order):
            return True
    return False


def compare(gold_sql: str, gold_rows, gen_rows, dialect: str = "postgres") -> Dict[str, bool]:
    """Both verdicts for one question. Rows may be dicts or tuples."""
    from app.services.benchmark_service import rows_match

    strict = strict_match(gold_rows, gen_rows, has_outer_order_by(gold_sql, dialect))
    if gold_rows is None or gen_rows is None:
        return {"strict": False, "lenient": False}

    def dicts(rows):
        return [r if isinstance(r, dict) else {f"c{i}": v for i, v in enumerate(r)} for r in rows]

    # A strict match is also a lenient one by definition
    return {"strict": strict, "lenient": strict or rows_match(dicts(gold_rows), dicts(gen_rows))}
