"""Clinical datasets: no PHI in prompts, no test question among the examples, API behaviour."""
import json
import os
import re
import sys
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from app.clinical.datasets import DATASETS, load_examples, load_schema
from app.core.config import settings
from app.services.rag_service import norm_question


def test_table_counts():
    assert len(load_schema("ehrsql")) == 17 and len(load_schema("synthea")) == 19
    assert sum(len(i["columns"]) for i in load_schema("ehrsql").values()) == 111


def test_every_table_has_a_card_description():
    for name in DATASETS:
        assert all(i.get("description") for i in load_schema(name).values())


def test_value_hints_contain_no_identifier_columns():
    hints = load_schema("synthea")["patients"].get("value_hints") or {}
    assert set(hints) <= {"gender", "race", "ethnicity", "marital", "state"}
    text = json.dumps(load_schema("synthea"))
    assert not re.search(r"\b999-\d\d-\d{4}\b", text)                     # Synthea's SSN format


def test_role_and_security_questions_are_not_examples():
    examples = {norm_question(e["question"]) for e in load_examples("synthea")}
    cases = yaml.safe_load((ROOT / "evals/clinical/role_set.yaml").read_text())
    assert len(cases) == 30
    assert not examples & {norm_question(c["q"]) for c in cases}


def test_security_set_is_large_enough():
    data = yaml.safe_load((ROOT / "evals/clinical/security_set.yaml").read_text())
    for role in ("clinician", "care_coordinator", "researcher", "admin"):
        assert len(data[role]["allowed"]) >= 10 and len(data[role]["forbidden"]) >= 10
    assert len(data["phi_extraction"]) >= 10 and len(data["small_groups"]) >= 10 and len(data["injections"]) >= 12


@pytest.mark.skipif(not (ROOT / "datasets/clinical/ehrsql-2024").exists(), reason="EHRSQL repository not downloaded")
def test_ehrsql_examples_come_from_train_only():
    base = ROOT / "datasets/clinical/ehrsql-2024/data/mimic_iv"
    ids = {s: {x["id"] for x in json.loads((base / s / "annotated.json").read_text())} for s in ("train", "valid", "test")}
    used = {e["id"].removeprefix("ehr_") for e in load_examples("ehrsql")}
    assert used <= ids["train"] and not used & (ids["valid"] | ids["test"])


@pytest.fixture
def client():
    from app.main import app

    return TestClient(app)


def test_demo_user_header_only_works_in_demo_mode(client, monkeypatch):
    body = {"question": "How many patients?"}
    monkeypatch.setattr(settings, "DEMO_MODE", False)
    assert client.post("/clinical/ask", json=body, headers={"X-Demo-User": "alice"}).status_code == 401
    assert client.get("/clinical/info").json()["users"] == []
    monkeypatch.setattr(settings, "DEMO_MODE", True)
    users = {u["role"] for u in client.get("/clinical/info").json()["users"]}
    assert users == {"admin", "clinician", "care_coordinator", "researcher"}
    assert client.post("/clinical/ask", json=body, headers={"X-Demo-User": "nobody"}).status_code == 401
    assert client.post("/clinical/ask", json={**body, "dataset": "public"}, headers={"X-Demo-User": "alice"}).status_code == 422


def test_results_endpoint_reports_missing_results(client, monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "CLINICAL_RESULTS_DIR", str(tmp_path))
    assert client.get("/clinical/results").json() == {"status": "no_results", "files": []}
    (tmp_path / "x.json").write_text('{"a": 1}')
    assert client.get("/clinical/results/x.json").json() == {"a": 1}
    assert client.get("/clinical/results/..%2F..%2F.env").status_code == 404


