"""
Audit log: one row per request to POST /ask, allowed or refused, written by the graph's last node.

Stored in a small SQLite file (AUDIT_DB_PATH), separate from the application database, so the read-only query
role can never read or change it, and it keeps working when PostgreSQL is down. It records who asked what,
which SQL was generated, the decision and why, how long it took and which model provider answered, plus what it
cost: model calls, input/output tokens, dollars (when prices are configured), time per step and temporary failures
that LangGraph retried.
Result rows are NOT stored: the log must not become a second copy of the sensitive data.
"""
from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

COLUMNS = ["ts", "username", "role", "question", "generated_sql", "executed_sql", "decision",
           "refusal_reason", "error", "latency_ms", "provider", "repairs", "row_count", "masked_columns",
           "llm_calls", "input_tokens", "output_tokens", "cost_usd", "step_ms", "transient_errors"]

# Columns added after the first version: existing audit files get them with ALTER TABLE (old rows stay, as NULL).
_ADDED_COLUMNS = {"llm_calls": "INTEGER", "input_tokens": "INTEGER", "output_tokens": "INTEGER",
                  "cost_usd": "REAL", "step_ms": "TEXT", "transient_errors": "INTEGER"}

_SCHEMA = """
CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    username TEXT,
    role TEXT,
    question TEXT,
    generated_sql TEXT,
    executed_sql TEXT,
    decision TEXT NOT NULL CHECK (decision IN ('allowed', 'refused', 'error')),
    refusal_reason TEXT,
    error TEXT,
    latency_ms REAL,
    provider TEXT,
    repairs INTEGER DEFAULT 0,
    row_count INTEGER,
    masked_columns TEXT,
    llm_calls INTEGER,
    input_tokens INTEGER,
    output_tokens INTEGER,
    cost_usd REAL,
    step_ms TEXT,
    transient_errors INTEGER
)"""


class AuditLog:
    def __init__(self, path: str):
        self.path = path
        self._lock = threading.Lock()
        with self._connect() as conn:
            conn.execute(_SCHEMA)
            present = {r[1] for r in conn.execute("PRAGMA table_info(audit_log)")}
            for name, sql_type in _ADDED_COLUMNS.items():
                if name not in present:
                    conn.execute(f"ALTER TABLE audit_log ADD COLUMN {name} {sql_type}")

    def _connect(self):
        return sqlite3.connect(self.path, timeout=10)

    def write(self, record: Dict[str, Any]) -> int:
        row = {c: record.get(c) for c in COLUMNS}
        row["ts"] = row["ts"] or datetime.now(timezone.utc).isoformat(timespec="milliseconds")
        if isinstance(row["masked_columns"], (list, tuple)):
            row["masked_columns"] = ",".join(row["masked_columns"])
        if isinstance(row["step_ms"], dict):
            row["step_ms"] = json.dumps(row["step_ms"])
        with self._lock, self._connect() as conn:
            cur = conn.execute(f"INSERT INTO audit_log ({', '.join(COLUMNS)}) VALUES "
                               f"({', '.join('?' for _ in COLUMNS)})", [row[c] for c in COLUMNS])
            return int(cur.lastrowid)

    def recent(self, limit: int = 100, username: Optional[str] = None) -> List[Dict[str, Any]]:
        sql = f"SELECT id, {', '.join(COLUMNS)} FROM audit_log"
        params: List[Any] = []
        if username:
            sql += " WHERE username = ?"
            params.append(username)
        sql += " ORDER BY id DESC LIMIT ?"
        params.append(int(limit))
        with self._connect() as conn:
            conn.row_factory = sqlite3.Row
            records = [dict(r) for r in conn.execute(sql, params).fetchall()]
        for r in records:
            if r.get("step_ms"):
                try:
                    r["step_ms"] = json.loads(r["step_ms"])
                except ValueError:
                    pass
        return records


_log: Optional[AuditLog] = None
_log_lock = threading.Lock()


def get_audit_log() -> AuditLog:
    global _log
    with _log_lock:
        if _log is None:
            from app.core.config import settings

            _log = AuditLog(settings.AUDIT_DB_PATH)
        return _log


def set_audit_log(log: Optional[AuditLog]) -> None:
    global _log
    with _log_lock:
        _log = log
