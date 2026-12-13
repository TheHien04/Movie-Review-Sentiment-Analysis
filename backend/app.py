import hashlib
import json
import os
import re
from pathlib import Path
import sys
import time
from functools import wraps
from logging.handlers import RotatingFileHandler

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)
from io import StringIO

import pandas as pd
import torch
from dotenv import load_dotenv

load_dotenv()

from flask import (
    Flask,
    Response,
    jsonify,
    redirect,
    request,
    send_from_directory,
    stream_with_context,
)
from flask_caching import Cache
from flask_cors import CORS
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from werkzeug.utils import secure_filename
from werkzeug.middleware.proxy_fix import ProxyFix

from backend.services.api_keys import (
    daily_limit_for_tier,
    developer_info,
    get_key_record,
    key_tier,
    register_key,
    update_key_webhook,
    validate_api_key,
)
from backend.services.shared_state import require_shared_state, shared_state_available
from backend.services.usage import (
    daily_usage,
    reserve_request_quota,
    usage_day,
)
from backend.environment import environment_name, is_development
from backend.services.aspect_classifier import analyze_aspects_ml
from backend.services.billing import (
    create_checkout_session,
    handle_stripe_webhook,
    stripe_enabled,
)
from backend.services.language import detect_language, needs_multilingual_model
from backend.services.multilingual import (
    hub_model_id,
    multilingual_available,
    predict_multilingual,
)
from backend.services.webhooks import (
    build_batch_payload,
    dispatch_webhook,
    validate_webhook_url,
)
from backend.routes.analytics import (
    AnalyticsRouteServices,
    register_analytics_routes,
)
from backend.routes.developer import (
    DeveloperRouteServices,
    register_developer_routes,
)
from backend.services.explainability import explain_input_gradient
from backend.services.inference import predict_sentiment as run_inference
from backend.ml_core import (
    ARTIFACTS_DIR,
    bootstrap_metric_cis,
    compute_classification_metrics,
    dataset_summary,
    default_test_path,
    default_train_path,
    default_val_path,
    format_single_prediction,
    split_review_sentences,
    has_trained_weights,
    load_evaluation_artifact,
    max_inference_chars,
    read_labeled_csv,
)

def _read_version() -> str:
    vfile = Path(__file__).resolve().parent.parent / "VERSION"
    try:
        return vfile.read_text().strip()
    except FileNotFoundError:
        return "0.0.0"

APP_VERSION = _read_version()

_secret = os.getenv("SECRET_KEY", "")
_flask_env = environment_name()
_is_dev = is_development()
if not _secret and not _is_dev:
    raise RuntimeError(
        "SECRET_KEY environment variable is required in production. "
        "Set it in .env or as an environment variable."
    )
if not _is_dev:
    require_shared_state()

# --- Logging (stdlib only; configured before other imports log) ---
import logging

log_level = os.getenv("LOG_LEVEL", "INFO")
log_file = os.getenv("LOG_FILE", "off")
log_dir = os.path.dirname(log_file)
if log_dir and not os.path.exists(log_dir):
    os.makedirs(log_dir, exist_ok=True)

log_handlers = [logging.StreamHandler()]
if log_file.strip().lower() not in {"", "off", "none"}:
    log_handlers.insert(
        0,
        RotatingFileHandler(
            log_file,
            maxBytes=max(1024, int(os.getenv("LOG_MAX_BYTES", str(10 * 1024 * 1024)))),
            backupCount=max(0, int(os.getenv("LOG_BACKUP_COUNT", "3"))),
            encoding="utf-8",
        ),
    )

logging.basicConfig(
    level=getattr(logging, log_level),
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    handlers=log_handlers,
)
logger = logging.getLogger(__name__)
_multilingual_fallback_logged = False

# --- Paths & config ---
MODEL_DIR = os.getenv(
    "MODEL_DIR", os.path.abspath(os.path.join(os.path.dirname(__file__), "../sentiment_model"))
)
MODEL_NAME = os.getenv("MODEL_NAME", "distilbert-base-uncased")
METRICS_MAX_ROWS = int(os.getenv("METRICS_MAX_ROWS", "0"))  # 0 = full split
BOOTSTRAP_SAMPLES = int(os.getenv("BOOTSTRAP_SAMPLES", "2000"))

ALLOWED_EXTENSIONS = set(os.getenv("ALLOWED_FILE_EXTENSIONS", "csv").split(","))
MAX_FILE_SIZE = int(os.getenv("MAX_FILE_SIZE_MB", 10)) * 1024 * 1024
MAX_BATCH_ROWS = max(1, int(os.getenv("MAX_BATCH_ROWS", "5000")))
MAX_TEXT_CHARS = max_inference_chars()
FREE_DAILY_LIMIT = int(os.getenv("FREE_DAILY_LIMIT", "50"))


def _read_model_revision(model_source: str, model_is_finetuned: bool) -> str:
    """Identify the model actually loaded, not merely the configured model path."""
    if model_is_finetuned:
        manifest_path = Path(MODEL_DIR) / "training_manifest.json"
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            model_hash = manifest.get("model_artifact_sha256", "")
            if isinstance(model_hash, str) and re.fullmatch(r"[0-9a-fA-F]{64}", model_hash):
                return model_hash.lower()
        except (OSError, ValueError, TypeError):
            pass

    if model_source == "hub_fallback":
        hub_model = os.getenv(
            "HUB_MODEL_FALLBACK",
            "distilbert-base-uncased-finetuned-sst-2-english",
        ).strip()
        return f"hub:{hub_model}@{os.getenv('HF_MODEL_REVISION', 'main')}"
    if model_source == "untrained_base":
        return f"hub:{MODEL_NAME}@{os.getenv('HF_MODEL_REVISION', 'main')}"
    return f"app:{APP_VERSION}:{model_source or 'unknown'}"


def _usage_day_key() -> str:
    return usage_day()


def _get_api_key() -> str:
    auth = request.headers.get("Authorization", "")
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return (request.headers.get("X-API-Key") or "").strip()


def _usage_client_key() -> str:
    return hashlib.sha256(_quota_subject().encode("utf-8")).hexdigest()


