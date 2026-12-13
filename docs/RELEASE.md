# Release checklist (v1.6.0)

Use this before tagging a GitHub release or submitting the course project.

This checklist covers the **coursework release**. It does not authorize a public paid deployment. See the separate [market-readiness gate](MARKET_READINESS.md).

## 1. Environment

- [ ] Python 3.11+
- [ ] `make install`
- [ ] Copy `.env.example` → `.env` (set `SECRET_KEY` in production)

## 2. Data & model

- [ ] `data/raw/{train,val,test}.csv` present (or `make preprocess`)
- [ ] `make train` or `make train-fast` completed
- [ ] `sentiment_model/` contains `model.safetensors` or `pytorch_model.bin`
- [ ] `make select-inference` completed; policy is bound to model and validation hashes
- [ ] `make evaluate` → `artifacts/results/evaluation.json` exists
- [ ] `make evaluate-external` and `make evaluate-full-external` completed; report their corpora separately

## 3. Quality gates

- [ ] `make test` — all tests pass
- [ ] `make lint` — no syntax errors
- [ ] Open http://127.0.0.1:8000 — Home, **Statistics**, Metrics, Insights, Dataset load
- [ ] `/health` shows `model_is_finetuned: true`

## 4. Repository hygiene

- [ ] No `backend/.venv/` or `venv/` committed
- [ ] No `.env` with secrets committed
- [ ] README metrics match `evaluation.json` (test split)
- [ ] `make release-check` confirms reports match the current model, baselines, data splits, inference policy, preprocessing contract, and evaluation code
- [ ] State that Cornell polarity v2.0 labels are rating-derived and the full-review windowing result is a follow-up analysis

## 5. Deploy (optional)

- [ ] Compose `.env` contains a unique `SECRET_KEY`; trained weights are present under `sentiment_model/`
- [ ] `docker compose config -q` succeeds; `docker compose up --build` serves `http://127.0.0.1:8080`
- [ ] Verify the static UI and `/modern/` React UI, API health, shared quota behavior, and Redis health in staging
- [ ] Public staging sits behind TLS and uses a verified client-IP forwarding chain

## Tag release

```bash
git tag -a v1.0.0 -m "IMDB DistilBERT sentiment release"
git push origin v1.0.0
```

Attach **model weights** as a release asset if not using Git LFS (see README).
