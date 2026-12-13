"""
Build backend/app/data/clinical/{synthea,ehrsql}_schema.json: what the model and the RAG table cards know about a table.

    backend/venv/bin/python scripts/build_clinical_cards.py

Descriptions are hand-written below. Value hints (common lab names, codes, units, small sets of allowed values) are read
from the data, but never from a column in PHI (direct identifiers), so no patient value can reach a prompt this way.
"""
from __future__ import annotations

import json
import sqlite3
from typing import Dict, List

from clinical_load_common import DATA, ROOT
from app.clinical.datasets import DATA_DIR
from app.clinical.synthea_schema import COLUMNS, FOREIGN_KEYS, PRIMARY_KEYS
from app.services.schema_hints import annotate_schema, collect_value_hints
from load_ehrsql import SQLITE, read_schema

DESCRIPTIONS: Dict[str, Dict[str, str]] = {
    "synthea": {
        "patients": "One row per patient: demographics (birth date, sex, race, ethnicity, marital status), home address "
                    "and contact location, income and lifetime healthcare expenses. deathdate is NULL while alive.",
        "encounters": "Every visit or appointment of a patient: clinic visits, check-ups, emergency, urgent care, hospital "
                      "(inpatient) stays, with date, provider, organization, payer and cost.",
        "conditions": "Diagnoses and health problems of patients, e.g. diabetes, hypertension, kidney disease (SNOMED codes). "
                      "start = diagnosis date; stop is NULL while the condition is active.",
        "medications": "Medicines prescribed to patients (RxNorm codes): drug name and dose in description, start and stop "
                       "dates (stop NULL = still taking it), dispenses (refills), cost, and the reason.",
        "observations": "Lab results, vital signs and survey answers: one measurement per row with LOINC code, value and units. "
                        "Use value_num for numbers (HbA1c, glucose, blood pressure, BMI, cholesterol, eGFR).",
        "procedures": "Procedures performed on patients (surgery, screening, dialysis, examinations) with dates and cost.",
        "careplans": "Care plans of patients, e.g. 'Diabetes self management plan', with start, stop and the reason.",
        "allergies": "Allergies and intolerances of patients with type, category, reaction and severity.",
        "immunizations": "Vaccinations given to patients (influenza, pneumococcal, ...), date and cost.",
        "devices": "Medical devices given to patients or implanted in them, with the unique device identifier.",
        "supplies": "Medical supplies used for a patient (test strips, dressings, ...) with quantity.",
        "imaging_studies": "Imaging studies (X-ray, CT, MRI, ultrasound): modality, body site, date. One row per image.",
        "payer_transitions": "Insurance history of a patient: which payer covered the patient from when to when.",
        "claims": "Insurance claims sent for an encounter: status, outstanding amounts, diagnoses billed.",
        "claims_transactions": "Single financial transactions (charge, payment, adjustment, transfer) of a claim.",
        "organizations": "Hospitals, clinics and practices: name, address, city, phone, revenue.",
        "providers": "Doctors and other clinicians: name, speciality, organization, city.",
        "payers": "Insurance companies and programmes (Medicare, Medicaid, Aetna, ...) with covered amounts and members.",
        "care_team": "Which provider (clinician) looks after which patient: pairs seen together in the last 24 months, with "
                     "number of visits; is_primary = 1 for the main provider.",
    },
    "ehrsql": {
        "patients": "One row per hospital patient (subject_id): gender, date of birth, date of death (NULL if alive).",
        "admissions": "Hospital stays (hadm_id): admission and discharge time, admission type and location, discharge "
                      "location, insurance, language, marital status, age at admission.",
        "d_icd_diagnoses": "Dictionary of ICD diagnosis codes: icd_code to long_title (name of the disease).",
        "d_icd_procedures": "Dictionary of ICD procedure codes: icd_code to long_title (name of the procedure).",
        "d_labitems": "Dictionary of laboratory tests: itemid to label (name of the lab test).",
        "d_items": "Dictionary of ICU chart items: itemid to label, for vital signs, input fluids and output fluids; linksto "
                   "says which event table uses the item.",
        "diagnoses_icd": "Diagnoses given to a patient during a hospital stay (ICD codes) with time.",
        "procedures_icd": "Procedures performed on a patient during a hospital stay (ICD codes) with time.",
        "labevents": "Laboratory test results of a patient (glucose, creatinine, hemoglobin, ...): value, unit and time.",
        "prescriptions": "Medicines prescribed in hospital: drug name, dose, unit, route (iv, po, ...), start and stop time.",
        "cost": "Hospital cost of each diagnosis, procedure, lab test or prescription (event_type, event_id) of a stay.",
        "chartevents": "Vital signs charted in the ICU: heart rate, blood pressure, temperature, respiratory rate, oxygen "
                       "saturation, weight, height.",
        "inputevents": "Fluids and drugs given to a patient in the ICU (intake volume): item, amount, time.",
        "outputevents": "Fluids that left the patient in the ICU (urine, drains, ...): item, volume, time.",
        "microbiologyevents": "Microbiology cultures: specimen type, test name, organism found, time.",
        "icustays": "ICU stays (stay_id) with first and last care unit, time in and time out.",
        "transfers": "Movements of a patient between wards and care units during a hospital stay (admit, transfer, discharge).",
    },
}

