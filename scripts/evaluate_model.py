"""Evaluate the frozen models once and write the coursework evidence artifact."""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from transformers import AutoModelForSequenceClassification, AutoTokenizer

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from backend.ml_core import (  # noqa: E402
    ARTIFACTS_DIR,
    EVALUATION_JSON,
    bonferroni_correction,
    bootstrap_metric_cis,
    bootstrap_probability_metric_cis,
    calibration_curve_points,
    compare_classifiers_hypothesis,
    compute_classification_metrics,
    default_train_path,
    default_test_path,
    default_val_path,
    has_trained_weights,
    max_inference_chars,
    monitoring_distribution_summary,
    prepare_texts_for_inference,
    pr_curve_points,
    predict_probs,
    roc_curve_points,
    risk_coverage_curve_points,
    save_evaluation_artifact,
    summarize_hypothesis_report,
    threshold_curve_points,
)
from backend.inference_policy import POLICY_PATH, load_inference_policy  # noqa: E402
from backend.provenance import (  # noqa: E402
    runtime_versions,
    sha256_directory,
    sha256_file,
    validate_data_manifest,
)
from scripts.data_preprocessing import IMDB_DATASET_ID, IMDB_DATASET_REVISION  # noqa: E402

MODEL_DIR = PROJECT_ROOT / "sentiment_model"
BASELINES_DIR = ARTIFACTS_DIR / "baselines"
THRESHOLD = 0.5
BOOTSTRAP_SEED = 42
N_BOOTSTRAP = 2000
N_COMPARISON_BOOTSTRAP = 20000
BASELINE_FILES = {
    "tfidf_logistic": "tfidf_logistic.joblib",
    "tfidf_naive_bayes": "tfidf_naive_bayes.joblib",
    "tfidf_svm": "tfidf_svm.joblib",
}


def read_split(path: Path) -> tuple[pd.DataFrame, list[str], np.ndarray]:
    if not path.is_file():
        raise SystemExit(f"Missing {path}. Run: make preprocess")
    frame = pd.read_csv(path)
    if not {"text", "label"}.issubset(frame.columns):
        raise SystemExit(f"Expected text and label columns in {path}")
    if frame[["text", "label"]].isna().any().any():
        raise SystemExit(f"Missing text or label values in {path}")
    labels = pd.to_numeric(frame["label"], errors="coerce")
    if labels.isna().any() or not labels.isin([0, 1]).all():
        raise SystemExit(f"Expected binary labels 0/1 in {path}")
    frame["label"] = labels.astype(int)
    frame["text"] = frame["text"].astype(str)
    return frame, frame["text"].tolist(), frame["label"].to_numpy()


def project_relative_path(path: Path) -> str:
    """Store repository paths portably; retain only the filename for external inputs."""
    try:
        return path.resolve().relative_to(PROJECT_ROOT).as_posix()
    except ValueError:
        return path.name


def evaluate_predictions(y_true: np.ndarray, y_prob: np.ndarray, n_bootstrap: int) -> dict:
    metrics = compute_classification_metrics(y_true, y_prob, THRESHOLD)
    confidence_intervals = bootstrap_metric_cis(
        y_true,
        y_prob,
        THRESHOLD,
        n_bootstrap=n_bootstrap,
        seed=BOOTSTRAP_SEED,
    )
    confidence_intervals.update(
        bootstrap_probability_metric_cis(
            y_true,
            y_prob,
            n_bootstrap=n_bootstrap,
            seed=BOOTSTRAP_SEED,
        )
    )
    metrics["confidence_intervals"] = confidence_intervals
    return metrics


