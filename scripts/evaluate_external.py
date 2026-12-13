"""Evaluate frozen IMDb models on a separate Rotten Tomatoes test partition."""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from backend.ml_core import (  # noqa: E402
    ARTIFACTS_DIR,
    calibration_curve_points,
    default_train_path,
    default_test_path,
    default_val_path,
    max_inference_chars,
    prepare_texts_for_inference,
    pr_curve_points,
    predict_probs,
    roc_curve_points,
    save_evaluation_artifact,
)
from backend.inference_policy import POLICY_PATH, load_inference_policy  # noqa: E402
from backend.provenance import runtime_versions, sha256_file  # noqa: E402
from scripts.evaluate_model import (  # noqa: E402
    BOOTSTRAP_SEED,
    N_COMPARISON_BOOTSTRAP,
    N_BOOTSTRAP,
    THRESHOLD,
    evaluate_predictions,
    load_verified_models,
    make_comparison_report,
    project_relative_path,
    read_split,
    validate_imdb_provenance,
)

DATASET_ID = "cornell-movie-review-data/rotten_tomatoes"
DATASET_REVISION = "aa13bc287fa6fcab6daf52f0dfb9994269ffea28"
DATASET_CACHE_DIR = PROJECT_ROOT / "data" / "external" / "rotten_tomatoes"
OUTPUT_PATH = ARTIFACTS_DIR / "external_evaluation_rotten_tomatoes.json"
EXTERNAL_SPLIT = "external_rotten_tomatoes_test"


def canonical_text(text: str) -> str:
    """Normalize whitespace and case for exact cross-corpus duplicate checks."""
    return " ".join(text.casefold().split())


def records_sha256(texts: list[str], labels: np.ndarray) -> str:
    """Hash ordered text/label records without storing or logging review text."""
    if len(texts) != len(labels):
        raise ValueError("texts and labels must have the same length")
    digest = hashlib.sha256()
    for text, label in zip(texts, labels):
        encoded = text.encode("utf-8")
        digest.update(len(encoded).to_bytes(8, byteorder="big"))
        digest.update(encoded)
        digest.update(int(label).to_bytes(1, byteorder="big", signed=False))
    return digest.hexdigest()


def _validated_external_rows(frame: pd.DataFrame) -> tuple[list[str], np.ndarray]:
    if not {"text", "label"}.issubset(frame.columns):
        raise SystemExit(f"Expected text and label columns in {DATASET_ID}")
    if frame[["text", "label"]].isna().any().any():
        raise SystemExit("External test data contains missing text or labels")
    texts = frame["text"].tolist()
    if any(not isinstance(text, str) or not text.strip() for text in texts):
        raise SystemExit("External test data must contain non-empty text strings")
    labels = pd.to_numeric(frame["label"], errors="coerce")
    if labels.isna().any() or not labels.isin([0, 1]).all():
        raise SystemExit("External labels must be binary 0=negative and 1=positive")
    labels = labels.to_numpy(dtype=int)
    if len(np.unique(labels)) != 2:
        raise SystemExit("External test partition must contain both sentiment classes")
    return texts, labels


def _write_local_dataset_cache(
    frame: pd.DataFrame,
    revision: str,
    fingerprint: str,
    cache_dir: Path,
) -> dict[str, str]:
    cache_path = cache_dir / revision / "test.csv"
    manifest_path = cache_dir / revision / "manifest.json"
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    csv_bytes = frame[["text", "label"]].to_csv(index=False, lineterminator="\n").encode("utf-8")
    csv_sha256 = hashlib.sha256(csv_bytes).hexdigest()
    csv_tmp = cache_path.with_suffix(".csv.tmp")
    csv_tmp.write_bytes(csv_bytes)
    csv_tmp.replace(cache_path)
    manifest = {
        "schema_version": 1,
        "repository": DATASET_ID,
        "revision": revision,
        "split": "test",
        "label_names": ["neg", "pos"],
        "dataset_fingerprint": fingerprint,
        "n_samples": len(frame),
        "csv_sha256": csv_sha256,
    }
    manifest_tmp = manifest_path.with_suffix(".json.tmp")
    manifest_tmp.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    manifest_tmp.replace(manifest_path)
    try:
        relative_path = cache_path.relative_to(PROJECT_ROOT).as_posix()
    except ValueError:
        relative_path = cache_path.name
    return {
        "path": relative_path,
        "sha256": csv_sha256,
        "source": "downloaded_from_pinned_hub_revision",
    }


