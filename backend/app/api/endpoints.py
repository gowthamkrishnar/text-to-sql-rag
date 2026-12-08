from fastapi import APIRouter, HTTPException, Depends, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from typing import List, Dict, Any, Optional
from datetime import datetime
import logging
import re

from app.services.ai_service import ai_service
from app.services.executor_service import executor_service
from app.services.export_service import export_service
from app.services.benchmark_service import benchmark_service
from app.services.rag_eval_service import rag_eval_service
from app.services.confidence import assess_confidence
from app.services.sql_validator import sanitize_and_validate_sql, SQLValidationError
from app.db.session import inspect_db_schema, engine
from app.core.config import settings
from sqlalchemy import text

logger = logging.getLogger(__name__)
router = APIRouter()


# ---------------------------------------------------------------------------
# Helper: Persistent history via PostgreSQL query_history table
# ---------------------------------------------------------------------------

def _db_insert_history(prompt: str, sql_query: str, row_count: int, execution_time_ms: float,
                       status: str) -> Optional[int]:
    """Inserts a history entry into the query_history table and returns its id. Silently ignores errors."""
    try:
        with engine.connect() as conn:
            result = conn.execute(
                text(
                    "INSERT INTO query_history (prompt, sql_query, row_count, execution_time_ms, status) "
                    "VALUES (:prompt, :sql_query, :row_count, :execution_time_ms, :status) RETURNING id"
                ),
                {
                    "prompt": prompt,
                    "sql_query": sql_query,
                    "row_count": row_count,
                    "execution_time_ms": execution_time_ms,
                    "status": status,
                }
            )
            new_id = result.scalar()
            conn.commit()
            return int(new_id) if new_id is not None else None
    except Exception as e:
        logger.warning(f"Could not persist query history to DB: {e}")
        return None


FEEDBACK_TABLE_SQL = {
    "postgresql": (
        "CREATE TABLE IF NOT EXISTS query_feedback ("
        "id SERIAL PRIMARY KEY, history_id INT, prompt TEXT NOT NULL, sql_query TEXT NOT NULL, "
        "rating SMALLINT NOT NULL, comment TEXT, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)"
    ),
    "default": (
        "CREATE TABLE IF NOT EXISTS query_feedback ("
        "id INTEGER PRIMARY KEY AUTOINCREMENT, history_id INTEGER, prompt TEXT NOT NULL, sql_query TEXT NOT NULL, "
        "rating INTEGER NOT NULL, comment TEXT, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)"
    ),
}


def _ensure_feedback_table(conn) -> None:
    """Creates query_feedback on databases made before it existed (new ones get it from init.sql)."""
    dialect = conn.engine.dialect.name
    conn.execute(text(FEEDBACK_TABLE_SQL.get(dialect, FEEDBACK_TABLE_SQL["default"])))
    role = settings.POSTGRES_READER_USER
    if dialect == "postgresql" and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", role or ""):
        # The read-only query role must not see feedback, like query_history (skipped if the role is missing)
        if conn.execute(text("SELECT 1 FROM pg_roles WHERE rolname = :role"), {"role": role}).first():
            conn.execute(text(f'REVOKE SELECT ON query_feedback FROM "{role}"'))


def _db_insert_feedback(history_id: Optional[int], prompt: str, sql_query: str, rating: int,
                        comment: Optional[str]) -> int:
    with engine.connect() as conn:
        _ensure_feedback_table(conn)
        result = conn.execute(
            text(
                "INSERT INTO query_feedback (history_id, prompt, sql_query, rating, comment) "
                "VALUES (:history_id, :prompt, :sql_query, :rating, :comment) RETURNING id"
            ),
            {"history_id": history_id, "prompt": prompt, "sql_query": sql_query, "rating": rating, "comment": comment},
        )
        new_id = result.scalar()
        conn.commit()
        return int(new_id)


