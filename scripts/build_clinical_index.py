"""
Build the app's search index for clinical mode (backend/rag_store_lc) before a demo, so the first question is not slow.

    backend/venv/bin/python scripts/build_clinical_index.py                     Gemini embeddings
    backend/venv/bin/python scripts/build_clinical_index.py --embedding hf:intfloat/e5-base-v2

Embeddings that the evaluations already paid for are reused (datasets/clinical/eval_work/embeddings.sqlite). The work is
saved as it goes: after a rate limit, run it again and it continues. Restart the backend afterwards:
docker compose restart backend
"""
import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.append(str(ROOT))
from evals.clinical.common import CachedEmbeddings, prepare  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--embedding", default="gemini")
    ap.add_argument("--store", default=str(ROOT / "backend" / "rag_store_lc"))
    args = ap.parse_args()
    prepare()
    from app.clinical.datasets import load_examples, load_schema
    from app.lc.retriever import LangChainRetriever

    emb, failed = CachedEmbeddings(args.embedding), False
    for dataset in ("synthea", "ehrsql"):
        schema = load_schema(dataset)
        # Same arguments as app/clinical/service.py: the collection name depends on them
        r = LangChainRetriever(emb, schema, f"{dataset}_{emb.label}", store_path=args.store,
                               descriptions={t: i["description"] for t, i in schema.items()}, examples=load_examples(dataset))
        try:
            r.ensure_built()
        except Exception as exc:
            failed = True
            print(f"{dataset}: stopped early: {type(exc).__name__}: {str(exc)[:160]}")
        print(f"{dataset}: {r.table_store._collection.count()} of {len(schema)} tables, "
              f"{r.example_store._collection.count()} of {len(r.examples)} examples indexed")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
