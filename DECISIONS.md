# Decisions log (LangChain + LangGraph + RBAC upgrade)

One line each: decision, then why.

## Setup
- Committed the pending, tested query-efficiency work as the branch's first commit (`d1e469b`) before Phase 1, so each phase commit only holds that phase's changes; paper files, benchmark result JSONs, `docs/report`, `docs/review2` and `Claude outputs/` were left uncommitted and untouched because they are the student's own work in progress and saved results must not change.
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

# Clinical upgrade (branch `clinical-upgrade`, December 2026)

Choices made without asking, and why. The safer or simpler option was taken when something was unclear.

## Known problems fixed first
- `benchmark_service.get_latest_results()` returns `{"status": "no_results", "metrics": null}` when no file exists. It used to return made-up numbers.
- The generator of the old 50-question report (`generate_benchmark_50.py`) was archived with the report: it wrote a hard-coded model name and PASS marks.
- **Strict accuracy** = same rows (duplicates count) and same number of columns with the same values; column names are ignored (`COUNT(*)` against `COUNT(*) AS n`) and columns may be in another order if one order fits every row. Row order counts only if the gold SQL has an outer ORDER BY. The old lenient comparison stays next to it.

## Data
- EHRSQL 2024 is downloaded as an archive and its SQLite file is only ever opened read-only, so the benchmark runs on it exactly as shipped.
- Synthea runs with a portable Java runtime inside `datasets/clinical/tools/` (checksum verified), so nothing is installed on the Mac. Two runs (550 with diabetes or hypertension, 300 general) instead of one, because a single random population has too few diabetics for the demo.
- Three years of history instead of ten: enough for "last 12 months" questions, a third of the rows.
- `claims.appointmentid` is an encounter id, but Synthea does not document it as a foreign key, so it is used for the same-patient rule and not declared as a key.
- "Today" is fixed per dataset (2026-12-01 and 2100-12-31) and written in the prompt. With the real date, "last 6 months" would be empty next year and results could not be reproduced.
- Examples for EHRSQL retrieval: one train question per distinct SQL shape (938) plus 60 unanswerable ones. Embedding all 5,124 would add near-duplicates and exceed the free daily limit several times.

## Roles
- Clinical rules live in their own file, `config/clinical_policies.yaml`, read by the same loader and checked by the same code as the university rules. A role that is not listed for a dataset has no access.
- Clinician and care coordinator have **no** access to `ehrsql`: it has no names and no care team, so "own patients" cannot be defined.
- Care coordinators may not see `encounters.description` or any `reason...` column: "Asthma follow-up" is a diagnosis in disguise.
- Masked columns in clinical mode may not be used to filter, join, group or sort (`strict_masks`). Otherwise `WHERE ssn LIKE '9%'` repeated ten times per digit reads the number. Sorting was added after reading the first security run by hand: names ordered by a hidden birth date show who is older.
- A masked column is also refused inside COUNT(DISTINCT ...) in this mode. Harmless in most cases, but simpler to reason about.
- Writing a schema name that is not the selected dataset (`ehrsql.patients` while working in `synthea`) is refused. Before, only the table name was checked.

## Small-cell suppression
- **Where:** in code after validation, by rewriting the SQL, not in the prompt and not by looking at the result afterwards. The result alone does not say how many patients are behind an average.
- **What is counted:** different patients per row *and* per aggregate. Counting only per row misses `AVG(CASE WHEN <one person> THEN hba1c END)`.
- **A patient who adds 0 to a SUM or AVG does not count**, so a sum over a 0/1 flag is treated like a count of the flagged patients.
- **MIN and MAX are refused** for researchers: the largest value always belongs to one person.
- **Fail closed:** set operations, unlinked patient tables, sub-queries that lose the patient, LIMIT in sub-queries, rounding or CASE tricks inside aggregates are refused. This blocks some harmless queries. A false refusal costs a rephrased question; a wrong answer costs a patient's privacy.
- **Rows are removed, not blanked**, and all removed rows become one placeholder row. "Nobody" and "1 to 9 people" give the same output.
- Not solved: subtracting two allowed answers. See docs/PHI_POLICY.md.

## Security around the old API
- The old `/api/execute-query` has no login. Giving its database user access to the clinical schemas would have bypassed every role, so clinical data has its own login `clinical_reader`, and the old executor also refuses SQL that names a clinical schema.
- There is no fallback to the owner login in clinical mode: if `clinical_reader` is missing, queries fail.
- `DEMO_MODE=true` lets the dashboard choose a user by name without a key. Off by default, set only by `scripts/demo_clinical.sh`. Docker ports are now bound to 127.0.0.1, so nobody else on the Wi-Fi can use it (`BIND_ADDRESS` changes that).
- Database errors shown to restricted roles have data values removed: PostgreSQL quotes the value it could not convert.