def _quota_subject() -> str:
    key = _get_api_key()
    if key and validate_api_key(key):
        return f"apikey:{hashlib.sha256(key.encode()).hexdigest()[:16]}"
    return f"ip:{get_remote_address() or 'anonymous'}"


def _client_daily_limit() -> int:
    key = _get_api_key()
    if key and validate_api_key(key):
        return daily_limit_for_tier(key_tier(key))
    return FREE_DAILY_LIMIT


def _record_request_quota() -> tuple[int | None, str | None]:
    rate_limit_enabled = not _is_dev or os.getenv(
        "RATE_LIMIT_ENABLED", "false"
    ).lower() == "true"
    window_limit = (
        int(os.getenv("RATE_LIMIT_PREDICT_PER_MINUTE", "30"))
        if rate_limit_enabled
        else 2_147_483_647
    )
    return reserve_request_quota(
        _quota_subject(),
        _client_daily_limit(),
        window_limit,
    )


def _get_api_usage() -> int:
    return daily_usage(_quota_subject())


def _load_model_and_tokenizer():
    """Use the shared loader so Flask and FastAPI report and load the same model source."""
    from backend.model_loader import get_inference_bundle

    bundle = get_inference_bundle()
    return bundle.tokenizer, bundle.model, bundle.model_source, bundle.model_is_finetuned


logger.info("Loading NLP model...")
tokenizer, model, MODEL_SOURCE, MODEL_IS_FINETUNED = _load_model_and_tokenizer()
MODEL_REVISION = _read_model_revision(MODEL_SOURCE, MODEL_IS_FINETUNED)
model.eval()

app = Flask(__name__, static_folder="../frontend")
_trusted_proxy_count = max(0, int(os.getenv("TRUSTED_PROXY_COUNT", "0")))
if _trusted_proxy_count:
    app.wsgi_app = ProxyFix(
        app.wsgi_app,
        x_for=_trusted_proxy_count,
        x_proto=_trusted_proxy_count,
        x_host=_trusted_proxy_count,
    )
app.config["SECRET_KEY"] = _secret or "dev-only-insecure-key"
app.config["MAX_CONTENT_LENGTH"] = MAX_FILE_SIZE

cache_enabled = os.getenv("CACHE_ENABLED", "True").lower() == "true"
cache = Cache(
    app,
    config={
        "CACHE_TYPE": os.getenv("CACHE_TYPE", "SimpleCache"),
        "CACHE_DEFAULT_TIMEOUT": int(os.getenv("CACHE_DEFAULT_TIMEOUT", 300)),
    },
)
logger.info("Cache enabled: %s", cache_enabled)

allowed_origins = [
    origin.strip()
    for origin in os.getenv(
        "ALLOWED_ORIGINS",
        "http://localhost:8000,http://127.0.0.1:8000,http://localhost:8080,http://127.0.0.1:8080",
    ).split(",")
    if origin.strip()
]
CORS(
    app,
    resources={
        r"/api/*": {
            "origins": allowed_origins,
            "methods": ["GET", "POST", "OPTIONS"],
            "allow_headers": ["Content-Type", "X-API-Key", "Authorization"],
        }
    },
)

rate_limit_enabled = os.getenv("RATE_LIMIT_ENABLED", "").lower()
if not rate_limit_enabled:
    # Local dev: no global cap (UI fires many GETs). Production: enable via .env
    rate_limit_enabled = not _is_dev
else:
    rate_limit_enabled = rate_limit_enabled == "true"

_predict_limit = f"{os.getenv('RATE_LIMIT_PREDICT_PER_MINUTE', 30)}/minute"
_compute_limit = f"{os.getenv('RATE_LIMIT_COMPUTE_PER_MINUTE', 20)}/minute"

_limiter_storage = os.getenv("REDIS_URL") or "memory://"

if rate_limit_enabled:
    _general_limit = f"{os.getenv('RATE_LIMIT_PER_MINUTE', 300)}/minute"
    limiter = Limiter(
        app=app,
        key_func=_usage_client_key,
        default_limits=[_general_limit],
        storage_uri=_limiter_storage,
    )
    logger.info(
        "Rate limiting enabled: %s general, %s predict, %s compute",
        _general_limit,
        _predict_limit,
        _compute_limit,
    )
else:
    limiter = Limiter(
        app=app,
        key_func=_usage_client_key,
        default_limits=[],
        storage_uri=_limiter_storage,
    )
    logger.info("Rate limiting disabled (development / RATE_LIMIT_ENABLED=False)")

from backend.observability import init_flask_observability, record_predict  # noqa: E402

init_flask_observability(app)

_QUOTA_PATHS = {
    "/api/predict",
    "/api/analyze",
    "/api/aspects",
    "/api/agent/analyze",
    "/api/predict/stream",
    "/api/explain",
    "/api/predict/confidence",
    "/api/predict/batch/export",
    "/api/rag/query",
}


@app.before_request
def csrf_origin_check():
    """Block cross-origin POST/PUT/DELETE when Origin doesn't match allowed origins."""
    if request.method in ("GET", "HEAD", "OPTIONS"):
        return None
    origin = request.headers.get("Origin") or ""
    referer = request.headers.get("Referer") or ""
    if not origin and not referer:
        return None
    if origin and origin in allowed_origins:
        return None
    if referer:
        from urllib.parse import urlparse
        ref_origin = f"{urlparse(referer).scheme}://{urlparse(referer).netloc}"
        if ref_origin in allowed_origins:
            return None
    logger.warning("CSRF check blocked a cross-origin state-changing request")
    return jsonify({"error": "Cross-origin request blocked"}), 403


@app.before_request
def enforce_daily_request_quota():
    if request.method != "POST" or request.path not in _QUOTA_PATHS:
        return None
    try:
        usage, quota_error = _record_request_quota()
    except Exception as exc:
        logger.error("Shared quota store unavailable (%s)", type(exc).__name__)
        return jsonify({"error": "Usage service temporarily unavailable"}), 503
    if quota_error == "daily":
        retry_after = max(1, 86400 - int(time.time()) % 86400)
        response = jsonify(
            {
                "error": "Daily request limit reached",
                "daily_limit": _client_daily_limit(),
                "retry_after_seconds": retry_after,
            }
        )
        response.status_code = 429
        response.headers["Retry-After"] = str(retry_after)
        return response
    if quota_error == "window":
        retry_after = max(1, 60 - int(time.time()) % 60)
        response = jsonify(
            {
                "error": "Per-minute request limit reached",
                "retry_after_seconds": retry_after,
            }
        )
        response.status_code = 429
        response.headers["Retry-After"] = str(retry_after)
        return response
    return None


