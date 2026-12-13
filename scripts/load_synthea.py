"""
Load the Synthea CSV files (scripts/generate_synthea.sh) into PostgreSQL schema `synthea`.

    backend/venv/bin/python scripts/load_synthea.py                    # PostgreSQL (docker compose up -d postgres first)
    backend/venv/bin/python scripts/load_synthea.py --sqlite           # local SQLite copy, used by the offline tests

Merges the `cardio` and `general` runs. Organisations, providers and payers appear in both runs with the same id and are
kept once (their activity counters are added up). Also derives observations.value_num and the care_team table.
"""
from __future__ import annotations

import argparse
import csv
import json
from typing import Dict, Iterator, List

from clinical_load_common import (DATA, add_foreign_keys, add_indexes, copy_rows, ddl, grant_reader, pg_connect, report,
                                  sqlite_create, sqlite_insert)
from app.clinical.synthea_schema import (CARE_TEAM_SQL, COLUMNS, DERIVED, FOREIGN_KEYS, INDEXES, PRIMARY_KEYS)

SOURCE = DATA / "synthea"
RUNS = ("cardio", "general")
SQLITE_PATH = DATA / "synthea.sqlite"
SHARED = {"organizations", "providers", "payers"}
# Counters that describe one run's activity: summed when the same organisation/provider/payer is in both runs
SUMMED = {"organizations": {"revenue", "utilization"}, "providers": {"encounters", "procedures"},
          "payers": {"amount_covered", "amount_uncovered", "revenue", "covered_encounters", "uncovered_encounters",
                     "covered_medications", "uncovered_medications", "covered_procedures", "uncovered_procedures",
                     "covered_immunizations", "uncovered_immunizations", "unique_customers", "member_months"}}


def convert(value: str, kind: str):
    if value is None or value == "":
        return None
    if kind == "INTEGER":
        return int(float(value))
    if kind == "DOUBLE PRECISION":
        return float(value)
    if kind == "DATE":
        return value[:10]
    if kind == "TIMESTAMP":
        return value.replace("T", " ").rstrip("Z") if len(value) > 10 else f"{value} 00:00:00"
    return value


def read_csv(table: str, run: str) -> Iterator[List]:
    with open(SOURCE / run / "csv" / f"{table}.csv", newline="", encoding="utf-8") as f:
        for raw in csv.DictReader(f):
            row = {k.lower(): v for k, v in raw.items()}
            if table == "observations":
                row["value_num"] = row["value"] if row.get("type") == "numeric" else None
            yield [convert(row.get(c), t) for c, t in COLUMNS[table]]


def rows_of(table: str) -> Iterator[List]:
    if table not in SHARED:
        for run in RUNS:
            yield from read_csv(table, run)
        return
    names = [c for c, _ in COLUMNS[table]]
    merged: Dict[str, List] = {}
    for run in RUNS:
        for row in read_csv(table, run):
            old = merged.setdefault(row[0], row)
            if old is not row:
                for i, c in enumerate(names):
                    if c in SUMMED[table]:
                        old[i] = (old[i] or 0) + (row[i] or 0)
    yield from merged.values()


def load_postgres() -> None:
    conn = pg_connect()
    with conn:
        with conn.cursor() as cur:
            for stmt in ddl("synthea", COLUMNS, PRIMARY_KEYS):
                cur.execute(stmt)
            for table, cols in COLUMNS.items():
                if table not in DERIVED:
                    copy_rows(cur, "synthea", table, [c for c, _ in cols], rows_of(table))
            cur.execute("INSERT INTO synthea.care_team " + CARE_TEAM_SQL.format(schema="synthea."))
        added, skipped = add_foreign_keys(conn, "synthea", FOREIGN_KEYS)
        add_indexes(conn, "synthea", INDEXES)
        grant_reader(conn, "synthea")
        report(conn, "synthea", COLUMNS)
    print(f"Foreign keys: {added} added, {len(skipped)} skipped")
    for s in skipped:
        print("  skipped:", s)


def load_sqlite() -> None:
    conn = sqlite_create(SQLITE_PATH, COLUMNS, PRIMARY_KEYS)
    counts = {}
    for table, cols in COLUMNS.items():
        if table not in DERIVED:
            counts[table] = sqlite_insert(conn, table, [c for c, _ in cols], rows_of(table))
    counts["care_team"] = conn.execute("INSERT INTO care_team " + CARE_TEAM_SQL.format(schema="")).rowcount
    for table, cols in INDEXES:
        conn.execute(f"CREATE INDEX ix_{table}_{'_'.join(cols)} ON {table} ({', '.join(cols)})")
    broken = {}
    for t, c, ref, rc in FOREIGN_KEYS:
        n = conn.execute(f"SELECT COUNT(*) FROM {t} WHERE {c} IS NOT NULL AND {c} NOT IN (SELECT {rc} FROM {ref})").fetchone()[0]
        if n:
            broken[f"{t}.{c} -> {ref}.{rc}"] = n
    conn.execute("ANALYZE")
    conn.commit()
    print(json.dumps({"tables": len(counts), "rows": counts, "foreign_keys_not_satisfied": broken}, indent=1))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--sqlite", action="store_true", help="build datasets/clinical/synthea.sqlite instead")
    load_sqlite() if ap.parse_args().sqlite else load_postgres()