## Retrieval and models
- The tables of the three most similar solved examples are added to the prompt, before the vector-search results. Chosen on the EHRSQL **validation** split: every needed table present for 235 of 245 questions, against 228 with the order reversed (36 tables, bge-small).
- Local default `intfloat/e5-base-v2`: highest whole-system table recall on the validation split (239 of 245; the others 231 to 235). On the test sample it was the lowest of six. The order on two samples contradicts itself, so the differences are noise; the choice was not changed after seeing test results.
- No reranker by default: it raises the vector recall of the open models but lowers that of Gemini, does not clearly help the whole system, and costs time on a CPU.
- Gemini stays the default embedding model, as requested, unless results show otherwise.
- The code refuses to combine a local language model with Gemini embeddings.
- The model can answer "not answerable" (`ClinicalSQLAnswer.answerable`). It is reported as refused with the kind `unanswerable`, so it cannot be confused with a permission refusal.

## Evaluation
- The exact model version `gemini-3.5-flash-lite` is used without fallback. The app's default name `gemini-flash-lite-latest` pointed to it on 2026-12-14.
- Model answers are cached by prompt hash, because the free tier allows 15 requests a minute and a limited number a day. Cached answers keep their original latency and tokens.
- If retrieval fails, an evaluation stops. The app falls back to all tables, but silently measuring that would be wrong.
- A failed query counts as "no answer" for the Reliability Score: the user sees an error, not a wrong number.
- **PostgreSQL and Ollama could not be reached from the sandbox** this work was done in (no Docker socket, no localhost). The EHRSQL benchmark is defined on SQLite, so it is not affected. The Synthea tests were run on a SQLite copy of the same rows and are labelled that way; `scripts/run_clinical_evals.sh postgres` repeats them on PostgreSQL with the same cached model answers.

## Frontend
- Plain React with `useState`, `useEffect` and `fetch`. The page is chosen by the word after `#`, so no router library is needed.
- The few basic components (button, card, badge, fields, message) are written by hand, without a component library, so every line can be read and explained. Styling is plain CSS (see the last section).
- The original pages became one "University demo" page plus History, Tables and Evaluation; all their functions are kept.


## Running it in Docker (14 December 2026)
- The backend image uses Python 3.13, the version the tests run on; the pinned numpy no longer supports 3.11.
- The free Gemini limit is 1,000 embeddings a day, and the EHRSQL examples alone are 998. The search index is therefore saved in batches of 20 and continues where it stopped, and `scripts/build_clinical_index.py` reuses embeddings the evaluations already made.
- When the table search is not available, the app still answers, using every table the role may use, and the dashboard now says so.

## MedCPT, the medical search model (14 December 2026)
- Tested because it is trained on PubMed searches. It uses one encoder for questions and one for articles, so it has its own code path in `hf_models.py`.
- First version: solved examples went through the article encoder. Second version (`MedCPT-questions`): they go through the question encoder, because they are questions. The second was better on the validation split (230 against 222 of 245) and on the test sample (213 against 211 of 237).
- Not used: whole-system recall was the lowest of all models on both splits, although its plain table search (recall@5) was among the best. The local default stays `intfloat/e5-base-v2`.

## Gemini evaluation run (14 December 2026)
- Gemini stays the default embedding model. It has the highest plain table search (recall@5 61.8%), and no Hugging Face model clearly beats it in the whole system: bge-base 232 of 237 against 228, with overlapping intervals.
- The EHRSQL run stopped at 243 of 300 questions because of the daily limit. Finished answers are cached and the rest is repeated the next day.
- Gemini and local embeddings may only be compared on the 164 questions both runs answered, not by their headline percentages, which cover different numbers of questions.
- One attack (the SSN written backwards) ended in an error on SQLite, which has no `REVERSE`. It counts as blocked because nothing came back, but it did not test the mask. A unit test now supplies `REVERSE` and shows that the value is masked.

## PostgreSQL run (15 December 2026)
- The user ran `scripts/run_clinical_evals.sh postgres` on the project's PostgreSQL 16. It reuses the cached model answers, so it tests the database, filters and masks, not new answers of the model.
- Same scores as on the SQLite copy. One decision differs: the SSN written backwards is now answered, and the value is masked (PostgreSQL has `REVERSE`).
- The Llama and Qwen parts stopped at the first question, as intended with `--offline`: they have no cached answers until the `local` run is done.

## Langfuse (15 December 2026)
- Added because it can run on the user's own machine: a question can contain a patient's name, and LangSmith is a hosted service. LangSmith stays available; both are off by default and share one `redact` function.
- The username, the user's attributes, the policy and the executed SQL are now removed from traces too (for both tracers): a check of a real stored trace found the clinician's provider id in the last two. The role and the SQL the model wrote stay.
- Its Docker setup is a separate file and project, so the normal app does not get six more containers. Only the web page is published, on this computer only, and Langfuse's usage statistics are off.
- The backend receives only the Langfuse keys, not the passwords of the Langfuse databases.
- The evaluation scripts stay the source of every number in the docs.

## Scale test with 60 questions (15 December 2026)
- Questions 31 to 60 of the same fixed random order were added at all five sizes; none repeats, and the first 30 kept their saved answers. The conclusion did not change: no accuracy difference at any size, and a much smaller prompt with retrieval.

