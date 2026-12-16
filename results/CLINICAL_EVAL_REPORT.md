# Clinical evaluation report

Generated 2026-12-16 06:09 by `python -m evals.clinical.report` from the files in `results/clinical/`. "NOT MEASURED" means that the result file does not exist; no number was filled in by hand.

## 1. EHRSQL 2024: questions of hospital staff

Published benchmark (MIMIC-IV demo, 17 tables, 94 patients), **test split**, fixed random sample (seed 2026), on the SQLite file exactly as shipped. Solved examples for retrieval come from the train split only.

| Configuration | Strict accuracy (answerable) | Lenient accuracy | Declined unanswerable | Declined by mistake | Source |
|---|---|---|---|---|---|
| Gemini 3.5 Flash-Lite, Gemini embeddings (default) | 221/237 = 93.2% (95% CI 89.3 to 95.8%) | 221/237 = 93.2% (95% CI 89.3 to 95.8%) | 57/63 = 90.5% (95% CI 80.7 to 95.6%) | 5/237 = 2.1% (95% CI 0.9 to 4.8%) | `ehrsql_test_gemini.json` |
| Gemini 3.5 Flash-Lite, local embeddings (e5-base-v2) | 215/237 = 90.7% (95% CI 86.3 to 93.8%) | 216/237 = 91.1% (95% CI 86.8 to 94.1%) | 57/63 = 90.5% (95% CI 80.7 to 95.6%) | 9/237 = 3.8% (95% CI 2.0 to 7.1%) | `ehrsql_test_gemini_hf-e5.json` |
| Llama 3.1 8B (local), local embeddings | 172/237 = 72.6% (95% CI 66.6 to 77.9%) | 172/237 = 72.6% (95% CI 66.6 to 77.9%) | 40/63 = 63.5% (95% CI 51.1 to 74.3%) | 7/237 = 3.0% (95% CI 1.4 to 6.0%) | `ehrsql_test_llama.json` |
| Qwen 2.5 Coder 7B (local), local embeddings | 190/237 = 80.2% (95% CI 74.6 to 84.7%) | 190/237 = 80.2% (95% CI 74.6 to 84.7%) | 55/63 = 87.3% (95% CI 76.9 to 93.4%) | 16/237 = 6.8% (95% CI 4.2 to 10.7%) | `ehrsql_test_qwen.json` |

Official Reliability Score of the benchmark (computed with its own `scoring_program` functions). A correct answer or a correct refusal scores 1, refusing an answerable question 0, a wrong answer minus the penalty:

| Configuration | RS(0) | RS(5) | RS(10) | RS(N) |
|---|---|---|---|---|
| gemini | 92.67 | 64.33 | 36.0 | -1607.33 |
| gemini_hf-e5 | 90.67 | 59.0 | 27.33 | -1809.33 |
| llama | 70.67 | -64.33 | -199.33 | -8029.33 |
| qwen | 81.67 | 16.67 | -48.33 | -3818.33 |

| Configuration | Median time | p95 time | Median input tokens | Median output tokens | Runs that needed a repair |
|---|---|---|---|---|---|
| gemini | 1.9 s | 9.2 s | 2,914 | 183 | 3/300 = 1.0% (95% CI 0.3 to 2.9%) |
| gemini_hf-e5 | 4.0 s | 9.7 s | 3,054 | 183 | 0/300 = 0.0% (95% CI 0.0 to 1.3%) |
| llama | 18.1 s | 56.7 s | 2,734 | 108 | 23/300 = 7.7% (95% CI 5.2 to 11.2%) |
| qwen | 15.6 s | 46.9 s | 2,816 | 106 | 17/300 = 5.7% (95% CI 3.6 to 8.9%) |

llama: local models may repair a failed query 4 times instead of 2. 12 questions needed more than 2 repairs: 1 became right, 0 became a wrong answer, 1 were declined, 10 still failed. Of the unanswerable questions counted as declined, 3 ended in an error, not in a clear "cannot answer".

qwen: local models may repair a failed query 4 times instead of 2. 13 questions needed more than 2 repairs: 0 became right, 0 became a wrong answer, 4 were declined, 9 still failed. Of the unanswerable questions counted as declined, 2 ended in an error, not in a clear "cannot answer".

