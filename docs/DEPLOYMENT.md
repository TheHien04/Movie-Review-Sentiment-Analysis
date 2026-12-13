# Deployment Guide - Movie Review Sentiment Analysis

## Table of Contents
1. [Local Development](#local-development)
2. [Docker Deployment](#docker-deployment)
3. [Production Deployment](#production-deployment)
4. [Cloud Deployment](#cloud-deployment)
5. [Troubleshooting](#troubleshooting)

---

## Local Development

### Prerequisites
- Python 3.11+
- Node.js 14+ (for frontend development)
- Git

### Setup Steps

1. **Clone Repository**
```bash
git clone https://github.com/TheHien04/Movie-Review-Sentiment-Analysis.git
cd Movie-Review-Sentiment-Analysis
```

2. **Create Virtual Environment**
```bash
python3 -m venv venv
source venv/bin/activate  # On Windows: venv\Scripts\activate
```

3. **Install Dependencies**
```bash
pip install -e ".[production]"
```

4. **Configure Environment**
```bash
cp .env.example .env
# Edit .env with your configuration
```

5. **Train Model (Optional)**
```bash
python scripts/model_training.py
```

6. **Start Backend**
```bash
cd backend
flask run --port 8000
```

7. **Start Frontend** (in another terminal)
```bash
cd frontend
python3 -m http.server 8080
```

8. **Access Application**
- Frontend: http://localhost:8080
- Backend API: http://localhost:8000

---

## Docker Deployment

### Quick Start with Docker Compose

1. **Create local deployment configuration**
```bash
cp .env.example .env
```

Generate a unique `SECRET_KEY` and put it in `.env`. Set `ALLOWED_ORIGINS` to the exact browser origin used to open the app. Do not commit `.env`.

2. **Build and Start Services**
```bash
docker compose up --build -d
```

3. **Check Status**
```bash
docker compose ps
```

4. **View Logs**
```bash
docker compose logs -f
```

5. **Stop Services**
```bash
docker compose down
```

The UI and API are served through the frontend on `127.0.0.1:8080`; the Flask service and Redis are private to the Compose network. For a public deployment, keep this binding local, terminate HTTPS at a trusted reverse proxy, forward verified client/protocol metadata, and configure the exact public origin. The optional FastAPI v2 service is not started by default; it requires configured API keys and a reverse proxy route before use (`docker compose --profile v2 up`).

Optional vLLM and Triton profiles also bind to loopback only. Keep them behind an authenticated, rate-limited gateway if you expose them beyond the host.

Before building, provide the intended trained model and `training_manifest.json` under `sentiment_model/`, then generate `artifacts/results/inference_policy.json` with `make select-inference` (weights and the selected policy are not committed by default). Production verifies the model directory hash and validation-split binding, and refuses startup if the manifest or selected policy is missing or stale. The Docker context includes only the inference policy from generated results; error-analysis CSVs and other generated reports are excluded. It will not silently serve a generic Hub fallback. Do not use the current IMDb-derived checkpoint commercially until its data rights are cleared.

Non-English routing is disabled by default in production. To enable it, configure `HUB_MODEL_MULTILINGUAL` with a local directory or model repository; production loads only local or already cached files and disables remote Hub downloads. For a repository, also set `HUB_MODEL_MULTILINGUAL_REVISION` to its immutable 40-character commit SHA. If the model is missing or fails to load, requests use the primary classifier and report an `english_fallback` model source; the failed load is cached until the service restarts. Do not describe those fallback results as multilingual inference.

### Operator API-key lifecycle

Local inference and the coursework UI do not require an API key. For operator-managed API access, run these commands inside the backend container so they use the same private Redis registry as the service:

```bash
docker compose exec backend python scripts/manage_api_keys.py issue --tier developer --expires-in-days 365
docker compose exec -it backend python scripts/manage_api_keys.py revoke
```

The issue command prints the secret once; store it in a secret manager and deliver it through the deployment's customer channel. To avoid terminal output, add `--output-file /app/new-api-key.txt`; the CLI creates a new owner-only file and never overwrites an existing path. Retrieve that file with `docker cp movie-sentiment-backend:/app/new-api-key.txt ./new-api-key.txt`, then keep it in a secret manager and remove the container copy. Revocation input is hidden. Keys configured through `API_KEYS` must be removed from deployment configuration and rotated there instead. Billing remains disabled until checkout can securely deliver keys and revoke them when subscriptions end.

### Manual Docker Build

Compose is the recommended path because it wires the frontend, API, and persistent Redis together. For a manual local setup, build both image targets and attach all three containers to one private Docker network. The model directory is deliberately excluded from image layers; mount the verified local model read-only. The inference policy is included in the backend image and must match that model.

```bash
docker network create cinesentiment-local
docker run -d --name cinesentiment-redis --network cinesentiment-local \
  --network-alias redis --restart unless-stopped redis:7.4-alpine \
  redis-server --appendonly yes --save 60 1000

docker build -t movie-sentiment-api .
docker build --target frontend-nginx -t movie-sentiment-frontend .

docker run -d --name movie-sentiment-api --network cinesentiment-local \
  --network-alias backend --restart unless-stopped \
  -p 127.0.0.1:8000:8000 \
  -e APP_ENV=production -e FLASK_ENV=production \
  -e SECRET_KEY="${SECRET_KEY:?Set SECRET_KEY first}" \
  -e REDIS_URL=redis://redis:6379/0 \
  -v "$(pwd)/sentiment_model:/app/sentiment_model:ro" \
  -v "$(pwd)/data:/app/data" movie-sentiment-api

docker run -d --name movie-sentiment-frontend --network cinesentiment-local \
  --restart unless-stopped -p 127.0.0.1:8080:80 movie-sentiment-frontend
```

Use a unique production secret and a secured, persistent Redis service for real deployments; the sample Redis container above is only for a local demo. Do not publish the backend or Redis ports directly to the public internet.

### Docker Compose Configuration

Edit `docker-compose.yml` for custom configuration:

```yaml
services:
  backend:
    environment:
      - RATE_LIMIT_PER_MINUTE=100  # Increase rate limit
      - CACHE_DEFAULT_TIMEOUT=600   # 10 minutes cache
      - LOG_LEVEL=DEBUG             # Enable debug logs
```

---

## Production Deployment

### Prerequisites
- Domain name
- SSL certificate
- Reverse proxy (Nginx)
- Process manager (systemd, PM2, or supervisor)

### Backend Production Setup

1. **Install System Dependencies**
```bash
sudo apt-get update
sudo apt-get install -y python3-pip python3-venv nginx
```

2. **Clone and Setup**
```bash
cd /opt
sudo git clone https://github.com/TheHien04/Movie-Review-Sentiment-Analysis.git
cd Movie-Review-Sentiment-Analysis
sudo python3 -m venv venv
./venv/bin/pip install -e ".[production]"
```

3. **Configure Environment**
```bash
sudo nano .env
```

Set production values:
```env
APP_ENV=production
# FLASK_ENV remains supported for older deployment scripts.
FLASK_ENV=production
DEBUG=False
LOG_LEVEL=WARNING
SECRET_KEY=<replace-with-unique-random-value>
REDIS_URL=redis://127.0.0.1:6379/0
RATE_LIMIT_PER_MINUTE=60
CACHE_ENABLED=True
TRUSTED_PROXY_COUNT=1
```

Use Redis on a private network and set `TRUSTED_PROXY_COUNT` to the exact number of trusted proxies. Without Redis, both Flask and FastAPI refuse production startup; startup/readiness also verify the Redis `GET`, `SET`, `DEL`, `EVAL`, `INCRBY`, and `EXPIRE` operations used by quotas and key updates, so Redis ACLs must allow them. Daily and per-minute quota reservations are atomic. Billing remains fail-closed unless both `BILLING_ENABLED=true` and `BILLING_CUSTOMER_LIFECYCLE_READY=true` are set. The second flag is an operator gate; it does not implement delivery or cancellation automation.

4. **Create Systemd Service**
```bash
sudo install -d -o root -g root -m 0700 /etc/cinesentiment
sudo install -o root -g root -m 0600 /dev/null /etc/cinesentiment/api.env
sudo nano /etc/cinesentiment/api.env
```

Set deployment secrets and the public frontend origin in `/etc/cinesentiment/api.env`:
```env
SECRET_KEY=<unique-random-secret>
REDIS_URL=redis://127.0.0.1:6379/0
TRUSTED_PROXY_COUNT=1
ALLOWED_ORIGINS=https://your-domain.com
```

Then create the unit:
```bash
sudo nano /etc/systemd/system/movie-sentiment-api.service
```

```ini
[Unit]
Description=Movie Sentiment Analysis API
Wants=network-online.target
After=network-online.target

[Service]
Type=simple
User=www-data
Group=www-data
WorkingDirectory=/opt/Movie-Review-Sentiment-Analysis
Environment="PATH=/opt/Movie-Review-Sentiment-Analysis/venv/bin"
EnvironmentFile=/etc/cinesentiment/api.env
Environment=APP_ENV=production
Environment=FLASK_ENV=production
Environment=HOST=127.0.0.1
Environment=PORT=8000
Environment=API_KEYS_REGISTRY=/var/lib/cinesentiment/api_keys_registry.json
ExecStart=/opt/Movie-Review-Sentiment-Analysis/venv/bin/gunicorn -c backend/gunicorn.conf.py backend.app:app
Restart=on-failure
RestartSec=10
StateDirectory=cinesentiment
StateDirectoryMode=0750
UMask=0077
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=full
ProtectHome=true
ReadWritePaths=/var/lib/cinesentiment /tmp

[Install]
WantedBy=multi-user.target
```

The environment file is mode `0600`; keep it readable only by system administrators. Keep the trained model in the configured model directory and ensure the service account can read it. The service deliberately has no Hub fallback; startup fails if the local fine-tuned model or shared Redis is unavailable. If Redis runs on this same host, add `Requires=redis-server.service` and `After=redis-server.service` to the unit. If several Gunicorn instances share the same host and `/tmp`, give each a distinct `PROMETHEUS_MULTIPROC_DIR`.

5. **Start Service**
```bash
sudo systemctl daemon-reload
sudo systemctl start movie-sentiment-api
sudo systemctl enable movie-sentiment-api
sudo systemctl status movie-sentiment-api
```

### Nginx Configuration

1. **Create Nginx Config**
```bash
sudo nano /etc/nginx/sites-available/movie-sentiment
```

```nginx
server {
    listen 80;
    server_name your-domain.com;

    # Redirect to HTTPS
    return 301 https://$server_name$request_uri;
}

server {
    listen 443 ssl http2;
    server_name your-domain.com;

    ssl_certificate /etc/letsencrypt/live/your-domain.com/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/your-domain.com/privkey.pem;
    
    # SSL Configuration
    ssl_protocols TLSv1.2 TLSv1.3;
    ssl_ciphers HIGH:!aNULL:!MD5;
    ssl_prefer_server_ciphers on;

    # Frontend
    location / {
        root /opt/Movie-Review-Sentiment-Analysis/frontend;
        index index.html;
        try_files $uri $uri/ /index.html;
    }

    # Backend API
    location /api/ {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        
        proxy_connect_timeout 60s;
        proxy_send_timeout 60s;
        proxy_read_timeout 60s;
    }

    # Health check
    location /health {
        proxy_pass http://127.0.0.1:8000/health;
        access_log off;
    }
}
```

2. **Enable Site**
```bash
sudo ln -s /etc/nginx/sites-available/movie-sentiment /etc/nginx/sites-enabled/
sudo nginx -t
sudo systemctl restart nginx
```

### SSL Certificate with Let's Encrypt

```bash
sudo apt-get install certbot python3-certbot-nginx
sudo certbot --nginx -d your-domain.com
sudo certbot renew --dry-run  # Test renewal
```

---

## Cloud Deployment

### AWS EC2

1. **Launch EC2 Instance**
- AMI: Ubuntu 22.04 LTS
- Instance Type: t3.medium (4 GB RAM recommended)
- Security Group: Allow ports 22, 80, 443

2. **Connect and Setup**
```bash
ssh -i your-key.pem ubuntu@your-ec2-ip
```

Follow [Production Deployment](#production-deployment) steps.

3. **Configure Elastic IP** (optional)
- Allocate and associate Elastic IP for static address

### Google Cloud Platform

1. **Create Compute Engine Instance**
```bash
gcloud compute instances create movie-sentiment \
  --zone=us-central1-a \
  --machine-type=n1-standard-2 \
  --image-family=ubuntu-2204-lts \
  --image-project=ubuntu-os-cloud
```

2. **Configure Firewall**
```bash
gcloud compute firewall-rules create allow-http --allow tcp:80
gcloud compute firewall-rules create allow-https --allow tcp:443
```

### Heroku

1. **Create Heroku App**
```bash
heroku create movie-sentiment-analysis
```

2. **Add Buildpacks**
```bash
heroku buildpacks:add heroku/python
```

3. **Configure Environment**
```bash
heroku config:set APP_ENV=production
heroku config:set FLASK_ENV=production
heroku config:set SECRET_KEY=your-secret-key
```

4. **Deploy**
```bash
git push heroku main
```

### Docker Hub + Cloud

1. **Push to Docker Hub**
```bash
docker build -t yourusername/movie-sentiment-api .
docker push yourusername/movie-sentiment-api
```

2. **Deploy on Cloud Platform**
```bash
# AWS ECS
aws ecs create-service ...

# Google Cloud Run
gcloud run deploy movie-sentiment-api \
  --image gcr.io/your-project/movie-sentiment-api \
  --platform managed

# Azure Container Instances
az container create ...
```

---

## Monitoring & Maintenance

### Health Checks

```bash
# Check API health
curl http://localhost:8000/health

# Check API metrics
curl http://localhost:8000/api/metrics
```

### Log Management

```bash
# View application logs
tail -f logs/app.log

# View system logs
sudo journalctl -u movie-sentiment-api -f

# View Nginx logs
sudo tail -f /var/log/nginx/access.log
sudo tail -f /var/log/nginx/error.log
```

### Backup

```bash
# Backup model and data
tar -czf backup-$(date +%Y%m%d).tar.gz \
  sentiment_model/ data/ logs/

# Backup to S3
aws s3 cp backup-*.tar.gz s3://your-bucket/backups/
```

### Updates

```bash
# Pull latest changes
cd /opt/Movie-Review-Sentiment-Analysis
sudo git pull origin main

# Restart service
sudo systemctl restart movie-sentiment-api
```

---

## Troubleshooting

### Common Issues

**Issue: Port already in use**
```bash
# Find process using port
lsof -i :8000
# Kill process
kill -9 <PID>
```

**Issue: Model not loading**
```bash
# Check model directory
ls -la sentiment_model/
# Retrain model
python scripts/model_training.py
```

**Issue: Permission denied**
```bash
# Check that the service account can read the local model
sudo -u www-data test -r /opt/Movie-Review-Sentiment-Analysis/sentiment_model/config.json
# Inspect the permissions on every parent directory
namei -l /opt/Movie-Review-Sentiment-Analysis/sentiment_model/config.json
```

Keep source code and model artifacts read-only to the service account. The systemd unit creates `/var/lib/cinesentiment` as its writable state directory; do not recursively make the checkout writable by the web process.

**Issue: High memory usage**
```bash
# Monitor memory
free -h
# Restart service
sudo systemctl restart movie-sentiment-api
```

### Performance Tuning

**Increase Workers (Gunicorn)**
```bash
# Choose a worker count based on memory and measured load; keep Gunicorn behind Nginx.
APP_ENV=production FLASK_ENV=production HOST=127.0.0.1 GUNICORN_WORKERS=4 \
  ./venv/bin/gunicorn -c backend/gunicorn.conf.py backend.app:app
```

**Enable Caching**
```env
CACHE_ENABLED=True
CACHE_TYPE=redis
CACHE_DEFAULT_TIMEOUT=600
```

**Database Connection Pooling**
```python
# If using database
SQLALCHEMY_POOL_SIZE=10
SQLALCHEMY_MAX_OVERFLOW=20
```

---

## Security Checklist

- [ ] Change default SECRET_KEY
- [ ] Enable HTTPS with valid SSL certificate
- [ ] Configure firewall (UFW)
- [ ] Set up rate limiting
- [ ] Enable CORS only for trusted domains
- [ ] Regular security updates
- [ ] Backup sensitive data
- [ ] Monitor logs for suspicious activity
- [ ] Use environment variables for secrets
- [ ] Implement authentication (if needed)

---

## Support

For deployment issues:
- GitHub Issues: https://github.com/TheHien04/Movie-Review-Sentiment-Analysis/issues
- Email: support@example.com

---

**Last Updated:** February 2026  
**Version:** 3.0