def make_comparison_report(
    y_true: np.ndarray,
    model_probabilities: dict[str, np.ndarray],
    n_bootstrap: int,
    split: str = "test",
) -> dict:
    comparisons = {}
    p_values = {}
    baseline_count = sum(
        model_name != "distilbert" for model_name in model_probabilities
    )
    interval_family_size = baseline_count * 7
    for baseline_name, baseline_probs in model_probabilities.items():
        if baseline_name == "distilbert":
            continue
        result = compare_classifiers_hypothesis(
            y_true,
            model_probabilities["distilbert"],
            baseline_probs,
            threshold=THRESHOLD,
            split=split,
            n_bootstrap=n_bootstrap,
            seed=BOOTSTRAP_SEED,
            baseline_name=baseline_name,
            family_size=interval_family_size,
        )
        comparisons[baseline_name] = result
        p_values[f"{baseline_name}_mcnemar"] = result["mcnemar"]["p_value"]
        for metric, block in result["bootstrap_difference"].items():
            p_values[f"{baseline_name}_bootstrap_{metric}"] = block["p_value_two_sided"]

    if not comparisons:
        return {}

    correction = bonferroni_correction(p_values)
    corrected_results = correction.get("results", {})
    for baseline_name, comparison in comparisons.items():
        mcnemar_key = f"{baseline_name}_mcnemar"
        comparison["mcnemar"]["significant_bonferroni"] = corrected_results.get(
            mcnemar_key, {}
        ).get("significant_bonferroni", False)
        for metric, result in comparison["bootstrap_difference"].items():
            key = f"{baseline_name}_bootstrap_{metric}"
            result["significant_bonferroni"] = corrected_results.get(key, {}).get(
                "significant_bonferroni", False
            )
    primary = comparisons.get("tfidf_logistic", {})
    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "split": split,
        "threshold": THRESHOLD,
        "n_bootstrap": n_bootstrap,
        "seed": BOOTSTRAP_SEED,
        "description": (
            f"Fixed paired comparisons on the {split} split; "
            "Bonferroni correction covers the pre-specified inferential test family; "
            "paired difference intervals use Bonferroni simultaneous coverage "
            f"across the {interval_family_size} baseline-by-metric gaps and "
            "do not add hypothesis tests."
        ),
        "paired_difference_interval_family": {
            "familywise_confidence": 0.95,
            "family_size": interval_family_size,
            "n_bootstrap": n_bootstrap,
            "method": "Bonferroni-adjusted paired class-stratified percentile bootstrap",
        },
        "comparisons": comparisons,
        "multiple_comparison_correction": correction,
        "mcnemar": primary.get("mcnemar"),
        "bootstrap_difference": primary.get("bootstrap_difference"),
        "effect_sizes": primary.get("effect_sizes"),
        "takeaway": summarize_hypothesis_report({"comparisons": comparisons}),
    }
    return report


def export_error_analysis(
    frame: pd.DataFrame,
    y_true: np.ndarray,
    y_prob: np.ndarray,
    split_name: str,
    output_dir: Path = ARTIFACTS_DIR,
) -> dict:
    y_pred = (y_prob >= THRESHOLD).astype(int)
    error_indices = np.flatnonzero(y_true != y_pred)
    rows = [
        {
            "index": int(index),
            "true_label": int(y_true[index]),
            "predicted_label": int(y_pred[index]),
            "prob_positive": float(y_prob[index]),
            "error_type": "false_positive" if y_pred[index] == 1 else "false_negative",
            "text_preview": str(frame.iloc[index]["text"])[:400],
        }
        for index in error_indices
    ]
    output_dir.mkdir(parents=True, exist_ok=True)
    out_path = output_dir / f"error_analysis_{split_name}.csv"
    columns = [
        "index",
        "true_label",
        "predicted_label",
        "prob_positive",
        "error_type",
        "text_preview",
    ]
    pd.DataFrame(rows, columns=columns).to_csv(out_path, index=False)
    fp_count = int(np.sum((y_true == 0) & (y_pred == 1)))
    fn_count = int(np.sum((y_true == 1) & (y_pred == 0)))
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "split": split_name,
        "threshold": THRESHOLD,
        "n_total": int(len(y_true)),
        "n_errors": int(len(error_indices)),
        "false_positives": fp_count,
        "false_negatives": fn_count,
        "error_rate": float(len(error_indices) / len(y_true)) if len(y_true) else 0.0,
        "export_path": project_relative_path(out_path),
        "sample_count": len(rows),
    }


