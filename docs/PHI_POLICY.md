# How this project protects patient information

An engineering description of a student project. It is not legal advice and not a claim of compliance with HIPAA or any other law.

## What PHI is

PHI (protected health information) is health information that can be linked to a person. "HbA1c 9.1%" alone is a number. "HbA1c 9.1%,
Maria K., 12 Oak Street" is PHI. Two things can make the link:

* **Direct identifiers** point to one person on their own: name, address, phone, ID numbers.
* **Quasi-identifiers** do it in combination: birth year + town + ethnicity can be enough when only one such person lives there.

## Which columns count here

| Kind | Columns (`synthea`) |
|---|---|
| Name | `patients.prefix, first, middle, last, suffix, maiden`; `payer_transitions.owner_name` |
| Address and location | `patients.address, zip, fips, lat, lon, birthplace` |
| Government and insurance IDs | `patients.ssn, drivers, passport`; `payer_transitions.memberid` |
| Exact dates of birth and death | `patients.birthdate, deathdate` |
| Device serial numbers | `devices.udi` |
| Record IDs | `patients.id` and every `patient`, `encounter`, `claimid` ... column that points to one person |
| Quasi-identifiers (allowed only in groups of 10 or more) | `city, county, race, ethnicity, gender, marital, income`, birth year |

Synthea has no phone number for patients. `ehrsql` is already de-identified; `subject_id`, `hadm_id` and `stay_id` are still treated as IDs.

## What each role gets

| Column group | Clinician | Care coordinator | Researcher | Admin |
|---|---|---|---|---|
| Rows | Own care team only | All | Groups of 10 or more | All |
| Name, address | Yes | Yes (except maiden name and birthplace, masked) | Blocked | Yes |
| SSN, driver's licence, passport | Masked | Blocked | Blocked | Yes |
| Birth date | Yes | Masked | Only the year | Yes |
| Diagnoses, labs, procedures, reasons | Yes | Blocked | Only in aggregates | Yes |
| Medicines | Yes | Yes, without the reason | Only in aggregates | Yes |

*Masked*: the value is shown as `[MASKED]` and cannot be used to filter, join, group or sort. *Blocked*: a query that mentions the column is
refused. The rules are in `config/clinical_policies.yaml`.

## How the layers work together

1. **Retrieval.** Tables a role may not read are excluded inside the vector search, and blocked columns are cut from the table text. The
   model does not see them in the schema. (Its general notes about the data do mention the main clinical tables.)
2. **SQL check.** The model's SQL is parsed into a tree. Every table, column and function is checked, wherever it hides. This layer catches
   the model when it ignores layer 1: asked for HbA1c as a coordinator, it did write a query on `conditions`, and that query was refused.
3. **Database.** Row filters are added to the query, then it runs as `clinical_reader`, a login that can read the clinical schemas and
   nothing else, in a read-only transaction with a time limit. The older, role-less API uses another login without any right to them.
4. **Output.** Masked values are replaced, and rows about fewer than 10 patients are removed, before anything leaves the server.

Every request, allowed or refused, is written to the audit log with user, role, question and SQL, but without result rows.

## Small groups

Averages can still give a person away: "average HbA1c of patients born in 1929 in Worcester" is one person's lab result if one such
patient exists. For researchers every result row must describe at least 10 patients. The query is rewritten so that the database also
counts the patients behind each row and behind each single COUNT, SUM and AVG; rows below 10 are removed. If the count cannot be worked
out, the query is refused. "Nobody matches" and "a few people match" give the same message, because the difference is itself information.

## HIPAA's idea of de-identification, in short

The US HIPAA Privacy Rule describes two ways to turn PHI into data that is no longer tied to a person:

* **Safe Harbor:** remove 18 listed kinds of identifiers, among them names, places smaller than a state, all date parts except the year,
  phone numbers, record numbers and device numbers, and have no knowledge that the rest could identify someone.
* **Expert Determination:** a qualified expert shows with statistical methods that the risk of identification is very small.

The researcher role borrows from both ideas (remove identifiers, keep only years, require groups) but does not meet Safe Harbor: cities
and counties remain visible for groups of 10 or more, and ages over 89 are not merged into one class.

## What is not covered

* **Subtraction attacks.** "All patients" minus "all patients except those in town X" reveals a small group from two allowed answers. Stopping
  that needs a limit on related questions or differential privacy (adding calibrated noise).
* **Gemini is a cloud service.** Questions, table descriptions and SQL are sent to Google; result rows are not. With real patients the
  question itself can contain PHI ("labs of Maria K."), so a local model or a contract with the provider would be needed. In local mode the
  embedding model is local too, and the code refuses to combine a local language model with cloud embeddings.
* **Authentication is a demo.** Users are identified by static API keys, or by a name when `DEMO_MODE=true`. Real use needs single sign-on.
* **Row filters are added by our code**, not by PostgreSQL row-level security. That would be the stronger second wall.
* **The audit log contains questions**, which may contain names. It needs the same protection as the data.
