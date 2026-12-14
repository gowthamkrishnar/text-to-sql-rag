"""
Retrieval for the LangChain pipeline, built on `langchain-chroma`.

Two Chroma collections per embedding model:
  * tables   - one text card per table (same cards as the old pipeline, rag_service.build_cards)
               metadata: {"kind": "table", "table": "<name>"}
  * examples - the project's solved question -> SQL pairs (app/data/rag_examples.json)
               metadata: {"kind": "example", "sql": ..., "tables": "a,b", "uses_<table>": True/False ...}

RBAC layer 1 (retrieval): both searches take the role's allowed tables and pass them to Chroma as a
metadata filter, so a table the role may not use can never be retrieved into the prompt, and neither can an
example whose SQL touches such a table. The filter runs inside the vector store, before ranking, not as
"retrieve everything and drop some afterwards".

Why separate collections from the old index (backend/rag_store): the old collections store vectors from one
embedding model and have no per-table metadata on examples. Vectors from Gemini and from Ollama live in
different spaces, so each provider gets its own collections, named after the model and a hash of the content
(a schema change gives a new, freshly built collection).
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import threading
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

import sqlglot
from langchain_chroma import Chroma
from langchain_core.documents import Document
from sqlglot import exp

from app.security.sql_ast import tables_in_sql
from app.services.rag_service import build_cards, expand_tables, norm_question

logger = logging.getLogger(__name__)

BUILD_BATCH = 20   # texts embedded and saved together while building an index
EXAMPLES_PATH = os.path.join(os.path.dirname(__file__), "..", "data", "rag_examples.json")


def load_project_examples(path: str = EXAMPLES_PATH) -> List[Dict[str, str]]:
    """The project's own solved examples (source 'project'); Spider pairs are not used here."""
    with open(path, "r", encoding="utf-8") as f:
        items = json.load(f)
    return [it for it in items if it.get("source", "project") == "project"]


def _flag(table: str) -> str:
    """Metadata key that says whether an example uses this table, e.g. uses_students."""
    return f"uses_{table}"


def example_filter(all_tables: Iterable[str], allowed: Optional[Set[str]]) -> Optional[Dict[str, Any]]:
    """
    Chroma `where` filter keeping only examples that use no forbidden table.
    Every example stores uses_<table> for EVERY table (True/False), so "uses_x == False" is always defined.
    """
    if allowed is None:
        return None
    forbidden = sorted(set(all_tables) - set(allowed))
    clauses = [{_flag(t): False} for t in forbidden]
    if not clauses:
        return None
    return clauses[0] if len(clauses) == 1 else {"$and": clauses}


def table_filter(allowed: Optional[Set[str]]) -> Optional[Dict[str, Any]]:
    if allowed is None:
        return None
    return {"table": {"$in": sorted(allowed) or ["__none__"]}}


@dataclass
class Retrieved:
    tables: List[str]                       # final tables for the prompt (retrieved + FK expansion, all allowed)
    table_scores: List[Tuple[str, float]]   # straight from the vector search
    examples: List[Dict[str, Any]]          # {question, sql, score}
    rerank_scores: List[Tuple[str, float]] = field(default_factory=list)   # reranker's order, if one is used