def load_external_test(
    revision: str,
    cache_dir: Path = DATASET_CACHE_DIR,
) -> tuple[list[str], np.ndarray, str, dict[str, str]]:
    """Read a hash-verified local split; fetch the pinned revision only on first use."""
    if not re.fullmatch(r"[0-9a-f]{40}", revision):
        raise SystemExit("Rotten Tomatoes revision must be a full 40-character commit SHA")
    cache_path = cache_dir / revision / "test.csv"
    manifest_path = cache_dir / revision / "manifest.json"
    if cache_path.exists() or manifest_path.exists():
        if not cache_path.is_file() or not manifest_path.is_file():
            raise SystemExit(
                f"Incomplete local Rotten Tomatoes cache for revision {revision}; "
                "remove that revision directory and rerun with network access."
            )
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise SystemExit(f"Cannot read local Rotten Tomatoes cache manifest: {exc}") from exc
        expected = {
            "schema_version": 1,
            "repository": DATASET_ID,
            "revision": revision,
            "split": "test",
            "label_names": ["neg", "pos"],
        }
        if any(manifest.get(key) != value for key, value in expected.items()):
            raise SystemExit("Local Rotten Tomatoes cache manifest does not match the pinned source")
        csv_sha256 = hashlib.sha256(cache_path.read_bytes()).hexdigest()
        if manifest.get("csv_sha256") != csv_sha256:
            raise SystemExit("Local Rotten Tomatoes cache checksum mismatch; refresh the cache")
        try:
            frame = pd.read_csv(cache_path)
        except (OSError, pd.errors.ParserError) as exc:
            raise SystemExit(f"Cannot read local Rotten Tomatoes test split: {exc}") from exc
        if manifest.get("n_samples") != len(frame):
            raise SystemExit("Local Rotten Tomatoes cache row count differs from its manifest")
        texts, labels = _validated_external_rows(frame)
        fingerprint = manifest.get("dataset_fingerprint")
        if not isinstance(fingerprint, str) or not fingerprint:
            raise SystemExit("Local Rotten Tomatoes cache is missing its dataset fingerprint")
        return texts, labels, fingerprint, {
            "path": cache_path.relative_to(PROJECT_ROOT).as_posix()
            if cache_path.is_relative_to(PROJECT_ROOT)
            else cache_path.name,
            "sha256": csv_sha256,
            "source": "verified_local_cache",
        }

    try:
        from datasets import load_dataset
    except ImportError as exc:
        raise SystemExit("Install training/data dependencies first with: make install") from exc

    dataset = load_dataset(DATASET_ID, split="test", revision=revision)
    label_names = getattr(dataset.features.get("label"), "names", None)
    if label_names != ["neg", "pos"]:
        raise SystemExit(f"Expected label mapping ['neg', 'pos'], got {label_names}")
    frame = pd.DataFrame(dataset)
    texts, labels = _validated_external_rows(frame)
    fingerprint = str(dataset._fingerprint)
    cache_info = _write_local_dataset_cache(
        frame, revision, fingerprint, Path(cache_dir)
    )
    return texts, labels, fingerprint, cache_info


def assert_no_imdb_overlap(
    texts: list[str], imdb_splits: dict[str, list[str]]
) -> dict[str, int]:
    overlaps = {}
    external_records = [canonical_text(text) for text in texts]
    for split, split_texts in imdb_splits.items():
        imdb_records = {canonical_text(text) for text in split_texts}
        overlaps[split] = sum(text in imdb_records for text in external_records)
    overlaps = {split: count for split, count in overlaps.items() if count}
    if overlaps:
        raise SystemExit(
            f"External test contains exact text overlap(s) with IMDb splits: {overlaps}; "
            "resolve the overlap before reporting transfer performance."
        )
    return {split: 0 for split in imdb_splits}


def assert_unique_external_texts(texts: list[str]) -> int:
    unique_count = len({canonical_text(text) for text in texts})
    duplicate_rows = len(texts) - unique_count
    if duplicate_rows:
        raise SystemExit(
            f"External test contains {duplicate_rows} exact duplicate row(s); "
            "resolve dependence before reporting bootstrap intervals."
        )
    return unique_count


