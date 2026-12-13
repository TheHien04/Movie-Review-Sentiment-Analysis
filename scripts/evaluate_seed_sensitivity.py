"""Measure run-to-run variation for independently fine-tuned checkpoints."""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import torch
from transformers import AutoModelForSequenceClassification, AutoTokenizer

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from backend.evaluation import (  # noqa: E402
    calibration_curve_points,
    compute_classification_metrics,
)
from backend.inference_policy import POLICY_PATH  # noqa: E402
from backend.ml_core import (  # noqa: E402
    default_train_path,
    default_test_path,
    default_val_path,
    max_inference_chars,
    predict_probs,
    prepare_texts_for_inference,
)
from backend.provenance import sha256_directory, sha256_file  # noqa: E402
from scripts.evaluate_model import MODEL_DIR, read_split  # noqa: E402

DEFAULT_SEEDS = (42, 17, 23, 101, 2026)
METRICS = (
    "accuracy",
    "f1",
    "precision",
    "recall",
    "roc_auc",
    "average_precision",
    "brier_score",
    "log_loss",
    "ece",
)


def load_manifest(model_dir: Path) -> dict:
    path = model_dir / "training_manifest.json"
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise SystemExit(f"Missing or invalid training manifest: {path}") from exc
    if manifest.get("test_split_used") is not False:
        raise SystemExit(f"Refusing a run without validation-only model selection: {path}")
    if manifest.get("model_artifact_sha256") != sha256_directory(
        model_dir, exclude_files=("training_manifest.json",)
    ):
        raise SystemExit(f"Model weights do not match their manifest: {path}")
    if manifest.get("training_code_sha256") != sha256_file(
        PROJECT_ROOT / "scripts" / "model_training.py"
    ):
        raise SystemExit(f"Training code differs from its manifest: {path}")
    for split_name, split_path in (
        ("train", default_train_path()),
        ("val", default_val_path()),
    ):
        if manifest.get("data_sha256", {}).get(split_name) != sha256_file(split_path):
            raise SystemExit(f"{split_name} split differs from model manifest: {path}")
    return manifest


def train_seed(seed: int, model_dir: Path) -> Path:
    manifest_path = model_dir / "training_manifest.json"
    if manifest_path.is_file():
        existing = load_manifest(model_dir)
        if existing.get("training", {}).get("seed") == seed:
            return model_dir
        raise SystemExit(f"Existing model at {model_dir} belongs to another seed")

    model_dir.parent.mkdir(parents=True, exist_ok=True)
    environment = os.environ.copy()
    environment.update(
        {
            "HF_HUB_OFFLINE": "1",
            "TRANSFORMERS_OFFLINE": "1",
            "WANDB_MODE": "disabled",
            "TOKENIZERS_PARALLELISM": "false",
            "OMP_NUM_THREADS": "6",
            "MKL_NUM_THREADS": "6",
            "OPENBLAS_NUM_THREADS": "6",
            "CUDA_VISIBLE_DEVICES": "",
        }
    )
    subprocess.run(
        [
            sys.executable,
            str(PROJECT_ROOT / "scripts" / "model_training.py"),
            "--epochs",
            "3",
            "--seed",
            str(seed),
            "--model-out",
            str(model_dir),
        ],
        cwd=PROJECT_ROOT,
        env=environment,
        check=True,
    )
    manifest = load_manifest(model_dir)
    if manifest.get("training", {}).get("seed") != seed:
        raise SystemExit(f"Training output did not preserve requested seed {seed}")
    return model_dir


