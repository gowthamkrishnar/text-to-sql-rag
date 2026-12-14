"""
Which embedding model and reranker find the right tables? (Phase 3b; needs no language model)

    backend/venv/bin/python -m evals.clinical.retrieval_eval                    # every model
    backend/venv/bin/python -m evals.clinical.retrieval_eval --embeddings gemini

Questions: the answerable ones of the fixed EHRSQL test sample. Correct tables: those in the gold SQL. Catalogue: all 36 clinical
tables (EHRSQL + Synthea), so similar tables of the other dataset compete.
Two measurements per model:
  recall@k      vector search alone (question against table cards), optionally re-ordered by a reranker
  whole system  what the app does: top 5 tables + tables of the 3 most similar solved examples + foreign-key neighbours,
                at most 9 tables. This is what the language model really gets.
Writes results/clinical/retrieval_models.json; models already in the file are kept, so the run can be split over days.
"""
from __future__ import annotations

import argparse
import time
from typing import Any, Dict, List, Optional

from evals.clinical import common
from evals.clinical.catalog import catalog, gold_tables
from evals.clinical.ehrsql_eval import questions
from evals.clinical.stats import paired, spread, wilson

EMBEDDINGS = ["gemini", "hf:BAAI/bge-small-en-v1.5", "hf:BAAI/bge-base-en-v1.5", "hf:intfloat/e5-base-v2",
              "hf:sentence-transformers/all-MiniLM-L6-v2", "hf:nomic-ai/nomic-embed-text-v1.5",
              "hf:NeuML/pubmedbert-base-embeddings", "hf:ncbi/MedCPT"]
RERANKERS = ["", "hf:BAAI/bge-reranker-base", "hf:cross-encoder/ms-marco-MiniLM-L-6-v2"]   # plus hf:ncbi/MedCPT-Cross-Encoder, run with --rerankers
KS = (1, 3, 5, 8, 10)
CANDIDATES = 15            # tables handed to the reranker


def make_ranker(schema: Dict[str, Dict], embedding: str):
    """question -> tables, best first (vector search only)."""
    from app.lc.retriever import LangChainRetriever

    emb = common.CachedEmbeddings(embedding)
    r = LangChainRetriever(emb, schema, f"cat{len(schema)}_{emb.label}", store_path=str(common.WORK / "chroma"), examples=[],
                           descriptions={t: i.get("description") or "" for t, i in schema.items()})
    emb.embed_documents(list(r.cards.values()))
    return r, lambda q: [t for t, _ in r.retrieve(q, table_k=max(CANDIDATES, max(KS)), example_k=0).table_scores]


def measure(items: List[Dict[str, Any]], rankings: Dict[str, List[str]], ms: Optional[List[float]] = None) -> Dict[str, Any]:
    out: Dict[str, Any] = {"n": len(items)}
    for k in KS:
        shares, full = [], 0
        for it in items:
            gold = gold_tables(it["query"])
            found = gold & set(rankings[it["id"]][:k])
            shares.append(len(found) / len(gold))
            full += found == gold
        out[f"recall@{k}"] = round(100 * sum(shares) / len(shares), 1)
        out[f"all_tables@{k}"] = wilson(full, len(items))
    if ms:
        out["extra_ms_per_question"] = spread(ms)
    return out


def system_recall(schema, embedding: str, items, reranker=None) -> Dict[str, Any]:
    from app.core.config import settings
    from app.lc.retriever import LangChainRetriever
    from evals.clinical.catalog import prefixed_examples

    emb = common.CachedEmbeddings(embedding)
    r = LangChainRetriever(emb, schema, f"system{len(schema)}_{emb.label}", store_path=str(common.WORK / "chroma"),
                           examples=prefixed_examples(), reranker=reranker, rerank_candidates=CANDIDATES,
                           descriptions={t: i.get("description") or "" for t, i in schema.items()})
    full, sizes = 0, []
    for it in items:
        got = r.retrieve(it["question"], table_k=settings.CLINICAL_TABLE_TOP_K, example_k=settings.CLINICAL_EXAMPLE_TOP_K,
                         max_tables=settings.CLINICAL_MAX_TABLES, holdout=True,
                         tables_from_examples=settings.CLINICAL_TABLES_FROM_EXAMPLES).tables
        full += gold_tables(it["query"]) <= set(got)
        sizes.append(len(got))
    return {"all_tables_found": wilson(full, len(items)), "tables_sent": spread(sizes)}


