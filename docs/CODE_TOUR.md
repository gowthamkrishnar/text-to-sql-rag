# Code tour: what to read, in which order

About 90 minutes for parts 1 to 4. Keep `docs/CLINICAL_LEARNING_GUIDE.md` next to it.

## 1. The rules (10 minutes)
1. **`config/clinical_policies.yaml`**: who may see what. Look for `row_filters` under `clinician` and `min_group_size` under `researcher`. Everything in part 2 only enforces this file.
2. **`config/users.yaml`**: which login has which role, and the clinician's `provider_id`.

## 2. The pipeline (30 minutes)
3. **`backend/app/api/clinical.py`**: the web address `/clinical/ask`. See how the user comes from the header and never from the request body.
4. **`backend/app/clinical/service.py`**: `make_clinical_deps()` plugs schema, policies, retriever, model and database into the graph. `embedding_name()` refuses cloud embeddings for local models.
5. **`backend/app/lc/graph.py`**: the heart. Read `build_graph()` from top to bottom: first the nodes, then the edges. Find `_after_validate`: security problems go to `audit`, never to `repair_sql`.
6. **`backend/app/lc/chain.py`**: the prompt (`CLINICAL_SYSTEM_TEMPLATE`) and the answer format (`ClinicalSQLAnswer` with `answerable`).
7. **`backend/app/lc/retriever.py`**: `retrieve()`. Follow the variable `top`: vector hits, then tables of solved examples, then foreign keys.

## 3. Security (30 minutes)
8. **`backend/app/security/policy.py`**: turns the YAML into `Policy` objects. `bind()` puts the provider ID into the row filters and refuses odd values.
9. **`backend/app/security/permissions.py`**: `check_query()`, numbered steps 1 to 10. `_sources()` follows an output column back to its real table.
10. **`backend/app/security/small_cells.py`**: start with the text at the top, then `guard_query()` and `suppress()`, then `_contributes()` (who is behind one aggregate).
11. **`backend/app/security/row_filters.py`**: short; replaces a table by a filtered sub-query.
12. **`backend/app/security/masking.py`** and **`audit.py`**: the last step and the log.

## 4. Proof that it works (20 minutes)
13. **`backend/tests/test_clinical_security.py`**: the best summary of the rules. Read the lists `GOOD` and `REFUSED`, then `test_visible_rows_really_depend_on_at_least_k_patients`.
14. **`evals/clinical/oracle.py`**: the leak checker. It looks only at returned rows and shares no code with `app/security`.
15. **`evals/clinical/ehrsql_eval.py`**: `questions()` (fixed sample), `evaluate()`, `score()`.
16. **`evals/clinical/stats.py`**: Wilson interval and McNemar test in a few lines.
17. **`backend/app/services/result_compare.py`**: strict against lenient.

## 5. Data (when you need it)
18. **`backend/app/clinical/datasets.py`**: facts about each dataset: patient keys, prompt notes, "today".
19. **`backend/app/clinical/synthea_schema.py`**, **`scripts/load_synthea.py`**, **`scripts/load_ehrsql.py`**: tables and loading. `CARE_TEAM_SQL` derives the care team.
20. **`scripts/build_clinical_cards.py`**: the table descriptions that retrieval searches.

## 6. Dashboard
See `docs/FRONTEND_GUIDE.md`.

## The older parts
`backend/app/services/` and `backend/app/api/endpoints.py` are the original university demo without roles. `docs/LEARNING_GUIDE.md` covers them and the first LangGraph version.
