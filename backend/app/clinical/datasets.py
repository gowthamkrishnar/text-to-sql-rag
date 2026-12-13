"""
The two clinical datasets and the facts the rest of the code needs about them.

Everything security-relevant here is plain data read by deterministic code (app/security/small_cells.py,
row_filters.py), never by the model:
  patient_keys   which column says whose row it is, for every patient-linked table. A table that is missing here holds no
                 patient data (dictionaries, organisations, payers ...).
  same_patient   groups of ID columns where an equal value implies the same patient (an encounter belongs to one patient).
                 Verified on the data by scripts/check_clinical_data.py; used to recognise safe joins.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any, Dict, FrozenSet, List, Tuple

DATA_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "data", "clinical"))

_SYNTHEA_ENCOUNTER_TABLES = ("conditions", "medications", "observations", "procedures", "careplans", "allergies",
                             "immunizations", "devices", "supplies", "imaging_studies")
_EHR_HADM = ("admissions", "diagnoses_icd", "procedures_icd", "labevents", "prescriptions", "cost", "chartevents",
             "inputevents", "outputevents", "microbiologyevents", "icustays", "transfers")
_EHR_STAY = ("icustays", "chartevents", "inputevents", "outputevents")


@dataclass(frozen=True)
class Dataset:
    name: str                                   # also the PostgreSQL schema name
    title: str
    current_date: str                           # "today" for relative questions; the data is a fixed snapshot
    patient_keys: Dict[str, str]
    same_patient: Tuple[FrozenSet[Tuple[str, str]], ...]
    notes: str                                  # facts about the data that the model cannot guess from the schema
    tables: Tuple[str, ...] = field(default=())


SYNTHEA = Dataset(
    name="synthea",
    title="Synthea (synthetic outpatients, Massachusetts)",
    current_date="2026-12-01",
    patient_keys={"patients": "id", **{t: "patient" for t in _SYNTHEA_ENCOUNTER_TABLES}, "encounters": "patient",
                  "payer_transitions": "patient", "care_team": "patient", "claims": "patientid",
                  "claims_transactions": "patientid"},
    same_patient=(
        frozenset({("encounters", "id"), ("claims", "appointmentid"), ("claims_transactions", "appointmentid"),
                   *((t, "encounter") for t in _SYNTHEA_ENCOUNTER_TABLES)}),
        frozenset({("claims", "id"), ("claims_transactions", "claimid")}),
    ),
    notes=(
        "Today is 2026-12-01. Write dates as literals, for example 'in the last 6 months' is date >= '2026-06-01' and "
        "'in the last 12 months' is date >= '2025-12-01'.\n"
        "- Labs and vital signs are rows of observations: filter by LOINC code and average value_num (numeric). "
        "HbA1c is code '4548-4', blood glucose '2339-0', systolic blood pressure '8480-6', diastolic '8462-4', BMI "
        "'39156-5', LDL cholesterol '18262-6', eGFR '33914-3'.\n"
        "- Diagnoses are rows of conditions (SNOMED codes): type 2 diabetes is code '44054006', hypertension '59621000', "
        "prediabetes '714628002'. A condition is active when stop IS NULL; a medication is current when stop IS NULL.\n"
        "- A patient can have many rows in conditions, medications, encounters and observations: count people with "
        "COUNT(DISTINCT patient).\n"
        "- patient columns join to patients.id, encounter columns to encounters.id, provider columns to providers.id. "
        "Join patient tables on the patient column.\n"
        "- A living patient has deathdate IS NULL. Filter medication names with ILIKE, e.g. description ILIKE '%metformin%'."
    ),
)

EHRSQL = Dataset(
    name="ehrsql",
    title="EHRSQL 2024 (MIMIC-IV demo, hospital and ICU stays)",
    current_date="2100-12-31",
    patient_keys={"patients": "subject_id", **{t: "subject_id" for t in _EHR_HADM}},
    same_patient=(frozenset((t, "hadm_id") for t in _EHR_HADM), frozenset((t, "stay_id") for t in _EHR_STAY)),
    # From the benchmark's README and its TRAIN split only (never from valid/test).
    notes=(
        "The current time is '2100-12-31 23:59:00'. 'This year' is 2100, 'last year' is 2099, 'this month' is 2100-12.\n"
        "- All text values are lower case. Labels in d_items, d_labitems and the ICD dictionaries must match exactly.\n"
        "- A patient's current hospital visit is the admission with dischtime IS NULL; first/last visit is by admittime.\n"
        "- subject_id = a patient, hadm_id = one hospital stay, stay_id = one ICU stay.\n"
        "- Vital signs are in chartevents (d_items.linksto = 'chartevents'), fluids in inputevents and outputevents, "
        "lab results in labevents (labels in d_labitems).\n"
        "- For yes/no questions return COUNT(*) > 0. For 'top N most frequent' rank with DENSE_RANK() over the count and "
        "keep ranks <= N. Return only the column that was asked for, without counts or ids.\n"
        "- 'How is <drug> taken / administered?' asks for the route in prescriptions. 'What does <X> cost?' asks for the cost "
        "table.\n"
        "- 'Stayed in / careunit / ward <name>' means transfers.careunit.\n"
        "- For the first or last item, lab test or drug, several rows can share that time: return all distinct ones.\n"
        "- cost.event_id is the row_id in the table named by cost.event_type."
    ),
)

DATASETS: Dict[str, Dataset] = {"synthea": SYNTHEA, "ehrsql": EHRSQL}


def get_dataset(name: str) -> Dataset:
    try:
        return DATASETS[name]
    except KeyError:
        raise ValueError(f"Unknown dataset '{name}'. Use one of: {', '.join(DATASETS)}.") from None


@lru_cache(maxsize=None)
def _schema_json(name: str) -> str:
    with open(os.path.join(DATA_DIR, f"{name}_schema.json"), encoding="utf-8") as f:
        return f.read()


def load_schema(name: str) -> Dict[str, Dict[str, Any]]:
    """Tables, columns, keys, descriptions and value hints: what the prompt and the RAG table cards are built from.
    Built by scripts/build_clinical_cards.py; contains no patient data."""
    get_dataset(name)
    return json.loads(_schema_json(name))


def load_examples(name: str) -> List[Dict[str, Any]]:
    """Question -> SQL pairs for retrieval. EHRSQL: train split only. Synthea: written by hand, none used in a test set."""
    get_dataset(name)
    with open(os.path.join(DATA_DIR, f"{name}_examples.json"), encoding="utf-8") as f:
        return json.load(f)
