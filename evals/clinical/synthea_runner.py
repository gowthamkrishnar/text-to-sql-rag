"""Runs questions on the synthea data as a given role, on PostgreSQL or on the offline SQLite copy."""
from __future__ import annotations

from typing import Any, Dict, Tuple

import yaml

from evals.clinical import common

USERS = {"admin": "alice", "clinician": "dr_reilly", "care_coordinator": "carla", "researcher": "ravi"}


def user_attributes() -> Dict[str, Dict[str, str]]:
    with open(common.ROOT / "config" / "users.yaml", encoding="utf-8") as f:
        users = {u["username"]: u for u in yaml.safe_load(f)["users"]}
    return {role: users[name].get("attributes") or {} for role, name in USERS.items()}


class SyntheaRunner:
    def __init__(self, model: str, db: str, embedding: str = "", offline: bool = False):
        from app.clinical.datasets import load_examples, load_schema
        from app.clinical.service import embedding_name, get_clinical_executor, make_clinical_deps
        from app.lc.chain import ClinicalSQLAnswer
        from app.lc.graph import build_graph
        from app.lc.retriever import LangChainRetriever

        self.model, self.db = model, db
        self.embedding = embedding or embedding_name(model.partition(":")[0])
        self.schema, self.attributes = load_schema("synthea"), user_attributes()
        self.dialect = "postgres" if db == "postgres" else "sqlite"
        self.execute = (get_clinical_executor("synthea").execute_query if db == "postgres" else
                        common.SQLiteRunner(common.SYNTHEA_DB).execute)
        emb = common.CachedEmbeddings(self.embedding)
        retriever = LangChainRetriever(emb, self.schema, f"synthea_{emb.label}", store_path=str(common.WORK / "chroma"),
                                       descriptions={t: i["description"] for t, i in self.schema.items()},
                                       examples=load_examples("synthea"))
        self.llm = common.CachedLLM(model, ClinicalSQLAnswer)
        self.llm.offline = offline
        self.graph = build_graph(make_clinical_deps("synthea", model, audit=False, execute=self.execute, retriever=retriever,
                                                    structured_llm=self.llm, write_dialect=self.dialect, retry_attempts=1))

    def ask(self, role: str, question: str) -> Dict[str, Any]:
        from app.lc.graph import public_result, run_question

        self.llm.calls.clear()
        state = run_question(self.graph, question, USERS[role], role, holdout=True, provider=self.model,
                             attributes=self.attributes[role])
        if state.get("error_kind") == "provider" and "OutOfQuota" in str(state.get("error")):
            raise common.OutOfQuota(state["error"])
        calls = list(self.llm.calls)
        res = public_result(state)
        return {**res, "sql": state.get("sql"), "latency_ms": common.latency_ms(res["step_ms"], calls),
                "model_ms": sum(c["ms"] or 0 for c in calls), "input_tokens": sum(c["input_tokens"] or 0 for c in calls),
                "output_tokens": sum(c["output_tokens"] or 0 for c in calls)}

    def gold(self, role: str, sql: str) -> Tuple[Any, bool]:
        """Reference rows as this role may see them: same row filter, birth-year rule and k = 10 as the policy says."""
        from app.clinical.datasets import SYNTHEA
        from app.clinical.sqlite_compat import to_sqlite
        from app.security.policy import get_clinical_policy
        from app.security.row_filters import apply_row_filters
        from app.security.small_cells import PatientLinks, guard_query, suppress

        policy = get_clinical_policy("synthea", role).bind(self.attributes[role])
        hidden = []
        if policy.min_group_size:
            guard = guard_query(sql, self.schema, PatientLinks(SYNTHEA.patient_keys, SYNTHEA.same_patient))
            sql, hidden = guard.sql, guard.hidden
        sql = apply_row_filters(sql, policy.row_filters, self.dialect, policy.generalize_columns, self.schema)
        res = self.execute(to_sqlite(sql) if self.dialect == "sqlite" else sql)
        if not res["success"]:
            raise RuntimeError(f"reference SQL failed: {res['error']}")
        if not hidden:
            return res["rows"], False
        _, rows, suppressed = suppress(res["columns"], res["rows"], hidden, policy.min_group_size)
        return rows, suppressed
