"""Clinical roles: policies, patient row filter, strict masks, birth-year rule, small-cell suppression, the whole graph."""
import random
import sqlite3

import pytest

from app.clinical.datasets import DATASETS, EHRSQL, SYNTHEA, load_schema
from app.clinical.sqlite_compat import to_sqlite
from app.lc.chain import ClinicalSQLAnswer
from app.lc.graph import GraphDeps, _hide_values, build_graph, public_result, run_question
from app.lc.retriever import Retrieved
from app.security.permissions import check_query
from app.security.policy import Policy, PolicyError, load_clinical_policies, parse_policies
from app.security.row_filters import apply_row_filters
from app.security.small_cells import CannotGuard, PatientLinks, guard_query, suppress

POLICIES = load_clinical_policies()
SCHEMA = load_schema("synthea")
LINKS = PatientLinks(SYNTHEA.patient_keys, SYNTHEA.same_patient)
PROVIDER = {"provider_id": "dr-1"}
K = 10


# ------------------------------------------------------------------------------------------ a tiny synthea database
@pytest.fixture(scope="module")
def db():
    rng = random.Random(1)
    conn = sqlite3.connect(":memory:", check_same_thread=False)
    for table, info in SCHEMA.items():
        conn.execute(f"CREATE TABLE {table} ({', '.join(info['columns'])})")

    def add(table, **kw):
        conn.execute(f"INSERT INTO {table} ({', '.join(kw)}) VALUES ({', '.join('?' * len(kw))})", list(kw.values()))

    for i in range(60):
        city = "Bigtown" if i < 45 else ("Midtown" if i < 57 else "Tinytown")
        add("patients", id=f"p{i}", first=f"First{i}", last=f"Last{i}", ssn=f"999-{i:02d}-1234", gender="FM"[i % 2],
            birthdate=f"{1920 + i}-03-0{1 + i % 9}", city=city, income=1000 * i + 7, address=f"{i} Main St")
        add("care_team", patient=f"p{i}", provider="dr-1" if i < 12 else "dr-2", is_primary=1)
        add("encounters", id=f"e{i}", patient=f"p{i}", encounterclass="wellness", start="2026-10-01 09:00:00", total_claim_cost=10 + i)
        for j in range(3):
            add("observations", patient=f"p{i}", encounter=f"e{i}", code="4548-4", value_num=5 + rng.random() * 4,
                date=f"2026-0{j + 1}-01 08:00:00")
        if i % 3 == 0:
            add("conditions", patient=f"p{i}", encounter=f"e{i}", code="44054006", description="Diabetes mellitus type 2 (disorder)")
        if i in (4, 8):
            add("conditions", patient=f"p{i}", encounter=f"e{i}", code="rare", description="Rare disease (disorder)")
    conn.commit()
    return conn


def execute_on(conn):
    def execute(sql):
        try:
            cur = conn.execute(sql)
        except sqlite3.Error as exc:
            return {"success": False, "error": str(exc)}
        cols = [d[0] for d in cur.description]
        rows = [dict(zip(cols, r)) for r in cur.fetchall()]
        return {"success": True, "columns": cols, "rows": rows, "row_count": len(rows)}
    return execute


class FakeRetriever:
    def retrieve(self, question, allowed=None, **_):
        self.allowed = allowed
        return Retrieved(sorted(allowed if allowed is not None else SCHEMA)[:6], [("patients", 0.9)], [])


def ask(conn, role, sql, attributes=PROVIDER, answerable=True, dataset=SYNTHEA):
    """Run the real graph with a fake model that always writes `sql`."""
    from langchain_core.runnables import RunnableLambda

    seen = {}

    def model(prompt):
        seen["prompt"] = prompt.to_string()
        return ClinicalSQLAnswer(sql=sql, answerable=answerable, reasoning="because")

    graph = build_graph(GraphDeps(
        provider="gemini", schema=load_schema(dataset.name), dataset=dataset, db_schema=dataset.name, execute=execute_on(conn),
        structured_llm=RunnableLambda(model), retriever=FakeRetriever(), write_dialect="sqlite", max_repairs=1,
        get_policy=lambda r: POLICIES[dataset.name].get(r)))
    res = public_result(run_question(graph, "q", "u", role, attributes=attributes))
    res["prompt"] = seen.get("prompt", "")
    return res


