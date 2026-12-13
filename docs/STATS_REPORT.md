# Statistical Report — CineSentiment

**Version:** 2.3.0· **Dataset:** IMDB movie reviews · **Primary evidence:** held-out test split

This report separates the fixed experimental protocol from generated results. Numeric claims are synchronized from `artifacts/results/evaluation.json`; do not copy numbers from an earlier run.

> **Artifact freshness:** The primary IMDb and both transfer reports were regenerated on 2026-12-13 with ROC-AUC, average-precision, Brier, log-loss, ECE, and paired difference intervals. The 21 paired metric-gap intervals use 20,000 resamples and Bonferroni-adjusted 95% family-wise coverage. `make release-check` passed against the model, splits, policy, metric implementation, statistical-test implementation, and evaluation scripts. The separate nine-test family retains adjusted inferential p-values. The API, policy selector, and offline evaluators share the 10,000-character cap and whitespace cleanup. In the local IMDb files, 18 validation and 30 test reviews have boundary whitespace; one test review exceeds the character cap. Fourteen of 2,000 Cornell full reviews also exceed the cap.

## Research question

Does fine-tuned DistilBERT generalize to held-out IMDB reviews, and how does it compare with the fixed TF-IDF + logistic regression baseline on the same examples?

## Data and protocol

