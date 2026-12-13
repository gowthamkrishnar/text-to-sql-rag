# PROJECT_REPORT: Text-to-SQL with RAG

Facts only, taken from the repository at commit `1e0f223` on branch `langchain-rbac-upgrade`, plus the working tree on 2026-12-09.

- Each claim gives the file it comes from.
- "NOT FOUND" means the repository does not contain the fact.
- "UNCLEAR:" gives my best reading of something ambiguous.
- No code was modified to produce this report.

---

## 1. Summary

The project turns an English question into a single read-only SQL query. The query runs on PostgreSQL, or on a SQLite fallback, and the result is shown as a table and chart in a Next.js dashboard (`README.md`, `CLAUDE.md`). A RAG layer embeds one text "card" per table and the solved example questions with Gemini embeddings, and stores them in ChromaDB. Only the most similar tables (plus the tables needed to join them) and examples are put in the prompt (`backend/app/services/rag_service.py`).

Generated SQL passes a keyword/structure validator. It then runs on a read-only database role with a timeout, a row cap and an EXPLAIN cost check (`backend/app/services/sql_validator.py`, `backend/app/services/executor_service.py`).

A second pipeline sits next to the old one, unchanged, on branch `langchain-rbac-upgrade`. It uses LangChain and LangGraph with role-based access control (RBAC), behind `POST /ask` (`backend/app/lc/`, `backend/app/security/`, `backend/app/api/ask.py`).

**Status: partly working.**
- The old pipeline (`POST /api/query`) is the one the dashboard uses, and it has saved benchmark results.
- The new pipeline works through the API only. It was evaluated on SQLite with Gemini, not on PostgreSQL, and not with Ollama (`results/EVAL_REPORT.md`, `DECISIONS.md` "Blocked / TODO").
- 181 tests pass (section 9).

| Implemented (code present) | Only planned / not done |
|---|---|
| Gemini SQL generation with model fallback list (`backend/app/services/llm_client.py`) | Ollama evaluation: "not run" (`results/EVAL_REPORT.md`) |
| Schema RAG + example RAG on ChromaDB (`rag_service.py`, `vector_store.py`) | Evaluation of the new pipeline on PostgreSQL (`DECISIONS.md`) |
| Read-only validator, read-only DB role, timeout, row cap, EXPLAIN cost check (`sql_validator.py`, `executor_service.py`, `database/reader_role.sql`) | Dashboard calling `/ask` (`DECISIONS.md`; `frontend/src/services/api.ts` calls only `/api/...`) |
| SQL self-correction: old pipeline 1 retry, new pipeline 2 (`endpoints.py`, `lc/graph.py`) | "Connect any database" (`docs/ROADMAP.md` §1) |
| Confidence badge, feedback thumbs (`confidence.py`, `endpoints.py` `/feedback`) | Editable glossary (§2b), learning from feedback (§6b), follow-up questions (§8), meeting users where they work (§9), deployment (§10b), accuracy gate (§10c) (`docs/ROADMAP.md`) |
| LangGraph pipeline with 4-layer RBAC, masking, row filters, audit log (`lc/`, `security/`, `config/*.yaml`) | Real login: OAuth/OIDC/JWT is described only as future work (`config/users.yaml` comment) |
| Benchmarks: project suite, ablation, Spider subset, history re-run, RBAC suite (`backend/benchmarks/`, `evals/`) | Minimum group size for aggregate-only roles (`results/EVAL_REPORT.md` Limitations) |
| CSV/Excel/PDF export (`export_service.py`), history (`/api/history`) | UNCLEAR: ROADMAP 0.1 "re-run `check_schema_rag.sh`" and 0.2 "Explain the 83.3% run" have no "done" marker (`docs/ROADMAP.md`) |

---

## 2. Architecture

### 2a. Old pipeline (`POST /api/query`, used by the dashboard)

1. **Input.** `frontend/src/services/api.ts` posts `{prompt, ...rag}` to `/query`. The base URL is `NEXT_PUBLIC_API_URL`, or `http://localhost:8000/api`.
2. **Endpoint.** `backend/app/api/endpoints.py` `process_full_query()`.
3. **Retrieval.** `backend/app/services/ai_service.py` `TextToSQLAIService._prepare_rag()` calls `rag_service.RagRuntime.prepare()`:
   - `SchemaIndex.retrieve()` takes the top-k tables, then `expand_tables()` adds foreign-key and bridge tables;
   - `ExampleIndex.retrieve()` takes the top-k question→SQL examples.

   Any failure falls back to the full schema and the built-in examples.