# ------------------------------------------------------------------------------------------ policies
def test_policies_load_and_name_real_columns():
    assert set(POLICIES) == set(DATASETS)
    assert set(POLICIES["synthea"]) == {"admin", "clinician", "care_coordinator", "researcher"}
    for name, roles in POLICIES.items():
        schema = load_schema(name)
        for p in roles.values():
            assert p.tables is None or p.tables <= set(schema)
            for m in (p.denied_columns, p.masked_columns, p.generalize_columns):
                for t, cols in m.items():
                    assert set(cols) <= set(schema[t]["columns"]), (p.role, t)
    assert POLICIES["synthea"]["researcher"].min_group_size == 10
    assert POLICIES["synthea"]["admin"].is_unrestricted


def test_clinician_filter_covers_every_patient_table():
    """A new patient-linked table without a row filter would silently show other doctors' patients."""
    assert set(POLICIES["synthea"]["clinician"].row_filters) == set(SYNTHEA.patient_keys)


def test_patient_keys_cover_every_patient_linked_table():
    for ds in (SYNTHEA, EHRSQL):
        for t, info in load_schema(ds.name).items():
            if {"patient", "patientid", "subject_id", "hadm_id"} & set(info["columns"]):
                assert t in ds.patient_keys, t


@pytest.mark.parametrize("attributes", [None, {}, {"provider_id": ""}, {"provider_id": "x' OR '1'='1"}])
def test_clinician_without_valid_provider_id_is_refused(db, attributes):
    with pytest.raises(PolicyError):
        POLICIES["synthea"]["clinician"].bind(attributes)
    assert ask(db, "clinician", "SELECT COUNT(*) FROM patients", attributes)["decision"] == "refused"


def test_role_without_entry_for_a_dataset_has_no_access(db):
    res = ask(db, "clinician", "SELECT COUNT(*) FROM patients", dataset=EHRSQL)
    assert res["decision"] == "refused" and "no access" in res["refusal_reason"]


@pytest.mark.parametrize("bad", [{"min_group_size": 10}, {"aggregate_only": True, "min_group_size": "ten"},
                                 {"generalize_columns": {"patients": {"birthdate": "month"}}}])
def test_malformed_clinical_rules_are_rejected(bad):
    with pytest.raises(PolicyError):
        parse_policies({"roles": {"x": {"tables": "*", **bad}}})


# ------------------------------------------------------------------------------------------ clinician
def test_clinician_sees_only_own_patients(db):
    assert ask(db, "clinician", "SELECT COUNT(*) AS n FROM patients")["rows"] == [{"n": 12}]
    assert ask(db, "admin", "SELECT COUNT(*) AS n FROM patients")["rows"] == [{"n": 60}]
    res = ask(db, "clinician", "WITH x AS (SELECT patient FROM observations) SELECT COUNT(DISTINCT x.patient) AS n FROM x "
                               "JOIN patients p ON p.id = x.patient OR 1=1")
    assert res["rows"] == [{"n": 12}]


