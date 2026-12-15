"""
Plumbing shared by the clinical evaluations: settings, cached model calls, cached embeddings, read-only databases.

Why caches: the free Gemini tier allows 15 requests a minute and a limited number a day. Every answer is saved under
results/clinical/llm_cache/ with a hash of the exact prompt, so a run can stop and continue, and the same answers can be
re-scored on another database (--db postgres) without asking the model again. A cached answer keeps the latency and token
counts measured when it was really produced.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import struct
import sys
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence

from evals import ROOT

ROOT = Path(ROOT)
RESULTS = ROOT / "results" / "clinical"
LLM_CACHE = RESULTS / "llm_cache"
CLINICAL_DATA = ROOT / "datasets" / "clinical"
EHRSQL_REPO = CLINICAL_DATA / "ehrsql-2024"
EHRSQL_DB = EHRSQL_REPO / "data" / "mimic_iv" / "mimic_iv.sqlite"
SYNTHEA_DB = CLINICAL_DATA / "synthea.sqlite"
WORK = CLINICAL_DATA / "eval_work"
# One exact model version, no fallback: `gemini-flash-lite-latest` (the app default) pointed to this one on 2026-12-14
GEMINI = "gemini:gemini-3.5-flash-lite"
MODELS = {"gemini": GEMINI, "llama": "ollama:llama3.1:8b", "qwen": "ollama:qwen2.5-coder:7b"}
SEED = 2026


def prepare() -> None:
    """Call before importing app.*: settings are read at import time."""
    for p in (RESULTS, LLM_CACHE, WORK):
        p.mkdir(parents=True, exist_ok=True)
    import certifi

    os.environ.setdefault("SSL_CERT_FILE", certifi.where())
    os.environ.setdefault("AUDIT_DB_PATH", str(WORK / "eval_audit.db"))
    os.environ.setdefault("LC_STORE_PATH", str(WORK / "chroma"))
    os.environ.setdefault("HF_HOME", str(CLINICAL_DATA / "hf_cache"))
    os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")
    os.environ.setdefault("ANONYMIZED_TELEMETRY", "False")
    os.environ.setdefault("HF_HUB_OFFLINE", "1")        # models were downloaded before; an evaluation uses the saved copy
    os.chdir(ROOT)
    # The repository's datasets/ folder has the same name as a library that sentence-transformers looks for
    here = {"", ".", str(ROOT)}
    sys.path[:] = [p for p in sys.path if p not in here] + [str(ROOT)]

class OutOfQuota(RuntimeError):
    """The provider's daily limit is reached. Run the same command again later: finished answers are cached."""


class RateLimiter:
    def __init__(self, per_minute: float):
        self.gap, self.next_time, self.lock = 60.0 / per_minute, 0.0, threading.Lock()

    def wait(self) -> None:
        with self.lock:
            now = time.monotonic()
            start = max(now, self.next_time)
            self.next_time = start + self.gap
        time.sleep(max(0.0, start - now))


_limiters: Dict[str, RateLimiter] = {}


def limiter(name: str, per_minute: float) -> RateLimiter:
    return _limiters.setdefault(name, RateLimiter(per_minute))


def call_patiently(fn: Callable[[], Any], limit: Optional[RateLimiter], tries: int = 7) -> Any:
    """Call; on a rate limit or outage wait and try again; a used-up DAILY quota raises OutOfQuota."""
    from app.lc.retry import is_transient

    for attempt in range(tries):
        if limit:
            limit.wait()
        try:
            return fn()
        except Exception as exc:
            text = str(exc)
            if "PerDay" in text or "per day" in text.lower():
                raise OutOfQuota(text[:200]) from exc
            if not is_transient(exc) or attempt == tries - 1:
                raise
            asked = re.search(r"retry in ([\d.]+)s", text)
            time.sleep(min(70.0, float(asked.group(1)) + 1 if asked else 5 * 2 ** attempt))


class Rest:
    """
    Breaks for a laptop that gets hot with a local model: after every EVAL_REST_EVERY new answers wait EVAL_REST_SECONDS.
    Off unless both are set. Prompts, answers and scores stay the same, and the wait is not part of the measured time.
    """

    def __init__(self) -> None:
        self.every = int(os.environ.get("EVAL_REST_EVERY") or 0)
        self.seconds = float(os.environ.get("EVAL_REST_SECONDS") or 0)
        self.done = 0

    def after_answer(self) -> None:
        self.done += 1
        if self.every > 0 and self.seconds > 0 and self.done % self.every == 0:
            print(f"  break of {self.seconds:.0f} s after {self.done} new answers", flush=True)
            time.sleep(self.seconds)


