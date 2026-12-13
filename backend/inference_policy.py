"""Load the validation-selected inference policy for the current model artifact."""
from __future__ import annotations

import json
from pathlib import Path

from backend.ml_core import max_inference_chars

PROJECT_ROOT = Path(__file__).resolve().parents[1]
POLICY_PATH = PROJECT_ROOT / "artifacts" / "results" / "inference_policy.json"
INPUT_PREPROCESSING = "truncate_then_strip"


def _default_policy(*, source: str, max_length: int = 256) -> dict:
    return {
        "strategy": "single_window_truncation",
        "window_stride": 0,
        "max_length": max_length,
        "source": source,
    }


def load_inference_policy(
    model_artifact_sha256: str,
    *,
    validation_sha256: str | None = None,
    required: bool = False,
) -> dict:
    """Return a policy only when it belongs to the expected model and validation split."""
    if not POLICY_PATH.is_file():
        if required:
            raise SystemExit(
                "Missing validation-selected inference policy. Run: make select-inference"
            )
        return _default_policy(source="default_no_validation_policy")

    try:
        policy = json.loads(POLICY_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise SystemExit(f"Could not read inference policy {POLICY_PATH}: {exc}") from exc

    if policy.get("model_artifact_sha256") != model_artifact_sha256:
        raise SystemExit(
            "Inference policy belongs to a different model artifact; rerun: make select-inference"
        )
    if validation_sha256 and policy.get("validation_split_sha256") != validation_sha256:
        raise SystemExit(
            "Inference policy was selected on different validation data; rerun: make select-inference"
        )

    try:
        policy_max_chars = int(policy["max_input_characters"])
    except (KeyError, TypeError, ValueError):
        policy_max_chars = None
    preprocessing_is_current = (
        policy.get("schema_version") == 2
        and policy_max_chars == max_inference_chars()
        and policy.get("input_preprocessing") == INPUT_PREPROCESSING
    )
    if not preprocessing_is_current:
        message = (
            "Inference policy was selected with a different or unspecified text preprocessing "
            "contract; rerun: make select-inference"
        )
        if required:
            raise SystemExit(message)
        try:
            policy_max_length = int(policy.get("max_length", 256))
        except (TypeError, ValueError):
            policy_max_length = 256
        return _default_policy(
            source="default_stale_preprocessing_policy",
            max_length=policy_max_length,
        )

    try:
        stride = int(policy["window_stride"])
        max_length = int(policy["max_length"])
    except (KeyError, TypeError, ValueError) as exc:
        raise SystemExit("Inference policy is missing valid window settings") from exc
    if max_length <= 0 or stride < 0 or stride >= max_length:
        raise SystemExit("Inference policy has invalid max_length/window_stride values")
    expected_strategy = "mean_overlapping_windows" if stride else "single_window_truncation"
    if policy.get("strategy") != expected_strategy:
        raise SystemExit("Inference policy strategy does not match its window_stride")
    return policy