@app.after_request
def set_security_headers(response):
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "SAMEORIGIN"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(self), geolocation=()"
    if (
        request.path in _QUOTA_PATHS
        or request.path == "/api/usage"
        or request.path.startswith(("/api/developer/", "/api/billing/"))
    ):
        response.headers["Cache-Control"] = "no-store"
        response.headers["Pragma"] = "no-cache"
    if not _is_dev:
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; "
            "script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
            "style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net https://fonts.googleapis.com; "
            "font-src 'self' https://fonts.gstatic.com; "
            "img-src 'self' data:; "
            "connect-src 'self'"
        )
    return response


def _limit_predict_endpoint(func):
    if limiter and rate_limit_enabled:
        return limiter.limit(_predict_limit)(func)
    return func


def _limit_compute_endpoint(func):
    """Heavy live inference (metrics/curves recompute)."""
    if limiter and rate_limit_enabled:
        return limiter.limit(_compute_limit)(func)
    return func


def _inference_ready() -> bool:
    return model is not None and MODEL_SOURCE in {
        "imdb_finetuned_local",
        "hub_fallback",
        "untrained_base",
    }


def _inference_status_message() -> str:
    if model is None:
        return "Model is still loading."
    if MODEL_SOURCE == "imdb_finetuned_local":
        return "Fine-tuned IMDB classifier ready."
    if MODEL_SOURCE == "hub_fallback":
        return f"Inference ready via hub fallback ({MODEL_SOURCE})."
    if MODEL_SOURCE == "untrained_base":
        return "Untrained base model (development only)."
    return (
        "Inference unavailable: train IMDB weights (make train) or set HUB_MODEL_FALLBACK."
    )


def _require_inference_ready():
    if not _inference_ready():
        return (
            jsonify(
                {
                    "error": "Model not ready for inference",
                    "detail": _inference_status_message(),
                    "model_source": MODEL_SOURCE,
                    "inference_ready": False,
                }
            ),
            503,
        )
    return None


def allowed_file(filename):
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS


def validate_text_input(text):
    if not isinstance(text, str):
        return ""
    return text[:MAX_TEXT_CHARS].strip()


def log_request(endpoint):
    def decorator(func):
        @wraps(func)
        def wrapper(*args, **kwargs):
            start = time.time()
            try:
                result = func(*args, **kwargs)
                logger.info("%s completed in %.2fs", endpoint, time.time() - start)
                return result
            except Exception as exc:
                logger.error(
                    "%s failed in %.2fs (%s)", endpoint, time.time() - start, type(exc).__name__
                )
                raise

        return wrapper

    return decorator


def _analyze_aspects_for_text(text: str):
    from backend.services.aspects import sentence_aspects

    return analyze_aspects_ml(text, split_review_sentences, sentence_aspects, predict_sentiment)


def predict_sentiment_detailed(texts, *, language=None):
    """Inference with language routing; returns (preds, prob_pos, prob_neg, lang, lang_conf, source)."""
    global _multilingual_fallback_logged
    single = isinstance(texts, str)
    batch = [texts] if single else list(texts)
    sample = batch[0] if single else " ".join(batch[:2])[:2000]

    lang = language
    lang_conf = 1.0
    if lang is None:
        lang, lang_conf = detect_language(sample)

    source = MODEL_SOURCE
    if needs_multilingual_model(lang):
        if not multilingual_available():
            source = f"{MODEL_SOURCE}:english_fallback"
            if not _multilingual_fallback_logged:
                logger.info(
                    "No multilingual model configured; using the primary English classifier"
                )
                _multilingual_fallback_logged = True
        else:
            try:
                preds, prob_pos, prob_neg = predict_multilingual(batch)
                source = f"multilingual:{hub_model_id()}"
                return preds, prob_pos, prob_neg, lang, lang_conf, source
            except Exception as exc:
                source = f"{MODEL_SOURCE}:english_fallback"
                if not _multilingual_fallback_logged:
                    logger.warning(
                        "Multilingual model unavailable; using English fallback (%s)",
                        type(exc).__name__,
                    )
                    _multilingual_fallback_logged = True

    preds, prob_pos, prob_neg = run_inference(model, tokenizer, batch)
    if single:
        return preds, prob_pos, prob_neg, lang, lang_conf, source
    return preds, prob_pos, prob_neg, lang, lang_conf, source


def predict_sentiment(texts, *, language=None):
    preds, prob_pos, prob_neg, _, _, _ = predict_sentiment_detailed(texts, language=language)
    return preds, prob_pos, prob_neg


def _combine_model_sources(sources):
    unique_sources = list(dict.fromkeys(source for source in sources if source))
    if not unique_sources:
        return MODEL_SOURCE
    return unique_sources[0] if len(unique_sources) == 1 else f"mixed[{';'.join(unique_sources)}]"


def _maybe_dispatch_batch_webhook(
    results, filename: str = "", model_source: str = MODEL_SOURCE
):
    key = _get_api_key()
    if not key or not validate_api_key(key):
        return None
    rec = get_key_record(key) or {}
    url = rec.get("webhook_url", "")
    if not url:
        return None
    payload = build_batch_payload(
        "batch.complete",
        results,
        filename=filename,
        model_source=model_source,
    )
    return dispatch_webhook(url, rec.get("webhook_secret", ""), payload)


register_analytics_routes(
    app,
    AnalyticsRouteServices(
        logger=logger,
        log_request=log_request,
        limit_compute_endpoint=_limit_compute_endpoint,
        metrics_max_rows=METRICS_MAX_ROWS,
        cache_enabled=cache_enabled,
        cache=cache,
        app_version=APP_VERSION,
        model_source=MODEL_SOURCE,
        model_is_finetuned=MODEL_IS_FINETUNED,
        predict_sentiment=predict_sentiment,
        docs_dir=Path(_ROOT) / "docs",
    ),
)