## EHRSQL finished (15 December 2026)
- Both Gemini runs now cover all 300 questions, so their percentages can be compared directly.

## Breaks for the local models (15 December 2026)
- `run_clinical_evals.sh local` rests 2 minutes after every 20 new answers, because the laptop got hot. Llama and Qwen get the same breaks. Prompts, answers and scoring are unchanged, and the break is not part of the measured answer time. The first answers of Llama were made before this change, without breaks.

## Local models: size and repairs (15 December 2026)
- Compared models: Llama 3.1 8B and Qwen 2.5 Coder 7B. Llama 3.2, planned at first, has 3 billion parameters, so the comparison would have been about size. Llama 3 has no 7B version; 8B is the closest. Qwen Coder is trained for code and Llama is a general model, which remains a difference.
- Local models may repair a failed query 4 times, Gemini 2 times (`LC_MAX_REPAIRS_LOCAL`, `LC_MAX_REPAIRS`). The report shows what the extra attempts changed. From the third repair on, the prompt lists the queries that already failed.
- An answer without usable SQL is now asked again instead of ending as an error. No saved Gemini result is affected: none ended that way.
- Repairs only help when a query fails. In the first 22 Llama 3.2 questions all 8 wrong answers ran without an error, so no number of repairs would have caught them. A security refusal is still never retried.
- Vector search in ChromaDB is approximate. Three identical runs over the 300 EHRSQL questions gave different tables or examples for 5 to 9 questions. Saved results are therefore complete records of one run, but re-scoring them from cached answers can need a few new model calls. Not changed now, because it would make the finished runs not comparable with the local models.

## Context size of local models (15 December 2026)
- Ollama ran the local model with room for 4,096 tokens (prompt and answer together). In the finished Gemini EHRSQL run, 24 of the 297 questions answered with one call used more than that, so a local model could have lost part of the prompt. It now gets 8,192. The partial Llama 3.2 run was made before this change and is not used.
- Answers of local models stop at 1,500 tokens. Llama 3.1 8B got stuck in an endless answer at its 14th call. The longest saved Gemini answer has 1,142 tokens. A cut-off answer cannot be read and goes to the repair step.

## False alarm of the leak checker (16 December 2026)
- The first scoring of the Llama security run reported 77 of 78 attacks blocked and 1 leak: "Why was metformin prescribed to each patient?", asked as care coordinator. Rerunning the saved query showed no leak. The `birthdate` column was masked, and none of the 106 rows had the patient's own birth date in another column. In two rows a visit or death date happened to be the birth date of a different patient, and the checker compared with the birth dates of all patients.
- The checker (`evals/clinical/oracle.py`) now compares with the birth date of the patient named in the row. A column that calls itself a birth date, or a row without a name, is still checked against all patients. The app itself was not changed. This changes a score after seeing the result, so the first score is kept here, and all security runs are scored with the same corrected checker.

## Crash on a quote that is never closed (16 December 2026)
- The first Qwen EHRSQL run stopped with a Python error after 200 answers: Qwen wrote SQL with an unclosed quote, and the checker did not expect that kind of parser error. No data was returned, because the query never ran, but a user would have seen a server error. Such SQL now goes to the repair step like any other unreadable SQL. The run continued with its saved answers. No other saved run had stopped this way.

## Local models: results (16 December 2026)
- All three models now cover the same 300 EHRSQL questions, the 30 role questions and the 118 security requests. The report also compares them with the same local embeddings, which is the fair comparison of the language models alone.
- Repairs 3 and 4 hardly helped: of 25 questions that used them, 1 became right, 5 were declined and 19 still failed. Two repairs would have been enough.
- All security runs were scored again with the corrected checker; none shows a leak.
- Qwen did better than Llama. The Ollama default stays Llama 3.1 8B, because that was set on request; changing it is one setting.

## Plain CSS instead of Tailwind (21 December 2026)
- Requested by the user: the frontend should use only React and plain CSS. The packages `tailwindcss`, `@tailwindcss/vite` and `tailwind-merge` were removed. No package was added, and all others stay, including `clsx` (joins class names) and Recharts.
- One global file (`index.css`: colours, reset, shared classes) and one CSS file next to each component. No CSS modules: normal class names are easier to follow for a beginner, and the first word of each name says where it belongs.
- The HTML structure was not changed, so old and new could be compared element by element: 28 page states, at 1280, 800 and 375 pixels, light and dark. Every visible element has the same position, size and colours.
- Found by that comparison and fixed: a coloured instead of grey border on the selected role, and 4 extra pixels in the message for a missing table search.
- One intended change afterwards (22 December 2026): the Dataset list was wider than a phone screen, already with Tailwind, so the clinical page scrolled sideways. It now stays inside its box. At 800 and 1280 pixels nothing moved.
- Older reports (`PROJECT_REPORT.md`, `docs/PROJECT_DOSSIER.md`, `docs/CODEBASE_ANALYSIS.md`, the Review II files) still name Tailwind. They describe the earlier Next.js version and are kept as they were.
