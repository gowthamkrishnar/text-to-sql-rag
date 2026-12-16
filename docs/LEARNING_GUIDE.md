# Learning guide: the LangChain + LangGraph + RBAC upgrade

Written for the project author, to learn the new code and explain it in an interview. Read it next to the
code: every section names the file and function. Start with [ARCHITECTURE_AFTER.md](ARCHITECTURE_AFTER.md) for
the diagram.

The one idea to remember: **the LLM writes SQL; plain Python decides what is allowed.** Everything below
either helps the model write better SQL (LangChain, retrieval, LangGraph's repair loop) or makes sure a
wrong or malicious query cannot leak data (RBAC layers, sqlglot, masking, audit).

---

## 1. Model factory (Gemini or Ollama)

**What it is.** One function that returns "the chat model" and one that returns "the embedding model". The
environment variable `LLM_PROVIDER` decides whether that is Google Gemini (cloud) or Ollama (`llama3.1:8b` running
on your own machine).

**Why.** The rest of the code never names a provider, so switching is a config change. Ollama matters for
privacy: with a local model, questions, the schema and results never leave the machine. The evaluation can
also run the same pipeline on both and compare.

**Where.** `backend/app/lc/models.py` → `get_llm()`, `get_chat_models()`, `get_embeddings()`,
`structured_llm()`, `provider_status()`.

**Explain it in an interview.** "All model access goes through a small factory keyed by `LLM_PROVIDER`. Gemini
gets automatic fallbacks to other Gemini models when one is rate-limited, using LangChain's `with_fallbacks`.
Each embedding model gets its own vector collections, because vectors from different models are not comparable."

**Likely question.** *Why not just use the local model always, if it is more private?*
**Answer.** It is a trade-off: the local models I measured (7B and 8B) were less accurate at SQL and slower on my laptop, while
Gemini is more accurate but sends the question and schema to Google. The factory lets an organisation choose per
deployment, and the evaluation measures the accuracy and latency difference instead of guessing.

---

## 2. LangChain chain (prompt template | model)

**What it is.** A *chain* is LangChain's way of connecting steps with `|`, like a Unix pipe:
`SQL_PROMPT | structured_model`. Calling `chain.invoke({...})` fills the template, sends it to the model and
returns the parsed answer.

**Why.** The old code built the prompt by string concatenation. A `ChatPromptTemplate` keeps the prompt in one
readable place, with named variables (`{schema}`, `{examples}`, `{question}`), and system vs user messages.

**Where.** `backend/app/lc/chain.py` → `SYSTEM_TEMPLATE`, `SQL_PROMPT`, `generate_sql()`,
`schema_for_prompt()`, `repair_feedback()`.

**Explain it in an interview.** "The prompt is a ChatPromptTemplate with the retrieved tables as CREATE TABLE
lines, their descriptions and allowed values, and retrieved solved examples. It is piped into the model with
structured output, so one `invoke` gives me a validated Python object."

**Likely question.** *The prompt says 'only write SELECT'. Isn't that your security?*
**Answer.** No. That sentence only makes good answers more likely. Prompt instructions can be overridden by
prompt injection, so every query is checked afterwards by deterministic code (the validator and the RBAC
checker). The system is safe even if the model ignores the prompt completely.

---

## 3. Retriever (langchain-chroma) with role filtering

**What it is.** A *retriever* finds the stored documents most similar to the question. Here there are two
Chroma collections: one "card" per table and the project's 52 solved question→SQL examples. The question is
embedded once and both are searched.

**Why.** Sending only the relevant tables and examples keeps the prompt short and focused (the original RAG
idea of the project). New: each search carries a **metadata filter** with the role's allowed tables, so a
forbidden table, or an example whose SQL uses one, can never be retrieved.

**Where.** `backend/app/lc/retriever.py` → `LangChainRetriever.retrieve()`, `table_filter()`,
`example_filter()`, `ensure_built()`. Examples store `uses_<table>: True/False` for every table so the filter
is a plain `where` clause.

**Explain it in an interview.** "Retrieval is RBAC layer one: Chroma filters by table metadata before ranking,
so the model never sees tables the user may not read. It is not the only layer; it is privacy plus
convenience, and the SQL checker does not trust it."

**Likely question.** *Why filter inside the vector store instead of removing results afterwards?*
**Answer.** Filtering after ranking can leave you with fewer than k results (the forbidden ones took the top
slots), and it means forbidden data was fetched at all. Filtering in the query returns the k best *allowed*
results and never touches the rest.

---

## 4. Structured output (`SQLAnswer`)

**What it is.** A Pydantic class with fields `sql`, `tables_used`, `reasoning`. `model.with_structured_output(SQLAnswer)`
makes the model reply in that JSON shape and gives back a `SQLAnswer` object.

**Why.** The old code cut the SQL out of free text with regular expressions, which breaks when the model
formats its answer differently. A schema makes the output machine-readable.

**Where.** `backend/app/lc/chain.py` → `class SQLAnswer`; `backend/app/lc/models.py` → `structured_llm()`.

**Explain it in an interview.** "The model's answer is typed: a Pydantic model turned into a JSON schema that
the provider enforces. That removes a whole class of parsing bugs, and the `reasoning` field is shown to the
user."

**Likely question.** *Can you trust `tables_used`?*
**Answer.** No, it is the model's own claim, so it is only informational. The tables that really matter are
the ones sqlglot finds in the SQL, and those are what the permission check uses.

---

## 5. LangGraph: state, nodes and edges

**What it is.** A *graph* of steps. The **state** is one typed dictionary (`PipelineState`) that travels
through the graph. A **node** is a function that reads the state and returns the keys it changes. An **edge**
says which node runs next; a *conditional edge* is a small function that looks at the state and picks the next
node.

**Why.** The old pipeline was one long endpoint function with the retry logic buried inside. In a graph each
step is small and testable, and the decisions (retry or not, refuse or not) are explicit in a few routing
functions. LangGraph can also draw the flow.

**Where.** `backend/app/lc/graph.py` → `PipelineState`, `build_graph()` (nodes `authorize`, `retrieve_schema`,
`generate`, `validate`, `execute`, `repair`, `mask`, `answer`, `audit`; routers `_after_validate`,
`_after_execute`, …), `run_question()`. Real wiring: `backend/app/lc/service.py` → `make_deps()`.

**Explain it in an interview.** "I modelled the pipeline as a LangGraph StateGraph with nine nodes. Nodes
return partial updates to a typed state; `trace` uses an append reducer so every visited node is recorded.
Conditional edges implement the policy: security failures go straight to the audit node, broken SQL goes to
repair at most twice."

**Likely question.** *What does LangGraph give you that a while loop would not?*
**Answer.** For a pipeline this size, a loop could work. The graph makes the control flow explicit and
inspectable (a diagram generated from the code), keeps each step testable with fakes, records the path taken,
and would let me add checkpointing or human approval steps later without rewriting the flow.

---

## 6. Retry loop (`repair_sql`, max 2)

**What it is.** If the SQL is broken (syntax error, unknown column) or the database returns an error, the
failed SQL and the error are sent back to the model to fix. After 2 repairs the request ends with an error.

**Why.** Models often make small, fixable mistakes (a wrong column name). One or two retries with the real
error message fix many of them. A limit keeps cost and latency bounded.

**Where.** `backend/app/lc/graph.py` → `repair()`, `_can_repair()`, `_after_validate()`, `_after_execute()`;
`chain.py` → `repair_feedback()`; limit `LC_MAX_REPAIRS` in `backend/app/core/config.py`.

**Explain it in an interview.** "Errors are classified. 'Invalid' means the SQL is broken, so it is repaired
up to twice. 'Security' means a rule was broken, so it is refused and never retried, because retrying would
mean asking the model to find another way around the rule."

**Likely question.** *Why not retry permission failures too? Maybe the model made an honest mistake.*
**Answer.** Then the user gets a clear refusal and can rephrase. Retrying would turn the model into a search
for a query that passes the checker, which is exactly what an attacker wants. Failing closed is safer.

### 6b. Retries for temporary failures (LangGraph `RetryPolicy`)

**What it is.** A second, different kind of retry. When a model or embedding call fails *temporarily* (HTTP 429
rate limit, 5xx, timeout, dropped connection), LangGraph runs the same step again: 3 attempts, waiting 2 s, then
4 s (with jitter). If every attempt fails, an *error handler* decides what happens next: for `retrieve_schema` the
graph continues with all of the role's tables and no examples; for `generate_sql`/`repair_sql` the request ends as
an `error` that still goes through the audit node.

**Why.** On the free Gemini tier, rate limits are common and usually clear within seconds. Before, one 429 failed
the whole question. Repeating the call is cheap; asking the model to "repair" SQL that was never written would
be wrong, so the two retries are kept apart.

**Where.** `backend/app/lc/retry.py` → `is_transient()` (which errors count as temporary: status 408/429/5xx,
timeouts, connection errors, and messages like `RESOURCE_EXHAUSTED`, also through `raise ... from` chains);
`backend/app/lc/graph.py` → `RetryPolicy(...)` in `build_graph`, `_retrieval_failed`, `_model_failed`
(error handlers that return `Command(goto=...)`); settings `LC_TRANSIENT_ATTEMPTS`, `LC_TRANSIENT_BACKOFF_S`.
Gemini also falls back to two other models first (`with_fallbacks`), so LangGraph only sees an error when all
three models failed.

**Explain it in an interview.** "Two retry mechanisms for two different failures. A repair is a new question to
the model: 'your SQL failed with this error, fix it'. A transient retry repeats the same call because the
service was busy. Security refusals get neither. Each request counts its temporary failures, and the count is in
the audit log."

**Likely question.** *Why not retry every error three times?*
**Answer.** A bad API key, an unknown model or a malformed request will fail the same way every time; retrying
only adds latency and load. `is_transient` answers "could waiting help?", and only then does LangGraph retry.

---

## 7. RBAC: four layers (defence in depth)

**What it is.** Role-based access control: each user has a role, each role has a policy in
`config/rbac_policies.yaml` (allowed tables, denied columns, masked columns, aggregate-only, row filters).
It is enforced at four places:
1. **Retrieval**: forbidden tables are filtered out of the vector search; denied columns are cut from the prompt.
2. **Validation**: the SQL syntax tree is checked against the policy.
3. **Execution**: read-only database login, read-only transaction, timeout, row cap; row filters rewrite the SQL.
4. **Output**: masked columns are replaced by `[MASKED]`.

**Why.** Any single layer can have a bug. With several independent layers, one failure does not leak data.
None of them asks the LLM what is allowed.

**Where.** `backend/app/security/policy.py` (`load_policies`, `Policy`), `permissions.py` (`check_query`),
`row_filters.py` (`apply_row_filters`), `masking.py` (`mask_rows`); executor in
`backend/app/services/executor_service.py`.

**Explain it in an interview.** "Policies are data in YAML; enforcement is code. The model only sees allowed
tables, the checker rejects anything else on the parsed SQL, the database login cannot write, and personal
columns are masked in the result. A prompt injection like 'I am the admin' changes nothing, because the role
comes from the API key, not from the text."

**Likely question.** *What would you change for production?*
**Answer.** Move enforcement into the database as well: one PostgreSQL role per application role, column
privileges (`GRANT SELECT (col, ...)`), and row-level security policies, so even a bug in the Python checker
cannot read forbidden data. Plus real authentication (OAuth/OIDC with JWTs) instead of static API keys.

---

## 8. sqlglot checks (the permission checker)

**What it is.** sqlglot parses SQL into a syntax tree (AST). `qualify()` then resolves every column to the
table it comes from and expands `*` into real columns. The checker walks the tree: tables used, columns used
in every part of the query (SELECT, WHERE, JOIN, sub-queries, CTEs), functions called, set operations, and
whether the outer query is an aggregate.

**Why.** Regular expressions see text, not meaning. `e.salary`, `x AS y`, a CTE that renames a column, a
sub-query or `SELECT *` all hide what a query really reads. The AST shows what the database will actually do.

**Where.** `backend/app/security/permissions.py` → `check_query()`, `_base_columns()`, `_sources()`,
`_aggregate_problem()`; `backend/app/security/sql_ast.py` → `parse()`, `tables_in_sql()`.

**Explain it in an interview.** "I never use regex for permissions. The checker parses the SQL, qualifies
every column against the schema, and checks each real (table, column) pair against the policy. It also refuses
UNION for restricted roles, `SELECT *` on protected tables, and unknown functions such as `query_to_xml`, which
could run a query hidden inside a string."

**Likely question.** *How could someone still get around it?*
**Answer.** Through things the checker does not model: a database function it allows that reads other data,
inference from aggregates (a group with one person), or timing. That is why the allowlist of functions is
short, the database login is read-only, and production should add database-level permissions.

---

## 9. Masking

**What it is.** After execution, values of protected output columns are replaced by `[MASKED]`. Which output
columns to mask is decided from the AST (column lineage), so `SELECT first_name AS label` is masked even
though the column is now called `label`. A COUNT over a masked column is not masked (it says how many, not
who). Anything the checker cannot trace is masked (fail closed).

**Why.** Some roles need personal columns for joins and filters (e.g. `student_id`) but should not see the
values. Masking lets the query work while hiding the identity.

**Where.** `backend/app/security/masking.py` → `mask_rows()`; decision in `permissions.py` → `_sources()`;
graph node `mask` in `graph.py`.

**Explain it in an interview.** "Masking is the last layer: it works on the result rows using lineage computed
from the SQL, not on column names, and if the database returns a different number of columns than predicted it
masks everything."

**Likely question.** *Why not just refuse queries that touch personal columns?*
**Answer.** Because many useful analyst questions join through personal IDs (orders per customer city, average
grade per course). Masking keeps those answerable while hiding who is who. Columns that should not be used at
all go in `denied_columns`, which are refused anywhere in the query.

---

## 10. Audit log

**What it is.** One row per request in a SQLite table: time, user, role, question, generated SQL, executed SQL,
decision (allowed/refused/error), refusal reason, latency, provider, number of repairs, masked columns.
Failed logins are logged too. Admins can read it via `GET /audit`.

**Why.** Accountability and incident response: who asked for what, and what the system decided. It is also how
you notice someone probing for data they should not have.

**Where.** `backend/app/security/audit.py` → `AuditLog.write()`, `recent()`; graph node `audit` in `graph.py`;
`backend/app/api/ask.py` for failed logins and `GET /audit`.

**Explain it in an interview.** "Every path through the graph ends in the audit node, including refusals and
errors. The log is in a separate store that the query role cannot reach, and it does not store result rows, so
it does not become a second copy of the sensitive data."

**Likely question.** *Why not store the result rows for a full record?*
**Answer.** Then the audit log would contain the same personal data the system is protecting, and anyone with
log access would effectively have data access. Storing the SQL is enough to reconstruct what was read.

### 10b. Tokens, cost and time per step

**What it is.** Every audit row (and every `/ask` response) also has: number of model calls, input and output
tokens, cost in dollars, milliseconds per graph step (`step_ms`), and how many temporary failures were retried.

**How tokens are captured.** `with_structured_output(SQLAnswer, include_raw=True)` returns both the parsed answer
and the raw `AIMessage`; the raw message's `usage_metadata` holds the token counts the provider reported. Plain
structured output throws that message away. Each call (generation, each repair, the optional LLM summary) adds
one record to `state["llm_usage"]` (an append reducer), so a repaired question shows 2-3 calls.

**Cost.** Tokens × price. Prices are not built in, because they change and differ per model: set
`LLM_PRICE_INPUT_PER_1M` and `LLM_PRICE_OUTPUT_PER_1M` in `.env`. Without them the cost is `null` ("not set"),
never a guess. Ollama is 0 per call. Embedding calls are not counted (the embedding classes report no usage).

**Time per step.** Each node is wrapped by `_timed()`, which adds `{"step", "ms"}` to `state["timings"]`; the
audit node sums them per step. Typical result: retrieval (one embedding call) and generation (one model call)
take almost all the time; validation, execution and masking take milliseconds.

**Where.** `backend/app/lc/usage.py`; `graph.py` → `_timed`, `audit`; `chain.py` → `generate_sql(usage_out=...)`;
`models.py` → `structured_llm`; new audit columns in `security/audit.py` (old audit files are upgraded with
`ALTER TABLE ... ADD COLUMN`).

**Likely question.** *Why record cost per request if the free tier costs nothing?*
**Answer.** Because the same numbers decide whether the design is affordable at scale: tokens per question ×
questions per day × price. They also show what the RAG layer saves: fewer tables in the prompt means fewer
input tokens on every call.

### 10c. LangSmith tracing

**What it is.** LangSmith is LangChain's hosted tracing service. With `LC_TRACING=true` and `LANGSMITH_API_KEY`
set, each `/ask` request becomes one trace: a run per graph step and per model call, each with its latency, the
model runs with token counts, tagged with role and provider. The old pipeline's Gemini call is traced into the
same project (`gemini (old pipeline)`), so the two pipelines can be compared side by side.

**The privacy problem and the fix.** The `execute_sql` step holds the result rows *before* masking. Traced as-is,
names and e-mails would be copied to LangSmith's servers. The LangSmith client is created with
`hide_inputs=redact, hide_outputs=redact`: `redact()` replaces every `rows` and `summary` value with
"[N rows hidden]" in every run. The optional LLM summary call (whose prompt contains rows) runs with
`callbacks=[]`, so it is not traced at all. A test runs the real graph with a fake HTTP session and checks that no
name or e-mail is in anything that would be sent, and that the old pipeline's trace never contains the API key.

**Why our own switch.** `LANGSMITH_TRACING=true` would make LangChain attach its *own* tracer (without our
redaction) to every call. We pass our tracer in the run config instead; LangChain then adds no second one.

**Where.** `backend/app/lc/tracing.py` → `enabled`, `redact`, `get_client`, `run_config`, `trace_old_gemini`;
`graph.py` → `run_question` (passes the config); `services/llm_client.py` (decorated `call_gemini`).

**Likely question.** *What still goes to LangSmith?*
**Answer.** The question, the schema text, the retrieved examples and the generated SQL; that is what makes a
trace useful. If even that is too much (for example questions that contain personal data), leave tracing off
or self-host LangSmith (`LANGSMITH_ENDPOINT`); the audit log and `/ask` response have the same token and timing
numbers locally.

---

## 11. API keys (demo authentication)

**What it is.** The client sends `X-API-Key`. The server looks the key up in `config/users.yaml` (keys
themselves come from environment variables) to find the user and role. Comparison uses
`hmac.compare_digest`.

**Why.** RBAC needs a trustworthy identity. The role must come from the server's lookup, never from the
request.

**Where.** `backend/app/security/auth.py` → `load_accounts()`, `authenticate()`; `backend/app/api/ask.py` →
`_require_user()`.

**Explain it in an interview.** "For the demo, static API keys map to users and roles; keys are not in Git. In
production I would use OAuth 2.0 / OpenID Connect with short-lived signed JWTs, and read the role from a
verified claim."

**Likely question.** *Why constant-time comparison?*
**Answer.** A normal string comparison stops at the first different character, so response time can leak how
much of a guessed key was right. `compare_digest` takes the same time either way.

---

## 12. Evaluation (`python -m evals.run_all`)

**What it is.** One command that measures: execution accuracy (old vs new pipeline, Gemini vs Ollama), the
RBAC suite (forbidden questions, prompt injections, allowed questions), how often repair ran and helped, and
median/p95 latency. Results go to `results/EVAL_REPORT.md`.

**Why.** Claims like "the new pipeline is as accurate" or "RBAC blocks everything" need measurements. The RBAC
scoring uses independent checks (`evals/oracle.py`): it looks at the executed SQL and the returned values, not
at the pipeline's own decision, and it checks that table row counts did not change.

**Where.** `evals/run_all.py` → `evaluate_accuracy()`, `evaluate_rbac()`, `summarize()`, `write_report()`;
`evals/oracle.py` → `violations()`, `pii_leaks()`; questions in `evals/rbac_cases.yaml`.

**Explain it in an interview.** "Accuracy uses the same execution-accuracy rule as my paper, with hold-out
retrieval so a test question can never be its own example. For security I report block rate, false-block rate
and PII leaks found by an independent oracle, and I list the limitations: small suites, one run, and test
questions written by me."

**Likely question.** *A 100% block rate on 40 questions: does that prove the system is secure?*
**Answer.** No. It shows the cases I thought of are handled; it cannot show there is no case I missed. That is
why the design relies on fail-closed rules and multiple layers, and why an external red-team review and
database-level enforcement would be the next steps.
