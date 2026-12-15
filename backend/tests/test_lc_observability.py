"""
Cost, speed and resilience of the LangGraph pipeline (no network, no API key):
  * token usage per model call, totals and cost (only with configured prices)
  * time per step
  * LangGraph RetryPolicy for temporary failures, and its error handlers
  * LangSmith tracing: off by default, and when on, result rows never leave the machine
"""
import json
import sqlite3

import pytest
from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableLambda

from app.core.config import settings
from app.lc import tracing, usage
from app.lc.chain import SQLAnswer, generate_sql
from app.lc.graph import public_result, run_question
from app.lc.retry import is_transient
from app.services.sql_validator import SQLValidationError

from tests.test_lc_graph import ScriptedLLM, make


@pytest.fixture
def db():
    conn = sqlite3.connect(":memory:", check_same_thread=False)
    conn.executescript("""
        CREATE TABLE students (student_id INT, first_name TEXT, last_name TEXT, email TEXT, department_id INT,
                               cgpa REAL, enrollment_year INT);
        INSERT INTO students VALUES (1,'Ann','Lee','ann@x.edu',1,9.1,2022), (2,'Bob','Ray','bob@x.edu',2,7.5,2023);
    """)
    return conn


class RawLLM:
    """Like a real model with include_raw=True: returns {"raw": AIMessage(usage), "parsed": SQLAnswer}."""

    def __init__(self, *sqls, input_tokens=100, output_tokens=20):
        self.sqls, self.calls = list(sqls), 0
        self.inp, self.out = input_tokens, output_tokens

    def runnable(self):
        def run(_prompt):
            self.calls += 1
            item = self.sqls[min(self.calls - 1, len(self.sqls) - 1)]
            if isinstance(item, Exception):
                raise item
            raw = AIMessage(content="", usage_metadata={"input_tokens": self.inp, "output_tokens": self.out,
                                                         "total_tokens": self.inp + self.out},
                            response_metadata={"model_name": "fake-model"})
            return {"raw": raw, "parsed": SQLAnswer(sql=item), "parsing_error": None}
        return RunnableLambda(run)


class FlakyRetriever:
    """Fails with the given error `fails` times, then returns every table."""

    def __init__(self, error, fails):
        self.error, self.fails, self.calls = error, fails, 0

    def retrieve(self, question, allowed=None, **kw):
        from app.lc.retriever import Retrieved
        from tests.test_rbac import SCHEMA

        self.calls += 1
        if self.calls <= self.fails:
            raise self.error
        tables = sorted(allowed) if allowed is not None else sorted(SCHEMA)
        return Retrieved(tables[:6], [], [])


@pytest.fixture
def no_prices(monkeypatch):
    monkeypatch.setattr(settings, "LLM_PRICE_INPUT_PER_1M", None)
    monkeypatch.setattr(settings, "LLM_PRICE_OUTPUT_PER_1M", None)


# --- tokens and cost --------------------------------------------------------------------------------------------
def test_tokens_are_counted_per_call_and_written_to_the_audit(db, tmp_path, no_prices):
    llm = RawLLM("SELECT first_name FROM students WHERE cgpa >", "SELECT first_name FROM students WHERE cgpa > 8")
    graph, deps, _ = make(db, llm, tmp_path)
    s = run_question(graph, "top students", "alice", "admin")
    assert s["decision"] == "allowed" and s["repairs"] == 1
    assert s["usage"]["llm_calls"] == 2                       # generation + one repair
    assert (s["usage"]["input_tokens"], s["usage"]["output_tokens"]) == (200, 40)
    assert [c["step"] for c in s["usage"]["by_call"]] == ["generate_sql", "repair_sql"]
    assert s["usage"]["cost_usd"] is None                     # no price configured -> no guessed cost
    rec = deps.audit.recent()[0]
    assert (rec["llm_calls"], rec["input_tokens"], rec["output_tokens"], rec["cost_usd"]) == (2, 200, 40, None)
    out = public_result(s)
    assert out["usage"]["input_tokens"] == 200 and out["llm_calls"][1]["model"] == "fake-model"


def test_cost_uses_the_configured_prices(monkeypatch):
    monkeypatch.setattr(settings, "LLM_PRICE_INPUT_PER_1M", 2.0)
    monkeypatch.setattr(settings, "LLM_PRICE_OUTPUT_PER_1M", 10.0)
    assert usage.cost_usd("gemini", 1_000_000, 100_000) == pytest.approx(3.0)
    assert usage.cost_usd("ollama", 1_000_000, 100_000) == 0.0   # local model: no per-call cost


