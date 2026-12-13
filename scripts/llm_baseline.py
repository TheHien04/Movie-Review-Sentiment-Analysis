"""
LLM zero-shot sentiment baseline (GPT-4o-mini or demo rules).
Evaluates an exploratory validation subset and writes a separate artifact.

Usage:
  OPENAI_API_KEY=sk-... python scripts/llm_baseline.py --max-rows 200
  python scripts/llm_baseline.py --demo --max-rows 100   # no API key (lexicon demo)
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from backend.ml_core import (  # noqa: E402
    ARTIFACTS_DIR,
    bootstrap_metric_cis,
    compute_classification_metrics,
    default_val_path,
    has_trained_weights,
    predict_probs,
)
from backend.inference_policy import load_inference_policy  # noqa: E402
from backend.experiment_tracking import experiment_run, log_metrics, log_params  # noqa: E402
from backend.provenance import sha256_file  # noqa: E402

POS_WORDS = {
    "great", "excellent", "amazing", "wonderful", "fantastic", "love", "best",
    "brilliant", "superb", "enjoyed", "perfect", "masterpiece", "recommend",
}
NEG_WORDS = {
    "bad", "terrible", "awful", "boring", "waste", "worst", "hate", "poor",
    "disappointing", "dull", "stupid", "horrible", "weak", "failed",
}
MODEL_DIR = PROJECT_ROOT / "sentiment_model"


def _demo_predict(texts: list[str]) -> np.ndarray:
    probs = []
    for t in texts:
        words = set(re.findall(r"[a-z]+", t.lower()))
        pos = len(words & POS_WORDS)
        neg = len(words & NEG_WORDS)
        score = 0.5 + 0.08 * (pos - neg)
        score = min(0.95, max(0.05, score))
        probs.append(score)
    return np.array(probs)


def _openai_predict(texts: list[str], model: str) -> np.ndarray:
    from openai import OpenAI

    client = OpenAI(api_key=os.environ["OPENAI_API_KEY"])
    probs = []
    for text in texts:
        resp = client.chat.completions.create(
            model=model,
            messages=[
                {
                    "role": "system",
                    "content": (
                        "Classify movie review sentiment. Reply with exactly one word: "
                        "POSITIVE or NEGATIVE."
                    ),
                },
                {"role": "user", "content": text[:3000]},
            ],
            temperature=0,
            max_tokens=10,
        )
        label = (resp.choices[0].message.content or "").strip().upper()
        if label.startswith("POSITIVE"):
            probs.append(0.85)
        elif label.startswith("NEGATIVE"):
            probs.append(0.15)
        else:
            raise ValueError(f"Unexpected sentiment label from model: {label!r}")
        time.sleep(0.05)
    return np.array(probs)


def matched_distilbert_metrics(
    texts: list[str], labels: np.ndarray, validation_sha256: str
) -> dict | None:
    """Score the same validation rows for an apples-to-apples exploratory comparison."""
    manifest_path = MODEL_DIR / "training_manifest.json"
    if not has_trained_weights(MODEL_DIR) or not manifest_path.is_file():
        return None

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest.get("test_split_used") is not False:
        return None
    if manifest.get("data_sha256", {}).get("val") != validation_sha256:
        return None

    from transformers import AutoModelForSequenceClassification, AutoTokenizer

    tokenizer = AutoTokenizer.from_pretrained(MODEL_DIR)
    model = AutoModelForSequenceClassification.from_pretrained(MODEL_DIR)
    max_length = manifest.get("training", {}).get("max_length", 256)
    policy = load_inference_policy(
        manifest.get("model_artifact_sha256", ""),
        validation_sha256=validation_sha256,
        required=True,
    )
    probabilities = predict_probs(
        model,
        tokenizer,
        texts,
        max_length=max_length,
        stride=int(policy["window_stride"]),
    )
    return compute_classification_metrics(labels, probabilities)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--max-rows", type=int, default=150, help="Validation rows (API cost control)")
    parser.add_argument("--model", default=os.getenv("LLM_BASELINE_MODEL", "gpt-4o-mini"))
    parser.add_argument("--demo", action="store_true", help="Lexicon demo without OpenAI")
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    val_path = default_val_path()
    if not val_path.is_file():
        raise SystemExit(f"Missing {val_path}. Run: make preprocess")

    df = pd.read_csv(val_path)
    if not {"text", "label"}.issubset(df.columns):
        raise SystemExit(f"Expected text and label columns in {val_path}")
    if df[["text", "label"]].isna().any().any():
        raise SystemExit(f"Missing text or label values in {val_path}")
    labels = pd.to_numeric(df["label"], errors="coerce")
    if labels.isna().any() or not labels.isin([0, 1]).all():
        raise SystemExit(f"Expected binary labels 0/1 in {val_path}")
    df["label"] = labels.astype(int)
    if args.max_rows > 0:
        df = df.sample(n=min(args.max_rows, len(df)), random_state=args.seed)

    texts = df["text"].astype(str).tolist()
    y_true = df["label"].astype(int).values

    use_openai = not args.demo and bool(os.getenv("OPENAI_API_KEY"))
    mode = f"openai:{args.model}" if use_openai else "demo_lexicon"

    with experiment_run("cinesentiment-llm-baseline", run_name=mode):
        log_params({"mode": mode, "max_rows": len(df), "model": args.model if use_openai else "demo"})

        if use_openai:
            print(f"Calling OpenAI {args.model} on {len(df)} reviews…")
            prob_pos = _openai_predict(texts, args.model)
        else:
            print(f"Demo lexicon baseline on {len(df)} reviews (set OPENAI_API_KEY for real LLM)")
            prob_pos = _demo_predict(texts)

        metrics = compute_classification_metrics(y_true, prob_pos)
        metrics["confidence_intervals"] = bootstrap_metric_cis(y_true, prob_pos)
        log_metrics({f"val_{k}": v for k, v in metrics.items() if isinstance(v, (int, float))})

    validation_sha256 = sha256_file(val_path)
    reference_metrics = matched_distilbert_metrics(texts, y_true, validation_sha256)

    report = {
        "model": f"LLM zero-shot ({mode})",
        "description": "GPT-4o-mini zero-shot or demo lexicon when API key unset",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "mode": mode,
        "n_samples": len(df),
        "validation_indices": [int(index) for index in df.index],
        "validation_sha256": sha256_file(val_path),
        "reference_model": {
            "model": "DistilBERT",
            "metrics": reference_metrics,
        } if reference_metrics is not None else None,
        "splits": {
            "val": {
                "split": "val",
                "dataset_path": val_path.name,
                "n_samples": len(df),
                "metrics": metrics,
            }
        },
        "summary": {
            "val_accuracy": metrics["accuracy"],
            "val_f1": metrics["f1"],
        },
    }

    out = ARTIFACTS_DIR / "llm_baseline.json"
    out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"LLM validation subset — accuracy={metrics['accuracy']:.4f} f1={metrics['f1']:.4f}")
    print(f"Wrote {out}")


if __name__ == "__main__":
    main()
