"""SQL self-correction, confidence levels and feedback storage, on in-memory SQLite with a fake model."""
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.pool import StaticPool

from app.api import endpoints
from app.core.config import settings
from app.services import executor_service as executor_module
from app.services.ai_service import ai_service
from app.services.confidence import assess_confidence
from app.services.prompt_builder import build_repair_prompt


@pytest.fixture(autouse=True)
def sqlite_db(monkeypatch):
    engine = create_engine("sqlite://", poolclass=StaticPool)
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE products (product_id INTEGER, name TEXT, price REAL)"))
        conn.execute(text("INSERT INTO products VALUES (1, 'Pen', 2.5), (2, 'Book', 12.0)"))
    monkeypatch.setattr(executor_module, "reader_engine", engine)
    monkeypatch.setattr(endpoints, "engine", engine)
    monkeypatch.setattr(settings, "SQL_REPAIR_ENABLED", True)
    monkeypatch.setattr(settings, "SQL_REPAIR_MAX_RETRIES", 1)
    return engine


class FakeRepair:
    """Stands in for ai_service.repair_sql and records what it was asked."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.calls = []

    def __call__(self, prompt, failed_sql, error):
        self.calls.append((prompt, failed_sql, error))
        return self.answers.pop(0) if self.answers else None


def _run(monkeypatch, sql, fake, **request_fields):
    monkeypatch.setattr(ai_service, "repair_sql", fake)
    request = endpoints.ProcessQueryRequest(prompt="names of products", **request_fields)
    result = executor_module.executor_service.execute_query(sql)
    return endpoints._repair_failed_sql(request, "PROMPT", sql, result)


# --- self-correction -------------------------------------------------------

def test_failed_sql_is_repaired_with_the_database_error(monkeypatch):
    fake = FakeRepair("SELECT name FROM products;")
    info = _run(monkeypatch, "SELECT product_name FROM products;", fake)
    assert info["repaired"] is True and info["attempts"] == 1
    assert info["execution"]["row_count"] == 2
    assert info["original_sql"] == "SELECT product_name FROM products;"
    prompt, failed_sql, error = fake.calls[0]
    assert prompt == "PROMPT" and "product_name" in failed_sql and "product_name" in error


def test_successful_sql_is_not_retried(monkeypatch):
    fake = FakeRepair("SELECT 1;")
    info = _run(monkeypatch, "SELECT name FROM products;", fake)
    assert info["attempted"] is False and fake.calls == []


def test_validator_block_is_not_retried(monkeypatch):
    fake = FakeRepair("SELECT 1;")
    info = _run(monkeypatch, "DROP TABLE products;", fake)
    assert info["attempted"] is False and fake.calls == []


def test_repair_that_still_fails_keeps_the_original_result(monkeypatch):
    fake = FakeRepair("SELECT also_wrong FROM products;")
    info = _run(monkeypatch, "SELECT product_name FROM products;", fake)
    assert info["attempted"] is True and info["repaired"] is False and info["attempts"] == 1


def test_repair_can_be_switched_off_per_request(monkeypatch):
    fake = FakeRepair("SELECT name FROM products;")
    info = _run(monkeypatch, "SELECT product_name FROM products;", fake, sql_repair=False)
    assert info["attempted"] is False and fake.calls == []


def test_repair_into_a_blocked_statement_is_rejected(monkeypatch):
    fake = FakeRepair("DELETE FROM products;")
    info = _run(monkeypatch, "SELECT product_name FROM products;", fake)
    assert info["repaired"] is False
    with endpoints.engine.connect() as conn:
        assert conn.execute(text("SELECT COUNT(*) FROM products")).scalar() == 2


def test_repair_prompt_contains_failed_sql_and_error():
    prompt = build_repair_prompt("BASE PROMPT", "SELECT x FROM t;", "no such column: x")
    assert prompt.startswith("BASE PROMPT") and "SELECT x FROM t;" in prompt and "no such column: x" in prompt


def test_sql_repair_is_not_passed_to_retrieval():
    request = endpoints.ProcessQueryRequest(prompt="q", sql_repair=True, use_schema_rag=False)
    options = request.rag_dict()
    assert "sql_repair" not in options and options["use_schema_rag"] is False


# --- confidence ------------------------------------------------------------

def _rag(table_score=None, example_score=None):
    rag = {}
    if table_score is not None:
        rag["schema"] = {"used": True, "retrieved": [{"table": "t", "score": table_score},
                                                     {"table": "u", "score": table_score - 0.1}]}
    if example_score is not None:
        rag["examples"] = {"used": True, "items": [{"score": example_score}]}
    return rag


@pytest.mark.parametrize("table, example, repaired, level", [
    (0.85, 0.90, False, "high"),
    (0.85, 0.90, True, "low"),
    (0.70, 0.90, False, "high"),
    (0.60, 0.90, False, "medium"),
    (0.70, 0.70, False, "medium"),
    (0.50, 0.90, False, "low"),
    (0.85, 0.60, False, "low"),
    (None, None, False, "medium"),
    (0.85, None, False, "medium"),
])
def test_confidence_levels(table, example, repaired, level):
    result = assess_confidence(_rag(table, example), repaired)
    assert result["level"] == level
    assert result["reasons"] or level == "high"


def test_confidence_handles_missing_rag():
    assert assess_confidence(None)["level"] == "medium"


# --- feedback --------------------------------------------------------------

def test_feedback_is_stored_and_table_created_on_demand(sqlite_db):
    response = endpoints.submit_feedback(endpoints.FeedbackRequest(
        history_id=7, prompt="names of products", sql_query="SELECT name FROM products;", rating=-1,
        comment="wrong column"))
    assert response["saved"] is True
    with sqlite_db.connect() as conn:
        row = conn.execute(text("SELECT history_id, rating, comment FROM query_feedback")).one()
    assert tuple(row) == (7, -1, "wrong column")


def test_feedback_rejects_other_ratings():
    with pytest.raises(endpoints.HTTPException) as err:
        endpoints.submit_feedback(endpoints.FeedbackRequest(prompt="q", sql_query="SELECT 1;", rating=5))
    assert err.value.status_code == 400


def test_history_insert_returns_the_new_id(sqlite_db):
    with sqlite_db.begin() as conn:
        conn.execute(text(
            "CREATE TABLE query_history (id INTEGER PRIMARY KEY AUTOINCREMENT, prompt TEXT, sql_query TEXT, "
            "row_count INT, execution_time_ms REAL, status TEXT, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)"))
    first = endpoints._db_insert_history("q1", "SELECT 1;", 1, 1.0, "success")
    second = endpoints._db_insert_history("q2", "SELECT 2;", 1, 1.0, "success")
    assert (first, second) == (1, 2)
