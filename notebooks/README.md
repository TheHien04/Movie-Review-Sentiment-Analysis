# Notebooks — CineSentiment Capstone

| # | Notebook | Purpose | Prerequisite |
|---|----------|---------|--------------|
| 01 | `01_eda_imdb.ipynb` | Training-only EDA: balance, length, vocabulary | `data/raw/train.csv` |
| 02 | `02_error_analysis.ipynb` | Exploratory FP/FN and confidence analysis on validation | `make evaluate` |
| 03 | `03_model_comparison.ipynb` | Validation comparisons; final test inference is summarized from the artifact | `make capstone` or evaluate+baseline |
| 04 | `04_llm_baseline.ipynb` | Exploratory LLM zero-shot comparison on validation | `make llm-baseline` |

## Run all (export HTML to `artifacts/results/`)

```bash
make notebooks
```

Individual:

```bash
make eda              # 01 only
make eda-errors       # 02 only
make eda-comparison   # 03 only
make eda-llm          # 04 only
```

Open in Jupyter: `jupyter notebook notebooks/`

## For báo cáo

- Insert figures from `artifacts/results/*.png`
- Cite notebook paths in methodology section
- Use `error_defense_samples.csv` and `model_comparison_table.csv` for tables
