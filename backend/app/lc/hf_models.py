"""
Open Hugging Face models running on this machine through `sentence-transformers` (CPU or Apple GPU).

  LocalEmbeddings  turns a text into a vector (same interface as the Gemini embeddings, so the retriever does not care)
  Reranker         a cross-encoder: reads question and table card together and gives one relevance score

Optional: install with  pip install -r requirements-local-models.txt
"""
from __future__ import annotations

import threading
from typing import Dict, List, Sequence

from langchain_core.embeddings import Embeddings

# Some models were trained with a short prefix that says whether a text is a question or a document.
PREFIXES: Dict[str, tuple] = {
    "BAAI/bge-small-en-v1.5": ("Represent this sentence for searching relevant passages: ", ""),
    "BAAI/bge-base-en-v1.5": ("Represent this sentence for searching relevant passages: ", ""),
    "intfloat/e5-base-v2": ("query: ", "passage: "),
    "nomic-ai/nomic-embed-text-v1.5": ("search_query: ", "search_document: "),
}
_models: Dict[str, object] = {}
_lock = threading.Lock()


def _device() -> str:
    import torch

    return "mps" if torch.backends.mps.is_available() else "cpu"


def _load(name: str, cross: bool):
    with _lock:
        if name not in _models:
            from sentence_transformers import CrossEncoder, SentenceTransformer

            _models[name] = (CrossEncoder if cross else SentenceTransformer)(name, device=_device())
        return _models[name]


class LocalEmbeddings(Embeddings):
    def __init__(self, model: str):
        self.model = model
        self.query_prefix, self.document_prefix = PREFIXES.get(model, ("", ""))

    def _encode(self, texts: Sequence[str]) -> List[List[float]]:
        vectors = _load(self.model, False).encode(list(texts), normalize_embeddings=True, batch_size=32,
                                                  show_progress_bar=False)
        return [[float(x) for x in v] for v in vectors]

    def embed_documents(self, texts: List[str]) -> List[List[float]]:
        return self._encode([self.document_prefix + t for t in texts])

    def embed_query(self, text: str) -> List[float]:
        return self._encode([self.query_prefix + text])[0]


class Reranker:
    def __init__(self, model: str):
        self.model = model

    def score(self, question: str, cards: Sequence[str]) -> List[float]:
        return [float(x) for x in _load(self.model, True).predict([(question, c) for c in cards], show_progress_bar=False)]
