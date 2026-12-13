"""
Check the facts about the data that the privacy rules rely on.

    backend/venv/bin/python scripts/check_clinical_data.py            # PostgreSQL
    backend/venv/bin/python scripts/check_clinical_data.py --sqlite   # local copies

1. Every patient key points to an existing patient.
2. An encounter, claim, admission or ICU stay never mixes two patients (app/clinical/datasets.py, same_patient). The small-group
   guard accepts a join on these columns as "same patient", so this must really be true.
"""
from __future__ import annotations

import argparse
import sqlite3
import sys

from clinical_load_common import DATA, pg_connect
from app.clinical.datasets import DATASETS

FILES = {"synthea": DATA / "synthea.sqlite", "ehrsql": DATA / "ehrsql-2024/data/mimic_iv/mimic_iv.sqlite"}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sqlite", action="store_true")
    use_sqlite = ap.parse_args().sqlite
    pg = None if use_sqlite else pg_connect()
    bad = 0
    for name, ds in DATASETS.items():
        conn = sqlite3.connect(f"file:{FILES[name]}?mode=ro", uri=True) if use_sqlite else pg
        prefix = "" if use_sqlite else f"{name}."

        def count(sql: str) -> int:
            cur = conn.cursor()
            cur.execute(sql)
            return cur.fetchone()[0]

        key = ds.patient_keys["patients"]
        checks = {f"{t}.{c} without a patient": f"SELECT COUNT(*) FROM {prefix}{t} x LEFT JOIN {prefix}patients p ON p.{key} = x.{c} "
                                                f"WHERE p.{key} IS NULL" for t, c in ds.patient_keys.items()}
        for group in ds.same_patient:
            owner = next((t, c) for t, c in sorted(group) if (t, c) in {("encounters", "id"), ("claims", "id"), ("admissions", "hadm_id"),
                                                                        ("icustays", "stay_id")})
            for t, c in sorted(group - {owner}):
                checks[f"{t}.{c} with another patient than {owner[0]}"] = (
                    f"SELECT COUNT(*) FROM {prefix}{t} x JOIN {prefix}{owner[0]} o ON o.{owner[1]} = x.{c} "
                    f"WHERE o.{ds.patient_keys[owner[0]]} <> x.{ds.patient_keys[t]}")
        wrong = {label: n for label, sql in checks.items() if (n := count(sql))}
        bad += len(wrong)
        print(f"{name}: {len(checks)} checks, {len(wrong)} failed", wrong or "")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
