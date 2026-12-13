# Statistical & ML Methodology

> **CineSentiment** — Binary Sentiment Classification on IMDB Movie Reviews  
> Capstone-level documentation for Data Science coursework.  
> Theory-to-artefact diagrams: [THEORY.md](THEORY.md) (Figures T.1–T.16).

---

## 1. Problem Statement

Movie reviews posted online carry implicit sentiment that can be quantified.
We frame the task as **binary classification**: given a review text \(x\), predict
a label \(y \in \{0, 1\}\) where 0 = *negative* and 1 = *positive*.

**Research questions:**

1. Can a fine-tuned transformer (DistilBERT) significantly outperform classical
   ML baselines (TF-IDF + Logistic Regression, Naive Bayes, SVM) on held-out
   test data?
2. Which hyperparameters (sequence length, learning rate, training epochs) have
   the largest effect on model performance (ablation study)?
3. How well-calibrated are the predicted probabilities, and do the two model
   families differ in calibration quality?

## 2. Related Work

Background for the **task** (movie-review sentiment). Methods follow the Stanford / MIT / Harvard / Oxford / Cambridge ML syllabus, not a long paper list.

| Topic | Role here |
|-------|-----------|
| IMDB labelled reviews | Source dataset (`datasets.load_dataset("stanfordnlp/imdb")`) |
| BERT-family encoders | DistilBERT fine-tune (CS224N / 6.S191) |
| Classical text classifiers | TF-IDF + logistic / NB / SVM (CS229 / 6.036) |
| Opinion mining as a task | Binary Fresh / Rotten |

Live explainability is **input × gradient** (CS231N-style saliency), not LIME/SHAP.

## 3. Data Protocol

| Split | Share (per class) | File | Purpose |
|-------|-------------------|------|---------|
| Train | 70 % | `data/raw/train.csv` | Fit model parameters only |
| Validation | 15 % | `data/raw/val.csv` | Select the best checkpoint by F1; inspect validation metrics |
| Test | 15 % | `data/raw/test.csv` | Final reporting and fixed paired comparisons; not used for model or threshold selection in the current pipeline |

