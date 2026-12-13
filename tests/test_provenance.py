"""Tests for reproducible artifact metadata helpers."""
import json
from pathlib import Path

import pytest

from backend.provenance import (
    runtime_versions,
    sha256_directory,
    sha256_file,
    validate_data_manifest,
)
from backend.ml_core import has_trained_weights, save_evaluation_artifact


def test_directory_hash_ignores_manifest_and_transient_training_files(tmp_path: Path):
    (tmp_path / "model.safetensors").write_bytes(b"model-v1")
    (tmp_path / "training_manifest.json").write_text("old", encoding="utf-8")
    (tmp_path / "checkpoints").mkdir()
    (tmp_path / "checkpoints" / "checkpoint.bin").write_bytes(b"transient")

    digest = sha256_directory(tmp_path, exclude_files=("training_manifest.json",))
    (tmp_path / "training_manifest.json").write_text("new", encoding="utf-8")
    (tmp_path / "checkpoints" / "checkpoint.bin").write_bytes(b"changed")

    assert sha256_directory(tmp_path, exclude_files=("training_manifest.json",)) == digest
    (tmp_path / "model.safetensors").write_bytes(b"model-v2")
    assert sha256_directory(tmp_path, exclude_files=("training_manifest.json",)) != digest


def test_model_presence_check_matches_transformers_supported_checkpoint_names(tmp_path: Path):
    (tmp_path / "model.pt").write_bytes(b"unrecognized by from_pretrained")
    assert has_trained_weights(tmp_path) is False

    (tmp_path / "model.safetensors").write_bytes(b"checkpoint")
    assert has_trained_weights(tmp_path) is True


def test_sha256_file_and_runtime_versions(tmp_path: Path):
    artifact = tmp_path / "artifact.txt"
    artifact.write_text("content", encoding="utf-8")

    assert len(sha256_file(artifact)) == 64
    assert runtime_versions(("numpy",))["python"]


def test_data_manifest_requires_pinned_source_code_and_split_hashes(tmp_path: Path):
    train_path = tmp_path / "train.csv"
    train_path.write_text("text,label\nexample,1\n", encoding="utf-8")
    preprocessing_code = tmp_path / "preprocess.py"
    preprocessing_code.write_text("print('preprocess')\n", encoding="utf-8")
    manifest_path = tmp_path / "data_manifest.json"
    manifest = {
        "source": {"repository": "dataset/id", "revision": "a" * 40},
        "preprocessing_code_sha256": sha256_file(preprocessing_code),
        "splits": {"train": {"sha256": sha256_file(train_path)}},
    }
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    path, loaded, hashes = validate_data_manifest(
        {"train": train_path},
        source_repository="dataset/id",
        source_revision="a" * 40,
        preprocessing_code_path=preprocessing_code,
    )

    assert path == manifest_path
    assert loaded == manifest
    assert hashes == {"train": sha256_file(train_path)}

    with pytest.raises(SystemExit, match="pinned dataset revision"):
        validate_data_manifest(
            {"train": train_path},
            source_repository="dataset/id",
            source_revision="b" * 40,
            preprocessing_code_path=preprocessing_code,
        )


def test_evaluation_artifact_supports_an_isolated_output_path(tmp_path: Path):
    destination = tmp_path / "smoke" / "evaluation.json"

    written = save_evaluation_artifact({"metric": float("nan")}, destination)

    assert written == destination
    assert json.loads(destination.read_text(encoding="utf-8")) == {"metric": None}
