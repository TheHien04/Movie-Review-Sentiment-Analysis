# CineSentiment

CineSentiment is a statistical machine learning project that classifies English IMDb movie reviews as **Fresh (positive)** or **Rotten (negative)**. It combines a fine-tuned DistilBERT model, classical baselines, a web interface, and an evaluation workspace. The model estimates review sentiment; it does not rate a film's quality.

## Screenshots

| Home | Analyze one review |
|:---:|:---:|
| ![CineSentiment home page](Images/home-landing-hero.jpg) | ![Single-review sentiment analysis](Images/analyze-single-review.jpg) |

| Analyze a CSV batch | Compare two reviews |
|:---:|:---:|
| ![CSV batch results](Images/analyze-batch-csv.jpg) | ![Side-by-side review comparison](Images/compare-side-by-side.jpg) |

| Model research |
|:---:|
| ![Model evaluation dashboard](Images/model-research-results.jpg) |

## What it does

- Analyze a review and inspect its predicted class and Fresh probability; browser speech-to-text is available where supported.
- Upload a CSV with a `text` column, follow batch progress, filter results, and export predictions.
- Compare two reviews side by side using the same classifier.
- Explore held-out evaluation metrics, confidence intervals, class errors, calibration, and validation-only selective prediction.
- Call the prediction API from another application.

## Run locally

```bash
git clone https://github.com/TheHien04/Movie-Review-Sentiment-Analysis.git
cd Movie-Review-Sentiment-Analysis
make install
make serve
```

Open <http://127.0.0.1:8000>. The repository does not include trained weights or review datasets. Without a local checkpoint, the development server uses its configured Hugging Face fallback and needs network access the first time it loads. To reproduce the fine-tuned model and evaluation, download and process the data, then run:

```bash
make preprocess
make baseline
make train
make select-inference
make evaluate
```

Generated data, model weights, and evaluation artifacts stay local and are excluded from Git. See [SETUP_GUIDE.md](SETUP_GUIDE.md) for environment details.

## Evaluation snapshot

The current report measures one fixed IMDb test split at a 0.50 decision threshold (**n = 7,440**):

| Metric | Estimate | 95% bootstrap interval |
|---|---:|---:|
| Accuracy | 93.24% | 92.65–93.78% |
| F1 | 93.30% | 92.71–93.83% |
| ROC-AUC | 97.66% | 97.36–97.94% |

Intervals describe resampling uncertainty on this split for the fixed model; they do not measure retraining, dataset shift, or future performance. The test results have been inspected during development, so a rerun on this same split is a **reanalysis, not a blind confirmatory evaluation**. See the full protocol and limitations in [docs/METHODOLOGY.md](docs/METHODOLOGY.md) and [docs/STATS_REPORT.md](docs/STATS_REPORT.md).

## Data and model

The source contains 50,000 IMDb reviews. After normalized duplicate removal, the project uses 49,581 rows split into 34,705 train, 7,436 validation, and 7,440 test examples. The primary model is DistilBERT; TF-IDF logistic regression, Naive Bayes, and linear SVM provide classical baselines. Validation selects the inference window policy; the test split is reserved for final reporting.

## API example

With the local server running:

```bash
curl -X POST http://127.0.0.1:8000/api/predict \
  -H 'Content-Type: application/json' \
  -d '{"text":"A thoughtful story with warm performances and a memorable ending."}'
```

The response includes the predicted sentiment, class probabilities, model source, and model revision. Local demo prediction does not require an API key. See [docs/API_COMPLETE.md](docs/API_COMPLETE.md) for endpoints and deployment configuration.

## Project documentation

- [Methodology and statistical protocol](docs/METHODOLOGY.md)
- [Model card and intended use](docs/MODEL_CARD.md)
- [Architecture](docs/ARCHITECTURE.md)
- [Privacy notes](docs/PRIVACY.md)
- [Setup](SETUP_GUIDE.md)
- [Security](SECURITY.md)

## License

The project code is licensed under [MIT](LICENSE). Dataset and pretrained-model terms are separate; see the model card and methodology before reusing those assets.
