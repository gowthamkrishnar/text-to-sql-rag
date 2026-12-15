"""
Model factory: one place that decides which LLM and which embedding model the LangChain pipeline uses.

Switch with the environment variable LLM_PROVIDER:
  * gemini -> Google Gemini in the cloud (ChatGoogleGenerativeAI + gemini-embedding-001)
  * ollama -> a local model served by Ollama (ChatOllama llama3.1:8b + nomic-embed-text)

Why a factory: the rest of the code only asks for "the LLM" and "the embeddings", so changing provider is a
config change, not a code change, and the evaluation can run the same graph on both providers.
Why Ollama at all: with a local model, questions, schema and results never leave the machine (privacy), and
there is no per-call cost or rate limit. The price is usually lower accuracy and slower answers on a laptop.
"""
from __future__ import annotations

import os
from typing import Any, List, Optional, Tuple

from app.core.config import settings
from app.services.llm_client import DEFAULT_MODELS

SUPPORTED_PROVIDERS = ("gemini", "ollama")


class ProviderUnavailable(RuntimeError):
    """The chosen provider cannot be used (no API key, package missing, ...)."""


def current_provider(provider: Optional[str] = None) -> str:
    """'gemini' or 'ollama', optionally with a model: 'ollama:qwen2.5-coder:7b', 'gemini:gemini-3.5-flash-lite'."""
    name = (provider or os.getenv("LLM_PROVIDER") or settings.LLM_PROVIDER or "gemini").strip().lower()
    if name.partition(":")[0] not in SUPPORTED_PROVIDERS:
        raise ProviderUnavailable(f"Unknown LLM_PROVIDER '{name}'. Use one of: {', '.join(SUPPORTED_PROVIDERS)}.")
    return name


def max_repairs(provider: Optional[str] = None) -> int:
    """How often repair_sql may run. A local model gets more attempts: it makes more errors, and calls cost nothing."""
    return settings.LC_MAX_REPAIRS_LOCAL if current_provider(provider).startswith("ollama") else settings.LC_MAX_REPAIRS


def split_provider(provider: Optional[str] = None) -> Tuple[str, str]:
    """('ollama', 'qwen2.5-coder:7b'). Without a model in the name, the configured default model is used."""
    kind, _, model = current_provider(provider).partition(":")
    return kind, model or (settings.GEMINI_MODEL if kind == "gemini" else settings.OLLAMA_MODEL)


def _gemini_key() -> str:
    key = settings.GEMINI_API_KEY or os.getenv("GEMINI_API_KEY", "")
    if not key:
        raise ProviderUnavailable("GEMINI_API_KEY is not set (needed for LLM_PROVIDER=gemini).")
    return key


def get_chat_models(provider: Optional[str] = None, temperature: Optional[float] = None) -> List[Any]:
    """Chat models to try in order. Gemini: the configured model, then two others if it is rate-limited."""
    name, model = split_provider(provider)
    temp = settings.LLM_TEMPERATURE if temperature is None else temperature

    if name == "gemini":
        from langchain_google_genai import ChatGoogleGenerativeAI

        key = _gemini_key()
        primary_model = model or DEFAULT_MODELS[0]
        # A model named explicitly ('gemini:<model>', used by evaluations) gets no fallback: one run = one model
        pinned = ":" in current_provider(provider)
        models = [primary_model] + ([] if pinned else [m for m in DEFAULT_MODELS if m != primary_model][:2])
        return [ChatGoogleGenerativeAI(model=m, temperature=temp, google_api_key=key, max_retries=1, timeout=30)
                for m in models]

    from langchain_ollama import ChatOllama

    return [ChatOllama(model=model, temperature=temp, base_url=settings.OLLAMA_BASE_URL,
                       num_ctx=settings.OLLAMA_NUM_CTX, num_predict=settings.OLLAMA_MAX_ANSWER)]


def get_llm(provider: Optional[str] = None, temperature: Optional[float] = None):
    """The chat model for SQL generation. Temperature 0 by default: the same question should give the same SQL."""
    return get_chat_models(provider, temperature)[0]


def structured_llm(schema: type, provider: Optional[str] = None, llm: Any = None):
    """
    A Runnable that returns `schema` (a Pydantic model) instead of free text, together with the raw model message.
    Fallbacks are added per model AFTER with_structured_output, because a fallback wrapper itself has no
    with_structured_output method. Tests pass their own fake `llm`.
    """
    if llm is not None:
        try:
            return llm.with_structured_output(schema, include_raw=True)
        except TypeError:  # simple test fakes do not take include_raw
            return llm.with_structured_output(schema)
    # include_raw=True: the result is {"raw": AIMessage, "parsed": SQLAnswer, "parsing_error": ...}. The raw message
    # carries usage_metadata (token counts), which plain structured output throws away (see app/lc/usage.py).
    runnables = [m.with_structured_output(schema, include_raw=True) for m in get_chat_models(provider)]
    return runnables[0].with_fallbacks(runnables[1:]) if len(runnables) > 1 else runnables[0]


def get_embeddings(provider: Optional[str] = None):
    """The embedding model for retrieval. Each provider gets its own Chroma collections (vectors differ)."""
    name, _ = split_provider(provider)
    if name == "gemini":
        from langchain_google_genai import GoogleGenerativeAIEmbeddings

        return GoogleGenerativeAIEmbeddings(model=f"models/{settings.GEMINI_EMBEDDING_MODEL}",
                                            google_api_key=_gemini_key(),
                                            output_dimensionality=settings.RAG_EMBEDDING_DIM)

    from langchain_ollama import OllamaEmbeddings

    return OllamaEmbeddings(model=settings.OLLAMA_EMBED_MODEL, base_url=settings.OLLAMA_BASE_URL)


def model_label(provider: Optional[str] = None) -> str:
    """Short name for logs and the audit table, e.g. 'gemini:gemini-flash-lite-latest'."""
    return ":".join(split_provider(provider))


def provider_status(provider: str, embeddings: bool = True) -> Optional[str]:
    """None if the provider looks usable, else a reason (used by /health and the evaluation's 'not run')."""
    try:
        name, model = split_provider(provider)
        if name == "gemini":
            _gemini_key()
            return None
        import httpx

        resp = httpx.get(f"{settings.OLLAMA_BASE_URL.rstrip('/')}/api/tags", timeout=3)
        tags = [m.get("name", "") for m in resp.json().get("models", [])]
        missing = [m for m in (model, settings.OLLAMA_EMBED_MODEL)[: 2 if embeddings else 1]
                   if not any(t.split(":")[0] == m.split(":")[0] for t in tags)]
        if missing:
            return f"Ollama is running but these models are not pulled: {', '.join(missing)} (run `ollama pull <name>`)."
        return None
    except ProviderUnavailable as exc:
        return str(exc)
    except Exception as exc:  # connection refused, sandbox, timeout ...
        return f"Ollama not reachable at {settings.OLLAMA_BASE_URL}: {type(exc).__name__}: {str(exc)[:120]}"
