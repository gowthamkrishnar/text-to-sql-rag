"""LangChain pieces: model factory, Chroma retriever with role filtering, prompt + structured output (no network)."""
import chromadb
import pytest
from chromadb.config import Settings as ChromaSettings
from langchain_core.embeddings import DeterministicFakeEmbedding
from langchain_core.runnables import RunnableLambda

from app.core.config import settings
from app.lc import models
from app.lc.chain import SQLAnswer, SQL_PROMPT, generate_sql, schema_for_prompt
from app.lc.retriever import LangChainRetriever, example_filter
from app.services.sql_validator import SQLValidationError

SCHEMA = {
    "students": {"columns": ["student_id", "first_name", "email", "cgpa", "department_id"],
                 "detailed_columns": ["student_id INTEGER", "first_name VARCHAR", "email VARCHAR", "cgpa NUMERIC",
                                      "department_id INTEGER"],
                 "primary_keys": ["student_id"],
                 "foreign_keys_struct": [{"columns": ["department_id"], "ref_table": "departments",
                                          "ref_columns": ["department_id"]}]},
    "departments": {"columns": ["department_id", "department_name"],
                    "detailed_columns": ["department_id INTEGER", "department_name VARCHAR"],
                    "primary_keys": ["department_id"], "foreign_keys_struct": []},
    "employees": {"columns": ["emp_id", "emp_name", "salary"],
                  "detailed_columns": ["emp_id INTEGER", "emp_name VARCHAR", "salary NUMERIC"],
                  "primary_keys": ["emp_id"], "foreign_keys_struct": []},
}
EXAMPLES = [
    {"id": "e1", "question": "Average cgpa of students", "sql": "SELECT AVG(cgpa) FROM students;"},
    {"id": "e2", "question": "Highest salary", "sql": "SELECT MAX(salary) FROM employees;"},
    {"id": "e3", "question": "Students per department",
     "sql": "SELECT d.department_name, COUNT(*) FROM students s JOIN departments d "
            "ON s.department_id = d.department_id GROUP BY d.department_name;"},
]


@pytest.fixture
def retriever():
    client = chromadb.EphemeralClient(settings=ChromaSettings(anonymized_telemetry=False))
    return LangChainRetriever(DeterministicFakeEmbedding(size=16), SCHEMA, "fake_test", client=client,
                              examples=EXAMPLES)


# --- model factory ------------------------------------------------------------------------

def test_factory_switches_provider_by_env(monkeypatch):
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "test-key-not-real")
    monkeypatch.setenv("LLM_PROVIDER", "ollama")
    assert type(models.get_llm()).__name__ == "ChatOllama"
    assert type(models.get_embeddings()).__name__ == "OllamaEmbeddings"
    assert models.get_llm().temperature == 0
    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    assert type(models.get_llm()).__name__ == "ChatGoogleGenerativeAI"
    assert type(models.get_embeddings()).__name__ == "GoogleGenerativeAIEmbeddings"


def test_unknown_provider_and_missing_key_are_clear_errors(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "gpt")
    with pytest.raises(models.ProviderUnavailable, match="Unknown LLM_PROVIDER"):
        models.get_llm()
    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    with pytest.raises(models.ProviderUnavailable, match="GEMINI_API_KEY"):
        models.get_llm()


# --- retriever with role filtering ------------------------------------------------------------

def test_retrieval_never_returns_a_forbidden_table(retriever):
    res = retriever.retrieve("salary of employees", allowed={"students", "departments"}, table_k=3)
    assert res.tables and set(res.tables) <= {"students", "departments"}
    assert all(t != "employees" for t, _ in res.table_scores)


def test_examples_touching_a_forbidden_table_are_filtered_in_chroma(retriever):
    res = retriever.retrieve("highest salary", allowed={"students", "departments"}, example_k=3)
    sqls = " ".join(e["sql"] for e in res.examples)
    assert "employees" not in sqls and len(res.examples) == 2


