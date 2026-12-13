"""Shared model loading for Flask, FastAPI, and scripts."""
from __future__ import annotations

import logging
import json
import os
import re
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv
from transformers import AutoModelForSequenceClassification, AutoTokenizer

from backend.environment import is_development
from backend.inference_policy import load_inference_policy
from backend.ml_core import has_trained_weights
from backend.provenance import sha256_directory

logger = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_ROOT / ".env", override=False)
MODEL_DIR = os.getenv(
    "MODEL_DIR",
    str(PROJECT_ROOT / "sentiment_model"),
)
MODEL_NAME = os.getenv("MODEL_NAME", "distilbert-base-uncased")
HF_MODEL_REVISION = os.getenv("HF_MODEL_REVISION", "main")


@dataclass
class InferenceBundle:
    tokenizer: object
    model: object
    model_source: str
    model_is_finetuned: bool


def _hub_fallback() -> str:
    explicit = os.getenv("HUB_MODEL_FALLBACK", "").strip()
    if explicit:
        is_production = not is_development()
        allow_production_demo = (
            os.getenv("ALLOW_HUB_FALLBACK_PRODUCTION", "false").lower() == "true"
        )
        if is_production and not allow_production_demo:
            raise RuntimeError(
                "HUB_MODEL_FALLBACK is disabled in production unless "
                "ALLOW_HUB_FALLBACK_PRODUCTION=true is explicitly set for a non-commercial demo."
            )
        if is_production and re.fullmatch(r"[0-9a-fA-F]{40}", HF_MODEL_REVISION) is None:
            raise RuntimeError(
                "Production Hub fallback requires HF_MODEL_REVISION to be an immutable "
                "40-character commit SHA"
            )
        return explicit
    if has_trained_weights(MODEL_DIR):
        return ""
    if is_development():
        return "distilbert-base-uncased-finetuned-sst-2-english"
    return ""


def load_inference_bundle() -> InferenceBundle:
    hub = _hub_fallback()
    allow_untrained = os.getenv("ALLOW_UNTRAINED_BASE", "false").lower() == "true"
    is_dev = is_development()
    if allow_untrained and not is_dev:
        raise RuntimeError("ALLOW_UNTRAINED_BASE is development-only and is disabled in production")

    if has_trained_weights(MODEL_DIR):
        is_dev = is_development()
        manifest_path = Path(MODEL_DIR) / "training_manifest.json"
        manifest = None
        if manifest_path.is_file():
            try:
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            except (OSError, ValueError, json.JSONDecodeError) as exc:
                if not is_dev:
                    raise RuntimeError("Production model training manifest is unreadable") from exc
                logger.warning("Could not read training metadata from %s", manifest_path)
        elif not is_dev:
            raise RuntimeError("Production model requires training_manifest.json")

        model_hash = ""
        validation_hash = ""
        if not is_dev:
            if not isinstance(manifest, dict):
                raise RuntimeError("Production model training manifest has an invalid structure")
            model_hash = manifest.get("model_artifact_sha256", "")
            if not isinstance(model_hash, str) or len(model_hash) != 64:
                raise RuntimeError("Production model manifest is missing a valid artifact SHA-256")
            actual_hash = sha256_directory(
                Path(MODEL_DIR), exclude_files=("training_manifest.json",)
            )
            if actual_hash != model_hash:
                raise RuntimeError("Production model files do not match training_manifest.json")
            validation_hash = manifest.get("data_sha256", {}).get("val", "")
            if not isinstance(validation_hash, str) or len(validation_hash) != 64:
                raise RuntimeError("Production model manifest is missing the validation split SHA-256")

        tokenizer = AutoTokenizer.from_pretrained(MODEL_DIR, local_files_only=True)
        model = AutoModelForSequenceClassification.from_pretrained(MODEL_DIR, local_files_only=True)
        if isinstance(manifest, dict):
            try:
                max_length = int(manifest.get("training", {}).get("max_length", 256))
                if max_length > 0:
                    tokenizer.cinesentiment_max_length = max_length
                policy = load_inference_policy(
                    model_hash or manifest.get("model_artifact_sha256", ""),
                    validation_sha256=validation_hash or None,
                    required=not is_dev,
                )
                if policy.get("source") == "default_stale_preprocessing_policy":
                    logger.warning(
                        "Ignoring stale inference policy; run make select-inference to bind it "
                        "to the current text preprocessing settings"
                    )
                tokenizer.cinesentiment_window_stride = int(policy["window_stride"])
            except (OSError, ValueError, json.JSONDecodeError) as exc:
                if not is_dev:
                    raise RuntimeError("Production inference policy could not be loaded") from exc
                logger.warning("Could not read inference policy for %s", MODEL_DIR)
        logger.info("Loaded fine-tuned weights from %s", MODEL_DIR)
        return InferenceBundle(tokenizer, model, "imdb_finetuned_local", True)

    if hub:
        local_only = not is_dev
        tokenizer = AutoTokenizer.from_pretrained(
            hub,
            revision=HF_MODEL_REVISION,
            local_files_only=local_only,
        )
        model = AutoModelForSequenceClassification.from_pretrained(
            hub,
            revision=HF_MODEL_REVISION,
            local_files_only=local_only,
        )
        logger.warning("Using HUB_MODEL_FALLBACK=%s", hub)
        return InferenceBundle(tokenizer, model, "hub_fallback", False)

    if allow_untrained:
        tokenizer = AutoTokenizer.from_pretrained(MODEL_NAME, revision=HF_MODEL_REVISION)
        model = AutoModelForSequenceClassification.from_pretrained(
            MODEL_NAME, revision=HF_MODEL_REVISION, num_labels=2
        )
        return InferenceBundle(tokenizer, model, "untrained_base", False)

    raise RuntimeError(
        "No trained model weights. Run: make train — or set HUB_MODEL_FALLBACK for dev."
    )


_bundle: InferenceBundle | None = None


def get_inference_bundle() -> InferenceBundle:
    global _bundle
    if _bundle is None:
        _bundle = load_inference_bundle()
        _bundle.model.eval()
    return _bundle
