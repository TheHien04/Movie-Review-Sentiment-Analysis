"""Fine-tune DistilBERT using only the training and validation splits."""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import torch
from datasets import Dataset
from transformers import (
    AutoModelForSequenceClassification,
    AutoTokenizer,
    DataCollatorWithPadding,
    Trainer,
    TrainingArguments,
    set_seed,
)

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from backend.ml_core import (  # noqa: E402
    compute_classification_metrics,
    default_train_path,
    default_val_path,
)
from backend.experiment_tracking import experiment_run, log_metrics  # noqa: E402
from backend.provenance import (  # noqa: E402
    runtime_versions,
    sha256_directory,
    sha256_file,
    validate_data_manifest,
)
from scripts.data_preprocessing import IMDB_DATASET_ID, IMDB_DATASET_REVISION  # noqa: E402

MODEL_OUT = PROJECT_ROOT / "sentiment_model"
BASE_MODEL = "distilbert-base-uncased"
BASE_MODEL_REVISION = os.getenv(
    "BASE_MODEL_REVISION", "12040accade4e8a0f71eabdb258fecc2e7e948be"
)
WARMUP_RATIO = 0.1
TRAIN_BATCH_SIZE = 16


def load_train_val():
    paths = {"train": default_train_path(), "val": default_val_path()}
    validate_data_manifest(
        paths,
        source_repository=IMDB_DATASET_ID,
        source_revision=IMDB_DATASET_REVISION,
        preprocessing_code_path=PROJECT_ROOT / "scripts" / "data_preprocessing.py",
    )
    splits = {}
    for name, path in paths.items():
        frame = pd.read_csv(path)
        if not {"text", "label"}.issubset(frame.columns):
            raise SystemExit(f"Expected text and label columns in {path}")
        if frame[["text", "label"]].isna().any().any():
            raise SystemExit(f"Missing text or label values in {path}")
        labels = pd.to_numeric(frame["label"], errors="coerce")
        if labels.isna().any() or not labels.isin([0, 1]).all():
            raise SystemExit(f"Expected binary labels 0/1 in {path}")
        frame["label"] = labels.astype(int)
        frame["text"] = frame["text"].astype(str)
        splits[name] = frame
    return splits, paths


def warmup_steps_for(train_rows: int, epochs: int) -> int:
    total_steps = math.ceil(train_rows / TRAIN_BATCH_SIZE) * epochs
    return round(total_steps * WARMUP_RATIO)


