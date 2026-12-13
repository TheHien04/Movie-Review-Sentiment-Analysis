# Setup and Verification

This guide covers the coursework workflow. The API and deployment integrations are optional; the statistical experiment is the main deliverable.

## Install

```bash
make install
```

Use Python 3.11 or newer. `make install` prefers Python 3.13, then 3.12 and 3.11, and creates `venv/` if it does not already exist. `pyproject.toml` is the dependency source of truth; the install includes the application, tests, training, API, production server, and notebook dependencies. Install the optional MLOps integrations with `make install-integrations`. The project does not commit a virtual environment.

## Rebuild the experiment

The full IMDB data, trained weights, and evaluation outputs are generated locally and are not included in this repository.

```bash
make preprocess   # download IMDB and create stratified train/val/test splits
make baseline     # fit the fixed TF-IDF baselines on train
make train        # fine-tune DistilBERT using train and validation
make select-inference # choose truncation or window averaging on validation only
make evaluate     # score the frozen models once on the held-out test split
make evaluate-external # run a separate transfer check on Rotten Tomatoes
make evaluate-full-external # run the full-review archive transfer check
make insights-curves   # generate and validate the result visualizations
make sync-docs    # synchronize the report from evaluation.json
```

`make preprocess` also writes `data/raw/data_manifest.json` with split hashes and preprocessing provenance. `make evaluate` requires that manifest, the generated data, model weights, and baseline artifacts. The existing `data/samples/` CSVs are small smoke-test examples and cannot support a meaningful model evaluation.

The default full training uses 34,705 unique reviews for three epochs and can take a long time on CPU. `make train-fast` is a smoke run; its results should not be presented as the final experiment.

The first Rotten Tomatoes transfer run needs the pinned Hub revision or its existing Hugging Face cache. It saves a hash-verified test split under the ignored `data/external/rotten_tomatoes/<revision>/` path; later evaluations read that local copy without contacting Hugging Face. `make evaluate-full-external` downloads Cornell polarity v2.0 to the ignored `data/external/` directory if needed and checks its pinned SHA-256 before scoring. It contains 2,000 full-document reviews with rating-derived labels; its report documents that label limitation and the validation-selected inference policy.

## Run tests and the app

```bash
make test
make serve
```

Pytest creates a tiny deterministic model in a temporary directory, so API contract tests do not need to download model weights. These tests do not measure sentiment quality. The development server may use the configured Hugging Face fallback when project-specific weights are absent.

## Current-run evidence — 2026-12-12

The metrics below come from the current API/evaluation input contract. The policy and all three evaluation reports were regenerated, and `make release-check` confirms their model, data, code, baseline, and policy hashes match the workspace.

The local workspace contains pinned train/validation/test CSVs (34,705 / 7,436 / 7,440 rows), with 419 duplicate rows removed and zero overlap between splits. On 2026-12-12, the full three-epoch DistilBERT run completed on all 34,705 training reviews. The validation-only selector chose mean probabilities across 256-token windows with stride 128: validation F1 rose from 92.15% to 93.52% (paired bootstrap 95% CI for ΔF1: +0.98 to +1.78 percentage points).

- IMDb test, fixed threshold 0.5: accuracy **93.24%** (95% CI: 92.65%–93.78%), F1 **93.30%** (95% CI: 92.71%–93.83%), n = 7,440.
- Cornell Rotten Tomatoes snippets: accuracy **82.08%**, F1 **82.43%**, n = 1,066; zero exact overlap with each IMDb split.
- Cornell polarity v2.0 full reviews: accuracy **93.95%**, F1 **93.90%**, n = 2,000; zero exact overlap with each IMDb split. Labels are automatically rating-derived and may have residual rating-text leakage.

See `artifacts/results/evaluation.json`, both external evaluation JSON files, `artifacts/results/inference_strategy_validation.json`, and [STATS_REPORT.md](docs/STATS_REPORT.md) for full results and provenance. The full-review transfer score is a follow-up analysis: its initial truncation-only result was seen before selecting windowing on validation. Earlier repository versions also contained IMDb test metrics, so the primary same-split rerun is a reanalysis, not blind confirmatory evidence.

The current workspace passes **138 tests** and `make release-check`. Docker runtime was not verified.
