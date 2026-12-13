"""
ML utilities: model readiness, metrics (sklearn), bootstrap CIs, evaluation artifacts.
"""
from __future__ import annotations

import json
import inspect
import os
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
from dotenv import load_dotenv

from backend.evaluation import (
    _binary_confusion_metric_arrays,
    _validated_labels,
    _validated_probabilities,
    _validated_threshold,
    ARTIFACTS_DIR as _EVALUATION_ARTIFACTS_DIR,
    EVALUATION_JSON as _EVALUATION_JSON,
    bootstrap_metric_cis,
    bootstrap_probability_metric_cis,
    build_stats_report,
    calibration_curve_points,
    compute_classification_metrics,
    derived_classification_stats,
    expected_calibration_error,
    load_evaluation_artifact,
    metric_deltas,
    monitoring_distribution_summary,
    optimal_threshold_from_curve,
    pr_curve_points,
    risk_coverage_curve_points,
    roc_curve_points,
    sanitize_for_json,
    save_evaluation_artifact,
    threshold_curve_points,
)  # noqa: F401

from backend.statistical_tests import (
    bonferroni_correction,
    bootstrap_metric_difference,
    bootstrap_paired_probability_score_difference,
    classification_effect_sizes,
    cohens_h,
    compare_classifiers_hypothesis,
    mcnemar_test,
    summarize_hypothesis_block,
    summarize_hypothesis_report,
)  # noqa: F401


PROJECT_ROOT = Path(__file__).resolve().parents[1]

__all__ = [
    "ARTIFACTS_DIR",
    "DATA_RAW_DIR",
    "DATA_SAMPLES_DIR",
    "DEFAULT_INFERENCE_WINDOW_STRIDE",
    "DEFAULT_MAX_INFERENCE_CHARS",
    "EVALUATION_JSON",
    "WEIGHT_FILENAMES",
    "_binary_confusion_metric_arrays",
    "_validated_labels",
    "_validated_probabilities",
    "_validated_threshold",
    "bonferroni_correction",
    "bootstrap_metric_cis",
    "bootstrap_probability_metric_cis",
    "bootstrap_metric_difference",
    "bootstrap_paired_probability_score_difference",
    "build_stats_report",
    "calibration_curve_points",
    "capstone_readiness",
    "classification_effect_sizes",
    "cohens_h",
    "compare_classifiers_hypothesis",
    "compute_classification_metrics",
    "dataset_summary",
    "default_test_path",
    "default_train_path",
    "default_val_path",
    "derived_classification_stats",
    "expected_calibration_error",
    "format_single_prediction",
    "has_trained_weights",
    "load_evaluation_artifact",
    "max_inference_chars",
    "metric_deltas",
    "monitoring_distribution_summary",
    "mcnemar_test",
    "optimal_threshold_from_curve",
    "prepare_texts_for_inference",
    "pr_curve_points",
    "predict_probs",
    "read_labeled_csv",
    "risk_coverage_curve_points",
    "roc_curve_points",
    "sanitize_for_json",
    "save_evaluation_artifact",
    "split_review_sentences",
    "summarize_hypothesis_block",
    "summarize_hypothesis_report",
    "threshold_curve_points",
]

DATA_RAW_DIR = PROJECT_ROOT / "data" / "raw"
DATA_SAMPLES_DIR = PROJECT_ROOT / "data" / "samples"
ARTIFACTS_DIR = _EVALUATION_ARTIFACTS_DIR
EVALUATION_JSON = _EVALUATION_JSON

WEIGHT_FILENAMES = ("pytorch_model.bin", "model.safetensors")
DEFAULT_INFERENCE_WINDOW_STRIDE = 128
DEFAULT_MAX_INFERENCE_CHARS = 10_000
_ENV_FILE_LOADED = False


def max_inference_chars() -> int:
    """Return the shared API/evaluation character limit."""
    global _ENV_FILE_LOADED
    if not _ENV_FILE_LOADED:
        load_dotenv(PROJECT_ROOT / ".env", override=False)
        _ENV_FILE_LOADED = True
    value = int(os.getenv("MAX_TEXT_LENGTH", str(DEFAULT_MAX_INFERENCE_CHARS)))
    if value <= 0:
        raise ValueError("MAX_TEXT_LENGTH must be positive")
    return value