def build_trainer(model, tokenizer, train_ds, val_ds, output_dir: Path, epochs: int, seed: int):
    def compute_metrics(eval_pred):
        logits, labels = eval_pred
        probs = torch.softmax(torch.tensor(logits), dim=1)[:, 1].numpy()
        metrics = compute_classification_metrics(np.asarray(labels), probs)
        return {key: metrics[key] for key in ("accuracy", "f1", "precision", "recall")}

    training_args = TrainingArguments(
        output_dir=str(output_dir / "checkpoints"),
        eval_strategy="epoch",
        save_strategy="epoch",
        learning_rate=2e-5,
        per_device_train_batch_size=TRAIN_BATCH_SIZE,
        per_device_eval_batch_size=16,
        num_train_epochs=epochs,
        weight_decay=0.01,
        warmup_steps=warmup_steps_for(len(train_ds), epochs),
        lr_scheduler_type="linear",
        logging_steps=100,
        load_best_model_at_end=True,
        metric_for_best_model="f1",
        greater_is_better=True,
        save_total_limit=2,
        report_to="none",
        seed=seed,
        data_seed=seed,
        remove_unused_columns=True,
    )

    return Trainer(
        model=model,
        args=training_args,
        train_dataset=train_ds,
        eval_dataset=val_ds,
        processing_class=tokenizer,
        data_collator=DataCollatorWithPadding(tokenizer=tokenizer),
        compute_metrics=compute_metrics,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--epochs", type=int, default=3)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--max-train-rows", type=int, default=0, help="0 = full train set")
    parser.add_argument("--model-out", type=Path, default=MODEL_OUT)
    args = parser.parse_args()

    if args.epochs < 1:
        parser.error("--epochs must be at least 1")
    if not re.fullmatch(r"[0-9a-f]{40}", BASE_MODEL_REVISION):
        parser.error("BASE_MODEL_REVISION must be a full 40-character commit SHA")

    splits, split_paths = load_train_val()
    set_seed(args.seed)
    train_df = splits["train"]
    val_df = splits["val"]
    if args.max_train_rows > 0:
        train_df = train_df.sample(
            n=min(args.max_train_rows, len(train_df)), random_state=args.seed
        )

    tokenizer = AutoTokenizer.from_pretrained(BASE_MODEL, revision=BASE_MODEL_REVISION)
    model = AutoModelForSequenceClassification.from_pretrained(
        BASE_MODEL, revision=BASE_MODEL_REVISION, num_labels=2
    )
    max_length = int(os.getenv("MAX_SEQUENCE_LENGTH", "256"))
    if not 1 <= max_length <= tokenizer.model_max_length:
        parser.error(f"MAX_SEQUENCE_LENGTH must be between 1 and {tokenizer.model_max_length}")
    tokenizer.model_max_length = max_length

    def tokenize(batch):
        return tokenizer(batch["text"], truncation=True, max_length=max_length)

    train_ds = Dataset.from_pandas(train_df[["text", "label"]], preserve_index=False).map(
        tokenize, batched=True
    )
    val_ds = Dataset.from_pandas(val_df[["text", "label"]], preserve_index=False).map(
        tokenize, batched=True
    )
    train_ds = train_ds.remove_columns(["text"])
    val_ds = val_ds.remove_columns(["text"])

    args.model_out.mkdir(parents=True, exist_ok=True)
    params = {
        "model": BASE_MODEL,
        "model_revision_requested": BASE_MODEL_REVISION,
        "model_revision_resolved": (
            getattr(model.config, "_commit_hash", None) or BASE_MODEL_REVISION
        ),
        "epochs": args.epochs,
        "seed": args.seed,
        "max_train_rows_requested": args.max_train_rows,
        "training_rows": len(train_df),
        "training_subset": (
            "all source rows"
            if args.max_train_rows <= 0
            else "random sample without replacement, pandas random_state=seed"
        ),
        "max_length": max_length,
        "learning_rate": 2e-5,
        "warmup_ratio": WARMUP_RATIO,
        "warmup_steps": warmup_steps_for(len(train_df), args.epochs),
    }

    with experiment_run(
        "cinesentiment-distilbert",
        run_name=f"epochs{args.epochs}-seed{args.seed}",
        params=params,
    ):
        trainer = build_trainer(
            model, tokenizer, train_ds, val_ds, args.model_out, args.epochs, args.seed
        )
        trainer.train()
        val_output = trainer.predict(val_ds)
        val_probs = torch.softmax(torch.tensor(val_output.predictions), dim=1)[:, 1].numpy()
        val_metrics = compute_classification_metrics(val_output.label_ids, val_probs)
        log_metrics({f"val_{key}": val_metrics[key] for key in ("accuracy", "f1")})

    trainer.save_model(str(args.model_out))
    tokenizer.save_pretrained(str(args.model_out))

    manifest = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "model": BASE_MODEL,
        "model_source": "imdb_finetuned_local",
        "training": params,
        "best_validation_f1": float(val_metrics["f1"]),
        "validation_metrics": val_metrics,
        "model_artifact_sha256": sha256_directory(
            args.model_out, exclude_files=("training_manifest.json",)
        ),
        "training_code_sha256": sha256_file(Path(__file__)),
        "runtime_versions": runtime_versions(
            ("numpy", "pandas", "scikit-learn", "torch", "transformers", "datasets")
        ),
        "data_sha256": {
            name: sha256_file(path) for name, path in split_paths.items()
        },
        "test_split_used": False,
    }
    manifest_path = args.model_out / "training_manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(f"Validation F1: {val_metrics['f1']:.4f}")
    print(f"Model and training manifest saved to {args.model_out}")


if __name__ == "__main__":
    main()
