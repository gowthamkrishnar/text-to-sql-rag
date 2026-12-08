# Architecture before the LangChain / RBAC upgrade

This describes the pipeline as it was at commit `be9d0ee` (branch `langchain-rbac-upgrade`, before Phase 2).
This path is still in the code and still runs: `POST /api/query` uses it, and the evaluation in
`evals/` runs it next to the new LangGraph pipeline so the two can be compared.

## One request, step by step

```
English question
  -> 1. retrieval (Gemini embeddings + ChromaDB): relevant tables + similar solved examples
  -> 2. prompt assembly (plain string building)
  -> 3. Gemini call over REST, free-text answer
  -> 4. SQL extracted from the text with a regex, destructive-intent check
  -> 5. SQL validation (SELECT/WITH only, one statement, no forbidden keywords)
  -> 6. cost check with EXPLAIN, then execution as a read-only role with a timeout and a row cap
  -> 7. optional one-shot repair if the database returned an error
  -> 8. JSON answer (rows, chart suggestion, confidence) + a row in query_history
```

| Step | What happens | File / function |
|---|---|---|
| 0. Entry point | `POST /api/query` with `{prompt, rag options}`. No authentication: every caller sees every table. | `backend/app/api/endpoints.py` → `process_full_query` |
| 1a. Schema | The database is reflected with SQLAlchemy (tables, columns, PK/FK), cached for 60 s. Table descriptions (`app/data/schema_descriptions.json`) and the allowed values of small-choice text columns ("value hints", e.g. `status IN ('Completed','Pending',…)`) are added. | `app/db/session.py` → `inspect_db_schema`, `get_prompt_schema`; `app/services/schema_hints.py` |
| 1b. Table retrieval | One text "card" per table is embedded with `gemini-embedding-001` (768 dims) and stored in a ChromaDB collection `schema_default_<hash>`. The question is embedded, the top 4 tables are taken, then tables they reference (foreign keys) and bridge tables are added (max 6). | `app/services/rag_service.py` → `SchemaIndex.retrieve`, `expand_tables`; `app/services/vector_store.py` → `ChromaStore` |
| 1c. Example retrieval | 52 solved question→SQL pairs (`app/data/rag_examples.json`, source `project`) are embedded into the `sql_examples_<hash>` collection; the 4 closest questions become few-shot examples. Spider pairs can also be indexed but are filtered out by default (`RAG_EXAMPLE_SOURCES=project`). | `rag_service.py` → `ExampleIndex.retrieve`; `app/services/rag_bootstrap.py` builds the index on first start |
| 1d. Fallbacks | Any embedding/Chroma error falls back to the full schema and a hand-written example block; `RagRuntime.prepare` never raises and records what happened in `meta`. | `rag_service.py` → `RagRuntime.prepare` |
| 2. Prompt | A plain Python string: read-only instructions, `CREATE TABLE …` lines for the retrieved tables (with descriptions, PK/FK and allowed-value hints), the retrieved examples, column-selection rule, and a required answer format (`SQL: ```sql …``` EXPLANATION: …`). | `app/services/prompt_builder.py` → `build_sql_prompt`, `format_schema_ddl`, `format_examples` |
| 3. LLM call | Gemini `generateContent` over HTTP with `requests`, temperature 0, falling through a list of model names on 429/5xx. Only Gemini is supported. | `app/services/llm_client.py` → `call_gemini`; `app/services/ai_service.py` → `generate_sql` |
| 4. Parsing + intent check | The SQL is pulled out of the free text with a regex (```` ```sql … ``` ````, else the first `SELECT … ;`). A keyword regex on the SQL and on the question flags destructive intent (DELETE, DROP, …); if so, a "safe alternative" SELECT is suggested instead. | `ai_service.py` → `_sql_block`, `_finish_sql`, `DESTRUCTIVE_PROMPT_PATTERN` |
| 5. Validation | `sqlparse` splits statements: exactly one, must start with SELECT/WITH, no forbidden keyword token (DROP, DELETE, UPDATE, INSERT, GRANT, COPY, PG_SLEEP, …). | `app/services/sql_validator.py` → `sanitize_and_validate_sql` |
| 6. Execution | On the read-only PostgreSQL role `text2sql_reader` (falls back to the main user inside `SET TRANSACTION READ ONLY`), `statement_timeout` 5 s, at most 1,000 rows (server-side cursor). Before running, `EXPLAIN` estimates the work; a step over 1,000,000 rows is held until the user confirms. A chart type is suggested from the column types. | `app/services/executor_service.py` → `execute_query`, `_limits`, `_estimate`; `app/services/query_cost.py` |
| 7. Repair | If the database returned an error (not a validator block), the prompt + failed SQL + error is sent back to Gemini once (`SQL_REPAIR_MAX_RETRIES=1`). | `endpoints.py` → `_repair_failed_sql`; `ai_service.py` → `repair_sql` |
| 8. Answer + history | Rows, columns, chart suggestion, a High/Medium/Low confidence from retrieval scores, and a `query_history` row. There is no natural-language answer and no audit of who asked. | `endpoints.py`; `app/services/confidence.py` |

If PostgreSQL is unreachable, `session.py` creates a SQLite database (`backend/text2sql.db`) from the same
`database/init.sql` seed data, so the pipeline also runs offline.

## Database (11 tables, three domains)

| Domain | Tables | Personal / sensitive columns |
|---|---|---|
| University | `departments`, `instructors`, `students`, `courses`, `enrollments` | `students.first_name/last_name/email`, `instructors.name/email/salary`, `enrollments.grade/grade_point` (per-student grades) |
| E-commerce | `customers`, `products`, `orders`, `order_items` | `customers.customer_name` (company names in the seed data, treated as personal) |
| Corporate | `corp_departments`, `employees` | `employees.emp_name`, `employees.salary` |

Internal tables `query_history` and `query_feedback` are hidden from the model and revoked from the reader role.

## How evaluation works today

| What | How | File |
|---|---|---|
| 30-question project suite | `benchmark_suite.json` (University / E-commerce / Corporate, easy→hard). Each question goes through the live API (`/api/query`); the gold SQL runs directly on the database; **execution accuracy** = same result rows (order-insensitive, numeric rounding, column-subset projection allowed). Also column match, exact match, latency, and (new) the BIRD Valid Efficiency Score from `EXPLAIN ANALYZE`. | `backend/benchmarks/run_benchmark.py`, `backend/app/services/benchmark_service.py` (same logic, started from the dashboard) |
| RAG ablation | The same 30 questions under five prompt configurations (A baseline … E schema + example retrieval, hold-out so an identical question is never retrieved). | `backend/benchmarks/rag_ablation.py` → `rag_ablation_*.json` |
| Spider | Spider dev questions on Spider's SQLite databases, with and without retrieval. | `backend/benchmarks/spider_eval.py`, `rag_spider_eval.py` |
| History replay | Past questions from `query_history` re-asked with RAG on/off. | `app/services/rag_eval_service.py` |

Saved results (`backend/benchmarks/*.json`, `backend/app/data/benchmark*.json`) are the source of the paper's numbers
and are not changed by this upgrade.

## What was missing (and what the upgrade adds)

* Only one model provider (Gemini over raw REST); no local model option.
* Free-text model output parsed with regexes.
* The pipeline is a chain of function calls inside one endpoint; retry logic lives in the endpoint.
* No users, no roles: anyone who can reach the API can read salaries, e-mails and grades.
* Security partly relies on the prompt ("you must only produce read-only SQL") and on keyword regexes.
* No audit trail of who asked what.
