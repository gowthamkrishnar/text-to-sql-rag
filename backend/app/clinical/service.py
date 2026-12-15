"""
Builds the clinical version of the LangGraph pipeline: same graph, other dependencies.

What differs from the university demo: the schema (RAG cards from app/data/clinical), the policies
(config/clinical_policies.yaml), the retrieval models, the prompt notes, and a database login that can read only the
clinical schemas. One compiled graph is cached per (dataset, model).
"""
from __future__ import annotations

import logging
import os
import threading
from typing import Any, Dict, Optional, Tuple

from app.clinical.datasets import get_dataset, load_examples, load_schema
from app.core.config import settings
from app.lc.graph import GraphDeps, build_graph
from app.lc.models import ProviderUnavailable, current_provider, get_embeddings, max_repairs
from app.security.policy import get_clinical_policy

logger = logging.getLogger(__name__)
_lock = threading.Lock()
_graphs: Dict[Tuple[str, str], Any] = {}
_retrievers: Dict[Tuple[str, str, str], Any] = {}
_executors: Dict[str, Any] = {}


def embedding_name(provider: str) -> str:
    """Which embedding model to use. A local language model gets a local embedding model: nothing leaves the machine."""
    name = settings.CLINICAL_EMBEDDING or ("gemini" if provider == "gemini" else settings.CLINICAL_LOCAL_EMBEDDING)
    if provider != "gemini" and name == "gemini":
        raise ProviderUnavailable("CLINICAL_EMBEDDING=gemini would send questions to Google although a local model was "
                                  "chosen. Leave it empty or use an hf: / ollama: model.")
    return name


def make_embeddings(name: str) -> Tuple[Any, str]:
    """(embedding model, name used for its own Chroma collections; vectors of different models are never mixed)."""
    kind, _, model = name.partition(":")
    if kind == "gemini":
        return get_embeddings("gemini"), f"gemini_{settings.GEMINI_EMBEDDING_MODEL}"
    if kind == "hf" and model:
        from app.lc.hf_models import LocalEmbeddings

        return LocalEmbeddings(model), f"hf_{model.split('/')[-1]}"
    if kind == "ollama" and model:
        from langchain_ollama import OllamaEmbeddings

        return OllamaEmbeddings(model=model, base_url=settings.OLLAMA_BASE_URL), f"ollama_{model}"
    raise ProviderUnavailable(f"Unknown embedding model '{name}'. Use gemini, hf:<model> or ollama:<model>.")


def make_reranker(name: str) -> Optional[Any]:
    if not name:
        return None
    from app.lc.hf_models import Reranker

    return Reranker(name.removeprefix("hf:"))


def get_clinical_retriever(dataset: str, embedding: str, reranker: str = ""):
    from app.lc.retriever import LangChainRetriever

    key = (dataset, embedding, reranker)
    with _lock:
        if key not in _retrievers:
            schema = load_schema(dataset)
            model, label = make_embeddings(embedding)
            _retrievers[key] = LangChainRetriever(
                model, schema, f"{dataset}_{label}", store_path=settings.LC_STORE_PATH,
                descriptions={t: i["description"] for t, i in schema.items()}, examples=load_examples(dataset),
                reranker=make_reranker(reranker))
        return _retrievers[key]


SQLITE_FILES = {"synthea": "synthea.sqlite", "ehrsql": "ehrsql-2024/data/mimic_iv/mimic_iv.sqlite"}


def get_clinical_executor(dataset: str):
    """Runs validated SQL on PostgreSQL as clinical_reader, with search_path set to the dataset's schema."""
    from sqlalchemy import create_engine

    from app.services.executor_service import SQLExecutorService

    with _lock:
        if dataset not in _executors:
            if settings.CLINICAL_SQLITE_DIR:
                path = os.path.join(settings.CLINICAL_SQLITE_DIR, SQLITE_FILES[dataset])
                engine = create_engine(f"sqlite:///file:{path}?mode=ro&uri=true", connect_args={"check_same_thread": False})
                _executors[dataset] = SQLExecutorService(engine, search_path=dataset)
                return _executors[dataset]
            from sqlalchemy.engine import make_url

            url = make_url(settings.DATABASE_URL).set(username=settings.CLINICAL_READER_USER,
                                                      password=settings.CLINICAL_READER_PASSWORD)
            # No fallback to the owner login: if clinical_reader is missing, queries fail (run scripts/load_*.py)
            engine = create_engine(url, pool_pre_ping=True, pool_size=5, connect_args={"connect_timeout": 5})
            _executors[dataset] = SQLExecutorService(engine, search_path=get_dataset(dataset).name)
        return _executors[dataset]


def make_clinical_deps(dataset: str, provider: Optional[str] = None, audit: bool = True, execute=None,
                       write_dialect: str = "", **overrides) -> GraphDeps:
    from app.security.audit import get_audit_log

    write_dialect = write_dialect or ("sqlite" if settings.CLINICAL_SQLITE_DIR else "postgres")

    ds = get_dataset(dataset)
    name = current_provider(provider)
    deps = dict(
        provider=name, schema=load_schema(dataset), dataset=ds, db_schema=ds.name,
        execute=execute or (lambda sql: get_clinical_executor(dataset).execute_query(sql)),
        retriever=overrides.pop("retriever", None) or get_clinical_retriever(dataset, embedding_name(name),
                                                                             settings.CLINICAL_RERANKER),
        audit=get_audit_log() if audit else None,
        get_policy=lambda role: get_clinical_policy(dataset, role),
        max_repairs=max_repairs(name), write_dialect=write_dialect,
        table_k=settings.CLINICAL_TABLE_TOP_K, example_k=settings.CLINICAL_EXAMPLE_TOP_K,
        max_tables=settings.CLINICAL_MAX_TABLES, tables_from_examples=settings.CLINICAL_TABLES_FROM_EXAMPLES, answer_with_llm=False,
        retry_attempts=settings.LC_TRANSIENT_ATTEMPTS, retry_backoff_s=settings.LC_TRANSIENT_BACKOFF_S,
    )
    deps.update(overrides)
    return GraphDeps(**deps)


def get_clinical_graph(dataset: str, provider: Optional[str] = None):
    key = (dataset, current_provider(provider))
    with _lock:
        graph = _graphs.get(key)
    if graph is None:
        graph = build_graph(make_clinical_deps(dataset, key[1]))
        with _lock:
            _graphs[key] = graph
    return graph
