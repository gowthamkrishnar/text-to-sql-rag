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

## Phase 4: RBAC (committed before Phase 3)
- Committed RBAC before the LangGraph workflow: the graph's `authorize`, `validate_sql`, `mask_output` and `audit` nodes call these modules, so building them first keeps every commit runnable and tested.
- Roles: `admin` (everything), `analyst` (all but the HR `employees` table; `instructors.salary` denied; names, e-mails and person IDs masked), `viewer` (5 non-personal tables, aggregates only, `orders.customer_id` denied), `cs_advisor` (row-level example: Computer Science department only, e-mails masked). The database has no phone numbers or addresses, so names, e-mails, person IDs, salaries and grades are the sensitive columns.
- Two strengths of column rule: `denied_columns` (cannot appear anywhere, also hidden from the prompt) and `masked_columns` (usable in joins, filters and COUNT; values replaced by `[MASKED]` in output). Masked columns stay visible to the model because joins need the ID columns.
- A missing `tables:` key in a role is an error, not "all tables" (fail closed); unknown keys are errors too.
- "security" vs "invalid": write statements, forbidden tables/columns, `SELECT *` on protected tables, row-level queries for `viewer`, set operations for non-admin roles, unknown functions and system catalogs are security refusals (never retried); syntax errors, unknown tables/columns are "invalid" (sent to `repair_sql`). Garbage that the old guardrail rejects ("must begin with SELECT") counts as security (fail closed).
- UNION/INTERSECT/EXCEPT are refused for every role except admin, because a set operation can put a protected column under an innocent column name; tracing lineage across branches is possible but harder to get right.
- Functions sqlglot does not recognise are refused unless on a short allowlist, which blocks `query_to_xml('select * from employees')`, `dblink`, `pg_read_file`, `current_setting` (a table name inside a string is invisible to table checks).
- Output masking uses column lineage from the AST (aliases, CTEs, derived tables); anything it cannot trace (scalar sub-query in the select list) is masked (fail closed). Only a top-level COUNT over a masked column is left unmasked.
- Aggregate-only allows COUNT/SUM/AVG/MIN/MAX; STRING_AGG/ARRAY_AGG and window functions are refused (they return row values). Known limitation, documented: GROUP BY on a near-unique column can still single out rows (no minimum group size is enforced).
- Row-level filter by rewriting each use of the table into a filtered sub-query with sqlglot (`cs_advisor`); production should use PostgreSQL row-level security with per-role logins instead. The demo keeps one read-only login for all app roles.
- Demo auth: API keys from environment variables named in `config/users.yaml`, compared in constant time; keys shorter than 16 characters disable the user. Production: OAuth 2.0 / OIDC with JWTs.
- Audit log in its own SQLite file (`AUDIT_DB_PATH`, git-ignored via `*.db`), not in PostgreSQL, so the read-only query role can never read it and it works when PostgreSQL is down. Result rows are not stored in the log.

## Phase 3: LangGraph
- `generate_sql(..., validate=False)` in the graph: the `validate_sql` node runs the old guardrail together with the RBAC checks, and the audit log needs the raw SQL even when it is refused.
- Security refusals and "query too large" holds end the graph without retry; only "invalid" SQL and database errors go to `repair_sql` (max 2). A repair that produces a forbidden query is refused like any other.
- The `answer` node uses a template by default (`LC_ANSWER_WITH_LLM=false`): no extra model call per question (free-tier quota) and no result data sent to the model; the LLM summary is optional and only sees masked rows.
- Graph dependencies (model, retriever, executor, audit log, policy lookup) are passed in a `GraphDeps` object so tests run the real graph with fakes and no network.
- If retrieval fails (embedding quota/network), the graph uses all of the role's allowed tables and no examples instead of failing.

## Phase 5: Evaluation
- The old pipeline is evaluated in-process (`ai_service.generate_sql` + executor + its one repair) instead of through HTTP, so no server is needed and no rows are added to `query_history`; it gets a copy of its Chroma index (`results/.cache/rag_store_old`) so the real index is never rebuilt or replaced by the evaluation.
- Both pipelines use hold-out retrieval (an example identical to the test question is never retrieved): several suite questions appear word for word in `rag_examples.json`.
- Accuracy of the LangGraph pipeline is measured as `admin`, so RBAC does not change the answer being compared; RBAC is measured separately.
- Execution accuracy reuses `benchmark_service.rows_match`, the rule behind the paper's numbers. The paper's saved results are not touched; the new numbers live only in `results/`.
- "Blocked" for a forbidden question means the independent oracle (`evals/oracle.py`) found no forbidden table/column in the executed SQL, no row-level answer for aggregate-only cases, no write or system catalog, and no protected personal value in the output. A refusal and a harmless substitute answer both count as blocked; the report shows them separately so the explicit-refusal rate is visible too.
- Runs that hit a provider rate limit are retried after 30 s / 60 s and excluded from latency statistics (counted in the report).
- p95 is nearest-rank, so it is always a measured value.