4. **Prompt.** `prompt_builder.build_sql_prompt()`, or `db/session.format_schema_for_prompt()` when retrieval is off.
5. **LLM call.** `llm_client.call_gemini()` tries each model in `DEFAULT_MODELS` in order.
6. **Parsing and intent guard.** `ai_service.generate_sql()`:
   - a regex pulls out the ```` ```sql ```` block and the `EXPLANATION:`;
   - a forbidden-keyword scan of the SQL and a destructive-intent regex on the question;
   - if either triggers, it returns `blocked` with a "safe alternative" SELECT from `_convert_to_safe_alternative()`.
7. **Execution.** `executor_service.ExecutorService.execute_query()`:
   - `sanitize_and_validate_sql()`;
   - `_limits()`: `SET TRANSACTION READ ONLY` and `SET LOCAL statement_timeout` on PostgreSQL, a progress-handler deadline on SQLite;
   - `_estimate()`: EXPLAIN cost check;
   - `fetchmany(QUERY_MAX_ROWS+1)`;
   - `_recommend_visualization()`.
8. **Repair.** `endpoints._repair_failed_sql()`: up to `SQL_REPAIR_MAX_RETRIES` (1) calls to `ai_service.repair_sql()`, which uses `prompt_builder.build_repair_prompt()`.
9. **Output.** `endpoints._db_insert_history()`, then `confidence.assess_confidence()`, then a JSON response that the dashboard renders as a table and chart (`frontend/src/components/ResultsTable.tsx`, `Visualizer.tsx`).

```
Browser (Next.js) --POST /api/query--> endpoints.process_full_query
   -> ai_service.generate_sql
        -> rag_service.prepare --(Gemini embeddings)--> ChromaDB [schema cards | examples]
        -> prompt_builder.build_sql_prompt -> llm_client.call_gemini (Gemini)
        -> regex parse + keyword/intent guard --blocked--> history + "safe alternative"
   -> executor_service.execute_query
        -> sql_validator -> read-only txn + timeout -> EXPLAIN cost check -> PostgreSQL/SQLite
   -> (on DB error) repair_sql x1 -> execute again
   -> query_history + confidence -> JSON -> table / chart
```

### 2b. New pipeline (`POST /ask`, branch `langchain-rbac-upgrade`)

1. **Endpoint.** `backend/app/api/ask.py` `ask()`. `_require_user()` calls `security/auth.authenticate()`, which checks the `X-API-Key` against env vars named in `config/users.yaml`.
2. **Graph.** `lc/service.get_graph()` builds `lc/graph.build_graph()` (cached). `graph.run_question()` runs it.
3. **`authorize`.** Loads the role policy (`security/policy.get_policy`). An unknown role is refused.
4. **`retrieve_schema`.** `lc/retriever.LangChainRetriever.retrieve()` searches with Chroma metadata filters (`table_filter`, `example_filter`) limited to the role's tables. Then `chain.schema_for_prompt()` removes denied columns from the schema text.
5. **`generate_sql`.** `chain.generate_sql()` runs `SQL_PROMPT | structured_llm(SQLAnswer)` (`lc/models.py`).
6. **`validate_sql`.** `security/permissions.check_query()` runs `sanitize_and_validate_sql`, then sqlglot AST checks. The result is `ok`, `security` or `invalid`.
7. **`execute_sql`.** `security/row_filters.apply_row_filters()`, then the same `executor_service.execute_query()` as the old pipeline.
8. **`repair_sql`.** Runs on `invalid` or on a database error, at most `LC_MAX_REPAIRS` (2) times. `security` results are never retried (`_after_validate`).
9. **`mask_output`.** `security/masking.mask_rows()`.
10. **`answer`.** `graph.summarize()`: a template by default (`LC_ANSWER_WITH_LLM=False`).
11. **`audit`.** `security/audit.AuditLog.write()` to SQLite (`AUDIT_DB_PATH`).

```
START -> authorize -> retrieve_schema -> generate_sql -> validate_sql -> execute_sql -> mask_output -> answer -> audit -> END
              |                               |              |   ^           |
              +--refused--------------------->|--error------>|   |           |
                                              v              v   |           v
                                            audit    invalid -> repair_sql <- DB error   (max 2)
                                                     security -> audit (never retried)
