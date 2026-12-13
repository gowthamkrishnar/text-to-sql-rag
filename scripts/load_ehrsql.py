"""
Load the EHRSQL 2024 database (17 tables, MIMIC-IV demo) into PostgreSQL schema `ehrsql`.

    backend/venv/bin/python scripts/load_ehrsql.py            # docker compose up -d postgres first
    backend/venv/bin/python scripts/load_ehrsql.py --download # fetch the repository first if it is missing

The SQLite file itself is never changed: the benchmark runs on it exactly as shipped (opened read-only).
Column types, primary keys and foreign keys come from the file's own CREATE TABLE statements.
"""
from __future__ import annotations

import argparse
import io
import sqlite3
import tarfile
import urllib.request

from clinical_load_common import DATA, add_foreign_keys, add_indexes, copy_rows, ddl, grant_reader, pg_connect, report

REPO = DATA / "ehrsql-2024"
SQLITE = REPO / "data" / "mimic_iv" / "mimic_iv.sqlite"
URL = "https://codeload.github.com/glee4810/ehrsql-2024/tar.gz/refs/heads/master"
TYPES = {"INT": "INTEGER", "DOUBLE PRECISION": "DOUBLE PRECISION", "TIMESTAMP(0)": "TIMESTAMP"}


def download() -> None:
    if SQLITE.exists():
        return
    print("Downloading", URL)
    with urllib.request.urlopen(URL, timeout=300) as resp:  # noqa: S310 (fixed https URL)
        archive = tarfile.open(fileobj=io.BytesIO(resp.read()))
    for m in archive.getmembers():
        m.name = m.name.partition("/")[2]   # drop the top folder
        if m.name:
            archive.extract(m, REPO, filter="data")


def read_schema(src: sqlite3.Connection):
    tables = [r[0] for r in src.execute("SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY rowid")]
    columns, keys, fks = {}, {}, []
    for t in tables:
        info = src.execute(f"PRAGMA table_info({t})").fetchall()
        columns[t] = [(c[1], TYPES.get(c[2].upper(), "TEXT")) for c in info]
        keys[t] = [c[1] for c in sorted(info, key=lambda c: c[5]) if c[5]]
        fks += [(t, fk[3], fk[2], fk[4]) for fk in src.execute(f"PRAGMA foreign_key_list({t})")]
    unique = [(t, c) for t in tables for c in ("subject_id", "hadm_id", "icd_code", "itemid", "stay_id")
              if any(ix[2] and [r[2] for r in src.execute(f"PRAGMA index_info('{ix[1]}')")] == [c]
                     for ix in src.execute(f"PRAGMA index_list({t})"))]
    return columns, keys, unique, fks


def main() -> None:
    src = sqlite3.connect(f"file:{SQLITE}?mode=ro", uri=True)
    columns, keys, unique, fks = read_schema(src)
    conn = pg_connect()
    with conn:
        with conn.cursor() as cur:
            for stmt in ddl("ehrsql", columns, keys):
                cur.execute(stmt)
            for t, c in unique:  # foreign keys need a unique target
                cur.execute(f"ALTER TABLE ehrsql.{t} ADD UNIQUE ({c})")
            for t, cols in columns.items():
                names = [c for c, _ in cols]
                copy_rows(cur, "ehrsql", t, names, src.execute(f"SELECT {', '.join(names)} FROM {t}"))
        # cost.event_id points to four different tables depending on cost.event_type. A relational foreign key cannot
        # express that, so those 4 of the 25 links are left out (the table card still explains them).
        poly = [f for f in fks if f[:2] == ("cost", "event_id")]
        added, skipped = add_foreign_keys(conn, "ehrsql", [f for f in fks if f not in poly])
        skipped += [f"cost.event_id -> {f[2]}.{f[3]}: depends on cost.event_type, not expressible" for f in poly]
        add_indexes(conn, "ehrsql", [(t, [c]) for t, cols in columns.items() for c, _ in cols
                                     if c in ("subject_id", "hadm_id", "itemid", "stay_id", "icd_code")])
        grant_reader(conn, "ehrsql")
        report(conn, "ehrsql", columns)
    print(f"Foreign keys: {added} added, {len(skipped)} skipped")
    for s in skipped:
        print("  skipped:", s)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--download", action="store_true")
    if ap.parse_args().download:
        download()
    main()
