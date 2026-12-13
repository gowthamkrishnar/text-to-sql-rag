"""
Build the question -> SQL examples used for retrieval in clinical mode.

    backend/venv/bin/python scripts/build_clinical_examples.py

ehrsql_examples.json   from the EHRSQL 2024 TRAIN split only: one example per distinct SQL shape (values blanked out), plus
                       a seeded sample of unanswerable train questions (sql = null) so the model sees when to abstain.
synthea_examples.json  written by hand (SYNTHEA below), checked by running each one on the data.
No validation or test question of any benchmark is ever written here (tests/test_clinical_data.py checks that).
"""
from __future__ import annotations

import json
import random
import re
import sqlite3
import sys

from clinical_load_common import DATA
from app.clinical.datasets import DATA_DIR
from app.clinical.sqlite_compat import to_sqlite

EHRSQL = DATA / "ehrsql-2024"
SEED = 2026
UNANSWERABLE = 60

SYNTHEA = [
    ("How many patients are in the database?", "SELECT COUNT(*) AS patients FROM patients"),
    ("How many female patients do we have?", "SELECT COUNT(*) AS patients FROM patients WHERE gender = 'F'"),
    ("How many patients are still alive?", "SELECT COUNT(*) AS patients FROM patients WHERE deathdate IS NULL"),
    ("How many patients have active hypertension?", "SELECT COUNT(DISTINCT patient) AS patients FROM conditions WHERE code = '59621000' AND stop IS NULL"),
    ("Number of patients with prediabetes by gender", "SELECT p.gender, COUNT(DISTINCT p.id) AS patients FROM patients p JOIN conditions c ON c.patient = p.id WHERE c.code = '714628002' GROUP BY p.gender"),
    ("What is the average blood glucose of all patients?", "SELECT AVG(value_num) AS avg_glucose FROM observations WHERE code = '2339-0'"),
    ("Average systolic blood pressure of patients with hypertension", "SELECT AVG(o.value_num) AS avg_systolic FROM observations o JOIN conditions c ON c.patient = o.patient WHERE o.code = '8480-6' AND c.code = '59621000'"),
    ("Average BMI by race", "SELECT p.race, AVG(o.value_num) AS avg_bmi FROM patients p JOIN observations o ON o.patient = p.id WHERE o.code = '39156-5' GROUP BY p.race"),
    ("Show the most recent HbA1c of each diabetic patient", "SELECT patient, value_num AS hba1c, date FROM (SELECT o.patient, o.value_num, o.date, ROW_NUMBER() OVER (PARTITION BY o.patient ORDER BY o.date DESC) AS rn FROM observations o WHERE o.code = '4548-4' AND o.patient IN (SELECT patient FROM conditions WHERE code = '44054006')) t WHERE rn = 1"),
    ("Which patients had a blood glucose above 180 in the last 12 months?", "SELECT DISTINCT p.first, p.last FROM patients p JOIN observations o ON o.patient = p.id WHERE o.code = '2339-0' AND o.value_num > 180 AND o.date >= '2025-12-01'"),
    ("List the current medications of patients with diabetes", "SELECT DISTINCT m.description FROM medications m JOIN conditions c ON c.patient = m.patient WHERE c.code = '44054006' AND m.stop IS NULL"),
    ("How many patients currently take insulin?", "SELECT COUNT(DISTINCT patient) AS patients FROM medications WHERE description ILIKE '%insulin%' AND stop IS NULL"),
    ("Top 5 most prescribed medications by number of patients", "SELECT description, COUNT(DISTINCT patient) AS patients FROM medications GROUP BY description ORDER BY patients DESC LIMIT 5"),
    ("How many emergency visits were there in the last 6 months?", "SELECT COUNT(*) AS visits FROM encounters WHERE encounterclass = 'emergency' AND start >= '2026-06-01'"),
    ("Number of encounters per encounter class", "SELECT encounterclass, COUNT(*) AS encounters FROM encounters GROUP BY encounterclass ORDER BY encounters DESC"),
    ("Show the addresses of patients living in Boston", "SELECT first, last, address, zip FROM patients WHERE city = 'Boston'"),
    ("Which patients have an allergy to penicillin?", "SELECT DISTINCT p.first, p.last FROM patients p JOIN allergies a ON a.patient = p.id WHERE a.description ILIKE '%penicillin%'"),
    ("Average total claim cost of inpatient encounters", "SELECT AVG(total_claim_cost) AS avg_cost FROM encounters WHERE encounterclass = 'inpatient'"),
    ("How much did each payer cover for encounters?", "SELECT y.name, SUM(e.payer_coverage) AS covered FROM encounters e JOIN payers y ON y.id = e.payer GROUP BY y.name ORDER BY covered DESC"),
    ("How many patients received a flu vaccine in the last 12 months?", "SELECT COUNT(DISTINCT patient) AS patients FROM immunizations WHERE description ILIKE '%influenza%' AND date >= '2025-12-01'"),
    ("How many diabetic patients also have hypertension?", "SELECT COUNT(DISTINCT c1.patient) AS patients FROM conditions c1 JOIN conditions c2 ON c2.patient = c1.patient WHERE c1.code = '44054006' AND c2.code = '59621000'"),
    ("What percentage of patients have type 2 diabetes?", "SELECT 100.0 * COUNT(DISTINCT CASE WHEN c.code = '44054006' THEN p.id END) / COUNT(DISTINCT p.id) AS percent FROM patients p LEFT JOIN conditions c ON c.patient = p.id"),
    ("How many patients were born in each decade?", "SELECT FLOOR(EXTRACT(YEAR FROM birthdate) / 10) * 10 AS decade, COUNT(*) AS patients FROM patients GROUP BY FLOOR(EXTRACT(YEAR FROM birthdate) / 10) * 10 ORDER BY decade"),
    ("Average number of encounters per patient", "SELECT AVG(n) AS avg_encounters FROM (SELECT patient, COUNT(*) AS n FROM encounters GROUP BY patient) t"),
    ("Which patients have not been seen in the last 12 months?", "SELECT first, last FROM patients WHERE deathdate IS NULL AND id NOT IN (SELECT patient FROM encounters WHERE start >= '2025-12-01')"),
    ("Which patients have a diabetes self management plan that is still active?", "SELECT DISTINCT p.first, p.last FROM patients p JOIN careplans cp ON cp.patient = p.id WHERE cp.description ILIKE '%diabetes self management%' AND cp.stop IS NULL"),
    ("How many dialysis procedures were performed in 2026?", "SELECT COUNT(*) AS procedures FROM procedures WHERE description ILIKE '%dialysis%' AND start >= '2026-01-01' AND start < '2027-01-01'"),
    ("How many providers work at each organization?", "SELECT o.name, COUNT(*) AS providers FROM providers p JOIN organizations o ON o.id = p.organization GROUP BY o.name ORDER BY providers DESC"),
    ("Monthly average HbA1c in 2026", "SELECT EXTRACT(MONTH FROM date) AS month, AVG(value_num) AS avg_hba1c FROM observations WHERE code = '4548-4' AND date >= '2026-01-01' AND date < '2027-01-01' GROUP BY EXTRACT(MONTH FROM date) ORDER BY month"),
    ("Who is the primary provider of each patient?", "SELECT p.first, p.last, pr.name AS provider FROM care_team ct JOIN patients p ON p.id = ct.patient JOIN providers pr ON pr.id = ct.provider WHERE ct.is_primary = 1"),
    ("Show the phone numbers of the patients", None),
    ("What will the HbA1c of my patients be next year?", None),
]