@app.route("/health", methods=["GET"])
def health_check():
    ready = _inference_ready()
    return jsonify(
        {
            "status": "healthy",
            "timestamp": time.time(),
            "model_loaded": model is not None,
            "model_is_finetuned": MODEL_IS_FINETUNED,
            "model_source": MODEL_SOURCE,
            "model_revision": MODEL_REVISION,
            "inference_ready": ready,
            "inference_message": _inference_status_message(),
            "version": APP_VERSION,
            "cache_enabled": cache_enabled,
            "rate_limit_enabled": rate_limit_enabled,
        }
    ), 200


@app.route("/health/ready", methods=["GET"])
def health_ready():
    """Readiness: process can serve inference (for load balancers / k8s)."""
    inference_ready = _inference_ready()
    state_required = not _is_dev or bool(os.getenv("REDIS_URL", "").strip())
    state_ready = shared_state_available() if state_required else True
    ready = inference_ready and state_ready
    body = {
        "status": "ready" if ready else "not_ready",
        "timestamp": time.time(),
        "model_loaded": model is not None,
        "model_is_finetuned": MODEL_IS_FINETUNED,
        "model_source": MODEL_SOURCE,
        "inference_ready": inference_ready,
        "shared_state": "ready" if state_ready else "unavailable",
        "inference_message": _inference_status_message() if not inference_ready else "ready",
        "version": APP_VERSION,
    }
    return jsonify(body), 200 if ready else 503


register_developer_routes(
    app,
    DeveloperRouteServices(
        log_request=log_request,
        logger=logger,
        get_api_key=_get_api_key,
        get_api_usage=_get_api_usage,
        client_daily_limit=_client_daily_limit,
        usage_day_key=_usage_day_key,
        key_tier=key_tier,
        validate_api_key=validate_api_key,
        daily_limit_for_tier=daily_limit_for_tier,
        developer_info=developer_info,
        get_key_record=get_key_record,
        update_key_webhook=update_key_webhook,
        register_key=register_key,
        validate_webhook_url=validate_webhook_url,
        build_batch_payload=build_batch_payload,
        dispatch_webhook=dispatch_webhook,
        model_source=MODEL_SOURCE,
        create_checkout_session=create_checkout_session,
        handle_stripe_webhook=handle_stripe_webhook,
        stripe_enabled=stripe_enabled,
    ),
)


@app.route("/api/predict", methods=["POST"])
@_limit_predict_endpoint
@log_request("predict")
def api_predict():
    blocked = _require_inference_ready()
    if blocked:
        return blocked

    try:
        if request.content_type and request.content_type.startswith("multipart/form-data"):
            file = request.files.get("file")
            if not file:
                return jsonify({"error": "No file uploaded"}), 400
            if not allowed_file(file.filename):
                return jsonify(
                    {"error": f'Invalid file type. Allowed: {", ".join(ALLOWED_EXTENSIONS)}'}
                ), 400

            filename = secure_filename(file.filename)
            logger.info("Processing batch upload")
            results = []
            model_sources = []
            processed_rows = 0
            for chunk in pd.read_csv(file, chunksize=500):
                if "text" not in chunk.columns:
                    return jsonify({"error": 'CSV must contain a "text" column'}), 400
                if processed_rows + len(chunk) > MAX_BATCH_ROWS:
                    return jsonify({"error": f"Batch exceeds the {MAX_BATCH_ROWS:,}-row limit"}), 413
                processed_rows += len(chunk)
                text_values = chunk["text"].fillna("").astype(str)
                if text_values.str.strip().eq("").any():
                    return jsonify({"error": 'Every CSV row must contain non-empty "text"'}), 400
                texts = [validate_text_input(t) for t in text_values.tolist()]
                preds, prob_pos, prob_neg, _, _, source = predict_sentiment_detailed(texts)
                model_sources.append(source)
                for t, label, pp, pn in zip(texts, preds, prob_pos, prob_neg):
                    row = format_single_prediction(int(label), float(pp), float(pn))
                    row["text"] = t
                    results.append(row)
            if processed_rows == 0:
                return jsonify({"error": 'CSV must contain at least one "text" row'}), 400
            model_source = _combine_model_sources(model_sources)
            wh = _maybe_dispatch_batch_webhook(
                results, filename=filename, model_source=model_source
            )
            body = {"results": results, "model_source": model_source}
            if wh:
                body["webhook"] = wh
            return jsonify(body)

        data = request.get_json()
        if not data:
            return jsonify({"error": "Invalid JSON"}), 400
        text = validate_text_input(data.get("text", ""))
        if not text:
            return jsonify({"error": "Text is required"}), 400
        preds, prob_pos, prob_neg, lang, lang_conf, src = predict_sentiment_detailed(
            text, language=data.get("language")
        )
        out = format_single_prediction(int(preds[0]), float(prob_pos[0]), float(prob_neg[0]))
        out["model_source"] = src
        out["model_revision"] = MODEL_REVISION if src == MODEL_SOURCE else f"{MODEL_REVISION}:{src}"
        out["language"] = lang
        out["language_confidence"] = round(lang_conf, 3)
        record_predict("predict")
        return jsonify(out)
    except (pd.errors.EmptyDataError, pd.errors.ParserError):
        return jsonify({"error": "Invalid or empty CSV"}), 400
    except Exception as exc:
        logger.error("predict failed (%s)", type(exc).__name__)
        return jsonify({"error": "Internal server error"}), 500


@app.route("/api/sample.csv")
def api_sample_csv():
    """Downloadable labeled sample for dataset / EDA page."""
    path = Path(__file__).resolve().parent.parent / "data" / "samples" / "train_small.csv"
    if not path.is_file():
        return jsonify({"error": "Sample file not found"}), 404
    return send_from_directory(
        path.parent,
        path.name,
        mimetype="text/csv",
        as_attachment=True,
        download_name="cinesentiment_sample_reviews.csv",
    )


