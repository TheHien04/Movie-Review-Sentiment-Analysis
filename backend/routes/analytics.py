"""Evaluation artifact and statistics API routes."""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

import pandas as pd
from flask import Flask, jsonify, redirect, request, send_from_directory

from backend.ml_core import (
    ARTIFACTS_DIR,
    build_stats_report,
    capstone_readiness,
    calibration_curve_points,
    default_test_path,
    default_val_path,
    derived_classification_stats,
    load_evaluation_artifact,
    metric_deltas,
    optimal_threshold_from_curve,
    pr_curve_points,
    read_labeled_csv,
    roc_curve_points,
    sanitize_for_json,
    threshold_curve_points,
)


@dataclass(frozen=True)
class AnalyticsRouteServices:
    """Runtime services that belong to the Flask application instance."""

    logger: Any
    log_request: Callable[[str], Callable]
    limit_compute_endpoint: Callable[[Callable], Callable]
    metrics_max_rows: int
    cache_enabled: bool
    cache: Any
    app_version: str
    model_source: str
    model_is_finetuned: bool
    predict_sentiment: Callable[..., Any]
    docs_dir: Path


def register_analytics_routes(
    app: Flask, services: AnalyticsRouteServices
) -> None:
    """Attach the evaluation and statistics routes to Flask."""

    @app.route("/api/openapi.yaml", methods=["GET"])
    def openapi_yaml():
        """OpenAPI 3 specification."""
        return send_from_directory(
            services.docs_dir, "openapi.yaml", mimetype="text/yaml"
        )

    @app.route("/api/docs", methods=["GET"])
    def api_docs():
        """Swagger UI — cinema-themed interactive API reference."""
        return redirect("/api-docs.html")

    @app.route("/artifacts/results/evaluation.json", methods=["GET"])
    def evaluation_artifact_file():
        """Evaluation report for the frontend fallback."""
        artifact = load_evaluation_artifact()
        if not artifact:
            return jsonify({"error": "evaluation.json not found"}), 404
        return jsonify(artifact)

    @app.route("/artifacts/results/insights_curves.json", methods=["GET"])
    def insights_curves_artifact_file():
        """Precomputed ROC/threshold curves (strict JSON for browser parse)."""
        path = ARTIFACTS_DIR / "insights_curves.json"
        if not path.is_file():
            return jsonify(
                {
                    "error": "insights_curves.json not found. Run: "
                    "make insights-curves"
                }
            ), 404
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        return jsonify(sanitize_for_json(data))

    @app.route("/artifacts/results/calibration.json", methods=["GET"])
    def calibration_artifact_file():
        """Precomputed calibration data for the Insights page."""
        path = ARTIFACTS_DIR / "calibration.json"
        if not path.is_file():
            return jsonify(
                {
                    "error": "calibration.json not found. Run: "
                    "make insights-curves"
                }
            ), 404
        return send_from_directory(
            ARTIFACTS_DIR, "calibration.json", mimetype="application/json"
        )

    @app.route("/artifacts/results/dataset_info.json", methods=["GET"])
    def dataset_info_artifact_file():
        """Dataset overview for when the API is unavailable."""
        path = ARTIFACTS_DIR / "dataset_info.json"
        if not path.is_file():
            return jsonify(
                {
                    "error": "dataset_info.json not found. Run: "
                    "make dataset-info"
                }
            ), 404
        return send_from_directory(
            ARTIFACTS_DIR, "dataset_info.json", mimetype="application/json"
        )

    @app.route("/artifacts/results/error_analysis_test.csv", methods=["GET"])
    def error_analysis_csv():
        path = ARTIFACTS_DIR / "error_analysis_test.csv"
        if not path.is_file():
            return jsonify(
                {
                    "error": "error_analysis_test.csv not found. Run: "
                    "make error-analysis"
                }
            ), 404
        return send_from_directory(
            ARTIFACTS_DIR, "error_analysis_test.csv", mimetype="text/csv"
        )

    @app.route("/api/model-comparison", methods=["GET"])
    @services.log_request("model-comparison")
    def api_model_comparison():
        """Compare DistilBERT with the TF-IDF baseline."""
        artifact = load_evaluation_artifact()
        if not artifact:
            return jsonify(
                {"error": "No evaluation artifact. Run: make capstone"}
            ), 503

        split = request.args.get("split", "test").lower()
        if split not in ("val", "test"):
            return jsonify({"error": 'split must be "val" or "test"'}), 400

        rows = []
        bert_split = artifact.get("splits", {}).get(split, {})
        bert = bert_split.get("metrics", {})
        if bert:
            rows.append(
                {
                    "model": "DistilBERT (fine-tuned)",
                    "accuracy": bert.get("accuracy"),
                    "f1": bert.get("f1"),
                    "precision": bert.get("precision"),
                    "recall": bert.get("recall"),
                    "roc_auc": bert.get("roc_auc"),
                    "average_precision": bert.get("average_precision"),
                    "confidence_intervals": bert.get("confidence_intervals"),
                }
            )

        baseline = artifact.get("baselines", {}).get("tfidf_logistic", {})
        bl_split = baseline.get("splits", {}).get(split, {})
        bl_metrics = bl_split.get("metrics", {})
        if bl_metrics:
            rows.append(
                {
                    "model": "TF-IDF + Logistic Regression",
                    "accuracy": bl_metrics.get("accuracy"),
                    "f1": bl_metrics.get("f1"),
                    "precision": bl_metrics.get("precision"),
                    "recall": bl_metrics.get("recall"),
                    "roc_auc": bl_metrics.get("roc_auc"),
                    "average_precision": bl_metrics.get("average_precision"),
                    "confidence_intervals": bl_metrics.get(
                        "confidence_intervals"
                    ),
                }
            )

        if len(rows) < 2:
            return (
                jsonify(
                    {
                        "error": "Baseline not found. Run: make baseline",
                        "split": split,
                        "models": rows,
                    }
                ),
                503,
            )

        deltas = metric_deltas(rows[0], rows[1])
        hypothesis = artifact.get("hypothesis_tests", {}).get(split, {})
        logistic_comparison = hypothesis.get("comparisons", {}).get(
            "tfidf_logistic", {}
        )
        paired_probability_score_difference = logistic_comparison.get(
            "paired_probability_score_difference", {}
        )

        return jsonify(
            {
                "split": split,
                "models": rows,
                "deltas": deltas,
                "paired_probability_score_difference": (
                    paired_probability_score_difference
                ),
                "delta_note": (
                    "Δ = DistilBERT − TF-IDF on the same held-out reviews. "
                    "Paired difference intervals have Bonferroni-adjusted 95% "
                    "family-wise coverage across 21 metrics; corrected hypothesis "
                    "tests are reported separately."
                ),
                "training": artifact.get("training"),
                "methodology": artifact.get("methodology"),
                "data_source": "evaluation_artifact",
            }
        )

    def _curves_for_split(split: str, recompute: bool = False, max_rows=None):
        """Build ROC, PR, calibration, and validation threshold curves."""
        artifact = load_evaluation_artifact()
        if not recompute and artifact:
            stored = artifact.get("curves", {}).get(split)
            if stored:
                sample_count = (
                    artifact.get("splits", {})
                    .get(split, {})
                    .get("n_samples")
                )
                return stored, "evaluation_artifact", sample_count

        path = default_val_path() if split == "val" else default_test_path()
        if not path.is_file():
            return None, None, 0

        cap = (
            max_rows
            if max_rows and max_rows > 0
            else services.metrics_max_rows or None
        )
        texts, y_true = read_labeled_csv(path, max_rows=cap)
        _, prob_pos, _ = services.predict_sentiment(texts)
        curves = {
            "threshold_curve": threshold_curve_points(y_true, prob_pos),
            "roc_curve": roc_curve_points(y_true, prob_pos),
            "pr_curve": pr_curve_points(y_true, prob_pos),
            "calibration_curve": calibration_curve_points(y_true, prob_pos),
        }
        return curves, "computed", len(texts)

    @app.route("/api/threshold-curve", methods=["GET"])
    @services.limit_compute_endpoint
    @services.log_request("threshold-curve")
    def api_threshold_curve():
        split = request.args.get("split", "val").lower()
        if split not in ("val", "test"):
            return jsonify({"error": 'split must be "val" or "test"'}), 400
        recompute = request.args.get("recompute", "false").lower() == "true"
        max_rows = request.args.get("max_rows", type=int) or 1500

        cache_key = f"threshold_curve_{split}_{max_rows}"
        if services.cache_enabled and not recompute:
            cached = services.cache.get(cache_key)
            if cached:
                return jsonify(cached)

        curves, source, n = _curves_for_split(
            split, recompute=recompute, max_rows=max_rows
        )
        if not curves:
            return jsonify(
                {"error": "Could not compute threshold curve", "split": split}
            ), 503

        payload = {
            "split": split,
            "data_source": source,
            "n_samples": n,
            "points": curves.get("threshold_curve", []),
        }
        if services.cache_enabled:
            services.cache.set(cache_key, payload, timeout=3600)
        return jsonify(payload)

    @app.route("/api/roc-curve", methods=["GET"])
    @services.limit_compute_endpoint
    @services.log_request("roc-curve")
    def api_roc_curve():
        split = request.args.get("split", "val").lower()
        if split not in ("val", "test"):
            return jsonify({"error": 'split must be "val" or "test"'}), 400
        recompute = request.args.get("recompute", "false").lower() == "true"
        max_rows = request.args.get("max_rows", type=int) or 1500

        cache_key = f"roc_curve_{split}_{max_rows}"
        if services.cache_enabled and not recompute:
            cached = services.cache.get(cache_key)
            if cached:
                return jsonify(cached)

        curves, source, n = _curves_for_split(
            split, recompute=recompute, max_rows=max_rows
        )
        if not curves:
            return jsonify(
                {"error": "Could not compute ROC curve", "split": split}
            ), 503

        roc = curves.get("roc_curve", {})
        payload = {
            "split": split,
            "data_source": source,
            "n_samples": n,
            "fpr": roc.get("fpr", []),
            "tpr": roc.get("tpr", []),
            "auc": roc.get("auc"),
        }
        if services.cache_enabled:
            services.cache.set(cache_key, payload, timeout=3600)
        return jsonify(payload)

    @app.route("/api/pr-curve", methods=["GET"])
    @services.limit_compute_endpoint
    @services.log_request("pr-curve")
    def api_pr_curve():
        split = request.args.get("split", "val").lower()
        if split not in ("val", "test"):
            return jsonify({"error": 'split must be "val" or "test"'}), 400
        recompute = request.args.get("recompute", "false").lower() == "true"
        max_rows = request.args.get("max_rows", type=int) or 1500

        cache_key = f"pr_curve_{split}_{max_rows}"
        if services.cache_enabled and not recompute:
            cached = services.cache.get(cache_key)
            if cached:
                return jsonify(cached)

        curves, source, n = _curves_for_split(
            split, recompute=recompute, max_rows=max_rows
        )
        if not curves:
            return jsonify(
                {"error": "Could not compute PR curve", "split": split}
            ), 503

        pr = curves.get("pr_curve", {})
        payload = {
            "split": split,
            "data_source": source,
            "n_samples": n,
            "precision": pr.get("precision", []),
            "recall": pr.get("recall", []),
            "average_precision": pr.get("average_precision"),
        }
        if services.cache_enabled:
            services.cache.set(cache_key, payload, timeout=3600)
        return jsonify(payload)

    @app.route("/api/insights-curves", methods=["GET"])
    @services.limit_compute_endpoint
    @services.log_request("insights-curves")
    def api_insights_curves():
        """Return the curve data used by the Insights page."""
        split = request.args.get("split", "val").lower()
        if split not in ("val", "test"):
            return jsonify({"error": 'split must be "val" or "test"'}), 400
        recompute = request.args.get("recompute", "false").lower() == "true"
        max_rows = request.args.get("max_rows", type=int) or 1500

        cache_key = f"insights_curves_{split}_{max_rows}"
        if services.cache_enabled and not recompute:
            cached = services.cache.get(cache_key)
            if cached:
                return jsonify(cached)

        curves, source, n = _curves_for_split(
            split, recompute=recompute, max_rows=max_rows
        )
        if not curves:
            return jsonify(
                {"error": "Could not compute curves", "split": split}
            ), 503

        roc = curves.get("roc_curve", {})
        pr = curves.get("pr_curve", {})
        payload = {
            "split": split,
            "data_source": source,
            "n_samples": n,
            "roc_curve": roc,
            "threshold_curve": curves.get("threshold_curve", []),
            "pr_curve": pr,
            "calibration_curve": curves.get("calibration_curve", {}),
        }
        if services.cache_enabled:
            services.cache.set(cache_key, payload, timeout=3600)
        return jsonify(payload)

    @app.route("/api/calibration-curve", methods=["GET"])
    @services.limit_compute_endpoint
    @services.log_request("calibration-curve")
    def api_calibration_curve():
        """Reliability diagram data + Brier score and ECE."""
        split = request.args.get("split", "val").lower()
        if split not in ("val", "test"):
            return jsonify({"error": 'split must be "val" or "test"'}), 400
        recompute = request.args.get("recompute", "false").lower() == "true"
        max_rows = request.args.get("max_rows", type=int) or 1500

        cache_key = f"calibration_curve_{split}_{max_rows}"
        if services.cache_enabled and not recompute:
            cached = services.cache.get(cache_key)
            if cached:
                return jsonify(cached)

        curves, source, n = _curves_for_split(
            split, recompute=recompute, max_rows=max_rows
        )
        if not curves:
            return jsonify(
                {
                    "error": "Could not compute calibration curve",
                    "split": split,
                }
            ), 503

        cal = curves.get("calibration_curve", {})
        payload = {
            "split": split,
            "data_source": source,
            "n_samples": n,
            "mean_predicted": cal.get("mean_predicted", []),
            "fraction_positive": cal.get("fraction_positive", []),
            "brier_score": cal.get("brier_score"),
            "ece": cal.get("ece"),
            "n_bins": cal.get("n_bins", 10),
        }
        if services.cache_enabled:
            services.cache.set(cache_key, payload, timeout=3600)
        return jsonify(payload)

    @app.route("/api/stats-report", methods=["GET"])
    @services.log_request("stats-report")
    def api_stats_report():
        """Return the statistics report with the test split as primary."""
        artifact = load_evaluation_artifact()
        if not artifact:
            return jsonify(
                {"error": "No evaluation artifact. Run: make evaluate"}
            ), 503
        report = build_stats_report(artifact)
        report["version"] = services.app_version
        report["data_source"] = "evaluation_artifact"
        return jsonify(report)

    @app.route("/api/capstone-status", methods=["GET"])
    @services.log_request("capstone-status")
    def api_capstone_status():
        """Capstone / defense readiness checklist (artifacts + docs)."""
        status = capstone_readiness()
        status["version"] = services.app_version
        return jsonify(status)

    @app.route("/api/statistical-summary", methods=["GET"])
    @services.log_request("statistical-summary")
    def api_statistical_summary():
        """Return metrics, derived rates, CIs, and model comparison context."""
        split = request.args.get("split", "val").lower()
        if split not in ("val", "test"):
            return jsonify({"error": 'split must be "val" or "test"'}), 400

        artifact = load_evaluation_artifact()
        if not artifact:
            return jsonify(
                {"error": "No evaluation artifact. Run: make evaluate"}
            ), 503

        split_data = artifact.get("splits", {}).get(split)
        if not split_data:
            return jsonify({"error": f"No metrics for split: {split}"}), 404

        metrics = split_data.get("metrics", {})
        cm = metrics.get("confusion_matrix")
        derived = derived_classification_stats(cm) if cm else {}

        curves_block = artifact.get("curves", {}).get(split, {})
        optimal = optimal_threshold_from_curve(
            curves_block.get("threshold_curve", [])
        )

        comparison_resp = None
        bert_m = metrics
        bl_m = (
            artifact.get("baselines", {})
            .get("tfidf_logistic", {})
            .get("splits", {})
            .get(split, {})
            .get("metrics", {})
        )
        if bl_m:
            comparison_resp = {
                "deltas": metric_deltas(bert_m, bl_m),
                "distilbert_f1": bert_m.get("f1"),
                "baseline_f1": bl_m.get("f1"),
            }

        return jsonify(
            {
                "version": services.app_version,
                "split": split,
                "methodology": artifact.get("methodology"),
                "generated_at": artifact.get("generated_at"),
                "n_samples": (
                    split_data.get("n_samples") or metrics.get("n_samples")
                ),
                "threshold": metrics.get("threshold", 0.5),
                "metrics": metrics,
                "derived": derived,
                "optimal_threshold": optimal,
                "model_comparison": comparison_resp,
                "error_analysis": artifact.get("error_analysis"),
                "data_source": "evaluation_artifact",
            }
        )

    @app.route("/api/error-analysis", methods=["GET"])
    @services.log_request("error-analysis")
    def api_error_analysis():
        """Misclassified test reviews as JSON (for in-app error viewer)."""
        csv_path = ARTIFACTS_DIR / "error_analysis_test.csv"
        artifact = load_evaluation_artifact() or {}
        meta = artifact.get("error_analysis", {})

        error_type = request.args.get("error_type", "all").lower()
        if error_type not in ("all", "false_positive", "false_negative"):
            return jsonify(
                {"error": 'error_type must be "all", "false_positive", or "false_negative"'}
            ), 400
        limit = request.args.get("limit", type=int) or 200
        limit = max(1, min(limit, 500))
        offset = request.args.get("offset", default=0, type=int)
        if offset is None or offset < 0:
            return jsonify({"error": "offset must be a non-negative integer"}), 400

        if not csv_path.is_file():
            return jsonify(
                {
                    "error": "error_analysis_test.csv not found",
                    "hint": "Run: make error-analysis",
                    "summary": meta,
                    "rows": [],
                }
            ), 404

        df = pd.read_csv(csv_path)
        total_errors = len(df)
        total_false_positives = (
            int((df["error_type"] == "false_positive").sum())
            if "error_type" in df.columns
            else 0
        )
        total_false_negatives = (
            int((df["error_type"] == "false_negative").sum())
            if "error_type" in df.columns
            else 0
        )
        if (
            error_type in ("false_positive", "false_negative")
            and "error_type" in df.columns
        ):
            df = df[df["error_type"] == error_type]

        filtered_total = len(df)
        rows = df.iloc[offset : offset + limit].to_dict(orient="records")

        summary = dict(meta) if meta else {}
        if not summary.get("n_errors"):
            summary["sample_count"] = total_errors
            summary["n_false_positive"] = total_false_positives
            summary["n_false_negative"] = total_false_negatives

        return jsonify(
            {
                "summary": summary,
                "rows": rows,
                "counts": {
                    "false_positive": total_false_positives,
                    "false_negative": total_false_negatives,
                    "total_errors": total_errors,
                    "filtered_total": filtered_total,
                    "returned": len(rows),
                    "offset": offset,
                    "limit": limit,
                },
                "data_source": "error_analysis_test.csv",
            }
        )

    @app.route("/api/dashboard-summary", methods=["GET"])
    @services.log_request("dashboard-summary")
    def api_dashboard_summary():
        artifact = load_evaluation_artifact()
        summary = {
            "version": services.app_version,
            "model_source": services.model_source,
            "model_is_finetuned": services.model_is_finetuned,
            "has_evaluation_artifact": artifact is not None,
            "features": [
                "stats_report_page",
                "stats_report_api",
                "hypothesis_tests_mcnemar_bootstrap",
                "capstone_readiness_api",
                "defense_checklist_page",
                "calibration_reliability_curve",
                "insights_dashboard",
                "roc_threshold_pr_curves",
                "statistical_summary_api",
                "derived_classification_stats",
                "optimal_threshold_f1",
                "model_comparison_deltas",
                "error_analysis_viewer",
                "error_analysis_api",
                "error_analysis_export",
                "bootstrap_ci_metrics",
                "risk_coverage_validation_curve",
                "manual_human_labeled_cohort_drift_monitor",
                "tfidf_baseline",
                "keyboard_shortcuts",
                "demo_review_chips",
                "compare_demo_chips",
                "cinema_unified_theme",
                "val_test_split_selector",
            ],
        }
        if artifact:
            summary["generated_at"] = artifact.get("generated_at")
            summary["metrics_summary"] = artifact.get("summary", {})
            summary["has_baselines"] = "baselines" in artifact
            summary["has_curves"] = bool(artifact.get("curves"))
        return jsonify(summary)
