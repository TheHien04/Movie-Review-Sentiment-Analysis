# Privacy notice — course prototype

**Status:** prototype notice, reviewed 2026-12-12. This document is not a substitute for a deployment-specific legal notice. A person or organization operating a public service must publish its legal identity, privacy contact, purposes, retention periods, processors, and user-request process before accepting real users.

## What the prototype handles

- **Review text:** With the default local inference backend, text submitted for prediction or uploaded in a CSV is processed by the API to produce the requested result. The application does not intentionally write request bodies to its application logs or a review database. The text is held in process memory while the request is handled. If an operator enables vLLM, Triton, a remote model provider, or a remote feature store, review text or derived features can leave the application host; the operator must disclose the exact provider and location.
- **Batch webhooks:** If an operator configures a webhook, batch results including review text are sent to that destination. Configure only an HTTPS endpoint that the operator controls. Production delivery rejects private-network destinations and redirects.
- **Browser history and human labels:** The UI stores review history, optional human-reviewed labels, theme choice, and onboarding state in browser `localStorage`. Human labels are explicitly saved by the user, include the review text, model output, and model artifact revision for later export, and are not sent to the API. Imported monitoring CSVs are parsed in browser memory and are not uploaded or persisted by the app. Local data remains in that browser profile until removed or browser storage is cleared. Do not use the app with sensitive text on a shared device; clear local data afterward.
- **Usage limits:** Daily usage is associated with a hashed API-key or client-IP identifier in Redis and expires shortly after the UTC day ends. Application logs record route, duration, and exception type without the client IP or submitted text. The Compose Nginx access log records request ID, method, path, status, and duration without IP address or query string. Hosting, CDN, or reverse-proxy operators may keep separate connection logs under their own policies.
- **API key records:** When the optional developer-key feature is used, production Redis stores tier and integration metadata, including configured webhook secrets and, if billing is later enabled, the purchase email and Stripe session ID. Local development uses the ignored JSON registry file, which stores fingerprints for newly issued keys. Operator-issued keys can expire and be revoked; Stripe-provisioned keys still lack automatic expiry/revocation tied to subscription state. Define retention for billing metadata before enabling billing.

## External services and browser storage

Some legacy pages load Bootstrap, Chart.js, PDF, or API documentation assets from public CDNs. The browser makes ordinary asset requests to those providers. The social-share feature opens Facebook only after the user chooses it. The app does not implement account-login cookies or an analytics pixel. Before a public launch, self-host third-party assets or disclose the providers and review their processing terms.

## Training data and commercial use

The current model was trained using the IMDb review dataset described in the [model card](MODEL_CARD.md). Its presence in this coursework repository does not establish commercial rights. Keep the model and service for educational/non-commercial use until the data rights are cleared in writing or the model is retrained on appropriately licensed or consented material.

## Before public launch

The operator must fill in and publish:

1. the responsible legal entity and a monitored privacy contact;
2. specific purposes and lawful basis for each data flow;
3. retention periods for application, proxy, billing, webhook, and backup data;
4. hosting, CDN, payment, and model-provider processor locations and terms;
5. a process for access, correction, deletion, withdrawal, and privacy incidents;
6. a completed legal review for the launch countries, including applicable Vietnam personal-data rules.

These deployment-specific details are not available in this student repository, so this prototype does not claim to be ready to collect public users' personal data.