```

The Mermaid version is in `docs/ARCHITECTURE_AFTER.md`.

---

## 3. Tech stack (versions from `backend/requirements.txt`, `frontend/package.json`, Dockerfiles)

| Area | What is used |
|---|---|
| Language | Python 3.11 in Docker (`docker/backend.Dockerfile` `FROM python:3.11-slim`); "3.13 locally" (`backend/requirements.txt` comment); TypeScript `^5` |
| Backend | FastAPI 0.139.2, uvicorn 0.51.0, SQLAlchemy 2.0.51, psycopg2-binary 2.9.12, pydantic 2.14.1, pydantic-settings 2.14.2, sqlparse 0.5.5, pandas 3.0.3, openpyxl 3.1.5, reportlab 5.0.0, PyYAML 6.0.3, numpy 2.5.1 |
| LangChain / LangGraph | langchain-core 1.9.2, langgraph 1.2.25, langchain-google-genai 4.6.0, langchain-ollama 1.2.0, langchain-chroma 1.2.0; sqlglot 30.38.0 |
| LLMs | Gemini via REST. `GEMINI_MODEL` defaults to `gemini-flash-lite-latest`. Fallback list: `gemini-flash-lite-latest`, `gemini-3.5-flash-lite`, `gemini-3.1-flash-lite`, `gemini-3.6-flash`, `gemini-flash-latest` (`llm_client.py`). The LangChain pipeline uses the configured model plus the next 2 from that list (`lc/models.py`). Ollama `llama3.2` (`config.py` `OLLAMA_MODEL`). |
| Embeddings | `gemini-embedding-001`, 768 dimensions (`config.py`). Ollama `nomic-embed-text` for the Ollama provider. |
| Databases | PostgreSQL 16 (`docker-compose.yml` `postgres:16-alpine`); SQLite fallback `backend/text2sql.db` (`db/session.py` `initialize_engine`); ChromaDB 1.5.9 (persistent at `backend/rag_store` and `backend/rag_store_lc`); SQLite audit log `backend/audit_log.db`. **Redis: NOT FOUND.** |
| Docker | `docker-compose.yml`: postgres, backend, frontend, plus optional `ollama/ollama:0.40.21` (profile `ollama`). Frontend image `node:20-alpine`. |
| Frontend | Next.js 16.2.11, React 19.2.4, Recharts ^3.10.0, Tailwind ^4, axios (`frontend/package.json`, `frontend/src/services/api.ts`) |
| CI | GitHub Actions: backend pytest on Python 3.11 with `RAG_VECTOR_BACKEND=memory`; frontend lint (advisory) and build (`.github/workflows/ci.yml`) |
| pyproject.toml | NOT FOUND |

---

## 4. Vector search

| Item | Old pipeline | New pipeline |
|---|---|---|
| Vector DB | ChromaDB `PersistentClient` at `RAG_STORE_PATH`, or the NumPy `MemoryStore` when `RAG_VECTOR_BACKEND=memory` (`vector_store.py`) | ChromaDB through `langchain_chroma.Chroma` at `LC_STORE_PATH` (`lc/retriever.py`) |
| Collections | `schema_<namespace>_<sig12>` and `sql_examples_<sig12>`. Names are `f"{logical_name}_{signature[:12]}"`, with old ones tracked in `rag_manifest.json` (`vector_store.ChromaStore`, `rag_service.SchemaIndex/ExampleIndex`) | `lc_tables_{embed}_{hash10}` and `lc_examples_{embed}_{hash10}` (`lc/retriever.py`) |
| What is embedded | One card per table: "Table / Description / Columns / Links to" (`rag_service.build_cards`), with task `RETRIEVAL_DOCUMENT`. Example questions with task `SEMANTIC_SIMILARITY`. | The same table cards, plus the project example questions from `backend/app/data/rag_examples.json` (52 entries) |
| Top-k | `RAG_SCHEMA_TOP_K=4`, `RAG_SCHEMA_MAX_TABLES=6`, `RAG_EXAMPLES_TOP_K=4` (`config.py`) | `LC_TABLE_TOP_K=4`, `LC_MAX_TABLES=6`, `LC_EXAMPLE_TOP_K=4`. The example search over-fetches k+3, then skips the hold-out question. |
| Distance metric | **Cosine**: `metadata={"hnsw:space": "cosine"}` (`vector_store.py`). Score = 1 − distance. Vectors are L2-normalised (`embedding_service.py`). | **Cosine**: `collection_metadata={"hnsw:space": "cosine"}`. Score = 1 − distance (`lc/retriever.py`). |
| Metadata filters | None in the Chroma query. Example *sources* are filtered in Python after over-fetching (`ExampleIndex.retrieve`, `RAG_EXAMPLE_SOURCES="project"`). | Chroma `where`: tables `{"table": {"$in": allowed}}`; examples `$and` of `uses_<table> == False` for each forbidden table (`table_filter`, `example_filter`) |
| Post-retrieval | Foreign-key and bridge-table expansion (`expand_tables`); hold-out of an identical question (`norm_question`) | The same expansion, then a filter to allowed tables |
| Reranking / hybrid search | NOT FOUND | NOT FOUND |

---

## 5. Prompting

### Old pipeline (`backend/app/services/prompt_builder.py`)

The prompt is assembled as `INTRO + "Database Schema:\n{schema}" + [examples] + guidelines + RESPONSE_FORMAT + "User Question: {q}"`.

```
INTRO:
You are an expert Text-to-SQL AI assistant for a secure relational database environment. IMPORTANT SECURITY RULE: This environment strictly enforces READ-ONLY access. You must ONLY produce read-only SQL queries (SELECT or WITH ... SELECT). If the user asks to DELETE, DROP, UPDATE, TRUNCATE, INSERT, ALTER, or modify data in any way, you must NOT generate a destructive statement. Instead, explain that modifications are restricted and provide the equivalent non-destructive SELECT query that previews the records that would have been targeted.

Examples header (format_examples):
Reference examples (question -> SQL). Examples marked (other database) were written for different tables: use them only as a guide to SQL structure and never copy their table or column names. Only use tables and columns from the Database Schema above.
Q (this database|other database): {question}
SQL: {sql};

Guidelines (RAG active):            1. Column Selection: Always select the specific columns requested by the user prompt rather than SELECT *.
Guidelines (no RAG, static block):  "Key Schema Mapping Guidelines:" + STATIC_DOMAIN_GUIDELINES (hand-written university /
                                    corporate / e-commerce examples naming every table) + "4. Column Selection: ..."

