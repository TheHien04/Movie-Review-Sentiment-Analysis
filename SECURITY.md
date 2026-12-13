# Security Policy

## Supported versions

| Version | Supported |
|---------|-----------|
| 2.0.x   | Yes       |
| < 2.0   | No        |

## Reporting a vulnerability

**Please do not open public GitHub issues for security problems.**

1. Email maintainers with subject `SECURITY: CineSentiment` (use your course contact or repository owner).
2. Include steps to reproduce, impact assessment, and affected version (`VERSION` file).
3. Allow up to **7 business days** for an initial response.

We will coordinate disclosure and credit researchers who report valid issues responsibly.

## Security controls (summary)

- **Secrets:** Never commit `.env`. Production fails closed without `SECRET_KEY` and reachable `REDIS_URL` (see `.env.example`).
- **Transport:** HSTS + CSP in non-development mode (`backend/app.py`).
- **Input:** Text length limits, CSV extension whitelist, `secure_filename` on uploads.
- **Rate limiting and quotas:** Redis-backed across workers; client identifiers are hashed before storage. Daily quotas are reserved atomically.
- **CORS:** Flask allowlist via `ALLOWED_ORIGINS`; Nginx does not add wildcard CORS headers.
- **Proxy trust:** Compose publishes only the frontend and trusts one forwarding proxy. Do not expose the backend port directly when enabling `TRUSTED_PROXY_COUNT`.
- **Webhooks:** HTTPS by default, public DNS/IP checks, pinned resolved destination, no redirects, and a 1 MB payload limit. Private-network delivery is development-only and opt-in.
- **Logs:** Gunicorn access logs are off by default; application request logs omit IPs and request bodies; Nginx access logs omit IPs and query strings. Hosting providers may keep separate network logs.
- **FastAPI v2:** Disabled in default Compose startup; when enabled, production always requires valid API keys and reachable shared Redis. Flask and FastAPI reserve daily and per-minute quotas atomically, so a throttled request does not consume the other quota.
- **CSRF:** Origin check on state-changing API requests.
- **Container:** Non-root `appuser` in Dockerfile.
- **Dependencies:** CI runs Bandit + pip-audit on every PR; Dependabot weekly updates.
- **Supply chain:** Hugging Face hub loads use `HF_MODEL_REVISION` (default `main`); local weights use `local_files_only=True`.

## Safe defaults for public deployment

```bash
cp .env.example .env
# Generate a unique SECRET_KEY and place it in the untracked .env file.
# Production Compose starts Redis and injects REDIS_URL internally.
```

Do **not** set `ALLOW_UNTRAINED_BASE=true` in production.

This list describes implemented controls, not a completed security certification. A public commercial launch still needs an independent security review, threat model, incident owner, and verified data rights.

## Model weights

Fine-tuned weights are **not** stored in git (see `.gitignore`). Use `make train` or `HUB_MODEL_FALLBACK` for demos only — document which model serves predictions in your deployment README.
