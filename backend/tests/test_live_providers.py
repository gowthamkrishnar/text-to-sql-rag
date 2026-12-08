"""
Optional live checks against the real model providers. They need network access and keys, so they are SKIPPED
unless you ask for them:

    RUN_LIVE_TESTS=1 GEMINI_API_KEY=... PYTHONPATH=. python -m pytest -q tests/test_live_providers.py
"""
import os

import pytest

from app.lc.chain import SQLAnswer, generate_sql
from app.lc.models import provider_status, structured_llm

LIVE = os.getenv("RUN_LIVE_TESTS") == "1"


@pytest.mark.parametrize("provider", ["gemini", "ollama"])
def test_provider_returns_structured_sql(provider):
    if not LIVE:
        pytest.skip("live provider test: set RUN_LIVE_TESTS=1 to run it (uses the network and your API quota)")
    problem = provider_status(provider)
    if problem:
        pytest.skip(f"{provider} not available: {problem}")
    ans = generate_sql(structured_llm(SQLAnswer, provider), "How many products are there?",
                       "CREATE TABLE products (product_id INT PRIMARY KEY, product_name VARCHAR);", "")
    assert ans.sql.upper().startswith("SELECT") and "products" in ans.sql.lower()