def _db_fetch_history() -> List[Dict[str, Any]]:
    """Reads the 50 most recent history entries from the query_history table."""
    try:
        with engine.connect() as conn:
            result = conn.execute(
                text(
                    "SELECT id, prompt, sql_query, row_count, execution_time_ms, status, created_at "
                    "FROM query_history ORDER BY created_at DESC LIMIT 50"
                )
            )
            rows = result.fetchall()
            return [
                {
                    "id": str(row[0]),
                    "prompt": row[1],
                    "sql_query": row[2],
                    "row_count": row[3],
                    "execution_time_ms": row[4],
                    "status": row[5],
                    "timestamp": row[6].isoformat() if hasattr(row[6], "isoformat") else str(row[6]),
                }
                for row in rows
            ]
    except Exception as e:
        logger.warning(f"Could not read query history from DB: {e}")
        return []


# ---------------------------------------------------------------------------
# Request / Response Schemas
# ---------------------------------------------------------------------------

class RagOptions(BaseModel):
    """
    Optional per-request RAG switches (leave unset to use the server defaults).
    Mainly used by the benchmark scripts to compare configurations.
    """
    use_schema_rag: Optional[bool] = None    # True = always retrieve tables, False = send the full schema
    use_example_rag: Optional[bool] = None   # True = retrieve few-shot examples, False = built-in examples
    static_examples: Optional[bool] = None   # force the hand-written prompt block on/off
    rag_holdout: Optional[bool] = None       # exclude identical questions from retrieved examples (fair evaluation)
    sql_repair: Optional[bool] = None        # retry once with the database error if the SQL fails (default: SQL_REPAIR_ENABLED)

    def rag_dict(self) -> Dict[str, Any]:
        return {k: v for k, v in self.model_dump().items() if v is not None and k != "sql_repair"}


class GenerateSQLRequest(RagOptions):
    prompt: str = Field(..., example="Show all students with CGPA greater than 8.")

class ExecuteQueryRequest(BaseModel):
    sql_query: str = Field(..., example="SELECT * FROM students WHERE cgpa > 8;")
    confirm_expensive: bool = False  # run even if the planner expects a very large query

class ProcessQueryRequest(RagOptions):
    prompt: str = Field(..., example="List top 5 products by revenue.")

class FeedbackRequest(BaseModel):
    history_id: Optional[int] = None
    prompt: str
    sql_query: str
    rating: int = Field(..., description="1 = thumbs up, -1 = thumbs down")
    comment: Optional[str] = Field(None, max_length=1000)

class ExportRequest(BaseModel):
    columns: List[str]
    rows: List[Dict[str, Any]]
    sql_query: Optional[str] = ""
    format: str = Field(..., example="csv")  # csv, excel, pdf


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

@router.get("/health")
def health_check():
    """Health check endpoint confirming DB connection and system state."""
    db_connected = False
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1;"))
            db_connected = True
    except Exception:
        db_connected = False

    return {
        "status": "online",
        "database_connected": db_connected,
        "ai_model": ai_service.model_name,
        "timestamp": datetime.now().isoformat()
    }


@router.get("/schema")
def get_database_schema():
    """Fetches full database schema for UI inspection and model prompting."""
    schema_info = inspect_db_schema()
    return {"tables": schema_info}


@router.post("/generate-sql")
def generate_sql(request: GenerateSQLRequest):
    """Converts natural language input into valid SQL or returns security violation."""
    try:
        result = ai_service.generate_sql(request.prompt, request.rag_dict())
        result.pop("_prompt", None)
        return result
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/execute-query")
def execute_query(request: ExecuteQueryRequest):
    """Validates and executes a SQL query on PostgreSQL."""
    result = executor_service.execute_query(request.sql_query, confirm_expensive=request.confirm_expensive)
    return result