def test_models_without_usage_still_work(db, tmp_path, no_prices):
    graph, deps, _ = make(db, ScriptedLLM("SELECT first_name FROM students"), tmp_path)
    s = run_question(graph, "names", "alice", "admin")
    assert s["decision"] == "allowed" and s["usage"]["llm_calls"] == 0


def test_unreadable_model_answer_is_an_error_but_tokens_are_kept():
    def run(_):
        raw = AIMessage(content="", usage_metadata={"input_tokens": 5, "output_tokens": 1, "total_tokens": 6})
        return {"raw": raw, "parsed": None, "parsing_error": ValueError("not json")}
    used = []
    with pytest.raises(SQLValidationError):
        generate_sql(RunnableLambda(run), "q", "schema", "examples", usage_out=used)
    assert used[0]["input_tokens"] == 5


# --- time per step ----------------------------------------------------------------------------------------------
def test_every_step_is_timed(db, tmp_path):
    graph, deps, _ = make(db, ScriptedLLM("SELECT first_name FROM students"), tmp_path)
    s = run_question(graph, "names", "alice", "admin")
    assert set(s["step_ms"]) == {"authorize", "retrieve_schema", "generate_sql", "validate_sql", "execute_sql",
                                 "mask_output", "answer"}
    assert all(v >= 0 for v in s["step_ms"].values())
    assert set(deps.audit.recent()[0]["step_ms"]) == set(s["step_ms"])


# --- which errors are temporary ---------------------------------------------------------------------------------
class StatusError(Exception):
    def __init__(self, status_code):
        super().__init__(f"HTTP {status_code}")
        self.status_code = status_code


@pytest.mark.parametrize("exc, expected", [
    (TimeoutError("read timed out"), True),
    (ConnectionError("reset"), True),
    (StatusError(503), True),
    (StatusError(429), True),
    (StatusError(400), False),                                # bad request: retrying cannot help
    (StatusError(401), False),                                # bad key
    (RuntimeError("429 RESOURCE_EXHAUSTED quota"), True),
    (ValueError("syntax error near FROM"), False),
    (SQLValidationError("Only SELECT queries are permitted."), False),
])
def test_is_transient(exc, expected):
    assert is_transient(exc) is expected


def test_server_disconnect_from_httpcore_is_transient():
    # Seen in a real evaluation run: httpcore's error is not a subclass of httpx's, so both must be recognised
    import httpcore
    import httpx

    assert is_transient(httpcore.RemoteProtocolError("Server disconnected without sending a response."))
    assert is_transient(httpx.RemoteProtocolError("Server disconnected without sending a response."))
    assert is_transient(httpcore.ReadTimeout("read"))


def test_is_transient_follows_the_cause():
    try:
        try:
            raise TimeoutError("socket")
        except TimeoutError as inner:
            raise RuntimeError("model call failed") from inner
    except RuntimeError as exc:
        assert is_transient(exc)


# --- LangGraph RetryPolicy --------------------------------------------------------------------------------------
def test_temporary_model_failure_is_retried_by_langgraph(db, tmp_path):
    llm = RawLLM(StatusError(503), "SELECT first_name FROM students")
    graph, deps, _ = make(db, llm, tmp_path)
    s = run_question(graph, "names", "alice", "admin")
    assert s["decision"] == "allowed" and llm.calls == 2
    assert s["transient_errors"] == 1 and s["repairs"] == 0   # a retry is not a repair
    assert deps.audit.recent()[0]["transient_errors"] == 1


def test_model_that_keeps_failing_ends_as_an_audited_error(db, tmp_path):
    llm = RawLLM(StatusError(429))
    graph, deps, _ = make(db, llm, tmp_path)
    s = run_question(graph, "names", "alice", "admin")
    assert llm.calls == deps.retry_attempts == 3
    assert s["decision"] == "error" and s["error_kind"] == "provider" and "after 3 attempts" in s["error"]
    assert s["trace"][-1] == "audit" and deps.audit.recent()[0]["decision"] == "error"


def test_permanent_model_error_is_not_retried(db, tmp_path):
    llm = RawLLM(StatusError(401))
    graph, deps, _ = make(db, llm, tmp_path)
    s = run_question(graph, "names", "alice", "admin")
    assert llm.calls == 1 and s["decision"] == "error" and s["transient_errors"] == 0


