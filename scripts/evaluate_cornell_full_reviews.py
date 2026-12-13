"""Evaluate frozen IMDb models on Cornell's full-document polarity v2.0 corpus."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import tarfile
import tempfile
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from urllib.request import Request, urlopen

import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from backend.ml_core import (  # noqa: E402
    ARTIFACTS_DIR,
    calibration_curve_points,
    default_test_path,
    default_train_path,
    default_val_path,
    max_inference_chars,
    prepare_texts_for_inference,
    predict_probs,
    pr_curve_points,
    roc_curve_points,
    save_evaluation_artifact,
)
from backend.inference_policy import POLICY_PATH, load_inference_policy  # noqa: E402
from backend.provenance import runtime_versions, sha256_file  # noqa: E402
from scripts.evaluate_external import (  # noqa: E402
    assert_no_imdb_overlap,
    assert_unique_external_texts,
    records_sha256,
)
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

SOURCE_URL = "https://www.cs.cornell.edu/people/pabo/movie-review-data/review_polarity.tar.gz"
SOURCE_VERSION = "Cornell polarity dataset v2.0 (June 2004)"
SOURCE_SHA256 = "fc0dccc2671af5db3c5d8f81f77a1ebfec953ecdd422334062df61ede36b2179"
DEFAULT_ARCHIVE = PROJECT_ROOT / "data" / "external" / "review_polarity_v2.tar.gz"
OUTPUT_PATH = ARTIFACTS_DIR / "external_evaluation_cornell_full_reviews.json"
EXTERNAL_SPLIT = "external_cornell_full_reviews"
MAX_ARCHIVE_BYTES = 10 * 1024 * 1024
MAX_REVIEW_BYTES = 2 * 1024 * 1024


def sha256_path(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as file:
        for chunk in iter(lambda: file.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def ensure_archive(path: Path) -> str:
    """Download the pinned official archive when absent and verify its checksum."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.is_file():
        temp_path: Path | None = None
        try:
            request = Request(SOURCE_URL, headers={"User-Agent": "CineSentiment-coursework/1.0"})
            with urlopen(request, timeout=30) as response:
                final_url = response.geturl()
                if not final_url.startswith("https://"):
                    raise SystemExit("Cornell archive download redirected to a non-HTTPS URL")
                with tempfile.NamedTemporaryFile(
                    prefix=".review-polarity-", suffix=".tmp", dir=path.parent, delete=False
                ) as temp_file:
                    temp_path = Path(temp_file.name)
                    total_bytes = 0
                    while chunk := response.read(1024 * 1024):
                        total_bytes += len(chunk)
                        if total_bytes > MAX_ARCHIVE_BYTES:
                            raise SystemExit("Cornell archive exceeded the 10 MiB safety limit")
                        temp_file.write(chunk)
            actual_sha = sha256_path(temp_path)
            if actual_sha != SOURCE_SHA256:
                raise SystemExit(
                    "Cornell archive SHA-256 mismatch; expected the pinned v2.0 source "
                    f"{SOURCE_SHA256}, received {actual_sha}"
                )
            os.replace(temp_path, path)
            temp_path = None
        except OSError as exc:
            raise SystemExit(
                f"Could not download the pinned Cornell archive from {SOURCE_URL}: {exc}"
            ) from exc
        finally:
            if temp_path is not None:
                temp_path.unlink(missing_ok=True)

    actual_sha = sha256_path(path)
    if actual_sha != SOURCE_SHA256:
        raise SystemExit(
            f"Archive {path} has SHA-256 {actual_sha}; expected pinned v2.0 {SOURCE_SHA256}"
        )
    return actual_sha


def read_cornell_archive(archive_path: Path) -> tuple[list[str], np.ndarray, list[str]]:
    """Read labeled full reviews without extracting untrusted archive paths."""
    records: list[tuple[str, str, int]] = []
    try:
        with tarfile.open(archive_path, mode="r:gz") as archive:
            for member in archive:
                member_path = PurePosixPath(member.name)
                parts = member_path.parts
                if len(parts) != 3 or parts[0] != "txt_sentoken":
                    continue
                if parts[1] not in {"neg", "pos"} or member_path.suffix != ".txt":
                    continue
                if not member.isfile() or member.size > MAX_REVIEW_BYTES:
                    raise ValueError(f"Unsafe review entry in Cornell archive: {member.name}")
                file_obj = archive.extractfile(member)
                if file_obj is None:
                    raise ValueError(f"Could not read Cornell review: {member.name}")
                raw_text = file_obj.read(MAX_REVIEW_BYTES + 1)
                if len(raw_text) > MAX_REVIEW_BYTES:
                    raise ValueError(f"Cornell review exceeded the safety limit: {member.name}")
                # README v2.0 stores processed, lower-cased reviews one sentence per line.
                text = " ".join(line.strip() for line in raw_text.decode("latin-1").splitlines() if line.strip())
                if not text:
                    raise ValueError(f"Empty Cornell review: {member.name}")
                records.append((member.name, text, int(parts[1] == "pos")))
    except (tarfile.TarError, OSError) as exc:
        raise SystemExit(f"Could not read Cornell polarity archive {archive_path}: {exc}") from exc

    records.sort(key=lambda row: (row[2], row[0]))
    if not records:
        raise SystemExit("No pos/neg review documents found in Cornell polarity archive")
    if len({name for name, _, _ in records}) != len(records):
        raise SystemExit("Cornell archive contains duplicate review paths")
    texts = [text for _, text, _ in records]
    labels = np.asarray([label for _, _, label in records], dtype=int)
    filenames = [name for name, _, _ in records]
    return texts, labels, filenames