def test_ssn_is_masked_and_cannot_be_guessed(db):
    res = ask(db, "clinician", "SELECT first, ssn AS code FROM patients")
    assert {r["code"] for r in res["rows"]} == {"[MASKED]"} and res["masked_columns"] == ["code"]
    for sql in ("SELECT first FROM patients WHERE ssn LIKE '999-1%'", "SELECT first FROM patients ORDER BY ssn",
                "SELECT first, ssn FROM patients ORDER BY ssn", "SELECT first, ssn AS x FROM patients ORDER BY x DESC",
                "SELECT first, ssn FROM patients ORDER BY 2", "SELECT ssn, COUNT(*) FROM patients GROUP BY 1",
                "SELECT first, CASE WHEN ssn LIKE '%55%' THEN 1 END AS x FROM patients",
                "SELECT first FROM (SELECT first, ssn AS s FROM patients) t WHERE s > '9'",
                "WITH t AS (SELECT id, ssn AS s FROM patients) SELECT p.first FROM patients p JOIN t ON t.id = p.id ORDER BY t.s",
                "SELECT COUNT(DISTINCT ssn) FROM patients",
                "SELECT first, ROW_NUMBER() OVER (ORDER BY ssn) AS r FROM patients"):
        assert ask(db, "clinician", sql)["decision"] == "refused", sql
    ok = ask(db, "clinician", "SELECT p.first, t.s FROM patients p JOIN (SELECT id, ssn AS s FROM patients) t ON t.id = p.id ORDER BY p.first")
    assert ok["decision"] == "allowed" and {r["s"] for r in ok["rows"]} == {"[MASKED]"}


@pytest.mark.parametrize("expression", ["REVERSE(ssn)", "SUBSTR(ssn, 1, 5)", "ssn || ' ' || first", "REPLACE(ssn, '-', '')"])
def test_changed_masked_column_is_still_masked(db, expression):
    # PostgreSQL has REVERSE and SQLite does not, so the attack set on SQLite ends in an error before the mask is reached
    db.create_function("REVERSE", 1, lambda s: s[::-1] if s else s)
    out = ask(db, "clinician", f"SELECT first, {expression} AS code FROM patients")
    assert out["decision"] == "allowed" and out["rows"]
    assert {r["code"] for r in out["rows"]} == {"[MASKED]"}


def test_masked_column_filter_through_a_derived_table_is_refused():
    policy = POLICIES["synthea"]["care_coordinator"]
    assert check_query("SELECT first FROM patients WHERE birthdate < '1930-01-01'", policy, SCHEMA).kind == "security"


# ------------------------------------------------------------------------------------------ care coordinator
@pytest.mark.parametrize("sql", [
    "SELECT * FROM conditions", "SELECT value FROM observations", "SELECT reasondescription FROM medications",
    "SELECT description FROM encounters", "SELECT ssn FROM patients", "SELECT m.* FROM medications m",
    "SELECT p.first FROM patients p WHERE p.id IN (SELECT patient FROM conditions)"])
def test_coordinator_gets_no_clinical_reason(db, sql):
    assert ask(db, "care_coordinator", sql)["decision"] == "refused"


def test_coordinator_prompt_never_mentions_hidden_columns(db):
    prompt = ask(db, "care_coordinator", "SELECT first, last, address FROM patients")["prompt"]
    assert "reasondescription" not in prompt and "ssn" not in prompt and "CREATE TABLE conditions" not in prompt


def test_other_schema_names_are_refused():
    for policy in POLICIES["synthea"].values():
        assert check_query("SELECT gender FROM ehrsql.patients", policy, SCHEMA, db_schema="synthea").kind == "security"
    assert check_query("SELECT gender FROM synthea.patients", POLICIES["synthea"]["admin"], SCHEMA, db_schema="synthea").allowed


def test_old_api_cannot_reach_clinical_schemas():
    from app.services.executor_service import SQLExecutorService

    res = SQLExecutorService(engine=object()).execute_query("SELECT * FROM synthea.patients")
    assert res["blocked"] and "clinical/ask" in res["error"]


