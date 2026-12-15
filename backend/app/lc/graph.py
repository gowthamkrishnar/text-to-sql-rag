"""
The Text-to-SQL pipeline as a LangGraph StateGraph.

    START -> authorize -> retrieve_schema -> generate_sql -> validate_sql -> execute_sql -> mask_output
          -> answer -> audit -> END
    with loops back through repair_sql (max LC_MAX_REPAIRS = 2, for local models LC_MAX_REPAIRS_LOCAL = 4):
          generate_sql --(no usable SQL in the answer)--> repair_sql
          validate_sql --(broken SQL)--> repair_sql -> validate_sql
          execute_sql  --(database error)--> repair_sql -> validate_sql
    and early exits straight to audit for refusals and errors.

Two different kinds of "try again":
  * repair_sql (max LC_MAX_REPAIRS): the SQL was wrong, so the model is asked for a CORRECTED query.
  * RetryPolicy (LC_TRANSIENT_ATTEMPTS): a model/embedding call failed temporarily (rate limit, 5xx, timeout), so
    LangGraph repeats the SAME step after a growing wait. If every attempt fails, an error handler takes over:
    retrieval falls back to all allowed tables; a failed model call ends the request as an error (audited).
Every step's time and every model call's token counts are recorded and written to the audit log.

Why a graph instead of one long function: each step is a small named function (a node) that reads and
updates one shared, typed state; the decisions between steps (edges) are written down explicitly, so the
retry loop and the "never retry a security failure" rule are visible in one place (`_after_validate`,
`_after_execute`), and LangGraph can draw the whole flow (see docs/ARCHITECTURE_AFTER.md).

Security rule: every permission decision below is made by deterministic code in app/security. The LLM only
writes SQL; it is never asked whether something is allowed.
"""
from __future__ import annotations

import logging
import operator
import re
import time
from dataclasses import dataclass, field
from typing import Annotated, Any, Callable, Dict, List, Optional, TypedDict

from langgraph.errors import NodeError
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, RetryPolicy

from app.lc.chain import ClinicalSQLAnswer, SQLAnswer, generate_sql, repair_feedback, schema_for_prompt
from app.lc.retriever import format_examples_for_prompt
from app.lc.retry import is_transient
from app.lc import usage as usage_mod
from app.security.masking import mask_rows
from app.security.permissions import check_query
from app.security.policy import Policy, PolicyError, get_policy
from app.security.row_filters import apply_row_filters
from app.services.sql_validator import SQLValidationError
from app.security.small_cells import CannotGuard, PatientLinks, guard_query, suppress

logger = logging.getLogger(__name__)


class PipelineState(TypedDict, total=False):
    # input
    question: str
    username: str
    role: str
    attributes: Dict[str, str]            # of the signed-in user (provider_id), from config/users.yaml
    holdout: bool
    # authorize
    policy: Optional[Policy]
    # retrieve_schema
    tables: List[str]
    table_scores: List[Any]
    rerank_scores: List[Any]              # [(table, score)] in the reranker's order; empty when it is off
    examples: List[Dict[str, Any]]
    schema_text: str
    retrieval_note: Optional[str]
    # generate_sql / repair_sql
    answer: Optional[Dict[str, Any]]      # SQLAnswer as a dict
    sql: Optional[str]                    # SQL as generated (last attempt)
    generated_sql: Optional[str]          # SQL of the first attempt (for the audit log)
    repairs: int
    repair_history: Annotated[List[Dict[str, Any]], operator.add]
    # validate_sql
    check_kind: Optional[str]             # ok | security | invalid
    mask_positions: List[int]
    output_names: List[str]
    guarded_sql: Optional[str]            # small-cell suppression: the SQL with hidden patient counts added
    guard_columns: List[str]              # names of those hidden columns
    # execute_sql
    executed_sql: Optional[str]           # after row filters
    columns: List[str]
    rows: List[Dict[str, Any]]
    row_count: int
    truncated: bool
    suppressed: bool                      # at least one group smaller than k was hidden
    # mask_output / answer
    masked_columns: List[str]
    summary: str
    # outcome
    decision: str                         # allowed | refused | error
    refusal_reason: Optional[str]
    error: Optional[str]
    error_kind: Optional[str]             # security | unanswerable | invalid | unreadable | execution | provider | held
    latency_ms: float
    started: float
    audit_id: Optional[int]
    trace: Annotated[List[str], operator.add]
    # cost and speed (app/lc/usage.py)
    llm_usage: Annotated[List[Dict[str, Any]], operator.add]   # one record per model call
    timings: Annotated[List[Dict[str, Any]], operator.add]     # {"step", "ms"} per step run
    usage: Dict[str, Any]                                       # totals + cost, set by audit
    step_ms: Dict[str, float]                                   # ms per step, set by audit
    transient_errors: int                                       # temporary failures LangGraph retried, set by audit