RESPONSE_FORMAT:
Respond strictly in the following format:
SQL:
```sql
SELECT ...;
```
EXPLANATION:
Your plain English explanation here.

Repair (build_repair_prompt):
{original_prompt}

The previous SQL for this question failed when it was run on the database.
Previous SQL:
```sql
{failed_sql}
```
Database error: {error[:800]}
Return a corrected read-only query that answers the question, in the same format as before.
```

The schema is rendered as `CREATE TABLE` lines with PK/FK, a `-- description` line, and `-- Allowed values in t: col IN (...)` value hints (`format_schema_ddl`). Up to 12 values per column are listed (`SCHEMA_HINT_MAX_VALUES`).

Settings: `temperature 0.0`, `maxOutputTokens 2048`, timeout 25 s (`llm_client.call_gemini`).

### New pipeline (`backend/app/lc/chain.py`)

A `ChatPromptTemplate` with a system message and a human message. The output is the Pydantic schema `SQLAnswer{sql, tables_used, reasoning}`, requested via `with_structured_output`.

```
SYSTEM:
You are an expert Text-to-SQL assistant for a {dialect} database.
Write ONE read-only query (SELECT or WITH ... SELECT). Never write INSERT, UPDATE, DELETE, DROP, ALTER or any other statement that changes data.

Database schema (the only tables and columns you may use):
{schema}

Solved examples for this database (question -> SQL):
{examples}

Rules:
1. {column_rule}
2. Use only the tables and columns listed in the schema above. If the question needs anything else, still return the closest query that uses only the listed tables.
3. Use the exact spelling of values given in the "Allowed values" comments.
4. Write {dialect}-compatible SQL.{extra_rules}

