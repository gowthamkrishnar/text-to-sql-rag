"""
Evaluation of the old pipeline vs the LangGraph pipeline, Gemini vs Ollama, and the RBAC rules.

Run from the repository root with the backend's Python:
    backend/venv/bin/python -m evals.run_all
"""
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
BACKEND = os.path.join(ROOT, "backend")
if BACKEND not in sys.path:
    sys.path.insert(0, BACKEND)