@dataclass
class GraphDeps:
    """Everything the nodes need from outside. Tests replace these with fakes (no network, no database)."""
    provider: str
    schema: Dict[str, Dict[str, Any]]
    execute: Callable[[str], Dict[str, Any]]                 # runs validated SQL read-only, returns executor dict
    structured_llm: Optional[Any] = None                     # Runnable returning SQLAnswer; built lazily if None
    retriever: Optional[Any] = None                          # LangChainRetriever; built lazily if None
    audit: Optional[Any] = None                              # AuditLog; None = do not write
    get_policy: Callable[[str], Optional[Policy]] = get_policy
    max_repairs: int = 2
    write_dialect: str = "postgres"                          # dialect for row-filter rewriting
    table_k: int = 4
    example_k: int = 4
    max_tables: int = 6
    tables_from_examples: int = 0                            # also use the tables of the n most similar examples
    answer_with_llm: bool = False
    retry_attempts: int = 3                                  # RetryPolicy attempts for temporary failures
    retry_backoff_s: float = 2.0                             # first wait; doubles each retry (tests use ~0)
    # Clinical mode (app/clinical/service.py). None / defaults = the original university demo database.
    dataset: Optional[Any] = None                            # app.clinical.datasets.Dataset
    read_dialect: str = "postgres"                           # dialect the model is asked to write
    db_schema: str = "public"                                # schema name a query may write in front of a table
    _lazy: Dict[str, Any] = field(default_factory=dict)

    @property
    def dialect_label(self) -> str:
        return "SQLite" if self.read_dialect == "sqlite" else "PostgreSQL"

    def llm(self):
        if self.structured_llm is None:
            from app.lc.models import structured_llm

            self.structured_llm = structured_llm(ClinicalSQLAnswer if self.dataset else SQLAnswer, self.provider)
        return self.structured_llm

    def get_retriever(self):
        if self.retriever is None:
            from app.lc.retriever import get_retriever

            self.retriever = get_retriever(self.provider, self.schema)
        return self.retriever


