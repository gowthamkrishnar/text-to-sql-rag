"""
API of the LangGraph pipeline with role-based access control.

    POST /ask     header X-API-Key, body {"question": "..."}  -> answer as the key's user and role
    GET  /audit   header X-API-Key of an admin                -> recent audit records
    GET  /health  no auth                                     -> database, providers, policies

The role always comes from the API key (app/security/auth.py), never from the request body, so a client
cannot ask for a stronger role. The old dashboard API under /api/* is unchanged.
"""
from __future__ import annotations

import logging
import time
from typing import Any, Dict, Optional

from fastapi import APIRouter, Header, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import text

from app.core.config import settings
from app.security.auth import User, authenticate, load_accounts

logger = logging.getLogger(__name__)
router = APIRouter(tags=["RBAC pipeline (LangGraph)"])


class AskRequest(BaseModel):
    question: str = Field(..., min_length=1, max_length=1000)


def _require_user(api_key: Optional[str], question: Optional[str] = None) -> User:
    user = authenticate(api_key)
    if user is None:
        # A failed login is a request too: it goes in the audit log (without the key itself)
        try:
            from app.security.audit import get_audit_log

            get_audit_log().write({"username": None, "role": None, "question": question, "decision": "refused",
                                   "refusal_reason": "missing or invalid API key", "latency_ms": 0,
                                   "provider": None})
        except Exception as exc:
            logger.error("AUDIT WRITE FAILED: %s", exc)
        raise HTTPException(status_code=401, detail="Missing or invalid X-API-Key.")
    return user


@router.post("/ask")
def ask(request: AskRequest, x_api_key: Optional[str] = Header(default=None)) -> Dict[str, Any]:
    user = _require_user(x_api_key, request.question)
    from app.lc.graph import public_result, run_question
    from app.lc.models import ProviderUnavailable, current_provider
    from app.lc.service import get_graph

    try:
        graph = get_graph()
    except ProviderUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    provider = current_provider()
    state = run_question(graph, request.question, user.username, user.role, provider=provider)
    return {"user": user.username, "role": user.role, "provider": provider, **public_result(state)}


@router.get("/audit")
def audit(limit: int = Query(50, ge=1, le=500), username: Optional[str] = None,
          x_api_key: Optional[str] = Header(default=None)) -> Dict[str, Any]:
    user = _require_user(x_api_key)
    if user.role != "admin":
        raise HTTPException(status_code=403, detail="Only the admin role may read the audit log.")
    from app.security.audit import get_audit_log

    return {"records": get_audit_log().recent(limit, username)}


@router.get("/health")
def health() -> Dict[str, Any]:
    from app.db.session import engine
    from app.lc.models import current_provider, provider_status
    from app.security.policy import PolicyError, load_policies

    t0 = time.perf_counter()
    db_ok = False
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
            db_ok = True
    except Exception:
        pass
    try:
        roles = sorted(load_policies())
        policy_error = None
    except PolicyError as exc:
        roles, policy_error = [], str(exc)
    try:
        provider = current_provider()
        provider_problem = provider_status(provider)
    except Exception as exc:
        provider, provider_problem = settings.LLM_PROVIDER, str(exc)
    return {
        "status": "ok" if db_ok and not policy_error and not provider_problem else "degraded",
        "database": {"connected": db_ok, "dialect": engine.dialect.name},
        "llm_provider": {"name": provider, "ready": provider_problem is None, "problem": provider_problem},
        "rbac": {"roles": roles, "policy_error": policy_error, "enabled_demo_users": len(load_accounts())},
        # Which tracers (with result rows removed) are on; never the keys themselves
        "tracing": {"langsmith": bool(settings.LC_TRACING and settings.LANGSMITH_API_KEY),
                    "project": settings.LANGSMITH_PROJECT if settings.LC_TRACING else None,
                    "langfuse": bool(settings.LANGFUSE_TRACING and settings.LANGFUSE_PUBLIC_KEY and settings.LANGFUSE_SECRET_KEY)},
        "checked_in_ms": round((time.perf_counter() - t0) * 1000, 1),
    }
