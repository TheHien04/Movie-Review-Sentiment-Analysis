"""Fit the fixed TF-IDF baseline family on the training split only."""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import joblib
import pandas as pd
from sklearn.calibration import CalibratedClassifierCV
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.naive_bayes import MultinomialNB
from sklearn.pipeline import Pipeline
from sklearn.svm import LinearSVC

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from backend.experiment_tracking import experiment_run  # noqa: E402
from backend.ml_core import ARTIFACTS_DIR, default_train_path  # noqa: E402
from backend.provenance import runtime_versions, sha256_file, validate_data_manifest  # noqa: E402
from scripts.data_preprocessing import IMDB_DATASET_ID, IMDB_DATASET_REVISION  # noqa: E402

BASELINES_DIR = ARTIFACTS_DIR / "baselines"


def build_pipelines(max_features: int, seed: int):
    tfidf = TfidfVectorizer(
        max_features=max_features,
        ngram_range=(1, 2),
        min_df=2,
        sublinear_tf=True,
    )
    return {
        "tfidf_logistic": (
            "tfidf_logistic_regression",
            "TF-IDF (1–2 grams) + balanced logistic regression",
            Pipeline(
                [
                    ("tfidf", tfidf),
                    (
                        "clf",
                        LogisticRegression(
                            max_iter=1000,
                            class_weight="balanced",
                            random_state=seed,
                        ),
                    ),
                ]
            ),
        ),
        "tfidf_naive_bayes": (
            "tfidf_multinomial_nb",
            "TF-IDF (1–2 grams) + Multinomial Naive Bayes",
            Pipeline(
                [
                    ("tfidf", TfidfVectorizer(**tfidf.get_params())),
                    ("clf", MultinomialNB(alpha=1.0)),
                ]
            ),
        ),
        "tfidf_svm": (
            "tfidf_linear_svc",
            "TF-IDF (1–2 grams) + calibrated Linear SVM",
            Pipeline(
                [
                    ("tfidf", TfidfVectorizer(**tfidf.get_params())),
                    (
                        "clf",
                        CalibratedClassifierCV(
                            LinearSVC(max_iter=2000, random_state=seed), cv=3
                        ),
                    ),
                ]
            ),
        ),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--max-features", type=int, default=50000)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    if args.max_features < 1:
        parser.error("--max-features must be at least 1")

    train_path = default_train_path()
    validate_data_manifest(
        {"train": train_path},
        source_repository=IMDB_DATASET_ID,
        source_revision=IMDB_DATASET_REVISION,
        preprocessing_code_path=PROJECT_ROOT / "scripts" / "data_preprocessing.py",
    )
    if not train_path.is_file():
        raise SystemExit(f"Missing {train_path}. Run: make preprocess")
    train_df = pd.read_csv(train_path)
    if not {"text", "label"}.issubset(train_df.columns):
        raise SystemExit(f"Expected text and label columns in {train_path}")
    if train_df[["text", "label"]].isna().any().any():
        raise SystemExit(f"Missing text or label values in {train_path}")
    labels_series = pd.to_numeric(train_df["label"], errors="coerce")
    if labels_series.isna().any() or not labels_series.isin([0, 1]).all():
        raise SystemExit(f"Expected binary labels 0/1 in {train_path}")
    texts = train_df["text"].astype(str).tolist()
    labels = labels_series.astype(int).to_numpy()

    BASELINES_DIR.mkdir(parents=True, exist_ok=True)
    metadata = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "seed": args.seed,
        "max_features": args.max_features,
        "training_split": train_path.name,
        "training_rows": len(labels),
        "training_sha256": sha256_file(train_path),
        "training_code_sha256": sha256_file(Path(__file__)),
        "runtime_versions": runtime_versions(("numpy", "pandas", "scikit-learn", "joblib")),
        "test_split_used": False,
        "models": {},
    }

    for key, (model_name, description, pipeline) in build_pipelines(
        args.max_features, args.seed
    ).items():
        print(f"Training {model_name} on {len(labels):,} training reviews...")
        with experiment_run(
            "cinesentiment-baselines",
            run_name=key,
            params={"baseline": key, "max_features": args.max_features, "seed": args.seed},
        ):
            pipeline.fit(texts, labels)

        model_path = BASELINES_DIR / f"{key}.joblib"
        joblib.dump(pipeline, model_path)
        metadata["models"][key] = {
            "model": model_name,
            "description": description,
            "path": model_path.relative_to(PROJECT_ROOT).as_posix(),
            "sha256": sha256_file(model_path),
        }
        print(f"Saved {model_path}")

    manifest_path = BASELINES_DIR / "manifest.json"
    manifest_path.write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
    print(f"Saved training manifest to {manifest_path}")


if __name__ == "__main__":
    main()
