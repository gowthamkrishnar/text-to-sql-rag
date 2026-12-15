# Architecture after the upgrade: LangChain + LangGraph + RBAC

The new pipeline is served at `POST /ask` (needs an `X-API-Key`). The old pipeline (`POST /api/query`,
described in [ARCHITECTURE_BEFORE.md](ARCHITECTURE_BEFORE.md)) is unchanged and still runs, so both can be
compared (see `evals/`).

## The graph

Generated from the compiled graph (`build_graph(...).get_graph().draw_mermaid()`), with edge labels added.
Solid arrows always happen; dotted arrows are decisions made by the routing functions in
`backend/app/lc/graph.py`.

```mermaid
graph TD;
    START([start]) --> authorize
    authorize -. "unknown role" .-> audit
    authorize -. ok .-> retrieve_schema
    retrieve_schema --> generate_sql
    generate_sql -. "model call failed" .-> audit
    generate_sql -. ok .-> validate_sql
    validate_sql -. ok .-> execute_sql
    validate_sql -. "security: REFUSE, never retried" .-> audit
    validate_sql -. "broken SQL, repairs < 2" .-> repair_sql
    validate_sql -. "broken SQL, repairs = 2" .-> audit
    execute_sql -. ok .-> mask_output
    execute_sql -. "database error, repairs < 2" .-> repair_sql
    execute_sql -. "error / too large / repairs = 2" .-> audit
    repair_sql -. ok .-> validate_sql
    repair_sql -. "model call failed" .-> audit
    mask_output --> answer
    answer --> audit
    audit --> END([end])
```

## Nodes

| Node | What it does | Code |
|---|---|---|
| `authorize` | Looks up the policy of the role that came with the API key (never from the question). Unknown role → refused. | `graph.py` → `authorize`; `app/security/policy.py` |
| `retrieve_schema` | Embeds the question once; searches the table cards and the solved examples in Chroma **with a metadata filter of the role's allowed tables** (RBAC layer 1). Adds foreign-key join tables (allowed ones only). Builds the schema text with denied columns removed. Falls back to all allowed tables if embeddings fail. | `app/lc/retriever.py` → `LangChainRetriever.retrieve`; `app/lc/chain.py` → `schema_for_prompt` |
| `generate_sql` | `ChatPromptTemplate | model.with_structured_output(SQLAnswer)` → `{sql, tables_used, reasoning}`. | `app/lc/chain.py` → `SQL_PROMPT`, `generate_sql`; `app/lc/models.py` → `structured_llm` |
| `validate_sql` | Deterministic checks on the sqlglot syntax tree (RBAC layer 2): the old read-only guardrail, allowed tables, denied columns anywhere, `SELECT *` on protected tables, aggregate-only, set operations, unknown functions, system catalogs. Also works out which output columns must be masked (column lineage). | `app/security/permissions.py` → `check_query` |
| `execute_sql` | Applies row filters by rewriting the SQL (sqlglot), then runs it with the existing executor: read-only login, read-only transaction, 5 s timeout, 1,000-row cap, EXPLAIN cost check (RBAC layer 3). | `app/security/row_filters.py`; `app/services/executor_service.py` |
| `repair_sql` | Sends the failed SQL and the error back to the model (same prompt + feedback). At most `LC_MAX_REPAIRS = 2`, for local models `LC_MAX_REPAIRS_LOCAL = 4`. Only for broken SQL, an answer without SQL, or database errors. | `graph.py` → `repair`; `chain.py` → `repair_feedback` |
| `mask_output` | Replaces values of masked output columns with `[MASKED]` (RBAC layer 4). If the column count differs from what the checker predicted, masks every column (fail closed). | `app/security/masking.py` |
| `answer` | Short summary from the already-masked rows (template by default; `LC_ANSWER_WITH_LLM=true` uses the model on masked rows). | `graph.py` → `summarize` |
| `audit` | Writes one row per request (allowed, refused or error) to the audit log. | `app/security/audit.py` |

The state is one `TypedDict` (`PipelineState`): every node reads it and returns only the keys it changes.
`trace`, `repair_history`, `llm_usage` (tokens per model call) and `timings` (ms per step) use an "append"
reducer, so every visited node and every model call is recorded.