def load_verified_models(
    model_dir: Path = MODEL_DIR,
    baselines_dir: Path = BASELINES_DIR,
) -> tuple[dict, object, dict, dict, Path, Path]:
    """Load model artifacts only after their manifests and hashes pass validation."""
    if not has_trained_weights(model_dir):
        raise SystemExit(f"No weights in {model_dir}. Train first: make train")

    training_manifest_path = model_dir / "training_manifest.json"
    if not training_manifest_path.is_file():
        raise SystemExit(
            f"Missing {training_manifest_path}. Retrain to record validation-only provenance."
        )
    training_manifest = json.loads(training_manifest_path.read_text(encoding="utf-8"))
    if training_manifest.get("test_split_used") is not False:
        raise SystemExit(
            "Training manifest does not confirm validation-only model fitting; retrain first."
        )
    training_code = PROJECT_ROOT / "scripts" / "model_training.py"
    if training_manifest.get("training_code_sha256") != sha256_file(training_code):
        raise SystemExit("Training code differs from the manifest; retrain before evaluation.")
    if training_manifest.get("model_artifact_sha256") != sha256_directory(
        model_dir, exclude_files=("training_manifest.json",)
    ):
        raise SystemExit("Model files differ from the training manifest; retrain before evaluation.")

    tokenizer = AutoTokenizer.from_pretrained(model_dir)
    transformer = AutoModelForSequenceClassification.from_pretrained(model_dir)
    transformer.eval()
    models = {"distilbert": transformer}

    baseline_manifest_path = baselines_dir / "manifest.json"
    if not baseline_manifest_path.is_file():
        raise SystemExit("Missing baseline manifest. Train baselines first: make baseline")
    baseline_manifest = json.loads(baseline_manifest_path.read_text(encoding="utf-8"))
    if baseline_manifest.get("test_split_used") is not False:
        raise SystemExit(
            "Baseline manifest does not confirm train-only fitting; retrain baselines first."
        )
    baseline_code = PROJECT_ROOT / "scripts" / "baseline_tfidf.py"
    if baseline_manifest.get("training_code_sha256") != sha256_file(baseline_code):
        raise SystemExit("Baseline training code differs from its manifest; retrain baselines first.")

    missing_baselines = []
    for name, filename in BASELINE_FILES.items():
        model_path = baselines_dir / filename
        if not model_path.is_file():
            missing_baselines.append(filename)
            continue
        model_info = baseline_manifest.get("models", {}).get(name, {})
        if model_info.get("path") != project_relative_path(model_path):
            raise SystemExit(f"Baseline manifest path mismatch for {name}; retrain baselines first.")
        if model_info.get("sha256") != sha256_file(model_path):
            raise SystemExit(f"Baseline file differs from its manifest for {name}; retrain baselines first.")
        models[name] = joblib.load(model_path)

    if missing_baselines:
        raise SystemExit(
            f"Missing baseline model(s): {', '.join(missing_baselines)}. Train baselines first: make baseline"
        )
    return (
        models,
        tokenizer,
        training_manifest,
        baseline_manifest,
        training_manifest_path,
        baseline_manifest_path,
    )


