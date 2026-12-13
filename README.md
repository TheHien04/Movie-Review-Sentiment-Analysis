# CineSentiment

**A statistical machine learning project for English movie-review sentiment classification.** CineSentiment compares a fine-tuned DistilBERT classifier with classical TF-IDF baselines and presents the evaluation in a small web application.

The target is review sentiment: label `1` means positive and label `0` means negative. The interface may call these **Fresh** and **Rotten** for readability; they are not Rotten Tomatoes scores or ratings of a film's quality.

[![CI](https://github.com/TheHien04/Movie-Review-Sentiment-Analysis/actions/workflows/ci-cd.yml/badge.svg)](https://github.com/TheHien04/Movie-Review-Sentiment-Analysis/actions/workflows/ci-cd.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

## Interface

| Home | Single-review analysis |
|:---:|:---:|
| ![CineSentiment home page](Images/home-landing-hero.jpg) | ![Single-review analysis](Images/analyze-single-review.jpg) |

| CSV batch analysis | Compare two reviews |
|:---:|:---:|
| ![CSV batch results](Images/analyze-batch-csv.jpg) | ![Side-by-side comparison](Images/compare-side-by-side.jpg) |

| Model research |
|:---:|
| ![Model evaluation dashboard](Images/model-research-results.jpg) |

The app supports single-review prediction, CSV batches, side-by-side comparisons, and inspection of evaluation results. The research dashboard visualizes the saved experiment; it does not create new evidence by itself.

## Research question

On a fixed, held-out IMDb test split, how does fine-tuned DistilBERT perform against TF-IDF + Logistic Regression, Multinomial Naive Bayes, and linear SVM baselines?

This is a coursework experiment on one dataset and one split. It is not evidence that the model will perform similarly on other platforms, languages, or real-world review populations.

For each baseline comparison, the null hypotheses are equal paired error rates (McNemar) and zero paired difference in accuracy and F1 (bootstrap tests). Tests are two-sided.

## Data and experimental design

- **Source:** 50,000 labeled English reviews from the IMDb dataset, loaded from a pinned Hugging Face dataset revision.
- **Preprocessing:** remove HTML tags and exact duplicate reviews after case-folding and whitespace normalization. This leaves 49,581 reviews.
- **Splits:** stratified by sentiment with seed `42`: 34,705 training, 7,436 validation, and 7,440 test reviews (70% / 15% / 15%).
- **Training and selection:** fit model parameters on training data. Select the DistilBERT checkpoint and long-review inference policy using validation data. The deployed policy averages probabilities across overlapping 256-token windows with a stride of 128.
- **Decision threshold:** predict positive when `P(positive) ≥ 0.50`. The threshold is fixed for final test reporting; it is not tuned on the test split.
- **Baselines:** TF-IDF with Logistic Regression, Multinomial Naive Bayes, and linear SVM, fit on training data.

The test split is used for final metrics and paired model comparisons. Earlier repository versions already contained results for this split, so the current evaluation is a **reanalysis**, not a blind confirmatory test. A confirmatory claim would require a new, untouched test set.

## Statistical methods

- Report accuracy, positive-class precision, recall and F1 at the fixed threshold; report ROC-AUC for ranking performance. Brier score, log loss, and 10-bin expected calibration error (ECE) describe probability quality.
- Calculate 95% confidence intervals with class-stratified percentile bootstrap resampling (2,000 resamples, seed `42`). The intervals condition on the fitted model, this split, and its observed class counts; they do not include training-run variability or uncertainty under a different class prevalence.
- Compare models on the same test reviews. McNemar's test compares paired classification errors. Paired bootstrap estimates metric differences using 20,000 resamples.
- Apply Bonferroni adjustment at family-wise α = 0.05 to the nine inferential tests (McNemar, accuracy difference, and F1 difference for each of three baselines). The separate family of 21 paired metric-difference intervals uses Bonferroni-adjusted 95% family-wise coverage.

The complete protocol, formulas, assumptions, and limitations are in [docs/METHODOLOGY.md](docs/METHODOLOGY.md) and [docs/STATS_REPORT.md](docs/STATS_REPORT.md).

## Held-out IMDb results

Fine-tuned DistilBERT on the fixed test split (`n = 7,440`, threshold `0.50`):

| Metric | Estimate | 95% confidence interval |
|---|---:|---:|
| Accuracy | 93.24% | 92.65%–93.78% |
| Precision (positive class) | 92.84% | 92.08%–93.62% |
| Recall (positive class) | 93.76% | 92.98%–94.48% |
| F1 (positive class) | 93.30% | 92.71%–93.83% |
| ROC-AUC | 97.66% | 97.36%–97.94% |

Confusion matrix (rows are actual labels, columns are predicted labels):

| | Predicted negative | Predicted positive |
|---|---:|---:|
| Actual negative | 3,436 | 270 |
| Actual positive | 233 | 3,501 |

### Baseline comparison

| Model | Accuracy | F1 |
|---|---:|---:|
| Fine-tuned DistilBERT | 93.24% | 93.30% |
| TF-IDF + Logistic Regression | 90.23% | 90.44% |
| TF-IDF + Naive Bayes | 87.69% | 87.81% |
| TF-IDF + linear SVM | 91.01% | 91.15% |

On this split, the adjusted paired tests report higher DistilBERT accuracy and F1 than each baseline. For Logistic Regression, the estimated differences are **+3.01 percentage points in accuracy** (simultaneous 95% CI: +1.99 to +4.02) and **+2.86 points in F1** (+1.86 to +3.86). These are split-specific results, and the prior inspection of this test split limits confirmatory interpretation.

The report also includes calibration metrics, bootstrap intervals, paired comparisons, error examples, and separate transfer checks. Transfer results are not pooled with IMDb; the Cornell full-review follow-up has automatically derived labels and is explicitly treated as exploratory. See [docs/STATS_REPORT.md](docs/STATS_REPORT.md).

## Run locally

Requirements: Python 3.11+ and `make`.

```bash
git clone https://github.com/TheHien04/Movie-Review-Sentiment-Analysis.git
cd Movie-Review-Sentiment-Analysis
make install
make serve
```

Open <http://127.0.0.1:8000>. The API's local demo prediction does not require an API key. The repository does not include the full dataset or fine-tuned weights. `make serve` can use a configured Hugging Face fallback when local project weights are absent; fallback predictions are **not** the DistilBERT results reported above.

## Reproduce the experiment

The full training and evaluation workflow downloads the source data and base checkpoint as needed. It can take substantial time on CPU.

```bash
make preprocess
make baseline
make train
make select-inference
make evaluate
make sync-docs
```

`make train-fast` is for a smoke run and must not be used to reproduce the reported final scores. Data, trained weights, and generated evaluation artifacts stay local and are excluded from Git. See [SETUP_GUIDE.md](SETUP_GUIDE.md) for dependencies and optional transfer evaluations.

## Repository map

| Path | Purpose |
|---|---|
| `backend/` | Prediction API, model loading, metrics, and statistical routines |
| `scripts/` | Data preparation, baselines, training, and evaluation workflows |
| `notebooks/` | Exploratory analysis and error review |
| `frontend-react/` | Web application and research dashboard |
| `docs/` | Statistical protocol, results, model card, API, setup, and operations notes |

## Further reading

- [Statistical report](docs/STATS_REPORT.md) · [Methodology](docs/METHODOLOGY.md)
- [Model card](docs/MODEL_CARD.md) · [Setup guide](SETUP_GUIDE.md)
- [API reference](docs/API_COMPLETE.md) · [Architecture](docs/ARCHITECTURE.md)

## License and data

The repository's application code is licensed under MIT. The IMDb review data and model weights are separate assets; the code license does not grant rights to those materials. The project is intended for educational and research use unless the relevant data and model rights are independently established. See the [model card](docs/MODEL_CARD.md) and [data notes](data/README.md).