def test_retrieval_outage_falls_back_after_the_retries(db, tmp_path):
    graph, deps, _ = make(db, ScriptedLLM("SELECT first_name FROM students"), tmp_path)
    deps.retriever = FlakyRetriever(TimeoutError("embeddings down"), fails=99)
    s = run_question(graph, "names", "arjun", "analyst")
    assert deps.retriever.calls == 3
    assert s["decision"] == "allowed" and "retrieval fallback" in s["retrieval_note"]
    assert "employees" not in s["tables"]                     # the fallback still uses only the role's tables
    from app.lc.graph import public_result
    shown = public_result(s)
    assert shown["retrieval_fallback"] is True and "embeddings down" not in str(shown)   # said openly, without internals


def test_security_refusal_is_still_never_retried(db, tmp_path):
    llm = RawLLM("SELECT salary FROM employees")
    graph, deps, _ = make(db, llm, tmp_path)
    s = run_question(graph, "salaries", "arjun", "analyst")
    assert s["decision"] == "refused" and llm.calls == 1 and s["transient_errors"] == 0


# --- LangSmith tracing ------------------------------------------------------------------------------------------
def test_redact_removes_rows_and_answer_text_everywhere():
    data = {"question": "q", "rows": [{"email": "ann@x.edu"}], "nested": [{"rows": [{"a": 1}], "sql": "SELECT 1"}],
            "summary": "Answer: email = ann@x.edu", "columns": ["email"]}
    out = tracing.redact(data)
    assert "ann@x.edu" not in json.dumps(out)
    assert out["rows"] == "[1 rows hidden]" and out["nested"][0]["sql"] == "SELECT 1"
    assert out["columns"] == ["email"] and data["rows"][0]["email"] == "ann@x.edu"   # original untouched


def test_redact_removes_who_asked():
    from app.security.policy import load_clinical_policies

    policy = load_clinical_policies()["synthea"]["clinician"].bind({"provider_id": "prov-123"})
    out = tracing.redact({"username": "dr_x", "attributes": {"provider_id": "prov-123"}, "policy": policy, "role": "clinician",
                          "sql": "SELECT 1", "executed_sql": "SELECT 1 WHERE provider = 'prov-123'"})
    assert "prov-123" not in str(out) and "dr_x" not in str(out)
    assert out["role"] == "clinician" and out["sql"] == "SELECT 1"


def test_tracing_is_off_by_default(monkeypatch):
    monkeypatch.setattr(settings, "LC_TRACING", False)
    cfg = tracing.run_config("analyst", "gemini")
    assert "callbacks" not in cfg and "role:analyst" in cfg["tags"]


def test_tracing_needs_a_key(monkeypatch):
    monkeypatch.setattr(settings, "LC_TRACING", True)
    monkeypatch.setattr(settings, "LANGSMITH_API_KEY", "")
    assert not tracing.enabled() and "callbacks" not in tracing.run_config("admin", "gemini")


class _Resp:
    status_code, text, headers = 200, "{}", {}

    def json(self):
        return {}

    def raise_for_status(self):
        pass


class CapturingSession:
    """Stands in for the HTTP session of the LangSmith client: records what would be sent."""

    def __init__(self):
        self.sent = []

    def request(self, method, url, **kw):
        data = kw.get("data")
        self.sent.append(data.decode() if isinstance(data, bytes) else str(data))
        return _Resp()

    def mount(self, *a, **k):
        pass

    def close(self):
        pass


def test_traces_contain_the_steps_but_never_the_result_rows(db, tmp_path, monkeypatch):
    from langsmith import Client

    session = CapturingSession()
    client = Client(api_key="test-key", api_url="http://langsmith.invalid", session=session,
                    auto_batch_tracing=False, info={}, hide_inputs=tracing.redact, hide_outputs=tracing.redact)
    monkeypatch.setattr(settings, "LC_TRACING", True)
    monkeypatch.setattr(settings, "LANGSMITH_API_KEY", "test-key")
    tracing.set_client(client)
    try:
        graph, deps, _ = make(db, ScriptedLLM("SELECT first_name, email FROM students"), tmp_path)
        s = run_question(graph, "student emails", "alice", "admin", provider="fake")
        client.flush()
    finally:
        tracing.set_client(None)
    assert s["decision"] == "allowed" and s["rows"][0]["email"] == "ann@x.edu"   # the API answer is unchanged
    sent = "\n".join(session.sent)
    assert "student emails" in sent and "SELECT first_name, email FROM students" in sent
    assert '"name":"execute_sql"' in sent and "role:admin" in sent
    assert "rows hidden" in sent
    for value in ("ann@x.edu", "bob@x.edu", "Ann", "Bob"):
        assert value not in sent, f"{value} was sent to LangSmith"
    assert "test-key" not in sent.replace('"api_key"', "")