@router.post("/query")
def process_full_query(request: ProcessQueryRequest):
    """
    Combined workflow endpoint:
    Natural Language -> AI SQL Generation & Safety Interception -> Postgres Execution -> History Log
    """
    try:
        # 1. AI SQL Generation & Security Inspection
        ai_res = ai_service.generate_sql(request.prompt, request.rag_dict())
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

    llm_prompt = ai_res.pop("_prompt", None)

    # 2. Check if the query requested a destructive / prohibited operation
    if ai_res.get("blocked"):
        _db_insert_history(
            prompt=request.prompt,
            sql_query=ai_res.get("blocked_sql") or "[RESTRICTED OPERATION BLOCKED]",
            row_count=0,
            execution_time_ms=0,
            status="blocked",
        )

        return {
            "prompt": request.prompt,
            "is_safe": False,
            "blocked": True,
            "violation_type": ai_res.get("violation_type"),
            "blocked_operation": ai_res.get("blocked_operation"),
            "blocked_sql": ai_res.get("blocked_sql"),
            "generated_sql": ai_res.get("suggested_safe_sql") or "",
            "suggested_safe_sql": ai_res.get("suggested_safe_sql"),
            "explanation": ai_res.get("explanation"),
            "security_message": ai_res.get("security_message"),
            "rag": ai_res.get("rag"),
            "execution": {
                "success": False,
                "blocked": True,
                "sql_query": ai_res.get("blocked_sql") or "",
                "columns": [],
                "rows": [],
                "row_count": 0,
                "execution_time_ms": 0,
                "visualization": None,
                "error": ai_res.get("security_message")
            }
        }

    # 3. Safe query execution
    generated_sql = ai_res["generated_sql"]
    explanation = ai_res["explanation"]

    exec_result = executor_service.execute_query(generated_sql)
    repair = _repair_failed_sql(request, llm_prompt, generated_sql, exec_result)
    if repair["repaired"]:
        generated_sql, exec_result = repair["sql"], repair["execution"]
        explanation = f"{explanation}\n\n(The first query failed and was corrected automatically.)"

    is_exec_blocked = exec_result.get("blocked", False)

    # 4. Persist to DB history
    history_id = _db_insert_history(
        prompt=request.prompt,
        sql_query=exec_result.get("sql_query", generated_sql),
        row_count=exec_result.get("row_count", 0),
        execution_time_ms=exec_result.get("execution_time_ms", 0),
        status="blocked" if is_exec_blocked else (
            "success" if exec_result.get("success") else "held" if exec_result.get("needs_confirmation") else "error"
        ),
    )

    return {
        "prompt": request.prompt,
        "is_safe": not is_exec_blocked,
        "blocked": is_exec_blocked,
        "violation_type": exec_result.get("violation_type"),
        "blocked_operation": None,
        "blocked_sql": None,
        "generated_sql": generated_sql,
        "suggested_safe_sql": None,
        "explanation": explanation,
        "security_message": exec_result.get("error") if is_exec_blocked else None,
        "rag": ai_res.get("rag"),
        "repair": {k: v for k, v in repair.items() if k not in ("sql", "execution")},
        "confidence": None if is_exec_blocked else assess_confidence(ai_res.get("rag"), repair["repaired"]),
        "history_id": history_id,
        "execution": exec_result
    }


def _repair_failed_sql(request: ProcessQueryRequest, llm_prompt: Optional[str], sql: str,
                       exec_result: Dict[str, Any]) -> Dict[str, Any]:
    """
    If the SQL failed in the database (not blocked by the validator), give the model the error and run
    its corrected query, up to SQL_REPAIR_MAX_RETRIES times. Any problem keeps the original result.
    """
    info: Dict[str, Any] = {"attempted": False, "repaired": False, "attempts": 0,
                            "original_sql": None, "original_error": None}
    enabled = settings.SQL_REPAIR_ENABLED if request.sql_repair is None else request.sql_repair
    # A query held for being too large did not fail: there is nothing for the model to fix
    if (not enabled or not llm_prompt or exec_result.get("success") or exec_result.get("blocked")
            or exec_result.get("needs_confirmation")):
        return info

    info.update(attempted=True, original_sql=sql, original_error=exec_result.get("error"))
    failed_sql, error = sql, exec_result.get("error") or ""
    for _ in range(max(0, settings.SQL_REPAIR_MAX_RETRIES)):
        info["attempts"] += 1
        try:
            new_sql = ai_service.repair_sql(llm_prompt, failed_sql, error)
        except Exception as exc:
            logger.warning("SQL repair failed: %s", exc)
            new_sql = None
        if not new_sql or new_sql.strip() == failed_sql.strip():
            break
        new_result = executor_service.execute_query(new_sql)
        if new_result.get("success"):
            info.update(repaired=True, sql=new_sql, execution=new_result)
            break
        if new_result.get("blocked"):
            break
        failed_sql, error = new_sql, new_result.get("error") or ""
    return info