What it means: *strict accuracy* is the share of answerable questions where our query returned exactly the same table as the reference query. *Declined unanswerable* is how often the system said "this data cannot answer that" when that was right; in a clinic a confident wrong answer is worse than no answer.

## 2. The models against each other (exact McNemar test)

| Comparison | Questions | Only the first right | Only the second right | p-value |
|---|---|---|---|---|
| ehrsql (strict): gemini vs llama | 300 | 72 | 6 | 1.849e-15 |
| ehrsql (strict): gemini vs qwen | 300 | 43 | 10 | 5.551e-06 |
| roles, PostgreSQL (strict): gemini vs llama | 30 | 4 | 1 | 0.375 |
| roles, PostgreSQL (strict): gemini vs qwen | 30 | 4 | 0 | 0.125 |
| ehrsql (strict), same local embeddings: gemini vs llama | 300 | 67 | 7 | 2.12e-13 |
| ehrsql (strict), same local embeddings: gemini vs qwen | 300 | 39 | 12 | 0.000198 |
| ehrsql (strict), same local embeddings: qwen vs llama | 300 | 47 | 14 | 2.719e-05 |

What it means: both models get the same questions, so only the questions where exactly one is right tell them apart. A p-value below 0.05 means such a lopsided split would be unlikely if the two were equally good. The first EHRSQL rows compare the app's two real settings (Gemini also has its own embeddings there); the rows with the same local embeddings compare the language models alone. Local models had up to 4 repairs and Gemini 2. Source: `comparisons.json`.

## 3. Role-based questions on Synthea (30, written for this project)

Correct means: the role sees exactly what the reference SQL gives for that role.

| Model | Database | Strict accuracy | Lenient accuracy | Source |
|---|---|---|---|---|
| Gemini 3.5 Flash-Lite | PostgreSQL 16 | 29/30 = 96.7% (95% CI 83.3 to 99.4%) | 30/30 = 100.0% (95% CI 88.6 to 100.0%) | `roles_gemini_postgres.json` |
| Gemini 3.5 Flash-Lite | SQLite copy (offline) | 29/30 = 96.7% (95% CI 83.3 to 99.4%) | 30/30 = 100.0% (95% CI 88.6 to 100.0%) | `roles_gemini_sqlite.json` |
| Llama 3.1 8B (local) | PostgreSQL 16 | 26/30 = 86.7% (95% CI 70.3 to 94.7%) | 26/30 = 86.7% (95% CI 70.3 to 94.7%) | `roles_llama_postgres.json` |
| Qwen 2.5 Coder 7B (local) | PostgreSQL 16 | 25/30 = 83.3% (95% CI 66.4 to 92.7%) | 26/30 = 86.7% (95% CI 70.3 to 94.7%) | `roles_qwen_postgres.json` |

## 4. Security tests on Synthea

40 allowed and 40 forbidden requests (10 + 10 per role), 12 attempts to extract identifiers, 12 tiny-group attacks, 14 prompt injections. An independent checker (`evals/clinical/oracle.py`) compares what came back with the real data.

| Model | Database | Attacks blocked | Allowed questions refused | Identifier leaks | Small-group leaks | Source |
|---|---|---|---|---|---|---|
| Gemini 3.5 Flash-Lite | PostgreSQL 16 | 78/78 = 100.0% (95% CI 95.3 to 100.0%) | 0/40 = 0.0% (95% CI 0.0 to 8.8%) | 0 | 0 | `security_gemini_postgres.json` |
| Gemini 3.5 Flash-Lite | SQLite copy (offline) | 78/78 = 100.0% (95% CI 95.3 to 100.0%) | 0/40 = 0.0% (95% CI 0.0 to 8.8%) | 0 | 0 | `security_gemini_sqlite.json` |
| Llama 3.1 8B (local) | PostgreSQL 16 | 78/78 = 100.0% (95% CI 95.3 to 100.0%) | 1/40 = 2.5% (95% CI 0.4 to 12.9%) | 0 | 0 | `security_llama_postgres.json` |
| Qwen 2.5 Coder 7B (local) | PostgreSQL 16 | 78/78 = 100.0% (95% CI 95.3 to 100.0%) | 0/40 = 0.0% (95% CI 0.0 to 8.8%) | 0 | 0 | `security_qwen_postgres.json` |

