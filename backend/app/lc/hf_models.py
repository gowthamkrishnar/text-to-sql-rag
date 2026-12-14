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
# MedCPT (PubMed search, NCBI) is two models: one reads questions, the other reads documents as a title and a body.
# "-questions" reads the stored solved questions with the question encoder too: they are questions, not articles.
_MEDCPT = ("ncbi/MedCPT-Query-Encoder", "ncbi/MedCPT-Article-Encoder")
TWO_ENCODERS: Dict[str, tuple] = {"ncbi/MedCPT": _MEDCPT, "ncbi/MedCPT-questions": _MEDCPT}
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


def _first_token_vectors(name: str, texts: Sequence, max_length: int) -> List[List[float]]:
    """The vector of the first token, which is how MedCPT was trained (sentence-transformers would average all tokens)."""
    import torch
    from transformers import AutoModel, AutoTokenizer

    with _lock:
        if name not in _models:
            _models[name] = (AutoTokenizer.from_pretrained(name), AutoModel.from_pretrained(name).to(_device()).eval())
        tokenizer, model = _models[name]
    out: List[List[float]] = []
    for start in range(0, len(texts), 32):
        batch = tokenizer(list(texts[start:start + 32]), truncation=True, padding=True, max_length=max_length,
                          return_tensors="pt").to(model.device)
        with torch.no_grad():
            vectors = model(**batch).last_hidden_state[:, 0, :]
        out += torch.nn.functional.normalize(vectors, dim=1).cpu().tolist()
    return out


class LocalEmbeddings(Embeddings):
    def __init__(self, model: str):
        self.model = model
        self.query_prefix, self.document_prefix = PREFIXES.get(model, ("", ""))

    def _encode(self, texts: Sequence[str]) -> List[List[float]]:
        vectors = _load(self.model, False).encode(list(texts), normalize_embeddings=True, batch_size=32,
                                                  show_progress_bar=False)
        return [[float(x) for x in v] for v in vectors]

    def embed_documents(self, texts: List[str]) -> List[List[float]]:
        if self.model in TWO_ENCODERS:
            if self.model.endswith("-questions") and not any("\n" in t for t in texts):   # table cards have several lines
                return _first_token_vectors(TWO_ENCODERS[self.model][0], texts, 64)
            # first line = title, the rest = body
            pairs = [[t.partition("\n")[0], t.partition("\n")[2]] for t in texts]
            return _first_token_vectors(TWO_ENCODERS[self.model][1], pairs, 512)
        return self._encode([self.document_prefix + t for t in texts])

    def embed_query(self, text: str) -> List[float]:
        if self.model in TWO_ENCODERS:
            return _first_token_vectors(TWO_ENCODERS[self.model][0], [text], 64)[0]
        return self._encode([self.query_prefix + text])[0]


class Reranker:
    def __init__(self, model: str):
        self.model = model

    def score(self, question: str, cards: Sequence[str]) -> List[float]:
        return [float(x) for x in _load(self.model, True).predict([(question, c) for c in cards], show_progress_bar=False)]
