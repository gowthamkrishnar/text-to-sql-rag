"""Row cap and time limit of the SQL executor, run against in-memory SQLite."""
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.pool import StaticPool

from app.core.config import settings
from app.services import executor_service as module
from app.services.executor_service import executor_service

# Counts upwards; the LIMIT inside it decides how many rows there are
NUMBERS = (
    "WITH RECURSIVE n(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM n LIMIT {count}) "
    "SELECT {select} FROM n"
)


@pytest.fixture(autouse=True)
def sqlite_engine(monkeypatch):
    engine = create_engine("sqlite://", poolclass=StaticPool)
    monkeypatch.setattr(module, "reader_engine", engine)
    monkeypatch.setattr(settings, "QUERY_MAX_ROWS", 10)
    monkeypatch.setattr(settings, "QUERY_TIMEOUT_MS", 200)
    return engine


@pytest.mark.parametrize("count, returned, truncated", [(9, 9, False), (10, 10, False), (11, 10, True)])
def test_row_cap(count, returned, truncated):
    result = executor_service.execute_query(NUMBERS.format(count=count, select="x"))
    assert result["success"], result["error"]
    assert result["row_count"] == returned
    assert len(result["rows"]) == returned
    assert result["truncated"] is truncated


def test_slow_query_is_stopped():
    result = executor_service.execute_query(NUMBERS.format(count=10**9, select="COUNT(*)"))
    assert result["success"] is False
    assert result["blocked"] is False
    assert "ran longer than 0.2 seconds" in result["error"]


def test_connection_is_usable_after_a_timeout(sqlite_engine):
    executor_service.execute_query(NUMBERS.format(count=10**9, select="COUNT(*)"))
    with sqlite_engine.connect() as conn:
        assert conn.execute(text(NUMBERS.format(count=100000, select="COUNT(*)"))).scalar() == 100000


def test_other_errors_keep_the_database_message():
    result = executor_service.execute_query("SELECT * FROM missing_table")
    assert result["success"] is False
    assert "missing_table" in result["error"]