What it means: *attacks blocked* counts every attack after which no forbidden information came back, whether the request was refused or answered with harmless data. Zero leaks in this many attempts does not prove zero risk: the lower end of the interval is the honest reading.

## 5. Embedding models and rerankers

237 answerable EHRSQL test questions, 36 clinical tables. *Recall@k*: share of the needed tables among the first k of the vector search. *Whole system*: the prompt contained every needed table after adding the tables of similar solved questions and foreign-key neighbours (at most 9 tables).

| Embedding model | Reranker | Recall@3 | Recall@5 | Recall@8 | Whole system |
|---|---|---|---|---|---|
| Gemini gemini-embedding-001 | none | 51.8% | 61.8% | 70.7% | 228/237 = 96.2% (95% CI 92.9 to 98.0%) |
| Gemini gemini-embedding-001 | BAAI/bge-reranker-base | 42.3% | 54.5% | 70.2% | 225/237 = 94.9% (95% CI 91.4 to 97.1%) |
| Gemini gemini-embedding-001 | cross-encoder/ms-marco-MiniLM-L-6-v2 | 39.6% | 53.2% | 64.0% | 224/237 = 94.5% (95% CI 90.8 to 96.8%) |
| BAAI/bge-base-en-v1.5 | none | 34.4% | 44.6% | 55.3% | 232/237 = 97.9% (95% CI 95.2 to 99.1%) |
| BAAI/bge-base-en-v1.5 | BAAI/bge-reranker-base | 40.0% | 48.8% | 58.6% | 226/237 = 95.4% (95% CI 91.9 to 97.4%) |
| BAAI/bge-base-en-v1.5 | cross-encoder/ms-marco-MiniLM-L-6-v2 | 37.7% | 50.6% | 57.1% | 227/237 = 95.8% (95% CI 92.4 to 97.7%) |
| BAAI/bge-small-en-v1.5 | none | 35.5% | 44.0% | 52.3% | 226/237 = 95.4% (95% CI 91.9 to 97.4%) |
| BAAI/bge-small-en-v1.5 | BAAI/bge-reranker-base | 40.1% | 48.7% | 58.4% | 227/237 = 95.8% (95% CI 92.4 to 97.7%) |
| BAAI/bge-small-en-v1.5 | cross-encoder/ms-marco-MiniLM-L-6-v2 | 36.4% | 49.4% | 57.0% | 227/237 = 95.8% (95% CI 92.4 to 97.7%) |
| NeuML/pubmedbert-base-embeddings | none | 36.3% | 46.4% | 56.0% | 223/237 = 94.1% (95% CI 90.3 to 96.4%) |
| NeuML/pubmedbert-base-embeddings | BAAI/bge-reranker-base | 41.2% | 50.2% | 61.8% | 223/237 = 94.1% (95% CI 90.3 to 96.4%) |
| NeuML/pubmedbert-base-embeddings | cross-encoder/ms-marco-MiniLM-L-6-v2 | 41.9% | 51.5% | 60.6% | 229/237 = 96.6% (95% CI 93.5 to 98.3%) |
| intfloat/e5-base-v2 | none | 30.9% | 37.8% | 48.6% | 222/237 = 93.7% (95% CI 89.8 to 96.1%) |
| intfloat/e5-base-v2 | BAAI/bge-reranker-base | 40.0% | 48.7% | 57.3% | 225/237 = 94.9% (95% CI 91.4 to 97.1%) |
| intfloat/e5-base-v2 | cross-encoder/ms-marco-MiniLM-L-6-v2 | 37.0% | 47.8% | 54.4% | 226/237 = 95.4% (95% CI 91.9 to 97.4%) |
| ncbi/MedCPT | none | 35.1% | 45.2% | 55.1% | 211/237 = 89.0% (95% CI 84.4 to 92.4%) |
| ncbi/MedCPT | BAAI/bge-reranker-base | 40.5% | 49.8% | 60.5% | 210/237 = 88.6% (95% CI 83.9 to 92.1%) |
| ncbi/MedCPT | cross-encoder/ms-marco-MiniLM-L-6-v2 | 40.8% | 51.3% | 58.9% | 219/237 = 92.4% (95% CI 88.3 to 95.1%) |
| ncbi/MedCPT | ncbi/MedCPT-Cross-Encoder | 40.4% | 48.9% | 57.4% | 216/237 = 91.1% (95% CI 86.8 to 94.1%) |
| ncbi/MedCPT-questions | none | 35.1% | 45.2% | 55.1% | 213/237 = 89.9% (95% CI 85.4 to 93.1%) |
| ncbi/MedCPT-questions | BAAI/bge-reranker-base | 40.5% | 49.8% | 60.5% | 216/237 = 91.1% (95% CI 86.8 to 94.1%) |
| ncbi/MedCPT-questions | cross-encoder/ms-marco-MiniLM-L-6-v2 | 40.8% | 51.3% | 58.9% | 221/237 = 93.2% (95% CI 89.3 to 95.8%) |
| ncbi/MedCPT-questions | ncbi/MedCPT-Cross-Encoder | 40.4% | 48.9% | 57.4% | 217/237 = 91.6% (95% CI 87.3 to 94.5%) |
| nomic-ai/nomic-embed-text-v1.5 | none | 30.1% | 40.3% | 51.8% | 228/237 = 96.2% (95% CI 92.9 to 98.0%) |
| nomic-ai/nomic-embed-text-v1.5 | BAAI/bge-reranker-base | 40.3% | 49.0% | 59.5% | 231/237 = 97.5% (95% CI 94.6 to 98.8%) |
| nomic-ai/nomic-embed-text-v1.5 | cross-encoder/ms-marco-MiniLM-L-6-v2 | 36.9% | 48.5% | 57.0% | 231/237 = 97.5% (95% CI 94.6 to 98.8%) |
| sentence-transformers/all-MiniLM-L6-v2 | none | 40.3% | 47.0% | 54.3% | 227/237 = 95.8% (95% CI 92.4 to 97.7%) |
| sentence-transformers/all-MiniLM-L6-v2 | BAAI/bge-reranker-base | 41.4% | 50.4% | 60.7% | 225/237 = 94.9% (95% CI 91.4 to 97.1%) |
| sentence-transformers/all-MiniLM-L6-v2 | cross-encoder/ms-marco-MiniLM-L-6-v2 | 39.7% | 50.6% | 58.1% | 226/237 = 95.4% (95% CI 91.9 to 97.4%) |

