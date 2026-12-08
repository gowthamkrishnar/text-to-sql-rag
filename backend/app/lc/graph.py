"""
The Text-to-SQL pipeline as a LangGraph StateGraph.

    START -> authorize -> retrieve_schema -> generate_sql -> validate_sql -> execute_sql -> mask_output
          -> answer -> audit -> END
    with two loops back through repair_sql (max LC_MAX_REPAIRS = 2):
          validate_sql --(broken SQL)--> repair_sql -> validate_sql
          execute_sql  --(database error)--> repair_sql -> validate_sql
    and early exits straight to audit for refusals and errors.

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
import time
from dataclasses import dataclass, field
from typing import Annotated, Any, Callable, Dict, List, Optional, TypedDict

from langgraph.graph import END, START, StateGraph

from app.lc.chain import SQLAnswer, generate_sql, repair_feedback, schema_for_prompt
from app.lc.retriever import format_examples_for_prompt
from app.security.masking import mask_rows
from app.security.permissions import check_query
from app.security.policy import Policy, get_policy
from app.security.row_filters import apply_row_filters

logger = logging.getLogger(__name__)


class PipelineState(TypedDict, total=False):
    # input
    question: str
    username: str
    role: str
    holdout: bool
    # authorize
    policy: Optional[Policy]
    # retrieve_schema
    tables: List[str]
    table_scores: List[Any]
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
    # execute_sql
    executed_sql: Optional[str]           # after row filters
    columns: List[str]
    rows: List[Dict[str, Any]]
    row_count: int
    truncated: bool
    # mask_output / answer
    masked_columns: List[str]
    summary: str
    # outcome
    decision: str                         # allowed | refused | error
    refusal_reason: Optional[str]
    error: Optional[str]
    error_kind: Optional[str]             # security | invalid | execution | provider | held
    latency_ms: float
    started: float
    audit_id: Optional[int]
    trace: Annotated[List[str], operator.add]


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
    answer_with_llm: bool = False
    _lazy: Dict[str, Any] = field(default_factory=dict)

    def llm(self):
        if self.structured_llm is None:
            from app.lc.models import structured_llm

            self.structured_llm = structured_llm(SQLAnswer, self.provider)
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
                    "refusal_reason": f"Unknown role '{state.get('role')}'. Access denied."}
        return {"policy": policy, "repairs": 0, "trace": ["authorize"]}

    def retrieve_schema(state: PipelineState) -> Dict[str, Any]:
        policy: Policy = state["policy"]
        allowed = None if policy.tables is None else policy.allowed_tables(deps.schema)
        note = None
        try:
            # RBAC layer 1: Chroma metadata filter, so forbidden tables/examples are never retrieved
            res = deps.get_retriever().retrieve(state["question"], allowed=allowed, table_k=deps.table_k,
                                                example_k=deps.example_k, max_tables=deps.max_tables,
                                                holdout=bool(state.get("holdout")))
            tables, scores, examples = res.tables, res.table_scores, res.examples
        except Exception as exc:  # embeddings down / quota: answer with every allowed table, no examples
            logger.warning("Retrieval failed, using all allowed tables: %s", exc)
            tables = sorted(allowed if allowed is not None else deps.schema)
            scores, examples = [], []
            note = f"retrieval fallback: {type(exc).__name__}: {str(exc)[:120]}"
        if not tables:
            tables = sorted(allowed if allowed is not None else deps.schema)
        # Denied columns are cut from the schema text: the model never learns they exist
        schema_text = schema_for_prompt(deps.schema, tables, dict(policy.denied_columns))
        return {"tables": tables, "table_scores": scores, "examples": examples, "schema_text": schema_text,
                "retrieval_note": note, "trace": ["retrieve_schema"]}

    def _call_model(state: PipelineState, feedback: str = "") -> SQLAnswer:
        policy: Policy = state["policy"]
        extra = ""
        if policy.aggregate_only:
            # Only to help the model write an acceptable query; validate_sql enforces it regardless.
            extra = ("\n5. Answer with aggregates only (COUNT, SUM, AVG, MIN, MAX, optionally with GROUP BY); "
                     "never list individual rows.")
        return generate_sql(deps.llm(), state["question"], state["schema_text"],
                            format_examples_for_prompt(state.get("examples") or []),
                            feedback=feedback, extra_rules=extra, validate=False)

    def generate(state: PipelineState) -> Dict[str, Any]:
        try:
            ans = _call_model(state)
        except Exception as exc:
            return {"decision": "error", "error_kind": "provider", "trace": ["generate_sql"],
                    "error": f"Model call failed: {type(exc).__name__}: {str(exc)[:200]}"}
        return {"answer": ans.model_dump(), "sql": ans.sql, "generated_sql": ans.sql, "trace": ["generate_sql"]}

    def validate(state: PipelineState) -> Dict[str, Any]:
        # RBAC layer 2 + the old read-only guardrail, on the parsed SQL (sqlglot), deterministic
        result = check_query(state.get("sql") or "", state["policy"], deps.schema)
        update: Dict[str, Any] = {"check_kind": result.kind, "trace": ["validate_sql"]}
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
        sql = state["sql"]
        try:
            final_sql = apply_row_filters(sql, policy.row_filters, deps.write_dialect)
        except Exception as exc:  # cannot apply a row filter -> do not run the query at all
            return {"decision": "refused", "error_kind": "security", "trace": ["execute_sql"],
                    "refusal_reason": f"Row filter could not be applied: {str(exc)[:150]}"}
        # RBAC layer 3: read-only database login, read-only transaction, timeout, row cap (executor_service)
        res = deps.execute(final_sql)
        update: Dict[str, Any] = {"executed_sql": final_sql, "trace": ["execute_sql"]}
        if res.get("success"):
            update.update(columns=list(res.get("columns") or []), rows=list(res.get("rows") or []),
                          row_count=int(res.get("row_count") or 0), truncated=bool(res.get("truncated")),
                          error=None, error_kind=None)
        elif res.get("blocked"):
            update.update(decision="refused", error_kind="security", refusal_reason=res.get("error"))
        elif res.get("needs_confirmation"):
            update.update(decision="error", error_kind="held", error=res.get("error"))
        else:
            update.update(error_kind="execution", error=res.get("error") or "Database error")
        return update

    def repair(state: PipelineState) -> Dict[str, Any]:
        attempt = int(state.get("repairs") or 0) + 1
        failed_sql, error = state.get("sql") or "", state.get("error") or ""
        history = [{"attempt": attempt, "failed_sql": failed_sql, "error": error, "kind": state.get("error_kind")}]
        try:
            ans = _call_model(state, repair_feedback(failed_sql, error))
        except Exception as exc:
            return {"repairs": attempt, "repair_history": history, "decision": "error", "error_kind": "provider",
                    "error": f"Model call failed during repair: {type(exc).__name__}: {str(exc)[:200]}",
                    "trace": ["repair_sql"]}
        return {"repairs": attempt, "repair_history": history, "answer": ans.model_dump(), "sql": ans.sql,
                "trace": ["repair_sql"]}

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
        summary = summarize(state, deps)
        return {"summary": summary, "decision": "allowed", "trace": ["answer"]}

    def audit(state: PipelineState) -> Dict[str, Any]:
        latency = round((time.perf_counter() - state.get("started", time.perf_counter())) * 1000, 1)
        decision = state.get("decision") or ("allowed" if state.get("summary") else "error")
        if decision != "refused" and state.get("error_kind") in ("invalid", "execution") and not state.get("summary"):
            decision = "error"
        record = {
            "username": state.get("username"), "role": state.get("role"), "question": state.get("question"),
            "generated_sql": state.get("generated_sql"), "executed_sql": state.get("executed_sql"),
            "decision": decision, "refusal_reason": state.get("refusal_reason"),
            "error": state.get("error") if decision == "error" else None, "latency_ms": latency,
            "provider": deps.provider, "repairs": int(state.get("repairs") or 0),
            "row_count": state.get("row_count"), "masked_columns": state.get("masked_columns") or [],
        }
        audit_id = None
        if deps.audit is not None:
            try:
                audit_id = deps.audit.write(record)
            except Exception as exc:  # the audit must not crash the answer, but it must be loud
                logger.error("AUDIT WRITE FAILED: %s", exc)
        return {"decision": decision, "latency_ms": latency, "audit_id": audit_id, "trace": ["audit"]}

    # ---------------------------------------------------------------- edges (the decisions)
    def _after_authorize(state: PipelineState) -> str:
        return "audit" if state.get("decision") == "refused" else "retrieve_schema"

    def _after_generate(state: PipelineState) -> str:
        return "audit" if state.get("decision") == "error" else "validate_sql"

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

    def _after_repair(state: PipelineState) -> str:
        return "audit" if state.get("decision") == "error" else "validate_sql"

    g = StateGraph(PipelineState)
    g.add_node("authorize", authorize)
    g.add_node("retrieve_schema", retrieve_schema)
    g.add_node("generate_sql", generate)
    g.add_node("validate_sql", validate)
    g.add_node("execute_sql", execute)
    g.add_node("repair_sql", repair)
    g.add_node("mask_output", mask)
    g.add_node("answer", answer)
    g.add_node("audit", audit)

    g.add_edge(START, "authorize")
    g.add_conditional_edges("authorize", _after_authorize, ["retrieve_schema", "audit"])
    g.add_edge("retrieve_schema", "generate_sql")
    g.add_conditional_edges("generate_sql", _after_generate, ["validate_sql", "audit"])
    g.add_conditional_edges("validate_sql", _after_validate, ["execute_sql", "repair_sql", "audit"])
    g.add_conditional_edges("execute_sql", _after_execute, ["mask_output", "repair_sql", "audit"])
    g.add_conditional_edges("repair_sql", _after_repair, ["validate_sql", "audit"])
    g.add_edge("mask_output", "answer")
    g.add_edge("answer", "audit")
    g.add_edge("audit", END)
    return g.compile()


def summarize(state: PipelineState, deps: GraphDeps) -> str:
    """
    Short natural-language answer. Default: a template built from the (already masked) rows, so no extra model
    call and no result data sent anywhere. LC_ANSWER_WITH_LLM=true asks the model instead (masked rows only).
    """
    columns, rows = state.get("columns") or [], state.get("rows") or []
    masked = state.get("masked_columns") or []
    if deps.answer_with_llm and rows:
        try:
            return _llm_summary(state, deps)
        except Exception as exc:
            logger.warning("LLM summary failed, using the template: %s", exc)
    if not rows:
        text = "The query ran but no rows matched."
    elif len(rows) == 1 and len(columns) <= 4:
        text = "Answer: " + ", ".join(f"{c} = {_fmt(rows[0].get(c))}" for c in columns) + "."
    else:
        more = " (first rows only; the result was cut at the row limit)" if state.get("truncated") else ""
        text = f"Found {len(rows)} rows with columns {', '.join(columns)}{more}."
    if masked:
        text += f" Hidden for role '{state.get('role')}': {', '.join(masked)}."
    if state.get("repairs"):
        text += f" The SQL was corrected {state['repairs']} time(s) after an error."
    return text


def _fmt(v: Any) -> str:
    if isinstance(v, float):
        return f"{v:,.2f}"
    return str(v)


def _llm_summary(state: PipelineState, deps: GraphDeps) -> str:
    from langchain_core.output_parsers import StrOutputParser
    from langchain_core.prompts import ChatPromptTemplate

    from app.lc.models import get_llm

    prompt = ChatPromptTemplate.from_messages([
        ("system", "Answer the user's question in one or two sentences using only the result rows given. "
                   "Values shown as [MASKED] are hidden; never guess them."),
        ("human", "Question: {question}\nColumns: {columns}\nRows (first 20): {rows}"),
    ])
    chain = prompt | get_llm(deps.provider) | StrOutputParser()
    return chain.invoke({"question": state["question"], "columns": state.get("columns"),
                         "rows": (state.get("rows") or [])[:20]}).strip()


def run_question(graph, question: str, username: str, role: str, holdout: bool = False) -> PipelineState:
    """Run one question through a compiled graph and return the final state."""
    return graph.invoke({"question": question, "username": username, "role": role, "holdout": holdout,
                         "started": time.perf_counter(), "repairs": 0})


def public_result(state: PipelineState) -> Dict[str, Any]:
    """What the API returns: no policy object, no prompt, nothing the role may not see."""
    return {
        "decision": state.get("decision"),
        "answer": state.get("summary"),
        "refusal_reason": state.get("refusal_reason"),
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
        "repairs": int(state.get("repairs") or 0),
        "latency_ms": state.get("latency_ms"),
        "audit_id": state.get("audit_id"),
        "trace": state.get("trace") or [],
    }