- **Source:** IMDb via Hugging Face [`stanfordnlp/imdb`](https://huggingface.co/datasets/stanfordnlp/imdb), pinned to revision `e6281661ce1c48d982bc483cf8a173c1bbeb5d31` in `scripts/data_preprocessing.py`.
- **Preprocessing:** HTML tag removal, exact normalized duplicate removal, then stratified split by label (`scripts/data_preprocessing.py`, seed = 42). The 50,000 source rows produce 49,581 unique rows; the split sizes are 34,705 / 7,436 / 7,440.
- **Class balance:** The source is balanced; duplicate removal leaves the split near-balanced. Exact class counts are recorded in `data/raw/data_manifest.json`.
- **No mock metrics** in the API: endpoints return HTTP 404/503 when data or weights are missing.
- Earlier repository versions contained test metrics. Re-evaluating this same split is therefore a reanalysis, not a blind confirmatory test; confirmatory claims require a new untouched holdout or external dataset.

### 3.1 Exploratory Data Analysis

Three Jupyter notebooks support the written report (`make notebooks` exports HTML):

| Notebook | Content |
|----------|---------|
| `01_eda_imdb.ipynb` | Training-only class balance, text/token length, vocabulary, word clouds, Jaccard overlap, data quality |
| `02_error_analysis.ipynb` | Validation FP/FN patterns, confidence on errors, exploratory examples |
| `03_model_comparison.ipynb` | Validation comparison for DistilBERT, TF-IDF, and optional LoRA; final test inference is summarized from the evaluation artifact |

`01_eda_imdb.ipynb` specifically provides:

- Class-distribution and text-exploration charts using the training split only
- Text-length and word-count distributions by class
- Token-length analysis (showing truncation impact at 256 tokens)
- Top unigrams and bigrams per class
- Word clouds for positive / negative reviews
- Vocabulary overlap (Jaccard similarity)
- Data-quality checks (missing values, duplicates)

## 4. Models

### 4.1 Primary: DistilBERT

- **Architecture:** `distilbert-base-uncased` + sequence classification head (2 labels), initialized from pinned revision `12040accade4e8a0f71eabdb258fecc2e7e948be`. Overrides through `BASE_MODEL_REVISION` must also be full commit SHAs.
- **Loss:** Cross-entropy on training labels.
- **Input contract:** Training uses 256-token inputs. At inference, API and offline evaluation first truncate each review to the configured `MAX_TEXT_LENGTH` character limit (default 10,000), then strip leading and trailing whitespace. A validation-only selector chooses single-window truncation or mean probabilities across overlapping 256-token windows (current stride: 128); the selected policy is reused by evaluation and the API.
- **Decision rule:** \(\hat{y} = \mathbb{1}[P(y{=}1) \geq \tau]\), default \(\tau = 0.5\).
- **Optimizer:** AdamW, weight decay 0.01, linear scheduler with 10% warmup.

### 4.2 Baselines (identical splits, same pre-processing)

| Model | Key parameters |
|-------|---------------|
| TF-IDF + Logistic Regression | `max_features=50 000`, `ngram_range=(1,2)`, `sublinear_tf`, balanced class weight |
| TF-IDF + Multinomial Naive Bayes | `alpha=1.0` (Laplace smoothing) |
| TF-IDF + Linear SVM | `CalibratedClassifierCV(LinearSVC, cv=3)` for probability estimates |

`scripts/baseline_tfidf.py` fits each baseline on train only. `scripts/evaluate_model.py` evaluates all frozen models on validation and test and writes `baselines.*` into the evaluation artifact.

After the best checkpoint is frozen, `make select-inference` compares single-window truncation with the mean probability over overlapping 256-token windows (stride 128) on validation only. Both candidates use the API character cap and whitespace cleanup. It chooses the strategy with higher validation F1; exact ties keep the lower-cost single window. The resulting policy is bound to the model, validation-file hashes, and input preprocessing contract; serving falls back to single-window inference if that contract is stale, while evaluation refuses to use a stale policy. The final test set is not used to choose this inference policy.

### 4.3 External transfer evaluation

`make evaluate-external` runs the frozen IMDb-trained models on only the test partition of the Cornell Rotten Tomatoes sentence-polarity corpus. The Hub dataset is pinned to revision `aa13bc287fa6fcab6daf52f0dfb9994269ffea28`; the test partition contains 1,066 processed snippets, while the original corpus has 5,331 positive and 5,331 negative snippets. [Cornell's distribution page](https://www.cs.cornell.edu/people/pabo/movie-review-data/) identifies the corpus and its version; the [Hugging Face dataset card](https://huggingface.co/datasets/cornell-movie-review-data/rotten_tomatoes) documents the current split sizes.

This is a secondary transfer check, not part of the primary IMDb result. The script scores only the external test partition; it does not use external train or validation examples or tune a threshold. It checks for exact text overlap with every IMDb split and writes a separate `artifacts/results/external_evaluation_rotten_tomatoes.json`. It stores hashes and aggregate metrics, not review text. The Hub currently lists the dataset license as unknown, so the repository does not bundle the corpus or its text.

### 4.4 Full-document archive transfer check

`make evaluate-full-external` evaluates the frozen models on Cornell polarity v2.0: 2,000 processed full-document reviews, balanced 1,000/1,000. Cornell's [distribution page](https://www.cs.cornell.edu/people/pabo/movie-review-data/) and [v2.0 README](https://www.cs.cornell.edu/people/pabo/movie-review-data/poldata.README.2.0.txt) identify the corpus; the README describes its source as the IMDb archive of rec.arts.movies.reviews and cites [Pang and Lee (ACL 2004)](https://www.cs.cornell.edu/home/llee/papers/cutsent.home.html). The downloader verifies the official archive against a pinned SHA-256; raw review text stays local and is excluded from git.

This is external transfer evidence, not a replacement for the primary IMDb result. Labels were assigned by an automatic rating extraction/classification system rather than independent manual sentiment annotation; Cornell warns that rating expressions other than the one used to assign a label may remain in a review. The selected inference policy averages probabilities over every overlapping window and checks exact document overlap against each IMDb split. The archive result is kept separate from both other reports. During this development run, truncation-only results were inspected before windowing was selected on IMDb validation, so the updated archive score is a follow-up analysis, not blind confirmation.

## 5. Evaluation Metrics

On a held-out split with true labels \(y_i\) and predicted labels \(\hat{y}_i\):

| Metric | Definition |
|--------|-----------|
| Accuracy | \(\frac{TP + TN}{TP + TN + FP + FN}\) |
| Precision | \(\frac{TP}{TP + FP}\) |
| Recall | \(\frac{TP}{TP + FN}\) |
| F1 | Harmonic mean of precision and recall |
| ROC-AUC | Area under ROC curve |
| Brier Score | Mean squared error of probability estimates |
| ECE | Expected Calibration Error (10 bins) |
| Confusion matrix | Counts for \((y, \hat{y}) \in \{0,1\}^2\) |

`zero_division=0` when a class is never predicted (reported honestly).

### 5.1 Bootstrap Confidence Intervals

- **Method:** Class-stratified percentile bootstrap (2,000 resamples, seed = 42), keeping the observed class counts fixed.
- **Operating-point metrics:** resample the observed correct/incorrect outcomes within each true class to estimate uncertainty in accuracy, precision, recall, and F1 at the fixed 0.5 threshold.
- **Ranking and probability scores:** resample held-out rows within each true class for ROC-AUC, average precision, Brier score, log loss, and 10-bin ECE. Both classes therefore occur in every replicate, while each replicate retains the test split's class balance.
- **Interpretation:** these are conditional intervals for a fixed trained model on this evaluation sample. They do not include variation from retraining, a different split, or a changed deployment prevalence. ECE is tied to the stated 10 equal-width bins.
- **Implementation:** `backend/evaluation.py` supplies the metrics and bootstrap routines; `scripts/evaluate_model.py` writes the primary report. The API's on-demand threshold-metric interval uses the lighter operating-point routine.

### 5.2 Calibration

- Reliability diagram (10 bins) comparing predicted probability vs. observed frequency.
- Brier score and ECE reported alongside discrimination metrics.
- Generated by `scripts/evaluate_model.py`.
- Brier score and log loss are proper probability scores, not pure measures of calibration on their own. ECE is reported with its fixed binning rule because changing the number or width of bins can change its estimate.

### 5.3 Evaluation practice references

- [scikit-learn: tuning the decision threshold](https://scikit-learn.org/stable/modules/classification_threshold.html) separates probability estimation from the downstream decision rule and warns against tuning on training data. This project freezes the 0.5 decision threshold and selects the inference window strategy on validation only.
- [scikit-learn: probability calibration](https://scikit-learn.org/stable/modules/calibration.html) documents reliability diagrams and explains that Brier/log-loss scores combine calibration, resolution, and outcome uncertainty; the project reports them as probability scores rather than claiming either is a pure calibration statistic.
- [Hugging Face Evaluate: considerations for model evaluation](https://huggingface.co/docs/evaluate/considerations) recommends documenting metric limitations and testing meaningful subsets. This project keeps the IMDb result separate from two transfer corpora and records their annotation and domain limitations.
- [NIST AI RMF, Measure](https://airc.nist.gov/airmf-resources/airmf/5-sec-core/) calls for documented test sets, metrics, and evaluation methods, plus evidence of validity and reliability. Here that maps to pinned data/model revisions, provenance hashes, fixed splits, and reproducible evaluation artifacts; it is guidance, not a certification claim.
- Analysis-workflow reference: Kassis, T., Agarwal, V., He, Y., Patel, D., & Brueckner, A. M. (2026), [Scientific Agent Skills: A Library of Procedural Knowledge for Research Agents](https://doi.org/10.48550/arXiv.2609.00065). It informed the structured analysis and reporting workflow; it is not evidence for this model's measured performance.

## 6. Hypothesis Tests (Paired Model Comparison)

`make evaluate` computes the paired tests in the same final pass that scores the frozen models:

| Test | Purpose |
|------|---------|
| **McNemar's test** | Whether the models make different paired error rates; exact two-sided binomial test for fewer than 25 discordant pairs, otherwise continuity-corrected χ² (α = 0.05) |
| **Bootstrap difference** | Accuracy/F1 difference with a Bonferroni simultaneous paired stratified percentile CI and a null-centered two-sided test (20,000 resamples) |

- Results stored in `evaluation.json` → `hypothesis_tests.test`.
- Each row is evaluated by both models on the same review. The bootstrap resamples paired prediction outcomes within each true-label class, keeping the observed class counts fixed.
- Paired percentile intervals describe DistilBERT-minus-baseline differences in accuracy, F1, ROC-AUC, average precision, Brier, log loss, and 10-bin ECE using the same resampled review indices for each model. The 21 paired difference intervals (3 baselines × 7 metrics) use Bonferroni-adjusted 95% family-wise coverage and 20,000 resamples; they add no p-values to the separate, pre-specified nine-test significance family.
- **Paired effect summaries:** net accuracy difference and the odds ratio for discordant pairs. The paired difference is descriptive; McNemar supplies the significance test.
- **Multiple comparisons:** The fixed family contains 9 tests: McNemar, paired Δ accuracy, and paired Δ F1 for each of three TF-IDF baselines. Bonferroni-adjusted p-values and decisions are stored in `multiple_comparison_correction`.
- A non-significant result is not evidence of equivalence. Equivalence requires a pre-specified practical margin and an equivalence test.

## 7. Ablation Study

`scripts/ablation_study.py` systematically varies one hyperparameter at a time while holding others at default:

| Axis | Values tested | Default |
|------|---------------|---------|
| `max_length` | 64, 128, 256, 512 | 256 |
| `learning_rate` | 1e-5, 2e-5, 5e-5, 1e-4 | 2e-5 |
| `epochs` | 1, 2, 3, 5 | 3 |

Results saved to `artifacts/results/ablation_results.json` and printed as a comparison table.

## 8. Interpretability

### 8.1 Model-Derived: Input × Gradient

The `/api/explain` endpoint computes token-level importance via input × gradient:
1. Forward pass through DistilBERT embeddings
2. Backpropagate gradient of the predicted-class logit
3. Element-wise product of embedding and gradient, summed over hidden dim
4. Normalize by max absolute value

This produces a per-token importance score: positive = pushes toward predicted class, negative = pushes away.

### 8.2 Lexicon Heuristic (Fallback)

When the model is unavailable, the frontend uses a rule-based lexicon (`frontend/explainable-ai.js`) to color words. This is clearly labelled "lexicon heuristic" in the UI and not presented as model output.

## 9. Reproducibility

### 9.1 Commands

```bash
make install          # install all dependencies
make preprocess       # regenerate data/raw from IMDB
make train            # fine-tune DistilBERT
make baseline         # fit all classical baselines on train only
make evaluate         # final metrics, curves, paired tests, and error export
make sync-docs        # refresh the report from evaluation.json
make ablation         # hyperparameter ablation study
make eda              # execute + export EDA notebook
make test             # unit tests
make serve            # launch API server
```

### 9.2 Seeds & Determinism

- All random operations use `seed=42` (NumPy, scikit-learn, PyTorch, HF Trainer).
- Data splits are stratified and deterministic.
- `requirements-lock.txt` (generated via `make lock-deps`) pins exact dependency versions.
- `make seed-sensitivity` trains four additional full-data seeds beside the existing seed 42 checkpoint, stores their weights in the system temporary directory, and scores them on the same held-out test split with the frozen inference policy. It reports mean, sample SD, and range across five runs; these summaries are descriptive, not a well-powered confidence interval over training runs. A full fine-tune takes about 87 minutes per seed on this CPU-only host; use an accelerator for the complete five-run analysis.

## 10. API Honesty

| Endpoint | Data source |
|----------|-------------|
| `/api/dataset-info` | Measured from CSV row counts |
| `/api/metrics` | `artifacts/results/evaluation.json` or live recompute |
| `/api/predict` | Model inference; `confidence` = max class probability |
| `/api/explain` | Input × gradient token importance |
| `/api/model-comparison` | Aggregated from evaluation.json baselines |
| `/health` | `model_is_finetuned`, `model_source` |

## 11. Limitations

1. **Transfer evidence:** Two Cornell corpora are secondary checks; one is short snippets and the full-document archive has automatically rating-derived labels.
2. **Binary classification:** Neutral sentiment is not modelled.
3. **Training/inference context:** Training sees one 256-token span; selected inference averages overlapping windows. This reduces omitted review content but increases compute and changes context coverage between training and serving.
4. **Interpretability:** Input × gradient is a first-order approximation; SHAP or integrated gradients would be more rigorous but computationally expensive for real-time API.
5. **No cross-validation:** Train/val/test split is fixed; k-fold CV would provide variance estimates but is computationally prohibitive for transformer fine-tuning.
6. **Compute constraints:** Ablation study uses a train subset (default 3 000 rows) for practicality.

## 12. References

None required beyond the **course names** in [THEORY.md](THEORY.md) §T.0 (Stanford, MIT, Harvard, Oxford, Cambridge). Dataset: Hugging Face `imdb`. Model card: `distilbert-base-uncased`. Inference: paired test + bootstrap (named McNemar because that is the test).
