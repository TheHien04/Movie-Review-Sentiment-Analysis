# Defense notes: results and limitations

Use the numbers from `artifacts/results/evaluation.json` after the final evaluation. Do not reuse values from an earlier run.

## Suggested wording

> "We select the DistilBERT checkpoint and long-review inference policy using validation F1, and use a fixed 0.5 threshold for final scoring. On IMDb test we compare the frozen model with TF-IDF baselines using McNemar and paired stratified bootstrap intervals. We also report separate Cornell snippet and full-document transfer checks. The full-review follow-up is exploratory because an initial truncation-only score was inspected before windowing was selected on validation."

Fill in the estimate, 95% interval, discordant counts, p-values, and adjusted significance from the generated report.

## Limitations to state

1. The evidence comes from one fixed split of one English movie-review dataset.
2. A balanced dataset does not establish performance at other real-world sentiment prevalences.
3. A single hold-out split does not describe variation across data partitions or random training seeds.
4. Input-gradient token saliency is an attribution heuristic, not a causal explanation.
5. A failure to reject a difference is not an equivalence result; equivalence needs a justified margin and a dedicated test.
6. Earlier repository versions contained test metrics. Re-running the same split is a reanalysis, not a blind confirmatory evaluation; use a new untouched holdout or external set for confirmatory claims.
7. Cornell polarity v2.0 labels were automatically derived from ratings; other rating expressions may remain in text. The full-review windowing follow-up is not blind confirmation.

## Why keep DistilBERT?

Describe only project requirements supported by the implementation (contextual representation, token attribution, or transfer). Do not justify it as the statistically superior model unless the corrected comparison supports that claim.
