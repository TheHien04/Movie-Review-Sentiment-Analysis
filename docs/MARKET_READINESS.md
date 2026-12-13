# Market readiness — current release gate

**Decision: NO-GO for a public paid or production API.** The repository is suitable for coursework, a portfolio demonstration, and controlled non-commercial evaluation. “Production-style” code and passing CI do not establish market readiness.

## Engineering changes made in this pass

- Production Flask startup now requires a configured `SECRET_KEY` and reachable shared Redis before model loading.
- Production no longer silently falls back to a generic pretrained Hub model; local trained weights must be supplied and the service fails closed if they are missing.
- Production verifies the local model directory against its training manifest and requires the validation-selected inference policy to match both the model and validation split.
- Production multilingual routing is opt-in, local/cache-only, revision-pinned, and labels English fallback explicitly when unavailable.
- Compose keeps Redis on a private network, does not publish the Flask backend port, and exposes the UI/API through the frontend proxy. The proxy forwards one trusted client address; its access log omits client IP and query strings.
- Daily request quotas are atomic and shared across workers/services. API key identifiers and quota subjects are hashed before storage.
- FastAPI v2 is opt-in, requires an API key and reachable shared Redis in production, rejects wildcard CORS, limits untrusted text size, and reserves daily/per-minute quota atomically.
- Webhooks require HTTPS in production, resolve and pin a public destination, reject private/link-local/reserved addresses, do not follow redirects, and cap payload size.
- Stripe webhooks always require signature verification. Billing is off by default and must stay off until key delivery and subscription revocation are implemented.
- Added an in-app privacy notice and reduced application/proxy logging of personal and review content.
- The evaluation UI now presents the Cornell Rotten Tomatoes snippet corpus and Cornell polarity full-review transfer results separately, with sample counts, available bootstrap intervals, and dataset-specific caveats.
- The evaluation pipeline now emits validation/test risk–coverage curves and privacy-safe probability histograms. The UI includes a manual, browser-local review-cohort monitor with version matching, Wilson accuracy intervals, PSI, and monthly summaries; it does not collect production events or establish that an uploaded convenience sample is representative.
- The Docker frontend image now builds and serves both the static dashboard and `/modern/` React UI; its npm install uses the checked-in lockfile.

These are source changes, not evidence of a successful staging deployment or independent security certification.

## Launch blockers that require external evidence or operator decisions

1. **Dataset and model rights:** The model card identifies IMDb reviews as training data. IMDb's [official usage terms](https://help.imdb.com/article/imdb/general-information/can-i-use-imdb-data-in-my-software/G5JTRESSHJBBHTGX) describe the available dataset use as personal and non-commercial. The repository has no commercial license or rights-holder permission for that corpus. Obtain written rights covering the relevant data and model use, or choose a properly licensed/consented corpus and retrain. A code license cannot grant these rights.
2. **Privacy operations:** Assign the responsible legal entity and contact; specify purposes, lawful basis, retention, processors and locations, access/deletion requests, and incident handling. The current [prototype notice](PRIVACY.md) explicitly leaves these deployment-specific details open. Complete a country-specific legal review before accepting public reviews or identifiers.
3. **Commercial account flow:** Stripe checkout is deliberately disabled by default and now requires both `BILLING_ENABLED=true` and `BILLING_CUSTOMER_LIFECYCLE_READY=true`. The repo still lacks customer key delivery, automatic key expiry/revocation tied to subscription state, support operations, and verified live Stripe configuration. Operators can issue and revoke keys manually with the new CLI, but that is not a customer lifecycle. Keep both gates false.
4. **Independent model evidence:** Current results use the documented IMDb test split plus existing transfer corpora. Collect a new, rights-cleared, consented and representative evaluation set from the intended user population; report calibration, class-specific errors, language/domain performance, and drift before making market claims.
5. **Operational readiness:** Deploy to a staging environment with TLS, managed Redis, secret rotation, backups and restore rehearsal, monitoring/alerts, capacity and cost limits, incident response, and a named operator. The Compose file has not been exercised against a production host in this review.
6. **Security verification:** Run an independent threat model and penetration test against the deployed system, including proxy trust, API-key lifecycle, webhook egress, dependency/container scans, and abuse/resource exhaustion.
7. **Third-party browser assets:** Several pages currently load libraries from public CDNs. Self-host them or document the providers and review their privacy/security terms for the target market.

## Go/no-go rule

Keep this product in coursework/demo mode until blockers 1–3 are closed and documented. Treat blockers 4–7 as required launch validation for a public production service. Local inference does not require an API key; a paid API does require a complete authenticated account and usage lifecycle, which this repository does not yet provide.