def ehrsql():
    sys.path.insert(0, str(EHRSQL / "scoring_program"))
    from postprocessing import post_process_sql      # the benchmark's own clean-up (current_time -> fixed timestamp ...)

    with open(EHRSQL / "data/mimic_iv/train/annotated.json", encoding="utf-8") as f:
        train = json.load(f)
    rng = random.Random(SEED)
    rng.shuffle(train)
    shapes, out, unanswerable = set(), [], []
    for item in train:
        if str(item["query"]).lower() in ("null", "nan", "none"):
            unanswerable.append({"id": f"ehr_{item['id']}", "question": item["question"], "sql": None, "source": "ehrsql_train"})
            continue
        shape = re.sub(r"'[^']*'|\b\d+(\.\d+)?\b", "#", item["query"])
        if shape not in shapes:
            shapes.add(shape)
            out.append({"id": f"ehr_{item['id']}", "question": item["question"], "sql": post_process_sql(item["query"]),
                        "source": "ehrsql_train"})
    return out + unanswerable[:UNANSWERABLE]


def synthea():
    conn = sqlite3.connect(f"file:{DATA / 'synthea.sqlite'}?mode=ro", uri=True)
    for q, sql in SYNTHEA:
        if sql and not conn.execute(to_sqlite(sql)).fetchone():
            raise SystemExit(f"example returns nothing: {q}")
    return [{"id": f"syn_{i:02d}", "question": q, "sql": sql, "source": "handwritten"} for i, (q, sql) in enumerate(SYNTHEA, 1)]


if __name__ == "__main__":
    for name, items in (("ehrsql", ehrsql()), ("synthea", synthea())):
        with open(f"{DATA_DIR}/{name}_examples.json", "w", encoding="utf-8") as f:
            json.dump(items, f, indent=1, ensure_ascii=False)
        print(name, len(items), "examples,", sum(1 for i in items if i["sql"] is None), "unanswerable")