def prepare_texts_for_inference(texts, max_chars: int | None = None) -> list[str]:
    """Apply the same truncation and whitespace cleanup used by the HTTP API."""
    if isinstance(texts, str):
        texts = [texts]
    else:
        texts = list(texts)
    limit = max_inference_chars() if max_chars is None else int(max_chars)
    if limit <= 0:
        raise ValueError("max_chars must be positive")
    if any(not isinstance(text, str) for text in texts):
        raise TypeError("Inference inputs must be strings")
    return [text[:limit].strip() for text in texts]


def predict_probs(
    model,
    tokenizer,
    texts,
    batch_size=32,
    max_length=256,
    stride=0,
    window_batch_size=32,
):
    """Average positive probabilities across overlapping windows of each text."""
    import torch

    texts = prepare_texts_for_inference(texts)
    if not texts:
        return np.empty(0, dtype=float)
    if max_length <= 0 or stride < 0 or stride >= max_length:
        raise ValueError("Require max_length > 0 and 0 <= stride < max_length")
    if batch_size <= 0 or window_batch_size <= 0:
        raise ValueError("batch_size and window_batch_size must be positive")

    model.eval()
    tokenizer_input_names = set(
        getattr(tokenizer, "model_input_names", ("input_ids", "attention_mask"))
    )
    # Some saved tokenizer configs advertise inputs that the loaded model class
    # does not accept (for example, token_type_ids for DistilBERT). Filter by
    # the model's explicit forward signature to avoid a runtime TypeError.
    forward = getattr(model, "forward", None)
    if callable(forward):
        try:
            parameters = inspect.signature(forward).parameters.values()
        except (TypeError, ValueError):
            parameters = ()
        else:
            if not any(
                parameter.kind is inspect.Parameter.VAR_KEYWORD
                for parameter in parameters
            ):
                tokenizer_input_names.intersection_update(
                    parameter.name
                    for parameter in parameters
                    if parameter.kind
                    in (
                        inspect.Parameter.POSITIONAL_OR_KEYWORD,
                        inspect.Parameter.KEYWORD_ONLY,
                    )
                )
    all_probs = []
    for i in range(0, len(texts), batch_size):
        batch = texts[i : i + batch_size]
        inputs = tokenizer(
            batch,
            padding=True,
            truncation=True,
            max_length=max_length,
            stride=stride,
            return_overflowing_tokens=stride > 0,
            return_tensors="pt",
        )
        sample_mapping = inputs.pop("overflow_to_sample_mapping", None)
        if sample_mapping is None:
            sample_mapping = torch.arange(len(batch))
        sample_mapping = sample_mapping.cpu().numpy()
        model_inputs = {
            key: value
            for key, value in inputs.items()
            if key in tokenizer_input_names
        }
        window_probs = np.empty(len(sample_mapping), dtype=float)
        for start in range(0, len(sample_mapping), window_batch_size):
            stop = start + window_batch_size
            window_inputs = {key: value[start:stop] for key, value in model_inputs.items()}
            with torch.no_grad():
                logits = model(**window_inputs).logits
                window_probs[start:stop] = (
                    torch.softmax(logits, dim=1)[:, 1].cpu().numpy()
                )

        probability_sums = np.bincount(
            sample_mapping, weights=window_probs, minlength=len(batch)
        )
        window_counts = np.bincount(sample_mapping, minlength=len(batch))
        if np.any(window_counts == 0):
            raise RuntimeError("Tokenizer did not produce a window for every input text")
        all_probs.extend(probability_sums / window_counts)
    return np.asarray(all_probs, dtype=float)


def has_trained_weights(model_dir: os.PathLike | str) -> bool:
    path = Path(model_dir)
    return any((path / name).is_file() for name in WEIGHT_FILENAMES)


