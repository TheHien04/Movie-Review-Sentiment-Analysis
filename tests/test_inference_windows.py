"""Checks window aggregation and validation-selected inference policy handling."""
from __future__ import annotations

import json
from types import SimpleNamespace

import numpy as np
import pytest
import torch

from backend import inference_policy
from backend.ml_core import (
    max_inference_chars,
    predict_probs,
    prepare_texts_for_inference,
)
from backend.services import remote_inference
from backend.services.inference import predict_with_backend


class FakeTokenizer:
    model_input_names = ["input_ids", "token_type_ids", "attention_mask"]

    def __call__(self, texts, **kwargs):
        assert kwargs["return_overflowing_tokens"] is True
        assert kwargs["stride"] == 2
        return {
            "input_ids": torch.tensor([[1], [3], [2]]),
            "token_type_ids": torch.zeros((3, 1), dtype=torch.long),
            "attention_mask": torch.ones((3, 1), dtype=torch.long),
            "overflow_to_sample_mapping": torch.tensor([0, 0, 1]),
        }


class FakeModel:
    def eval(self):
        return self

    def __call__(self, input_ids, attention_mask):
        positive_logits = input_ids[:, 0].float()
        logits = torch.stack(
            (torch.zeros_like(positive_logits), positive_logits), dim=1
        )
        return SimpleNamespace(logits=logits)

    forward = __call__


def test_predict_probs_means_overlapping_window_probabilities():
    probabilities = predict_probs(
        FakeModel(),
        FakeTokenizer(),
        ["long review", "short review"],
        max_length=4,
        stride=2,
        window_batch_size=2,
    )

    expected = np.asarray(
        [
            (
                torch.sigmoid(torch.tensor(1.0)).item()
                + torch.sigmoid(torch.tensor(3.0)).item()
            )
            / 2,
            torch.sigmoid(torch.tensor(2.0)).item(),
        ]
    )
    np.testing.assert_allclose(probabilities, expected)


def test_predict_probs_accepts_empty_input_and_rejects_invalid_stride():
    assert predict_probs(FakeModel(), FakeTokenizer(), []).size == 0
    with pytest.raises(ValueError, match="max_length"):
        predict_probs(FakeModel(), FakeTokenizer(), ["review"], max_length=4, stride=4)


def test_prepare_texts_for_inference_matches_api_character_cap_and_trim():
    assert prepare_texts_for_inference([" 12345 ", "  short  "], max_chars=8) == [
        "12345",
        "short",
    ]
    assert prepare_texts_for_inference([" 12345 "], max_chars=4) == ["123"]


def test_prepare_texts_for_inference_validates_limit_and_input_types():
    with pytest.raises(ValueError, match="max_chars"):
        prepare_texts_for_inference(["review"], max_chars=0)
    with pytest.raises(TypeError, match="strings"):
        prepare_texts_for_inference([None])


def test_max_inference_chars_is_independent_of_token_sequence_length(monkeypatch):
    monkeypatch.setenv("MAX_SEQUENCE_LENGTH", "256")
    monkeypatch.setenv("MAX_TEXT_LENGTH", "10000")
    assert max_inference_chars() == 10_000

    monkeypatch.setenv("MAX_TEXT_LENGTH", "8000")
    assert max_inference_chars() == 8000


def test_remote_inference_receives_the_shared_preprocessed_input(monkeypatch):
    captured = {}

    def fake_remote_predict(texts):
        captured["texts"] = texts
        return np.asarray([1]), np.asarray([0.8]), np.asarray([0.2])

    monkeypatch.setenv("MAX_TEXT_LENGTH", "4")
    monkeypatch.setattr(remote_inference, "try_remote_predict", fake_remote_predict)
    predict_with_backend(None, None, " 12345 ")
    assert captured["texts"] == ["123"]


def test_fastapi_prediction_request_uses_the_shared_text_cap():
    pytest.importorskip("fastapi")
    pytest.importorskip("pydantic", minversion="2")
    from backend.fastapi_app import MAX_TEXT_CHARS, PredictRequest

    raw_text = "  review " + ("x" * (MAX_TEXT_CHARS + 10))
    assert PredictRequest(text=raw_text).text == raw_text[:MAX_TEXT_CHARS].strip()


def test_load_inference_policy_is_bound_to_model_and_validation(monkeypatch, tmp_path):
    policy_path = tmp_path / "inference_policy.json"
    monkeypatch.setattr(inference_policy, "POLICY_PATH", policy_path)
    policy = {
        "schema_version": 2,
        "strategy": "mean_overlapping_windows",
        "window_stride": 128,
        "max_length": 256,
        "max_input_characters": max_inference_chars(),
        "input_preprocessing": inference_policy.INPUT_PREPROCESSING,
        "model_artifact_sha256": "model-hash",
        "validation_split_sha256": "validation-hash",
    }
    policy_path.write_text(json.dumps(policy), encoding="utf-8")

    loaded = inference_policy.load_inference_policy(
        "model-hash", validation_sha256="validation-hash", required=True
    )
    assert loaded["window_stride"] == 128
    with pytest.raises(SystemExit, match="different model"):
        inference_policy.load_inference_policy("different-model", required=True)
    with pytest.raises(SystemExit, match="different validation"):
        inference_policy.load_inference_policy(
            "model-hash", validation_sha256="different-validation", required=True
        )


def test_stale_preprocessing_policy_fails_closed_for_evaluation(monkeypatch, tmp_path):
    policy_path = tmp_path / "inference_policy.json"
    monkeypatch.setattr(inference_policy, "POLICY_PATH", policy_path)
    policy_path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "strategy": "mean_overlapping_windows",
                "window_stride": 128,
                "max_length": 256,
                "model_artifact_sha256": "model-hash",
            }
        ),
        encoding="utf-8",
    )

    with pytest.raises(SystemExit, match="text preprocessing contract"):
        inference_policy.load_inference_policy("model-hash", required=True)
    fallback = inference_policy.load_inference_policy("model-hash", required=False)
    assert fallback["window_stride"] == 0
    assert fallback["source"] == "default_stale_preprocessing_policy"