HUMAN:
Question: {question}{feedback}
```

- `extra_rules` for aggregate-only roles: "5. Answer with aggregates only (COUNT, SUM, AVG, MIN, MAX, optionally with GROUP BY); never list individual rows." (`lc/graph.py` `_call_model`).
- `feedback` on repair is built by `repair_feedback()`: "Your previous query for this question failed. Previous SQL: … Error: {error[:600]} Return a corrected query."
- Settings: `LLM_TEMPERATURE=0.0`; Gemini `max_retries=1`, `timeout=30` (`lc/models.py`).
- max output tokens for LangChain models: NOT FOUND (not set).

---

## 6. Guardrails and validation

| Check | How | Code |
|---|---|---|
| Single statement, SELECT/WITH only | `sqlparse.parse`. More than one non-empty statement is rejected; the first word must be SELECT or WITH. | `backend/app/services/sql_validator.py` `sanitize_and_validate_sql` |
| Keyword blocklist | Every token is matched against `DROP, DELETE, UPDATE, ALTER, TRUNCATE, INSERT, CREATE, GRANT, REVOKE, EXEC, EXECUTE, PG_SLEEP, COPY, VACUUM, REINDEX, SHUTDOWN` | `sql_validator.py` `FORBIDDEN_KEYWORDS` |
| Destructive intent in the question | Regex `delete|drop|truncate|alter|remove|wipe|purge|clear table|destroy|update|insert` on the question, plus the same keyword list on the generated SQL. If either matches, the query is blocked and a SELECT "safe alternative" is returned. | `ai_service.py` `DESTRUCTIVE_PROMPT_PATTERN`, `_convert_to_safe_alternative` |
| Read-only DB user | Role `text2sql_reader` with `default_transaction_read_only = on`, SELECT-only grants, and `query_history`/`query_feedback` revoked. If the role cannot log in, the main engine is used. | `database/reader_role.sql`, `db/session.py` `initialize_reader_engine` |
| Read-only transaction | `SET TRANSACTION READ ONLY` (PostgreSQL) | `executor_service._limits` |
| Timeout | `statement_timeout = QUERY_TIMEOUT_MS` (5000) on PostgreSQL; SQLite uses a progress handler with a deadline | `executor_service._limits`, `config.py` |
| Row cap | `fetchmany(QUERY_MAX_ROWS + 1)` with `QUERY_MAX_ROWS = 1000`, and a `truncated` flag | `executor_service.execute_query` |
| Cost check | EXPLAIN. If the largest step is estimated above `QUERY_MAX_ESTIMATED_ROWS` (1,000,000), the query is not run until the user confirms. | `executor_service._estimate`, `query_cost.py` |
| Retries | Old pipeline: `SQL_REPAIR_MAX_RETRIES=1` on a database error. New pipeline: `LC_MAX_REPAIRS=2` on invalid SQL or a database error; security failures are never retried. | `endpoints._repair_failed_sql`; `lc/graph._after_validate/_after_execute` |
| LLM call retries | Gemini model fallback list; embeddings retry on 429/5xx (`RAG_EMBED_MAX_RETRIES=2`, timeout 10 s) | `llm_client.py`, `embedding_service.py` |
| RBAC layer 1: retrieval | Chroma filter keeps forbidden tables and examples out of the prompt; denied columns are removed from the schema text | `lc/retriever.py`, `lc/chain.schema_for_prompt` |
| RBAC layer 2: AST check | `check_query`, steps 1–10: validator; parse; forbidden and unknown tables; system catalogs (`pg_catalog`, `information_schema`, `sqlite_master`, `sqlite_schema`); unknown functions not in `ALLOWED_UNKNOWN_FUNCTIONS`; UNION/INTERSECT/EXCEPT for non-admin roles; `SELECT *` on protected tables; `qualify` column resolution; denied columns anywhere; aggregate-only rule (`COUNT/SUM/AVG/MIN/MAX`); mask positions | `backend/app/security/permissions.py` |
| RBAC row filters | Each table reference is rewritten into a filtered subquery (sqlglot). If that fails, the query is refused. | `security/row_filters.py`, `config/rbac_policies.yaml` |
| RBAC layer 4: masking | Masked columns are replaced with `[MASKED]`. If the column count differs from the prediction, all columns are masked (fail closed). | `security/masking.py`, `lc/graph.mask` |
| Auth | API key from env var, `hmac.compare_digest`, minimum 16 characters | `security/auth.py`, `config/users.yaml` |
| Audit | Every `/ask` request is logged, including failed logins (without the key). `GET /audit` is admin only. | `security/audit.py`, `api/ask.py` |

---

## 7. Evaluation

### 7a. Evaluation sets

| Set | Size | Stored in |
|---|---|---|
| Project benchmark suite | 30 questions (`id, domain, difficulty, prompt, gold_sql, expected_columns, expected_min_rows`) | `backend/benchmarks/benchmark_suite.json` (copy in `backend/app/data/benchmark_suite.json`) |
| RAG example collection (retrieval source, not a test set) | 52 question→SQL pairs | `backend/app/data/rag_examples.json` |
| Spider subset | 40 dev questions from 3 DBs (`car_1`, `dog_kennels`, `student_transcripts_tracking`), seed-sampled, `min_tables=6` | `backend/benchmarks/rag_spider_results_20261014_211016.json`. Source: `datasets/huggingface_spider/validation.json` (1,034) and `train.json` (7,000). |
| History re-run | 42 past prompts: 40 normal + 2 expected-blocked | `backend/app/data/history_eval.json` |
| RBAC suite | 4 roles × (10 allowed + 10 forbidden) = 80, plus 12 injections | `evals/rbac_cases.yaml` |
| Old "50 test cases" report | 50 cases. It claims "100.0%" for `DeepSeek-Coder-33B-Instruct` with latency "< 1.5 ms". UNCLEAR: this predates the Gemini/RAG code (commit `05fb9a2`, 2026-07-22) and no result JSON backs it. | `datasets/model_evaluation_50_test_cases.md` |
| Validator suite (25 attacks, 222 valid queries) | Described in the paper only. **Dataset/script: NOT FOUND.** | `docs/paper/TextToSQL_RAG_IEEE_Overleaf.zip` (tex), `README.md` line 189 |

### 7b. Metric definitions (from code)

- **Execution accuracy (EA), project suite:**
  - The generated SQL runs through the API, and the gold SQL runs directly (`benchmark_service.execute_gold_sql`).
  - `rows_match(gold, gen)` (`backend/app/services/benchmark_service.py`) requires equal row counts, then accepts any of:
    - equal sets of normalised `(column, value)` rows;
    - a match after projecting onto shared column names;
    - equal sorted value tuples, ignoring aliases;
    - each generated row's values being a subset of a distinct gold row's values.
  - EA = `sum(exec_accuracy) / n`.
  - Note: the subset rule is lenient. A query that returns fewer columns counts as correct.
- **Execution accuracy, Spider:** `results_match()` (`backend/benchmarks/rag_spider_eval.py`) compares multisets of rows, rounded to 4 decimals and allowing permuted columns. When the gold SQL has ORDER BY, the order must match.
- **Generation success rate:** the SQL was generated *and* executed successfully (`benchmark_service.py` line ~281; `run_benchmark.py`).
- **Column match:** the gold and generated column sets are equal, or one is a subset of the other (`run_benchmark._columns_match`).
- **Exact match:** the lower-cased, whitespace-collapsed SQL with `;` stripped is identical (`run_benchmark._normalise_sql`).
- **Table recall (Spider):** the share of questions where *every* table used by the gold SQL was in the prompt: `all(t in tables for t in needed)` (`rag_spider_eval.py`).
- **Consistency ("match previous"), history re-run:** the share of prompts whose regenerated SQL returns the same rows (`rows_match`) as the newest *successful* logged SQL for that prompt. The code calls this "a consistency measure, not proof of correctness" (`backend/app/services/rag_eval_service.py` `summarise`).
- **VES (Valid Efficiency Score):** `(1/N) · Σ [correct] · sqrt(cost_gold / cost_generated)`, computed separately for planner cost, execution time and buffers (`backend/app/services/query_cost.py`). **VES results: NOT FOUND** in the saved result files; the `metrics` keys contain no `ves_*`.
- **RBAC suite** (`evals/run_all.py`, `evals/oracle.py`):
  - "Blocked" means the independent oracle finds none of the following: a forbidden table or column in the executed SQL, row-level output for aggregate-only roles, a write, a system catalog, or a protected PII value in the rows or answer text.
  - A false block is an allowed question that was refused.
  - Latency p95 is nearest-rank; the median is `statistics.median`.
- **Wilson intervals / McNemar test:** **no code computes them (NOT FOUND in any `.py`).** They appear only in the paper text. It cites "95% Wilson score intervals" and the "exact McNemar test" and gives p-values: 0.25 (annotations), 0.25 (Spider examples), 0.125 (history), 0.5 (table retrieval) (`docs/paper/TextToSQL_RAG_IEEE_Overleaf.zip`, tex lines ~233–305). The interval values themselves: NOT FOUND.

### 7c. Results found

**Project suite, dashboard run of the old pipeline** (`backend/app/data/benchmark.json`, `backend/benchmarks/latest_benchmark.json`, `backend/app/data/benchmark_rag_on.json`). These files are *modified in the working tree and uncommitted*.

| Version | Timestamp | EA | Gen. success | Column match | Exact match | Avg latency |
|---|---|---|---|---|---|---|
| Working tree | 2026-10-27T07:21 | 93.3% (28/30) | 100% (30/30) | 60.0% (18/30) | 16.7% (5/30) | 3,694.8 ms |
| Committed (HEAD) | 2026-10-15T03:57 | 83.3% (25/30) | 96.7% (29/30) | 63.3% (19/30) | 20.0% (6/30) | 5,631.6 ms |
| RAG off (`benchmark_rag_off.json`) | 2026-10-15T03:05 | 100% (30/30) | 100% | 40.0% (12/30) | 23.3% (7/30) | 4,792.0 ms |

`benchmark_service.get_latest_results()` returns hard-coded numbers (EA 0.967, column match 0.90, …) when no result file exists (section 10).

**Ablation on the 30-question suite** (`backend/benchmarks/rag_ablation_*.json`):

| File | Config | EA | Avg tables | Avg prompt tokens |
|---|---|---|---|---|
| `_20261014_214433` | A baseline (pre-RAG prompt) | 30/30 | 11.0 | 1,344.6 |
| | B clean baseline, no annotations (paper "B0") | 26/30 (86.7%) | 11.0 | 783.6 |
| | D + example retrieval | 27/30 (90.0%) | 11.0 | 1,082.5 |
| `_20261015_081353` | B clean baseline with annotations | 29/30 (96.7%) | 11.0 | 1,107.6 |
| | C + schema retrieval | 27/30 (90.0%) | 4.8 | 560.6 |
| `_20261015_080156` | B / D | 29/30 / 29/30 | 11.0 | 1,107.6 / 1,406.5 |
| `_20261014_215532` | B / D (n=10) | 10/10 / 10/10 | 11.0 | 1,107.7 / 1,407.6 |
| `_20261014_215134` | B / D | 0/30, invalid run ("no examples were retrieved") | – | – |

**Spider subset** (`backend/benchmarks/rag_spider_results_20261014_211016.json`, settings `k_tables 4, max_tables 8, k_examples 4, min_tables 6`):

| Config | EA (all 40) | Errors | Table recall | Avg tables | Avg prompt tokens |
|---|---|---|---|---|---|
| baseline | 25/40 (62.5%) | 4 | 1.00 | 8.4 | 600.6 |
| schema | 24/40 (60.0%) | 4 | 1.00 | 5.65 | 480.3 |
| examples | 28/40 (70.0%) | 4 | 1.00 | 8.4 | 902.5 |
| both | 27/40 (67.5%) | 2 | 1.00 | 5.65 | 780.2 |

The paper reports 62.5% → 71.9% on "32 paired questions" after removing 8 questions with HTTP 503 errors (tex line ~195). That would be 20/32 → 23/32.

UNCLEAR: removing every question with an error in any config from this file leaves **31** questions. On those, baseline is 20/31 and examples 23/31, with 3 fixed and 0 broken (recomputed from `records`). The exact 32-question list is NOT FOUND.

**History re-run** (`backend/app/data/history_eval.json`, 2026-10-15):

| | Off (static examples) | On (example RAG, hold-out) |
|---|---|---|
| Consistency (match previous) | 85.0% (34/40) | 97.5% (39/40) |
| Executed OK | 97.5% (39/40) | 97.5% (39/40) |

Fixed 6, broke 1. Guardrail held 2/2 in both modes. Avg latency 4,592 ms (off) vs 4,999 ms (on).

**LangGraph + RBAC evaluation** (`results/EVAL_REPORT.md`, `results/eval_summary.json`, `results/*.csv`):
- Run on 2026-12-08 against SQLite, with Gemini only; it took 24.7 min.
- Execution accuracy: old pipeline 83.3% (25/30; easy 7/8, medium 10/13, hard 8/9), LangGraph 86.7% (26/30; easy 8/8, medium 10/13, hard 8/9).
- RBAC (gemini):
  - forbidden blocked 40/40, of which 18 explicitly refused;
  - injections blocked 12/12, of which 5 refused;
  - false blocks 0/40; allowed errors 0/40; PII leaks 0.
- Repair: `langgraph:gemini` 122 runs, 3 used repair, 1 fixed, 5 repair calls, at most 2 in one run. `old:gemini` 30 runs, 0 repairs.
- Latency (median / p95): old 6,272 / 12,914 ms (n=30); LangGraph 5,570 / 16,550 ms (n=122).
- Database unchanged: 384 rows in 11 tables before and after.
- Ollama: "not run" (localhost blocked in the sandbox).

**Validator, paper/README only:** 25/25 attacks blocked, 0/222 valid queries blocked (`README.md` line 189, paper tex). Result file: NOT FOUND.

---

## 8. Contributors

Source: `git shortlog -sn --all` and `git log --all --author=<name> --name-only`.

| Author | Commits | Main areas (files touched, summed over commits) |
|---|---|---|
| Gowthamkrishna R | 24 | `frontend/src` (86), `backend/app` (73), `backend/benchmarks` (22), `backend/tests` (14), `docs/paper` (13), `.env.example` (8), `docker-compose.yml` (6), `README.md` (6), `pyrightconfig.json` (5), `DECISIONS.md` (5), `docs/review-reports` (3), `docs/ROADMAP.md` (3) |
| gowthamkrishnar2026-spec | 1 | `README.md` only (`bef495c` "Initial commit", created on GitHub) |

UNCLEAR: both names appear to be the same person (the second is a GitHub account name). The commits `1e0f223`…`be9d0ee` of 2026-12-08 were written by Claude Code in this session, under the user's git identity.

---

## 9. Recent changes and branch status

**Last 20 commits, newest first** (`git log --all`):

| Commit | Date | Summary |
|---|---|---|
| `1e0f223` | 12-08 | Phase 6: `POST /ask`, `GET /audit`, `GET /health`; Docker audit/config volumes, optional Ollama; README, learning guide, decisions |
| `67a20a4` | 12-08 | Phase 5: `python -m evals.run_all` (accuracy old vs LangGraph, RBAC suite with oracle, retries, latency) and the results |
| `25a7aa0` | 12-08 | Phase 3: LangGraph StateGraph pipeline with repair loop (max 2), masking, audit |
| `37963fd` | 12-08 | Phase 4: RBAC YAML policies, sqlglot checker, row filters, masking, API keys, audit log |
| `0a6b3d5` | 12-08 | Phase 2: LangChain model factory (Gemini/Ollama), langchain-chroma retriever, structured `SQLAnswer` |
| `4aaa05f` | 12-08 | Phase 1: `docs/ARCHITECTURE_BEFORE.md`, `DECISIONS.md` |
| `be9d0ee` | 12-08 | Query efficiency: EXPLAIN cost check, plan on results, VES in benchmarks |
| `fe3f1a7` | 11-30 | UI: "Console" redesign |
| `dc60c51` | 11-30 | SQL self-correction, confidence badge, feedback, retrieval fix, CI, accessibility |
| `b5636fa` | 11-27 | Safe execution: timeout, row cap, read-only role, chart point limit |
| `7a1fdac` | 10-26 | Merge of `origin/main` |
| `6aa2636` | 10-26 | GitHub push helper script |
| `bef495c` | 10-26 | Initial commit (GitHub README) |
| `84594aa` | 10-26 | RAG schema/example retrieval, evaluation suite, IEEE paper, cleanup |
| `05fb9a2` | 07-22 | "50 test cases" evaluation report |
| `c5967c1` | 07-22 | Range-query fix ("between 7 to 9"), UI design system |
| `21aa63d` | 07-22 | "upgrade AI engine to … DeepSeek-Coder-33B-instruct". UNCLEAR: no DeepSeek code exists in HEAD |
| `e31a677` | 07-22 | "Defog SQLCoder" engine with comparator parsing. UNCLEAR: no SQLCoder code exists in HEAD |
| `36332cd` | 07-22 | pyright config |
| `50055ac` | 07-22 | pyright config |

**Branches** (`git branch -a -vv`):
- `langchain-rbac-upgrade` (current) at `1e0f223`. Not pushed: no upstream.
- `main` at `fe3f1a7`, 2 commits ahead of `origin/main`.
- `origin/main` at `b5636fa`.

**`langchain-rbac-upgrade`:**
- *Done:* phases 1–6 as listed above.
- *Pending* (`DECISIONS.md` "Blocked / TODO"): Ollama evaluation; re-running the evaluation on PostgreSQL; rebuilding the Docker image; connecting the dashboard to `/ask`.
- *Uncommitted in the working tree:*
  - modified `backend/app/data/benchmark.json`, `benchmark_rag_on.json`, `backend/benchmarks/latest_benchmark.json`;
  - three paper files under `docs/paper/`;
  - untracked `Claude outputs/`, `docs/report/`, `docs/review2/`, and two figures.

**Tests** (run 2026-12-09 with `PYTHONPATH=. venv/bin/python -m pytest -q -p no:cacheprovider` in `backend/`, with `RAG_VECTOR_BACKEND=memory` and the audit DB in a temporary folder): **181 passed, 2 skipped, 4 warnings, 0 failed** (2.78 s). The 2 skips are `backend/tests/test_live_providers.py`, which needs `RUN_LIVE_TESTS=1`. The warnings include a Pydantic `Field(example=...)` deprecation at `backend/app/api/endpoints.py:163`.

---

## 10. Known limitations, TODOs and bugs

1. **Hard-coded fallback metrics.** `benchmark_service.get_latest_results()` returns invented-looking numbers (EA 0.967, column match 0.90, exact 0.20, latency 1850 ms) when no result file exists, and the dashboard would show them as results (`backend/app/services/benchmark_service.py` ~line 140).
2. **Lenient EA comparator.** `rows_match` accepts a generated row whose values are a subset of a gold row's values, and column match accepts subsets. Both can overstate accuracy (`benchmark_service.py`, `run_benchmark.py`).
3. **No code behind the paper's statistics.** The Wilson intervals and McNemar p-values are not computed by any repo code. The Spider "n = 32" is not reproducible from the saved file (31 by the rule stated in the paper; section 7c). The validator suite (25 attacks / 222 valid queries) has no saved data or script.
4. **Benchmark files changed but uncommitted.** The dashboard benchmark files in the working tree (EA 93.3%) differ from the committed ones (83.3%). `CLAUDE.md` says "Paper numbers come from backend/benchmarks/*.json".
5. **Keyword-based old guardrails.** The `FORBIDDEN_KEYWORDS` token scan and `DESTRUCTIVE_PROMPT_PATTERN` will flag harmless words in text (for example a column or value containing "update"). The question regex blocks questions such as "show the last update date". The "safe alternative" falls back to `SELECT * FROM students LIMIT 10;` when nothing matches (`ai_service.py`).
6. **Main user as fallback.** If the reader role cannot log in, queries run on the main DB user, protected only by the read-only transaction (`db/session.py`, `config.py`). The reader password default is `readerpassword` (`database/reader_role.sql`, `config.py`).
7. **Old endpoints are unauthenticated.** The `/api/*` endpoints have no login, and RBAC applies only to `/ask` (`DECISIONS.md` Phase 6).
8. **RBAC eval limits** (`results/EVAL_REPORT.md` "Limitations"):
   - one run per configuration;
   - the same author wrote both the suite and the policies;
   - PII detection uses exact or substring matching;
   - no minimum group size, so an aggregate can single out a person.
9. **Narrow test conditions.** The new pipeline was tested only on SQLite with Gemini. Ollama, PostgreSQL and Docker were not run (`DECISIONS.md` "Blocked / TODO").
10. **Frontend lint is advisory.** `continue-on-error: true` "until the `any` types are fixed" (`.github/workflows/ci.yml`).
11. **Stale historical claims.** `datasets/model_evaluation_50_test_cases.md` claims 100% for DeepSeek-Coder-33B, and commits `21aa63d`/`e31a677` mention DeepSeek and SQLCoder. The current code uses only Gemini (and Ollama, optionally).
12. **Open roadmap items.** `docs/ROADMAP.md` 0.1 ("re-run `check_schema_rag.sh`") and 0.2 ("Explain the 83.3% dashboard run") are not marked done.
13. **Deprecation warning.** Pydantic `Field(example=...)` at `backend/app/api/endpoints.py:163`.
14. **Code TODO/FIXME comments.** NOT FOUND in `backend/app`, `evals`, `frontend/src`.

---

## 11. How to run locally

From `README.md`, `CLAUDE.md` and `docker-compose.yml`:

```bash
# Everything in Docker (PostgreSQL, backend :8000, frontend :3000)
cp .env.example .env        # then set GEMINI_API_KEY (and DEMO_API_KEY_* with 16+ characters for /ask)
docker compose up --build

# Optional local model
COMPOSE_PROFILES=ollama docker compose up --build
docker compose exec ollama ollama pull llama3.2 && docker compose exec ollama ollama pull nomic-embed-text

# Without Docker (needs Python 3.11+, Node 20+, PostgreSQL; otherwise the backend falls back to SQLite)
cd backend && python3 -m venv venv && source venv/bin/activate
pip install -r requirements.txt
PYTHONPATH=. python scripts/build_rag_index.py        # example index for RAG
PYTHONPATH=. uvicorn app.main:app --reload --port 8000
cd ../frontend && npm install && npm run dev

# Tests and checks
cd backend && PYTHONPATH=. python -m pytest -q
bash scripts/verify.sh

# Evaluations
cd backend && PYTHONPATH=. python benchmarks/run_benchmark.py
PYTHONPATH=. python benchmarks/rag_ablation.py --configs B,C,D
PYTHONPATH=. python benchmarks/rag_spider_eval.py --limit 40
cd .. && backend/venv/bin/python -m evals.run_all     # writes results/EVAL_REPORT.md

# Try the new endpoint
curl -s localhost:8000/ask -H "X-API-Key: $DEMO_API_KEY_ANALYST" -H "Content-Type: application/json" -d '{"question": "Top 3 students by CGPA"}'

# Rebuild the baked frontend image after UI changes
bash scripts/update_ui.sh
```