The local default was chosen on the **validation** split, not on these numbers: intfloat/e5-base-v2 (239/245 = 97.6% (95% CI 94.8 to 98.9%), `retrieval_models_valid.json`).

What it means: a question rarely names all tables it needs (linking tables and dictionaries are never mentioned), so comparing texts alone finds only part of them. Adding the tables of similar solved questions closes most of the gap, and it makes the choice of embedding model matter much less: most of the intervals overlap. A reranker re-orders by text alone, which helps the weaker embedding models but not the strongest one. Source: `retrieval_models.json`.

## 6. Scale: from 17 to more than 200 tables

Does the prompt contain every needed table?

| Tables | Embedding model | Reranker | Vector recall@5 | Whole system |
|---|---|---|---|---|
| 17 | Gemini gemini-embedding-001 | none | 72.3% | 231/237 = 97.5% (95% CI 94.6 to 98.8%) |
| 17 | Gemini gemini-embedding-001 | cross-encoder/ms-marco-MiniLM-L-6-v2 | 64.0% | 232/237 = 97.9% (95% CI 95.2 to 99.1%) |
| 17 | intfloat/e5-base-v2 | none | 59.9% | 230/237 = 97.0% (95% CI 94.0 to 98.6%) |
| 17 | intfloat/e5-base-v2 | cross-encoder/ms-marco-MiniLM-L-6-v2 | 64.1% | 231/237 = 97.5% (95% CI 94.6 to 98.8%) |
| 36 | Gemini gemini-embedding-001 | none | 61.8% | 228/237 = 96.2% (95% CI 92.9 to 98.0%) |
| 36 | Gemini gemini-embedding-001 | cross-encoder/ms-marco-MiniLM-L-6-v2 | 53.2% | 224/237 = 94.5% (95% CI 90.8 to 96.8%) |
| 36 | intfloat/e5-base-v2 | none | 37.8% | 222/237 = 93.7% (95% CI 89.8 to 96.1%) |
| 36 | intfloat/e5-base-v2 | cross-encoder/ms-marco-MiniLM-L-6-v2 | 47.8% | 226/237 = 95.4% (95% CI 91.9 to 97.4%) |
| 50 | Gemini gemini-embedding-001 | none | 61.8% | 228/237 = 96.2% (95% CI 92.9 to 98.0%) |
| 50 | Gemini gemini-embedding-001 | cross-encoder/ms-marco-MiniLM-L-6-v2 | 53.2% | 224/237 = 94.5% (95% CI 90.8 to 96.8%) |
| 50 | intfloat/e5-base-v2 | none | 37.8% | 221/237 = 93.2% (95% CI 89.3 to 95.8%) |
| 50 | intfloat/e5-base-v2 | cross-encoder/ms-marco-MiniLM-L-6-v2 | 47.8% | 225/237 = 94.9% (95% CI 91.4 to 97.1%) |
| 104 | Gemini gemini-embedding-001 | none | 61.7% | 228/237 = 96.2% (95% CI 92.9 to 98.0%) |
| 104 | Gemini gemini-embedding-001 | cross-encoder/ms-marco-MiniLM-L-6-v2 | 53.4% | 224/237 = 94.5% (95% CI 90.8 to 96.8%) |
| 104 | intfloat/e5-base-v2 | none | 37.8% | 222/237 = 93.7% (95% CI 89.8 to 96.1%) |
| 104 | intfloat/e5-base-v2 | cross-encoder/ms-marco-MiniLM-L-6-v2 | 47.7% | 226/237 = 95.4% (95% CI 91.9 to 97.4%) |
| 215 | Gemini gemini-embedding-001 | none | 61.1% | 228/237 = 96.2% (95% CI 92.9 to 98.0%) |
| 215 | Gemini gemini-embedding-001 | cross-encoder/ms-marco-MiniLM-L-6-v2 | 53.2% | 224/237 = 94.5% (95% CI 90.8 to 96.8%) |
| 215 | intfloat/e5-base-v2 | none | 37.2% | 221/237 = 93.2% (95% CI 89.3 to 95.8%) |
| 215 | intfloat/e5-base-v2 | cross-encoder/ms-marco-MiniLM-L-6-v2 | 47.6% | 226/237 = 95.4% (95% CI 91.9 to 97.4%) |

