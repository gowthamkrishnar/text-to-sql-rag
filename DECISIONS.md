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
