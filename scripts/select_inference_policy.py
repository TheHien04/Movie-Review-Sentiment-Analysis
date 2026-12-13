"""Select single-window or sliding-window inference on IMDb validation only."""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from backend.inference_policy import INPUT_PREPROCESSING, POLICY_PATH  # noqa: E402
from backend.ml_core import (  # noqa: E402
    ARTIFACTS_DIR,
    DEFAULT_INFERENCE_WINDOW_STRIDE,
    max_inference_chars,
    predict_probs,
    save_evaluation_artifact,
)
from backend.provenance import sha256_file  # noqa: E402
from scripts.evaluate_model import (  # noqa: E402
    BOOTSTRAP_SEED,
    N_BOOTSTRAP,
    evaluate_predictions,
    load_verified_models,
    make_comparison_report,
    project_relative_path,
    read_split,
    validate_imdb_provenance,
)

REPORT_PATH = ARTIFACTS_DIR / "inference_strategy_validation.json"


def select_policy(model_dir: Path = PROJECT_ROOT / "sentiment_model") -> dict:
    models, tokenizer, training_manifest, baseline_manifest, training_path, baseline_path = (
        load_verified_models(model_dir)
    )
    split_paths = {
        "train": PROJECT_ROOT / "data" / "raw" / "train.csv",
        "val": PROJECT_ROOT / "data" / "raw" / "val.csv",
        "test": PROJECT_ROOT / "data" / "raw" / "test.csv",
    }
    manifest_path, data_manifest, split_hashes = validate_imdb_provenance(
        split_paths, training_manifest, baseline_manifest
    )
    _frame, texts, labels = read_split(split_paths["val"])
    max_input_characters = max_inference_chars()
    max_length = int(training_manifest.get("training", {}).get("max_length", 256))
    stride = DEFAULT_INFERENCE_WINDOW_STRIDE
    if stride >= max_length:
        raise SystemExit(
            f"Candidate stride {stride} must be smaller than model max_length {max_length}"
        )

    model = models["distilbert"]
    head_probabilities = predict_probs(
        model, tokenizer, texts, max_length=max_length, stride=0
    )
    window_probabilities = predict_probs(
        model, tokenizer, texts, max_length=max_length, stride=stride
    )
    head_metrics = evaluate_predictions(labels, head_probabilities, N_BOOTSTRAP)
    window_metrics = evaluate_predictions(labels, window_probabilities, N_BOOTSTRAP)
    paired_comparison = make_comparison_report(
        labels,
        {"distilbert": window_probabilities, "single_window": head_probabilities},
        N_BOOTSTRAP,
        split="validation",
    )

    # Select the higher validation F1; use the cheaper single window on an exact tie.
    selected_stride = stride if window_metrics["f1"] > head_metrics["f1"] else 0
    selected_strategy = (
        "mean_overlapping_windows" if selected_stride else "single_window_truncation"
    )
    model_sha256 = training_manifest["model_artifact_sha256"]
    policy = {
        "schema_version": 2,
        "strategy": selected_strategy,
        "window_stride": selected_stride,
        "max_length": max_length,
        "max_input_characters": max_input_characters,
        "input_preprocessing": INPUT_PREPROCESSING,
        "selection_split": "validation",
        "selection_metric": "f1",
        "selection_rule": "maximum validation F1; exact ties use single-window inference",
        "selected_validation_metrics": (
            window_metrics if selected_stride else head_metrics
        ),
        "model_artifact_sha256": model_sha256,
        "validation_split_sha256": split_hashes["val"],
        "test_split_used_for_selection": False,
        "external_data_used_for_selection": False,
        "selected_at": datetime.now(timezone.utc).isoformat(),
    }

    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "split": "validation",
        "n_samples": len(labels),
        "threshold": 0.5,
        "max_input_characters": max_input_characters,
        "n_texts_over_api_character_limit": sum(
            len(text) > max_input_characters for text in texts
        ),
        "input_cleanup": "truncate to max_input_characters, then strip leading/trailing whitespace",
        "bootstrap_resamples": N_BOOTSTRAP,
        "bootstrap_seed": BOOTSTRAP_SEED,
        "candidates": {
            "single_window_truncation": {
                "window_stride": 0,
                "metrics": head_metrics,
            },
            "mean_overlapping_windows": {
                "window_stride": stride,
                "metrics": window_metrics,
            },
        },
        "paired_comparison": paired_comparison,
        "selected_policy": policy,
        "provenance": {
            "training_manifest": project_relative_path(training_path),
            "baseline_manifest": project_relative_path(baseline_path),
            "imdb_data_manifest": project_relative_path(manifest_path),
            "dataset_revision": data_manifest.get("source", {}).get("revision"),
            "validation_split_sha256": split_hashes["val"],
            "model_artifact_sha256": model_sha256,
            "selection_code_sha256": sha256_file(Path(__file__)),
            "validation_text_saved": False,
        },
    }

    POLICY_PATH.parent.mkdir(parents=True, exist_ok=True)
    POLICY_PATH.write_text(json.dumps(policy, indent=2) + "\n", encoding="utf-8")
    save_evaluation_artifact(report, REPORT_PATH)
    return report


def main() -> None:
    report = select_policy()
    selected = report["selected_policy"]
    candidates = report["candidates"]
    print(f"Selected inference strategy: {selected['strategy']}")
    print(
        "Validation F1: "
        f"single={candidates['single_window_truncation']['metrics']['f1']:.4f}, "
        f"windows={candidates['mean_overlapping_windows']['metrics']['f1']:.4f}"
    )
    print(f"Wrote policy to {POLICY_PATH}")
    print(f"Wrote validation evidence to {REPORT_PATH}")


if __name__ == "__main__":
    main()