def evaluate_external(
    model_dir: Path,
    output_path: Path,
    dataset_revision: str = DATASET_REVISION,
) -> dict:
    models, tokenizer, training_manifest, baseline_manifest, training_path, baseline_path = (
        load_verified_models(model_dir)
    )
    split_paths = {
        "train": default_train_path(),
        "val": default_val_path(),
        "test": default_test_path(),
    }
    data_manifest_path, data_manifest, imdb_hashes = validate_imdb_provenance(
        split_paths, training_manifest, baseline_manifest
    )
    inference_policy = load_inference_policy(
        training_manifest.get("model_artifact_sha256", ""),
        validation_sha256=imdb_hashes["val"],
        required=True,
    )
    imdb_texts = {
        split: read_split(path)[1] for split, path in split_paths.items()
    }
    texts, labels, dataset_fingerprint, cache_info = load_external_test(dataset_revision)
    overlap_counts = assert_no_imdb_overlap(texts, imdb_texts)
    unique_text_count = assert_unique_external_texts(texts)
    max_input_characters = max_inference_chars()
    inference_texts = prepare_texts_for_inference(texts, max_input_characters)

    max_length = int(training_manifest.get("training", {}).get("max_length", 256))
    probabilities = {}
    results = {}
    curves = {}
    for name, model in models.items():
        if name == "distilbert":
            probs = predict_probs(
                model,
                tokenizer,
                inference_texts,
                max_length=max_length,
                stride=int(inference_policy["window_stride"]),
            )
        else:
            probs = model.predict_proba(inference_texts)[:, 1]
        probabilities[name] = probs
        model_metrics = evaluate_predictions(labels, probs, N_BOOTSTRAP)
        calibration = calibration_curve_points(labels, probs)
        calibration["confidence_intervals"] = {
            "brier_score": model_metrics["confidence_intervals"].get("brier_score"),
            "log_loss": model_metrics["confidence_intervals"].get("log_loss"),
            "ece": model_metrics["confidence_intervals"].get("ece_10_bin"),
        }
        results[name] = {
            "threshold": THRESHOLD,
            "metrics": model_metrics,
        }
        curves[name] = {
            "roc_curve": roc_curve_points(labels, probs),
            "pr_curve": pr_curve_points(labels, probs),
            "calibration_curve": calibration,
        }

    label_counts = {str(label): int(count) for label, count in Counter(labels).items()}
    training_params = training_manifest.get("training", {})
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "evaluation_type": "external_transfer",
        "dataset": {
            "repository": DATASET_ID,
            "revision": dataset_revision,
            "fingerprint": dataset_fingerprint,
            "local_cache_path": cache_info["path"],
            "local_cache_sha256": cache_info["sha256"],
            "local_cache_source": cache_info["source"],
            "split": "test",
            "n_samples": len(labels),
            "n_unique_texts": unique_text_count,
            "max_input_characters": max_input_characters,
            "n_texts_over_api_character_limit": sum(
                len(text) > max_input_characters for text in texts
            ),
            "input_cleanup": "truncate to max_input_characters, then strip leading/trailing whitespace",
            "label_counts": label_counts,
            "unit": "processed movie-review sentence/snippet",
            "note": (
                "This is a secondary transfer evaluation. Its short snippets are not pooled "
                "with the primary IMDb full-review results."
            ),
        },
        "protocol": {
            "threshold": THRESHOLD,
            "threshold_selected_on": None,
            "external_split_used_for_selection": False,
            "external_train_or_validation_used": False,
            "bootstrap_resamples": N_BOOTSTRAP,
            "paired_comparison_bootstrap_resamples": N_COMPARISON_BOOTSTRAP,
            "paired_difference_interval_family_size": 21,
            "bootstrap_seed": BOOTSTRAP_SEED,
            "exact_overlaps_with_imdb_splits": overlap_counts,
            "inference_strategy": inference_policy["strategy"],
            "window_stride": inference_policy["window_stride"],
        },
        "training": training_params,
        "results": results,
        "curves": curves,
        "hypothesis_tests": make_comparison_report(
            labels,
            probabilities,
            N_COMPARISON_BOOTSTRAP,
            split=EXTERNAL_SPLIT,
        ),
        "provenance": {
            "training_manifest": project_relative_path(training_path),
            "baseline_manifest": project_relative_path(baseline_path),
            "imdb_data_manifest": project_relative_path(data_manifest_path),
            "imdb_preprocessing_code_sha256": data_manifest.get(
                "preprocessing_code_sha256"
            ),
            "imdb_dataset_revision": data_manifest.get("source", {}).get("revision"),
            "imdb_train_sha256": imdb_hashes["train"],
            "imdb_validation_sha256": imdb_hashes["val"],
            "external_records_sha256": records_sha256(texts, labels),
            "inference_records_sha256": records_sha256(inference_texts, labels),
            "model_artifact_sha256": training_manifest.get("model_artifact_sha256"),
            "metrics_code_sha256": sha256_file(PROJECT_ROOT / "backend" / "ml_core.py"),
            "shared_metrics_code_sha256": sha256_file(
                PROJECT_ROOT / "backend" / "evaluation.py"
            ),
            "statistical_tests_code_sha256": sha256_file(
                PROJECT_ROOT / "backend" / "statistical_tests.py"
            ),
            "shared_evaluation_code_sha256": sha256_file(
                PROJECT_ROOT / "scripts" / "evaluate_model.py"
            ),
            "baseline_model_sha256": {
                name: baseline_manifest["models"][name]["sha256"]
                for name in baseline_manifest.get("models", {})
            },
            "evaluation_code_sha256": sha256_file(Path(__file__)),
            "inference_policy_sha256": sha256_file(POLICY_PATH),
            "runtime_versions": runtime_versions(
                ("numpy", "pandas", "scikit-learn", "torch", "transformers", "datasets")
            ),
            "raw_external_text_embedded_in_report": False,
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model-dir", type=Path, default=PROJECT_ROOT / "sentiment_model")
    parser.add_argument("--output", type=Path, default=OUTPUT_PATH)
    parser.add_argument("--dataset-revision", default=DATASET_REVISION)
    args = parser.parse_args()

    report = evaluate_external(args.model_dir, args.output, args.dataset_revision)
    output_path = save_evaluation_artifact(report, args.output)
    print(f"Wrote external evaluation to {output_path}")
    print(json.dumps({name: block["metrics"]["f1"] for name, block in report["results"].items()}, indent=2))


if __name__ == "__main__":
    main()
