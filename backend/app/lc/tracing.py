"""
LangSmith tracing for the LangGraph pipeline, with the result data removed. Off unless LC_TRACING=true.

What a trace shows: one run per /ask request, a child run per graph step (authorize, retrieve_schema, ...) and per
model call, each with its latency; model runs also carry the token counts. Tags/metadata record role and provider,
so LangSmith can filter e.g. "all viewer requests" or "all repaired runs".

What is NEVER sent: result rows and the answer text built from them. execute_sql holds the rows BEFORE masking, so
without this redaction a trace would copy personal data (names, e-mails) to LangSmith's servers. `redact` replaces
them with a row count, on inputs and outputs of every run, via the LangSmith client's hide_inputs/hide_outputs.
The question, the schema text and the SQL ARE sent: that is what makes a trace useful for debugging.

Why our own switch (LC_TRACING) instead of LangChain's LANGSMITH_TRACING: with LANGSMITH_TRACING=true LangChain
adds its own tracer (without this redaction) to every LangChain call. We pass a tracer that uses the redacting
client in the run config instead; LangChain then adds no second tracer for those calls.
"""
from __future__ import annotations

import functools
import logging
import threading
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

# State / output keys whose values come from the database result
REDACTED_KEYS = {"rows", "summary"}
_MAX_DEPTH = 8

_client = None
_client_lock = threading.Lock()


def enabled() -> bool:
    from app.core.config import settings

    return bool(settings.LC_TRACING and settings.LANGSMITH_API_KEY)


def redact(value: Any, _depth: int = 0) -> Any:
    """Copy of `value` with every REDACTED_KEYS entry replaced by a short placeholder (dicts and lists, recursive)."""
    if _depth > _MAX_DEPTH:
        return value
    if isinstance(value, dict):
        out = {}
        for k, v in value.items():
            if k in REDACTED_KEYS and v:
                out[k] = f"[{len(v)} rows hidden]" if isinstance(v, list) else "[hidden: built from result rows]"
            else:
                out[k] = redact(v, _depth + 1)
        return out
    if isinstance(value, (list, tuple)):
        return [redact(v, _depth + 1) for v in value]
    return value


def get_client():
    """One LangSmith client for the process, with redaction on inputs and outputs."""
    global _client
    from langsmith import Client

    from app.core.config import settings

    with _client_lock:
        if _client is None:
            _client = Client(api_key=settings.LANGSMITH_API_KEY, api_url=settings.LANGSMITH_ENDPOINT or None,
                             hide_inputs=redact, hide_outputs=redact)
        return _client


def set_client(client) -> None:
    """Tests inject a client here."""
    global _client
    with _client_lock:
        _client = client


def run_config(role: str, provider: str, extra_tags: Optional[List[str]] = None) -> Dict[str, Any]:
    """RunnableConfig for one graph run: the redacting tracer (if tracing is on), tags and metadata."""
    from app.core.config import settings

    tags = [f"role:{role}", f"provider:{provider}", "pipeline:langgraph"] + list(extra_tags or [])
    config: Dict[str, Any] = {"run_name": "text-to-sql /ask", "tags": tags,
                              # the username is not sent; the role is enough to filter traces
                              "metadata": {"role": role, "provider": provider}}
    if enabled():
        try:
            from langchain_core.tracers.langchain import LangChainTracer

            config["callbacks"] = [LangChainTracer(client=get_client(), project_name=settings.LANGSMITH_PROJECT)]
        except Exception as exc:  # tracing must never break a request
            logger.warning("LangSmith tracing disabled for this run: %s", exc)
    return config


def flush() -> None:
    """Send buffered traces now (scripts call this before exiting)."""
    if _client is not None:
        try:
            _client.flush()
        except Exception as exc:
            logger.debug("LangSmith flush failed: %s", exc)


def trace_old_gemini(fn):
    """
    Decorator for the old pipeline's REST call (services/llm_client.call_gemini): when tracing is on, the call shows
    in the same LangSmith project as an 'llm' run with latency and token counts. The API key argument is never
    part of the trace (only the prompt is passed to the traced function).
    """
    @functools.wraps(fn)
    def wrapper(prompt, api_key, *args, **kwargs):
        if not enabled():
            return fn(prompt, api_key, *args, **kwargs)
        try:
            from langsmith import traceable, tracing_context

            from app.core.config import settings
        except Exception:  # pragma: no cover
            return fn(prompt, api_key, *args, **kwargs)

        def gemini_old_pipeline(prompt: str):
            return fn(prompt, api_key, *args, **kwargs)

        traced = traceable(run_type="llm", name="gemini (old pipeline)", process_outputs=_old_outputs,
                           tags=["pipeline:old"])(gemini_old_pipeline)
        with tracing_context(enabled=True, client=get_client(), project_name=settings.LANGSMITH_PROJECT):
            return traced(prompt)
    return wrapper


def _old_outputs(result: Any) -> Dict[str, Any]:
    res = result.get("output", result) if isinstance(result, dict) else result
    inp = getattr(res, "prompt_tokens", None) or 0
    out = getattr(res, "output_tokens", None) or 0
    return {"text": getattr(res, "text", str(res)), "model": getattr(res, "model", None),
            "usage_metadata": {"input_tokens": inp, "output_tokens": out, "total_tokens": inp + out}}
