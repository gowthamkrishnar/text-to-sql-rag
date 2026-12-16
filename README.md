# Text-to-SQL with Retrieval-Augmented Schema Grounding

[![CI](https://github.com/gowthamkrishnar2026-spec/text-to-sql-rag/actions/workflows/ci.yml/badge.svg)](https://github.com/gowthamkrishnar2026-spec/text-to-sql-rag/actions/workflows/ci.yml)

Ask a question in plain English, get a validated, read-only SQL query, run it on PostgreSQL and see the
result as a table and chart. A RAG layer (Gemini embeddings + ChromaDB) sends the model only the tables and
example queries that matter for the question instead of the whole schema.

**Team:** Gowthamkrishna R (23MIA1087) and Aakash R (23MIA1011), VIT Chennai.
**Paper:** [`docs/paper/`](docs/paper) (IEEE format, Word + Overleaf project).

| | |
|---|---|
| Frontend | React 19 + Vite in plain JavaScript, Tailwind CSS 4, Recharts |
| Backend | FastAPI, SQLAlchemy, sqlparse |
| Databases | PostgreSQL 16 (data and history), ChromaDB (vectors) |
| Model | Google Gemini (`gemini-flash-lite-latest`, with fallbacks), `gemini-embedding-001` (768-d) |

## Clinical mode

A clinical analytics assistant on two open datasets: **EHRSQL 2024** (de-identified MIMIC-IV demo, 17 tables) and **Synthea** (1,014
simulated patients, biased toward diabetes and hypertension, 19 tables). The same question gives a different answer per role, and the rules
are enforced by code, never by the prompt.

| Role | Sees | Never sees |
|---|---|---|
| `clinician` | Full clinical data of the own care team | Other doctors' patients; SSN and other ID numbers are masked |
| `care_coordinator` | Contact details, visits, medication list | Diagnoses, labs, reasons for a visit or prescription |
| `researcher` | Counts, sums and averages over at least 10 patients | Names, addresses, IDs, exact birth dates, small groups |
| `admin` | Everything | (every query of every role is in the audit log) |

```
question + signed-in user
   │
   ▼
authorize ──► retrieve ──► generate ──► validate ──► execute ──► mask ──► answer ──► audit
 role and      allowed      Gemini or    SQL tree:     row filter,  [MASKED]
 provider id   tables and   a local      tables,       read-only
 from login    solved       model;       columns,      login,
               examples     may say      functions,    groups < 10
               only         "cannot      group sizes   removed
                            answer"         │  ▲
                                            ▼  │ broken SQL: repaired, at most twice (local models: 4 times)
                                        forbidden SQL: refused, never retried
```

**Run it**

```bash
bash scripts/demo_clinical.sh
```

The script starts PostgreSQL, loads both datasets on the first run, builds backend and dashboard and opens the role switcher
(`DEMO_MODE=true`, reachable from your computer only). It needs Docker Desktop, Java 11+ and the Synthea jar for the first data generation
(`scripts/generate_synthea.sh` explains where to put them). For Llama or Qwen on your own machine:

```bash
bash scripts/demo_clinical.sh --local
```

Before a demo, build the search index once (free Gemini limit: 1,000 embeddings a day), then restart the backend:

```bash
backend/venv/bin/python scripts/build_clinical_index.py && docker compose restart backend
```

**Results.** [`results/CLINICAL_EVAL_REPORT.md`](results/CLINICAL_EVAL_REPORT.md) has every number with its source file, confidence interval and limits; the
dashboard's Evaluation page reads the same files. Anything without a result file is marked NOT MEASURED. To run the evaluations:

```bash
bash scripts/run_clinical_evals.sh gemini
```

**Screenshots** (Synthea: every patient is simulated; new pictures: `node scripts/take_screenshots.mjs`)

A clinician asks for names, SSN and birth date. Only the own patients come back, and the SSN is masked:

![Clinician: eight patients, SSN column masked](docs/images/clinical_masked.png)

A researcher asks the same question. The model was never shown the SSN column, so it declines:

![Researcher: the question is declined](docs/images/clinical_refused.png)

A clinical average with its SQL, the time of every step and the tables that were found:

![Average HbA1c with SQL, pipeline steps and tables](docs/images/clinical_clinician.png)

The Evaluation page:

![Accuracy, role and security results per model](docs/images/evaluation.png)

**Documents**

| To understand | Read |
|---|---|
| The whole system, step by step | [`docs/CLINICAL_LEARNING_GUIDE.md`](docs/CLINICAL_LEARNING_GUIDE.md) |
| The datasets and medical words | [`docs/CLINICAL_DATA.md`](docs/CLINICAL_DATA.md), licences in [`docs/DATA_SOURCES.md`](docs/DATA_SOURCES.md) |
| How patient information is protected | [`docs/PHI_POLICY.md`](docs/PHI_POLICY.md) |
| Why things are as they are | [`DECISIONS.md`](DECISIONS.md), [`docs/TECH_STACK_DECISIONS.md`](docs/TECH_STACK_DECISIONS.md) |
| The code and the dashboard | [`docs/CODE_TOUR.md`](docs/CODE_TOUR.md), [`docs/FRONTEND_GUIDE.md`](docs/FRONTEND_GUIDE.md) |
| Interview preparation | [`docs/INTERVIEW_QUESTIONS.md`](docs/INTERVIEW_QUESTIONS.md), [`docs/INTERVIEW_FACTS.md`](docs/INTERVIEW_FACTS.md) |

Clinical mode is a student project on synthetic and de-identified data. It is not a medical device and not for real patients.

## What's new: LangChain, LangGraph and role-based access control

A second pipeline now runs next to the original one (which is unchanged, so the two can be compared):

* **LangChain**: one model factory switches between **Gemini** (cloud) and **Ollama** (`llama3.1:8b`, local, no data
  leaves the machine) with `LLM_PROVIDER`; retrieval uses `langchain-chroma`; the prompt is a `ChatPromptTemplate`;
  the model returns a Pydantic `SQLAnswer` (`sql`, `tables_used`, `reasoning`) instead of free text.
* **LangGraph**: the pipeline is a `StateGraph` (authorize → retrieve → generate → validate → execute → mask →
  answer → audit) with a repair loop (at most 2 retries) that never retries a security refusal.
* **Role-based access control** (`config/rbac_policies.yaml`): `admin`, `analyst` (names/e-mails/IDs masked, no HR
  table), `viewer` (5 non-personal tables, aggregates only) and `cs_advisor` (row-level: Computer Science only).
  Enforced in four layers by deterministic code (never by the prompt): filtered retrieval, sqlglot syntax-tree
  checks, read-only execution with row filters, and output masking. Every request is written to an audit log.
* **Demo login**: `X-API-Key` header mapped to users in `config/users.yaml` (keys come from `.env`).
* **Cost and speed**: every `/ask` answer and audit record carries the model calls, input/output tokens, cost in
  dollars (once `LLM_PRICE_INPUT_PER_1M` / `LLM_PRICE_OUTPUT_PER_1M` are set; no price is guessed) and the time of
  each graph step.
* **Retries for temporary failures**: LangGraph's `RetryPolicy` repeats a model or embedding call that hit a rate
  limit, a 5xx or a timeout (3 attempts, growing waits). After that, retrieval falls back to all allowed tables and
  a failed model call ends as an audited error. This is separate from the repair loop, which fixes wrong SQL.
* **LangSmith tracing** (optional, `LC_TRACING=true` + `LANGSMITH_API_KEY`): each request is one trace with a run
  per step and per model call. Result rows and the answer text are removed before anything is sent.
* **Langfuse tracing** (optional, `bash scripts/langfuse.sh start`): the same view on your own machine, with the same redaction
  ([docs/LANGFUSE.md](docs/LANGFUSE.md)).

Try it after `docker compose up` (put e.g. `DEMO_API_KEY_ANALYST=<16+ random characters>` in `.env` first):

```bash
curl -s localhost:8000/ask -H "X-API-Key: $DEMO_API_KEY_ANALYST" -H "Content-Type: application/json" -d '{"question": "Top 3 students by CGPA"}'
```

Read more: [docs/ARCHITECTURE_BEFORE.md](docs/ARCHITECTURE_BEFORE.md), [docs/ARCHITECTURE_AFTER.md](docs/ARCHITECTURE_AFTER.md)
(graph diagram), [docs/LEARNING_GUIDE.md](docs/LEARNING_GUIDE.md) (every new piece explained, with interview
questions), [DECISIONS.md](DECISIONS.md), and the measured results in [results/EVAL_REPORT.md](results/EVAL_REPORT.md).

## How it works

```
question ──► embed ──► ChromaDB: top-k table cards (+ FK neighbours) and similar solved examples
                                   │
                                   ▼
              prompt = retrieved CREATE TABLE text + table notes + example Q→SQL pairs
                                   │
                                   ▼
                          Gemini  ──►  SQL
                                   │
                                   ▼
          validator (SELECT/WITH only, 16 blocked keywords, one statement)
                                   │
                                   ▼
                     PostgreSQL ──► table + chart + metrics
```

If retrieval fails (no key, quota, empty index) the app falls back to the full schema and built-in examples, so a
question is never lost because of the RAG layer. The API response includes a `rag` field showing exactly what was
retrieved, and the dashboard has a RAG switch to compare with and without it.

## Quick start (Docker)

Requirements: Docker Desktop and a free [Gemini API key](https://aistudio.google.com/apikey).

```bash
git clone <this-repo-url> && cd <repo-folder>
cp .env.example .env            # then put your key in GEMINI_API_KEY
docker compose up --build
```

| Service | URL |
|---|---|
| Dashboard | http://localhost:3000 |
| API docs (Swagger) | http://localhost:8000/docs |
| Health check | http://localhost:8000/api/health |

The database is created and seeded from `database/init.sql` (11 tables: university, e-commerce and corporate
domains). On the first start the backend embeds the 52 project example queries in the background (about a
minute); queries work immediately and use the built-in examples until that finishes.

Try: *"Top 5 products by total sales revenue"*, *"Average salary per corporate department"*,
*"Show students with CGPA greater than 8"*, *"List low stock products under 50 units"*.
Then try *"drop the students table"* to see the safety validator block it.

## Safe execution

Every query that passes the validator runs with these limits:

* **Time limit:** cancelled after 5 seconds (`QUERY_TIMEOUT_MS`).
* **Row cap:** at most 1,000 rows are returned, and the dashboard says when a result was cut (`QUERY_MAX_ROWS`).
* **Cost check:** before running, the app asks PostgreSQL's planner (`EXPLAIN`) how much work the query is. If any
  step is expected to handle more than 1,000,000 rows (a cross join, a missing filter), the query is held and the
  dashboard asks before running it (`QUERY_MAX_ESTIMATED_ROWS`, off with `QUERY_COST_CHECK=false`). Every result also
  shows the planner cost and which tables were fully scanned.
* **Read-only:** on PostgreSQL, queries run in a read-only transaction as the `text2sql_reader` role, which can only
  `SELECT` and cannot read the query history. A new database creates the role automatically. For an existing one, run
  `bash scripts/create_reader_role.sh` once.

## Self-correction, confidence and feedback

* **Self-correction:** if the generated SQL fails in the database (wrong column, type mismatch), the error goes back
  to the model once and the corrected query is run. The dashboard marks it "Auto-fixed" and can show the first query
  and its error. A query blocked by the validator is never retried. Switch off with `SQL_REPAIR_ENABLED=false`, or
  per request with `"sql_repair": false`.
* **Confidence badge:** High, Medium or Low, from the best table and example retrieval scores and whether a repair
  was needed. Low adds "Please check this SQL".
* **Feedback:** thumbs up/down under each answer, stored in the `query_feedback` table (`POST /api/feedback`).

## Local development (without Docker)

Needs Python 3.12+, Node 22+ and a running PostgreSQL (for example `docker compose up postgres`).

```bash
# backend
cd backend
python3 -m venv venv && source venv/bin/activate
pip install -r requirements.txt
PYTHONPATH=. uvicorn app.main:app --reload --port 8000

# frontend (second terminal)
cd frontend
npm install
npm run dev
```

If PostgreSQL is not reachable, the backend falls back to a local SQLite copy so the app still starts.

## Tests

```bash
cd backend
PYTHONPATH=. python -m pytest -q        # 207 tests (+2 live-provider tests, skipped unless RUN_LIVE_TESTS=1)
cd ../frontend && npm run lint && npm test && npm run build
```

The tests need no API key and no network (they cover the validator, query limits, cost check, RAG, the RBAC
policy loader, the sqlglot permission checker, masking, row filters, the LangGraph routing and its retry limit). GitHub Actions runs them and the frontend build on every push
(`.github/workflows/ci.yml`).

## Evaluation

All scripts read `GEMINI_API_KEY` from `.env` and write JSON into `backend/benchmarks/`.

```bash
cd backend
PYTHONPATH=. python benchmarks/rag_ablation.py --configs B,C,D     # 30-question suite (backend must be running)
PYTHONPATH=. python benchmarks/rag_ablation.py --configs E --repair  # same, with SQL self-correction on
PYTHONPATH=. python benchmarks/rag_spider_eval.py --limit 40        # Spider dev subset (see datasets/README.md)
PYTHONPATH=. python benchmarks/run_benchmark.py                     # project accuracy benchmark
```

### LangGraph pipeline and RBAC evaluation

Latest run with token counts, time per step and LangGraph retries: [`results/run_2026-12-10_tokens/EVAL_REPORT.md`](results/run_2026-12-10_tokens/EVAL_REPORT.md) (write a new run to its own folder with `--out`).

```bash
backend/venv/bin/python -m evals.run_all            # from the repository root; about 20 minutes on the free Gemini tier
backend/venv/bin/python -m evals.run_all --limit 5  # quick check
```

Writes `results/EVAL_REPORT.md` (plus CSV/JSON): execution accuracy of the old pipeline vs the LangGraph pipeline
and Gemini vs Ollama on the 30-question suite, the RBAC suite in `evals/rbac_cases.yaml` (block rate on forbidden
questions and prompt injections, false-block rate, PII leaks found by independent checks), how often the repair
loop ran and fixed a query, and median/p95 latency per provider. A provider that is not reachable is reported as
"not run" with the reason. These results do not replace the paper's numbers below.

### Query efficiency

Accuracy says whether the rows are right, not whether the query was a sensible way to get them. The benchmark
runners therefore run `EXPLAIN (ANALYZE, BUFFERS)` on the generated and the reference SQL (read-only transaction)
and report the **Valid Efficiency Score** from the BIRD benchmark (Li et al., 2023):
`VES = (1/N) Σ [correct] · sqrt(cost_reference / cost_generated)`. A wrong answer scores 0; a correct one scores 1
when it costs the same as the reference, more when cheaper, less when dearer. It is reported three ways: planner
cost, execution time and pages read. On this small demo database times are a few milliseconds and mostly noise,
so planner cost and pages read are the meaningful ones. Cases more than twice as expensive as the reference are
listed. Efficiency needs PostgreSQL; on the SQLite fallback the fields are empty.

Results reported in the paper (own 30-question suite, n=30; Spider dev subset, n=32):

| Finding | Result |
|---|---|
| Schema notes + value hints | 86.7% → 96.7% execution accuracy |
| Table retrieval | prompt tokens 1,108 → 561 (−49%), table recall@4 = 1.00 |
| Spider subset, example retrieval | 62.5% → 71.9% |
| Past queries re-run | agreement with earlier correct answers 85.0% → 97.5% |
| Validator | 25/25 attacks blocked, 0/222 valid queries blocked |

At these sample sizes the accuracy differences are not statistically significant; the paper reports confidence
intervals and says so. Table retrieval cost two questions on the small 11-table schema (departments vs
corp_departments are near-duplicates), and the paper discusses this openly.

## API

| Endpoint | Description |
|---|---|
| `POST /api/query` | Question → SQL → validation → execution (one repair retry on a database error) → chart hints, confidence (optional `use_schema_rag`, `use_example_rag` and `sql_repair` switches) |
| `POST /api/feedback` | Thumbs up (1) or down (-1) for a generated query |
| `POST /api/generate-sql` | Question → SQL only |
| `POST /api/execute-query` | Validate and run a SQL string (`confirm_expensive: true` runs a query held by the cost check) |
| `GET /api/schema` | Live schema (tables, columns, keys) |
| `GET /api/history` | Query history |
| `POST /api/export` | CSV, Excel or PDF export |
| `GET /api/health` | Database and model status |
| `GET /api/rag/status` | Index sizes and retrieval settings |
| `GET /api/rag/ablation` | Latest ablation results shown in the dashboard |
| `GET/POST /api/rag/history-eval[/run]` | Re-run past queries with RAG on and off |
| `GET/POST /api/benchmarks[/run]` | Benchmark results and runner |
| `POST /ask` | LangGraph pipeline with RBAC; needs `X-API-Key`; returns decision, SQL, (masked) rows, answer, audit id, tokens and cost (`usage`, `llm_calls`), `step_ms`, `transient_errors` |
| `GET /audit` | Recent audit records (admin key only) |
| `GET /health` | Database, LLM provider and RBAC policy status |

## Repository layout

```
backend/            FastAPI app (app/), RAG code (app/services/rag_*.py), tests/, benchmarks/, scripts/
backend/app/lc/     LangChain + LangGraph pipeline (models, retriever, chain, graph)
backend/app/security/  RBAC: policies, sqlglot permission checks, row filters, masking, API keys, audit log
config/             rbac_policies.yaml, users.yaml
evals/              python -m evals.run_all (accuracy, RBAC suite, retry loop, latency) -> results/
frontend/           React + Vite dashboard (src/pages, src/components), see docs/FRONTEND_GUIDE.md
database/init.sql   Schema and seed data
docker/             Dockerfiles
docker-compose.yml  postgres + backend + frontend (+ ollama with COMPOSE_PROFILES=ollama)
datasets/           Spider download instructions and loader (data not stored in Git)
docs/               Paper, review reports, project notes
scripts/            Helper scripts (rebuild UI, run RAG checks)
```

More detail on the retrieval layer is in [`backend/RAG.md`](backend/RAG.md).

## Configuration

Everything is set in `.env` (see `.env.example`). Only `GEMINI_API_KEY` is required. For `POST /ask`, set the
`DEMO_API_KEY_*` variables (a user with an empty key is disabled) and optionally `LLM_PROVIDER=ollama`
(start Ollama with `COMPOSE_PROFILES=ollama docker compose up --build`, set `OLLAMA_BASE_URL=http://ollama:11434`,
then `docker compose exec ollama ollama pull llama3.1:8b` and `... ollama pull nomic-embed-text`). The RAG settings
(`RAG_SCHEMA_TOP_K`, `RAG_EXAMPLES_TOP_K`, …) are optional.

## Troubleshooting

* **UI did not change after editing the frontend:** the Docker image contains a built copy of the UI. Run
  `bash scripts/update_ui.sh`.
* **429 / quota errors:** the free Gemini tier is rate limited; the client tries fallback models, then reports the error.
* **Port 5432 already in use:** stop your local PostgreSQL or change the port mapping in `docker-compose.yml`.

## License

MIT, see [LICENSE](LICENSE).