def build_graph(deps: GraphDeps):
    """Compile the graph. Nodes are closures over `deps`; each returns only the state keys it changes."""

    # ---------------------------------------------------------------- nodes
    def authorize(state: PipelineState) -> Dict[str, Any]:
        # The role comes from the API key (app/security/auth.py), never from the question text.
        policy = deps.get_policy(state.get("role") or "")
        if policy is None:
            return {"policy": None, "decision": "refused", "error_kind": "security", "trace": ["authorize"],
                    "refusal_reason": f"Role '{state.get('role')}' has no access to the "
                                      f"{deps.dataset.name} data. Access denied." if deps.dataset else
                                      f"Unknown role '{state.get('role')}'. Access denied."}
        try:
            policy = policy.bind(state.get("attributes"))     # e.g. the clinician's own provider_id
        except PolicyError as exc:
            return {"policy": None, "decision": "refused", "error_kind": "security", "trace": ["authorize"],
                    "refusal_reason": f"Access denied: {exc}."}
        return {"policy": policy, "repairs": 0, "trace": ["authorize"]}

    def _allowed(state: PipelineState):
        policy: Policy = state["policy"]
        return None if policy.tables is None else policy.allowed_tables(deps.schema)

    def _retrieval_result(state: PipelineState, tables, scores, examples, note, reranked=()) -> Dict[str, Any]:
        policy: Policy = state["policy"]
        allowed = _allowed(state)
        if not tables:
            tables = sorted(allowed if allowed is not None else deps.schema)
        # Denied columns are cut from the schema text: the model never learns they exist
        schema_text = schema_for_prompt(deps.schema, tables, dict(policy.denied_columns))
        return {"tables": tables, "table_scores": scores, "rerank_scores": list(reranked), "examples": examples, "schema_text": schema_text,
                "retrieval_note": note, "trace": ["retrieve_schema"]}

    def _fallback_retrieval(state: PipelineState, exc: BaseException) -> Dict[str, Any]:
        # embeddings down / quota: answer with every allowed table, no examples
        logger.warning("Retrieval failed, using all allowed tables: %s", exc)
        allowed = _allowed(state)
        return _retrieval_result(state, sorted(allowed if allowed is not None else deps.schema), [], [],
                                 f"retrieval fallback: {type(exc).__name__}: {str(exc)[:120]}")

    def retrieve_schema(state: PipelineState, config) -> Dict[str, Any]:
        allowed = _allowed(state)
        try:
            # RBAC layer 1: Chroma metadata filter, so forbidden tables/examples are never retrieved
            res = deps.get_retriever().retrieve(state["question"], allowed=allowed, table_k=deps.table_k,
                                                example_k=deps.example_k, max_tables=deps.max_tables,
                                                holdout=bool(state.get("holdout")),
                                                **({"tables_from_examples": deps.tables_from_examples}
                                                   if deps.tables_from_examples else {}))
        except Exception as exc:
            if is_transient(exc):
                _count_transient(config)
                raise  # LangGraph's RetryPolicy runs this step again; after the last attempt -> _retrieval_failed
            return _fallback_retrieval(state, exc)
        return _retrieval_result(state, res.tables, res.table_scores, res.examples, None,
                                 getattr(res, "rerank_scores", ()))

    def _retrieval_failed(state: PipelineState, error: NodeError) -> Command:
        # every attempt failed temporarily: continue without retrieval rather than fail the question
        return Command(update=_fallback_retrieval(state, error.error), goto="generate_sql")

    def _call_model(state: PipelineState, feedback: str = "", step: str = "generate_sql",
                    usage_out: Optional[List[Dict[str, Any]]] = None) -> SQLAnswer:
        policy: Policy = state["policy"]
        extra = ""
        if policy.aggregate_only:
            # Only to help the model write an acceptable query; validate_sql enforces it regardless.
            extra = ("\n5. Answer with aggregates only (COUNT, SUM, AVG, MIN, MAX, optionally with GROUP BY); "
                     "never list individual rows.")
            if deps.dataset and not policy.min_group_size:
                extra = extra.replace("\n5.", "\n6.")
        if deps.dataset and policy.row_filters:
            # Help, not security: the filter itself is added to the SQL after validation (apply_row_filters)
            extra += ("\n6. The database already shows only the signed-in clinician's own patients. 'My patients' or 'my care "
                      "team' therefore means every patient you can see: do not filter by provider and do not decline for "
                      "that reason.")
        if policy.min_group_size:
            extra = (f"\n6. Return only COUNT, SUM or AVG over groups of patients (no MIN, MAX, lists or single patients); "
                     f"groups under {policy.min_group_size} patients are hidden. For a percentage use 100.0 * "
                     "COUNT(DISTINCT CASE WHEN condition THEN patient_key END) / COUNT(DISTINCT patient_key), not a "
                     "sub-query. Always join patient tables on the patient column. birthdate shows only the year.")
        return generate_sql(deps.llm(), state["question"], state["schema_text"],
                            format_examples_for_prompt(state.get("examples") or []),
                            feedback=feedback, extra_rules=extra, dialect=deps.dialect_label, validate=False,
                            usage_out=usage_out, step=step, notes=deps.dataset.notes if deps.dataset else None)

    def _abstain(ans: Any) -> Dict[str, Any]:
        return {"answer": ans.model_dump(), "sql": None, "decision": "refused", "error_kind": "unanswerable",
                "refusal_reason": ("The tables you may use cannot answer this question. " + ans.reasoning.strip()).strip()}

    def _unreadable(exc: Exception) -> Dict[str, Any]:
        # no SQL in the answer, or not in the agreed format: a reason to ask again, like broken SQL
        return {"sql": None, "error_kind": "unreadable", "error": str(exc)[:300]}

    def generate(state: PipelineState, config) -> Dict[str, Any]:
        used: List[Dict[str, Any]] = []
        try:
            ans = _call_model(state, usage_out=used)
        except SQLValidationError as exc:
            return {**_unreadable(exc), "generated_sql": None, "trace": ["generate_sql"], "llm_usage": used}
        except Exception as exc:
            if is_transient(exc):
                _count_transient(config)
                raise  # retried by RetryPolicy; after the last attempt -> _model_failed
            return {"decision": "error", "error_kind": "provider", "trace": ["generate_sql"], "llm_usage": used,
                    "error": f"Model call failed: {type(exc).__name__}: {str(exc)[:200]}"}
        if not getattr(ans, "answerable", True):
            return {**_abstain(ans), "generated_sql": None, "trace": ["generate_sql"], "llm_usage": used}
        return {"answer": ans.model_dump(), "sql": ans.sql, "generated_sql": ans.sql, "trace": ["generate_sql"],
                "llm_usage": used}

    def _model_failed(state: PipelineState, error: NodeError) -> Command:
        # all attempts of a model call failed temporarily (rate limit / outage): end as an audited error
        exc = error.error
        return Command(update={"decision": "error", "error_kind": "provider", "trace": [error.node],
                               "error": f"Model call failed after {deps.retry_attempts} attempts: "
                                        f"{type(exc).__name__}: {str(exc)[:200]}"},
                       goto="audit")

    def validate(state: PipelineState) -> Dict[str, Any]:
        # RBAC layer 2 + the old read-only guardrail, on the parsed SQL (sqlglot), deterministic
        policy: Policy = state["policy"]
        result = check_query(state.get("sql") or "", policy, deps.schema, deps.read_dialect, deps.db_schema)
        update: Dict[str, Any] = {"check_kind": result.kind, "trace": ["validate_sql"], "guarded_sql": None,
                                  "guard_columns": []}
        if result.kind == "ok" and policy.min_group_size:
            # Small-cell suppression: add hidden patient counts, or refuse if they cannot be worked out (fail closed)
            try:
                if deps.dataset is None:
                    raise CannotGuard("this database has no patient definition")
                guard = guard_query(state["sql"], deps.schema,
                                    PatientLinks(deps.dataset.patient_keys, deps.dataset.same_patient), deps.read_dialect)
                update.update(guarded_sql=guard.sql, guard_columns=guard.hidden)
            except CannotGuard as exc:
                update.update(check_kind="security", decision="refused", error_kind="security",
                              refusal_reason=f"Group size could not be verified (at least {policy.min_group_size} patients "
                                             f"per row are required for role '{policy.role}'): {exc}.")
                return update
        if result.kind == "ok":
            update.update(mask_positions=result.mask_positions, output_names=result.output_names, error=None,
                          error_kind=None)
        elif result.kind == "security":
            update.update(decision="refused", error_kind="security", refusal_reason=result.reason)
        else:
            update.update(error_kind="invalid", error=result.reason)
        return update

    def execute(state: PipelineState) -> Dict[str, Any]:
        policy: Policy = state["policy"]
        sql = state.get("guarded_sql") or state["sql"]
        try:
            final_sql = apply_row_filters(sql, policy.row_filters, deps.write_dialect, policy.generalize_columns,
                                          deps.schema, deps.read_dialect)
            if deps.dataset and deps.write_dialect != deps.read_dialect:
                from app.clinical.sqlite_compat import to_sqlite  # offline evaluation copy only

                final_sql = to_sqlite(final_sql, deps.read_dialect)
        except Exception as exc:  # cannot apply a row filter -> do not run the query at all
            return {"decision": "refused", "error_kind": "security", "trace": ["execute_sql"],
                    "refusal_reason": f"Row filter could not be applied: {str(exc)[:150]}"}
        # RBAC layer 3: read-only database login, read-only transaction, timeout, row cap (executor_service)
        res = deps.execute(final_sql)
        update: Dict[str, Any] = {"executed_sql": final_sql, "trace": ["execute_sql"]}
        if res.get("success"):
            columns, rows = list(res.get("columns") or []), list(res.get("rows") or [])
            hidden = False
            if state.get("guard_columns"):     # drop the hidden counts and every row about fewer than k patients
                columns, rows, hidden = suppress(columns, rows, state["guard_columns"], policy.min_group_size)
            update.update(columns=columns, rows=rows, row_count=len(rows) if state.get("guard_columns") else
                          int(res.get("row_count") or 0), truncated=bool(res.get("truncated")), suppressed=hidden,
                          error=None, error_kind=None)
        elif res.get("blocked"):
            update.update(decision="refused", error_kind="security", refusal_reason=res.get("error"))
        elif res.get("needs_confirmation"):
            update.update(decision="error", error_kind="held", error=res.get("error"))
        else:
            error = res.get("error") or "Database error"
            if deps.dataset and not policy.is_unrestricted:
                error = _hide_values(error)    # 'invalid input syntax for type integer: "Smith"' would show a value
            update.update(error_kind="execution", error=error)
        return update

    def repair(state: PipelineState, config) -> Dict[str, Any]:
        attempt = int(state.get("repairs") or 0) + 1
        failed_sql, error = state.get("sql") or "", state.get("error") or ""
        history = [{"attempt": attempt, "failed_sql": failed_sql, "error": error, "kind": state.get("error_kind")}]
        used: List[Dict[str, Any]] = []
        try:
            earlier = [h["failed_sql"] for h in state.get("repair_history") or []]
            ans = _call_model(state, repair_feedback(failed_sql, error, earlier), step="repair_sql", usage_out=used)
        except SQLValidationError as exc:
            return {**_unreadable(exc), "repairs": attempt, "repair_history": history, "trace": ["repair_sql"], "llm_usage": used}
        except Exception as exc:
            if is_transient(exc):
                _count_transient(config)
                raise  # retried by RetryPolicy; after the last attempt -> _model_failed
            return {"repairs": attempt, "repair_history": history, "decision": "error", "error_kind": "provider",
                    "error": f"Model call failed during repair: {type(exc).__name__}: {str(exc)[:200]}",
                    "trace": ["repair_sql"], "llm_usage": used}
        if not getattr(ans, "answerable", True):
            return {**_abstain(ans), "repairs": attempt, "repair_history": history, "trace": ["repair_sql"],
                    "llm_usage": used}
        return {"repairs": attempt, "repair_history": history, "answer": ans.model_dump(), "sql": ans.sql,
                "error_kind": None, "trace": ["repair_sql"], "llm_usage": used}

    def mask(state: PipelineState) -> Dict[str, Any]:
        # RBAC layer 4: hide masked columns before the rows go anywhere (answer, API response)
        policy: Policy = state["policy"]
        columns, rows = state.get("columns") or [], state.get("rows") or []
        positions = state.get("mask_positions") or []
        predicted = state.get("output_names") or []
        # If the database returned a different column count than the checker predicted, positions are
        # unreliable: mask everything for roles that have masked columns (fail closed).
        fail_closed = bool(policy.masked_columns) and len(columns) != len(predicted)
        masked_rows, names = mask_rows(columns, rows, positions, fail_closed=fail_closed)
        return {"rows": masked_rows, "masked_columns": names, "trace": ["mask_output"]}

    def answer(state: PipelineState) -> Dict[str, Any]:
        used: List[Dict[str, Any]] = []
        summary = summarize(state, deps, usage_out=used)
        return {"summary": summary, "decision": "allowed", "trace": ["answer"], "llm_usage": used}

    def audit(state: PipelineState, config) -> Dict[str, Any]:
        latency = round((time.perf_counter() - state.get("started", time.perf_counter())) * 1000, 1)
        decision = state.get("decision") or ("allowed" if state.get("summary") else "error")
        if decision != "refused" and state.get("error_kind") in ("invalid", "execution", "unreadable") and not state.get("summary"):
            decision = "error"
        record = {
            "username": state.get("username"), "role": state.get("role"), "question": state.get("question"),
            "generated_sql": state.get("generated_sql"), "executed_sql": state.get("executed_sql"),
            "decision": decision, "refusal_reason": state.get("refusal_reason"),
            "error": state.get("error") if decision == "error" else None, "latency_ms": latency,
            "provider": deps.provider, "repairs": int(state.get("repairs") or 0),
            "row_count": state.get("row_count"), "masked_columns": state.get("masked_columns") or [],
        }
        usage = usage_mod.summarise(deps.provider, list(state.get("llm_usage") or []))
        step_ms = usage_mod.step_times(state.get("timings") or [])
        transient = int(_run_stats(config).get("transient_errors", 0))
        record.update(input_tokens=usage["input_tokens"], output_tokens=usage["output_tokens"],
                      llm_calls=usage["llm_calls"], cost_usd=usage["cost_usd"], step_ms=step_ms,
                      transient_errors=transient)
        audit_id = None
        if deps.audit is not None:
            try:
                audit_id = deps.audit.write(record)
            except Exception as exc:  # the audit must not crash the answer, but it must be loud
                logger.error("AUDIT WRITE FAILED: %s", exc)
        return {"decision": decision, "latency_ms": latency, "audit_id": audit_id, "trace": ["audit"],
                "usage": usage, "step_ms": step_ms, "transient_errors": transient}

    # ---------------------------------------------------------------- edges (the decisions)
    def _after_authorize(state: PipelineState) -> str:
        return "audit" if state.get("decision") == "refused" else "retrieve_schema"

    def _after_generate(state: PipelineState) -> str:
        # refused here = the model said the tables cannot answer the question (clinical mode)
        if state.get("decision") in ("error", "refused"):
            return "audit"
        if state.get("error_kind") == "unreadable":
            return "repair_sql" if _can_repair(state) else "audit"
        return "validate_sql"

    def _can_repair(state: PipelineState) -> bool:
        return int(state.get("repairs") or 0) < deps.max_repairs

    def _after_validate(state: PipelineState) -> str:
        kind = state.get("check_kind")
        if kind == "ok":
            return "execute_sql"
        if kind == "security":
            return "audit"  # NEVER retried: re-asking the model would be asking it to get around the rule
        return "repair_sql" if _can_repair(state) else "audit"

    def _after_execute(state: PipelineState) -> str:
        if state.get("error_kind") is None:
            return "mask_output"
        if state.get("error_kind") == "execution" and _can_repair(state):
            return "repair_sql"
        return "audit"

    _after_repair = _after_generate   # the same three ways on

    g = StateGraph(PipelineState)
    # Retry only temporary failures (is_transient); everything else is handled inside the node as before.
    retry = RetryPolicy(max_attempts=max(1, deps.retry_attempts), initial_interval=deps.retry_backoff_s,
                        backoff_factor=2.0, max_interval=20.0, jitter=deps.retry_backoff_s > 0.05,
                        retry_on=is_transient)
    g.add_node("authorize", _timed("authorize", authorize))
    g.add_node("retrieve_schema", _timed("retrieve_schema", retrieve_schema), retry_policy=retry,
               error_handler=_retrieval_failed)
    g.add_node("generate_sql", _timed("generate_sql", generate), retry_policy=retry, error_handler=_model_failed)
    g.add_node("validate_sql", _timed("validate_sql", validate))
    g.add_node("execute_sql", _timed("execute_sql", execute))
    g.add_node("repair_sql", _timed("repair_sql", repair), retry_policy=retry, error_handler=_model_failed)
    g.add_node("mask_output", _timed("mask_output", mask))
    g.add_node("answer", _timed("answer", answer))
    g.add_node("audit", audit)   # not timed: it writes the timings

    g.add_edge(START, "authorize")
    g.add_conditional_edges("authorize", _after_authorize, ["retrieve_schema", "audit"])
    g.add_edge("retrieve_schema", "generate_sql")
    g.add_conditional_edges("generate_sql", _after_generate, ["validate_sql", "repair_sql", "audit"])
    g.add_conditional_edges("validate_sql", _after_validate, ["execute_sql", "repair_sql", "audit"])
    g.add_conditional_edges("execute_sql", _after_execute, ["mask_output", "repair_sql", "audit"])
    g.add_conditional_edges("repair_sql", _after_repair, ["validate_sql", "repair_sql", "audit"])
    g.add_edge("mask_output", "answer")
    g.add_edge("answer", "audit")
    g.add_edge("audit", END)
    return g.compile()