class LangChainRetriever:
    """Wraps two langchain-chroma vector stores and applies the role's table filter on every search."""

    def __init__(self, embeddings, schema: Dict[str, Dict[str, Any]], embed_name: str,
                 client=None, store_path: Optional[str] = None,
                 descriptions: Optional[Dict[str, str]] = None,
                 examples: Optional[List[Dict[str, str]]] = None, reranker: Any = None, rerank_candidates: int = 12):
        """`reranker` (app/lc/hf_models.Reranker) re-orders the first `rerank_candidates` tables of the vector search."""
        self.embeddings = embeddings
        self.schema = schema
        self.reranker = reranker
        self.rerank_candidates = rerank_candidates
        self.all_tables = sorted(schema)
        self.cards = build_cards(schema, descriptions or {})
        self.examples = examples if examples is not None else load_project_examples()
        if client is None:
            from app.services.vector_store import _get_chroma_client  # one shared client per folder

            client = _get_chroma_client(store_path)
        safe = "".join(ch if ch.isalnum() else "_" for ch in embed_name)[:40]
        table_sig = hashlib.sha256((json.dumps(self.cards, sort_keys=True) + embed_name).encode()).hexdigest()[:10]
        ex_sig = hashlib.sha256((json.dumps(self.examples, sort_keys=True) + ",".join(self.all_tables)
                                 + embed_name).encode()).hexdigest()[:10]
        cosine = {"hnsw:space": "cosine"}
        self.table_store = Chroma(collection_name=f"lc_tables_{safe}_{table_sig}", embedding_function=embeddings,
                                  client=client, collection_metadata=cosine)
        self.example_store = Chroma(collection_name=f"lc_examples_{safe}_{ex_sig}", embedding_function=embeddings,
                                    client=client, collection_metadata=cosine)
        self._lock = threading.Lock()
        self._built = False
        self._qcache: "OrderedDict[str, List[float]]" = OrderedDict()

    # -- index building (first use only) --------------------------------------------------
    def ensure_built(self) -> None:
        with self._lock:
            if self._built:
                return
            docs = {f"table:{t}": Document(page_content=card, metadata={"kind": "table", "table": t})
                    for t, card in self.cards.items()}
            self._add_missing(self.table_store, docs)
            if self.example_store._collection.count() < len(self.examples):
                docs = {}
                for ex in self.examples:
                    # sql None = an example of a question the database cannot answer (clinical mode)
                    used = self._tables_of(ex["sql"]) if ex["sql"] else set()
                    meta: Dict[str, Any] = {"kind": "example", "sql": ex["sql"] or "", "tables": ",".join(sorted(used))}
                    meta.update({_flag(t): (t in used) for t in self.all_tables})
                    docs[ex["id"]] = Document(page_content=ex["question"], metadata=meta)
                self._add_missing(self.example_store, docs)
            self._built = True

    @staticmethod
    def _add_missing(store: Chroma, docs: Dict[str, Document]) -> None:
        """
        Embeds and saves in small batches, skipping what is already stored. If the embedding service hits its limit
        half-way, the saved batches stay and the next call continues from there (EHRSQL has about 1,000 examples, which
        is more than the free Gemini limit of one day).
        """
        if store._collection.count() >= len(docs):
            return
        have = set(store.get(include=[])["ids"])
        missing = [i for i in docs if i not in have]
        for start in range(0, len(missing), BUILD_BATCH):
            ids = missing[start:start + BUILD_BATCH]
            store.add_documents([docs[i] for i in ids], ids=ids)

    def _tables_of(self, sql: str) -> Set[str]:
        """Tables an example uses, as they are named in this schema ('patients', or 'ehrsql.patients' in a big catalogue)."""
        if not any("." in t for t in self.schema):
            return tables_in_sql(sql)
        tree = sqlglot.parse_one(sql, read="sqlite")
        names = {f"{t.db}.{t.name}".lower() if t.db else t.name.lower() for t in tree.find_all(exp.Table)}
        return {n for n in names if n in self.schema}

    def _embed_question(self, question: str) -> List[float]:
        """One embedding per question, reused for both searches (and cached: evals repeat questions)."""
        with self._lock:
            if question in self._qcache:
                self._qcache.move_to_end(question)
                return self._qcache[question]
        vec = self.embeddings.embed_query(question)
        with self._lock:
            self._qcache[question] = vec
            while len(self._qcache) > 512:
                self._qcache.popitem(last=False)
        return vec

    # -- searches ---------------------------------------------------------------------------
    def as_table_retriever(self, allowed: Optional[Set[str]] = None, k: int = 4):
        """A standard LangChain retriever (Runnable) over the table cards, already filtered for the role."""
        self.ensure_built()
        kwargs: Dict[str, Any] = {"k": k}
        f = table_filter(allowed)
        if f:
            kwargs["filter"] = f
        return self.table_store.as_retriever(search_kwargs=kwargs)

    def retrieve(self, question: str, allowed: Optional[Set[str]] = None, table_k: int = 4,
                 example_k: int = 4, max_tables: int = 6, holdout: bool = False,
                 tables_from_examples: int = 0) -> Retrieved:
        """
        Tables + examples for one question, restricted to `allowed` tables (None = every table).
        holdout=True skips an example whose question is identical to this one (fair evaluation).
        tables_from_examples=n also adds the tables used by the n most similar solved examples: a similar question usually
        needs the same tables, even when its wording does not resemble the table's description.
        """
        self.ensure_built()
        vec = self._embed_question(question)

        wanted = max(table_k, self.rerank_candidates) if self.reranker else table_k
        hits = self.table_store.similarity_search_by_vector_with_relevance_scores(
            vec, k=min(wanted, len(self.cards)), filter=table_filter(allowed))
        # This langchain-chroma method returns cosine DISTANCE (lower = closer); report similarity = 1 - distance
        scored = [(d.metadata["table"], round(1.0 - float(dist), 4)) for d, dist in hits]
        reranked: List[Tuple[str, float]] = []
        if self.reranker:
            # A cross-encoder reads question and card together: slower than comparing vectors, usually more precise
            names = [t for t, _ in scored]
            marks = self.reranker.score(question, [self.cards[t] for t in names])
            reranked = sorted(((t, round(float(m), 4)) for t, m in zip(names, marks)), key=lambda x: -x[1])
        top = [t for t, _ in (reranked or scored)][:table_k]
        examples: List[Dict[str, Any]] = []
        if example_k > 0:
            skip = norm_question(question) if holdout else None
            ex_hits = self.example_store.similarity_search_by_vector_with_relevance_scores(
                vec, k=min(example_k + 3, len(self.examples)), filter=example_filter(self.all_tables, allowed))
            for d, dist in ex_hits:
                if skip and norm_question(d.page_content) == skip:
                    continue
                examples.append({"question": d.page_content, "sql": d.metadata["sql"],
                                 "tables": [t for t in d.metadata["tables"].split(",") if t], "score": round(1.0 - float(dist), 4)})
                if len(examples) == example_k:
                    break
        if tables_from_examples:
            # Example tables first: with a limit of max_tables they are the safer choice (decided on the EHRSQL validation
            # split, see DECISIONS.md)
            known = [t for ex in examples[:tables_from_examples] if ex["sql"] for t in ex["tables"] if t in self.schema]
            top = list(dict.fromkeys(known + top))
        # Add tables needed to JOIN the retrieved ones (same rule as the old pipeline), but only allowed ones
        expanded = expand_tables(top, self.schema, max_tables)
        final = [t for t in expanded if allowed is None or t in allowed]
        return Retrieved(final, scored, examples, reranked)