def test_all_tables_when_no_restriction_and_holdout(retriever):
    res = retriever.retrieve("Highest salary", allowed=None, table_k=3, example_k=3, holdout=True)
    assert "employees" in res.tables
    assert all(e["question"] != "Highest salary" for e in res.examples)


def test_example_filter_shape():
    assert example_filter(["a", "b"], None) is None
    assert example_filter(["a", "b"], {"a", "b"}) is None
    assert example_filter(["a", "b"], {"a"}) == {"uses_b": False}
    assert example_filter(["a", "b", "c"], {"a"}) == {"$and": [{"uses_b": False}, {"uses_c": False}]}


def test_langchain_retriever_object_respects_filter(retriever):
    docs = retriever.as_table_retriever({"departments"}, k=3).invoke("anything")
    assert [d.metadata["table"] for d in docs] == ["departments"]


# --- prompt and structured output -------------------------------------------------------------

def test_hidden_columns_never_reach_the_prompt():
    text = schema_for_prompt(SCHEMA, ["students"], {"students": {"email", "first_name"}})
    assert "email" not in text and "first_name" not in text and "cgpa" in text


def test_prompt_template_has_schema_examples_and_question():
    msgs = SQL_PROMPT.format_messages(dialect="PostgreSQL", schema="CREATE TABLE t (x INT);", examples="Q: a\nSQL: b;",
                                      column_rule="cols", extra_rules="", question="how many?", feedback="")
    assert "CREATE TABLE t" in msgs[0].content and "Q: a" in msgs[0].content and "how many?" in msgs[1].content


class FakeStructured:
    """Stands in for a chat model: with_structured_output returns a Runnable producing a fixed answer."""

    def __init__(self, sql):
        self.sql = sql
        self.seen = []

    def with_structured_output(self, schema):
        def run(prompt_value):
            self.seen.append(prompt_value.to_string())
            return schema(sql=self.sql, tables_used=["students"], reasoning="test")
        return RunnableLambda(run)


def test_structured_answer_is_validated_by_the_old_guardrail():
    fake = FakeStructured("SELECT cgpa FROM students")
    ans = generate_sql(models.structured_llm(SQLAnswer, llm=fake), "q", "schema", "examples")
    assert isinstance(ans, SQLAnswer) and ans.sql == "SELECT cgpa FROM students;"
    with pytest.raises(SQLValidationError):
        generate_sql(models.structured_llm(SQLAnswer, llm=FakeStructured("DROP TABLE students")), "q", "s", "e")


def test_index_build_continues_after_a_rate_limit():
    """The batches saved before the embedding service refused are kept, and only the missing texts are embedded later."""
    class Limited(DeterministicFakeEmbedding):
        left: int = 45
        seen: list = []

        def embed_documents(self, texts):
            if len(texts) > self.left:
                raise RuntimeError("429 daily limit")
            self.left -= len(texts)
            self.seen.extend(texts)
            return super().embed_documents(texts)

    emb = Limited(size=8)
    examples = [{"id": f"x{i}", "question": f"question {i}", "sql": "SELECT cgpa FROM students"} for i in range(60)]
    client = chromadb.EphemeralClient(settings=ChromaSettings(anonymized_telemetry=False))
    r = LangChainRetriever(emb, SCHEMA, "resume_test", client=client, examples=examples)
    with pytest.raises(RuntimeError):
        r.ensure_built()
    assert 0 < r.example_store._collection.count() < 60
    emb.left = 1000
    r.ensure_built()
    assert r.example_store._collection.count() == 60
    assert len(emb.seen) == len(set(emb.seen)) == 60 + len(SCHEMA)


def test_local_models_get_room_for_long_prompts():
    from app.lc.models import get_chat_models

    llm = get_chat_models("ollama:any-model")[0]
    assert llm.num_ctx >= 8192
    assert 1000 <= llm.num_predict <= 2000      # an endless answer must stop
