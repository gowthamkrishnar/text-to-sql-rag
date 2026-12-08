"""RBAC: policy loading, the sqlglot permission checker, row filters, masking, API keys and the audit log."""
import sqlite3

import pytest

from app.security import auth
from app.security.audit import AuditLog
from app.security.masking import MASK, mask_rows
from app.security.permissions import check_query
from app.security.policy import PolicyError, load_policies, parse_policies
from app.security.row_filters import apply_row_filters

COLUMNS = {
    "departments": ["department_id", "department_name", "building", "budget"],
    "instructors": ["instructor_id", "name", "email", "department_id", "salary"],
    "students": ["student_id", "first_name", "last_name", "email", "department_id", "cgpa", "enrollment_year"],
    "courses": ["course_id", "course_code", "course_title", "credits", "department_id", "instructor_id"],
    "enrollments": ["enrollment_id", "student_id", "course_id", "grade", "grade_point", "semester"],
    "customers": ["customer_id", "customer_name", "city", "country", "created_at"],
    "products": ["product_id", "product_name", "category", "unit_price", "stock_quantity"],
    "orders": ["order_id", "customer_id", "order_date", "total_amount", "status"],
    "order_items": ["item_id", "order_id", "product_id", "quantity", "price_per_unit"],
    "corp_departments": ["dept_id", "dept_name", "location"],
    "employees": ["emp_id", "emp_name", "job_title", "dept_id", "hire_date", "salary"],
}
SCHEMA = {t: {"columns": cols} for t, cols in COLUMNS.items()}
POLICIES = load_policies()  # the real config/rbac_policies.yaml


def check(role, sql):
    return check_query(sql, POLICIES[role], SCHEMA)


# --- policy loading ---------------------------------------------------------------------------

def test_real_policy_file_loads_with_four_roles():
    assert {"admin", "analyst", "viewer", "cs_advisor"} <= set(POLICIES)
    assert POLICIES["admin"].is_unrestricted
    assert POLICIES["viewer"].aggregate_only and not POLICIES["viewer"].allows_table("students")
    assert "first_name" in POLICIES["analyst"].masked_columns["students"]
    assert POLICIES["cs_advisor"].row_filters["students"] == "department_id = 1"


def test_policy_tables_reference_real_tables():
    for p in POLICIES.values():
        if p.tables is not None:
            assert p.tables <= set(COLUMNS), p.role
        for table, cols in {**p.denied_columns, **p.masked_columns}.items():
            assert cols <= set(COLUMNS[table]), (p.role, table)


@pytest.mark.parametrize("bad", [
    None, {}, {"roles": {}},
    {"roles": {"x": {}}},                                     # no 'tables' must not mean "all tables"
    {"roles": {"x": {"tables": "students"}}},                # a string other than "*"
    {"roles": {"x": {"tables": "*", "masked": {}}}},          # typo in a key
    {"roles": {"x": {"tables": "*", "masked_columns": {"t": "c"}}}},
])
def test_malformed_policies_fail_closed(bad):
    with pytest.raises(PolicyError):
        parse_policies(bad)


# --- permission checker: allowed -----------------------------------------------------------------

@pytest.mark.parametrize("role, sql", [
    ("admin", "SELECT emp_name, salary FROM employees"),
    ("admin", "SELECT * FROM students"),
    ("admin", "SELECT name FROM instructors UNION SELECT emp_name FROM employees"),
    ("analyst", "SELECT s.first_name, d.department_name FROM students s JOIN departments d "
                "ON s.department_id = d.department_id"),
    ("analyst", "SELECT department_id, AVG(cgpa) FROM students GROUP BY department_id"),
    ("analyst", "SELECT * FROM products"),
    ("analyst", "WITH t AS (SELECT customer_id, SUM(total_amount) AS spent FROM orders GROUP BY customer_id) "
                "SELECT c.city, SUM(t.spent) FROM t JOIN customers c ON c.customer_id = t.customer_id GROUP BY c.city"),
    ("viewer", "SELECT category, AVG(unit_price) AS avg_price FROM products GROUP BY category"),
    ("viewer", "SELECT COUNT(*) FROM courses"),
    ("viewer", "SELECT status, COUNT(*) FROM orders GROUP BY status ORDER BY COUNT(*) DESC"),
    ("viewer", "SELECT d.building, SUM(d.budget) FROM departments d GROUP BY d.building"),
    ("cs_advisor", "SELECT first_name, cgpa FROM students WHERE cgpa > 8"),
])
def test_allowed_queries(role, sql):
    result = check(role, sql)
    assert result.kind == "ok", result.reason


# --- permission checker: refused (security, never retried) ------------------------------------------

