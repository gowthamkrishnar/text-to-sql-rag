import time
import logging
from contextlib import contextmanager
from typing import Dict, Any, List
from decimal import Decimal
import datetime
from sqlalchemy import text
from app.core.config import settings
from app.db.session import reader_engine
from app.services.sql_validator import sanitize_and_validate_sql, SQLValidationError
from app.services import query_cost

logger = logging.getLogger(__name__)

class SQLExecutorService:
    def execute_query(self, raw_sql: str, confirm_expensive: bool = False) -> Dict[str, Any]:
        """
        Validates and executes a SQL query on PostgreSQL, returning structured
        results, timing metrics, the planner's cost estimate, and automatic chart visualization suggestions.
        A query the planner expects to be very large is not run unless confirm_expensive is True.
        """
        start_time = time.perf_counter()

        # Step 1: Validate SQL for safety
        try:
            validated_sql = sanitize_and_validate_sql(raw_sql)
        except SQLValidationError as ve:
            return {
                "success": False,
                "blocked": True,
                "sql_query": raw_sql,
                "columns": [],
                "rows": [],
                "row_count": 0,
                "execution_time_ms": 0,
                "visualization": None,
                "error": f"Security Guardrail Violation: {str(ve)}",
                "violation_type": "SQL_VALIDATION_ERROR"
            }
        
        max_rows = settings.QUERY_MAX_ROWS
        timeout_ms = settings.QUERY_TIMEOUT_MS

        try:
            # Closing the connection rolls the transaction back, which also clears the SET LOCAL.
            with reader_engine.connect() as connection, self._limits(connection, timeout_ms):
                # The planner's estimate costs a millisecond and does not run the query
                plan = self._estimate(connection, validated_sql)
                limit = settings.QUERY_MAX_ESTIMATED_ROWS
                if (plan and settings.QUERY_COST_CHECK and not confirm_expensive
                        and plan.get("largest_step_rows", 0) > limit):
                    return {
                        "success": False,
                        "blocked": False,
                        "needs_confirmation": True,
                        "sql_query": validated_sql,
                        "columns": [],
                        "rows": [],
                        "row_count": 0,
                        "execution_time_ms": round((time.perf_counter() - start_time) * 1000, 2),
                        "visualization": None,
                        "plan": plan,
                        "error": query_cost.describe_for_user(plan, limit),
                    }

                # stream_results: a server-side cursor, so rows beyond the cap are never loaded
                result = connection.execute(
                    text(validated_sql), execution_options={"stream_results": True}
                )

                # Fetch metadata
                columns = list(result.keys())
                # One extra row tells us whether the result was cut
                raw_rows = result.fetchmany(max_rows + 1)
                truncated = len(raw_rows) > max_rows
                raw_rows = raw_rows[:max_rows]
                result.close()

                elapsed_ms = round((time.perf_counter() - start_time) * 1000, 2)
                
                # Format rows as dicts for JSON API response
                rows = []
                for row in raw_rows:
                    row_dict = {}
                    for idx, col_name in enumerate(columns):
                        val = row[idx]
                        # Format Decimal/numbers/dates safely for JSON serialization
                        if isinstance(val, (datetime.date, datetime.datetime, datetime.time)):
                            val = val.isoformat()
                        elif isinstance(val, Decimal):
                            val = float(val)
                        elif isinstance(val, float):
                            val = float(val)
                        row_dict[col_name] = val
                    rows.append(row_dict)

                # Generate chart suggestions based on column types and row data
                chart_recommendation = self._recommend_visualization(columns, rows)

                return {
                    "success": True,
                    "blocked": False,
                    "sql_query": validated_sql,
                    "columns": columns,
                    "rows": rows,
                    "row_count": len(rows),
                    "truncated": truncated,
                    "execution_time_ms": elapsed_ms,
                    "visualization": chart_recommendation,
                    "plan": plan,
                    "error": None
                }

        except Exception as e:
            elapsed_ms = round((time.perf_counter() - start_time) * 1000, 2)
            logger.error(f"Database execution error: {e}")
            if self._is_timeout(e):
                message = (
                    f"Query stopped: it ran longer than {timeout_ms / 1000:g} seconds. "
                    "Try filtering the data or joining fewer tables."
                )
            else:
                message = f"Database Execution Error: {str(e)}"
            return {
                "success": False,
                "blocked": False,
                "sql_query": raw_sql,
                "columns": [],
                "rows": [],
                "row_count": 0,
                "execution_time_ms": elapsed_ms,
                "visualization": None,
                "error": message
            }

    @staticmethod
    def _estimate(connection, sql: str):
        """Planner estimate, or None (SQLite, or EXPLAIN failed: then the query simply runs as before)."""
        if connection.dialect.name != "postgresql":
            return None
        # A savepoint: if EXPLAIN fails (usually the query itself is wrong, which the real run then reports),
        # only the EXPLAIN is undone and the read-only transaction and its time limit stay in place.
        savepoint = connection.begin_nested()
        try:
            plan = query_cost.explain(connection, sql)
            savepoint.commit()
            return plan
        except Exception as exc:
            savepoint.rollback()
            logger.debug("EXPLAIN failed, running without a cost estimate: %s", exc)
            return None

    @contextmanager
    def _limits(self, connection, timeout_ms: int):
        """Applies the time limit (and, on PostgreSQL, a read-only transaction) to one query."""
        if connection.dialect.name == "postgresql":
            # Must come before any query in the transaction
            connection.execute(text("SET TRANSACTION READ ONLY"))
            connection.execute(text(f"SET LOCAL statement_timeout = {int(timeout_ms)}"))
            yield
        elif connection.dialect.name == "sqlite":
            raw = connection.connection.dbapi_connection
            deadline = time.monotonic() + timeout_ms / 1000
            # A non-zero return from the handler interrupts the running query
            raw.set_progress_handler(lambda: int(time.monotonic() > deadline), 1000)
            try:
                yield
            finally:
                raw.set_progress_handler(None, 0)
        else:
            yield

    @staticmethod
    def _is_timeout(error: Exception) -> bool:
        original = getattr(error, "orig", None)
        # 57014 = PostgreSQL query_canceled; "interrupted" = SQLite progress handler
        return getattr(original, "pgcode", None) == "57014" or str(original) == "interrupted"

    def _recommend_visualization(self, columns: List[str], rows: List[Dict[str, Any]]) -> Dict[str, Any]:
        """
        Analyzes returned query columns to detect numerical vs categorical fields
        and recommend ideal Recharts configurations (Bar, Pie, Line, Area).
        """
        if not rows or not columns:
            return {"recommended_chart": "table", "x_axis": None, "y_axis": []}

        numeric_cols = []
        string_cols = []

        sample_row = rows[0]
        for col in columns:
            val = sample_row.get(col)
            if isinstance(val, (int, float, Decimal)):
                numeric_cols.append(col)
            elif isinstance(val, str):
                string_cols.append(col)

        # Default fallback
        x_axis = string_cols[0] if string_cols else columns[0]
        y_axis = numeric_cols if numeric_cols else []

        recommended_type = "bar"
        if len(numeric_cols) == 1 and len(rows) <= 7:
            recommended_type = "pie"
        elif "date" in x_axis.lower() or "year" in x_axis.lower() or "month" in x_axis.lower():
            recommended_type = "line"
        elif len(numeric_cols) > 0:
            recommended_type = "bar"
        else:
            recommended_type = "table"

        return {
            "recommended_chart": recommended_type,
            "x_axis": x_axis,
            "y_axis": y_axis,
            "numeric_columns": numeric_cols,
            "string_columns": string_cols
        }

executor_service = SQLExecutorService()
