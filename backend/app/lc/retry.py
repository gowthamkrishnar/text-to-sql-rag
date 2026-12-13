"""
Which errors are worth retrying, for LangGraph's RetryPolicy.

A TEMPORARY failure (rate limit 429, server error 5xx, timeout, dropped connection) often succeeds a few seconds
later, so the graph repeats the same model/embedding call with growing waits (see build_graph).
Everything else is NOT retried here:
  * broken SQL or a database error -> the repair_sql node (asks the model for a corrected query, max 2)
  * a security refusal             -> never retried at all
  * a bad API key, unknown model   -> retrying cannot help, so the request fails at once
"""
from __future__ import annotations

import re

TRANSIENT_STATUS = {408, 429, 500, 502, 503, 504}
_TRANSIENT_TEXT = re.compile(
    r"\b(429|500|502|503|504)\b|resource[_ ]exhausted|unavailable|deadline[_ ]exceeded|overloaded|"
    r"rate[ -]?limit|too many requests|timed? ?out|temporarily|connection (reset|refused|aborted|error)|"
    r"server disconnected",
    re.IGNORECASE)


def _network_errors() -> tuple:
    """
    Timeout / connection classes of httpx AND httpcore. httpcore's errors are NOT subclasses of httpx's: the Gemini
    client let `httpcore.RemoteProtocolError: Server disconnected` through during the evaluation, which an
    httpx-only check missed (found in the 2026-12-10 run, see DECISIONS.md).
    """
    classes = []
    for module, names in (("httpx", ("TimeoutException", "NetworkError", "RemoteProtocolError")),
                          ("httpx2", ("TimeoutException", "NetworkError", "RemoteProtocolError")),
                          ("httpcore", ("TimeoutException", "NetworkError", "RemoteProtocolError"))):
        try:
            mod = __import__(module)
        except ImportError:  # pragma: no cover
            continue
        classes += [getattr(mod, n) for n in names if hasattr(mod, n)]
    return tuple(classes)


def _status(exc: BaseException):
    for attr in ("status_code", "code", "status"):
        value = getattr(exc, attr, None)
        if isinstance(value, int):
            return value
    response = getattr(exc, "response", None)
    value = getattr(response, "status_code", None)
    return value if isinstance(value, int) else None


def is_transient(exc: BaseException) -> bool:
    """True for errors a retry can fix. Looks at the exception and the errors it was raised from."""
    seen = 0
    while exc is not None and seen < 5:
        if isinstance(exc, (TimeoutError, ConnectionError)):
            return True
        if isinstance(exc, _network_errors()):
            return True
        status = _status(exc)
        if status is not None:
            return status in TRANSIENT_STATUS
        if _TRANSIENT_TEXT.search(str(exc)[:500]):
            return True
        exc = exc.__cause__ or exc.__context__
        seen += 1
    return False
