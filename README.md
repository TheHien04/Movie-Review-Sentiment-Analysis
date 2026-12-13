# CineSentiment

**CineSentiment is an end-to-end statistical machine learning project for binary sentiment classification of English movie reviews.** It compares a fine-tuned DistilBERT classifier with three TF-IDF baselines, quantifies uncertainty on a fixed held-out sample, and provides a web interface for exploring predictions and evaluation results.

> **Scope.** This is a Data Science coursework and research demonstration. It is not a rating system for film quality, and its IMDb test results do not establish expected performance on other review sources or in production.

[![CI](https://github.com/TheHien04/Movie-Review-Sentiment-Analysis/actions/workflows/ci-cd.yml/badge.svg)](https://github.com/TheHien04/Movie-Review-Sentiment-Analysis/actions/workflows/ci-cd.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

## Contents

- [Study summary](#study-summary)
- [Interface](#interface)
- [Dataset and data preparation](#dataset-and-data-preparation)
- [Models and training](#models-and-training)
- [Evaluation design and statistical methods](#evaluation-design-and-statistical-methods)
- [Results](#results)
- [Interpretation and limitations](#interpretation-and-limitations)
- [Application capabilities](#application-capabilities)
- [Reproduce the experiment](#reproduce-the-experiment)
- [Run the application and API](#run-the-application-and-api)
- [Repository guide](#repository-guide)
- [References](#references)

## Study summary

### Problem definition

Given an English movie-review text (x_i), estimate the probability that its sentiment label is positive, (p_i = P(y_i = 1 \mid x_i)), then classify it with a fixed decision threshold. The dataset labels are `0 = negative` and `1 = positive`. The UI sometimes renders these as **Rotten** and **Fresh**; those names are interface labels, not Rotten Tomatoes ratings or judgments of a movie's quality. Neutral sentiment is outside the binary task.

### Research question

On a project-defined, held-out IMDb test split, how does fine-tuned DistilBERT perform compared with TF-IDF + Logistic Regression, TF-IDF + Multinomial Naive Bayes, and TF-IDF + calibrated linear SVM?

The primary outcomes are test accuracy and positive-class F1 at a fixed threshold of `0.50`. Secondary outcomes describe class-specific errors, ranking quality, and probability quality. Models are compared on the same test reviews, so the comparisons are paired.

For each baseline, the analysis tests:

- **McNemar:** \(H_0\), equal marginal error rates on paired reviews; \(H_1\), different error rates [4].
- **Accuracy:** \(H_0\), the paired difference in accuracy is zero; \(H_1\), the difference is non-zero.
- **F1:** \(H_0\), the paired difference in positive-class F1 is zero; \(H_1\), the difference is non-zero.

All tests are two-sided. The family-wise Type I error rate is controlled at \(\alpha = 0.05\) using Bonferroni adjustment across the nine inferential tests. The study is observational evaluation of a benchmark dataset; it does not support causal claims about architecture or user outcomes.

### Experiment flow

```mermaid
flowchart LR
    A[IMDb source<br/>50,000 reviews] --> B[HTML cleanup<br/>normalized deduplication]
    B --> C[Stratified split<br/>70% train / 15% validation / 15% test]
    C --> D[Train split<br/>DistilBERT + 3 TF-IDF baselines]
    D --> E[Validation split<br/>checkpoint and inference policy selection]
    E --> F[Freeze models and threshold<br/>positive if P ≥ 0.50]
    F --> G[Test split<br/>metrics, bootstrap CIs, paired tests]
    G --> H[Evaluation artifact<br/>dashboard and report]
```

The test split is reserved for reporting and fixed paired comparisons in the current pipeline. However, earlier repository versions already contained results from this split. Therefore, the present results are a **reanalysis of previously inspected data**, not blind confirmatory evidence. Confirmatory evaluation needs a new untouched test set.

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

The interface is a way to inspect the model and saved evaluation artifacts. A dashboard chart is not an additional experiment, and a prediction for an individual review is not a statistical test.

## Dataset and data preparation

### Source and version

- **Dataset:** [`stanfordnlp/imdb`](https://huggingface.co/datasets/stanfordnlp/imdb/tree/e6281661ce1c48d982bc483cf8a173c1bbeb5d31), loaded at revision `e6281661ce1c48d982bc483cf8a173c1bbeb5d31` [1, 2].
- **Source rows:** 50,000 labeled English movie reviews across the upstream train and test partitions.
- **Unused source data:** the upstream unlabeled partition is not included in this supervised experiment.
- **Project split:** the preprocessing script concatenates those source partitions, cleans and deduplicates the reviews, then creates its own stratified 70/15/15 train/validation/test split. The test set in this report is therefore **not the untouched upstream IMDb test partition**.
- **Target:** binary sentiment, `0 = negative`, `1 = positive`.
- **Schema:** `text` contains the review; `label` contains the integer target. Rows with missing text or labels are rejected by preprocessing.

### Cleaning and split construction

1. Remove HTML tags using the project's `<.*?>` cleanup rule.
2. Build a duplicate key by case-folding text and collapsing consecutive whitespace. Remove repeated normalized review text; fail if duplicate text has conflicting labels.
3. Split each class independently using seed `42`, then shuffle each combined partition. Assert that normalized review text does not cross split boundaries.
4. Save the CSVs and a `data_manifest.json` containing the dataset revision, split counts, labels, file hashes, preprocessing-code hash, and runtime versions.

This procedure removes 419 duplicate rows from the 50,000 source records, leaving 49,581 reviews. It removes exact normalized duplicates only; it does not attempt semantic or paraphrase deduplication.

| Partition | Share | Rows | Negative (`0`) | Positive (`1`) | Intended use |
|---|---:|---:|---:|---:|---|
| Train | 70% | 34,705 | 17,287 | 17,418 | Fit model parameters |
| Validation | 15% | 7,436 | 3,704 | Select checkpoint and inference policy |
| Test | 15% | 7,440 | 3,706 | Final metrics and paired comparisons |
| **Total** | **100%** | **49,581** | **24,697** | **24,884** | |

The split is close to balanced by design. Reported precision, accuracy, and predictive values should not be assumed to carry over to populations with different sentiment prevalence.

## Models and training

### Primary model: fine-tuned DistilBERT

The primary model starts from `distilbert-base-uncased` at revision `12040accade4e8a0f71eabdb258fecc2e7e948be`, with a two-class sequence-classification head [3]. It is fine-tuned on the training partition using cross-entropy loss.

| Setting | Value |
|---|---|
| Training rows | 34,705 |
| Epochs | 3 |
| Optimizer | AdamW |
| Learning rate | `2e-5` |
| Per-device train/evaluation batch size | 16 |
| Maximum training sequence length | 256 tokens |
| Weight decay | `0.01` |
| Learning-rate schedule | Linear, with 10% warmup |
| Random seed | `42` |
| Checkpoint selection | Highest validation F1; evaluate and save each epoch; no early stopping |

Training evaluation uses single-window truncation. After checkpoint selection, `make select-inference` compares single-window truncation with mean probability over overlapping 256-token windows (stride 128), using validation data only. The selected policy is bound to the model and validation artifacts. In the current run, the window policy was selected; its validation F1 was 93.52%, compared with 92.15% for truncation. These are validation-selection results, not test metrics.

At serving/evaluation time, input is truncated to `MAX_TEXT_LENGTH` (default 10,000 characters), then leading and trailing whitespace is stripped before tokenization. Long reviews are scored with the selected overlapping-window policy. The final class uses the fixed threshold `P(positive) ≥ 0.50`.

### Classical baselines

All baselines use the same train/validation/test partitions and are fitted on the training partition only. TF-IDF uses unigrams and bigrams, `min_df=2`, sublinear term frequency, and up to 50,000 features.

| Model | Classifier details |
|---|---|
| TF-IDF + Logistic Regression | `max_iter=1000`, balanced class weights, seed `42` |
| TF-IDF + Multinomial Naive Bayes | `alpha=1.0` (Laplace smoothing) |
| TF-IDF + calibrated linear SVM | `LinearSVC(max_iter=2000)` with 3-fold probability calibration |

The calibration folds for the SVM are internal to fitting the baseline on the training partition; the held-out validation and test partitions are not used to fit its vectorizer or classifier.

## Evaluation design and statistical methods

### Metrics

Let `TP`, `TN`, `FP`, and `FN` refer to positive class `1` and negative class `0`. Threshold metrics below use \(\hat{y}=1\) when \(P(y=1) \ge 0.50\).

| Metric | Definition / interpretation |
|---|---|
| Accuracy | `(TP + TN) / n`; fraction of all reviews classified correctly |
| Precision (positive class) | `TP / (TP + FP)`; fraction of predicted-positive reviews that are positive |
| Recall / sensitivity (positive class) | `TP / (TP + FN)`; fraction of positive reviews recovered |
| Specificity (negative class) | `TN / (TN + FP)`; fraction of negative reviews recovered |
| F1 (positive class) | Harmonic mean of positive-class precision and recall |
| ROC-AUC | Threshold-independent ranking discrimination; probability a random positive is ranked above a random negative, with tie handling |
| Average precision | Summary of the precision–recall curve; depends on class prevalence |
| Brier score | Mean squared error of predicted positive probabilities; lower is better |
| Log loss | Negative log-likelihood of the observed labels; strongly penalizes confident errors |
| ECE | Weighted absolute gap between mean `P(positive)` and observed positive-label frequency across 10 equal-width probability bins; lower is better but bin-dependent |

Brier score and log loss are proper probability scores, but neither isolates calibration from all other aspects of probabilistic prediction. This implementation's ECE bins positive-class probabilities and compares each bin's average probability with its empirical positive-label rate; it is an approximate, bin-sensitive calibration summary and should be reported with its binning rule.

### Confidence intervals

Single-model 95% intervals use a class-stratified percentile bootstrap [5] with 2,000 resamples and seed `42`, keeping the test split's class counts fixed:

- For accuracy, precision, recall, and F1, the implementation resamples correct/error outcomes within each true class to form bootstrap confusion counts.
- For ROC-AUC, average precision, Brier score, log loss, and ECE, it resamples held-out rows within each true class and recomputes the score.
- Percentile endpoints are the 2.5th and 97.5th percentiles.

These intervals quantify sampling uncertainty conditional on this fitted checkpoint, this test split, and its class counts. They do **not** measure variation across retraining seeds, different data partitions, or changed deployment prevalence. Resampling treats reviews as independent sampling units; the source table does not provide reviewer or film identifiers for cluster-aware uncertainty estimation.

### Paired model comparisons

Each baseline and DistilBERT predict the same test reviews. The comparison therefore preserves within-review pairing:

- **McNemar's test:** two-sided test of equal paired error rates [4]. Use the exact binomial version when there are fewer than 25 discordant pairs; otherwise use a continuity-corrected \(\chi^2\) approximation.
- **Metric differences:** calculate \(\Delta = \text{DistilBERT} - \text{baseline}\) for accuracy and F1 using 20,000 paired, class-stratified bootstrap resamples and a two-sided null-centered test.
- **P-value family:** adjust the 9 tests (3 baselines × McNemar, accuracy difference, F1 difference) with Bonferroni at family-wise \(\alpha=0.05\).
- **Probability-score interval family:** calculate paired differences for accuracy, F1, ROC-AUC, average precision, Brier, log loss, and ECE (3 baselines × 7 metrics). Their 21 intervals use Bonferroni-adjusted 95% family-wise coverage and 20,000 resamples. This is a separate interval family; it adds no hypothesis tests to the nine-test p-value family.

A statistically significant difference on this split is not proof of practical importance or broad generalization. A non-significant result would not establish equivalence; equivalence requires a pre-specified margin and a dedicated equivalence test.

## Results

The snapshot below comes from the evaluation report generated on **13 December 2026**. The report and figures are synchronized from the local `artifacts/results/evaluation.json`; generated datasets, checkpoints, and evaluation files are not committed to Git.

### Primary IMDb test results

Fine-tuned DistilBERT on the project-defined held-out test split (`n=7,440`, threshold `0.50`):

| Metric | Estimate | 95% bootstrap CI |
|---|---:|---:|
| Accuracy | 93.24% | 92.65%–93.78% |
| Precision (positive class) | 92.84% | 92.08%–93.62% |
| Recall / sensitivity (positive class) | 93.76% | 92.98%–94.48% |
| Specificity (negative class) | 92.71% | — |
| F1 (positive class) | 93.30% | 92.71%–93.83% |
| ROC-AUC | 97.66% | 97.36%–97.94% |
| Average precision | 97.54% | 97.14%–97.89% |
| Brier score | 0.0577 | 0.0533–0.0625 |
| Log loss | 0.2411 | 0.2211–0.2629 |
| ECE (10 equal-width bins) | 0.0373 | 0.0332–0.0433 |

Specificity is shown as a point estimate from the confusion matrix; the saved headline CI table does not currently provide a specificity interval.

#### Confusion matrix

Rows are observed labels and columns are model predictions. Counts sum to the 7,440 test reviews.

| Actual / predicted | Negative (`0`) | Positive (`1`) | Actual total |
|---|---:|---:|---:|
| Negative (`0`) | 3,436 (TN) | 270 (FP) | 3,706 |
| Positive (`1`) | 233 (FN) | 3,501 (TP) | 3,734 |
| **Predicted total** | **3,669** | **3,771** | **7,440** |

### Baseline point estimates

| Model | Accuracy | Positive-class F1 |
|---|---:|---:|
| Fine-tuned DistilBERT | 93.24% | 93.30% |
| TF-IDF + Logistic Regression | 90.23% | 90.44% |
| TF-IDF + Multinomial Naive Bayes | 87.69% | 87.81% |
| TF-IDF + calibrated linear SVM | 91.01% | 91.15% |

### Paired differences and adjusted inference

The intervals below are family-wise adjusted 95% CIs for \(\Delta = \text{DistilBERT} - \text{baseline}\). All values are percentage points (pp). The bootstrap p-values are Bonferroni-adjusted within the nine-test inferential family; the McNemar column is its adjusted p-value.

| Baseline | Δ accuracy (FW 95% CI) | Adjusted p | Δ F1 (FW 95% CI) | Adjusted p | McNemar adjusted p |
|---|---:|---:|---:|---:|---:|
| TF-IDF + Logistic Regression | +3.01 pp (+1.99, +4.02) | 0.0004 | +2.86 pp (+1.86, +3.86) | 0.0004 | <0.0001 |
| TF-IDF + Multinomial Naive Bayes | +5.55 pp (+4.37, +6.75) | 0.0004 | +5.49 pp (+4.31, +6.68) | 0.0004 | <0.0001 |
| TF-IDF + calibrated linear SVM | +2.23 pp (+1.22, +3.25) | 0.0004 | +2.15 pp (+1.16, +3.14) | 0.0004 | <0.0001 |

For McNemar's test, `b` counts reviews where DistilBERT is correct and the baseline is wrong; `c` counts reviews where the baseline is correct and DistilBERT is wrong. The `b / c` counts are `442 / 218` for Logistic Regression, `639 / 226` for Naive Bayes, and `397 / 231` for SVM. The corresponding discordant-pair odds ratios (`b / c`) are 2.028, 2.827, and 1.719. These results reject the corresponding null hypotheses within the stated family on this dataset split. They do not establish universal superiority.

### Secondary transfer checks

Transfer results are reported separately and are not pooled with IMDb metrics.

| Evaluation corpus | Sample | DistilBERT accuracy | DistilBERT F1 | Interpretation |
|---|---:|---:|---:|---|
| Cornell Rotten Tomatoes test snippets | 1,066 short snippets | 82.08% | 82.43% (95% CI: 80.14%–84.76%) | Secondary domain-transfer check; not the primary full-review benchmark |
| Cornell polarity v2.0 full documents | 2,000 reviews | 93.95% (95% CI: 92.85%–95.00%) | 93.90% (95% CI: 92.78%–94.98%) | Exploratory follow-up; labels were automatically derived from ratings and may retain rating expressions in the text |

The full-document Cornell result is not blind confirmation: an earlier truncation-only score was inspected before the validation-selected windowing follow-up. See [docs/STATS_REPORT.md](docs/STATS_REPORT.md) for baseline transfer scores, comparison intervals, overlap checks, and detailed caveats.

## Interpretation and limitations

1. **Previously inspected test split.** Earlier repository versions already contained IMDb test results. The current report is a reanalysis, not a confirmatory holdout evaluation.
2. **One primary dataset and one split.** The bootstrap intervals do not quantify data-partition or retraining-seed variability. A seed-sensitivity utility exists, but it is a separate descriptive analysis.
3. **Balanced benchmark prevalence.** Precision, accuracy, and predictive values may change when positive/negative prevalence changes. The test set does not represent every movie-review source.
4. **Narrow task scope.** English IMDb reviews and two-class labels do not cover neutral sentiment, sarcasm, other languages, short social posts, or arbitrary text domains.
5. **Validation-selected inference policy.** The final service averages overlapping windows, while fine-tuning used 256-token truncated inputs. This policy was selected on validation and increases inference computation for long reviews.
6. **Transfer-label limitations.** Cornell full-document labels are rating-derived, not independently adjudicated sentiment labels. The two Cornell evaluations are not substitutes for representative new data.
7. **Calibration summaries.** ECE depends on binning; Brier and log loss combine multiple properties of probabilistic forecasts. Read them alongside reliability plots and class-specific errors.
8. **No deployment monitoring claim.** The dashboard can inspect a manually imported, human-labeled cohort locally. It does not collect production labels or automatically establish population drift.
9. **No causal explanation claim.** Token attribution or word highlighting is diagnostic and does not prove that highlighted words caused a prediction.
10. **Artifacts are local.** The repository does not include the full dataset, fine-tuned weights, or generated reports. Reproduction requires downloads and compute; the development fallback model is different from the reported fine-tuned checkpoint.

## Application capabilities

- **Single-review analysis:** submit text and inspect sentiment and class probabilities.
- **Voice input:** browser speech-to-text where the browser supports the Web Speech API; this only transcribes input and does not change the statistical model.
- **CSV batch analysis:** upload a CSV with a non-empty `text` column, view processing progress, filter the result table, and export predictions.
- **Review comparison:** run two reviews through the same model and view their outputs side by side. This is a product comparison, not an inferential comparison between population groups.
- **Model research:** inspect saved evaluation metrics, confusion counts, confidence intervals, calibration, class errors, threshold curves, and the validation risk–coverage curve.
- **Manual cohort review:** import a human-labeled CSV in the browser to inspect metrics against a saved reference. The sample may be user-selected and biased; PSI is bin-dependent and is not an automatic drift alert.
- **Prediction API:** call the local Flask prediction endpoint with JSON or upload a CSV batch. Local coursework inference does not require an API key.

## Reproduce the experiment

### Requirements

- Python 3.11 or newer; `make`.
- Node.js and npm to build the React workspace at `/modern/`.
- Network access on first data/model download.
- Storage for the full IMDb data, model checkpoint, baselines, and generated artifacts.
- A GPU is recommended for practical full DistilBERT training time; CPU training is supported but can take hours.

### Setup and complete run

```bash
git clone https://github.com/TheHien04/Movie-Review-Sentiment-Analysis.git
cd Movie-Review-Sentiment-Analysis
make install
make preprocess
make baseline
make train
make select-inference
make evaluate
make sync-docs
```

Build the React workspace for the modern UI:

```bash
make frontend-react-build
```

| Command | Output / role |
|---|---|
| `make install` | Create `venv/` and install project, training, API, notebook, and development dependencies |
| `make preprocess` | Download the pinned IMDb revision, clean/deduplicate, create splits and data manifest |
| `make baseline` | Fit the three fixed TF-IDF baselines on train only |
| `make train` | Fine-tune DistilBERT on train and select the checkpoint by validation F1 |
| `make select-inference` | Compare truncation and window averaging on validation only; save the chosen policy |
| `make evaluate` | Score frozen models, write test metrics/CIs/paired tests and descriptive error summaries |
| `make sync-docs` | Synchronize generated metric tables into the statistical report |

`make train-fast` is a smoke/demo run and must not be used to reproduce the reported final scores. Optional transfer evaluations are `make evaluate-external` and `make evaluate-full-external`. `make seed-sensitivity` is available for descriptive training-seed comparisons; it is separate from the fixed-checkpoint bootstrap intervals above.

Generated files are written under `data/raw/`, `data/external/`, `sentiment_model/`, and `artifacts/results/`. They are excluded from Git. `data/raw/data_manifest.json` and model/evaluation manifests record hashes and pinned revisions so a run can verify its inputs. For a release consistency check, run `make release-check` after creating the local artifacts.

### What is and is not reproduced

The complete workflow regenerates the experiment from the pinned dataset and base model revisions, subject to the recorded code and dependency environment. Exact numerical reproduction can still vary with hardware, library versions, and nondeterministic GPU kernels; the manifest records relevant runtime versions and hashes. The saved bootstrap intervals quantify sample uncertainty for one fitted model, not this computational variation.

## Run the application and API

Start the development application after installation:

```bash
make serve
```

Open <http://127.0.0.1:8000>. If local fine-tuned weights are unavailable, the development server may use the configured Hugging Face fallback. Those fallback predictions are not the DistilBERT results shown in this README. No API key is required for local coursework prediction.

The root URL serves the landing page. Build the React client with `make frontend-react-build`, then open <http://127.0.0.1:8000/modern/> for the Analyze, Batch, Compare, and Model Research workspace.

Example request:

```bash
curl -X POST http://127.0.0.1:8000/api/predict \
  -H 'Content-Type: application/json' \
  -d '{"text":"A thoughtful story with warm performances and a memorable ending."}'
```

The response includes the predicted label, positive and negative probabilities, model source, model revision, and detected language fields. For CSV batch prediction, send a `multipart/form-data` file containing a `text` column. See [docs/API_COMPLETE.md](docs/API_COMPLETE.md) for the endpoint contract and limits.

## Repository guide

| Path | Purpose |
|---|---|
| `backend/` | Flask/FastAPI routes, inference, evaluation metrics, bootstrap and paired statistical routines |
| `scripts/data_preprocessing.py` | Pinned dataset loading, cleaning, deduplication, split creation, and manifest |
| `scripts/baseline_tfidf.py` | Train-only classical baseline pipelines |
| `scripts/model_training.py` | DistilBERT fine-tuning and validation checkpoint selection |
| `scripts/select_inference_policy.py` | Validation-only long-review inference-policy selection |
| `scripts/evaluate_model.py` | Frozen test evaluation, uncertainty intervals, paired comparisons, and report artifact |
| `notebooks/` | EDA, validation error review, model comparison, and exploratory LLM baseline |
| `frontend-react/` | React application, analysis tools, and model-research dashboard |
| `docs/` | Canonical methodology, generated statistics report, model card, setup, API, and architecture details |
| `data/`, `sentiment_model/`, `artifacts/` | Local generated data, weights, and evaluation artifacts; not committed |

## Further documentation

- [Statistical methodology](docs/METHODOLOGY.md) · [Full statistical report](docs/STATS_REPORT.md)
- [Model card](docs/MODEL_CARD.md) · [Data notes](data/README.md)
- [Setup guide](SETUP_GUIDE.md) · [API reference](docs/API_COMPLETE.md)
- [Architecture](docs/ARCHITECTURE.md) · [Privacy notice](docs/PRIVACY.md)

## References

1. Maas, R. E., Daly, R. E., Pham, P. T., Huang, D., Ng, A. Y., & Potts, C. (2011). [Learning Word Vectors for Sentiment Analysis](https://aclanthology.org/P11-1015/). *Proceedings of ACL-HLT 2011*, 142–150.
2. Hugging Face Datasets. [`stanfordnlp/imdb`, pinned dataset revision](https://huggingface.co/datasets/stanfordnlp/imdb/tree/e6281661ce1c48d982bc483cf8a173c1bbeb5d31). Dataset card identifies the binary labels as `neg` (0) and `pos` (1).
3. Sanh, V., Debut, L., Chaumond, J., & Wolf, T. (2019). [DistilBERT, a distilled version of BERT: smaller, faster, cheaper and lighter](https://arxiv.org/abs/1910.01108). arXiv:1910.01108.
4. McNemar, Q. (1947). [Note on the sampling error of the difference between correlated proportions or percentages](https://doi.org/10.1007/BF02295996). *Psychometrika, 12*(2), 153–157.
5. Efron, B. (1979). [Bootstrap methods: Another look at the jackknife](https://doi.org/10.1214/aos/1176344552). *The Annals of Statistics, 7*(1), 1–26.

## License and data use

The repository's application code is licensed under MIT. That license does not apply to the IMDb review text, Hugging Face base checkpoint, or locally generated fine-tuned weights. Review the [model card](docs/MODEL_CARD.md) and [data notes](data/README.md) before redistributing data or model artifacts.
