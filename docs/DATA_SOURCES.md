# Data sources, licences and citations

No credentialed and no private patient data is used anywhere in this project. Nothing below is committed to the repository: the
files live in `datasets/` (git-ignored) and are rebuilt by scripts.

| Source | What we use | Where it goes | Licence |
|---|---|---|---|
| **EHRSQL 2024** (`glee4810/ehrsql-2024`) | `mimic_iv.sqlite` (17 tables, 111 columns, 94 patients) and the train / valid / test questions with gold SQL | `datasets/clinical/ehrsql-2024/`, PostgreSQL schema `ehrsql` | The 2024 repository's `LICENSE` file is **CC BY 4.0** (checked 2026-12-14). The original EHRSQL project states CC BY-SA 4.0. |
| **MIMIC-IV Clinical Database Demo 2.2** | Only indirectly: the EHRSQL database is derived from it | as above | Open Data Commons **ODbL v1.0** |
| **Synthea** (`synthetichealth/synthea`, release `master-branch-latest`, downloaded 2026-12-14, SHA-256 `1f3db1eba5fc…`) | 1,014 generated patients, CSV export | `datasets/clinical/synthea/`, PostgreSQL schema `synthea` | **Apache 2.0** |
| **Spider 1.0** | Schemas of unrelated databases as distractor tables in the scale test | `datasets/spider/` | CC BY-SA 4.0 |
| **Spider 2.0-Lite** (`xlang-ai/Spider2`) | Only the 135 local SQLite tasks, their databases, gold results and `evaluate.py` | `datasets/spider2/` | Repository: **MIT** |
| **Hugging Face models** | Embedding models and rerankers listed below | Hugging Face cache | See each model card |

Models compared: `BAAI/bge-small-en-v1.5`, `BAAI/bge-base-en-v1.5`, `intfloat/e5-base-v2`, `sentence-transformers/all-MiniLM-L6-v2`,
`nomic-ai/nomic-embed-text-v1.5`, `NeuML/pubmedbert-base-embeddings`, `ncbi/MedCPT-Query-Encoder`, `ncbi/MedCPT-Article-Encoder`, `ncbi/MedCPT-Cross-Encoder` (NCBI, public domain), `BAAI/bge-reranker-base`, `cross-encoder/ms-marco-MiniLM-L-6-v2`.

## How the Synthea data was made

`bash scripts/generate_synthea.sh`. Two runs with fixed seeds, one thread (so the output is repeatable), reference date 2026-12-01,
three years of history, state Massachusetts:

| Run | Seed | Requested living patients | Who |
|---|---|---|---|
| `cardio` | 101 | 550 | Age 35 to 85, kept only if they have type 2 diabetes or essential hypertension (`config/synthea/keep_cardiometabolic.json`) |
| `general` | 202 | 300 | Every age, no filter |

Synthea also writes patients who died, so the total is 1,014 (164 of them deceased). Counts per table: `docs/CLINICAL_DATA.md`.

## Citations

* Lee G., Hwang H., Bae S., Kwon Y., Shin W., Yang S., Seo M., Kim J.-Y., Choi E. *EHRSQL: A Practical Text-to-SQL Benchmark for
  Electronic Health Records.* NeurIPS 2022, Datasets and Benchmarks Track.
* Lee G., Kweon S., Bae S., Choi E. *Overview of the EHRSQL 2024 Shared Task on Reliable Text-to-SQL Modeling on Electronic Health
  Records.* Clinical NLP Workshop at NAACL 2024.
* Johnson A., Bulgarelli L., Pollard T., Horng S., Celi L. A., Mark R. *MIMIC-IV Clinical Database Demo* (version 2.2). PhysioNet, 2023.
* Walonoski J. et al. *Synthea: An approach, method, and software mechanism for generating synthetic patients and the synthetic
  electronic health care record.* Journal of the American Medical Informatics Association, 25(3), 2018.
* Yu T. et al. *Spider: A Large-Scale Human-Labeled Dataset for Complex and Cross-Domain Semantic Parsing and Text-to-SQL Task.* EMNLP 2018.
* Lei F. et al. *Spider 2.0: Evaluating Language Models on Real-World Enterprise Text-to-SQL Workflows.* ICLR 2025.

Check author lists and page numbers against the publisher's page before using these in a paper.