def length_summary(texts: list[str]) -> dict[str, int]:
    lengths = np.asarray([len(text.split()) for text in texts], dtype=int)
    return {
        "minimum_words": int(lengths.min()),
        "median_words": int(np.percentile(lengths, 50, method="nearest")),
        "p90_words": int(np.percentile(lengths, 90, method="nearest")),
        "maximum_words": int(lengths.max()),
    }


def evaluate_cornell_full_reviews(
    model_dir: Path,
    output_path: Path,
    archive_path: Path,
) -> dict:
    archive_sha = ensure_archive(archive_path)
    texts, labels, _filenames = read_cornell_archive(archive_path)
    inference_texts = prepare_texts_for_inference(texts)
    api_char_limit = max_inference_chars()
    n_texts_over_api_character_limit = sum(len(text) > api_char_limit for text in texts)
    counts = Counter(int(label) for label in labels)
    if counts != Counter({0: 1000, 1: 1000}):
        raise SystemExit(f"Expected 1,000 reviews per label in Cornell v2.0; received {dict(counts)}")
    unique_count = assert_unique_external_texts(texts)
    if unique_count != len(texts):
        raise SystemExit("Cornell full-review archive contains duplicate normalized texts")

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
    imdb_texts = {split: read_split(path)[1] for split, path in split_paths.items()}
    overlap_counts = assert_no_imdb_overlap(texts, imdb_texts)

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

    training_params = training_manifest.get("training", {})
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "evaluation_type": "external_full_review_transfer",
        "dataset": {
            "name": SOURCE_VERSION,
            "source_url": SOURCE_URL,
            "source_sha256": archive_sha,
            "publication": "Pang and Lee, ACL 2004, A Sentimental Education",
            "n_samples": len(labels),
            "n_unique_texts": unique_count,
            "max_input_characters": api_char_limit,
            "n_texts_over_api_character_limit": n_texts_over_api_character_limit,
            "evaluation_applies_api_character_limit": True,
            "input_cleanup": "truncate to max_input_characters, then strip leading/trailing whitespace",
            "label_counts": {str(label): int(count) for label, count in counts.items()},
            "unit": "processed full-document movie review",
            "word_count": length_summary(texts),
            "label_method": (
                "The source README describes polarity labels assigned by an automatic rating "
                "extraction/classification system, not independent manual sentiment annotation."
            ),
            "note": (
                "This archival corpus is a secondary full-review transfer check, separate from "
                "the IMDb benchmark and the Cornell sentence/snippet test. The source README "
                "warns that rating expressions other than the one used to assign a label may "
                "remain in a review. A truncation-only result was inspected before selecting "
                "the current window strategy on IMDb validation, so this updated report is a "
                "follow-up analysis rather than a blind confirmation."
            ),
        },
        "protocol": {
            "threshold": THRESHOLD,
            "threshold_selected_on": None,
            "external_data_used_for_selection": False,
            "external_data_used_for_training": False,
            "transformer_max_length": max_length,
            "inference_strategy": inference_policy["strategy"],
            "transformer_window_stride": inference_policy["window_stride"],
            "transformer_aggregates_window_probabilities": "unweighted mean",
            "bootstrap_resamples": N_BOOTSTRAP,
            "paired_comparison_bootstrap_resamples": N_COMPARISON_BOOTSTRAP,
            "paired_difference_interval_family_size": 21,
            "bootstrap_seed": BOOTSTRAP_SEED,
            "exact_overlaps_with_imdb_splits": overlap_counts,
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
            "imdb_preprocessing_code_sha256": data_manifest.get("preprocessing_code_sha256"),
            "imdb_dataset_revision": data_manifest.get("source", {}).get("revision"),
            "imdb_split_sha256": imdb_hashes,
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
                ("numpy", "pandas", "scikit-learn", "torch", "transformers")
            ),
            "raw_external_text_saved": False,
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model-dir", type=Path, default=PROJECT_ROOT / "sentiment_model")
    parser.add_argument("--archive", type=Path, default=DEFAULT_ARCHIVE)
    parser.add_argument("--output", type=Path, default=OUTPUT_PATH)
    args = parser.parse_args()

    report = evaluate_cornell_full_reviews(args.model_dir, args.output, args.archive)
    output_path = save_evaluation_artifact(report, args.output)
    print(f"Wrote full-review external evaluation to {output_path}")
    print(
        json.dumps(
            {
                name: block["metrics"]["f1"]
                for name, block in report["results"].items()
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
