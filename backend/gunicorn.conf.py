"""
Gunicorn production config — used by Docker and `make serve-prod`.
"""
import os
from pathlib import Path

PROMETHEUS_MULTIPROC_DIR = os.getenv(
    "PROMETHEUS_MULTIPROC_DIR",
    f"/tmp/cinesentiment-prometheus-{os.getuid()}-{os.getenv('PORT', '8000')}",
)
os.environ["PROMETHEUS_MULTIPROC_DIR"] = PROMETHEUS_MULTIPROC_DIR

bind = f"{os.getenv('HOST', '127.0.0.1')}:{os.getenv('PORT', '8000')}"
workers = int(os.getenv("GUNICORN_WORKERS", "2"))
worker_class = os.getenv("GUNICORN_WORKER_CLASS", "sync")
threads = int(os.getenv("GUNICORN_THREADS", "1"))
timeout = int(os.getenv("GUNICORN_TIMEOUT", "120"))
graceful_timeout = int(os.getenv("GUNICORN_GRACEFUL_TIMEOUT", "30"))
keepalive = int(os.getenv("GUNICORN_KEEPALIVE", "5"))
max_requests = int(os.getenv("GUNICORN_MAX_REQUESTS", "1000"))
max_requests_jitter = int(os.getenv("GUNICORN_MAX_REQUESTS_JITTER", "50"))
_accesslog = os.getenv("GUNICORN_ACCESS_LOG", "off").strip()
accesslog = None if _accesslog.lower() in {"", "off", "none"} else _accesslog
errorlog = os.getenv("GUNICORN_ERROR_LOG", "-")
loglevel = os.getenv("LOG_LEVEL", "info").lower()
capture_output = True
enable_stdio_inheritance = True

# Load Flask app + model once per worker (acceptable for 1–2 workers on demo hardware)
preload_app = os.getenv("GUNICORN_PRELOAD", "true").lower() == "true"


def on_starting(server):
    """Clear stale Prometheus shards before Gunicorn starts workers."""
    metrics_path = Path(PROMETHEUS_MULTIPROC_DIR)
    metrics_path.mkdir(parents=True, exist_ok=True)
    for entry in metrics_path.glob("*.db"):
        entry.unlink()


def child_exit(server, worker):
    """Remove live-worker gauges when Gunicorn recycles a worker."""
    try:
        from prometheus_client import multiprocess

        multiprocess.mark_process_dead(worker.pid, path=PROMETHEUS_MULTIPROC_DIR)
    except ImportError:
        pass
