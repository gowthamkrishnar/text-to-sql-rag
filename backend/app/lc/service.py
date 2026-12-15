"""
Builds the real graph: live database schema, the existing safe executor, the audit log, and the provider's
model + retriever. One compiled graph per provider is cached for the web app.
"""
from __future__ import annotations

import threading
from typing import Dict, Optional

from app.core.config import settings
from app.lc.graph import GraphDeps, build_graph
from app.lc.models import current_provider, max_repairs

_graphs: Dict[str, object] = {}
_lock = threading.Lock()


def make_deps(provider: Optional[str] = None, audit=True) -> GraphDeps:
    from app.db.session import get_prompt_schema, reader_engine
    from app.security.audit import get_audit_log
    from app.services.executor_service import executor_service

    name = current_provider(provider)
    return GraphDeps(
        provider=name,
        schema=get_prompt_schema(),       # same annotated schema (descriptions + allowed values) as the old path
        # RBAC layer 3: the existing executor runs on the read-only login with timeout and row cap
        execute=lambda sql: executor_service.execute_query(sql),
        audit=get_audit_log() if audit else None,
        max_repairs=max_repairs(name),
        write_dialect="sqlite" if reader_engine.dialect.name == "sqlite" else "postgres",
        table_k=settings.LC_TABLE_TOP_K,
        example_k=settings.LC_EXAMPLE_TOP_K,
        max_tables=settings.LC_MAX_TABLES,
        answer_with_llm=settings.LC_ANSWER_WITH_LLM,
        retry_attempts=settings.LC_TRANSIENT_ATTEMPTS,
        retry_backoff_s=settings.LC_TRANSIENT_BACKOFF_S,
    )


def get_graph(provider: Optional[str] = None):
    name = current_provider(provider)
    with _lock:
        graph = _graphs.get(name)
        if graph is None:
            graph = _graphs[name] = build_graph(make_deps(name))
        return graph