def evaluate_checkpoint(
    model_dir: Path,
    texts: list[str],
    labels: np.ndarray,
    *,
    max_chars: int,
    max_length: int,
    stride: int,
) -> dict:
    tokenizer = AutoTokenizer.from_pretrained(
        str(model_dir), local_files_only=True
    )
    model = AutoModelForSequenceClassification.from_pretrained(
        str(model_dir), local_files_only=True
    )
    model.eval()
    cleaned = prepare_texts_for_inference(texts, max_chars)
    probabilities = predict_probs(
        model,
        tokenizer,
        cleaned,
        max_length=max_length,
        stride=stride,
    )
    metrics = compute_classification_metrics(labels, probabilities, threshold=0.5)
    metrics.update(calibration_curve_points(labels, probabilities))
    return {
        name: float(metrics[name])
        for name in METRICS
        if metrics.get(name) is not None
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--seeds",
        type=int,
        nargs="+",
        default=list(DEFAULT_SEEDS),
        help="Independent training seeds; the existing seed-42 model is reused.",
    )
    parser.add_argument(
        "--model-root",
        type=Path,
        default=Path(tempfile.gettempdir()) / "cinesentiment-seed-sensitivity",
        help="Temporary directory for additional model weights.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=PROJECT_ROOT / "artifacts" / "results" / "training_seed_sensitivity.json",
    )
    args = parser.parse_args()
    seeds = tuple(dict.fromkeys(args.seeds))
    if len(seeds) < 2:
        parser.error("Provide at least two distinct seeds")

    policy = json.loads(POLICY_PATH.read_text(encoding="utf-8"))
    max_chars = max_inference_chars()
    _, texts, labels = read_split(default_test_path())
    existing_manifest = load_manifest(MODEL_DIR)
    primary_seed = int(existing_manifest.get("training", {}).get("seed", -1))
    if primary_seed not in seeds:
        parser.error(
            f"The current checkpoint seed is {primary_seed}; include it in --seeds"
        )

    evaluation_artifact = json.loads(
        (PROJECT_ROOT / "artifacts" / "results" / "evaluation.json").read_text(
            encoding="utf-8"
        )
    )
    rows = []
    for seed in seeds:
        model_dir = (
            MODEL_DIR
            if seed == primary_seed
            else args.model_root / f"seed-{seed}"
        )
        manifest = (
            existing_manifest
            if seed == primary_seed
            else load_manifest(train_seed(seed, model_dir))
        )
        if seed == primary_seed:
            metrics = evaluation_artifact["splits"]["test"]["metrics"]
            metrics.update(evaluation_artifact.get("calibration", {}).get("test", {}))
            metrics = {name: float(metrics[name]) for name in METRICS if metrics.get(name) is not None}
            metrics_source = "current frozen evaluation artifact"
        else:
            metrics = evaluate_checkpoint(
                model_dir,
                texts,
                labels,
                max_chars=max_chars,
                max_length=int(manifest["training"]["max_length"]),
                stride=int(policy.get("window_stride", 0)),
            )
            metrics_source = "independent checkpoint evaluated on the fixed test split"
        rows.append(
            {
                "seed": seed,
                "model_artifact_sha256": manifest["model_artifact_sha256"],
                "validation_f1": manifest.get("best_validation_f1"),
                "test_metrics": metrics,
                "metrics_source": metrics_source,
            }
        )
        print(f"Completed seed {seed}: test F1={metrics.get('f1', float('nan')):.4f}")

    summaries = {}
    for metric in METRICS:
        values = np.asarray(
            [row["test_metrics"][metric] for row in rows], dtype=np.float64
        )
        summaries[metric] = {
            "mean_across_seeds": float(np.mean(values)),
            "sample_sd_across_seeds": float(np.std(values, ddof=1)),
            "minimum": float(np.min(values)),
            "maximum": float(np.max(values)),
            "range": float(np.ptp(values)),
        }

    args.output.parent.mkdir(parents=True, exist_ok=True)
    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "status": "descriptive_multi_seed_variation",
        "n_seeds": len(rows),
        "seeds": list(seeds),
        "split": "test",
        "n_samples": len(labels),
        "threshold": 0.5,
        "inference_policy_sha256": sha256_file(POLICY_PATH),
        "test_split_sha256": sha256_file(default_test_path()),
        "training_protocol": "full training split, 3 epochs, validation F1 checkpoint selection",
        "uncertainty_scope": (
            "Across-run variation is summarized on one fixed held-out split. "
            "The mean, sample SD, and range are descriptive; no normal-theory CI "
            "or significance test is claimed for this small number of runs."
        ),
        "runs": rows,
        "test_metric_summaries": summaries,
        "runtime_versions": {
            "torch": torch.__version__,
            "numpy": np.__version__,
        },
    }
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote seed-sensitivity report to {args.output}")


if __name__ == "__main__":
    main()
