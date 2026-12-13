"""
Table definitions of the `synthea` schema: one place used by the loader (scripts/load_synthea.py) and the docs.

Columns keep Synthea's CSV names in lower case. Two additions of ours, both documented in docs/CLINICAL_DATA.md:
  observations.value_num  the numeric value of `value` when `type` is numeric (so AVG() needs no cast)
  care_team               patient <-> provider pairs derived from encounters (used for the clinician row filter)
"""
from __future__ import annotations

from typing import Dict, List, Tuple

T, D, TS, I, N = "TEXT", "DATE", "TIMESTAMP", "INTEGER", "DOUBLE PRECISION"


def _cols(spec: str) -> List[Tuple[str, str]]:
    kinds = {"t": T, "d": D, "ts": TS, "i": I, "n": N}
    out = []
    for item in spec.split():
        name, _, kind = item.partition(":")
        out.append((name, kinds[kind or "t"]))
    return out


# Loading order matters: a table comes after every table it points to.
COLUMNS: Dict[str, List[Tuple[str, str]]] = {
    "organizations": _cols("id name address city state zip lat:n lon:n phone revenue:n utilization:i npi"),
    "providers": _cols("id organization name gender speciality address city state zip lat:n lon:n encounters:i procedures:i npi"),
    "payers": _cols("id name ownership address city state_headquartered zip phone amount_covered:n amount_uncovered:n "
                    "revenue:n covered_encounters:i uncovered_encounters:i covered_medications:i uncovered_medications:i "
                    "covered_procedures:i uncovered_procedures:i covered_immunizations:i uncovered_immunizations:i "
                    "unique_customers:i qols_avg:n member_months:i"),
    "patients": _cols("id birthdate:d deathdate:d ssn drivers passport prefix first middle last suffix maiden marital race "
                      "ethnicity gender birthplace address city state county fips zip lat:n lon:n healthcare_expenses:n "
                      "healthcare_coverage:n income:i"),
    "encounters": _cols("id start:ts stop:ts patient organization provider payer encounterclass code description "
                        "base_encounter_cost:n total_claim_cost:n payer_coverage:n reasoncode reasondescription"),
    "conditions": _cols("start:d stop:d patient encounter system code description"),
    "medications": _cols("start:ts stop:ts patient payer encounter code description base_cost:n payer_coverage:n "
                         "dispenses:i totalcost:n reasoncode reasondescription"),
    "observations": _cols("date:ts patient encounter category code description value units type value_num:n"),
    "procedures": _cols("start:ts stop:ts patient encounter system code description base_cost:n reasoncode reasondescription"),
    "careplans": _cols("id start:d stop:d patient encounter code description reasoncode reasondescription"),
    "allergies": _cols("start:d stop:d patient encounter code system description type category reaction1 description1 "
                       "severity1 reaction2 description2 severity2"),
    "immunizations": _cols("date:ts patient encounter code description base_cost:n"),
    "devices": _cols("start:ts stop:ts patient encounter code description udi"),
    "supplies": _cols("date:d patient encounter code description quantity:i"),
    "imaging_studies": _cols("id date:ts patient encounter series_uid bodysite_code bodysite_description modality_code "
                             "modality_description instance_uid sop_code sop_description procedure_code"),
    "payer_transitions": _cols("patient memberid start_date:ts end_date:ts payer secondary_payer plan_ownership owner_name"),
    "claims": _cols("id patientid providerid primarypatientinsuranceid secondarypatientinsuranceid departmentid "
                    "patientdepartmentid diagnosis1 diagnosis2 diagnosis3 diagnosis4 diagnosis5 diagnosis6 diagnosis7 "
                    "diagnosis8 referringproviderid appointmentid currentillnessdate:ts servicedate:ts supervisingproviderid "
                    "status1 status2 statusp outstanding1:n outstanding2:n outstandingp:n lastbilleddate1:ts "
                    "lastbilleddate2:ts lastbilleddatep:ts healthcareclaimtypeid1 healthcareclaimtypeid2"),
    "claims_transactions": _cols("id claimid chargeid patientid type amount:n method fromdate:ts todate:ts placeofservice "
                                 "procedurecode modifier1 modifier2 diagnosisref1 diagnosisref2 diagnosisref3 diagnosisref4 "
                                 "units:i departmentid notes unitamount:n transferoutid transfertype payments:n adjustments:n "
                                 "transfers:n outstanding:n appointmentid linenote patientinsuranceid feescheduleid providerid "
                                 "supervisingproviderid"),
    "care_team": _cols("patient provider first_encounter:ts last_encounter:ts encounter_count:i is_primary:i"),
}
DERIVED = {"care_team"}

PRIMARY_KEYS: Dict[str, List[str]] = {
    "organizations": ["id"], "providers": ["id"], "payers": ["id"], "patients": ["id"], "encounters": ["id"],
    "careplans": ["id"], "claims": ["id"], "claims_transactions": ["id"], "care_team": ["patient", "provider"],
}

# (table, column, referenced table, referenced column)
FOREIGN_KEYS: List[Tuple[str, str, str, str]] = [
    ("providers", "organization", "organizations", "id"),
    ("encounters", "patient", "patients", "id"),
    ("encounters", "organization", "organizations", "id"),
    ("encounters", "provider", "providers", "id"),
    ("encounters", "payer", "payers", "id"),
    *[(t, "patient", "patients", "id") for t in ("conditions", "medications", "observations", "procedures", "careplans",
                                                 "allergies", "immunizations", "devices", "supplies", "imaging_studies",
                                                 "payer_transitions", "care_team")],
    *[(t, "encounter", "encounters", "id") for t in ("conditions", "medications", "observations", "procedures", "careplans",
                                                     "allergies", "immunizations", "devices", "supplies", "imaging_studies")],
    ("medications", "payer", "payers", "id"),
    ("payer_transitions", "payer", "payers", "id"),
    ("claims", "patientid", "patients", "id"),
    ("claims", "providerid", "providers", "id"),
    ("claims_transactions", "claimid", "claims", "id"),
    ("claims_transactions", "patientid", "patients", "id"),
    ("claims_transactions", "providerid", "providers", "id"),
    ("care_team", "provider", "providers", "id"),
]

INDEXES: List[Tuple[str, List[str]]] = [
    *[(t, ["patient"]) for t in ("encounters", "conditions", "medications", "observations", "procedures", "careplans",
                                 "allergies", "immunizations", "devices", "supplies", "imaging_studies", "payer_transitions")],
    ("claims", ["patientid"]), ("claims_transactions", ["patientid"]), ("claims_transactions", ["claimid"]),
    ("encounters", ["provider"]), ("encounters", ["start"]), ("conditions", ["code"]), ("medications", ["code"]),
    ("observations", ["code", "date"]), ("care_team", ["provider"]),
]

# A provider belongs to a patient's care team if they met in the 24 months before the data's last day.
CARE_TEAM_SQL = """
SELECT e.patient, e.provider, MIN(e.start) AS first_encounter, MAX(e.start) AS last_encounter,
       COUNT(*) AS encounter_count,
       CASE WHEN ROW_NUMBER() OVER (PARTITION BY e.patient
                                    ORDER BY SUM(CASE WHEN e.encounterclass IN ('wellness', 'ambulatory', 'outpatient')
                                                      THEN 1 ELSE 0 END) DESC, COUNT(*) DESC, e.provider) = 1
            THEN 1 ELSE 0 END AS is_primary
FROM {schema}encounters e
WHERE e.start >= '2024-12-01'
GROUP BY e.patient, e.provider
"""