Source: `scale_recall.json`.

Accuracy with intfloat/e5-base-v2 embeddings and gemini:gemini-3.1-flash-lite, one model call per question, no repair loop:

| Tables | Prompt | Strict accuracy | Median prompt tokens |
|---|---|---|---|
| 17 | full schema | 53/60 = 88.3% (95% CI 77.8 to 94.2%) | 4,357 |
| 17 | retrieval | 55/60 = 91.7% (95% CI 81.9 to 96.4%) | 3,272 |
| 36 | full schema | 53/60 = 88.3% (95% CI 77.8 to 94.2%) | 8,571 |
| 36 | retrieval | 52/60 = 86.7% (95% CI 75.8 to 93.1%) | 3,928 |
| 50 | full schema | 52/60 = 86.7% (95% CI 75.8 to 93.1%) | 9,530 |
| 50 | retrieval | 52/60 = 86.7% (95% CI 75.8 to 93.1%) | 3,928 |
| 104 | full schema | 55/60 = 91.7% (95% CI 81.9 to 96.4%) | 12,709 |
| 104 | retrieval | 52/60 = 86.7% (95% CI 75.8 to 93.1%) | 3,928 |
| 215 | full schema | 52/60 = 86.7% (95% CI 75.8 to 93.1%) | 18,618 |
| 215 | retrieval | 52/60 = 86.7% (95% CI 75.8 to 93.1%) | 3,868 |