def resolve_data_path(env_var: str, default: Path) -> Path:
    override = os.getenv(env_var)
    return Path(override).resolve() if override else default.resolve()


def default_train_path() -> Path:
    return resolve_data_path("TRAIN_DATA_PATH", DATA_RAW_DIR / "train.csv")


def default_val_path() -> Path:
    return resolve_data_path("VAL_DATA_PATH", DATA_RAW_DIR / "val.csv")


def default_test_path() -> Path:
    return resolve_data_path("TEST_DATA_PATH", DATA_RAW_DIR / "test.csv")


def split_review_sentences(text: str, max_sentences: int = 14) -> List[str]:
    """Split review into sentences for per-sentence sentiment arc (no retraining)."""
    if not text or not str(text).strip():
        return []
    cleaned = re.sub(r"\s+", " ", str(text).strip())
    parts = re.split(r"(?<=[.!?…])\s+|\n+", cleaned)
    sentences = [s.strip() for s in parts if s.strip() and len(s.strip()) > 2]
    if len(sentences) <= 1 and ";" in cleaned:
        sentences = [s.strip() for s in cleaned.split(";") if s.strip()]
    return sentences[:max_sentences]


def format_single_prediction(label: int, prob_positive: float, prob_negative: float) -> Dict[str, Any]:
    prob_positive = float(prob_positive)
    prob_negative = float(prob_negative)
    confidence = prob_positive if label == 1 else prob_negative
    return {
        "label": int(label),
        "probability": prob_positive,
        "probability_positive": prob_positive,
        "probability_negative": prob_negative,
        "confidence": float(confidence),
        "sentiment": "positive" if label == 1 else "negative",
    }


def read_labeled_csv(path: Path, max_rows: Optional[int] = None) -> Tuple[List[str], np.ndarray]:
    df = pd.read_csv(path, nrows=max_rows)
    if "text" not in df.columns or "label" not in df.columns:
        raise ValueError(f'CSV must contain "text" and "label" columns: {path}')
    texts = df["text"].astype(str).tolist()
    labels = df["label"].astype(int).values
    return texts, labels


def _count_csv_rows(path: Path) -> int:
    """Fast row count without loading full text into memory."""
    if not path.is_file():
        return 0
    with open(path, "rb") as f:
        return max(0, sum(1 for _ in f) - 1)


def dataset_summary(train_path: Path, val_path: Path, test_path: Path) -> Dict[str, Any]:
    train_count = _count_csv_rows(train_path)
    val_count = _count_csv_rows(val_path)
    test_count = _count_csv_rows(test_path)

    train_labels = pd.read_csv(train_path, usecols=["label"])
    train_preview = pd.read_csv(train_path, usecols=["text", "label"], nrows=8000)
    rotten = int((train_labels["label"] == 0).sum())
    fresh = int((train_labels["label"] == 1).sum())
    stats = {
        "Total samples (all splits)": train_count + val_count + test_count,
        "Training split": train_count,
        "Validation split": val_count,
        "Test split": test_count,
        "Fresh (train only)": fresh,
        "Rotten (train only)": rotten,
        "Avg. review length (chars, train)": int(
            train_preview["text"].astype(str).str.len().mean()
        ),
        # Legacy keys used by older frontend chart code
        "Negative": rotten,
        "Positive": fresh,
    }
    label_counts = {"negative": rotten, "positive": fresh}
    statistics = {
        "total_samples": train_count + val_count + test_count,
        "train_samples": train_count,
        "val_samples": val_count,
        "test_samples": test_count,
    }
    n_sample = min(5, len(train_preview))
    samples = (
        train_preview.sample(n=n_sample, random_state=42)[["text", "label"]].to_dict(
            orient="records"
        )
        if n_sample
        else []
    )
    return {
        "stats": stats,
        "samples": samples,
        "statistics": statistics,
        "label_counts": label_counts,
        "data_source": "measured",
    }


