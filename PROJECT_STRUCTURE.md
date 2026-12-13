# Project structure

CineSentiment is a statistics and machine-learning coursework project for binary sentiment analysis of English movie reviews. The repository separates the model pipeline, API runtime, browser interfaces, evaluation artifacts, and optional deployment examples.

```text
Movie-Review-Sentiment-Analysis/
├── backend/                  # Flask app, optional FastAPI app, inference and services
│   ├── app.py                 # Main Flask application and product/API routes
│   ├── fastapi_app.py         # Optional FastAPI surface
│   ├── ml_core.py             # Inference, dataset, and compatibility exports
│   ├── evaluation.py          # Classification metrics, curves, and reports
│   ├── statistical_tests.py   # Paired tests, bootstrap differences, effect sizes
│   ├── model_loader.py        # Model initialization and fallback selection
│   ├── inference_policy.py    # Validation-selected inference window policy
│   ├── routes/                # Analytics and developer/billing HTTP routes
│   └── services/              # Inference, explainability, keys, usage, integrations
├── frontend/                  # Static product pages retained for compatibility
│   ├── assets/                # Local logos and mascot artwork
│   ├── data/                  # Small, versioned visualization data
│   └── *.html, *.js, *.css    # Static pages and shared presentation code
├── frontend-react/            # Primary React + TypeScript workspace at /modern/
│   └── src/
│       ├── api/               # Typed HTTP/SSE client
│       ├── components/        # Reusable UI components
│       ├── hooks/             # Shared React data hooks
│       ├── pages/             # Landing, workspace, analysis, batch, compare, research, API
│       ├── styles/            # Page and workspace styles
│       └── types/             # Shared API and evaluation types
├── scripts/                   # Data preparation, training, evaluation, and operations CLIs
├── notebooks/                 # Optional exploratory and comparative analyses
├── tests/                     # Python unit and API tests
├── e2e/                       # Browser-level Playwright checks
├── docs/                      # Methods, architecture, model card, release, and API docs
├── data/
│   ├── samples/                # Small sample CSVs for local use
│   ├── raw/                    # Local source data; not committed
│   └── external/               # Local transfer-evaluation data; not committed
├── artifacts/
│   ├── results/                # Evaluation reports and selected inference policy
│   └── models/                 # Optional auxiliary model artifacts
├── sentiment_model/           # Local trained checkpoint and tokenizer artifacts
├── feature_repo/               # Optional Feast feature-store example
├── deploy/                     # Optional Docker/Kubernetes/Helm/Triton examples
├── pyproject.toml              # Python package and dependency groups
├── requirements-lock.txt       # Python constraints used for reproducible installs
├── Makefile                    # Common development, ML, and deployment commands
├── Dockerfile                  # Multi-stage frontend and backend image build
└── docker-compose.yml          # Local service composition
```

## Runtime boundaries

- **Primary UI:** React SPA served below `/modern/`. It owns the landing and full-workspace views, review analysis, CSV batch analysis, comparison, model research, and API playground.
- **Static compatibility UI:** `frontend/` contains older pages. It remains in the deployment while older deep links and content are still in use; the developer portal routes to the React API playground.
- **Product API:** Flask owns runtime setup and inference endpoints in `backend/app.py`; statistics and developer endpoints are registered from `backend/routes/`. FastAPI is an optional surface in `backend/fastapi_app.py`.
- **Evaluation core:** `backend/evaluation.py` owns metrics, curves, confidence intervals, and report building; `backend/statistical_tests.py` owns paired model-comparison tests. `backend/ml_core.py` keeps inference/data helpers and backwards-compatible exports for existing scripts.
- **Model workflow:** `scripts/` and `notebooks/` prepare data, train and evaluate models, and write versioned outputs under `artifacts/results/`.
- **Optional infrastructure:** `feature_repo/` and `deploy/` hold integration examples. They are not required to run the local coursework demo.

## Sources of truth

- Python dependencies: `pyproject.toml`; `requirements-lock.txt` is used as a pip constraints file.
- React dependencies: `frontend-react/package.json` and `frontend-react/package-lock.json`.
- API contract: `docs/openapi.yaml` and the running `/api/docs` endpoint.
- Evaluation output: `artifacts/results/evaluation.json` and its accompanying methodology in `docs/STATS_REPORT.md`.
- Local setup and commands: [SETUP_GUIDE.md](SETUP_GUIDE.md) and [Makefile](Makefile).