| Item | Protocol |
|---|---|
| Source | 50,000 labelled English reviews from Hugging Face [`stanfordnlp/imdb`](https://huggingface.co/datasets/stanfordnlp/imdb), pinned to revision `e6281661ce1c48d982bc483cf8a173c1bbeb5d31`; 419 exact normalized duplicate rows removed, leaving 49,581 reviews |
| Cleaning | Remove HTML tags; labels are 0 = negative and 1 = positive |
| Inference input | Apply `MAX_TEXT_LENGTH` (default 10,000 characters), then strip leading and trailing whitespace, matching the API |
| Splits | Stratified 70% train / 15% validation / 15% test after deduplication; 34,705 / 7,436 / 7,440 rows; seed 42 |
| Training | Fit DistilBERT and TF-IDF baselines on train only |
| Model selection | Select DistilBERT checkpoint by validation F1; explore thresholds on validation only |
| Primary decision rule | Predict positive when probability ≥ 0.5; fixed before test evaluation |
| Final evaluation | `make evaluate` scores all frozen models and creates all test summaries in one run |

No model, hyperparameter, or threshold is selected from test results in the current pipeline. The test set supports the final metrics, fixed paired comparisons, and descriptive error examples.

The Model research page includes a held-out error review for the saved test export: false positives and false negatives can be filtered, searched, sorted by model confidence, and downloaded as CSV. Confidence is `max(P(Fresh), P(Rotten))`; it is not the probability that the prediction is correct. The displayed text is capped at the 400-character preview exported by the evaluation script. Treat these cases as descriptive diagnostics, not as a new tuning set or causal explanations.

## Measures and analysis

Accuracy, precision, recall, F1, ROC-AUC, average precision, Brier score, log loss, ECE, and the confusion matrix describe performance. Single-model class-stratified percentile bootstrap uses 2,000 resamples with seed 42. For threshold metrics, it resamples observed error outcomes within each class; for probability scores, it resamples held-out rows within each class. These intervals condition on the fixed model, split, and observed class counts; they do not include training-run or deployment-prevalence uncertainty. Paired model differences use 20,000 resamples and Bonferroni-adjusted 95% family-wise intervals across 21 comparisons (three baselines × accuracy, F1, and five probability scores). McNemar's test compares paired error rates, using an exact binomial test when there are fewer than 25 discordant pairs and a continuity-corrected chi-square approximation otherwise. The separate fixed p-value family has nine tests: McNemar, paired Δ accuracy, and paired Δ F1 for each of the three TF-IDF baselines; report adjusted p-values for family-wise decisions.

Brier score and log loss are proper probability scores, not pure calibration measures. ECE depends on binning, so this report uses 10 equal-width bins and states that choice.

The evaluation artifact also stores a fixed 51-point risk–coverage curve for validation and test. Confidence is `max(P(Fresh), 1 − P(Fresh))`; coverage is the share at or above each confidence cutoff, and selective risk is the error share among retained reviews. The UI uses validation for cutoff exploration; the test curve remains an audit artifact. These are descriptive point estimates without simultaneous intervals and do not promise future selective accuracy. The report stores only aggregate curve points and ten-bin score histograms, not per-review scores or text.

The Model research page can compare a manually imported, human-labeled CSV cohort with the saved validation reference. The import is parsed in the browser and includes sample accuracy (Wilson interval), class prevalence, 10-bin ECE, and PSI for the P(Fresh) distribution using 0.5-count smoothing. Drift comparisons require the exact model artifact revision recorded with each annotation; mismatched revisions suppress score and prediction-share comparisons. PSI depends on binning and has no universal alert cutoff. User-selected review samples may be biased and are not population estimates. This is a local analysis workflow, not automatic production telemetry.

A non-significant test means the evidence is insufficient to conclude that model performance differs. It does **not** demonstrate equivalence. An equivalence claim would need a pre-specified practical margin and an equivalence test.

## Generated results

The table below is regenerated from `evaluation.json` by `make sync-docs` after `make evaluate`.

<!-- AUTO_STATS_START -->

### Primary results: DistilBERT on test

| Metric | Estimate | 95% CI |
|---|---:|---:|
| Accuracy | 93.24% | 92.65%–93.78% |
| F1 | 93.30% | 92.71%–93.83% |
| Precision | 92.84% | 92.08%–93.62% |
| Recall | 93.76% | 92.98%–94.48% |

Test size: **n = 7,440**. Threshold: **0.5**.
Ranking metrics: ROC-AUC: 97.66% (95% CI 97.36%–97.94%); average precision: 97.54% (95% CI 97.14%–97.89%).

| Confusion matrix | Predicted negative | Predicted positive |
|---|---:|---:|
| Actual negative | 3,436 | 270 |
| Actual positive | 233 | 3,501 |

Sensitivity: 93.76%; specificity: 92.71%; balanced accuracy: 93.24%.

### Test metrics by baseline

| Baseline | Accuracy | F1 | Δ accuracy vs DistilBERT | Δ F1 vs DistilBERT |
|---|---:|---:|---:|---:|
| tfidf logistic | 90.23% | 90.44% | +3.01 pp | +2.86 pp |
| tfidf naive bayes | 87.69% | 87.81% | +5.55 pp | +5.49 pp |
| tfidf svm | 91.01% | 91.15% | +2.23 pp | +2.15 pp |

### Paired tests across the fixed baseline family

| Baseline | Test | Estimate / discordances | Simultaneous FW95 CI | Raw p | Adjusted p | Decision |
|---|---|---:|---:|---:|---:|---|
| tfidf logistic | McNemar | b=442, c=218 | — | <0.0001 | <0.0001 | significant |
| tfidf logistic | Paired bootstrap Δ accuracy | +3.01 pp | +1.99 pp–+4.02 pp | <0.0001 | 0.0004 | significant |
| tfidf logistic | Paired bootstrap Δ f1 | +2.86 pp | +1.86 pp–+3.86 pp | <0.0001 | 0.0004 | significant |
| tfidf naive bayes | McNemar | b=639, c=226 | — | <0.0001 | <0.0001 | significant |
| tfidf naive bayes | Paired bootstrap Δ accuracy | +5.55 pp | +4.37 pp–+6.75 pp | <0.0001 | 0.0004 | significant |
| tfidf naive bayes | Paired bootstrap Δ f1 | +5.49 pp | +4.31 pp–+6.68 pp | <0.0001 | 0.0004 | significant |
| tfidf svm | McNemar | b=397, c=231 | — | <0.0001 | <0.0001 | significant |
| tfidf svm | Paired bootstrap Δ accuracy | +2.23 pp | +1.22 pp–+3.25 pp | <0.0001 | 0.0004 | significant |
| tfidf svm | Paired bootstrap Δ f1 | +2.15 pp | +1.16 pp–+3.14 pp | <0.0001 | 0.0004 | significant |

A non-significant result is insufficient evidence of a difference; it does not establish equivalence.
Bonferroni family: **9 tests**.

### Paired probability-score differences (simultaneous intervals)

Δ = DistilBERT − baseline, using the same class-stratified review resamples for both models.
All 21 paired difference intervals (3 baselines × accuracy, F1, and 5 probability scores) use Bonferroni adjustment for 95% family-wise coverage and 20,000 resamples. The table shows the 15 probability-score rows; accuracy/F1 are listed with the paired tests above. These intervals add no p-values to the separate nine-test hypothesis family.

| Baseline | Score | Δ estimate | Simultaneous FW95 CI | Direction |
|---|---|---:|---:|---|
| tfidf logistic | ROC-AUC | +1.15 pp | +0.69 pp–+1.64 pp | higher is better |
| tfidf logistic | Average precision | +1.18 pp | +0.63 pp–+1.75 pp | higher is better |
| tfidf logistic | Brier score | -0.0249 | -0.0308–-0.0190 | lower is better |
| tfidf logistic | Log loss | -0.0480 | -0.0748–-0.0207 | lower is better |
| tfidf logistic | ECE (10 bins) | -0.0557 | -0.0684–-0.0416 | lower is better |
| tfidf naive bayes | ROC-AUC | +2.74 pp | +2.13 pp–+3.38 pp | higher is better |
| tfidf naive bayes | Average precision | +2.85 pp | +2.06 pp–+3.66 pp | higher is better |
| tfidf naive bayes | Brier score | -0.0378 | -0.0443–-0.0315 | lower is better |
| tfidf naive bayes | Log loss | -0.0812 | -0.1088–-0.0525 | lower is better |
| tfidf naive bayes | ECE (10 bins) | -0.0399 | -0.0540–-0.0265 | lower is better |
| tfidf svm | ROC-AUC | +0.82 pp | +0.38 pp–+1.28 pp | higher is better |
| tfidf svm | Average precision | +0.81 pp | +0.27 pp–+1.36 pp | higher is better |
| tfidf svm | Brier score | -0.0100 | -0.0163–-0.0039 | lower is better |
| tfidf svm | Log loss | +0.0125 | -0.0144–+0.0389 | lower is better |
| tfidf svm | ECE (10 bins) | +0.0223 | +0.0094–+0.0335 | lower is better |

Probability scores: Brier score 0.0577 (95% CI 0.0533–0.0625); log loss 0.2411 (95% CI 0.2211–0.2629); ECE (10 equal-width bins) 0.0373 (95% CI 0.0332–0.0433).
Intervals use a class-stratified percentile bootstrap of held-out rows for ranking and probability scores. They quantify test-sample uncertainty, not variation from retraining the model.
<!-- AUTO_STATS_END -->

## Limitations

1. The primary evaluation is one IMDB split. The two external corpora are secondary transfer checks and are reported separately.
2. One fixed hold-out split does not measure variability across independent train/test partitions.
3. The balanced test set reflects the dataset design; precision and predictive values may differ under other class prevalences.
4. Token-level input-gradient attribution is a local saliency method, not a causal explanation.
5. Earlier repository versions contained test metrics. A rerun on the same split is a reanalysis, not a blind confirmatory evaluation; confirmatory inference requires a new untouched holdout or an external dataset.
6. The Cornell Rotten Tomatoes test set contains processed snippets. Its Hub listing does not declare a license; the project does not store its review text.
7. Cornell polarity v2.0 contains archival full-document reviews with labels derived by automatic rating extraction. The source warns that other rating expressions may remain in text. Its first truncation-only score was inspected before the windowing follow-up; the updated score is not blind confirmation.

## External transfer checks

### Cornell Rotten Tomatoes snippets

Run `make evaluate-external` to write `artifacts/results/external_evaluation_rotten_tomatoes.json`. On 1,066 snippets, DistilBERT scored **82.08% accuracy** and **82.43% F1** (95% F1 CI: 80.14%–84.76%) at the fixed 0.5 threshold. This short-snippet result is separate from the primary full-review score.

### Cornell polarity v2.0 full documents

Run `make evaluate-full-external` to write `artifacts/results/external_evaluation_cornell_full_reviews.json`. The pinned archive contains 2,000 full-document reviews (1,000 per label), with zero exact document overlap against the train, validation, or test IMDb splits.

| Model | Accuracy (95% CI) | F1 (95% CI) |
|---|---:|---:|
| DistilBERT | 93.95% (92.85%–95.00%) | 93.90% (92.78%–94.98%) |
| TF-IDF logistic | 90.00% (88.70%–91.30%) | 90.15% (88.85%–91.39%) |
| TF-IDF naive Bayes | 83.90% (82.30%–85.50%) | 85.01% (83.59%–86.40%) |
| TF-IDF SVM | 90.25% (88.90%–91.55%) | 90.29% (88.93%–91.58%) |

Paired tests with the fixed family-wise correction indicate higher DistilBERT accuracy and F1 than all three baselines on this archive. Interpret this as transfer evidence with rating-derived-label caveats, not as a claim about all movie-review domains.

The deployed inference policy averages probabilities across overlapping 256-token windows with stride 128, selected by validation F1; the threshold remains 0.5. Cornell's README says labels were assigned by an automatic rating extraction/classification procedure, not manual annotation, and warns that other rating expressions may remain. The initial truncation-only result was seen during development before selecting windowing on validation, so treat this as follow-up transfer evidence. The raw archive and review text are not committed.

## Reproduction

```bash
make preprocess
make baseline
make train
make select-inference
make evaluate
make evaluate-external
make evaluate-full-external
make sync-docs
```

`make evaluate` requires a fine-tuned checkpoint and trained baseline artifacts. It also exports the test error examples and metrics used by the API and dashboard.