@router.post("/feedback")
def submit_feedback(request: FeedbackRequest):
    """Stores a thumbs up (1) or thumbs down (-1) for a generated query."""
    if request.rating not in (1, -1):
        raise HTTPException(status_code=400, detail="rating must be 1 (thumbs up) or -1 (thumbs down)")
    try:
        feedback_id = _db_insert_feedback(request.history_id, request.prompt, request.sql_query,
                                          request.rating, request.comment)
    except Exception as e:
        logger.warning(f"Could not store feedback: {e}")
        raise HTTPException(status_code=503, detail="Feedback could not be saved; the database is not reachable.")
    return {"saved": True, "id": feedback_id}


@router.get("/history")
def get_query_history():
    """Returns past query history from the persistent database."""
    return {"history": _db_fetch_history()}


@router.post("/export")
def export_data(request: ExportRequest):
    """Exports query results to CSV, Excel, or PDF."""
    fmt = request.format.lower()

    if fmt == "csv":
        file_stream = export_service.export_to_csv(request.columns, request.rows)
        return StreamingResponse(
            file_stream,
            media_type="text/csv",
            headers={"Content-Disposition": "attachment; filename=query_results.csv"}
        )
    elif fmt in ["excel", "xlsx"]:
        file_stream = export_service.export_to_excel(request.columns, request.rows)
        return StreamingResponse(
            file_stream,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": "attachment; filename=query_results.xlsx"}
        )
    elif fmt == "pdf":
        file_stream = export_service.export_to_pdf(request.columns, request.rows, request.sql_query or "")
        return StreamingResponse(
            file_stream,
            media_type="application/pdf",
            headers={"Content-Disposition": "attachment; filename=query_results.pdf"}
        )
    else:
        raise HTTPException(status_code=400, detail="Invalid export format. Must be 'csv', 'excel', or 'pdf'.")


# ---------------------------------------------------------------------------
# Benchmark Endpoints
# ---------------------------------------------------------------------------

class BenchmarkRunRequest(BaseModel):
    domain: Optional[str] = None
    difficulty: Optional[str] = None
    rag: Optional[bool] = None   # True/None = RAG on (identical questions held out), False = pre-RAG prompt


@router.get("/benchmarks")
def get_benchmarks():
    """Returns the latest benchmark evaluation metrics and case results."""
    return benchmark_service.get_latest_results()


@router.get("/benchmarks/status")
def get_benchmark_status():
    """Returns the real-time execution progress of any running benchmark."""
    return benchmark_service.get_status()


@router.post("/benchmarks/run")
def run_benchmark(request: Optional[BenchmarkRunRequest] = None):
    """Triggers an asynchronous benchmark run across Spider test cases."""
    req_domain = request.domain if request else None
    req_diff = request.difficulty if request else None
    req_rag = request.rag if request else None
    return benchmark_service.trigger_run(domain=req_domain, difficulty=req_diff, rag=req_rag)



# ---------------------------------------------------------------------------
# RAG visibility endpoints (dashboard)
# ---------------------------------------------------------------------------

class HistoryEvalRequest(BaseModel):
    limit: Optional[int] = 200
    workers: Optional[int] = 4


