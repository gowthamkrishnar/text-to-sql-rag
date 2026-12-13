# The clinical data in plain English

Two schemas in one PostgreSQL database. **36 tables in total: 17 in `ehrsql`, 19 in `synthea`** (18 from Synthea plus our own
`care_team`). Sources and licences: `docs/DATA_SOURCES.md`.

## Words you need

| Word | Meaning |
|---|---|
| **Encounter** | One contact between a patient and the health system: a check-up, an emergency visit, a hospital stay. |
| **Admission** | A stay in a hospital, from arriving (admit time) to leaving (discharge time). In `ehrsql` each one has a number, `hadm_id`. |
| **ICU stay** | The part of an admission spent in an intensive care unit. Number: `stay_id`. One admission can have none or several. |
| **Lab event** | One result of one laboratory test for one patient at one time, for example glucose 112 mg/dL. |
| **Chart event** | One measurement written down at the bedside in the ICU, for example heart rate 88. |
| **ICD code** | International Classification of Diseases: the code a hospital uses to say *which disease or procedure*. `d_icd_diagnoses` translates code to name. |
| **LOINC code** | A worldwide code for *which test or measurement*. `4548-4` is HbA1c, `8480-6` is systolic blood pressure. |
| **SNOMED CT code** | A worldwide code for clinical terms. In Synthea's `conditions`, `44054006` is type 2 diabetes and `59621000` is hypertension. |
| **RxNorm code** | A code for a medicine including its strength, used in Synthea's `medications`. |
| **HbA1c** | Share of haemoglobin with sugar attached: the average blood sugar of the last two to three months. The main number in diabetes care. |
| **Payer** | Whoever pays: an insurance company or a programme such as Medicare. |

## `ehrsql`: what happened in the hospital

De-identified intensive-care patients. Years are shifted to around 2100, names do not exist, all text is lower case, and "now" is
2100-12-31 23:59. 94 patients, 119 admissions.

* **Who and when:** `patients`, `admissions`, `icustays`, `transfers` (moves between wards).
* **What was found:** `diagnoses_icd`, `labevents`, `chartevents`, `microbiologyevents`.
* **What was done:** `procedures_icd`, `prescriptions`, `inputevents` (fluids in), `outputevents` (fluids out), `cost`.
* **Dictionaries:** `d_icd_diagnoses`, `d_icd_procedures`, `d_labitems`, `d_items`. The event tables store only a code or `itemid`; the
  readable name is in the dictionary. That is why even a simple question often needs three tables.

The published schema has 25 foreign keys. Four of them start at `cost.event_id`, which points to four different tables depending on
`cost.event_type`. A relational database cannot enforce that, so PostgreSQL gets the other 21.

## `synthea`: what happened around a clinic

Simulated people with names, addresses and birth dates, so roles and masking have something to protect. "Today" is 2026-12-01.

| Table | Rows | Table | Rows |
|---|---|---|---|
| patients | 1,014 | payer_transitions | 55,621 |
| encounters | 39,699 | claims | 81,674 |
| conditions | 27,269 | claims_transactions | 744,889 |
| medications | 41,975 | imaging_studies | 86,193 |
| observations | 514,365 | supplies | 18,102 |
| procedures | 90,823 | devices | 4,303 |
| careplans | 3,128 | organizations | 971 |
| allergies | 762 | providers | 971 |
| immunizations | 3,909 | payers | 10 |
| | | care_team (ours) | 2,195 |

(Counts printed by `scripts/load_synthea.py`.) 211 patients have type 2 diabetes and 671 have hypertension. Two additions of ours:

* **`observations.value_num`**: the value as a number when the observation is numeric. Synthea stores every value as text; without this
  column each average would need a cast that fails on text answers.
* **`care_team`**: which provider looks after which patient. Derived from encounters: a pair exists if the two met in the 24 months
  before the data's last day (`start >= 2024-12-01`). `is_primary = 1` marks the provider with the most wellness, ambulatory and outpatient
  visits. The clinician role is built on this table. A real hospital would take it from its own patient assignment.

Limits: the HbA1c values of simulated diabetics are too low (average about 4.3%), each organisation has one provider, and every provider
is listed as general practice. The data is good for testing software, not for medical conclusions.

## Loading

```bash
docker compose up -d postgres
```

```bash
backend/venv/bin/python scripts/load_ehrsql.py --download
```

```bash
backend/venv/bin/python scripts/load_synthea.py
```

Each loader drops and rebuilds only its own schema, adds primary keys, foreign keys and indexes, creates the login `clinical_reader` and
prints the number of tables per schema. `scripts/check_clinical_data.py` then verifies the facts the privacy rules depend on.

## Table cards

`backend/app/data/clinical/{ehrsql,synthea}_schema.json` holds, for every table, a description, its columns, keys, links and value hints
(common lab names, codes, units, small lists of allowed values). Retrieval searches these cards, and the chosen ones go into the prompt.
`scripts/build_clinical_cards.py` builds them and never reads hints from a column that identifies a person.
