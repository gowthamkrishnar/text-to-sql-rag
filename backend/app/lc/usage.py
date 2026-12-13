"""
Token counts and cost of the model calls in one request.

Every chat-model call returns an AIMessage whose `usage_metadata` holds the token counts reported by the provider
(input_tokens, output_tokens). We keep one small record per call, so a request that needed two repairs shows three
generation calls, and the audit log can answer "how many tokens / how much money did this question cost?".

Cost = tokens x price. Prices are NOT built in (they change, and differ per model and tier): set
LLM_PRICE_INPUT_PER_1M and LLM_PRICE_OUTPUT_PER_1M in .env from the provider's pricing page. Without them the cost
is None ("not set"), never a guessed number. A local Ollama model costs nothing per call, so its cost is 0.
Embedding calls are not included: the LangChain embedding classes do not report token usage.
"""
from __future__ import annotations

from typing import Any, Dict, Iterable, List, Optional


def usage_from_message(message: Any, step: str) -> Dict[str, Any]:
    """One usage record from an AIMessage (missing counts become 0, so a provider without counts still works)."""
    meta = getattr(message, "usage_metadata", None) or {}
    response = getattr(message, "response_metadata", None) or {}
    inp = int(meta.get("input_tokens") or 0)
    out = int(meta.get("output_tokens") or 0)
    return {"step": step, "model": response.get("model_name") or response.get("model") or "",
            "input_tokens": inp, "output_tokens": out, "total_tokens": int(meta.get("total_tokens") or inp + out),
            "reported": bool(meta)}


def totals(records: Iterable[Dict[str, Any]]) -> Dict[str, int]:
    records = list(records)
    return {"llm_calls": len(records),
            "input_tokens": sum(r.get("input_tokens") or 0 for r in records),
            "output_tokens": sum(r.get("output_tokens") or 0 for r in records),
            "total_tokens": sum(r.get("total_tokens") or 0 for r in records)}


def cost_usd(provider: str, input_tokens: int, output_tokens: int,
             price_in: Optional[float] = None, price_out: Optional[float] = None) -> Optional[float]:
    """US dollars for these tokens, or None when no price is configured (never a guess)."""
    if provider.startswith("ollama"):
        return 0.0
    if price_in is None or price_out is None:
        from app.core.config import settings

        price_in = settings.LLM_PRICE_INPUT_PER_1M if price_in is None else price_in
        price_out = settings.LLM_PRICE_OUTPUT_PER_1M if price_out is None else price_out
    if price_in is None or price_out is None:
        return None
    return round(input_tokens / 1e6 * float(price_in) + output_tokens / 1e6 * float(price_out), 8)


def step_times(timings: Iterable[Dict[str, Any]]) -> Dict[str, float]:
    """{step: total ms}. A step that ran twice (e.g. validate_sql after a repair) is summed."""
    out: Dict[str, float] = {}
    for t in timings:
        out[t["step"]] = round(out.get(t["step"], 0.0) + float(t["ms"]), 1)
    return out


def summarise(provider: str, records: List[Dict[str, Any]]) -> Dict[str, Any]:
    t = totals(records)
    t["cost_usd"] = cost_usd(provider, t["input_tokens"], t["output_tokens"])
    t["by_call"] = records
    return t