## Retries, cost and tracing

* **Temporary failures** (429, 5xx, timeout): `retrieve_schema`, `generate_sql` and `repair_sql` have a LangGraph
  `RetryPolicy` (`LC_TRANSIENT_ATTEMPTS = 3`, waits 2 s then 4 s) that retries only errors `app/lc/retry.py`
  classifies as temporary. When every attempt fails, an error handler routes on with `Command(goto=...)`:
  retrieval → `generate_sql` with all allowed tables; model calls → `audit` as an error.
* **Tokens and cost**: `structured_llm` uses `include_raw=True`, so each call's `usage_metadata` is kept
  (`app/lc/usage.py`). `audit` stores model calls, input/output tokens, cost (only with configured prices),
  `step_ms` and `transient_errors`; `/ask` returns them as `usage`, `llm_calls`, `step_ms`.
* **LangSmith** (`LC_TRACING=true`): `run_question` passes a tracer whose client removes `rows` and `summary`
  from every run before sending (`app/lc/tracing.py`).
* **Langfuse** (`scripts/langfuse.sh`): the same, on your own machine (`docs/LANGFUSE.md`).

## Defence in depth: four RBAC layers

| Layer | Where | Stops |
|---|---|---|
| 1. Retrieval | Chroma `where` filter (`table IN allowed`, `uses_<forbidden> == False`); denied columns cut from the schema text | The model never sees forbidden tables, examples that use them, or denied column names |
| 2. Validation | sqlglot AST checks in `permissions.py` | Any query touching a forbidden table/column, `SELECT *` on protected tables, row-level queries for `viewer`, UNION tricks, `query_to_xml`-style functions, write statements |
| 3. Execution | Read-only DB login + read-only transaction + timeout + row cap; row filters rewrite the SQL | Writes, runaway queries, rows outside a row-level scope |
| 4. Output | `mask_rows` using lineage from layer 2 | Personal values in returned rows (e.g. `SELECT first_name AS label`) |

Layer 1 is a convenience and a privacy measure; layers 2–4 do not trust it. None of the layers asks the LLM
whether something is allowed.

## Roles (config/rbac_policies.yaml)

| Role | Tables | Column rules | Other |
|---|---|---|---|
| `admin` | all 11 | none | may use UNION etc. |
| `analyst` | all except `employees` | `instructors.salary` denied; names, e-mails, person IDs masked | |
| `viewer` | `departments`, `courses`, `products`, `orders`, `corp_departments` | `orders.customer_id` denied | aggregate answers only |
| `cs_advisor` | `departments`, `students`, `courses`, `enrollments` | `students.email` masked | row filter: Computer Science (department 1) only |

## Model providers

`LLM_PROVIDER=gemini` uses `ChatGoogleGenerativeAI` (with fallback to two other Gemini models on errors) and
`GoogleGenerativeAIEmbeddings` (`gemini-embedding-001`, 768 dims). `LLM_PROVIDER=ollama` uses `ChatOllama`
(`llama3.1:8b`) and `OllamaEmbeddings` (`nomic-embed-text`). Each embedding model gets its own Chroma collections
in `backend/rag_store_lc`. Temperature is 0.

## API

| Endpoint | Auth | Purpose |
|---|---|---|
| `POST /ask` | `X-API-Key` | Run a question through the graph as the key's user/role |
| `GET /audit` | `X-API-Key` of an admin | Recent audit records |
| `GET /health` | none | Database, providers, policies loaded |

The old `/api/*` endpoints are unchanged (and, as before, unauthenticated: they are the dashboard's API).

## Files

```
config/rbac_policies.yaml, config/users.yaml
backend/app/lc/       models.py  retriever.py  chain.py  graph.py  service.py  retry.py  usage.py  tracing.py
backend/app/security/ policy.py  permissions.py  sql_ast.py  row_filters.py  masking.py  auth.py  audit.py
backend/app/api/ask.py (POST /ask, GET /audit, GET /health)
evals/                run_all.py  rbac_cases.yaml  ...
```
