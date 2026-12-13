"""Tests for external transfer evaluation data guards."""
import sys
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from scripts.data_preprocessing import (
    IMDB_DATASET_REVISION,
    assert_disjoint_splits,
    deduplicate_reviews,
)
from scripts.evaluate_external import (
    DATASET_REVISION,
    assert_no_imdb_overlap,
    assert_unique_external_texts,
    canonical_text,
    load_external_test,
    records_sha256,
)
from scripts.model_training import BASE_MODEL_REVISION


def test_upstream_dataset_and_model_revisions_are_immutable_by_default():
    assert len(DATASET_REVISION) == 40
    assert len(IMDB_DATASET_REVISION) == 40
    assert len(BASE_MODEL_REVISION) == 40


def test_preprocessing_deduplicates_case_and_whitespace_before_split():
    source = pd.DataFrame(
        {
            "text": [" Great\nmovie ", "great movie", "Another review"],
            "label": [1, 1, 0],
        }
    )

    deduplicated, dropped = deduplicate_reviews(source)

    assert dropped == 1
    assert deduplicated["text"].tolist() == [" Great\nmovie ", "Another review"]
    assert_disjoint_splits({"train": deduplicated.iloc[:1], "test": deduplicated.iloc[1:]})


def test_preprocessing_rejects_duplicate_reviews_with_conflicting_labels():
    source = pd.DataFrame({"text": ["same review", " SAME   REVIEW "], "label": [0, 1]})

    with pytest.raises(ValueError, match="conflicting labels"):
        deduplicate_reviews(source)


def test_preprocessing_split_guard_detects_cross_split_duplicate_text():
    splits = {
        "train": pd.DataFrame({"text": ["same review"], "label": [1]}),
        "test": pd.DataFrame({"text": [" SAME  REVIEW "], "label": [1]}),
    }

    with pytest.raises(ValueError, match="shared across generated splits"):
        assert_disjoint_splits(splits)


def test_canonical_text_normalizes_case_and_whitespace():
    assert canonical_text("  Great\nMOVIE ") == "great movie"


def test_external_test_must_not_overlap_any_imdb_split():
    with pytest.raises(SystemExit, match="exact text overlap"):
        assert_no_imdb_overlap(
            ["great movie"], {"train": [], "val": ["Great   Movie"], "test": []}
        )

    assert assert_no_imdb_overlap(
        ["different review"], {"train": ["training review"], "val": [], "test": []}
    ) == {"train": 0, "val": 0, "test": 0}


def test_external_test_requires_independent_text_rows():
    assert assert_unique_external_texts(["review one", "review two"]) == 2
    with pytest.raises(SystemExit, match="duplicate row"):
        assert_unique_external_texts(["Same review", "same   review"])


def test_records_hash_is_deterministic_and_label_sensitive():
    texts = ["bad", "good"]
    labels = np.array([0, 1])
    digest = records_sha256(texts, labels)

    assert len(digest) == 64
    assert records_sha256(texts, labels) == digest
    assert records_sha256(texts, np.array([1, 0])) != digest
    with pytest.raises(ValueError, match="same length"):
        records_sha256(texts, np.array([0]))


def test_loader_requests_only_pinned_test_partition(monkeypatch, tmp_path):
    class FakeDataset(list):
        column_names = ["text", "label"]
        features = {"label": SimpleNamespace(names=["neg", "pos"])}
        _fingerprint = "fixture-fingerprint"

    dataset = FakeDataset(
        [
            {"text": "negative example", "label": 0},
            {"text": "positive example", "label": 1},
        ]
    )
    calls = []

    def fake_load_dataset(dataset_id, *, split, revision):
        calls.append((dataset_id, split, revision))
        return dataset

    monkeypatch.setitem(sys.modules, "datasets", SimpleNamespace(load_dataset=fake_load_dataset))

    revision = "f" * 40
    texts, labels, fingerprint, cache_info = load_external_test(revision, tmp_path)

    assert calls == [
        ("cornell-movie-review-data/rotten_tomatoes", "test", revision)
    ]
    assert texts == ["negative example", "positive example"]
    assert labels.tolist() == [0, 1]
    assert fingerprint == "fixture-fingerprint"
    assert cache_info["source"] == "downloaded_from_pinned_hub_revision"

    def fail_if_downloaded(*_args, **_kwargs):
        raise AssertionError("The verified local cache should prevent a Hub request")

    monkeypatch.setitem(
        sys.modules, "datasets", SimpleNamespace(load_dataset=fail_if_downloaded)
    )
    cached_texts, cached_labels, cached_fingerprint, cached_info = load_external_test(
        revision, tmp_path
    )

    assert cached_texts == texts
    np.testing.assert_array_equal(cached_labels, labels)
    assert cached_fingerprint == fingerprint
    assert cached_info["source"] == "verified_local_cache"

    cache_path = tmp_path / revision / "test.csv"
    cache_path.write_text("text,label\ntampered,0\n", encoding="utf-8")
    with pytest.raises(SystemExit, match="checksum mismatch"):
        load_external_test(revision, tmp_path)