def validate_imdb_provenance(
    split_paths: dict[str, Path], training_manifest: dict, baseline_manifest: dict
) -> tuple[Path, dict, dict[str, str]]:
    """Verify source CSVs against the split, model, and baseline manifests."""
    if not {"train", "val"}.issubset(split_paths):
        raise ValueError("Train and validation paths are required to verify model provenance")
    data_manifest_path, data_manifest, data_hashes = validate_data_manifest(
        split_paths,
        source_repository=IMDB_DATASET_ID,
        source_revision=IMDB_DATASET_REVISION,
        preprocessing_code_path=PROJECT_ROOT / "scripts" / "data_preprocessing.py",
    )

    training_hashes = training_manifest.get("data_sha256", {})
    if any(training_hashes.get(name) != data_hashes[name] for name in ("train", "val")):
        raise SystemExit("Train/validation data differ from the training manifest; retrain before evaluation.")
    if baseline_manifest.get("training_sha256") != data_hashes["train"]:
        raise SystemExit("Baseline was fitted on different training data; run: make baseline")
    return data_manifest_path, data_manifest, data_hashes


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model-dir", type=Path, default=MODEL_DIR)
    parser.add_argument("--output", type=Path, default=EVALUATION_JSON)
    args = parser.parse_args()
    (
        models,
        tokenizer,
        training_manifest,
        baseline_manifest,
        training_manifest_path,
        baseline_manifest_path,
    ) = load_verified_models(args.model_dir)

    split_paths = {
        "train": default_train_path(),
        "val": default_val_path(),
        "test": default_test_path(),
    }
    data_manifest_path, data_manifest, data_hashes = validate_imdb_provenance(
        split_paths, training_manifest, baseline_manifest
    )
    inference_policy = load_inference_policy(
        training_manifest.get("model_artifact_sha256", ""),
        validation_sha256=data_hashes["val"],
        required=True,
    )

    split_data = {
        "val": read_split(split_paths["val"]),
        "test": read_split(split_paths["test"]),
    }
    max_input_characters = max_inference_chars()
    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "model_dir": project_relative_path(args.model_dir),
        "model_source": "imdb_finetuned_local",
        "methodology": (
            f"Threshold 0.5; {N_BOOTSTRAP:,} class-stratified bootstrap resamples "
            "for single-model operating-point and probability-score intervals; "
            f"paired comparisons use {N_COMPARISON_BOOTSTRAP:,} resamples and "
            "simultaneous Bonferroni intervals across 21 metric gaps; "
            "test split used for final reporting."
        ),
        "training": training_manifest,
        "protocol": {
            "threshold": THRESHOLD,
            "threshold_selected_on": None,
            "bootstrap_resamples": N_BOOTSTRAP,
            "paired_comparison_bootstrap_resamples": N_COMPARISON_BOOTSTRAP,
            "paired_difference_interval_family_size": 21,
            "bootstrap_seed": BOOTSTRAP_SEED,
            "test_used_for_selection": False,
            "inference_strategy": inference_policy["strategy"],
            "window_stride": inference_policy["window_stride"],
            "inference_policy_selected_on": "validation F1",
            "max_input_characters": max_input_characters,
            "input_cleanup": "truncate to max_input_characters, then strip leading/trailing whitespace",
        },
        "splits": {},
        "summary": {},
        "baselines": {},
        "curves": {},
        "calibration": {},
        "monitoring_reference": {},
    }

    for split_name, (frame, texts, labels) in split_data.items():
        inference_texts = prepare_texts_for_inference(texts, max_input_characters)
        report["splits"][split_name] = {
            "split": split_name,
            "n_samples": len(labels),
            "n_texts_over_api_character_limit": sum(
                len(text) > max_input_characters for text in texts
            ),
        }
        report["curves"][split_name] = {}
        report["calibration"][split_name] = {}
        split_probabilities = {}

        for model_name, model in models.items():
            if model_name == "distilbert":
                max_length = training_manifest.get("training", {}).get("max_length", 256)
                probs = predict_probs(
                    model,
                    tokenizer,
                    inference_texts,
                    max_length=max_length,
                    stride=int(inference_policy["window_stride"]),
                )
            else:
                probs = model.predict_proba(inference_texts)[:, 1]
            split_probabilities[model_name] = probs
            metrics = evaluate_predictions(labels, probs, N_BOOTSTRAP)
            model_block = report["splits"][split_name] if model_name == "distilbert" else None
            if model_block is not None:
                model_block.update(
                    {
                        "dataset_path": project_relative_path(
                            split_paths[split_name]
                        ),
                        "threshold": THRESHOLD,
                        "metrics": metrics,
                    }
                )
                report["summary"][f"{split_name}_accuracy"] = metrics["accuracy"]
                report["summary"][f"{split_name}_f1"] = metrics["f1"]
                calibration_curve = calibration_curve_points(labels, probs)
                calibration_curve["confidence_intervals"] = {
                    "brier_score": metrics["confidence_intervals"].get("brier_score"),
                    "log_loss": metrics["confidence_intervals"].get("log_loss"),
                    "ece": metrics["confidence_intervals"].get("ece_10_bin"),
                }
                report["curves"][split_name] = {
                    "roc_curve": roc_curve_points(labels, probs),
                    "pr_curve": pr_curve_points(labels, probs),
                    "calibration_curve": calibration_curve,
                    "risk_coverage_curve": risk_coverage_curve_points(labels, probs),
                }
                report["monitoring_reference"][split_name] = (
                    monitoring_distribution_summary(
                        labels,
                        probs,
                        THRESHOLD,
                        model_revision=training_manifest.get("model_artifact_sha256"),
                    )
                )
                if split_name == "val":
                    report["curves"][split_name]["threshold_curve"] = threshold_curve_points(
                        labels, probs
                    )
                report["calibration"][split_name] = report["curves"][split_name][
                    "calibration_curve"
                ]
            else:
                baseline_info = baseline_manifest.get("models", {}).get(model_name, {})
                baseline = report["baselines"].setdefault(
                    model_name,
                    {
                        "model": baseline_info.get("model", model_name),
                        "description": baseline_info.get("description", ""),
                        "trained_at": baseline_manifest.get("generated_at"),
                        "seed": baseline_manifest.get("seed", 42),
                        "splits": {},
                        "summary": {},
                    },
                )
                baseline["splits"][split_name] = {
                    "split": split_name,
                    "dataset_path": project_relative_path(
                        split_paths[split_name]
                    ),
                    "n_samples": len(labels),
                    "threshold": THRESHOLD,
                    "metrics": metrics,
                }
                baseline["summary"][f"{split_name}_accuracy"] = metrics["accuracy"]
                baseline["summary"][f"{split_name}_f1"] = metrics["f1"]

        if split_name == "val":
            report["validation_error_analysis"] = export_error_analysis(
                frame,
                labels,
                split_probabilities["distilbert"],
                split_name="val",
                output_dir=args.output.parent,
            )
        elif split_name == "test":
            report["hypothesis_tests"] = {
                "test": make_comparison_report(
                    labels, split_probabilities, N_COMPARISON_BOOTSTRAP
                )
            }
            report["error_analysis"] = export_error_analysis(
                frame,
                labels,
                split_probabilities["distilbert"],
                split_name="test",
                output_dir=args.output.parent,
            )

    report["provenance"] = {
        "test_split_used_for_selection": False,
        "baseline_models_evaluated": sorted(name for name in models if name != "distilbert"),
        "training_manifest": project_relative_path(training_manifest_path),
        "baseline_manifest": project_relative_path(baseline_manifest_path),
        "data_manifest": project_relative_path(data_manifest_path),
        "dataset_source_revision": data_manifest.get("source", {}).get("revision"),
        "preprocessing_code_sha256": data_manifest.get("preprocessing_code_sha256"),
        "model_artifact_sha256": training_manifest.get("model_artifact_sha256"),
        "metrics_code_sha256": sha256_file(PROJECT_ROOT / "backend" / "ml_core.py"),
        "shared_metrics_code_sha256": sha256_file(
            PROJECT_ROOT / "backend" / "evaluation.py"
        ),
        "statistical_tests_code_sha256": sha256_file(
            PROJECT_ROOT / "backend" / "statistical_tests.py"
        ),
        "baseline_model_sha256": {
            name: baseline_manifest["models"][name]["sha256"] for name in BASELINE_FILES
        },
        "evaluation_code_sha256": sha256_file(Path(__file__)),
        "inference_policy_sha256": sha256_file(POLICY_PATH),
        "runtime_versions": runtime_versions(
            ("numpy", "pandas", "scikit-learn", "torch", "transformers", "joblib")
        ),
        "data_sha256": {
            **training_manifest.get("data_sha256", {}),
            "test": data_hashes["test"],
        },
    }
    out_path = save_evaluation_artifact(report, args.output)
    print(f"Wrote {out_path}")
    print(json.dumps(report["summary"], indent=2))


if __name__ == "__main__":
    main()
