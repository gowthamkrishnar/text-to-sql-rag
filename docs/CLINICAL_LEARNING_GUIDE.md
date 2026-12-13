# Clinical Text-to-SQL: learning guide

Read this with the code open. Every part has the same order: the idea in everyday words, the technical concept, and where it lives. At the
end one real question walks through the whole system. Short explanations of medical words are in `docs/CLINICAL_DATA.md`; the numbers are in
`docs/INTERVIEW_FACTS.md`.

**The project in three sentences.** A care team asks a question in English. A language model writes a database query for it, using only the
few tables that matter. Ordinary code, not the model, decides whether that query may run and what may be shown.

---

## 1. The data

**Idea.** A hospital database is a set of lists: one of patients, one of visits, one of lab results. Each lab result carries the number of its
patient, so the lists can be connected.

**Concept.** *Relational database*, *primary key* (the unique ID of a row), *foreign key* (a column that holds another table's ID), *join*
(putting rows together where these IDs match). We have two datasets: `synthea` (19 tables, simulated clinic patients with names) and
`ehrsql` (17 tables, real but de-identified intensive-care patients).

**Where.** `scripts/load_synthea.py`, `scripts/load_ehrsql.py`, `backend/app/clinical/synthea_schema.py` (table definitions),
`backend/app/clinical/datasets.py` (facts the code needs about each dataset).

**Remember.** `care_team` is ours: "this provider saw this patient in the last 24 months". Without it there is no such thing as "my patients".

## 2. Retrieval (the R in RAG)

**Idea.** Before an open-book exam you do not read the whole library. You pick the three books that fit the question. Retrieval picks tables
and a few already solved, similar questions, and puts only those into the prompt.

**Concept: embeddings.** An embedding model turns a text into a list of numbers (768 of them here), so that texts with similar meaning get similar lists.
"sugar level" lands close to "glucose". *Cosine similarity* measures how close two lists point in the same direction: 1 is the same
direction, 0 unrelated. A *vector store* (ChromaDB) keeps the lists and finds the closest ones quickly.

**Three steps in our system.**
1. Compare the question with a *card* of every table (name, description, columns, common codes). Take the 5 closest.
2. Compare the question with solved examples. Take the 6 closest for the prompt, and add the tables used by the top 3.
3. Follow foreign keys to add linking tables. Stop at 9 tables.

Step 2 turned out to be the important one. A question such as "what drugs were given to patient 10004" never says "admissions", but the
query needs that table. The text alone cannot show this; a similar solved question can.

**Where.** `backend/app/lc/retriever.py`: `LangChainRetriever.retrieve()`. Cards: `rag_service.build_cards()`. Foreign keys: `expand_tables()`.

**Concept: reranker.** Embeddings are computed for question and card *separately* and then compared. A reranker (cross-encoder) reads question and card
*together* and gives a relevance score. That is more precise but slow, so it only re-orders the first 15 hits. `backend/app/lc/hf_models.py`,
class `Reranker`.

**What retrieval brings, measured.** Not better answers: with 215 tables the full schema in the prompt was right as often (26 against 25 of 30). It brings a prompt that stays
small (about 3,900 instead of 18,600 tokens) and a place to leave out tables the role may not see. Section 6 of the report.

**Why a medical embedding model might help, or not.** PubMedBERT was trained on medical papers, so it should know that HbA1c belongs to diabetes.
But our cards are half database language ("itemid", "linksto"), the questions are short, and the cards already spell the medical words out.
Then general language understanding matters more. We measured it instead of guessing: section 5 of `results/CLINICAL_EVAL_REPORT.md`.

## 3. The pipeline (LangGraph)

**Idea.** An airport. You pass fixed stations in a fixed order, and at some of them you can be sent back or sent home.

**Concept.** A *graph*: *nodes* are functions, *edges* say which function comes next, and a shared *state* (a dictionary) is passed along. Each node
reads the state and returns what it changed.

| Node | What it does | Can it stop the question? |
|---|---|---|
| `authorize` | Finds the policy of the user's role; fills in the clinician's provider ID | Yes: unknown role, no access to the dataset |
| `retrieve_schema` | Section 2, searching only allowed tables | No |
| `generate_sql` | The model returns `reasoning`, `answerable`, `sql` | Yes: "this data cannot answer that" |
| `validate_sql` | Parses and checks the SQL; adds the hidden patient counts for researchers | Yes: any rule broken |
| `execute_sql` | Adds row filters, runs the query, removes small groups | Yes: database error after two repairs |
| `repair_sql` | Shows the model its error and asks for a corrected query, at most twice | |
| `mask_output` | Replaces protected values by `[MASKED]` | No |
| `answer`, `audit` | Writes a sentence; writes the log record | No |

**The rule to remember.** *Broken SQL* goes back to the model. *Forbidden SQL* never does. Asking again would be asking the model to find a way
around the rule.

**Where.** `backend/app/lc/graph.py`: the nodes are inside `build_graph()`, the decisions are `_after_validate` and `_after_execute`.

## 4. The four permission layers

**Idea.** A bank does not rely on one lock: there is a guard, a vault door, a camera. If one fails, the next one holds.

| Layer | Everyday picture | What it does | Where |
|---|---|---|---|
| 1 Retrieval filter | You are only given the catalogue of your department | Vector search with a filter on allowed tables; forbidden columns cut from the text | `retriever.table_filter`, `chain.schema_for_prompt` |
| 2 SQL check | Someone reads your request before it goes to the archive | Parses SQL into a tree and checks tables, columns, functions | `security/permissions.py: check_query` |
| 3 Database | The archive clerk only opens your own shelf | Row filters, read-only login, time limit | `security/row_filters.py`, `clinical/service.py: get_clinical_executor` |
| 4 Masking | Names are blacked out on the copy you receive | Replaces values of protected columns | `security/masking.py` |

**Concept: why a tree and not text search.** The text `salary` can hide: `SELECT x FROM (SELECT salary AS x FROM staff) t`. `sqlglot` turns SQL into an
*abstract syntax tree* and follows each output back to its real column. This is called *column lineage* (`permissions._sources`).

**Concept: row filter.** For a clinician, every use of `conditions` is replaced by

```sql
(SELECT * FROM conditions WHERE patient IN (SELECT patient FROM care_team WHERE provider = '<my id>')) AS conditions
```

Whatever the rest of the query does, it cannot see other patients. The ID comes from the user's login, never from the question.

**Why can the model not do this job?** It produces likely text. "Never show names" in a prompt is a wish: a clever question, a hidden instruction or plain bad luck
can break it, and nobody can prove it always holds. Code gives the same answer every time and can be tested.

## 5. Small-cell suppression

**Idea.** "The average salary of the people in this room" is harmless with 50 people. With one person it is that person's salary. An average does not
protect anybody; the number of people behind it does.

**Concept.** *k-anonymity style minimum group size*: each result row must describe at least k = 10 different patients. This is a disclosure rule
that statistics offices use.

**How we do it.**
1. `guard_query()` checks that the query has a shape whose groups can be counted. If not: refuse (*fail closed*).
2. It adds hidden columns to the SQL: how many different patients are behind the row, and behind every single COUNT, SUM and AVG.
3. After the query ran, `suppress()` drops rows with a count below 10 and removes the hidden columns.

**Why count per aggregate too?** `SELECT AVG(CASE WHEN birth year = 1918 THEN income END), COUNT(*) FROM patients` is one row about 1,014 people, but the average in it is
about a single one.

**How do we know the guard is right?** `backend/tests/test_clinical_security.py` checks it in a different way: delete one patient at a time, run the original query again and see whether the row changes. Every row the guard lets through must
change for at least 10 patients. The guard is not asked about itself.

**What it cannot do.** Two allowed answers can be subtracted: all patients minus all patients outside town X. This needs a query budget or differential privacy.

**Where.** `backend/app/security/small_cells.py`.

## 6. PHI and masking

**Idea.** A lab value is only sensitive when you know whose it is.

**Concept.** *Direct identifiers* (name, SSN) are masked or blocked. *Quasi-identifiers* (birth year + town) are harmless one by one and dangerous together; small-cell
suppression handles those. *Generalisation* makes a value coarser: researchers see every birth date as 1 January of the year.

**A detail worth telling.** Masking only the output is not enough. If a coordinator may sort by a masked birth date, the order shows who is oldest. This was found by reading the
test output by hand; the automatic checker had missed it. Now a masked column can only be displayed, never used (`_masked_outside_output`).

**Where.** `config/clinical_policies.yaml`, `docs/PHI_POLICY.md`.

## 7. Evaluation

**Idea.** To know whether a student is good, you use questions they have not seen, with a known answer, and you do not let them see the exam while practising.

**Concepts.**
* **Gold SQL**: the reference query written by the benchmark's authors. We run both and compare the result tables, not the text.
* **Strict / lenient accuracy**: strict means the same rows and columns. Lenient also accepts extra or missing columns. Strict is the honest headline.
* **Train / validation / test**: examples for retrieval come from train, design decisions from validation, final numbers from test.
* **Abstention**: some EHRSQL questions cannot be answered from the data. Saying so is the right answer.
* **Reliability Score**: +1 for a right answer or a right refusal, 0 for refusing an answerable question, minus a penalty for a wrong answer. With a large
  penalty it answers: would I dare to use this when mistakes are expensive?
* **Recall@k**: of the tables that are needed, how many are among the first k found.

**Where.** `evals/clinical/`: `ehrsql_eval.py`, `role_eval.py`, `security_eval.py` with `oracle.py`, `retrieval_eval.py`, `scale_eval.py`, `spider2_eval.py`.

## 8. Statistics

**Wilson interval.** You toss a coin 30 times and get 24 heads. Is the true rate 80%? Perhaps it is 70% and you were lucky. The interval says which true rates fit what you saw: for 24 of 30 it is 62.7% to 90.5%.
With 300 questions it is narrower. Wilson's formula behaves well for small samples and near 0% or 100%. `stats.wilson()`.

**McNemar test.** Two models answer the same 300 questions. Where both are right or both are wrong, they look the same. Only the questions where exactly one is right count. If the models were equally
good, those would split like fair coin tosses. 10 against 2 gives p = 0.039: rare for a fair coin. 6 against 5 proves nothing. `stats.mcnemar_exact()`.

**p-value in one sentence.** How often a difference at least this big would appear by pure chance if there were no real difference. It is *not* the probability that a model is better.

---

## 9. One question, step by step

A real run, saved in `results/clinical/example_trace.json` (Synthea, SQLite copy, Gemini, e5 embeddings).

> **How many patients have hypertension in each city?**

### As the researcher `ravi`

1. **Authorize.** The login says `researcher`. Policy: no identifiers, aggregates only, groups of 10 or more.
2. **Retrieve.** Closest cards: `conditions` 0.78, `patients` 0.77, `observations` 0.76, `medications` 0.75, `encounters` 0.75. The scores are close together, which is why retrieving only one or two tables would be risky.
   `claims`, `providers` and `care_team` are not searched at all, because this role may not read them.
3. **Generate.** The model writes:
   ```sql
   SELECT p.city, COUNT(DISTINCT c.patient) AS patients
   FROM conditions c JOIN patients p ON p.id = c.patient
   WHERE c.code = '59621000' GROUP BY p.city
   ```
   The code 59621000 comes from the notes in the prompt.
4. **Validate.** Both tables are allowed, no blocked column, COUNT is fine, and the two patient tables are joined on the patient. Two hidden columns are added, `k_guard_0` (patients
   behind the row) and `k_guard_1` (patients behind the COUNT).
5. **Execute.** `patients` is replaced by a version in which every birth date is 1 January. The database returns one row per city.
   Rows with a count below 10 are dropped.
6. **Mask, answer.** Nothing to mask. Boston 58, Cambridge 17 and seven more cities are shown, then one line "suppressed (n < 10)". The answer says: *Found 9 group(s) with at least 10 patients. Smaller groups are suppressed (n < 10).*
7. **Audit.** One record: who, role, question, SQL, decision, time, 3,674 tokens.

Time: 5.5 s for the model, about 0.2 s for everything else.

### As the clinician `dr_reilly`

Same question, same graph. Step 4 has no group rule. In step 5 both tables get the care-team filter. The result has 26 cities with small numbers (Boston 3), because
these are the doctor's own patients, and a doctor may know them one by one.

### As the care coordinator `carla`, asking for the average HbA1c

`conditions` and `observations` are not in the prompt. The model wrote a query on them all the same. `validate_sql` refused:
*"Role 'care_coordinator' may not read table(s): conditions, observations."* Layer 1 reduced the temptation; layer 2 made the decision.

---

## 10. Check yourself

1. Why are the tables of similar solved questions added to the prompt?
2. What is the difference between "refused" and "repair"?
3. Which layer stops a query that the model should never have written?
4. Why does an AVG need its own patient count?
5. Why is 78 of 78 blocked attacks not "100% secure"?
6. What would you build next? (PostgreSQL row-level security, a query budget against subtraction, a real sign-in, questions from real staff.)