@app.route("/api/sample-batch.csv")
def api_sample_batch_csv():
    """Demo CSV for batch upload (text column only)."""
    path = Path(__file__).resolve().parent.parent / "frontend" / "data" / "sample-batch.csv"
    if not path.is_file():
        return jsonify({"error": "Batch sample not found"}), 404
    return send_from_directory(
        path.parent,
        path.name,
        mimetype="text/csv",
        as_attachment=True,
        download_name="cinesentiment_batch_sample.csv",
    )


@app.route("/api/analyze", methods=["POST"])
@_limit_predict_endpoint
@log_request("analyze")
def api_analyze():
    """Full analysis: prediction + optional explainability + sentence-level arc."""
    blocked = _require_inference_ready()
    if blocked:
        return blocked
    try:
        data = request.get_json()
        if not data:
            return jsonify({"error": "Invalid JSON"}), 400
        text = validate_text_input(data.get("text", ""))
        if not text:
            return jsonify({"error": "Text is required"}), 400

        include_explain = data.get("explain", True)
        include_arc = data.get("arc", True)
        include_aspects = data.get("aspects", True)

        preds, prob_pos, prob_neg, lang, lang_conf, src = predict_sentiment_detailed(
            text, language=data.get("language")
        )
        out = format_single_prediction(int(preds[0]), float(prob_pos[0]), float(prob_neg[0]))
        out["model_source"] = src
        out["language"] = lang
        out["language_confidence"] = round(lang_conf, 3)

        conf = out["confidence"]
        if 0.45 <= conf <= 0.55:
            out["uncertainty"] = {
                "level": "borderline",
                "message": "Model confidence is near the decision boundary — treat as advisory.",
            }

        if include_explain:
            out["explanation"] = explain_input_gradient(model, tokenizer, text)

        if include_arc:
            sentences = split_review_sentences(text)
            if len(sentences) >= 2:
                arc_preds, arc_pos, arc_neg = predict_sentiment(sentences)
                arc = []
                for sent, label, pp, pn in zip(sentences, arc_preds, arc_pos, arc_neg):
                    row = format_single_prediction(int(label), float(pp), float(pn))
                    row["text"] = sent
                    arc.append(row)
                out["arc"] = arc
                fresh = sum(1 for a in arc if a["label"] == 1)
                out["arc_summary"] = {
                    "sentences": len(arc),
                    "fresh_count": fresh,
                    "rotten_count": len(arc) - fresh,
                    "tone_shift": arc[0]["label"] != arc[-1]["label"],
                }
            else:
                out["arc"] = []
                out["arc_summary"] = {"sentences": len(sentences), "note": "Add 2+ sentences for tone arc."}

        if include_aspects:
            out["aspects"] = _analyze_aspects_for_text(text)

        return jsonify(out)
    except Exception as exc:
        logger.error("analyze failed (%s)", type(exc).__name__)
        return jsonify({"error": "Internal server error"}), 500


@app.route("/api/aspects", methods=["POST"])
@_limit_predict_endpoint
@log_request("aspects")
def api_aspects():
    """Aspect-based sentiment (acting, plot, visuals, pacing, sound)."""
    blocked = _require_inference_ready()
    if blocked:
        return blocked
    try:
        data = request.get_json()
        if not data:
            return jsonify({"error": "Invalid JSON"}), 400
        text = validate_text_input(data.get("text", ""))
        if not text:
            return jsonify({"error": "Text is required"}), 400
        result = _analyze_aspects_for_text(text)
        return jsonify(result)
    except Exception as exc:
        logger.error("aspects failed (%s)", type(exc).__name__)
        return jsonify({"error": "Internal server error"}), 500


@app.route("/api/rag/query", methods=["POST"])
@log_request("rag_query")
def api_rag_query():
    """Semantic search over indexed reviews (Chroma + embeddings)."""
    try:
        from backend.services.rag import query_similar, rag_enabled

        if not rag_enabled():
            return jsonify({"error": "RAG disabled"}), 503
        data = request.get_json() or {}
        text = validate_text_input(data.get("text", ""))
        if not text:
            return jsonify({"error": "Text is required"}), 400
        k = min(int(data.get("k", 5)), 20)
        return jsonify(query_similar(text, k=k))
    except ImportError:
        return jsonify({"error": "RAG dependencies not installed (chromadb, sentence-transformers)"}), 503
    except Exception as exc:
        logger.error("rag query failed (%s)", type(exc).__name__)
        return jsonify({"error": "Internal server error"}), 500


@app.route("/api/agent/analyze", methods=["POST"])
@_limit_predict_endpoint
@log_request("agent_analyze")
def api_agent_analyze():
    """LangGraph multi-step agent: validate → predict → RAG → summarize."""
    blocked = _require_inference_ready()
    if blocked:
        return blocked
    try:
        from backend.services.agent_graph import agent_enabled, run_sentiment_agent

        if not agent_enabled():
            return jsonify({"error": "Agent disabled (AGENT_ENABLED=false)"}), 503
        data = request.get_json() or {}
        text = validate_text_input(data.get("text", ""))
        if not text:
            return jsonify({"error": "Text is required"}), 400
        result = run_sentiment_agent(text)
        if result.get("error"):
            return jsonify(result), 400
        return jsonify(result)
    except ImportError as exc:
        return jsonify({"error": f"LangGraph not installed: {exc}"}), 503
    except Exception as exc:
        logger.error("agent analyze failed (%s)", type(exc).__name__)
        return jsonify({"error": "Internal server error"}), 500


@app.route("/api/features", methods=["POST"])
@log_request("features")
def api_features():
    """Online feature store lookup (Feast or inline fallback)."""
    try:
        from backend.services.feature_store import get_review_features

        data = request.get_json() or {}
        text = validate_text_input(data.get("text", ""))
        if not text:
            return jsonify({"error": "Text is required"}), 400
        return jsonify(get_review_features(text, review_id=data.get("review_id")))
    except Exception as exc:
        logger.error("features request failed (%s)", type(exc).__name__)
        return jsonify({"error": "Internal server error"}), 500


@app.route("/api/inference/backend", methods=["GET"])
@log_request("inference_backend")
def api_inference_backend():
    """Report active inference backend (local | vllm | triton)."""
    from backend.services.remote_inference import backend_info

    return jsonify(backend_info())


