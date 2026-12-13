"""Shared helpers of the clinical loaders: connections, DDL, COPY, keys and grants (PostgreSQL) and SQLite copies."""
from __future__ import annotations

import csv
import io
import os
import sqlite3
import sys
from pathlib import Path
from typing import Dict, Iterable, List, Sequence, Tuple

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "datasets" / "clinical"
sys.path.insert(0, str(ROOT / "backend"))

Columns = Dict[str, List[Tuple[str, str]]]


def pg_connect():
    """Main (owner) login from .env, used only for loading. The app reads the data as clinical_reader."""
    import psycopg2
    from dotenv import load_dotenv

    load_dotenv(ROOT / ".env")
    env = os.environ
    host = env.get("POSTGRES_SERVER", "localhost")
    host = "localhost" if host == "postgres" else host      # "postgres" is the name inside Docker; this runs outside
    return psycopg2.connect(host=host, port=env.get("POSTGRES_PORT", "5432"),
                            dbname=env.get("POSTGRES_DB", "text2sql_db"), user=env.get("POSTGRES_USER", "postgres"),
                            password=env.get("POSTGRES_PASSWORD", "postgrespassword"))


def ddl(schema: str, columns: Columns, keys: Dict[str, List[str]]) -> List[str]:
    """CREATE statements. Running the loader again drops and rebuilds only this schema."""
    out = [f"DROP SCHEMA IF EXISTS {schema} CASCADE", f"CREATE SCHEMA {schema}"]
    for table, cols in columns.items():
        body = [f'"{c}" {t}' for c, t in cols]
        if keys.get(table):
            body.append("PRIMARY KEY (" + ", ".join(f'"{c}"' for c in keys[table]) + ")")
        out.append(f"CREATE TABLE {schema}.{table} ({', '.join(body)})")
    return out


def copy_rows(cur, schema: str, table: str, cols: Sequence[str], rows: Iterable[Sequence]) -> int:
    """Stream rows with COPY. None becomes SQL NULL (an empty, unquoted CSV field)."""
    n, buf = 0, io.StringIO()
    writer = csv.writer(buf)
    names = ", ".join(f'"{c}"' for c in cols)
    sql = f"COPY {schema}.{table} ({names}) FROM STDIN WITH (FORMAT csv)"

    def flush():
        buf.seek(0)
        cur.copy_expert(sql, buf)
        buf.seek(0)
        buf.truncate()

    for row in rows:
        writer.writerow(["" if v is None else v for v in row])
        n += 1
        if n % 50000 == 0:
            flush()
    flush()
    return n


def add_foreign_keys(conn, schema: str, fks: Iterable[Tuple[str, str, str, str]]) -> Tuple[int, List[str]]:
    """Add each foreign key; one the data does not satisfy is skipped and reported, never forced."""
    import psycopg2

    added, skipped = 0, []
    with conn.cursor() as cur:
        for i, (table, col, ref, ref_col) in enumerate(fks):
            cur.execute("SAVEPOINT fk")
            try:
                cur.execute(f'ALTER TABLE {schema}.{table} ADD CONSTRAINT fk_{table}_{col}_{i} '
                            f'FOREIGN KEY ("{col}") REFERENCES {schema}.{ref} ("{ref_col}")')
                added += 1
            except psycopg2.Error as exc:
                cur.execute("ROLLBACK TO SAVEPOINT fk")
                skipped.append(f"{table}.{col} -> {ref}.{ref_col}: {str(exc).splitlines()[0]}")
    return added, skipped


def add_indexes(conn, schema: str, indexes: Iterable[Tuple[str, List[str]]]) -> None:
    with conn.cursor() as cur:
        for table, cols in indexes:
            cur.execute(f"CREATE INDEX IF NOT EXISTS ix_{table}_{'_'.join(cols)} ON {schema}.{table} "
                        f"({', '.join(chr(34) + c + chr(34) for c in cols)})")


def grant_reader(conn, schema: str) -> None:
    """
    `clinical_reader` is the only login that may read clinical data, and it can read nothing else. The login of the old,
    role-less API (text2sql_reader) gets no rights here, so that API cannot be used to walk around the role rules.
    """
    from psycopg2 import sql

    user = os.environ.get("CLINICAL_READER_USER", "clinical_reader")
    password = os.environ.get("CLINICAL_READER_PASSWORD", "clinicalreaderpassword")
    role = sql.Identifier(user)
    with conn.cursor() as cur:
        cur.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (user,))
        if cur.fetchone() is None:
            cur.execute(sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(role, sql.Literal(password)))
        cur.execute(sql.SQL("ALTER ROLE {} SET default_transaction_read_only = on").format(role))
        cur.execute(sql.SQL("REVOKE ALL ON SCHEMA {} FROM PUBLIC").format(sql.Identifier(schema)))
        cur.execute(sql.SQL("GRANT USAGE ON SCHEMA {} TO {}").format(sql.Identifier(schema), role))
        cur.execute(sql.SQL("GRANT SELECT ON ALL TABLES IN SCHEMA {} TO {}").format(sql.Identifier(schema), role))


def report(conn, schema: str, tables: Iterable[str]) -> Dict[str, int]:
    counts = {}
    with conn.cursor() as cur:
        for t in tables:
            cur.execute(f"SELECT COUNT(*) FROM {schema}.{t}")
            counts[t] = cur.fetchone()[0]
        cur.execute("ANALYZE")
        cur.execute("SELECT table_schema, COUNT(*) FROM information_schema.tables WHERE table_schema IN "
                    "('ehrsql', 'synthea') AND table_type = 'BASE TABLE' GROUP BY 1 ORDER BY 1")
        per_schema = dict(cur.fetchall())
    for t, n in counts.items():
        print(f"  {schema}.{t:<22} {n:>9,} rows")
    print("Tables per clinical schema:", per_schema, "total:", sum(per_schema.values()))
    return counts


def sqlite_create(path: Path, columns: Columns, keys: Dict[str, List[str]]) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        path.unlink()
    conn = sqlite3.connect(path)
    for stmt in ddl("x", columns, keys)[2:]:
        conn.execute(stmt.replace("CREATE TABLE x.", "CREATE TABLE "))
    return conn


def sqlite_insert(conn, table: str, cols: Sequence[str], rows: Iterable[Sequence]) -> int:
    marks = ",".join("?" * len(cols))
    names = ", ".join(f'"{c}"' for c in cols)
    cur = conn.executemany(f"INSERT INTO {table} ({names}) VALUES ({marks})", rows)
    return cur.rowcount