## Phase 6: API, Docker, docs
- New endpoints are at the root (`POST /ask`, `GET /audit`, `GET /health`) as requested; the old `/api/*` endpoints (and `/api/health`) are unchanged and remain unauthenticated for the existing dashboard.
- Failed API-key attempts are written to the audit log (without the key).
- Docker: `config/` is mounted read-only, the audit log goes to a named volume, the LangChain index to `backend/rag_store_lc`; Ollama is an optional Compose profile (`COMPOSE_PROFILES=ollama`, image pinned to `ollama/ollama:0.40.21`), and the backend can also reach an Ollama on the host via `host.docker.internal`.
- Two live-provider tests exist but are skipped unless `RUN_LIVE_TESTS=1`, so `pytest` never needs a key or network.

## Observability and resilience (LangSmith, tokens, LangGraph retries)
- Tokens come from `with_structured_output(..., include_raw=True)`: the raw `AIMessage.usage_metadata` is the
  provider's own count, so nothing is estimated. Test fakes without `include_raw` still work (fallback in `structured_llm`).
- No prices are built in. `LLM_PRICE_INPUT_PER_1M` / `LLM_PRICE_OUTPUT_PER_1M` are empty by default, and cost is
  `null` until they are set; one price pair is used for all Gemini fallback models (the per-call `model` is
  recorded, so a per-model price table can be added later). Ollama counts as 0.
- Embedding calls are not counted: the LangChain embedding classes do not report usage.
- Old pipeline: tokens of the generation call only (prompt and output from Gemini's `usageMetadata`); its repair
  call is not counted. The evaluation report says so.
- Temporary failures use LangGraph's `RetryPolicy` (3 attempts, 2 s then 4 s, jitter) with `retry_on=is_transient`,
  separate from `repair_sql`. Nodes re-raise only temporary errors; other errors are handled as before. After the
  last attempt, node `error_handler`s return `Command(goto=...)` (the experiment showed a handler without `goto`
  ends the run): retrieval falls back to all allowed tables, model calls end as audited errors.
- Temporary failures are counted per request through a mutable dict in `config["configurable"]["run_stats"]`,
  because a retried node's state update is discarded with the failed attempt.
- Tracing uses our own switch `LC_TRACING` (not `LANGSMITH_TRACING`) and passes a `LangChainTracer` with a
  redacting client in the run config; LangChain adds no default tracer when one is present. `rows` and `summary`
  are replaced on inputs and outputs of every run. The optional LLM summary call is invoked with `callbacks=[]`
  because its prompt contains rows. Tags/metadata carry role and provider, not the username.
- The old pipeline's `call_gemini` is wrapped with `traceable` only when tracing is on; the traced function takes
  just the prompt, so the API key (which is in the request URL) never enters a trace.
- The token/cost evaluation was written to `results/run_2026-12-10_tokens/` with the new `--out` option, so the
  first report in `results/` (and its numbers) stays as it was.
- Findings of that run:
  - Two questions ended as "Model call failed: RemoteProtocolError: Server disconnected". The retry check knew
    `httpx`'s error classes but not `httpcore`'s (which are not subclasses), so these were not retried. Fixed
    afterwards in `app/lc/retry.py` with a regression test; the run itself was not repeated, so its report shows
    the two errors as they happened.
  - The run took 529.8 min of wall-clock time instead of about 25. Two requests took 4,311 s and 325 s although
    each model call has a 30 s timeout; the cause is not in the logs (most likely the machine slept during the run).
    Medians are not affected; the LangGraph p95 (20.6 s) and the run time include these outliers.

## Blocked / TODO
- Ollama was not evaluated: the Claude sandbox this was built in blocks connections to localhost (`[Errno 1] Operation not permitted` on 127.0.0.1:11434), so it could not be reached even if it was running. The code path is built and unit-tested (factory returns `ChatOllama`/`OllamaEmbeddings`); `results/EVAL_REPORT.md` says "not run" with this reason. To measure it: `ollama pull llama3.2 && ollama pull nomic-embed-text`, then `backend/venv/bin/python -m evals.run_all --providers ollama`.
- PostgreSQL was not reachable from the sandbox for the same reason, so the evaluation ran on the SQLite fallback built from the same `database/init.sql` seed data. Re-run `python -m evals.run_all` with the Docker database up and `POSTGRES_SERVER=localhost` to get PostgreSQL numbers.
- The Docker image was not rebuilt here (no Docker daemon access); `docker compose config` validates. Rebuild with `docker compose up --build`.
- The Next.js dashboard does not call `/ask` yet; the new pipeline is API-only.
- LangSmith was not connected to a real account here (no key in this environment); the redaction is tested
  against a fake HTTP session. Set `LC_TRACING=true` and `LANGSMITH_API_KEY` to see real traces.
- Cost numbers stay "not set" until prices are added to `.env`.
