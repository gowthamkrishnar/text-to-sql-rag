import os
from typing import Optional

from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    model_config = SettingsConfigDict(extra="ignore", env_file=".env", case_sensitive=True)

    PROJECT_NAME: str = "AI-Powered Text-to-SQL System"
    API_V1_STR: str = "/api"
    
    # Database Settings
    POSTGRES_USER: str = os.getenv("POSTGRES_USER", "postgres")
    POSTGRES_PASSWORD: str = os.getenv("POSTGRES_PASSWORD", "postgrespassword")
    POSTGRES_SERVER: str = os.getenv("POSTGRES_SERVER", "localhost")
    POSTGRES_PORT: str = os.getenv("POSTGRES_PORT", "5432")
    POSTGRES_DB: str = os.getenv("POSTGRES_DB", "text2sql_db")
    
    @property
    def DATABASE_URL(self) -> str:
        return f"postgresql+psycopg2://{self.POSTGRES_USER}:{self.POSTGRES_PASSWORD}@{self.POSTGRES_SERVER}:{self.POSTGRES_PORT}/{self.POSTGRES_DB}"

    # Safe execution limits for generated / user-edited SQL
    QUERY_TIMEOUT_MS: int = 5000             # a query running longer than this is cancelled
    QUERY_MAX_ROWS: int = 1000               # at most this many rows are returned
    # Before running, ask PostgreSQL's planner how much work the query is. If any step is expected to handle
    # more rows than this, the query is not run until the user confirms (QUERY_COST_CHECK=false turns it off).
    QUERY_COST_CHECK: bool = True
    QUERY_MAX_ESTIMATED_ROWS: int = 1_000_000
    # Read-only database role used to run queries (created by database/reader_role.sql).
    # If it cannot log in, queries still run on the main user inside a read-only transaction.
    POSTGRES_READER_USER: str = "text2sql_reader"
    POSTGRES_READER_PASSWORD: str = "readerpassword"
    # When generated SQL fails in the database, send the error back to the model for a corrected query
    SQL_REPAIR_ENABLED: bool = True
    SQL_REPAIR_MAX_RETRIES: int = 1

    # Google Gemini AI Model Settings
    GEMINI_API_KEY: str = os.getenv("GEMINI_API_KEY", "")
    GEMINI_MODEL: str = os.getenv("GEMINI_MODEL", "gemini-flash-lite-latest")

    # RAG (retrieval-augmented prompting) settings. All can be overridden in .env.
    GEMINI_EMBEDDING_MODEL: str = "gemini-embedding-001"
    RAG_EMBEDDING_DIM: int = 768
    RAG_EMBED_TIMEOUT: float = 10.0          # seconds per embedding request (online path)
    RAG_EMBED_MAX_RETRIES: int = 2           # keep low online so a quota error cannot stall a request
    RAG_VECTOR_BACKEND: str = "chroma"       # "chroma" or "memory"
    RAG_STORE_PATH: str = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "rag_store"))
    RAG_SCHEMA_ENABLED: bool = True          # retrieves only the relevant tables (min-tables 1 = always, even for the 11-table demo DB)
    RAG_SCHEMA_MIN_TABLES: int = 1
    RAG_SCHEMA_TOP_K: int = 4
    RAG_SCHEMA_MAX_TABLES: int = 6
    RAG_EXAMPLES_ENABLED: bool = True        # falls back to built-in examples until the index is built
    RAG_EXAMPLES_TOP_K: int = 4
    # which example sources may be retrieved: "project" = this app's own examples only;
    # "project,spider" also allows Spider pairs from unrelated databases
    RAG_EXAMPLE_SOURCES: str = "project"
    # Prompt annotations: table descriptions + allowed values of small-choice text columns
    SCHEMA_DESCRIPTIONS: bool = True
    SCHEMA_VALUE_HINTS: bool = True
    SCHEMA_HINT_MAX_VALUES: int = 12
    SCHEMA_INCLUDE_KEYS: bool = True         # add PRIMARY KEY / FOREIGN KEY info to the prompt schema

    # --- LangChain / LangGraph pipeline (POST /ask). The old pipeline above is unchanged. ---
    # Which model provider LangChain uses: "gemini" (cloud) or "ollama" (local, no data leaves the machine)
    LLM_PROVIDER: str = "gemini"
    OLLAMA_BASE_URL: str = "http://localhost:11434"
    OLLAMA_MODEL: str = "llama3.1:8b"
    OLLAMA_NUM_CTX: int = 8192               # room for prompt + answer. Ollama used 4096 here, too small for our longest prompts
    OLLAMA_MAX_ANSWER: int = 1500            # tokens; a small model sometimes repeats itself without end
    OLLAMA_EMBED_MODEL: str = "nomic-embed-text"
    LLM_TEMPERATURE: float = 0.0
    # Separate Chroma folder for the LangChain collections, so the old index is never touched
    LC_STORE_PATH: str = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "rag_store_lc"))
    LC_TABLE_TOP_K: int = 4
    LC_EXAMPLE_TOP_K: int = 4
    LC_MAX_TABLES: int = 6
    LC_MAX_REPAIRS: int = 2                  # repair_sql retries in the graph (security failures are never retried)
    LC_MAX_REPAIRS_LOCAL: int = 4            # same for local (Ollama) models: small models break SQL more often
    LC_ANSWER_WITH_LLM: bool = False         # False = template summary (no extra model call, no data sent for it)
    # LangGraph RetryPolicy for TEMPORARY failures of a model/embedding call (rate limit, 5xx, timeout, connection).
    # Separate from LC_MAX_REPAIRS: a retry repeats the same call; a repair asks the model to fix broken SQL.
    LC_TRANSIENT_ATTEMPTS: int = 3           # attempts per step, including the first
    LC_TRANSIENT_BACKOFF_S: float = 2.0      # wait before the 1st retry; doubles each time (max 20 s)

    # --- Clinical mode (POST /clinical/ask; datasets `synthea` and `ehrsql`, see docs/CLINICAL_DATA.md) ---
    # Read-only login that can see ONLY the clinical schemas; the login of the old API has no right to read them.
    CLINICAL_READER_USER: str = "clinical_reader"
    CLINICAL_READER_PASSWORD: str = "clinicalreaderpassword"
    # Embedding model for table and example retrieval:
    #   gemini                        Google gemini-embedding-001 (default when the language model is Gemini)
    #   hf:BAAI/bge-base-en-v1.5      a Hugging Face model running on this machine (sentence-transformers)
    #   ollama:nomic-embed-text       an Ollama embedding model
    # Empty = gemini for Gemini, CLINICAL_LOCAL_EMBEDDING for local models (so no patient-related text leaves the machine).
    CLINICAL_EMBEDDING: str = ""
    CLINICAL_LOCAL_EMBEDDING: str = "hf:intfloat/e5-base-v2"
    CLINICAL_RERANKER: str = ""              # e.g. hf:BAAI/bge-reranker-base; empty = off
    CLINICAL_TABLE_TOP_K: int = 5
    CLINICAL_MAX_TABLES: int = 9
    CLINICAL_TABLES_FROM_EXAMPLES: int = 3   # also include the tables used by the 3 most similar solved examples
    CLINICAL_EXAMPLE_TOP_K: int = 6
    # Offline option for development without Docker: folder with synthea.sqlite (scripts/load_synthea.py --sqlite) and the
    # EHRSQL repository. Empty = PostgreSQL, which is what the demo and the Docker setup use.
    CLINICAL_SQLITE_DIR: str = ""
    CLINICAL_RESULTS_DIR: str = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", "results", "clinical"))
    # Local demo only: lets the dashboard switch users without a key (X-Demo-User header). Never enable on a server.
    DEMO_MODE: bool = False

    # --- Token cost. Prices in US dollars per 1 million tokens; copy them from the provider's pricing page.
    # Left empty on purpose: no price is guessed. Empty = cost is reported as "not set". Ollama is always 0.
    LLM_PRICE_INPUT_PER_1M: Optional[float] = None
    LLM_PRICE_OUTPUT_PER_1M: Optional[float] = None

    # --- LangSmith tracing of the LangGraph pipeline (and the old pipeline's Gemini call). Off by default.
    # Result rows and answer text are removed from every trace before it is sent (app/lc/tracing.py).
    # Use LC_TRACING, NOT LANGSMITH_TRACING: the latter turns on LangChain's own tracer without that redaction.
    LC_TRACING: bool = False
    LANGSMITH_API_KEY: str = ""
    LANGSMITH_PROJECT: str = "text-to-sql-rag"
    LANGSMITH_ENDPOINT: str = ""             # empty = LangSmith cloud default; set for EU or self-hosted

    # --- Langfuse tracing of the LangGraph pipeline, on your own machine (docs/LANGFUSE.md). Off by default.
    # Same redaction as above. The address has no cloud default, so traces cannot leave the machine by accident.
    LANGFUSE_TRACING: bool = False
    LANGFUSE_PUBLIC_KEY: str = ""
    LANGFUSE_SECRET_KEY: str = ""
    LANGFUSE_BASE_URL: str = "http://localhost:3100"

    # --- Role-based access control (see config/rbac_policies.yaml and config/users.yaml) ---
    RBAC_CONFIG_DIR: str = ""                # empty = auto-detect the repository's config/ folder
    AUDIT_DB_PATH: str = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "audit_log.db"))

    # CORS
    CORS_ORIGINS: list[str] = [
        "http://localhost:3000",
        "http://localhost:5173",
        "http://127.0.0.1:3000",
        "http://localhost:8000",
    ]

settings = Settings()