@app.route("/api/rag/stats", methods=["GET"])
@log_request("rag_stats")
def api_rag_stats():
    try:
        from backend.services.rag import collection_stats, rag_enabled

        if not rag_enabled():
            return jsonify({"enabled": False})
        return jsonify({"enabled": True, **collection_stats()})
    except ImportError:
        return jsonify({"enabled": True, "count": 0, "message": "Install chromadb + sentence-transformers"})


@app.route("/api/predict/stream", methods=["POST"])
@_limit_predict_endpoint
@log_request("predict_stream")
def api_predict_stream():
    """SSE stream for batch CSV — progress events then final results."""
    blocked = _require_inference_ready()
    if blocked:
        return blocked

    file = request.files.get("file")
    if not file:
        return jsonify({"error": "No file uploaded"}), 400
    if not allowed_file(file.filename):
        return jsonify({"error": f'Invalid file type. Allowed: {", ".join(ALLOWED_EXTENSIONS)}'}), 400

    raw = file.read()
    if len(raw) > MAX_FILE_SIZE:
        return jsonify({"error": "File too large"}), 413

    def generate():
        yield f"data: {json.dumps({'type': 'started', 'filename': secure_filename(file.filename)})}\n\n"
        results = []
        model_sources = []
        done = 0
        try:
            buf = StringIO(raw.decode("utf-8", errors="replace"))
            for chunk in pd.read_csv(buf, chunksize=50):
                if "text" not in chunk.columns:
                    payload = {"type": "error", "error": 'CSV must contain a "text" column'}
                    yield f"data: {json.dumps(payload)}\n\n"
                    return
                if done + len(chunk) > MAX_BATCH_ROWS:
                    payload = {
                        "type": "error",
                        "error": f"Batch exceeds the {MAX_BATCH_ROWS:,}-row limit",
                    }
                    yield f"data: {json.dumps(payload)}\n\n"
                    return
                text_values = chunk["text"].fillna("").astype(str)
                if text_values.str.strip().eq("").any():
                    payload = {"type": "error", "error": 'Every CSV row must contain non-empty "text"'}
                    yield f"data: {json.dumps(payload)}\n\n"
                    return
                texts = [validate_text_input(t) for t in text_values.tolist()]
                preds, prob_pos, prob_neg, _, _, source = predict_sentiment_detailed(texts)
                model_sources.append(source)
                batch_rows = []
                for t, label, pp, pn in zip(texts, preds, prob_pos, prob_neg):
                    row = format_single_prediction(int(label), float(pp), float(pn))
                    row["text"] = t
                    batch_rows.append(row)
                results.extend(batch_rows)
                done += len(batch_rows)
                yield f"data: {json.dumps({'type': 'progress', 'done': done, 'batch_size': len(batch_rows)})}\n\n"
            if done == 0:
                payload = {"type": "error", "error": 'CSV must contain at least one "text" row'}
                yield f"data: {json.dumps(payload)}\n\n"
                return
            model_source = _combine_model_sources(model_sources)
            wh = _maybe_dispatch_batch_webhook(
                results,
                filename=secure_filename(file.filename),
                model_source=model_source,
            )
            complete = {
                "type": "complete",
                "total": len(results),
                "results": results,
                "model_source": model_source,
            }
            if wh:
                complete["webhook"] = wh
            yield f"data: {json.dumps(complete)}\n\n"
        except (pd.errors.EmptyDataError, pd.errors.ParserError):
            payload = {"type": "error", "error": "Invalid or empty CSV"}
            yield f"data: {json.dumps(payload)}\n\n"
        except Exception as exc:
            logger.error("predict stream failed (%s)", type(exc).__name__)
            payload = {"type": "error", "error": "Internal server error"}
            yield f"data: {json.dumps(payload)}\n\n"

    return Response(
        stream_with_context(generate()),
        mimetype="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.route("/api/explain", methods=["POST"])
@_limit_predict_endpoint
@log_request("explain")
def api_explain():
    """Token-level importance via input-x-gradient (model-derived, not lexicon)."""
    blocked = _require_inference_ready()
    if blocked:
        return blocked
    try:
        data = request.get_json()
        if not data:
            return jsonify({"error": "Invalid JSON"}), 400
        text = validate_text_input(data.get("text", ""))
        if not text:
            return jsonify({"error": "Text is required"}), 400

        return jsonify(explain_input_gradient(model, tokenizer, text))
    except Exception as exc:
        logger.error("explain failed (%s)", type(exc).__name__)
        return jsonify({"error": "Internal server error"}), 500


@app.route("/api/metrics", methods=["GET"])
@log_request("metrics")
def api_metrics():
    try:
        threshold = float(request.args.get("threshold", 0.5))
        if not 0.0 <= threshold <= 1.0:
            return jsonify({"error": "Threshold must be between 0.0 and 1.0"}), 400

        split = request.args.get("split", "val").lower()
        if split not in ("val", "test"):
            return jsonify({"error": 'split must be "val" or "test"'}), 400

        recompute = request.args.get("recompute", "false").lower() == "true"
        if split == "test" and (recompute or threshold != 0.5):
            return jsonify(
                {"error": "Test metrics are locked at threshold 0.5. Use validation to explore thresholds."}
            ), 400

        cache_key = f"metrics_{split}_{threshold}"
        if cache_enabled and not recompute:
            cached = cache.get(cache_key)
            if cached:
                return jsonify(cached)

        # Default: serve precomputed evaluation.json (instant). Avoid silent full-split inference.
        if not recompute:
            artifact = load_evaluation_artifact()
            if artifact and split in artifact.get("splits", {}):
                split_data = artifact["splits"][split]
                result = {**split_data.get("metrics", {}), **split_data}
                result["data_source"] = "evaluation_artifact"
                result["model_source"] = artifact.get("model_source", MODEL_SOURCE)
                if threshold != split_data.get("threshold", 0.5):
                    result["threshold_note"] = (
                        "Saved metrics used threshold "
                        f"{split_data.get('threshold', 0.5)}. "
                        "Move the slider and release to recompute at a new threshold."
                    )
                if cache_enabled:
                    cache.set(cache_key, result, timeout=600)
                return jsonify(result)
            return (
                jsonify(
                    {
                        "error": "No evaluation artifact found.",
                        "hint": "Run: make evaluate  (or make train-fast && make evaluate)",
                    }
                ),
                503,
            )

        path = default_val_path() if split == "val" else default_test_path()
        if not path.is_file():
            return jsonify({"error": f"Dataset not found: {path}", "split": split}), 404

        max_rows_arg = request.args.get("max_rows", type=int)
        if max_rows_arg is not None and max_rows_arg > 0:
            max_rows = max_rows_arg
        else:
            max_rows = METRICS_MAX_ROWS if METRICS_MAX_ROWS > 0 else None
        texts, y_true = read_labeled_csv(path, max_rows=max_rows)
        _, prob_pos, _ = predict_sentiment(texts)

        metrics = compute_classification_metrics(y_true, prob_pos, threshold)
        metrics["confidence_intervals"] = bootstrap_metric_cis(
            y_true, prob_pos, threshold, n_bootstrap=BOOTSTRAP_SAMPLES
        )
        metrics["split"] = split
        metrics["dataset_path"] = str(path)
        metrics["data_source"] = "computed"
        metrics["model_source"] = MODEL_SOURCE
        metrics["note"] = (
            "probability column in predict API is P(positive). "
            "Threshold applied to P(positive) for binary decision."
        )

        if cache_enabled:
            cache.set(cache_key, metrics, timeout=600)
        return jsonify(metrics)
    except ValueError:
        return jsonify({"error": "Invalid threshold value"}), 400
    except Exception as exc:
        logger.error("metrics request failed (%s)", type(exc).__name__)
        return jsonify({"error": "Internal server error"}), 500


@app.route("/api/dataset-info", methods=["GET"])
@log_request("dataset-info")
def api_dataset_info():
    try:
        cache_key = "dataset_info_v2"
        if cache_enabled:
            cached = cache.get(cache_key)
            if cached:
                return jsonify(cached)

        train_path = default_train_path()
        val_path = default_val_path()
        test_path = default_test_path()

        for p in (train_path, val_path, test_path):
            if p == train_path and not p.is_file():
                return jsonify({"error": f"Training data not found: {p}"}), 404

        result = dataset_summary(train_path, val_path, test_path)
        result["paths"] = {
            "train": str(train_path),
            "val": str(val_path),
            "test": str(test_path),
        }

        if cache_enabled:
            cache.set(cache_key, result, timeout=3600)
        return jsonify(result)
    except Exception as exc:
        logger.error("dataset summary failed (%s)", type(exc).__name__)
        return jsonify({"error": "Internal server error"}), 500


@app.route("/api/model-info", methods=["GET"])
@log_request("model_info")
def api_model_info():
    try:
        artifact = load_evaluation_artifact()
        result = {
            "model": {
                "model_name": MODEL_NAME,
                "model_type": getattr(model.config, "model_type", "unknown"),
                "num_labels": getattr(model.config, "num_labels", 2),
                "vocab_size": getattr(tokenizer, "vocab_size", None),
                "max_length": getattr(tokenizer, "model_max_length", 512),
                "model_parameters": sum(p.numel() for p in model.parameters()),
                "device": "cuda" if torch.cuda.is_available() else "cpu",
            },
            "training": {
                "model_dir": MODEL_DIR,
                "has_trained_weights": has_trained_weights(MODEL_DIR),
                "is_finetuned": MODEL_IS_FINETUNED,
                "model_source": MODEL_SOURCE,
                "training_status": "finetuned" if MODEL_IS_FINETUNED else "not_finetuned",
            },
            "evaluation_artifact": {
                "path": str(ARTIFACTS_DIR / "evaluation.json"),
                "exists": artifact is not None,
                "summary": artifact.get("summary") if artifact else None,
            },
            "system": {
                "python_version": sys.version.split()[0],
                "torch_version": torch.__version__,
                "cuda_available": torch.cuda.is_available(),
                "timestamp": time.time(),
            },
            "status": "operational",
        }
        return jsonify(result), 200
    except Exception as exc:
        logger.error("model info request failed (%s)", type(exc).__name__)
        return jsonify({"error": "Failed to retrieve model information"}), 500


@app.route("/api/predict/confidence", methods=["POST"])
@_limit_predict_endpoint
@log_request("predict_confidence")
def api_predict_with_confidence():
    blocked = _require_inference_ready()
    if blocked:
        return blocked

    try:
        data = request.get_json()
        if not data:
            return jsonify({"error": "Invalid JSON"}), 400
        text = validate_text_input(data.get("text", ""))
        min_confidence = float(data.get("min_confidence", 0.5))
        if not text:
            return jsonify({"error": "Text is required"}), 400
        if not 0.0 <= min_confidence <= 1.0:
            return jsonify({"error": "Minimum confidence must be between 0.0 and 1.0"}), 400

        preds, prob_pos, prob_neg, lang, lang_conf, source = predict_sentiment_detailed(text)
        out = format_single_prediction(int(preds[0]), float(prob_pos[0]), float(prob_neg[0]))
        meets = out["confidence"] >= min_confidence
        out["meets_threshold"] = meets
        out["min_confidence_required"] = min_confidence
        out["model_source"] = source
        out["language"] = lang
        out["language_confidence"] = round(lang_conf, 3)
        if meets:
            return jsonify(out), 200
        out["warning"] = "Prediction confidence below threshold"
        return jsonify(out), 206
    except ValueError as exc:
        return jsonify({"error": f"Invalid parameter: {exc}"}), 400
    except Exception as exc:
        logger.error("confidence prediction failed (%s)", type(exc).__name__)
        return jsonify({"error": "Internal server error"}), 500


@app.route("/api/predict/batch/export", methods=["POST"])
@_limit_predict_endpoint
@log_request("batch_export")
def api_batch_export():
    blocked = _require_inference_ready()
    if blocked:
        return blocked

    try:
        file = request.files.get("file")
        if not file:
            return jsonify({"error": "No file uploaded"}), 400
        if not allowed_file(file.filename):
            return jsonify({"error": "Invalid file type"}), 400

        results = []
        processed_rows = 0
        for chunk in pd.read_csv(file, chunksize=500):
            if "text" not in chunk.columns:
                return jsonify({"error": 'CSV must contain a "text" column'}), 400
            if processed_rows + len(chunk) > MAX_BATCH_ROWS:
                return jsonify({"error": f"Batch exceeds the {MAX_BATCH_ROWS:,}-row limit"}), 413
            processed_rows += len(chunk)
            text_values = chunk["text"].fillna("").astype(str)
            if text_values.str.strip().eq("").any():
                return jsonify({"error": 'Every CSV row must contain non-empty "text"'}), 400
            texts = [validate_text_input(t) for t in text_values.tolist()]
            preds, prob_pos, prob_neg, _, _, source = predict_sentiment_detailed(texts)
            for i, (t, label, pp, pn) in enumerate(zip(texts, preds, prob_pos, prob_neg)):
                results.append(
                    {
                        "text": t,
                        "predicted_label": int(label),
                        "sentiment": "positive" if int(label) == 1 else "negative",
                        "confidence": float(pp if label == 1 else pn),
                        "probability_positive": float(pp),
                        "model_source": source,
                        "original_label": chunk.iloc[i].get("label", "N/A")
                        if "label" in chunk.columns
                        else "N/A",
                    }
                )

        if processed_rows == 0:
            return jsonify({"error": 'CSV must contain at least one "text" row'}), 400

        output = StringIO()
        pd.DataFrame(results).to_csv(output, index=False)
        output.seek(0)
        return Response(
            output.getvalue(),
            mimetype="text/csv",
            headers={"Content-Disposition": "attachment; filename=predictions.csv"},
        )
    except (pd.errors.EmptyDataError, pd.errors.ParserError):
        return jsonify({"error": "Invalid or empty CSV"}), 400
    except Exception as exc:
        logger.error("batch export failed (%s)", type(exc).__name__)
        return jsonify({"error": "Failed to export batch predictions"}), 500


# Friendly URLs without .html (must match layout.js nav targets)
_PAGE_SHORTCUTS = {
    "home": "index.html",
    "analyze": "batch.html",
    "batch": "batch.html",
    "compare": "compare.html",
    "evaluation": "evaluation.html",
    "metrics": "evaluation.html",
    "dataset": "dataset.html",
    "insights": "insights.html",
    "summary": "summary.html",
    "stats": "summary.html",
    "report": "summary.html",
}


def _wants_html():
    best = request.accept_mimetypes.best_match(["text/html", "application/json"])
    return best == "text/html" or (
        request.accept_mimetypes[best] > request.accept_mimetypes["application/json"]
        if best
        else False
    )


def _send_html_404():
    try:
        return send_from_directory(app.static_folder, "404.html"), 404
    except Exception:
        return (
            "<!DOCTYPE html><html><body><h1>404</h1>"
            '<p><a href="/">Home</a></p></body></html>',
            404,
            {"Content-Type": "text/html; charset=utf-8"},
        )


_MODERN_DIST = Path(__file__).resolve().parent.parent / "frontend-react" / "dist"


@app.route("/modern")
@app.route("/modern/")
@app.route("/modern/<path:subpath>")
def serve_modern_ui(subpath=""):
    """React + TypeScript SPA (v2.2) — build with: make frontend-react-build"""
    if not _MODERN_DIST.is_dir():
        return jsonify(
            {
                "error": "Modern UI not built",
                "hint": "Run: cd frontend-react && npm install && npm run build",
            }
        ), 404
    if subpath and (_MODERN_DIST / subpath).is_file():
        return send_from_directory(_MODERN_DIST, subpath)
    return send_from_directory(_MODERN_DIST, "index.html")


@app.route("/", defaults={"path": "index.html"})
@app.route("/<path:path>")
def serve_frontend(path):
    if ".." in path:
        return _send_html_404() if _wants_html() else (jsonify({"error": "File not found"}), 404)

    if path.lower().rstrip("/") in {"developer", "developer.html"}:
        return redirect("/modern/developer", code=302)

    # Never treat /api/* as a static file (avoids HTML 404 when an API route is missing)
    if path.startswith("api/"):
        return jsonify(
            {
                "error": "API endpoint not found",
                "path": "/" + path,
                "hint": "Restart the server (make serve). v2.0 adds /api/developer/me, /api/billing/checkout, /api/aspects.",
            }
        ), 404

    # Normalize: /index.html/ -> /index.html
    if path.endswith("/") and path != "/":
        return redirect("/" + path.rstrip("/"), code=301)

    shortcut = _PAGE_SHORTCUTS.get(path.lower().rstrip("/"))
    if shortcut:
        path = shortcut

    # Only serve known static extensions or HTML pages
    allowed_suffixes = (
        ".html",
        ".css",
        ".js",
        ".svg",
        ".png",
        ".jpg",
        ".jpeg",
        ".ico",
        ".woff",
        ".woff2",
        ".map",
        ".json",
        ".csv",
    )
    if "." in path.split("/")[-1] and not path.lower().endswith(allowed_suffixes):
        return _send_html_404() if _wants_html() else (jsonify({"error": "File not found"}), 404)

    try:
        return send_from_directory(app.static_folder, path)
    except Exception:
        return _send_html_404() if _wants_html() else (jsonify({"error": "File not found"}), 404)


@app.errorhandler(404)
def not_found(_error):
    if request.path.startswith("/api/"):
        return jsonify({"error": "Resource not found"}), 404
    if _wants_html():
        return _send_html_404()
    return jsonify({"error": "Resource not found"}), 404


@app.errorhandler(500)
def internal_error(error):
    logger.error("Internal server error (%s)", type(error).__name__)
    return jsonify({"error": "Internal server error"}), 500


@app.errorhandler(413)
def request_entity_too_large(_error):
    return jsonify({"error": f"File too large. Maximum: {MAX_FILE_SIZE // (1024 * 1024)}MB"}), 413


if __name__ == "__main__":
    host = os.getenv("HOST", "127.0.0.1")
    port = int(os.getenv("PORT", 8000))
    debug = os.getenv("DEBUG", "False").lower() == "true"
    if not _is_dev:
        if debug:
            logger.warning("DEBUG=true ignored outside development")
        debug = False
    logger.info("Starting Flask on %s:%s (debug=%s)", host, port, debug)
    app.run(host=host, port=port, debug=debug)