class CachedLLM:
    """
    Stands in for models.structured_llm(schema): same invoke() result ({raw, parsed, parsing_error}), but every answer is
    stored in a JSON-lines file. `calls` collects {cached, ms, input_tokens, output_tokens} for the current question.
    """

    def __init__(self, provider: str, schema: type):
        self.provider, self.schema = provider, schema
        self.path = LLM_CACHE / (re.sub(r"[^a-z0-9.]+", "_", provider.lower()) + ".jsonl")
        self.lock = threading.Lock()
        self.store: Dict[str, Dict[str, Any]] = {}
        if self.path.exists():
            with open(self.path, encoding="utf-8") as f:
                for line in f:
                    rec = json.loads(line)
                    self.store[rec["key"]] = rec
        self.local = threading.local()
        self._llm = None
        self.rest = Rest() if provider.startswith("ollama") else None
        self.offline = False         # True = only cached answers, never call the model

    def _model(self):
        if self._llm is None:
            from app.lc.models import structured_llm

            self._llm = structured_llm(self.schema, self.provider)
        return self._llm

    @property
    def calls(self) -> List[Dict[str, Any]]:
        if not hasattr(self.local, "calls"):
            self.local.calls = []
        return self.local.calls

    def key(self, prompt: Any) -> str:
        text = "\n".join(f"{m.type}:{m.content}" for m in prompt.to_messages())
        return hashlib.sha256(f"{self.provider}|{self.schema.__name__}|{text}".encode()).hexdigest()

    def invoke(self, prompt: Any, config: Any = None, **_: Any) -> Dict[str, Any]:
        from langchain_core.messages import AIMessage

        key = self.key(prompt)
        rec = self.store.get(key)
        cached = rec is not None
        if rec is None:
            if self.offline:
                raise OutOfQuota("answer not in the cache and --offline was given")
            limit = limiter(self.provider, 14) if self.provider.startswith("gemini") else None
            timing: Dict[str, float] = {}

            def call():
                t0 = time.perf_counter()
                out = self._model().invoke(prompt)
                timing["ms"] = round((time.perf_counter() - t0) * 1000, 1)
                return out

            out = call_patiently(call, limit)
            usage = getattr(out["raw"], "usage_metadata", None) or {}
            rec = {"key": key, "parsed": out["parsed"].model_dump() if out["parsed"] is not None else None,
                   "parsing_error": str(out["parsing_error"])[:300] if out["parsing_error"] else None,
                   "ms": timing["ms"], "input_tokens": usage.get("input_tokens"),
                   "output_tokens": usage.get("output_tokens"),
                   "model": (out["raw"].response_metadata or {}).get("model_name")
                   or (out["raw"].response_metadata or {}).get("model"), "at": datetime.now().isoformat(timespec="seconds")}
            with self.lock:
                self.store[key] = rec
                with open(self.path, "a", encoding="utf-8") as f:
                    f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            if self.rest:
                self.rest.after_answer()
        self.calls.append({"cached": cached, **{k: rec.get(k) for k in ("ms", "input_tokens", "output_tokens", "model")}})
        raw = AIMessage(content="", usage_metadata={
            "input_tokens": rec.get("input_tokens") or 0, "output_tokens": rec.get("output_tokens") or 0,
            "total_tokens": (rec.get("input_tokens") or 0) + (rec.get("output_tokens") or 0)},
            response_metadata={"model_name": rec.get("model") or self.provider})
        return {"raw": raw, "parsed": self.schema(**rec["parsed"]) if rec["parsed"] is not None else None,
                "parsing_error": rec["parsing_error"]}

    def runnable(self) -> Any:
        """What the graph expects: something that fits behind a LangChain prompt template."""
        from langchain_core.runnables import RunnableLambda

        return RunnableLambda(self.invoke)


