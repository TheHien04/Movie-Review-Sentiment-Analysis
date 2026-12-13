# Dataset

> **Use restriction:** This IMDb-derived corpus is used here for coursework/research evaluation. The repository's MIT code license does not grant rights to the review text or model weights derived from it. Do not use the corpus, distribute it, or market a model trained on it commercially without written rights-holder clearance or replacement with appropriately licensed/consented data.

## Layout

| File | Rows (approx.) | Purpose |
|------|----------------|---------|
| `raw/train.csv` | 34,705 | Model training |
| `raw/val.csv` | 7,436 | Checkpoint selection / API metrics (live) |
| `raw/test.csv` | 7,440 | **Final** reporting only (`make evaluate`) |
| `raw/data_manifest.json` | — | Source revision, deduplication, split seed, label counts, file hashes, and preprocessing provenance |
| `samples/train_small.csv` | 15 | Small training / UI smoke fixture |
| `samples/val_small.csv` | 5 | Small validation / UI smoke fixture |

Columns: `text` (review), `label` (0 = negative, 1 = positive).

## Regenerate from IMDB

Full splits are **not committed to GitHub** (size + licensing hygiene). After clone:

```bash
make install
make preprocess   # downloads IMDB via Hugging Face `datasets`, writes data/raw/
```

The preprocessor removes repeated reviews after case-folding and collapsing whitespace, before assigning splits. On the pinned source revision this removes 419 duplicate rows from 50,000, leaving 49,581 unique reviews and no exact normalized text overlap between splits. The two sample CSVs contain 20 labelled reviews total. They are for smoke tests and examples, not for model training claims or final evaluation. Local training and evaluation require `make preprocess` once.

## Reproducibility

- Exact normalized duplicate reviews removed before stratified 70% / 15% / 15% splitting
- Seed: `42` (`scripts/data_preprocessing.py`)
- HTML tags stripped from review text

See [docs/METHODOLOGY.md](../docs/METHODOLOGY.md) for evaluation protocol.
