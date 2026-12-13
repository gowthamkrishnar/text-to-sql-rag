"""
Load the unrelated Spider databases of the scale test into PostgreSQL, one schema per database.

    backend/venv/bin/python scripts/load_distractors.py --tables 210      # needs datasets/spider/ (see datasets/README.md)
    backend/venv/bin/python scripts/load_distractors.py --drop

The scale test itself only needs their table descriptions, because all questions are about EHRSQL; a query that uses a distractor
table is wrong in any case. This script is for trying the crowded database by hand. The app's logins get no rights on it.
"""
from __future__ import annotations

import argparse
import re
import sqlite3

from clinical_load_common import ROOT, copy_rows, pg_connect


def main() -> None:
    import sys

    sys.path.append(str(ROOT))
    from psycopg2 import sql

    from evals.clinical.catalog import SPIDER, catalog

    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--tables", type=int, default=210)
    ap.add_argument("--drop", action="store_true")
    a = ap.parse_args()
    schemas = sorted({t.split(".")[0] for t in catalog(a.tables)} - {"ehrsql", "synthea"})
    conn = pg_connect()
    total = 0
    with conn, conn.cursor() as cur:
        for name in schemas:
            assert re.fullmatch(r"\w+", name)
            cur.execute(sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(sql.Identifier(name)))
            if a.drop:
                continue
            cur.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(name)))
            path = next(p for p in (SPIDER / "database").glob("*/*.sqlite") if p.stem.lower() == name)
            src = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
            src.text_factory = lambda b: b.decode(errors="replace").replace("\x00", "")
            for (t,) in src.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'").fetchall():
                table = re.sub(r"\W", "_", t.lower())
                cols = [re.sub(r"\W", "_", c[1].lower()) for c in src.execute(f'PRAGMA table_info("{t}")')]
                cur.execute(f'CREATE TABLE "{name}"."{table}" ({", ".join(chr(34) + c + chr(34) + " TEXT" for c in cols)})')
                copy_rows(cur, f'"{name}"', f'"{table}"', cols, src.execute(f'SELECT * FROM "{t}" LIMIT 5000'))
                total += 1
    print(f"{'dropped' if a.drop else 'loaded'} {len(schemas)} schemas" + ("" if a.drop else f", {total} tables"))


if __name__ == "__main__":
    main()