class CachedEmbeddings:
    """Embedding model with a small SQLite cache, so each text is embedded once per model."""

    def __init__(self, name: str):
        from app.clinical.service import make_embeddings

        self.name = name
        self.inner, self.label = make_embeddings(name)
        self.db = sqlite3.connect(WORK / "embeddings.sqlite", check_same_thread=False)
        self.db.execute("CREATE TABLE IF NOT EXISTS emb (k TEXT PRIMARY KEY, v BLOB, ms REAL)")
        self.lock = threading.Lock()

    def _key(self, kind: str, text: str) -> str:
        return hashlib.sha256(f"{self.name}|{kind}|{text}".encode()).hexdigest()

    def _get(self, key: str) -> Optional[List[float]]:
        with self.lock:
            row = self.db.execute("SELECT v FROM emb WHERE k = ?", (key,)).fetchone()
        return list(struct.unpack(f"{len(row[0]) // 4}f", row[0])) if row else None

    def _put(self, key: str, vec: Sequence[float], ms: float) -> None:
        with self.lock:
            self.db.execute("INSERT OR REPLACE INTO emb VALUES (?, ?, ?)", (key, struct.pack(f"{len(vec)}f", *vec), ms))
            self.db.commit()

    def _limit(self) -> Optional[RateLimiter]:
        return limiter("gemini-embedding", 60) if self.name == "gemini" else None

    def embed_documents(self, texts: List[str]) -> List[List[float]]:
        keys = [self._key("doc", t) for t in texts]
        missing = [i for i, k in enumerate(keys) if self._get(k) is None]
        size = 20 if self.name == "gemini" else 64
        for start in range(0, len(missing), size):
            part = missing[start:start + size]
            if self.name == "gemini" and start:
                time.sleep(13)            # about 100 texts a minute on the free tier
            vecs = call_patiently(lambda: self.inner.embed_documents([texts[i] for i in part]), self._limit())
            for i, v in zip(part, vecs):
                self._put(keys[i], v, 0.0)
        return [self._get(k) for k in keys]

    def embed_query(self, text: str) -> List[float]:
        key = self._key("query", text)
        vec = self._get(key)
        if vec is None:
            t0 = time.perf_counter()
            vec = call_patiently(lambda: self.inner.embed_query(text), self._limit())
            self._put(key, vec, (time.perf_counter() - t0) * 1000)
        return vec


class SQLiteRunner:
    """Read-only SQLite with a time limit; returns the same dict as the app's executor. Extra files can be attached."""

    def __init__(self, path: Path, attach: Optional[Dict[str, Path]] = None, clean: Optional[Callable[[str], str]] = None,
                 max_rows: int = 1000, timeout_s: float = 20.0):
        self.conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True, check_same_thread=False)
        self.conn.text_factory = lambda b: b.decode(errors="ignore")
        for name, file in (attach or {}).items():
            self.conn.execute(f"ATTACH DATABASE 'file:{file}?mode=ro' AS \"{name}\"")
        self.conn.execute("PRAGMA query_only = ON")
        self.clean, self.max_rows, self.timeout_s, self.lock = clean, max_rows, timeout_s, threading.Lock()

    def rows(self, sql: str, limit: Optional[int] = None):
        """(column names, tuples); raises on a database error."""
        with self.lock:
            deadline = time.monotonic() + self.timeout_s
            self.conn.set_progress_handler(lambda: int(time.monotonic() > deadline), 2000)
            try:
                cur = self.conn.execute(self.clean(sql) if self.clean else sql)
                rows = cur.fetchmany(limit) if limit else cur.fetchall()
                return [d[0] for d in cur.description or []], rows
            finally:
                self.conn.set_progress_handler(None, 0)

    def execute(self, sql: str) -> Dict[str, Any]:
        try:
            names, rows = self.rows(sql, self.max_rows + 1)
        except sqlite3.Error as exc:
            return {"success": False, "error": f"Database Execution Error: {exc}"}
        columns: List[str] = []
        for n in names:
            unique, i = n, 2
            while unique in columns:
                unique, i = f"{n}_{i}", i + 1
            columns.append(unique)
        cut = rows[:self.max_rows]
        return {"success": True, "columns": columns, "rows": [dict(zip(columns, r)) for r in cut], "row_count": len(cut),
                "truncated": len(rows) > self.max_rows, "error": None}


def check_state(state: Dict[str, Any]) -> None:
    """The app answers without retrieval when the embedding service fails. An evaluation must stop instead: its numbers would
    silently describe a different system."""
    # An unreadable model answer (SQLValidationError) is the model's failure and counts; anything else is ours
    if state.get("error_kind") == "provider" and "SQLValidationError" not in str(state.get("error")):
        raise OutOfQuota(state["error"])
    if state.get("retrieval_note"):
        raise OutOfQuota(f"retrieval did not work: {state['retrieval_note']}")


def latency_ms(step_ms: Dict[str, float], calls: List[Dict[str, Any]]) -> float:
    """Time a user would wait: the code steps as measured now plus each model call as measured when it was made
    (rate-limit pauses of the evaluation are not included)."""
    code = sum(ms for step, ms in step_ms.items() if step not in ("generate_sql", "repair_sql"))
    return round(code + sum(c["ms"] or 0 for c in calls), 1)


def save(name: str, data: Dict[str, Any]) -> Path:
    if not data.get("cases", True):
        raise SystemExit("no finished question: nothing saved")
    path = RESULTS / f"{name}.json"
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1, ensure_ascii=False, default=str)
    print(f"saved {path.relative_to(ROOT)}")
    return path


def load(name: str) -> Optional[Dict[str, Any]]:
    path = RESULTS / f"{name}.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def meta(**extra: Any) -> Dict[str, Any]:
    return {"run_at": datetime.now().isoformat(timespec="seconds"), "seed": SEED, **extra}