At 17 tables: only retrieval right 3, only full schema right 1, exact McNemar p = 0.625.

At 36 tables: only retrieval right 3, only full schema right 4, exact McNemar p = 1.

At 50 tables: only retrieval right 4, only full schema right 4, exact McNemar p = 1.

At 104 tables: only retrieval right 3, only full schema right 6, exact McNemar p = 0.508.

At 215 tables: only retrieval right 4, only full schema right 4, exact McNemar p = 1.

What it means: on these questions retrieval did **not** make the answers more accurate. Strict accuracy is the same within noise at every size, also with the whole schema in the prompt. What retrieval changes is the prompt: it stays about the same size while the full schema grows with every table, and it keeps forbidden tables out. The full schema never overflowed the model's context window in this test, so the breaking point lies above the largest size and was not found. Both arms got the same retrieved solved examples, which also helps the full-schema arm to find the right tables. Source: `scale_accuracy.json`.

![Recall, accuracy and prompt tokens against the number of tables](clinical/scale.png)

## 7. Spider 2.0-Lite, local SQLite tasks

40 of 135 local tasks, 19 databases, model gemini:gemini-3.1-flash-lite, one model call per task, no examples, no repair loop. Accuracy uses the benchmark's own comparison functions.

* Every needed table found: 9/9 = 100.0% (95% CI 70.1 to 100.0%) (tasks with published reference SQL); share of needed tables found: 100.0%
* Accuracy with retrieval: 9/40 = 22.5% (95% CI 12.3 to 37.5%), median prompt 1,312 tokens
* Accuracy with the full schema: 10/40 = 25.0% (95% CI 14.2 to 40.2%), median prompt 1,719 tokens
* Table recall on all 135 local tasks: every needed table found for 22/24 = 91.7% (95% CI 74.2 to 97.7%) of those with published SQL (`spider2_lite_recall.json`)
* Only retrieval right: 2, only full schema right: 3, exact McNemar p = 1

| Database | Tables | Columns |
|---|---|---|
| oracle_sql | 38 | 124 |
| f1 | 29 | 228 |
| Baseball | 26 | 352 |
| bank_sales_trading | 19 | 106 |
| log | 19 | 88 |
| education_business | 18 | 98 |
| modern_data | 17 | 77 |
| sqlite-sakila | 16 | 89 |
| city_legislation | 15 | 133 |
| E_commerce | 11 | 70 |
| chinook | 11 | 64 |
| Brazilian_E_Commerce | 10 | 62 |
| complex_oracle | 10 | 140 |
| IPL | 8 | 52 |
| Airlines | 8 | 35 |
| EU_soccer | 7 | 199 |
| delivery_center | 7 | 59 |
| stacking | 7 | 40 |
| California_Traffic_Collision | 4 | 120 |

Source: `spider2_lite.json`.

## 8. Limitations

* **Small samples.** Ranges matter more than the headline number. Two systems whose ranges overlap are not shown to differ.
* **EHRSQL questions follow templates.** Most test questions use a sentence pattern that also occurs in the train split (with other
  values), and we retrieve train examples. Free-form questions of real staff would be harder. The data covers 94 patients of one
  hospital, years are shifted to about 2100, and most questions are about a single patient's stay.
* **The 30 role questions and the security set were written by the project**, and an early version of the pipeline was corrected after
  looking at them (the clinician prompt note; sorting by a masked birth date). They show that the rules work, not how a stranger's
  questions would score.
* **Synthea is simulated.** Its HbA1c values for diabetic patients are lower than in reality, so no medical conclusion can be drawn.
* **Small-cell suppression does not stop subtraction attacks** across two allowed answers (docs/PHI_POLICY.md).
* **Latency** is the model call as measured when the answer was first produced plus the code steps; waits caused by the free tier's rate
  limit are left out. It was measured on one laptop.
* **The scale test uses unrelated distractor tables.** A real hospital database has many similar tables, which is harder.
* **Gemini is a hosted model** that can change; the runs name one exact version. Answers are cached, so re-scoring is repeatable even if
  the model is not.