def capstone_readiness(project_root: Optional[Path] = None) -> Dict[str, Any]:
    """Checklist for capstone / statistics defense readiness (artifacts + docs)."""
    root = project_root or PROJECT_ROOT
    artifact = load_evaluation_artifact()
    model_dir = root / "sentiment_model"

    def _check(
        check_id: str,
        label: str,
        ok: bool,
        hint: str = "",
        required: bool = True,
    ) -> Dict[str, Any]:
        return {
            "id": check_id,
            "label": label,
            "ok": bool(ok),
            "hint": hint,
            "required": required,
        }

    test_block = (artifact or {}).get("splits", {}).get("test", {})
    test_metrics = test_block.get("metrics", {})
    baselines = (artifact or {}).get("baselines", {})
    hypothesis = (artifact or {}).get("hypothesis_tests", {}).get("test", {})

    insights_path = ARTIFACTS_DIR / "insights_curves.json"
    insights_ok = False
    if insights_path.is_file():
        try:
            ic = json.loads(insights_path.read_text(encoding="utf-8"))
            test_curves = ic.get("splits", {}).get("test", {})
            insights_ok = "calibration_curve" in test_curves
        except (json.JSONDecodeError, OSError):
            insights_ok = False

    items = [
        _check(
            "model_weights",
            "Fine-tuned model weights (sentiment_model/)",
            has_trained_weights(model_dir),
            "make train",
        ),
        _check(
            "evaluation_json",
            "Evaluation artifact (evaluation.json)",
            EVALUATION_JSON.is_file(),
            "make evaluate",
        ),
        _check(
            "test_metrics",
            "Held-out test split metrics",
            bool(test_metrics.get("accuracy") is not None),
            "make evaluate",
        ),
        _check(
            "bootstrap_ci",
            "Bootstrap 95% CI on test metrics",
            bool(test_metrics.get("confidence_intervals")),
            "make evaluate",
        ),
        _check(
            "tfidf_baseline",
            "All three TF-IDF baselines in evaluation.json",
            all(name in baselines for name in ("tfidf_logistic", "tfidf_naive_bayes", "tfidf_svm")),
            "make baseline",
        ),
        _check(
            "hypothesis_tests",
            "Hypothesis tests (McNemar + bootstrap Δ)",
            bool(hypothesis.get("mcnemar")),
            "make evaluate",
        ),
        _check(
            "error_csv",
            "Error analysis export (test FP/FN)",
            (ARTIFACTS_DIR / "error_analysis_test.csv").is_file(),
            "make evaluate",
        ),
        _check(
            "insights_curves",
            "ROC / PR / calibration curves artifact",
            insights_ok,
            "make evaluate",
        ),
        _check(
            "calibration_bundle",
            "Frontend calibration fallback bundle",
            (root / "frontend" / "data" / "calibration-data.js").is_file(),
            "make insights-curves",
        ),
        _check(
            "eda_notebook",
            "EDA notebook for báo cáo",
            (root / "notebooks" / "01_eda_imdb.ipynb").is_file(),
            "Open notebooks/01_eda_imdb.ipynb",
        ),
        _check(
            "methodology_doc",
            "Methodology documentation",
            (root / "docs" / "METHODOLOGY.md").is_file(),
            "",
            required=False,
        ),
        _check(
            "demo_script",
            "Defense demo script",
            (root / "docs" / "DEMO_SCRIPT.md").is_file(),
            "",
            required=False,
        ),
    ]

    required_items = [i for i in items if i.get("required", True)]
    passed_required = sum(1 for i in required_items if i["ok"])
    total_required = len(required_items)
    all_required_ok = passed_required == total_required

    summary_line = None
    if test_metrics:
        acc = test_metrics.get("accuracy")
        f1 = test_metrics.get("f1")
        if acc is not None and f1 is not None:
            summary_line = f"Test: accuracy {acc * 100:.2f}%, F1 {f1 * 100:.2f}%"

    return {
        "ready": all_required_ok,
        "passed": passed_required,
        "total": total_required,
        "score_label": f"{passed_required}/{total_required}",
        "items": items,
        "test_summary": summary_line,
        "hypothesis_summary": hypothesis.get("mcnemar", {}).get("interpretation"),
        "pipeline": "make capstone",
    }
