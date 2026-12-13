"""Release artifact checks reject reports from the old input contract."""
from __future__ import annotations

import pytest

from scripts.check_release_artifacts import (
    validate_evaluation_policy,
    validate_evaluation_identity,
    validate_policy_report,
    validate_report_input_contract,
)


INPUT_CLEANUP = "truncate to max_input_characters, then strip leading/trailing whitespace"


def test_release_check_accepts_current_policy_report_contract():
    report = {
        "max_input_characters": 10_000,
        "input_cleanup": INPUT_CLEANUP,
        "n_texts_over_api_character_limit": 0,
    }

    validate_report_input_contract(report, "", 10_000)


def test_release_check_rejects_stale_primary_report_contract():
    report = {
        "protocol": {"max_input_characters": 10_000, "input_cleanup": "old"},
        "splits": {
            "val": {"n_texts_over_api_character_limit": 0},
            "test": {"n_texts_over_api_character_limit": 1},
        },
    }

    with pytest.raises(SystemExit, match="preprocessing contract"):
        validate_report_input_contract(report, "protocol", 10_000)


def test_release_check_rejects_evaluation_from_an_old_policy():
    policy = {"window_stride": 128}
    policy_report = {"selected_policy": policy.copy()}
    validate_policy_report(policy_report, policy)

    with pytest.raises(SystemExit, match="different inference policy"):
        validate_evaluation_policy(
            "evaluation.json",
            {"inference_policy_sha256": "old-policy-hash"},
            "current-policy-hash",
        )


def test_release_check_rejects_report_from_an_old_model_or_split():
    provenance = {
        "model_artifact_sha256": "current-model",
        "baseline_model_sha256": {"tfidf_logistic": "baseline"},
        "data_sha256": {"train": "train", "val": "val", "test": "test"},
    }
    validate_evaluation_identity(
        "evaluation.json",
        provenance,
        model_hash="current-model",
        baseline_hashes={"tfidf_logistic": "baseline"},
        split_hashes={"train": "train", "val": "val", "test": "test"},
    )

    with pytest.raises(SystemExit, match="different model"):
        validate_evaluation_identity(
            "evaluation.json",
            provenance,
            model_hash="new-model",
            baseline_hashes={"tfidf_logistic": "baseline"},
            split_hashes={"train": "train", "val": "val", "test": "test"},
        )
