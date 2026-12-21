# Technology choices

Each row: what we chose, real alternatives, the trade-off, why, and one sentence for an interview. "Does the code use it?" matters more than a feature list, so it is stated where it is easy to over-claim.

## Summary

| Part | Chosen | Alternatives | Trade-off | Why ours | Interview answer |
|---|---|---|---|---|---|
| **Frontend** | React + Vite | Next.js, Streamlit, Gradio | More work than Streamlit, fewer built-in features than Next.js | A dashboard behind a login needs no server-rendered pages, and the backend exists already | "The page is an app that talks to FastAPI, so a static React build is enough; Next.js would add a second server I don't need." |
| **Language (frontend)** | JavaScript | TypeScript | No type checks, so mistakes show up later | I can explain every line; tests with recorded answers catch the usual mistakes | "For a larger team I would choose TypeScript; here I chose what I can fully explain." |
| **Styling** | Plain CSS, one file per component | Tailwind CSS, CSS-in-JS | More files, and names must be chosen with care | No extra tool to learn or install; the rules are standard CSS | "The dashboard is small, so plain CSS with variables for colours and dark mode is enough." |
| **Backend** | FastAPI | Flask, Django | Younger than Django, no admin pages | Checks request bodies from type hints and documents the API by itself | "Requests are validated before my code runs, and `/docs` is free." |
| **Database** | PostgreSQL 16 | MySQL, SQLite | Needs a server | Roles, schemas, time limits per query; see below | "MySQL would also work; I use PostgreSQL's schemas, read-only roles and statement timeouts." |
| **Vector store** | ChromaDB | pgvector, FAISS, Pinecone | One more component than pgvector | Runs inside Python, filters by metadata, needs no server | "My index has about a thousand short texts. That does not need a database extension or a paid service." |
| **Language models** | Gemini, with Llama 3.1 8B and Qwen 2.5 Coder 7B as local options | GPT, Claude | Cloud: better answers, data leaves. Local: private, slower, weaker | Free tier for a student project; one setting switches to local | "Cloud for quality, local for privacy; the rest of the code does not know which one it is." |
| **Embeddings** | `gemini-embedding-001`; locally `e5-base-v2` | Other Hugging Face models | See below | Tables from solved examples matter more than the model | "I measured Gemini and seven open models. Gemini is clearly best at plain table search, but in the whole system it and six open models have overlapping intervals, and the medical MedCPT was lower. So I don't claim a winner." |
| **Orchestration** | LangGraph | Plain Python, LlamaIndex | A dependency that changes often | The repair loop and the refusal paths are explicit and drawable | "It is a small state machine. Plain Python would work; the graph makes the rule 'never retry a refusal' visible." |
| **SQL safety** | sqlglot (syntax tree) | Regular expressions, prompt rules | Must understand the SQL dialect; refuses what it cannot parse | Aliases, CTEs and sub-queries hide columns from text search | "A regex sees letters; a tree sees which column is really read." |
| **Tracing** | Langfuse, self-hosted (optional) | LangSmith, own log files | Six more containers; does not measure accuracy | Every step, its time and tokens in one view, and questions stay on the machine | "Scripts measure the system; Langfuse explains a single question." |
| **Packaging** | Docker Compose | Starting each service by hand | Docker must be installed; images take space | One command starts database, backend and dashboard in the right order | "Compose waits until PostgreSQL is healthy before the backend starts." |

## Frontend: React, Vite and Next.js for beginners

* **Plain JavaScript** can change a page by hand: find an element, change its text. With many parts that depend on each other you forget one.
* **React** turns this around. You describe how the page looks *for a given state*, and React updates what changed. It is a library: it does not decide how you load data or build the project.
* **Vite** is not a competitor of React. It is the workshop: it translates JSX, reloads the page while you edit, and packs the result into static files that any web server can deliver (here nginx).
* **Next.js** is a framework around React. It adds pages by folder, a Node.js server, and *server-side rendering*: the HTML is built on the server, so it appears fast and search engines can read it. That pays off for shops and blogs.
* **Streamlit / Gradio** build a page from a Python script. Excellent for a demo in an hour. A pipeline timeline, role switcher and own layout get hard quickly.

The project used Next.js before. It ran as a second server, but every page was a client component that called FastAPI, so its main advantage was not used.

The styling used Tailwind CSS before. It was replaced by plain CSS files with the same look (December 2026).

## Database: PostgreSQL, MySQL or SQLite?

Honest answer: **MySQL would also work.** Reasons for PostgreSQL, and whether the code uses them:

| Reason | Used here? |
|---|---|
| Several schemas in one database (`public`, `synthea`, `ehrsql`) with a search path per query | **Yes**: `executor_service._limits` |
| Login that can only read, and only certain schemas | **Yes**: `clinical_reader`, created in `scripts/clinical_load_common.py`. MySQL can do this too |
| Read-only transaction and time limit per statement | **Yes**: `SET TRANSACTION READ ONLY`, `statement_timeout`. MySQL has similar settings |
| Cost estimate before running (`EXPLAIN (FORMAT JSON)`) | **Yes**: `services/query_cost.py` |
| `FILTER (WHERE ...)`, window functions, `ILIKE` | **Yes**, the generated SQL may use them. MySQL 8 has window functions, but not `FILTER` or `ILIKE` |
| Row-level security (`CREATE POLICY`) | **No.** Row filters are added by our code. This would be the next step |
| pgvector | **No** |

**SQLite** is one file without a server: no logins, no roles, weak typing. Right for the EHRSQL benchmark (it is shipped that way) and for tests, wrong for an application with patient data.

## Vector store: why not pgvector?

| | ChromaDB | pgvector | FAISS | Pinecone |
|---|---|---|---|---|
| What it is | Embedded vector database | PostgreSQL extension | Search library | Cloud service |
| Filter by metadata | Yes | Yes, SQL | Not built in | Yes |
| Extra server | No | Uses PostgreSQL | No | External |
| Good when | Small to medium, inside Python | Vectors belong to rows you join anyway | Millions of vectors, own storage | No wish to run anything |

Our vectors describe *tables and example questions*, not patients, so there is nothing to join them with. About 1,000 entries are searched in milliseconds. pgvector would make sense if we searched clinical notes and wanted row-level security on them.

## Language models

| | Gemini | GPT / Claude | Llama 3.1 8B / Qwen 2.5 Coder 7B |
|---|---|---|---|
| Where it runs | Google | OpenAI / Anthropic | Your computer (Ollama) |
| Free tier for students | Yes, with limits | Not for the API in the same way | No cost per call |
| Question leaves the machine | Yes | Yes | No |
| Measured here | See `docs/INTERVIEW_FACTS.md` | No | See `docs/INTERVIEW_FACTS.md` |

Measured on the same 300 EHRSQL questions, all with the same local embeddings (`results/CLINICAL_EVAL_REPORT.md`, sections 1 and 2):

| | Gemini 3.5 Flash-Lite | Qwen 2.5 Coder 7B | Llama 3.1 8B |
|---|---|---|---|
| Answerable questions right (strict) | 215/237 = 90.7% | 190/237 = 80.2% | 172/237 = 72.6% |
| Unanswerable questions declined | 57/63 = 90.5% | 55/63 = 87.3% | 40/63 = 63.5% |
| Median time per question | 4.0 s | 15.6 s | 18.1 s |

Qwen is the better local choice here. It is trained for code and Llama is a general model, so this is not a statement about the two model families. The app's Ollama default is still Llama; `OLLAMA_MODEL=qwen2.5-coder:7b` switches it.

We did not measure GPT or Claude, so we make no claim about them.

## Embeddings

Measured on 237 EHRSQL test questions with 36 tables (`results/clinical/retrieval_models.json`; table in section 5 of the evaluation report). Two lessons:

0. Retrieval saved tokens, not mistakes: accuracy with the full schema in the prompt was the same within noise up to 215 tables (section 6 of the report).
1. Vector search on table descriptions alone is weak for every model, because questions do not mention linking tables.
2. With tables from solved examples, the models are close together, and the order on the validation split is not the order on the test split. That is what noise looks like.

## Orchestration

| | LangGraph | Plain Python | LlamaIndex |
|---|---|---|---|
| Loop with a limit | Conditional edge | `while` | Possible, not the focus |
| Retry of temporary failures per step | Built in (`RetryPolicy`) | Write it yourself | Partly |
| Best at | Flows with branches | Few straight steps | Searching documents |

A fair criticism: the whole graph would fit into about 150 lines of plain Python. We gain a drawable flow, retries per node and a typed state; we pay with a dependency.

## SQL safety

* **Prompt rules** ("only write SELECT"): help the model to be useful, prove nothing.
* **Regular expressions**: block `DROP`, miss `SELECT x FROM (SELECT ssn AS x FROM patients) t`.
* **sqlglot**: parses the query, finds every table and column, follows aliases. Limits: it must know the dialect, and unusual SQL is refused.

We use all three, but only the last one, with the database rights behind it, counts as protection.
