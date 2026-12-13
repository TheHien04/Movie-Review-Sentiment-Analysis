"""Fail release checks when evaluation artifacts use stale inference inputs or code."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[1]
RESULTS_DIR = PROJECT_ROOT / "artifacts" / "results"
INPUT_CLEANUP = "truncate to max_input_characters, then strip leading/trailing whitespace"


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as file:
        for chunk in iter(lambda: file.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_json(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise SystemExit(f"Cannot read release artifact {path}: {exc}") from exc


def read_report(name: str) -> dict:
    return read_json(RESULTS_DIR / name)


def sha256_directory(directory: Path, *, exclude_files: tuple[str, ...] = ()) -> str:
    """Match backend.provenance.sha256_directory without importing ML packages."""
    if not directory.is_dir():
        raise SystemExit(f"Missing artifact directory {directory}")
    digest = hashlib.sha256()
    excluded = set(exclude_files)
    files = sorted(
        path
        for path in directory.rglob("*")
        if path.is_file()
        and path.name not in excluded
        and not any(
            part in {"checkpoints", "logs"}
            for part in path.relative_to(directory).parts[:-1]
        )
    )
    if not files:
        raise SystemExit(f"No files found to hash under {directory}")
    for path in files:
        digest.update(path.relative_to(directory).as_posix().encode("utf-8"))
        digest.update(b"\0")
        digest.update(sha256_file(path).encode("ascii"))
        digest.update(b"\n")
    return digest.hexdigest()


def require(condition: bool, message: str) -> None:
    if not condition:
        raise SystemExit(message)


def validate_policy_report(policy_report: dict, policy: dict) -> None:
    require(
        policy_report.get("selected_policy") == policy,
        "Inference strategy report and policy file differ; run: make select-inference",
    )


def validate_evaluation_policy(report_name: str, provenance: dict, policy_hash: str) -> None:
    require(
        provenance.get("inference_policy_sha256") == policy_hash,
        f"{report_name} was generated with a different inference policy; rerun its evaluation",
    )


def validate_evaluation_identity(
    report_name: str,
    provenance: dict,
    *,
    model_hash: str,
    baseline_hashes: dict,
    split_hashes: dict,
) -> None:
    require(
        provenance.get("model_artifact_sha256") == model_hash,
        f"{report_name} belongs to a different model; rerun its evaluation",
    )
    require(
        provenance.get("baseline_model_sha256") == baseline_hashes,
        f"{report_name} belongs to different baselines; rerun its evaluation",
    )
    if report_name == "evaluation.json":
        recorded_splits = provenance.get("data_sha256", {})
        expected_splits = split_hashes
    elif report_name == "external_evaluation_rotten_tomatoes.json":
        recorded_splits = {
            "train": provenance.get("imdb_train_sha256"),
            "val": provenance.get("imdb_validation_sha256"),
        }
        expected_splits = {"train": split_hashes["train"], "val": split_hashes["val"]}
    else:
        recorded_splits = provenance.get("imdb_split_sha256", {})
        expected_splits = split_hashes
    require(
        all(recorded_splits.get(name) == value for name, value in expected_splits.items()),
        f"{report_name} belongs to different data splits; rerun its evaluation",
    )


def validate_report_input_contract(report: dict, location: str, max_chars: int) -> None:
    section = report
    if location:
        for key in location.split("."):
            section = section.get(key, {})
    require(
        section.get("max_input_characters") == max_chars,
        f"Stale {location} character limit; regenerate inference policy and evaluation reports.",
    )
    require(
        section.get("input_cleanup") == INPUT_CLEANUP,
        f"Stale {location} preprocessing contract; regenerate inference policy and evaluation reports.",
    )
    if location == "protocol":
        counts = [
            report.get("splits", {}).get(split, {}).get(
                "n_texts_over_api_character_limit"
            )
            for split in ("val", "test")
        ]
    else:
        counts = [section.get("n_texts_over_api_character_limit")]
    require(
        all(isinstance(count, int) and count >= 0 for count in counts),
        f"{location or 'Inference policy'} is missing input-cap audit counts; regenerate reports.",
    )


def check_release_artifacts() -> None:
    load_dotenv(PROJECT_ROOT / ".env", override=False)
    try:
        max_chars = int(os.getenv("MAX_TEXT_LENGTH", "10000"))
    except ValueError as exc:
        raise SystemExit("MAX_TEXT_LENGTH must be a positive integer") from exc
    require(max_chars > 0, "MAX_TEXT_LENGTH must be a positive integer")

    training_manifest = read_json(PROJECT_ROOT / "sentiment_model" / "training_manifest.json")
    baseline_manifest = read_json(RESULTS_DIR / "baselines" / "manifest.json")
    data_manifest = read_json(PROJECT_ROOT / "data" / "raw" / "data_manifest.json")
    split_hashes = {}
    for split_name in ("train", "val", "test"):
        split_path = PROJECT_ROOT / "data" / "raw" / f"{split_name}.csv"
        require(split_path.is_file(), f"Missing {split_path}; run: make preprocess")
        split_hash = sha256_file(split_path)
        require(
            data_manifest.get("splits", {}).get(split_name, {}).get("sha256") == split_hash,
            f"{split_name} data differ from the data manifest; run: make preprocess",
        )
        split_hashes[split_name] = split_hash

    require(
        training_manifest.get("data_sha256", {}).get("train") == split_hashes["train"]
        and training_manifest.get("data_sha256", {}).get("val") == split_hashes["val"],
        "Training manifest belongs to different train/validation data; retrain the model",
    )
    require(
        training_manifest.get("training_code_sha256")
        == sha256_file(PROJECT_ROOT / "scripts" / "model_training.py"),
        "Training code differs from its manifest; retrain the model",
    )
    require(
        data_manifest.get("preprocessing_code_sha256")
        == sha256_file(PROJECT_ROOT / "scripts" / "data_preprocessing.py"),
        "Preprocessing code differs from its data manifest; run: make preprocess",
    )
    require(
        baseline_manifest.get("training_code_sha256")
        == sha256_file(PROJECT_ROOT / "scripts" / "baseline_tfidf.py"),
        "Baseline training code differs from its manifest; run: make baseline",
    )
    require(
        baseline_manifest.get("training_sha256") == split_hashes["train"],
        "Baseline models were fitted on different training data; run: make baseline",
    )

    model_hash = sha256_directory(
        PROJECT_ROOT / "sentiment_model", exclude_files=("training_manifest.json",)
    )
    require(
        training_manifest.get("model_artifact_sha256") == model_hash,
        "Model files differ from the training manifest; retrain the model",
    )
    baseline_hashes = {}
    for name, model_info in baseline_manifest.get("models", {}).items():
        model_path = PROJECT_ROOT / model_info.get("path", "")
        require(model_path.is_file(), f"Missing baseline model {model_path}; run: make baseline")
        model_hash_actual = sha256_file(model_path)
        require(
            model_info.get("sha256") == model_hash_actual,
            f"Baseline model {name} differs from its manifest; run: make baseline",
        )
        baseline_hashes[name] = model_hash_actual
    require(
        set(baseline_hashes) == {"tfidf_logistic", "tfidf_naive_bayes", "tfidf_svm"},
        "Baseline manifest is incomplete; run: make baseline",
    )

    policy = read_report("inference_policy.json")
    require(
        policy.get("schema_version") == 2
        and policy.get("max_input_characters") == max_chars
        and policy.get("input_preprocessing") == "truncate_then_strip"
        and policy.get("model_artifact_sha256") == model_hash
        and policy.get("validation_split_sha256") == split_hashes["val"],
        "Inference policy is stale; run: make select-inference",
    )
    policy_hash = sha256_file(RESULTS_DIR / "inference_policy.json")

    policy_report = read_report("inference_strategy_validation.json")
    validate_report_input_contract(policy_report, "", max_chars)
    validate_policy_report(policy_report, policy)
    policy_provenance = policy_report.get("provenance", {})
    require(
        policy_provenance.get("model_artifact_sha256") == model_hash
        and policy_provenance.get("validation_split_sha256") == split_hashes["val"],
        "Inference strategy report belongs to another model or validation split; rerun selection",
    )
    require(
        policy_report.get("provenance", {}).get("selection_code_sha256")
        == sha256_file(PROJECT_ROOT / "scripts" / "select_inference_policy.py"),
        "Inference strategy report was generated by stale code; run: make select-inference",
    )

    reports = (
        ("evaluation.json", "protocol", "evaluate_model.py"),
        (
            "external_evaluation_rotten_tomatoes.json",
            "dataset",
            "evaluate_external.py",
        ),
        (
            "external_evaluation_cornell_full_reviews.json",
            "dataset",
            "evaluate_cornell_full_reviews.py",
        ),
    )
    metrics_hash = sha256_file(PROJECT_ROOT / "backend" / "ml_core.py")
    shared_metrics_hash = sha256_file(PROJECT_ROOT / "backend" / "evaluation.py")
    statistical_tests_hash = sha256_file(
        PROJECT_ROOT / "backend" / "statistical_tests.py"
    )
    for name, location, evaluator_name in reports:
        report = read_report(name)
        validate_report_input_contract(report, location, max_chars)
        provenance = report.get("provenance", {})
        validate_evaluation_identity(
            name,
            provenance,
            model_hash=model_hash,
            baseline_hashes=baseline_hashes,
            split_hashes=split_hashes,
        )
        require(
            provenance.get("metrics_code_sha256") == metrics_hash,
            f"{name} was generated by stale metrics code; regenerate its evaluation report",
        )
        require(
            provenance.get("shared_metrics_code_sha256") == shared_metrics_hash,
            f"{name} was generated by stale shared evaluation code; regenerate its evaluation report",
        )
        require(
            provenance.get("statistical_tests_code_sha256") == statistical_tests_hash,
            f"{name} was generated by stale statistical test code; regenerate its evaluation report",
        )
        require(
            provenance.get("evaluation_code_sha256")
            == sha256_file(PROJECT_ROOT / "scripts" / evaluator_name),
            f"{name} was generated by stale evaluation code; regenerate its evaluation report",
        )
        validate_evaluation_policy(name, provenance, policy_hash)

    print("Release artifacts match the current inference input contract and metrics code.")


if __name__ == "__main__":
    check_release_artifacts()
