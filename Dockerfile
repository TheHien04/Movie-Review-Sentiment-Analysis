# Multi-stage Dockerfile for Movie Sentiment Analysis
# Stage 0: React modern UI (optional /modern/)
FROM node:20-slim as frontend-react

WORKDIR /app
COPY frontend-react/package.json frontend-react/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend-react/ ./
RUN npm run build

# Frontend image serves the static workbench and the built React UI from one origin.
FROM nginx:stable-alpine3.24 AS frontend-nginx
COPY frontend/ /usr/share/nginx/html/
COPY --from=frontend-react /app/dist/ /usr/share/nginx/html/modern/
COPY nginx.conf /etc/nginx/conf.d/default.conf

# Stage 1: Build Python dependencies
FROM python:3.11-slim as builder

WORKDIR /app

RUN apt-get update && apt-get install -y \
    build-essential \
    curl \
    && rm -rf /var/lib/apt/lists/*

COPY pyproject.toml README.md requirements-lock.txt ./
COPY backend/ ./backend/

RUN pip install --prefix=/install --no-cache-dir -c requirements-lock.txt ".[production,api]"

# Stage 2: Runtime. Keep this last so a plain `docker build` produces the API image.
FROM python:3.11-slim AS backend-runtime

RUN apt-get update && apt-get install -y \
    curl \
    && rm -rf /var/lib/apt/lists/*

RUN groupadd -r appuser && useradd -r -g appuser -d /app -s /sbin/nologin appuser

WORKDIR /app

COPY --from=builder /install/ /usr/local/

COPY backend/ ./backend/
COPY scripts/manage_api_keys.py ./scripts/manage_api_keys.py
COPY frontend/ ./frontend/
COPY --from=frontend-react /app/dist ./frontend-react/dist
COPY data/samples/ ./data/samples/
COPY artifacts/results/ ./artifacts/results/
COPY VERSION ./VERSION

RUN mkdir -p logs && chown -R appuser:appuser /app

ENV PYTHONUNBUFFERED=1
ENV FLASK_APP=backend/app.py
ENV FLASK_ENV=production
ENV DEBUG=False
ENV HOST=0.0.0.0
ENV PORT=8000
ENV GUNICORN_WORKERS=2
ENV RATE_LIMIT_ENABLED=True

USER appuser

HEALTHCHECK --interval=30s --timeout=15s --start-period=120s --retries=3 \
    CMD curl -f http://localhost:8000/health/ready || exit 1

EXPOSE 8000

CMD gunicorn -c backend/gunicorn.conf.py backend.app:app
