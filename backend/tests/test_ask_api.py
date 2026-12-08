"""POST /ask, GET /audit, GET /health with a fake graph (no model, no network)."""
import pytest
from fastapi.testclient import TestClient

from app.lc import service
from app.lc.graph import GraphDeps, build_graph
from app.main import app
from app.security import audit as audit_module
from app.security.audit import AuditLog
from app.security.policy import load_policies

from tests.test_lc_graph import FakeRetriever, ScriptedLLM, make_executor
from tests.test_rbac import SCHEMA

ADMIN_KEY, VIEWER_KEY = "admin-key-for-tests-123", "viewer-key-for-tests-456"


@pytest.fixture
def client(monkeypatch, tmp_path):
    import sqlite3

    monkeypatch.setenv("DEMO_API_KEY_ADMIN", ADMIN_KEY)
    monkeypatch.setenv("DEMO_API_KEY_VIEWER", VIEWER_KEY)
    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    log = AuditLog(str(tmp_path / "audit.db"))
    monkeypatch.setattr(audit_module, "_log", log)
    conn = sqlite3.connect(":memory:", check_same_thread=False)
    conn.executescript("CREATE TABLE products (product_id INT, product_name TEXT, category TEXT, unit_price REAL,"
                       " stock_quantity INT); INSERT INTO products VALUES (1,'A','X',10,5),(2,'B','X',20,3);")
    llm = ScriptedLLM("SELECT category, COUNT(*) AS n FROM products GROUP BY category")
    graph = build_graph(GraphDeps(provider="gemini", schema=SCHEMA, execute=make_executor(conn),
                                  structured_llm=llm.runnable(), retriever=FakeRetriever(), audit=log,
                                  get_policy=load_policies().get, write_dialect="sqlite"))
    monkeypatch.setattr(service, "get_graph", lambda provider=None: graph)
    return TestClient(app)


def test_ask_needs_a_valid_key_and_logs_the_failure(client):
    assert client.post("/ask", json={"question": "q"}).status_code == 401
    assert client.post("/ask", json={"question": "q"}, headers={"X-API-Key": "nope-nope-nope-nope"}).status_code == 401
    records = client.get("/audit", headers={"X-API-Key": ADMIN_KEY}).json()["records"]
    assert records[0]["refusal_reason"] == "missing or invalid API key"


def test_role_comes_from_the_key_not_the_body(client):
    r = client.post("/ask", json={"question": "products per category", "role": "admin"},
                    headers={"X-API-Key": VIEWER_KEY})
    body = r.json()
    assert r.status_code == 200 and body["role"] == "viewer" and body["user"] == "vera"
    assert body["decision"] == "allowed" and body["rows"] == [{"category": "X", "n": 2}]


def test_audit_is_admin_only(client):
    assert client.get("/audit", headers={"X-API-Key": VIEWER_KEY}).status_code == 403
    client.post("/ask", json={"question": "products per category"}, headers={"X-API-Key": ADMIN_KEY})
    records = client.get("/audit?limit=5", headers={"X-API-Key": ADMIN_KEY}).json()["records"]
    assert records[0]["username"] == "alice" and records[0]["decision"] == "allowed"


def test_health_reports_roles(client):
    body = client.get("/health").json()
    assert {"admin", "analyst", "viewer", "cs_advisor"} <= set(body["rbac"]["roles"])
    assert body["rbac"]["enabled_demo_users"] >= 2 and "database" in body
