# Frontend

Multi-page static UI served by Flask (`backend/app.py` → `frontend/`).

## Conventions

| Pattern | Purpose |
|---------|---------|
| `data-page` on `<body>` | Active nav link (`layout.js`) |
| `data-cinema-nav` / `data-cinema-footer` | Injected chrome |
| `window.apiUrl(path)` | Same-origin API (`config.js`) |
| `*-page.js` | Page-specific data fetching & render |
| `integrate-utils.js` | Analyze page: loading, toast, batch, XAI |

## Pages

| File | `data-page` | Controller | Purpose |
|------|-------------|------------|---------|
| `index.html` | `home` | `home-status.js`, `home-stats.js` | Product landing and workflow entry points |
| `batch.html` | `analyze` | `main.js`, `integrate-utils.js` | Single + batch predict |
| `compare.html` | `compare` | `compare-page.js` | A/B review comparison |
| `evaluation.html` | `evaluation` | `evaluation-page.js` | Metrics dashboard |
| `summary.html` | `summary` | `summary-page.js` | Statistics report |
| `insights.html` | `insights` | `insights-page.js` | ROC / calibration |
| `dataset.html` | `dataset` | `dataset-page.js` | IMDB explorer |
| `checklist.html` | `checklist` | `checklist-page.js` | Ops / capstone health |
| `api-docs.html` | `api-docs` | Swagger UI | REST reference |
| `/modern/` | React Router | `frontend-react/src` | Alternate workspace with the shared brand system |

## Shared interface

`app-theme.css` is the shared layer loaded after page-specific visualization and interaction styles. It owns the color and type tokens, navigation, page headers, controls, surfaces, data tables, focus states, and responsive behavior. `index.html` adds `homepage.css` above that layer for its landing-page composition. The React workspace loads the same shared stylesheet. This replaces the former overlapping design-system, shared, and cinema override layers.

The shared layer uses native CSS container queries and progressive cross-page view transitions. Both enhancements have ordinary layout/navigation fallbacks; reduced-motion preferences disable the transitions. Typography uses system fonts, with no remote font import.

`assets/cinesentiment-mascot.svg` is the original CineSentiment reel-sprite mark, used in the navigation and page headers across both interfaces.

## Shared scripts

Load on most pages: `layout.js` (immediately after `<nav>`), `config.js`, `ui-messages.js`, `theme.js`.

Analyze page additionally: `history.js`, `validation.js`, `explainable-ai.js`, `usage-meter.js`.

## Status indicator (home)

`home-status.js` polls `GET /health` and shows:

- Green dot — `inference_ready: true`
- Yellow — model loaded but blocked (rare after dev auto-fallback)
- Red — server unreachable (auto-retry)
