"""
API of the clinical mode (used by the React dashboard).

    GET  /clinical/info              datasets, demo users, language models and whether they are ready
    GET  /clinical/schema/{dataset}  tables and columns (no patient data)
    POST /clinical/ask               {"question", "dataset", "model"}  ->  answer for the signed-in user's role
    GET  /clinical/results           list of saved evaluation files
    GET  /clinical/results/{name}    one saved evaluation file (JSON) or chart (PNG)

Sign-in is the X-API-Key header, as for /ask. With DEMO_MODE=true (local demo only) the header X-Demo-User picks a demo user
instead, which is what the dashboard's role switcher sends. The role never comes from the request body or the question.
"""
from __future__ import annotations

import json
import logging
import os
import re
from typing import Any, Dict, Optional

import yaml
from fastapi import APIRouter, Header, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from app.api.ask import _require_user
from app.core.config import settings
from app.security.auth import User, demo_user
from app.security.policy import config_dir, get_clinical_policy

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/clinical", tags=["Clinical mode"])

MODELS = [
    {"id": "gemini", "label": "Gemini (cloud)", "local": False},
    {"id": "ollama:llama3.1:8b", "label": "Llama 3.1 8B (local)", "local": True},
    {"id": "ollama:qwen2.5-coder:7b", "label": "Qwen 2.5 Coder 7B (local)", "local": True},
]


class ClinicalRequest(BaseModel):
    question: str = Field(..., min_length=1, max_length=1000)
    dataset: str = Field("synthea", pattern="^(synthea|ehrsql)$")
    model: str = "gemini"


def _user(api_key: Optional[str], demo: Optional[str], question: Optional[str] = None) -> User:
    return demo_user(demo) or _require_user(api_key, question)


@router.get("/info")
def info() -> Dict[str, Any]:
    from app.clinical.datasets import DATASETS, load_schema
    from app.lc.models import provider_status

    users = []
    if settings.DEMO_MODE:
        with open(config_dir() / "users.yaml", encoding="utf-8") as f:
            for u in yaml.safe_load(f).get("users") or []:
                policies = {d: get_clinical_policy(d, u["role"]) for d in DATASETS}
                if any(policies.values()):
                    users.append({"username": u["username"], "role": u["role"],
                                  "datasets": [d for d, p in policies.items() if p],
                                  "description": next(p.description for p in policies.values() if p)})
    return {
        "demo_mode": settings.DEMO_MODE,
        "datasets": [{"name": d.name, "title": d.title, "today": d.current_date, "tables": len(load_schema(d.name))}
                     for d in DATASETS.values()],
        "users": users,
        "models": [{**m, "problem": provider_status(m["id"], embeddings=False)} for m in MODELS],
        "reranker": settings.CLINICAL_RERANKER or None,
    }


@router.get("/schema/{dataset}")
def schema(dataset: str) -> Dict[str, Any]:
    """Table names, columns and descriptions of a clinical dataset (structure only, no patient data)."""
    from app.clinical.datasets import DATASETS, load_schema

    if dataset not in DATASETS:
        raise HTTPException(status_code=404, detail="Unknown dataset.")
    return {"dataset": dataset, "tables": load_schema(dataset)}


@router.post("/ask")
def ask(request: ClinicalRequest, x_api_key: Optional[str] = Header(default=None),
        x_demo_user: Optional[str] = Header(default=None)) -> Dict[str, Any]:
    user = _user(x_api_key, x_demo_user, request.question)
    if request.model not in {m["id"] for m in MODELS}:
        raise HTTPException(status_code=422, detail="Unknown model.")
    from app.clinical.service import embedding_name, get_clinical_graph
    from app.lc.graph import public_result, run_question
    from app.lc.models import ProviderUnavailable, model_label

    try:
        graph = get_clinical_graph(request.dataset, request.model)
        embedding = embedding_name(request.model)
    except ProviderUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    state = run_question(graph, request.question, user.username, user.role, provider=request.model,
                         attributes=user.attributes)
    return {"user": user.username, "role": user.role, "dataset": request.dataset, "model": model_label(request.model),
            "embedding": embedding, "reranker": settings.CLINICAL_RERANKER or None, **public_result(state)}


@router.get("/results")
def results() -> Dict[str, Any]:
    """Saved evaluation files. An empty list means 'no results yet'; the dashboard shows exactly that."""
    folder = settings.CLINICAL_RESULTS_DIR
    names = sorted(n for n in os.listdir(folder) if n.endswith((".json", ".png"))) if os.path.isdir(folder) else []
    return {"status": "ok" if names else "no_results", "files": names}


@router.get("/results/{name}")
def result(name: str):
    if not re.fullmatch(r"[A-Za-z0-9_-]+\.(json|png)", name):
        raise HTTPException(status_code=404, detail="No such result.")
    path = os.path.join(settings.CLINICAL_RESULTS_DIR, name)
    if not os.path.isfile(path):
        raise HTTPException(status_code=404, detail="No such result.")
    if name.endswith(".png"):
        return FileResponse(path, media_type="image/png")
    with open(path, encoding="utf-8") as f:
        return json.load(f)
