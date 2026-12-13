# Coursework readiness — CineSentiment

**Version:** 2.3.0 · **Scope:** IMDB sentiment classification and statistical evaluation

## Reproduction pipeline

```bash
make install
make preprocess
make baseline
make train
make select-inference
make evaluate
make evaluate-external
make evaluate-full-external
make sync-docs
make serve
```

`make evaluate` writes primary IMDb metrics, paired comparisons, ROC/PR/calibration curves, and test error examples. `make select-inference` binds the inference strategy to the model and validation hashes before any test scoring. The test set is not used during fitting, inference-policy selection, or threshold selection.

## Coursework evidence

| Requirement | Evidence |
|---|---|
| Research question and protocol | `docs/STATS_REPORT.md`, `docs/METHODOLOGY.md` |
| Test metrics and 95% intervals | `artifacts/results/evaluation.json`, `docs/STATS_REPORT.md` |
| Confusion matrix and derived rates | Evaluation artifact and Statistics page |
| TF-IDF comparison and paired tests | `evaluation.json` → `baselines` and `hypothesis_tests` |
| Error analysis | `artifacts/results/error_analysis_test.csv` |
| EDA | `notebooks/01_eda_imdb.ipynb` |
| Qualitative error discussion | `notebooks/02_error_analysis.ipynb` |

## Before presenting

- Generate a fresh artifact after the final model and baseline are fixed.
- Check that the report was synchronized from that artifact.
- Cite test results only from the generated artifact.
- Describe a non-significant result as insufficient evidence of a difference, not proof of equivalence.
- Describe the primary evidence as one IMDb dataset and one split. Report the Rotten Tomatoes snippets and Cornell full-document archive separately; the latter has rating-derived labels and a post-hoc windowing follow-up caveat.
- Disclose that earlier repository versions contained test metrics; this same-split rerun is a reanalysis, not a blind confirmatory test.

## Workspace status at last review

The full three-epoch DistilBERT run, validation-only window-policy selection, and all three evaluation reports completed on 2026-12-12. The primary artifact covers 7,440 deduplicated IMDb reviews; transfer reports cover 1,066 Cornell snippets and 2,000 Cornell full-document reviews. Both external reports record zero exact overlap against every IMDb split. `make release-check` passed after all reports were generated. Earlier repository versions contained IMDb test metrics; the primary rerun is a reanalysis. The full-review report also follows inspection of an initial truncation-only score before validation selected window averaging, so it is follow-up transfer evidence, not blind confirmation. See [SETUP_GUIDE.md](../SETUP_GUIDE.md) for the measured results and reproduction commands.

The repository also includes optional API and deployment components. They are supplementary to the coursework experiment and should not displace the statistical method and result in the presentation.