# Direct identifiers: never read for hints (see docs/PHI_POLICY.md)
PHI = {"synthea": {"patients": {"id", "birthdate", "ssn", "drivers", "passport", "prefix", "first", "middle", "last", "suffix",
                                "maiden", "birthplace", "address", "city", "county", "fips", "zip", "lat", "lon"},
                   "payer_transitions": {"memberid", "owner_name"}, "devices": {"udi"}},
       "ehrsql": {"patients": {"subject_id", "dob"}}}

# Most common codes of wide vocabularies, appended to the description ("code = name (unit)")
COMMON = {
    "synthea": {
        "conditions": ("Common codes", "SELECT code, description, NULL FROM conditions WHERE description LIKE '%(disorder)' "
                                       "GROUP BY code ORDER BY COUNT(DISTINCT patient) DESC LIMIT 25"),
        "observations": ("Common LOINC codes", "SELECT code, description, units FROM observations WHERE type = 'numeric' AND "
                                               "category IN ('laboratory', 'vital-signs') GROUP BY code "
                                               "ORDER BY COUNT(DISTINCT patient) DESC LIMIT 32"),
        "medications": ("Common medicines", "SELECT description, NULL, NULL FROM medications GROUP BY description "
                                            "ORDER BY COUNT(DISTINCT patient) DESC LIMIT 15"),
    },
    "ehrsql": {
        "d_labitems": ("Common lab names", "SELECT label, NULL, MAX(valueuom) FROM labevents JOIN d_labitems USING (itemid) "
                                           "GROUP BY label ORDER BY COUNT(*) DESC LIMIT 25"),
        "d_items": ("Vital sign labels", "SELECT label, NULL, MAX(valueuom) FROM chartevents JOIN d_items USING (itemid) "
                                         "GROUP BY label ORDER BY COUNT(*) DESC LIMIT 10"),
        "prescriptions": ("Common drugs", "SELECT drug, NULL, NULL FROM prescriptions GROUP BY drug ORDER BY COUNT(*) DESC LIMIT 15"),
    },
}


def base_schema(columns, keys, fks) -> Dict[str, Dict]:
    schema = {}
    for t, cols in columns.items():
        links = [f for f in fks if f[0] == t]
        schema[t] = {"columns": [c for c, _ in cols], "detailed_columns": [f"{c} {k}" for c, k in cols],
                     "foreign_keys": [f"['{c}'] -> {r}.['{rc}']" for _, c, r, rc in links],
                     "primary_keys": list(keys.get(t) or []),
                     "foreign_keys_struct": [{"columns": [c], "ref_table": r, "ref_columns": [rc]} for _, c, r, rc in links]}
    return schema


def build(name: str, conn: sqlite3.Connection, columns, keys, fks) -> Dict[str, Dict]:
    schema = base_schema(columns, keys, fks)
    hints = collect_value_hints(schema, lambda sql: conn.execute(sql).fetchall(), max_values=12, max_len=60)
    for table, cols in PHI[name].items():
        for c in cols:
            hints.get(table, {}).pop(c, None)
    for t in list(hints):  # codes and free text of one or two values say nothing useful
        hints[t] = {c: v for c, v in hints[t].items() if not c.endswith(("id", "ref1", "ref2", "ref3", "ref4", "_code", "_payer", "chargeid"))
                    and not c.startswith(("diagnosis", "modifier", "sop_"))}
    descriptions = dict(DESCRIPTIONS[name])
    for table, (label, sql) in COMMON[name].items():
        items: List[str] = []
        for a, b, unit in conn.execute(sql):
            items.append(f"{a}{f' = {b}' if b else ''}{f' ({unit})' if unit else ''}")
        descriptions[table] += f" {label}: {'; '.join(items)}."
    missing = set(schema) - set(descriptions)
    if missing:
        raise SystemExit(f"{name}: no description for {sorted(missing)}")
    return annotate_schema(schema, descriptions, hints)


def main() -> None:
    (ROOT / "backend/app/data/clinical").mkdir(parents=True, exist_ok=True)
    ehr = sqlite3.connect(f"file:{SQLITE}?mode=ro", uri=True)
    cols, keys, _, fks = read_schema(ehr)
    sources = {"ehrsql": (ehr, cols, keys, fks),
               "synthea": (sqlite3.connect(f"file:{DATA / 'synthea.sqlite'}?mode=ro", uri=True), COLUMNS, PRIMARY_KEYS, FOREIGN_KEYS)}
    for name, (conn, c, k, f) in sources.items():
        schema = build(name, conn, c, k, f)
        with open(f"{DATA_DIR}/{name}_schema.json", "w", encoding="utf-8") as out:
            json.dump(schema, out, indent=1, ensure_ascii=False)
        print(name, len(schema), "tables,", sum(len(v["columns"]) for v in schema.values()), "columns,",
              sum(len(v["foreign_keys_struct"]) for v in schema.values()), "foreign keys")


if __name__ == "__main__":
    main()