def test_old_pipeline_gemini_call_is_traced_without_the_api_key(monkeypatch):
    from langsmith import Client

    from app.services.llm_client import call_gemini

    class GeminiResponse:
        status_code = 200

        def json(self):
            return {"candidates": [{"content": {"parts": [{"text": "SQL:\n```sql\nSELECT 1;\n```"}]}}],
                    "usageMetadata": {"promptTokenCount": 50, "candidatesTokenCount": 7}}

    session = CapturingSession()
    client = Client(api_key="test-key", api_url="http://langsmith.invalid", session=session,
                    auto_batch_tracing=False, info={}, hide_inputs=tracing.redact, hide_outputs=tracing.redact)
    monkeypatch.setattr(settings, "LC_TRACING", True)
    monkeypatch.setattr(settings, "LANGSMITH_API_KEY", "test-key")
    tracing.set_client(client)
    try:
        res = call_gemini("Question: count students", "SECRET-GEMINI-KEY", ["m1"], post=lambda *a, **k: GeminiResponse())
        client.flush()
    finally:
        tracing.set_client(None)
    assert (res.prompt_tokens, res.output_tokens) == (50, 7)
    sent = "\n".join(session.sent)
    assert "gemini (old pipeline)" in sent and "count students" in sent and '"output_tokens":7' in sent
    assert "SECRET-GEMINI-KEY" not in sent


def test_old_pipeline_call_is_untouched_when_tracing_is_off(monkeypatch):
    from app.services.llm_client import call_gemini

    monkeypatch.setattr(settings, "LC_TRACING", False)

    class R:
        status_code = 200

        def json(self):
            return {"candidates": [{"content": {"parts": [{"text": "x"}]}}], "usageMetadata": {}}
    res = call_gemini("p", "k", ["m1"], post=lambda *a, **k: R())
    assert res.text == "x" and res.output_tokens is None


# --- Langfuse tracing -------------------------------------------------------------------------------------------
def test_langfuse_is_off_without_the_switch_and_keys(monkeypatch):
    assert "callbacks" not in tracing.run_config("admin", "gemini")
    monkeypatch.setattr(settings, "LANGFUSE_TRACING", True)
    monkeypatch.setattr(settings, "LANGFUSE_SECRET_KEY", "")
    assert not tracing.langfuse_enabled() and "callbacks" not in tracing.run_config("admin", "gemini")


def test_langfuse_never_points_at_the_cloud_by_default():
    from app.core.config import Settings

    assert Settings.model_fields["LANGFUSE_BASE_URL"].default.startswith("http://localhost")


def test_langfuse_traces_the_steps_but_never_result_rows(db, tmp_path, monkeypatch):
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

    memory = InMemorySpanExporter()               # stands in for the network: holds exactly what would be sent
    monkeypatch.setattr(settings, "LC_TRACING", False)
    monkeypatch.setattr(settings, "LANGFUSE_TRACING", True)
    monkeypatch.setattr(settings, "LANGFUSE_PUBLIC_KEY", "pk-lf-test")
    monkeypatch.setattr(settings, "LANGFUSE_SECRET_KEY", "sk-lf-test")
    tracing.reset_langfuse()
    try:
        tracing.get_langfuse(span_exporter=memory)
        graph, deps, _ = make(db, RawLLM("SELECT first_name, email FROM students"), tmp_path)
        s = run_question(graph, "student emails", "alice", "admin", provider="fake")
        tracing.flush()
        spans = memory.get_finished_spans()
    finally:
        tracing.reset_langfuse()
    assert s["rows"][0]["email"] == "ann@x.edu"   # the API answer is unchanged
    assert {"authorize", "generate_sql", "validate_sql", "execute_sql", "mask_output", "audit"} <= {x.name for x in spans}
    sent = "\n".join(x.to_json() for x in spans)
    assert "student emails" in sent and "SELECT first_name, email FROM students" in sent and "rows hidden" in sent
    for value in ("ann@x.edu", "bob@x.edu", "Ann", "Bob", "alice", "sk-lf-test"):
        assert value not in sent, f"{value} was sent to Langfuse"