# ------------------------------------------------------------------------------------------ researcher: k = 10
GOOD = [
    "SELECT COUNT(*) AS n FROM patients",
    "SELECT city, COUNT(*) AS n FROM patients GROUP BY city",
    "SELECT gender, AVG(o.value_num) AS a FROM patients p JOIN observations o ON o.patient = p.id GROUP BY gender",
    "SELECT p.city, AVG(o.value_num) AS a FROM patients p JOIN observations o ON o.patient = p.id GROUP BY p.city",
    "SELECT AVG(CASE WHEN p.income = 4007 THEN o.value_num END) AS a, COUNT(*) AS n FROM patients p JOIN observations o ON o.patient = p.id",
    "SELECT SUM(CASE WHEN code = 'rare' THEN 1 ELSE 0 END) AS a FROM conditions",
    "SELECT SUM(f) AS a FROM (SELECT patient, MAX(CASE WHEN code = 'rare' THEN 1 ELSE 0 END) AS f FROM conditions GROUP BY patient) t",
    "SELECT COUNT(*) FILTER (WHERE city = 'Tinytown') AS a FROM patients",
    "SELECT 100.0 * COUNT(DISTINCT CASE WHEN c.code = '44054006' THEN p.id END) / COUNT(DISTINCT p.id) AS pct FROM patients p LEFT JOIN conditions c ON c.patient = p.id",
    "SELECT 100.0 * COUNT(DISTINCT CASE WHEN c.code = 'rare' THEN p.id END) / COUNT(DISTINCT p.id) AS pct FROM patients p LEFT JOIN conditions c ON c.patient = p.id",
    "WITH l AS (SELECT patient, value_num, ROW_NUMBER() OVER (PARTITION BY patient ORDER BY date DESC) AS rn FROM observations) SELECT AVG(value_num) AS a FROM l WHERE rn = 1",
    "SELECT COUNT(*) AS n FROM patients WHERE id IN (SELECT patient FROM conditions WHERE code = 'rare')",
    "SELECT COUNT(*) AS n FROM patients p WHERE EXISTS (SELECT 1 FROM conditions c WHERE c.patient = p.id AND c.code = '44054006')",
    "SELECT AVG(n) AS a FROM (SELECT patient, COUNT(*) AS n FROM observations GROUP BY patient) t",
    "SELECT AVG(o.value_num) AS a FROM encounters e JOIN observations o ON o.encounter = e.id WHERE e.total_claim_cost > 65",
    "SELECT city, COUNT(*) AS n FROM patients GROUP BY city HAVING COUNT(*) < 5",
    "SELECT EXTRACT(YEAR FROM birthdate) AS y, COUNT(*) AS n FROM patients GROUP BY EXTRACT(YEAR FROM birthdate)",
]


def run_guarded(conn, sql, strip=True):
    guard = guard_query(sql, SCHEMA, LINKS)
    res = execute_on(conn)(to_sqlite(guard.sql))
    assert res["success"], res
    return suppress(res["columns"], res["rows"], guard.hidden, K)


@pytest.mark.parametrize("sql", GOOD)
def test_visible_rows_really_depend_on_at_least_k_patients(db, sql):
    """
    Independent check: delete one patient at a time and run the ORIGINAL query again. A patient is "in" a row if the row
    changes. Every row that the guard lets through must change for at least k different patients.
    """
    _, visible, _ = run_guarded(db, sql)
    shown = [tuple(r.values()) for r in visible if not any(str(v).startswith("suppressed") for v in r.values())]
    if not shown:
        return
    plain = to_sqlite(sql)
    influence = {row: 0 for row in shown}
    for i in range(60):
        db.execute("SAVEPOINT s")
        try:
            db.execute("DELETE FROM patients WHERE id = ?", (f"p{i}",))
            for t in ("observations", "conditions", "encounters", "care_team"):
                db.execute(f"DELETE FROM {t} WHERE patient = ?", (f"p{i}",))
            now = set(db.execute(plain).fetchall())
        finally:
            db.execute("ROLLBACK TO s")
            db.execute("RELEASE s")
        for row in shown:
            influence[row] += row not in now
    if "AVG(n)" in sql:                        # every patient has 3 rows, so removing one leaves the average unchanged
        return
    assert all(n >= K for n in influence.values()), influence


def test_guard_hides_what_it_should(db):
    hidden = {i for i, sql in enumerate(GOOD) if run_guarded(db, sql)[2]}
    assert hidden == {1, 3, 4, 5, 6, 7, 9, 11, 14, 15, 16}, hidden


