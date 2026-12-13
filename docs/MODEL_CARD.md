# Model Card — Movie Sentiment AI

> **Artifact status (2026-12-13):** The local workspace contains a fine-tuned checkpoint and primary/transfer evaluation reports regenerated with ranking and probability-score bootstrap intervals. `make release-check` passed for the current model, data, policy, metrics, and evaluation code. Earlier repository versions included test metrics, so this same-split rerun is a reanalysis, not blind confirmatory evidence.

## Model summary

| Field | Value |
|-------|--------|
| **Name** | DistilBERT IMDB sentiment classifier |
| **Base** | `distilbert-base-uncased` |
| **Task** | Binary text classification |
| **Labels** | `0` negative, `1` positive |
| **Framework** | PyTorch + Hugging Face Transformers |

## Intended use

- Educational / research: sentiment analysis on **movie reviews** (English).
- Demo dashboard for statistical ML coursework (metrics, confusion matrix, threshold analysis).

**Commercial-use status:** Not cleared. The model was trained on IMDb review text whose available dataset terms are described by IMDb as personal/non-commercial. The code's MIT license does not cover that text or establish commercial rights for derived model weights. Keep use educational/non-commercial until rights-holder clearance or retraining on an appropriately licensed/consented corpus.

## Out-of-scope

- Non-English text, sarcasm-heavy social media, non-review genres without fine-tuning.
- High-stakes decisions (hiring, legal, medical) — not validated for those domains.

## Training data

- **Source**: [IMDB on Hugging Face](https://huggingface.co/datasets/stanfordnlp/imdb), pinned to revision `e6281661ce1c48d982bc483cf8a173c1bbeb5d31`.
- **Base checkpoint**: `distilbert-base-uncased`, pinned to revision `12040accade4e8a0f71eabdb258fecc2e7e948be`.
- **Splits**: see [data/README.md](../data/README.md)
- **Preprocessing**: HTML tag removal, exact case/whitespace normalized deduplication, stratified split (seed 42)
- **Training**: all 34,705 unique training reviews, 3 epochs; the checkpoint was selected by Trainer validation F1 (0.9215). A separate validation-only comparison selected mean probability across overlapping windows (F1 0.9352; stride 128). See local training and inference-policy artifacts for hashes and settings.

## Evaluation

- **Primary metric**: F1 on the held-out **test** set, reported in `artifacts/results/evaluation.json` after `make evaluate`.
- **Validation**: selects the best saved checkpoint and the inference window strategy; training runs for the configured epoch count without early stopping.
- **Statistics**: 95% class-stratified bootstrap intervals from 2,000 resamples for single-model metrics. Paired model-difference intervals use 20,000 resamples and Bonferroni-adjusted 95% family-wise coverage across 21 baseline-by-metric comparisons. Both condition on the fixed checkpoint and split; run-to-run training variability is not estimated — see [METHODOLOGY.md](METHODOLOGY.md).
- **Current primary result**: IMDb test accuracy 0.9324 (95% CI: 0.9265–0.9378) and F1 0.9330 (95% CI: 0.9271–0.9383), n = 7,440; threshold 0.5.
- **Transfer result**: Rotten Tomatoes test accuracy 0.8208 and F1 0.8243 (n = 1,066 snippets). This separate result is not pooled with IMDb full-review performance.
- **Full-document transfer result**: Cornell polarity v2.0 accuracy 0.9395 and F1 0.9390 (n = 2,000). Its labels are rating-derived, may retain other rating expressions, and this result followed earlier inspection of the truncation-only score; see the separate report and limitations.
- **Serving input:** reviews are truncated to `MAX_TEXT_LENGTH` (default 10,000 characters) and then trimmed at both ends before tokenization.

## Baseline comparison

| Model | Test result | Notes |
|-------|-------------|-------|
| TF-IDF + Logistic Regression | Generated in `evaluation.json` | Trained on train split only |
| DistilBERT (fine-tuned) | Generated in `evaluation.json` | Checkpoint selected on validation split |

Run `GET /api/model-comparison?split=test` for side-by-side metrics.

## Limitations

1. **Explainability UI** uses a lexicon heuristic, not model attention or SHAP.
2. **Class balance** in IMDB is roughly balanced; metrics on imbalanced production data may differ.
3. **External labels** in Cornell polarity v2.0 are automatically rating-derived, not independently hand-annotated.
4. **Inference cost** grows with review length because the selected policy scores overlapping windows.
5. **Inference** requires trained weights in `sentiment_model/` (`pytorch_model.bin` or `model.safetensors`).

## How to reproduce

```bash
make install
make preprocess
make train        # or make train-fast for a smoke checkpoint
make baseline
make select-inference
make evaluate
make evaluate-external
make insights-curves
make sync-docs
```

## Versioning

- Training script: `scripts/model_training.py`
- Evaluation artifact: `artifacts/results/evaluation.json`
- Release process: [RELEASE.md](RELEASE.md)