# ---------------------------------------------------------------------------------------------
# One retriever per (provider, schema) for the web app and the evaluation
# ---------------------------------------------------------------------------------------------
_retrievers: Dict[Tuple[str, str], LangChainRetriever] = {}
_retrievers_lock = threading.Lock()


def get_retriever(provider: str, schema: Dict[str, Dict[str, Any]]) -> LangChainRetriever:
    from app.core.config import settings
    from app.lc.models import get_embeddings
    from app.services.schema_hints import load_descriptions

    embed_name = (f"gemini_{settings.GEMINI_EMBEDDING_MODEL}" if provider.startswith("gemini")
                  else f"ollama_{settings.OLLAMA_EMBED_MODEL}")
    key = (embed_name, hashlib.sha256(json.dumps(sorted(schema)).encode()).hexdigest())
    with _retrievers_lock:
        r = _retrievers.get(key)
        if r is None:
            r = LangChainRetriever(get_embeddings(provider), schema, embed_name,
                                   store_path=settings.LC_STORE_PATH, descriptions=load_descriptions())
            _retrievers[key] = r
        return r


def reset_retrievers() -> None:
    with _retrievers_lock:
        _retrievers.clear()


def format_examples_for_prompt(examples: Sequence[Dict[str, Any]]) -> str:
    if not examples:
        return "(no solved examples available for the tables you may use)"
    return "\n\n".join(f"Q: {e['question']}\n" + (f"SQL: {e['sql'].strip().rstrip(';')};" if e["sql"] else
                                                   "answerable: false (these tables do not contain it)") for e in examples)