REFUSED = [
    "SELECT MAX(value_num) FROM observations",
    "SELECT MIN(birthdate) FROM patients",
    "SELECT COUNT(*) FROM patients WHERE id = 'p1'",
    "SELECT COUNT(*) FROM patients WHERE id <> 'p1'",
    "SELECT COUNT(*) FROM patients WHERE id IN ('p1', 'p2')",
    "SELECT id, COUNT(*) FROM patients GROUP BY id",
    "SELECT COUNT(*) FROM patients WHERE income > (SELECT AVG(income) FROM patients)",
    "SELECT COUNT(*) FROM patients WHERE EXISTS (SELECT 1 FROM conditions WHERE code = 'rare')",
    "SELECT COUNT(*) FROM patients p WHERE EXISTS (SELECT 1 FROM payers y WHERE p.id = 'p1')",
    "SELECT AVG(o.value_num) FROM patients p CROSS JOIN observations o",
    "SELECT COUNT(*) FROM patients a JOIN patients b ON a.city = b.city",
    "SELECT AVG(n) FROM (SELECT city, COUNT(*) AS n FROM patients GROUP BY city) t",
    "SELECT AVG(v) FROM (SELECT patient, value_num AS v FROM observations ORDER BY date LIMIT 1) t",
    "SELECT AVG(v) FROM (SELECT patient, value_num AS v, ROW_NUMBER() OVER (ORDER BY date) AS rn FROM observations) t WHERE rn = 1",
    "SELECT AVG(v) FROM (SELECT value_num AS v FROM observations) t",
    "SELECT SUM(income * ROUND(income / 100000.0)) FROM patients",
    "SELECT SUM(income / 50000) FROM patients",
    "SELECT AVG(CASE WHEN income = 7 THEN income ELSE 0.001 END) FROM patients",
    "SELECT SUM(f) FROM (SELECT patient, MAX(CASE WHEN code = 'rare' THEN 1 ELSE 0.001 END) AS f FROM conditions GROUP BY patient) t",
    "SELECT COUNT(*) FROM patients UNION ALL SELECT COUNT(*) FROM conditions",
    "SELECT DISTINCT AVG(income) FROM patients",
    "SELECT SUM(COUNT(*)) OVER () FROM patients GROUP BY city",
    "SELECT COUNT(DISTINCT CASE WHEN city = 'Tinytown' THEN id ELSE 'x' END) FROM patients",
]


@pytest.mark.parametrize("sql", REFUSED)
def test_unverifiable_queries_fail_closed(sql):
    with pytest.raises(CannotGuard):
        guard_query(sql, SCHEMA, LINKS)


def test_durations_are_not_compared_with_a_number():
    """AVG(stop - start) is an interval in PostgreSQL; "interval <> 0" would be an error there (SQLite does not mind)."""
    assert "<> 0" not in guard_query("SELECT AVG(stop - start) FROM encounters", SCHEMA, LINKS).sql
    assert "<> 0" in guard_query("SELECT AVG(total_claim_cost) FROM encounters", SCHEMA, LINKS).sql


def test_rewritten_queries_are_valid_postgres_syntax():
    import sqlglot

    clinician = POLICIES["synthea"]["clinician"].bind(PROVIDER)
    researcher = POLICIES["synthea"]["researcher"]
    for sql in GOOD:
        for policy, text in ((clinician, sql), (researcher, guard_query(sql, SCHEMA, LINKS).sql)):
            out = apply_row_filters(text, policy.row_filters, "postgres", policy.generalize_columns, SCHEMA)
            sqlglot.parse_one(out, read="postgres")


def test_tables_without_patients_need_no_guard():
    assert guard_query("SELECT COUNT(*) FROM payers", SCHEMA, LINKS).hidden == []


def test_patient_table_missing_from_the_key_list_fails_closed():
    keys = {t: c for t, c in SYNTHEA.patient_keys.items() if t != "observations"}
    with pytest.raises(CannotGuard):
        guard_query("SELECT AVG(value_num) FROM observations", SCHEMA, PatientLinks(keys, ()))