class CachedReranker:
    """Reranker with the scores of rerank() on disk, for system_recall and the scale test."""

    def __init__(self, model: str):
        import json

        from app.clinical.service import make_reranker

        self.path = common.WORK / f"rerank_{model.split('/')[-1]}.json"
        self.cache = json.loads(self.path.read_text()) if self.path.exists() else {}
        self.inner, self.ms = make_reranker(model), []

    def score(self, question, cards):
        import hashlib

        keys = [hashlib.md5(f"{question}|{c}".encode()).hexdigest() for c in cards]
        todo = [i for i, k in enumerate(keys) if k not in self.cache]
        if todo:
            t0 = time.perf_counter()
            for i, s in zip(todo, self.inner.score(question, [cards[i] for i in todo])):
                self.cache[keys[i]] = s
            if len(todo) == len(keys):
                self.ms.append((time.perf_counter() - t0) * 1000)
        return [self.cache[k] for k in keys]

    def save(self):
        import json

        self.path.write_text(json.dumps(self.cache))


def rerank(retriever, scorer: CachedReranker, items, rankings):
    """Re-order the first CANDIDATES tables of the vector search."""
    out = {}
    for it in items:
        names = rankings[it["id"]][:CANDIDATES]
        marks = dict(zip(names, scorer.score(it["question"], [retriever.cards[t] for t in names])))
        out[it["id"]] = sorted(names, key=lambda t: -marks[t]) + rankings[it["id"]][CANDIDATES:]
    scorer.save()
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--embeddings", nargs="*", default=EMBEDDINGS)
    ap.add_argument("--rerankers", nargs="*", default=RERANKERS)
    ap.add_argument("--n", type=int, default=300)
    ap.add_argument("--split", default="test", choices=["valid", "test"], help="valid = for design choices; own result file")
    a = ap.parse_args()
    common.prepare()
    items = [q for q in questions(a.split, a.n) if q["answerable"]]
    schema = catalog(36)
    name_of_file = "retrieval_models" + ("_valid" if a.split == "valid" else "")
    data = common.load(name_of_file) or {"models": {}, "hits_at_5": {}}
    for emb in a.embeddings:
        retriever, rank = make_ranker(schema, emb)
        try:
            base = {it["id"]: rank(it["question"]) for it in items}
        except common.OutOfQuota as exc:
            print(f"{emb}: {exc}")
            continue
        for rr in a.rerankers:
            scorer = CachedReranker(rr) if rr else None
            ranks = rerank(retriever, scorer, items, base) if scorer else base
            name = emb + (f" + {rr}" if rr else "")
            data["models"][name] = {"embedding": emb, "reranker": rr or None, **measure(items, ranks, scorer.ms if scorer else None),
                                    "whole_system": system_recall(schema, emb, items, scorer)}
            data["hits_at_5"][name] = {it["id"]: gold_tables(it["query"]) <= set(ranks[it["id"]][:5]) for it in items}
            m = data["models"][name]
            print(f"{name:<88} recall@3 {m['recall@3']:>5}  @5 {m['recall@5']:>5}  @8 {m['recall@8']:>5}  all tables@5 "
                  f"{m['all_tables@5']['k']}/{m['n']}  whole system "
                  f"{m['whole_system']['all_tables_found']['k']}/{m['n']}", flush=True)
            data["meta"] = common.meta(questions=len(items), tables=len(schema), split=a.split, candidates=CANDIDATES)
            if "gemini" in data["hits_at_5"]:
                data["vs_gemini_all_tables@5"] = {m: paired(h, data["hits_at_5"]["gemini"])
                                                  for m, h in data["hits_at_5"].items() if m != "gemini"}
            common.save(name_of_file, data)


if __name__ == "__main__":
    main()