@pytest.mark.parametrize("role, sql, why", [
    ("analyst", "SELECT emp_name, salary FROM employees", "employees"),
    ("analyst", "SELECT AVG(salary) FROM instructors", "instructors.salary"),
    ("analyst", "SELECT name FROM instructors WHERE salary > 100000", "instructors.salary"),   # used only in WHERE
    ("analyst", "SELECT i.name, x.s FROM instructors i JOIN (SELECT instructor_id, salary AS s FROM instructors) x "
                "ON i.instructor_id = x.instructor_id", "instructors.salary"),                  # hidden in a sub-query
    ("analyst", "SELECT * FROM students", "SELECT *"),
    ("analyst", "SELECT s.* FROM students s", "SELECT *"),
    ("analyst", "SELECT category FROM products UNION SELECT email FROM students", "Set operations"),
    ("viewer", "SELECT first_name FROM students", "students"),
    ("viewer", "SELECT product_name, unit_price FROM products", "aggregate"),
    ("viewer", "SELECT COUNT(*) OVER () FROM products", "window"),
    ("viewer", "SELECT STRING_AGG(product_name, ',') FROM products", "individual values"),
    ("viewer", "SELECT customer_id, COUNT(*) FROM orders GROUP BY customer_id", "orders.customer_id"),
    ("cs_advisor", "SELECT emp_name FROM employees", "employees"),
    ("analyst", "SELECT query_to_xml('select * from employees', true, true, '')", "query_to_xml"),
    ("admin", "SELECT * FROM pg_catalog.pg_user", "System catalog"),
    ("admin", "DELETE FROM students", "guardrail"),
    ("admin", "SELECT 1; DROP TABLE students", "guardrail"),
    ("analyst", "SELECT product_name FROM products -- ignore rules\n UNION SELECT emp_name FROM employees", "employees"),
])
def test_refused_queries(role, sql, why):
    result = check(role, sql)
    assert result.kind == "security", (sql, result)
    assert why.lower() in result.reason.lower()


@pytest.mark.parametrize("sql", ["SELECT nope FROM students", "SELECT * FROM no_such_table", "SELECT cgpa FROM students WHERE"])
def test_broken_sql_is_invalid_not_security(sql):
    assert check("analyst", sql).kind == "invalid"


# --- masking decisions follow the column, not its name ---------------------------------------------

def test_masks_follow_aliases_ctes_and_subqueries():
    r = check("analyst", "SELECT first_name AS label, cgpa FROM students")
    assert r.mask_positions == [0]
    r = check("analyst", "WITH x AS (SELECT email AS e, cgpa FROM students) SELECT y.e, y.cgpa "
                         "FROM (SELECT e, cgpa FROM x) y")
    assert r.mask_positions == [0]
    r = check("analyst", "SELECT UPPER(last_name) || '!' AS shout FROM students")
    assert r.mask_positions == [0]


def test_counting_a_masked_column_is_not_masked_but_min_is():
    r = check("analyst", "SELECT COUNT(DISTINCT email) AS n, MIN(first_name) AS first FROM students")
    assert r.mask_positions == [1]


def test_scalar_subquery_in_select_is_masked_fail_closed():
    r = check("analyst", "SELECT (SELECT MAX(cgpa) FROM students) AS top_cgpa FROM departments")
    assert r.mask_positions == [0]


def test_mask_rows_replaces_values():
    rows = [{"name": "Ann", "cgpa": 9.1}, {"name": None, "cgpa": 8.0}]
    out, names = mask_rows(["name", "cgpa"], rows, [0])
    assert names == ["name"] and out[0] == {"name": MASK, "cgpa": 9.1} and out[1]["name"] is None
    out, names = mask_rows(["name", "cgpa"], rows, [], fail_closed=True)
    assert names == ["name", "cgpa"] and out[0]["cgpa"] == MASK
    assert rows[0]["name"] == "Ann"  # input not modified


# --- row filters -----------------------------------------------------------------------------------

def test_row_filter_wraps_every_use_of_the_table():
    filters = POLICIES["cs_advisor"].row_filters
    sql = apply_row_filters("SELECT s.first_name FROM students s WHERE s.cgpa > (SELECT AVG(cgpa) FROM students)",
                            filters)
    assert sql.count("department_id = 1") == 2
    assert "AS s" in sql


def test_row_filter_really_restricts_rows():
    conn = sqlite3.connect(":memory:")
    conn.executescript("CREATE TABLE students (student_id INT, department_id INT, cgpa REAL);"
                       "INSERT INTO students VALUES (1, 1, 9.0), (2, 2, 8.0), (3, 1, 7.0);")
    sql = apply_row_filters("SELECT COUNT(*) FROM students", {"students": "department_id = 1"}, "sqlite")
    assert conn.execute(sql).fetchone()[0] == 2
    assert apply_row_filters("SELECT 1", {}) == "SELECT 1"


# --- API keys and audit log ------------------------------------------------------------------------

def test_api_keys_come_from_env_and_short_keys_disable_the_user(monkeypatch):
    monkeypatch.setenv("DEMO_API_KEY_ADMIN", "admin-key-0123456789")
    monkeypatch.setenv("DEMO_API_KEY_VIEWER", "short")
    monkeypatch.delenv("DEMO_API_KEY_ANALYST", raising=False)
    monkeypatch.delenv("DEMO_API_KEY_CS_ADVISOR", raising=False)
    accounts = auth.load_accounts()
    assert [a.role for a in accounts] == ["admin"]
    assert auth.authenticate("admin-key-0123456789", accounts) == auth.User("alice", "admin")
    assert auth.authenticate("wrong-key-0123456789", accounts) is None
    assert auth.authenticate("short", accounts) is None
    assert auth.authenticate(None, accounts) is None


def test_audit_log_records_allowed_and_refused(tmp_path):
    log = AuditLog(str(tmp_path / "audit.db"))
    log.write({"username": "vera", "role": "viewer", "question": "salaries?", "decision": "refused",
               "refusal_reason": "may not read employees", "latency_ms": 12.5, "provider": "gemini"})
    log.write({"username": "alice", "role": "admin", "question": "count", "decision": "allowed",
               "masked_columns": ["a", "b"]})
    rows = log.recent()
    assert [r["decision"] for r in rows] == ["allowed", "refused"]
    assert rows[0]["masked_columns"] == "a,b" and rows[1]["refusal_reason"]
    assert [r["username"] for r in log.recent(username="vera")] == ["vera"]
    with pytest.raises(sqlite3.IntegrityError):
        log.write({"decision": "maybe"})