@router.get("/rag/status")
def rag_status():
    """Current retrieval configuration and index size, for the dashboard. Never fails the page."""
    import os
    info: Dict[str, Any] = {"available": False}
    try:
        from app.services.rag_service import get_runtime
        rt = get_runtime()
        cfg = rt.cfg
        info.update({
            "available": True,
            "examples_enabled": cfg.examples_enabled,
            "example_sources": sorted(cfg.example_sources) if cfg.example_sources else ["all"],
            "examples_top_k": cfg.examples_top_k,
            "schema_enabled": cfg.schema_enabled,
            "schema_min_tables": cfg.schema_min_tables,
            "schema_top_k": cfg.schema_top_k,
            "vector_store": cfg.backend,
            "embedding_model": getattr(settings, "GEMINI_EMBEDDING_MODEL", ""),
            "schema_descriptions": bool(getattr(settings, "SCHEMA_DESCRIPTIONS", True)),
            "schema_value_hints": bool(getattr(settings, "SCHEMA_VALUE_HINTS", True)),
            "total_tables": len(inspect_db_schema()),
        })
        try:
            ids = rt.example_index().store.ids()
            info["index_total"] = len(ids)
            info["index_project"] = sum(1 for i in ids if str(i).startswith("project-"))
            info["index_spider"] = sum(1 for i in ids if str(i).startswith("spider-"))
        except Exception as exc:
            info["index_error"] = f"{type(exc).__name__}: {str(exc)[:120]}"
    except Exception as exc:
        info["error"] = f"{type(exc).__name__}: {str(exc)[:160]}"
    return info


@router.get("/rag/ablation")
def rag_ablation():
    """Latest ablation summary (benchmarks/rag_ablation_*.json) plus the dashboard's own RAG on/off runs."""
    import glob, json, os
    out: Dict[str, Any] = {"ablation": None, "dashboard_runs": {}}
    base = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
    files = sorted(glob.glob(os.path.join(base, "benchmarks", "rag_ablation_*.json")))
    # For every configuration (A..E) keep its most recent valid run with the most questions (n >= 20
    # preferred), so a quick 10-question or failed run never hides a full 30-question result.
    best: Dict[str, Any] = {}
    for path in files:  # oldest -> newest, so newer runs win ties
        try:
            with open(path, "r", encoding="utf-8") as f:
                d = json.load(f)
        except (OSError, ValueError) as exc:
            out["ablation_error"] = str(exc)[:120]
            continue
        for key, row in (d.get("summary") or {}).items():
            n = row.get("n") or 0
            if n == 0 or row.get("errors", 0) >= n or any("INVALID" in x for x in row.get("notes", [])):
                continue
            rank = (n >= 20, d.get("run_timestamp") or "")
            if key not in best or rank >= best[key][0]:
                best[key] = (rank, dict(row, run_timestamp=d.get("run_timestamp")))
    if best:
        summary = {k: best[k][1] for k in sorted(best)}
        out["ablation"] = {"run_timestamp": max(v["run_timestamp"] or "" for v in summary.values()), "summary": summary}
    for mode in ("on", "off"):
        path = os.path.join(base, "app", "data", f"benchmark_rag_{mode}.json")
        try:
            with open(path, "r", encoding="utf-8") as f:
                out["dashboard_runs"][mode] = json.load(f)
        except (OSError, ValueError):
            pass
    return out


@router.get("/rag/history-eval")
def rag_history_eval():
    """Progress of the past-queries evaluation and its latest report (records trimmed)."""
    state = rag_eval_service.get_state()
    latest = state.get("latest")
    if latest:
        latest = {k: v for k, v in latest.items() if k != "records"} | {"records": latest.get("records", [])[:200]}
    return {"status": state["status"], "latest": latest}


@router.post("/rag/history-eval/run")
def rag_history_eval_run(request: Optional[HistoryEvalRequest] = None):
    """Re-runs every past prompt with and without RAG (parallel) in the background."""
    limit = request.limit if request else 200
    workers = request.workers if request and request.workers else 4
    return rag_eval_service.trigger(limit=limit, workers=workers)
