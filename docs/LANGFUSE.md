# Langfuse: see what happened inside one question

The evaluation scripts answer "how good is the system?" (accuracy, attacks blocked). Langfuse answers "what happened in **this** question?":
which steps ran, how long each took, how many tokens the model used, and which SQL it wrote. It does not replace the scripts.

## Start and stop
```bash
bash scripts/langfuse.sh start
bash scripts/langfuse.sh login
bash scripts/langfuse.sh stop
```
`start` creates random passwords in `.env.langfuse` (git-ignored), starts Langfuse and switches tracing on in the app. Open
http://localhost:3100, log in, ask a question in the dashboard (http://localhost:3000), and look under **Tracing**.
Langfuse is six extra containers, so stop it when you don't need it, above all during long local-model tests.

## What is stored, and what is not
| In the trace | Never in the trace |
|---|---|
| The question, schema text, solved examples, SQL, decision | Result rows |
| Time of each step, tokens of each model call | The answer text built from the rows |
| Role and model | The username, the clinician's provider id, and the final SQL (its row filter holds that id) |

`redact()` in `backend/app/lc/tracing.py` removes these **before** anything is sent. A test runs the real graph and checks that no name
or e-mail is in the trace. The question itself is kept, and a question can contain a patient's name. That is why Langfuse runs on your
own machine here, and the address has no cloud default.

## How it is connected
`run_question()` in `graph.py` asks `run_config()` for the settings of a run. When tracing is on, that contains Langfuse's `CallbackHandler`.
LangGraph then reports every step to it, so the nine steps did not have to change.

If Langfuse is down, the app still answers; only the trace is missing.

## Limits
- Langfuse shows a price only for models in its own price list. The free tier costs nothing, so do not quote that price as money spent.
- Only the LangGraph pipeline (`/clinical/ask` and `/ask`) is traced, not the older university demo and not the evaluation scripts.
- A trace of a real patient's question would itself be protected data: it would need access control and a deletion date.