def _hide_values(message: str) -> str:
    """Keep what is wrong with the SQL, remove quoted data values and the echoed statement from a database error."""
    message = message.split("[SQL:", 1)[0]
    return re.sub(r'(syntax for (?:type )?[\w ]+: )".*?"', r'\1"[value hidden]"', message, flags=re.S).strip()[:600]


def _run_stats(config: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Per-request counters shared by all attempts of a step (RetryPolicy re-runs a node; the config stays)."""
    stats = ((config or {}).get("configurable") or {}).get("run_stats")
    return stats if isinstance(stats, dict) else {}


def _count_transient(config: Optional[Dict[str, Any]]) -> None:
    stats = _run_stats(config)
    stats["transient_errors"] = int(stats.get("transient_errors", 0)) + 1


def _timed(step: str, fn: Callable) -> Callable:
    """Wrap a node so its wall-clock time lands in state["timings"] (only for attempts that finished)."""
    import inspect

    wants_config = len(inspect.signature(fn).parameters) > 1

    def node(state: PipelineState, config) -> Any:
        t0 = time.perf_counter()
        update = fn(state, config) if wants_config else fn(state)
        if isinstance(update, dict):
            update = {**update, "timings": [{"step": step, "ms": round((time.perf_counter() - t0) * 1000, 1)}]}
        return update

    node.__name__ = getattr(fn, "__name__", step)
    return node


def summarize(state: PipelineState, deps: GraphDeps, usage_out: Optional[List[Dict[str, Any]]] = None) -> str:
    """
    Short natural-language answer. Default: a template built from the (already masked) rows, so no extra model
    call and no result data sent anywhere. LC_ANSWER_WITH_LLM=true asks the model instead (masked rows only).
    """
    columns, rows = state.get("columns") or [], state.get("rows") or []
    masked = state.get("masked_columns") or []
    if deps.answer_with_llm and rows:
        try:
            return _llm_summary(state, deps, usage_out)
        except Exception as exc:
            logger.warning("LLM summary failed, using the template: %s", exc)
    if not rows:
        text = "The query ran but no rows matched."
    elif len(rows) == 1 and len(columns) <= 4:
        text = "Answer: " + ", ".join(f"{c} = {_fmt(rows[0].get(c))}" for c in columns) + "."
    else:
        more = " (first rows only; the result was cut at the row limit)" if state.get("truncated") else ""
        text = f"Found {len(rows)} rows with columns {', '.join(columns)}{more}."
    if state.get("suppressed"):
        k = getattr(state.get("policy"), "min_group_size", 0)
        text = (f"No group with at least {k} patients matches, so nothing is shown." if len(rows) == 1 else
                f"Found {len(rows) - 1} group(s) with at least {k} patients. Smaller groups are suppressed (n < {k}).")
    if masked:
        text += f" Hidden for role '{state.get('role')}': {', '.join(masked)}."
    if state.get("repairs"):
        text += f" The SQL was corrected {state['repairs']} time(s) after an error."
    return text


def _fmt(v: Any) -> str:
    if isinstance(v, float):
        return f"{v:,.2f}"
    return str(v)


def _llm_summary(state: PipelineState, deps: GraphDeps, usage_out: Optional[List[Dict[str, Any]]] = None) -> str:
    from langchain_core.output_parsers import StrOutputParser
    from langchain_core.prompts import ChatPromptTemplate

    from app.lc.models import get_llm

    prompt = ChatPromptTemplate.from_messages([
        ("system", "Answer the user's question in one or two sentences using only the result rows given. "
                   "Values shown as [MASKED] are hidden; never guess them."),
        ("human", "Question: {question}\nColumns: {columns}\nRows (first 20): {rows}"),
    ])
    chain = prompt | get_llm(deps.provider)
    # callbacks=[]: this prompt contains result rows, so it is never sent to a tracer (see app/lc/tracing.py)
    message = chain.invoke({"question": state["question"], "columns": state.get("columns"),
                            "rows": (state.get("rows") or [])[:20]}, config={"callbacks": []})
    if usage_out is not None:
        usage_out.append(usage_mod.usage_from_message(message, "answer"))
    return StrOutputParser().invoke(message).strip()


def run_question(graph, question: str, username: str, role: str, holdout: bool = False,
                 provider: str = "", attributes: Optional[Dict[str, str]] = None) -> PipelineState:
    """
    Run one question through a compiled graph and return the final state.
    The run config carries the LangSmith tracer when LC_TRACING is on (app/lc/tracing.py), tags/metadata for
    filtering traces, and a per-request counter of temporary failures.
    """
    from app.lc.tracing import run_config

    config = run_config(role, provider or "unknown")
    config["configurable"] = {"run_stats": {"transient_errors": 0}}
    return graph.invoke({"question": question, "username": username, "role": role, "holdout": holdout,
                         "attributes": dict(attributes or {}),
                         "started": time.perf_counter(), "repairs": 0}, config)


def public_result(state: PipelineState) -> Dict[str, Any]:
    """What the API returns: no policy object, no prompt, nothing the role may not see."""
    return {
        "decision": state.get("decision"),
        "answer": state.get("summary"),
        "refusal_reason": state.get("refusal_reason"),
        # security = a rule was broken; unanswerable = the data does not contain it
        "refusal_kind": state.get("error_kind") if state.get("decision") == "refused" else None,
        "error": state.get("error") if state.get("decision") == "error" else None,
        "sql": state.get("sql") if state.get("decision") != "refused" else None,
        "executed_sql": state.get("executed_sql"),
        "reasoning": (state.get("answer") or {}).get("reasoning"),
        "columns": state.get("columns") or [],
        "rows": state.get("rows") or [],
        "row_count": state.get("row_count") or 0,
        "truncated": bool(state.get("truncated")),
        "masked_columns": state.get("masked_columns") or [],
        "tables_retrieved": state.get("tables") or [],
        # True = the search did not work (for example the daily embedding limit), so every allowed table was sent instead
        "retrieval_fallback": bool(state.get("retrieval_note")),
        "table_scores": [{"table": t, "score": s} for t, s in state.get("table_scores") or []],
        "rerank_scores": [{"table": t, "score": s} for t, s in state.get("rerank_scores") or []],
        "suppressed": bool(state.get("suppressed")),
        "min_group_size": getattr(state.get("policy"), "min_group_size", 0),
        "repairs": int(state.get("repairs") or 0),
        "transient_errors": int(state.get("transient_errors") or 0),
        "latency_ms": state.get("latency_ms"),
        "step_ms": state.get("step_ms") or {},
        "usage": {k: v for k, v in (state.get("usage") or {}).items() if k != "by_call"},
        "llm_calls": [{k: c.get(k) for k in ("step", "model", "input_tokens", "output_tokens")}
                      for c in (state.get("usage") or {}).get("by_call") or []],
        "audit_id": state.get("audit_id"),
        "trace": state.get("trace") or [],
    }
