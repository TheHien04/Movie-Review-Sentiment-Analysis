"""
Build stratified train/val/test splits from IMDB and write to data/raw/.
Run from project root: python scripts/data_preprocessing.py
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
from datasets import load_dataset

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from backend.provenance import runtime_versions, sha256_file  # noqa: E402

DEFAULT_OUT = PROJECT_ROOT / "data" / "raw"
IMDB_DATASET_ID = "stanfordnlp/imdb"
IMDB_DATASET_REVISION = "e6281661ce1c48d982bc483cf8a173c1bbeb5d31"


def clean_html_text(text: str) -> str:
    return re.sub(r"<.*?>", "", text)


def canonical_review_key(text: str) -> str:
    """Normalize case and whitespace for exact duplicate detection only."""
    return " ".join(text.casefold().split())


def deduplicate_reviews(frame: pd.DataFrame) -> tuple[pd.DataFrame, int]:
    """Drop repeated normalized review text, failing on conflicting duplicate labels."""
    if not {"text", "label"}.issubset(frame.columns):
        raise ValueError("Review data must contain text and label columns")
    if frame[["text", "label"]].isna().any().any():
        raise ValueError("Review data cannot contain missing text or labels")

    result = frame.copy()
    result["_review_key"] = result["text"].astype(str).map(canonical_review_key)
    conflicts = int((result.groupby("_review_key")["label"].nunique() > 1).sum())
    if conflicts:
        raise ValueError(
            f"Found {conflicts} normalized duplicate review group(s) with conflicting labels"
        )

    duplicate_mask = result["_review_key"].duplicated(keep="first")
    duplicate_rows_removed = int(duplicate_mask.sum())
    result = result.loc[~duplicate_mask].drop(columns="_review_key").reset_index(drop=True)
    return result, duplicate_rows_removed


def assert_disjoint_splits(splits: dict[str, pd.DataFrame]) -> None:
    """Fail if normalized review text occurs more than once across generated splits."""
    seen: set[str] = set()
    for name, frame in splits.items():
        keys = frame["text"].astype(str).map(canonical_review_key)
        if keys.duplicated().any():
            raise ValueError(f"Duplicate normalized review text remains within {name} split")
        overlap = seen.intersection(keys)
        if overlap:
            raise ValueError(
                f"Found {len(overlap)} normalized review(s) shared across generated splits"
            )
        seen.update(keys)


def stratified_split(df: pd.DataFrame, seed: int = 42):
    """Per-class 70/15/15 split, then shuffle combined sets."""

    def split_class(df_class: pd.DataFrame):
        df_class = df_class.sample(frac=1, random_state=seed)
        n = len(df_class)
        n_train = int(0.7 * n)
        n_val = int(0.15 * n)
        return (
            df_class.iloc[:n_train],
            df_class.iloc[n_train : n_train + n_val],
            df_class.iloc[n_train + n_val :],
        )

    train_parts, val_parts, test_parts = [], [], []
    for label in (0, 1):
        part = df[df["label"] == label]
        tr, va, te = split_class(part)
        train_parts.append(tr)
        val_parts.append(va)
        test_parts.append(te)

    df_train = pd.concat(train_parts, ignore_index=True).sample(frac=1, random_state=seed)
    df_val = pd.concat(val_parts, ignore_index=True).sample(frac=1, random_state=seed)
    df_test = pd.concat(test_parts, ignore_index=True).sample(frac=1, random_state=seed)
    return df_train, df_val, df_test


def main():
    parser = argparse.ArgumentParser(description="Preprocess IMDB into data/raw CSV splits")
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    args.output_dir.mkdir(parents=True, exist_ok=True)

    dataset = load_dataset(IMDB_DATASET_ID, revision=IMDB_DATASET_REVISION)
    df = pd.concat(
        [pd.DataFrame(dataset["train"]), pd.DataFrame(dataset["test"])],
        ignore_index=True,
    )
    df["text"] = df["text"].apply(clean_html_text)
    source_rows = len(df)
    df, duplicate_rows_removed = deduplicate_reviews(df)

    df_train, df_val, df_test = stratified_split(df, seed=args.seed)

    splits = {"train": df_train, "val": df_val, "test": df_test}
    assert_disjoint_splits(splits)

    df_train.to_csv(args.output_dir / "train.csv", index=False)
    df_val.to_csv(args.output_dir / "val.csv", index=False)
    df_test.to_csv(args.output_dir / "test.csv", index=False)

    manifest = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "source": {
            "repository": IMDB_DATASET_ID,
            "revision": IMDB_DATASET_REVISION,
            "train_fingerprint": dataset["train"]._fingerprint,
            "test_fingerprint": dataset["test"]._fingerprint,
        },
        "split": {"seed": args.seed, "stratified": True, "proportions": [0.70, 0.15, 0.15]},
        "cleaning": "Remove HTML tags with the <.*?> regular expression.",
        "deduplication": {
            "key": "casefold text and collapse whitespace after HTML tag removal",
            "source_rows": source_rows,
            "duplicate_rows_removed": duplicate_rows_removed,
            "rows_after_deduplication": len(df),
            "conflicting_label_groups": 0,
            "split_overlap_groups": 0,
        },
        "splits": {
            name: {
                "rows": len(frame),
                "label_counts": {
                    str(label): int(count)
                    for label, count in frame["label"].value_counts().sort_index().items()
                },
                "sha256": sha256_file(args.output_dir / f"{name}.csv"),
            }
            for name, frame in splits.items()
        },
        "preprocessing_code_sha256": sha256_file(Path(__file__)),
        "runtime_versions": runtime_versions(("datasets", "numpy", "pandas")),
    }
    (args.output_dir / "data_manifest.json").write_text(
        json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
    )

    print(f"Wrote splits to {args.output_dir}")
    print(f"  train: {len(df_train)}, val: {len(df_val)}, test: {len(df_test)}")
    print(f"Wrote data manifest to {args.output_dir / 'data_manifest.json'}")


if __name__ == "__main__":
    main()
