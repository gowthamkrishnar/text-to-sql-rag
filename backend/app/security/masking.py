"""
RBAC layer 4: output masking. Runs on the result rows after execution, before anything is returned,
summarised or logged. Which columns to mask was decided from the SQL syntax tree by permissions.check_query
(column lineage), not from column names, so `SELECT first_name AS label` is still masked.
"""
from __future__ import annotations

from typing import Any, Dict, List, Sequence, Tuple

MASK = "[MASKED]"


def mask_rows(columns: Sequence[str], rows: List[Dict[str, Any]], positions: Sequence[int],
              fail_closed: bool = False) -> Tuple[List[Dict[str, Any]], List[str]]:
    """
    Replace values of the output columns at `positions`. Returns (new rows, masked column names).
    fail_closed=True masks every column: used when the database returned a different number of columns than
    the checker predicted, so the positions cannot be trusted.
    """
    if fail_closed:
        names = list(columns)
    else:
        names = [columns[i] for i in positions if 0 <= i < len(columns)]
    if not names:
        return rows, []
    hidden = set(names)
    masked = [{k: (MASK if k in hidden and v is not None else v) for k, v in row.items()} for row in rows]
    return masked, sorted(hidden, key=list(columns).index)