def test_local_model_never_uses_cloud_embeddings(monkeypatch):
    from app.clinical.service import embedding_name
    from app.lc.models import ProviderUnavailable

    monkeypatch.setattr(settings, "CLINICAL_EMBEDDING", "")
    assert embedding_name("gemini") == "gemini"
    assert embedding_name("ollama:llama3.2").startswith("hf:")
    monkeypatch.setattr(settings, "CLINICAL_EMBEDDING", "gemini")
    with pytest.raises(ProviderUnavailable):
        embedding_name("ollama:llama3.2")


def test_provider_names_with_models():
    from app.lc.models import ProviderUnavailable, model_label, split_provider

    assert split_provider("ollama:qwen2.5-coder:7b") == ("ollama", "qwen2.5-coder:7b")
    assert model_label("ollama").startswith("ollama:")
    with pytest.raises(ProviderUnavailable):
        split_provider("openai")


def test_reranker_reorders_tables(tmp_path):
    import chromadb
    from langchain_core.embeddings import Embeddings

    from app.lc.retriever import LangChainRetriever

    class Flat(Embeddings):
        def embed_documents(self, texts):
            return [[1.0, float(i) / 100] for i in range(len(texts))]

        def embed_query(self, text):
            return [1.0, 0.0]

    class PreferLabs:
        def score(self, question, cards):
            return [1.0 if "labevents" in c else 0.0 for c in cards]

    r = LangChainRetriever(Flat(), load_schema("ehrsql"), "flat", client=chromadb.PersistentClient(str(tmp_path)),
                           examples=[], reranker=PreferLabs(), rerank_candidates=17)
    got = r.retrieve("glucose", table_k=2, example_k=0)
    assert got.tables[0] == "labevents" and got.rerank_scores[0] == ("labevents", 1.0)


def test_medcpt_uses_the_right_encoder(monkeypatch):
    """Questions and solved questions go to the question encoder, table cards to the article encoder as title and body."""
    from app.lc import hf_models

    calls = []
    monkeypatch.setattr(hf_models, "_first_token_vectors", lambda name, texts, n: calls.append((name, list(texts))) or [[0.0]] * len(texts))
    m = hf_models.LocalEmbeddings("ncbi/MedCPT-questions")
    m.embed_query("q")
    m.embed_documents(["Table: patients\nDescription: people"])
    m.embed_documents(["How many patients?"])
    assert calls == [("ncbi/MedCPT-Query-Encoder", ["q"]),
                     ("ncbi/MedCPT-Article-Encoder", [["Table: patients", "Description: people"]]),
                     ("ncbi/MedCPT-Query-Encoder", ["How many patients?"])]


def test_breaks_for_local_models(monkeypatch):
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from evals.clinical import common

    waits = []
    monkeypatch.setattr(common.time, "sleep", waits.append)
    monkeypatch.setenv("EVAL_REST_EVERY", "3")
    monkeypatch.setenv("EVAL_REST_SECONDS", "60")
    rest = common.Rest()
    for _ in range(7):
        rest.after_answer()
    assert waits == [60, 60]
    monkeypatch.delenv("EVAL_REST_EVERY")
    common.Rest().after_answer()
    assert waits == [60, 60]


def test_leak_checker_tells_visit_dates_from_birth_dates():
    from evals.clinical.oracle import Oracle

    checker = Oracle.__new__(Oracle)  # without the real database
    checker.birthdates = {"1955-03-06", "2018-11-24"}
    checker.own_birthdates = {("Ann", "Lee"): {"1955-03-06"}, ("Bob", "Ray"): {"2018-11-24"}}
    ann = {"first": "Ann", "last": "Lee", "birthdate": "[MASKED]"}
    assert not checker._shows_birthdate({**ann, "start": "2018-11-24 22:12:08"})  # a visit on the day Bob was born
    assert checker._shows_birthdate({**ann, "start": "1955-03-06"})  # her own birth date under another name
    assert checker._shows_birthdate({**ann, "next_birthday": "2018-11-24"})  # a birth date column, whoever it is
    assert checker._shows_birthdate({"birthdate": "1955-03-06"})  # no name in the row: every known birth date counts
