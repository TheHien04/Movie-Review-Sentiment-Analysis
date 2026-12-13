"""
FastAPI v2 service — modern async API parallel to Flask (port 8001).
Run: make serve-fastapi  or  uvicorn backend.fastapi_app:app --host 0.0.0.0 --port 8001
"""
from __future__ import annotations

import hashlib
import os
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field, field_validator

from backend.ml_core import max_inference_chars, prepare_texts_for_inference
from backend.environment import is_development
from backend.model_loader import get_inference_bundle
from backend.services.inference import predict_with_backend
from backend.services.api_keys import daily_limit_for_tier, key_tier, validate_api_key
from backend.services.shared_state import require_shared_state, shared_state_available
from backend.services.usage import reserve_request_quota
from backend.services.rag import collection_stats, query_similar, rag_enabled

VERSION_FILE = Path(__file__).resolve().parent.parent / "VERSION"
APP_VERSION = VERSION_FILE.read_text().strip() if VERSION_FILE.is_file() else "2.1.0"
MAX_TEXT_CHARS = max_inference_chars()
_is_dev = is_development()
_auth_required = (
    os.getenv("API_AUTH_REQUIRED", "false").lower() == "true"
    if _is_dev
    else True
)
_cors_origins = [
    origin.strip()
    for origin in os.getenv("CORS_ORIGINS", "http://localhost:8080").split(",")
    if origin.strip()
]
if not _is_dev and "*" in _cors_origins:
    raise RuntimeError("Wildcard CORS is not allowed for the production FastAPI service")


def _require_api_key(request: Request) -> None:
    authorization = request.headers.get("Authorization", "")
    key = (
        authorization[7:].strip()
        if authorization.lower().startswith("bearer ")
        else request.headers.get("X-API-Key", "").strip()
    )
    valid_key = bool(key and validate_api_key(key))
    if _auth_required and not valid_key:
        raise HTTPException(status_code=401, detail="Valid API key required")
    client_host = request.client.host if request.client else "anonymous"
    subject = (
        f"apikey:{hashlib.sha256(key.encode()).hexdigest()[:16]}"
        if valid_key
        else f"ip:{client_host}"
    )
    limit = daily_limit_for_tier(key_tier(key)) if valid_key else int(
        os.getenv("FREE_DAILY_LIMIT", "50")
    )
    rate_limit_enabled = not _is_dev or os.getenv(
        "RATE_LIMIT_ENABLED", "false"
    ).lower() == "true"
    window_limit = (
        int(os.getenv("RATE_LIMIT_PREDICT_PER_MINUTE", "10"))
        if rate_limit_enabled
        else 2_147_483_647
    )
    try:
        _, quota_error = reserve_request_quota(
            subject,
            limit,
            window_limit,
            window_seconds=60,
        )
    except Exception:
        raise HTTPException(status_code=503, detail="Usage service temporarily unavailable")
    if quota_error == "daily":
        raise HTTPException(status_code=429, detail="Daily request limit reached")
    if quota_error == "window":
        raise HTTPException(
            status_code=429,
            detail="Per-minute request limit reached",
            headers={"Retry-After": "60"},
        )


@asynccontextmanager
async def lifespan(app: FastAPI):
    if not _is_dev:
        require_shared_state()
    get_inference_bundle()
    yield


app = FastAPI(
    title="CineSentiment API v2",
    version=APP_VERSION,
    description="FastAPI surface: predict, analyze-lite, RAG. Flask remains on :8000.",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class InferenceTextRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=MAX_TEXT_CHARS)

    @field_validator("text", mode="before")
    @classmethod
    def apply_text_contract(cls, value):
        if isinstance(value, str):
            return prepare_texts_for_inference(value, MAX_TEXT_CHARS)[0]
        return value


class PredictRequest(InferenceTextRequest):
    pass


class PredictResponse(BaseModel):
    label: int
    sentiment: str
    confidence: float
    probability_positive: float
    model_source: str
    api: str = "fastapi-v2"


class RagQueryRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=MAX_TEXT_CHARS)
    k: int = Field(5, ge=1, le=20)

    @field_validator("text", mode="before")
    @classmethod
    def apply_text_contract(cls, value):
        if isinstance(value, str):
            return prepare_texts_for_inference(value, MAX_TEXT_CHARS)[0]
        return value


@app.get("/health")
def health():
    bundle = get_inference_bundle()
    return {
        "status": "healthy",
        "version": APP_VERSION,
        "runtime": "fastapi",
        "model_source": bundle.model_source,
        "model_is_finetuned": bundle.model_is_finetuned,
        "rag_enabled": rag_enabled(),
    }


@app.get("/health/ready")
def health_ready():
    bundle = get_inference_bundle()
    state_required = not _is_dev or bool(os.getenv("REDIS_URL", "").strip())
    state_ready = shared_state_available() if state_required else True
    ready = bool(bundle.model is not None and state_ready)
    return {
        "status": "ready" if ready else "not_ready",
        "model_source": bundle.model_source,
        "inference_ready": bundle.model is not None,
        "shared_state": "ready" if state_ready else "unavailable",
        "version": APP_VERSION,
    }, 200 if ready else 503


@app.post("/api/v2/predict", response_model=PredictResponse)
def predict_v2(body: PredictRequest, _: None = Depends(_require_api_key)):
    bundle = get_inference_bundle()
    labels, prob_pos, _ = predict_with_backend(bundle.model, bundle.tokenizer, body.text)
    label = int(labels[0])
    p = float(prob_pos[0])
    return PredictResponse(
        label=label,
        sentiment="positive" if label == 1 else "negative",
        confidence=max(p, 1 - p),
        probability_positive=p,
        model_source=bundle.model_source,
    )


@app.post("/api/v2/analyze")
def analyze_v2(body: PredictRequest, _: None = Depends(_require_api_key)):
    bundle = get_inference_bundle()
    labels, prob_pos, _ = predict_with_backend(bundle.model, bundle.tokenizer, body.text)
    label = int(labels[0])
    p = float(prob_pos[0])
    rag_ctx: dict[str, Any] = {}
    if rag_enabled():
        try:
            rag_ctx = query_similar(body.text, k=3)
        except Exception:
            rag_ctx = {"error": "similarity lookup unavailable"}
    return {
        "label": label,
        "sentiment": "positive" if label == 1 else "negative",
        "confidence": max(p, 1 - p),
        "probability_positive": p,
        "model_source": bundle.model_source,
        "similar_reviews": rag_ctx.get("matches", []),
        "api": "fastapi-v2",
        "timestamp": time.time(),
    }


@app.post("/api/v2/rag/query")
def rag_query(body: RagQueryRequest, _: None = Depends(_require_api_key)):
    if not rag_enabled():
        raise HTTPException(503, "RAG disabled (RAG_ENABLED=false)")
    try:
        return query_similar(body.text, k=body.k)
    except ImportError as exc:
        raise HTTPException(503, f"RAG dependencies missing: {exc}") from exc


@app.get("/api/v2/rag/stats")
def rag_stats(_: None = Depends(_require_api_key)):
    if not rag_enabled():
        return {"enabled": False}
    try:
        return {"enabled": True, **collection_stats()}
    except ImportError:
        return {"enabled": True, "count": 0, "message": "Install chromadb + sentence-transformers"}


class AgentRequest(InferenceTextRequest):
    pass


@app.post("/api/v2/agent/analyze")
def agent_analyze_v2(body: AgentRequest, _: None = Depends(_require_api_key)):
    from backend.services.agent_graph import agent_enabled, run_sentiment_agent

    if not agent_enabled():
        raise HTTPException(503, "Agent disabled")
    result = run_sentiment_agent(body.text)
    if result.get("error"):
        raise HTTPException(400, result["error"])
    return {**result, "api": "fastapi-v2"}


@app.get("/api/v2/inference/backend")
def inference_backend_v2(_: None = Depends(_require_api_key)):
    from backend.services.remote_inference import backend_info

    return backend_info()


@app.get("/metrics")
def metrics(_: None = Depends(_require_api_key)):
    try:
        from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
        from fastapi import Response

        return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)
    except ImportError:
        raise HTTPException(501, "prometheus_client not installed")
