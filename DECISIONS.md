# Decisions log (LangChain + LangGraph + RBAC upgrade)

One line each: decision, then why.

## Setup
- Committed the pending, tested query-efficiency work as the branch's first commit (`be9d0ee`) before Phase 1, so each phase commit only holds that phase's changes; paper files, benchmark result JSONs, `docs/report`, `docs/review2` and `Claude outputs/` were left uncommitted and untouched because they are the student's own work in progress and saved results must not change.
- New code lives in `backend/app/lc/` (LangChain/LangGraph) and `backend/app/security/` (RBAC), next to the old services, so the old pipeline (`POST /api/query`) keeps running unchanged and both can be compared.

## Phase 2: LangChain
- Pinned every backend dependency with `==` to the versions installed and tested (`backend/requirements.txt`); the old file used `>=`, which lets a future release break the Docker build.
- `get_llm()` returns one chat model; `structured_llm()` adds `with_structured_output(SQLAnswer)` to each Gemini model and then chains them with `with_fallbacks`, because a fallback wrapper has no `with_structured_output` (keeps the old "try the next Gemini model on 429" behaviour).
- The LangChain collections live in a separate Chroma folder (`backend/rag_store_lc`, git-ignored) with one pair of collections per embedding model: the old collections hold vectors of one model only and their examples carry no per-table metadata, which the RBAC filter needs; the old index is left untouched so the old pipeline is unaffected.
- Example metadata stores `uses_<table>: True/False` for every table, so the role filter is a plain Chroma `where` clause (`uses_employees == False AND ...`); Chroma metadata cannot hold lists.
- The question is embedded once and both collections are searched by vector (one embedding call per question instead of two), with a small in-process cache.
- Only the project's own 52 examples are indexed (same as the old default `RAG_EXAMPLE_SOURCES=project`).
- Running locally inside the Claude sandbox needed `SSL_CERT_FILE` pointing at certifi's bundle (macOS trust store not reachable from the sandbox); this is an environment detail, not a code change.
