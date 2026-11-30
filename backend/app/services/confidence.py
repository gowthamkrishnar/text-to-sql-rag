"""
How much to trust a generated query, from signals the pipeline already has (pure function, no I/O).

* top table score: similarity of the best retrieved table card to the question
* top example score: similarity of the closest solved example question
* whether the SQL failed first and had to be repaired

High needs strong retrieval on both sides and no repair. Anything weak, or a repair, gives Low.
Without retrieval scores (RAG off or fallback) the level is Medium: there is nothing to judge by.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

# Calibrated on gemini-embedding-001: on-topic questions score 0.67-0.73 for the best table card
# (card text is longer than a question) and 0.84-1.00 for the best solved example.
HIGH_TABLE, HIGH_EXAMPLE = 0.65, 0.80
LOW_TABLE, LOW_EXAMPLE = 0.55, 0.65


def _top_table_score(rag: Dict[str, Any]) -> Optional[float]:
    schema = rag.get("schema") or {}
    if not schema.get("used"):
        return None
    scores = [r.get("score") for r in schema.get("retrieved") or [] if isinstance(r, dict)]
    scores = [s for s in scores if isinstance(s, (int, float))]
    return max(scores) if scores else None


def _top_example_score(rag: Dict[str, Any]) -> Optional[float]:
    examples = rag.get("examples") or {}
    if not examples.get("used"):
        return None
    scores = [i.get("score") for i in examples.get("items") or []]
    scores = [s for s in scores if isinstance(s, (int, float))]
    return max(scores) if scores else None


def assess_confidence(rag: Optional[Dict[str, Any]], repaired: bool = False) -> Dict[str, Any]:
    """Returns {"level": "high" | "medium" | "low", "reasons": [...], "table_score", "example_score"}."""
    rag = rag or {}
    table = _top_table_score(rag)
    example = _top_example_score(rag)
    reasons: List[str] = []

    if repaired:
        reasons.append("the first SQL failed and was corrected automatically")
    if table is not None and table < LOW_TABLE:
        reasons.append(f"no table matched the question closely (best {table:.2f})")
    if example is not None and example < LOW_EXAMPLE:
        reasons.append(f"no similar solved example (best {example:.2f})")

    if reasons:
        level = "low"
    elif table is None and example is None:
        level = "medium"
        reasons.append("no retrieval scores for this query")
    elif table is not None and example is not None and table >= HIGH_TABLE and example >= HIGH_EXAMPLE:
        level = "high"
    else:
        level = "medium"
        if table is None or example is None:
            reasons.append("only part of the retrieval ran")
        else:
            reasons.append("retrieval matches are reasonable but not strong")

    return {
        "level": level,
        "reasons": reasons,
        "table_score": None if table is None else round(table, 3),
        "example_score": None if example is None else round(example, 3),
    }
