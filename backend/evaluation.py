"""Statistical evaluation metrics and report builders for sentiment models."""
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np
from sklearn.calibration import calibration_curve
from sklearn.metrics import (
    accuracy_score,
    average_precision_score,
    brier_score_loss,
    confusion_matrix,
    f1_score,
    log_loss,
    precision_recall_curve,
    precision_score,
    recall_score,
    roc_auc_score,
    roc_curve,
)

PROJECT_ROOT = Path(__file__).resolve().parents[1]
ARTIFACTS_DIR = PROJECT_ROOT / "artifacts" / "results"
EVALUATION_JSON = ARTIFACTS_DIR / "evaluation.json"


def sanitize_for_json(obj: Any) -> Any:
    """Replace NaN/Inf so artifacts parse in browsers (strict JSON)."""
    if isinstance(obj, dict):
        return {k: sanitize_for_json(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [sanitize_for_json(v) for v in obj]
    if isinstance(obj, np.ndarray):
        return sanitize_for_json(obj.tolist())
    if isinstance(obj, (np.integer,)):
        return int(obj)
    if isinstance(obj, (np.floating, float)):
        f = float(obj)
        if math.isnan(f) or math.isinf(f):
            return None
        return f
    return obj


def load_evaluation_artifact() -> Optional[Dict[str, Any]]:
    if not EVALUATION_JSON.is_file():
        return None
    with open(EVALUATION_JSON, encoding="utf-8") as f:
        data = json.load(f)
    return sanitize_for_json(data)


def save_evaluation_artifact(
    report: Dict[str, Any], output_path: Path = EVALUATION_JSON
) -> Path:
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    clean = sanitize_for_json(report)
    with output_path.open("w", encoding="utf-8") as f:
        json.dump(clean, f, indent=2, allow_nan=False)
    return output_path


def _validated_labels(
    y_true: np.ndarray, *, allow_empty: bool = False
) -> np.ndarray:
    """Return valid binary labels as a one-dimensional integer array."""
    labels = np.asarray(y_true)
    if labels.ndim != 1 or (not allow_empty and labels.size == 0):
        raise ValueError("y_true must be a non-empty one-dimensional array")
    try:
        numeric = labels.astype(float)
    except (TypeError, ValueError) as exc:
        raise ValueError(
            "y_true must contain only binary labels 0 or 1"
        ) from exc
    if not np.isfinite(numeric).all() or not np.isin(numeric, (0, 1)).all():
        raise ValueError("y_true must contain only binary labels 0 or 1")
    return numeric.astype(int)


def _validated_probabilities(
    probabilities: np.ndarray,
    expected_length: int,
    *,
    name: str = "y_prob_positive",
) -> np.ndarray:
    """Return finite probabilities in [0, 1] aligned to the supplied labels."""
    try:
        values = np.asarray(probabilities, dtype=float)
    except (TypeError, ValueError) as exc:
        raise ValueError(
            f"{name} must contain finite probabilities in [0, 1]"
        ) from exc
    if values.ndim != 1 or len(values) != expected_length:
        raise ValueError(
            f"{name} must be one-dimensional and match y_true length"
        )
    if not np.isfinite(values).all() or np.any((values < 0) | (values > 1)):
        raise ValueError(f"{name} must contain finite probabilities in [0, 1]")
    return values


def _validated_threshold(threshold: float) -> float:
    try:
        value = float(threshold)
    except (TypeError, ValueError) as exc:
        raise ValueError(
            "threshold must be a finite number in [0, 1]"
        ) from exc
    if not np.isfinite(value) or not 0 <= value <= 1:
        raise ValueError("threshold must be a finite number in [0, 1]")
    return value


def compute_classification_metrics(
    y_true: np.ndarray,
    y_prob_positive: np.ndarray,
    threshold: float = 0.5,
) -> Dict[str, Any]:
    """Binary metrics on held-out labels; P(positive) compared to threshold."""
    y_true = _validated_labels(y_true)
    y_prob = _validated_probabilities(y_prob_positive, len(y_true))
    threshold = _validated_threshold(threshold)
    y_pred = (y_prob >= threshold).astype(int)

    metrics: Dict[str, Any] = {
        "accuracy": float(accuracy_score(y_true, y_pred)),
        "f1": float(f1_score(y_true, y_pred, zero_division=0)),
        "precision": float(precision_score(y_true, y_pred, zero_division=0)),
        "recall": float(recall_score(y_true, y_pred, zero_division=0)),
        "label_distribution": [
            int(np.sum(y_true == 0)), int(np.sum(y_true == 1))
        ],
        "confusion_matrix": confusion_matrix(
            y_true, y_pred, labels=[0, 1]
        ).tolist(),
        "threshold": float(threshold),
        "n_samples": int(len(y_true)),
    }

    if len(np.unique(y_true)) > 1:
        metrics["roc_auc"] = float(roc_auc_score(y_true, y_prob))
        metrics["average_precision"] = float(
            average_precision_score(y_true, y_prob)
        )

    return metrics


def threshold_curve_points(
    y_true: np.ndarray,
    y_prob_positive: np.ndarray,
    thresholds: Optional[np.ndarray] = None,
) -> List[Dict[str, float]]:
    """Precision/recall/F1 across decision thresholds (for UI charts)."""
    y_true = _validated_labels(y_true)
    y_prob = _validated_probabilities(y_prob_positive, len(y_true))
    if thresholds is None:
        thresholds = np.linspace(0.1, 0.9, 17)
    else:
        thresholds = np.asarray(thresholds, dtype=float)
        if thresholds.ndim != 1 or not np.isfinite(thresholds).all():
            raise ValueError(
                "thresholds must be a one-dimensional array of finite values"
            )
        if np.any((thresholds < 0) | (thresholds > 1)):
            raise ValueError("thresholds must be within [0, 1]")
    points: List[Dict[str, float]] = []
    for t in thresholds:
        m = compute_classification_metrics(y_true, y_prob, float(t))
        points.append(
            {
                "threshold": float(t),
                "accuracy": m["accuracy"],
                "precision": m["precision"],
                "recall": m["recall"],
                "f1": m["f1"],
            }
        )
    return points


def risk_coverage_curve_points(
    y_true: np.ndarray,
    y_prob_positive: np.ndarray,
    n_points: int = 51,
) -> Dict[str, Any]:
    """Describe error risk after deferring low-confidence predictions.

    Confidence is max(P(positive), P(negative)); each threshold retains every
    example whose confidence is at least that value. Thresholds are a fixed
    grid, so the curve can be reproduced from aggregate model outputs without
    storing review text or per-example predictions in the report.
    """
    y_true = _validated_labels(y_true)
    y_prob = _validated_probabilities(y_prob_positive, len(y_true))
    if isinstance(n_points, bool) or not isinstance(n_points, int) or n_points < 2:
        raise ValueError("n_points must be an integer of at least 2")

    confidence = np.maximum(y_prob, 1.0 - y_prob)
    predicted = (y_prob >= 0.5).astype(int)
    errors = predicted != y_true
    points: List[Dict[str, Any]] = []
    for threshold in np.linspace(0.5, 1.0, n_points):
        retained = confidence >= threshold
        n_retained = int(np.sum(retained))
        n_errors = int(np.sum(errors & retained))
        points.append(
            {
                "confidence_threshold": float(threshold),
                "n_retained": n_retained,
                "n_deferred": int(len(y_true) - n_retained),
                "n_errors": n_errors,
                "coverage": float(n_retained / len(y_true)),
                "selective_risk": (
                    float(n_errors / n_retained) if n_retained else None
                ),
            }
        )

    return {
        "n_samples": int(len(y_true)),
        "confidence_definition": "max(P(Fresh), 1 - P(Fresh))",
        "prediction_threshold": 0.5,
        "threshold_grid": "fixed, evenly spaced from 0.50 to 1.00",
        "interpretation": (
            "Descriptive validation/test operating curve. Coverage is the share "
            "retained; selective risk is the error share among retained cases. "
            "This curve is not a deployment guarantee."
        ),
        "points": points,
    }


def monitoring_distribution_summary(
    y_true: np.ndarray,
    y_prob_positive: np.ndarray,
    threshold: float = 0.5,
    n_bins: int = 10,
    model_revision: Optional[str] = None,
) -> Dict[str, Any]:
    """Store privacy-safe reference distributions for manual drift checks."""
    y_true = _validated_labels(y_true)
    y_prob = _validated_probabilities(y_prob_positive, len(y_true))
    threshold = _validated_threshold(threshold)
    if isinstance(n_bins, bool) or not isinstance(n_bins, int) or n_bins < 2:
        raise ValueError("n_bins must be an integer of at least 2")

    edges = np.linspace(0.0, 1.0, n_bins + 1)
    counts, _ = np.histogram(y_prob, bins=edges)
    n_samples = len(y_true)
    predicted = y_prob >= threshold
    return {
        "n_samples": int(n_samples),
        "model_revision": model_revision,
        "threshold": float(threshold),
        "positive_label_rate": float(np.mean(y_true == 1)),
        "predicted_positive_rate": float(np.mean(predicted)),
        "probability_positive_bins": [
            {
                "lower": float(edges[index]),
                "upper": float(edges[index + 1]),
                "count": int(counts[index]),
                "share": float(counts[index] / n_samples),
            }
            for index in range(n_bins)
        ],
        "distribution_method": (
            f"P(Fresh), {n_bins} fixed equal-width bins on [0, 1]"
        ),
    }


def roc_curve_points(
    y_true: np.ndarray,
    y_prob_positive: np.ndarray,
    max_points: int = 80,
) -> Dict[str, Any]:
    """ROC curve coordinates for Chart.js line plot."""
    y_true = _validated_labels(y_true, allow_empty=True)
    y_prob = _validated_probabilities(y_prob_positive, len(y_true))
    if max_points < 1:
        raise ValueError("max_points must be at least 1")
    if len(np.unique(y_true)) < 2:
        return {"fpr": [], "tpr": [], "thresholds": [], "auc": None}
    fpr, tpr, thr = roc_curve(y_true, y_prob)
    auc = float(roc_auc_score(y_true, y_prob))
    if len(fpr) > max_points:
        idx = np.linspace(0, len(fpr) - 1, max_points).astype(int)
        fpr, tpr, thr = fpr[idx], tpr[idx], thr[idx]
    return {
        "fpr": [float(x) for x in fpr],
        "tpr": [float(x) for x in tpr],
        "thresholds": [float(x) for x in thr],
        "auc": auc,
    }


def bootstrap_metric_cis(
    y_true: np.ndarray,
    y_prob_positive: np.ndarray,
    threshold: float = 0.5,
    n_bootstrap: int = 2000,
    seed: int = 42,
) -> Dict[str, Dict[str, float]]:
    """Fast class-stratified percentile CIs for threshold-based metrics."""
    y_true = _validated_labels(y_true, allow_empty=True)
    y_prob = _validated_probabilities(y_prob_positive, len(y_true))
    threshold = _validated_threshold(threshold)
    n = len(y_true)
    if n < 10 or n_bootstrap < 1:
        return {}

    y_pred = (y_prob >= threshold).astype(int)
    negative = y_true == 0
    positive = y_true == 1
    n_negative = int(np.sum(negative))
    n_positive = int(np.sum(positive))
    if not n_negative or not n_positive:
        return {}

    rng = np.random.default_rng(seed)
    false_positives = rng.binomial(
        n_negative, np.mean(y_pred[negative]), size=n_bootstrap
    )
    true_positives = rng.binomial(
        n_positive, np.mean(y_pred[positive]), size=n_bootstrap
    )
    samples = _binary_confusion_metric_arrays(
        false_positives, true_positives, n_negative, n_positive
    )

    cis: Dict[str, Dict[str, float]] = {}
    for k in ("accuracy", "f1", "precision", "recall"):
        arr = samples[k]
        cis[k] = {
            "low": float(np.percentile(arr, 2.5)),
            "high": float(np.percentile(arr, 97.5)),
            "mean": float(np.mean(arr)),
        }
    return cis


def bootstrap_probability_metric_cis(
    y_true: np.ndarray,
    y_prob_positive: np.ndarray,
    n_bootstrap: int = 2000,
    seed: int = 42,
    ece_bins: int = 10,
) -> Dict[str, Dict[str, float]]:
    """Stratified row-bootstrap CIs for ranking and probability scores.

    Rows are resampled within each true class so every replicate contains both
    classes and keeps the observed class counts. The fixed bin count makes the
    ECE interval interpretable as uncertainty for this specific binning rule.
    """
    y_true = _validated_labels(y_true, allow_empty=True)
    y_prob = _validated_probabilities(y_prob_positive, len(y_true))
    if ece_bins < 1:
        raise ValueError("ece_bins must be at least 1")
    if n_bootstrap < 1 or len(y_true) < 10:
        return {}

    class_rows = [np.flatnonzero(y_true == label) for label in (0, 1)]
    if any(rows.size == 0 for rows in class_rows):
        return {}

    rng = np.random.default_rng(seed)
    ece_key = f"ece_{ece_bins}_bin"
    values = {
        name: np.empty(n_bootstrap, dtype=float)
        for name in (
            "roc_auc",
            "average_precision",
            "brier_score",
            "log_loss",
            ece_key,
        )
    }
    for index in range(n_bootstrap):
        sampled_rows = np.concatenate(
            [rng.choice(rows, size=rows.size, replace=True) for rows in class_rows]
        )
        labels = y_true[sampled_rows]
        probabilities = y_prob[sampled_rows]
        values["roc_auc"][index] = roc_auc_score(labels, probabilities)
        values["average_precision"][index] = average_precision_score(
            labels, probabilities
        )
        values["brier_score"][index] = brier_score_loss(labels, probabilities)
        values["log_loss"][index] = log_loss(labels, probabilities, labels=[0, 1])
        values[ece_key][index] = expected_calibration_error(
            labels, probabilities, n_bins=ece_bins
        )

    return {
        name: {
            "low": float(np.percentile(samples, 2.5)),
            "high": float(np.percentile(samples, 97.5)),
            "mean": float(np.mean(samples)),
        }
        for name, samples in values.items()
    }


def _binary_confusion_metric_arrays(
    false_positives: np.ndarray,
    true_positives: np.ndarray,
    n_negative: int,
    n_positive: int,
) -> Dict[str, np.ndarray]:
    """Compute binary metrics from bootstrap confusion-count arrays."""
    tn = n_negative - false_positives
    fn = n_positive - true_positives
    total = n_negative + n_positive
    precision = np.divide(
        true_positives,
        true_positives + false_positives,
        out=np.zeros_like(true_positives, dtype=float),
        where=(true_positives + false_positives) != 0,
    )
    recall = true_positives / n_positive
    f1 = np.divide(
        2 * true_positives,
        2 * true_positives + false_positives + fn,
        out=np.zeros_like(true_positives, dtype=float),
        where=(2 * true_positives + false_positives + fn) != 0,
    )
    return {
        "accuracy": (tn + true_positives) / total,
        "f1": f1,
        "precision": precision,
        "recall": recall,
    }


def derived_classification_stats(
    confusion_matrix: List[List[int]],
) -> Dict[str, float]:
    """Calculate rates from a 2×2 binary confusion matrix."""
    cm = np.asarray(confusion_matrix, dtype=int)
    tn, fp, fn, tp = int(cm[0, 0]), int(cm[0, 1]), int(cm[1, 0]), int(cm[1, 1])
    n = tn + fp + fn + tp
    if n <= 0:
        return {}
    sensitivity = tp / (tp + fn) if (tp + fn) > 0 else 0.0
    specificity = tn / (tn + fp) if (tn + fp) > 0 else 0.0
    return {
        "true_negatives": tn,
        "false_positives": fp,
        "false_negatives": fn,
        "true_positives": tp,
        "n_samples": n,
        "sensitivity": float(sensitivity),
        "specificity": float(specificity),
        "recall_positive": float(sensitivity),
        "error_rate": float((fp + fn) / n),
        "false_positive_rate": float(fp / (fp + tn)) if (fp + tn) > 0 else 0.0,
        "false_negative_rate": float(fn / (fn + tp)) if (fn + tp) > 0 else 0.0,
        "balanced_accuracy": float((sensitivity + specificity) / 2.0),
        "positive_predictive_value": (
            float(tp / (tp + fp)) if (tp + fp) > 0 else 0.0
        ),
        "negative_predictive_value": (
            float(tn / (tn + fn)) if (tn + fn) > 0 else 0.0
        ),
    }


def pr_curve_points(
    y_true: np.ndarray,
    y_prob_positive: np.ndarray,
    max_points: int = 80,
) -> Dict[str, Any]:
    """Precision–recall curve coordinates for Chart.js."""
    y_true = _validated_labels(y_true, allow_empty=True)
    y_prob = _validated_probabilities(y_prob_positive, len(y_true))
    if max_points < 1:
        raise ValueError("max_points must be at least 1")
    if len(np.unique(y_true)) < 2:
        return {"precision": [], "recall": [], "average_precision": None}
    precision, recall, _ = precision_recall_curve(y_true, y_prob)
    ap = float(average_precision_score(y_true, y_prob))
    if len(precision) > max_points:
        idx = np.linspace(0, len(precision) - 1, max_points).astype(int)
        precision, recall = precision[idx], recall[idx]
    return {
        "precision": [float(x) for x in precision],
        "recall": [float(x) for x in recall],
        "average_precision": ap,
    }


def optimal_threshold_from_curve(
    threshold_points: List[Dict[str, float]],
) -> Optional[Dict[str, float]]:
    """Threshold that maximizes F1 on a precomputed threshold sweep."""
    if not threshold_points:
        return None
    best = max(threshold_points, key=lambda p: p.get("f1", 0.0))
    return {
        "threshold": float(best.get("threshold", 0.5)),
        "f1": float(best.get("f1", 0.0)),
        "precision": float(best.get("precision", 0.0)),
        "recall": float(best.get("recall", 0.0)),
        "accuracy": float(best.get("accuracy", 0.0)),
    }


def metric_deltas(
    primary: Dict[str, Any], baseline: Dict[str, Any]
) -> Dict[str, Optional[float]]:
    """Point estimate deltas (primary − baseline) for headline metrics."""
    keys = (
        "accuracy", "f1", "precision", "recall", "roc_auc",
        "average_precision",
    )
    out: Dict[str, Optional[float]] = {}
    for k in keys:
        a, b = primary.get(k), baseline.get(k)
        if isinstance(a, (int, float)) and isinstance(b, (int, float)):
            out[k] = float(a - b)
        else:
            out[k] = None
    return out


def expected_calibration_error(
    y_true: np.ndarray,
    y_prob_positive: np.ndarray,
    n_bins: int = 10,
) -> float:
    """Expected Calibration Error (ECE) for probabilistic classifiers."""
    y_true = _validated_labels(y_true, allow_empty=True)
    y_prob = _validated_probabilities(y_prob_positive, len(y_true))
    if n_bins < 1:
        raise ValueError("n_bins must be at least 1")
    n = len(y_true)
    if n <= 0:
        return 0.0
    bins = np.linspace(0.0, 1.0, n_bins + 1)
    ece = 0.0
    for i in range(n_bins):
        lo, hi = bins[i], bins[i + 1]
        if i < n_bins - 1:
            mask = (y_prob >= lo) & (y_prob < hi)
        else:
            mask = (y_prob >= lo) & (y_prob <= hi)
        if not np.any(mask):
            continue
        acc = float(np.mean(y_true[mask]))
        conf = float(np.mean(y_prob[mask]))
        ece += float(np.sum(mask)) / n * abs(acc - conf)
    return float(ece)


def calibration_curve_points(
    y_true: np.ndarray,
    y_prob_positive: np.ndarray,
    n_bins: int = 10,
) -> Dict[str, Any]:
    """Reliability diagram coordinates + Brier score and ECE."""
    y_true = _validated_labels(y_true, allow_empty=True)
    y_prob = _validated_probabilities(y_prob_positive, len(y_true))
    if n_bins < 1:
        raise ValueError("n_bins must be at least 1")
    if len(y_true) == 0:
        return {
            "mean_predicted": [],
            "fraction_positive": [],
            "brier_score": None,
            "log_loss": None,
            "ece": None,
            "n_bins": n_bins,
        }
    brier = float(brier_score_loss(y_true, y_prob))
    cross_entropy = float(log_loss(y_true, y_prob, labels=[0, 1]))
    ece = expected_calibration_error(y_true, y_prob, n_bins=n_bins)
    if len(np.unique(y_true)) < 2:
        return {
            "mean_predicted": [],
            "fraction_positive": [],
            "brier_score": brier,
            "log_loss": cross_entropy,
            "ece": ece,
            "n_bins": n_bins,
        }
    frac_pos, mean_pred = calibration_curve(
        y_true, y_prob, n_bins=n_bins, strategy="uniform"
    )
    return {
        "mean_predicted": [float(x) for x in mean_pred],
        "fraction_positive": [float(x) for x in frac_pos],
        "brier_score": brier,
        "log_loss": cross_entropy,
        "ece": ece,
        "n_bins": n_bins,
    }


def build_stats_report(artifact: Dict[str, Any]) -> Dict[str, Any]:
    """Build the coursework summary using test metrics as primary."""
    if not artifact or "splits" not in artifact:
        return {"error": "No evaluation artifact"}

    protocol = artifact.get("protocol", {})
    bootstrap_count = int(protocol.get("bootstrap_resamples") or 2000)
    bootstrap_seed = int(protocol.get("bootstrap_seed") or 42)
    report: Dict[str, Any] = {
        "generated_at": artifact.get("generated_at"),
        "methodology": artifact.get("methodology"),
        "training": artifact.get("training"),
        "protocol": {
            "task": "binary_sentiment",
            "splits": "70% train / 15% val / 15% test (stratified, seed=42)",
            "decision_threshold": protocol.get("threshold", 0.5),
            "bootstrap": (
                f"Class-stratified percentile CIs "
                f"(B={bootstrap_count:,}, seed={bootstrap_seed}); "
                "conditional error-count resampling for threshold metrics and "
                "within-class row resampling for ranking/probability scores; "
                "paired bootstrap for model differences"
            ),
            "primary_report_split": "test",
        },
        "splits": {},
        "model_comparison": None,
        "calibration": artifact.get("calibration", {}),
        "curves": {
            split_name: {
                "risk_coverage_curve": (
                    artifact.get("curves", {})
                    .get(split_name, {})
                    .get("risk_coverage_curve")
                )
            }
            for split_name in ("val", "test")
        },
        "monitoring_reference": artifact.get("monitoring_reference", {}),
    }
    calibration_by_split = artifact.get("calibration", {})

    for split_name in ("val", "test"):
        block = artifact.get("splits", {}).get(split_name)
        if not block:
            continue
        m = block.get("metrics", {})
        calibration = calibration_by_split.get(split_name, {})
        intervals = dict(m.get("confidence_intervals") or {})
        calibration_intervals = calibration.get("confidence_intervals") or {}
        if calibration_intervals.get("ece") is not None:
            intervals["ece"] = calibration_intervals["ece"]
        report["splits"][split_name] = {
            "n_samples": block.get("n_samples") or m.get("n_samples"),
            "metrics": {
                k: m.get(k)
                for k in (
                    "accuracy",
                    "f1",
                    "precision",
                    "recall",
                    "roc_auc",
                    "average_precision",
                )
                if m.get(k) is not None
            },
            "confidence_intervals": intervals,
            "confusion_matrix": m.get("confusion_matrix"),
        }
        for metric in ("brier_score", "log_loss", "ece"):
            value = calibration.get(metric)
            if value is not None:
                report["splits"][split_name]["metrics"][metric] = value
        if calibration_intervals.get("brier_score") is not None:
            intervals["brier_score"] = calibration_intervals["brier_score"]
        if calibration_intervals.get("ece") is not None:
            intervals["ece"] = calibration_intervals["ece"]
        if m.get("confusion_matrix"):
            report["splits"][split_name]["derived"] = (
                derived_classification_stats(
                    m["confusion_matrix"]
                )
            )

    bert_test = artifact.get("splits", {}).get("test", {}).get("metrics", {})
    baseline = artifact.get("baselines", {}).get("tfidf_logistic", {})
    bl_test = baseline.get("splits", {}).get("test", {}).get("metrics", {})
    if bert_test and bl_test:
        report["model_comparison"] = {
            "split": "test",
            "distilbert": {
                k: bert_test.get(k)
                for k in (
                    "accuracy", "f1", "precision", "recall",
                    "roc_auc", "average_precision",
                )
            },
            "tfidf_logistic": {
                k: bl_test.get(k)
                for k in (
                    "accuracy", "f1", "precision", "recall",
                    "roc_auc", "average_precision",
                )
            },
            "deltas": metric_deltas(bert_test, bl_test),
            "interpretation": (
                "Δ = DistilBERT − TF-IDF on test split (point estimate). "
                "See hypothesis tests for formal comparison."
            ),
        }

    if artifact.get("hypothesis_tests"):
        report["hypothesis_tests"] = artifact["hypothesis_tests"]

    return report