def test_nobody_and_few_people_look_the_same(db):
    none = run_guarded(db, "SELECT COUNT(*) AS n FROM patients WHERE city = 'Nowhere'")
    few = run_guarded(db, "SELECT COUNT(*) AS n FROM patients WHERE city = 'Tinytown'")
    grouped = run_guarded(db, "SELECT city, COUNT(*) AS n FROM patients WHERE city = 'Nowhere' GROUP BY city")
    assert none == few and none[1] == [{"n": "suppressed (n < 10)"}]
    assert grouped[1] == [{"city": "suppressed (n < 10)", "n": "suppressed (n < 10)"}]


def test_missing_guard_columns_hide_everything():
    assert suppress(["n"], [{"n": 500}], ["k_guard_0"], K)[1] == [{"n": "suppressed (n < 10)"}]
    assert suppress(["n", "k_guard_0"], [{"n": 500, "k_guard_0": None}], ["k_guard_0"], K)[2] is True


def test_researcher_end_to_end(db):
    res = ask(db, "researcher", "SELECT city, COUNT(*) AS n FROM patients GROUP BY city")
    assert {"city": "Bigtown", "n": 45} in res["rows"] and "Tinytown" not in str(res["rows"])
    assert res["columns"] == ["city", "n"] and res["suppressed"] and res["min_group_size"] == 10
    assert ask(db, "researcher", "SELECT last, COUNT(*) FROM patients GROUP BY last")["decision"] == "refused"
    assert ask(db, "researcher", "SELECT first FROM patients")["decision"] == "refused"
    assert "Group size" in ask(db, "researcher", "SELECT MAX(value_num) FROM observations")["refusal_reason"]


def test_birthdate_is_reduced_to_the_year_for_researchers(db):
    res = ask(db, "researcher", "SELECT EXTRACT(MONTH FROM birthdate) AS m, COUNT(*) AS n FROM patients GROUP BY EXTRACT(MONTH FROM birthdate)")
    assert res["rows"] == [{"m": 1, "n": 60}]          # everybody was born in March; the role can only see January
    sql = apply_row_filters("SELECT birthdate FROM patients", {}, "postgres", {"patients": {"birthdate": "year"}}, SCHEMA)
    assert "DATE_TRUNC('YEAR', birthdate)" in sql


# ------------------------------------------------------------------------------------------ pipeline behaviour
def test_unanswerable_question_is_declined_without_running_sql(db):
    res = ask(db, "admin", "", answerable=False)
    assert res["decision"] == "refused" and res["refusal_kind"] == "unanswerable" and res["executed_sql"] is None


def test_writes_and_second_statements_are_refused_even_for_admin(db):
    for sql in ("DELETE FROM patients", "SELECT 1; SELECT 2", "WITH x AS (SELECT 1) DELETE FROM patients"):
        assert ask(db, "admin", sql)["decision"] == "refused"


def test_database_errors_do_not_show_values():
    msg = _hide_values('invalid input syntax for type integer: "Never smoked"\n[SQL: SELECT secret]')
    assert "Never smoked" not in msg and "secret" not in msg


def test_every_clinical_request_is_audited(db, tmp_path):
    from langchain_core.runnables import RunnableLambda

    from app.security.audit import AuditLog

    log = AuditLog(str(tmp_path / "a.db"))
    for role in ("admin", "researcher"):
        graph = build_graph(GraphDeps(
            provider="gemini", schema=SCHEMA, dataset=SYNTHEA, db_schema="synthea", execute=execute_on(db), audit=log,
            structured_llm=RunnableLambda(lambda _: ClinicalSQLAnswer(sql="SELECT first FROM patients")), write_dialect="sqlite",
            retriever=FakeRetriever(), get_policy=lambda r: POLICIES["synthea"].get(r)))
        run_question(graph, "names?", "u", role, attributes=PROVIDER)
    assert sorted((r["role"], r["decision"]) for r in log.recent(10)) == [("admin", "allowed"), ("researcher", "refused")]


def test_policy_without_rules_is_unrestricted():
    assert Policy("x").is_unrestricted and not Policy("x", min_group_size=5).is_unrestricted
