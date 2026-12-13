"""Shared Redis state for rate limits, quotas, and provisioned API keys."""
from __future__ import annotations

import os
import secrets
import threading
from typing import Any

_lock = threading.Lock()
_client: Any = None
_client_url = ""
_QUOTA_PROBE_SCRIPT = """
local value = redis.call('INCRBY', KEYS[1], 1)
redis.call('EXPIRE', KEYS[1], 5)
return value
"""


def redis_client():
    """Return a Redis client when configured; local development may use memory."""
    global _client, _client_url
    url = os.getenv("REDIS_URL", "").strip()
    if not url:
        return None
    with _lock:
        if _client is None or _client_url != url:
            import redis

            _client = redis.Redis.from_url(
                url,
                decode_responses=True,
                socket_connect_timeout=2,
                socket_timeout=2,
                health_check_interval=30,
            )
            _client_url = url
        return _client


def require_shared_state() -> None:
    """Fail startup unless Redis and its atomic quota commands are available."""
    if not shared_state_available():
        raise RuntimeError(
            "Production requires reachable Redis with PING, GET, SET, DEL, EVAL, INCRBY, "
            "and EXPIRE permissions for shared quotas and API key state"
        )


def shared_state_available() -> bool:
    """Check Redis connectivity and the atomic commands the application depends on."""
    try:
        client = redis_client()
        if client is None:
            return False
        if not client.ping():
            return False
        probe_key = f"cinesentiment:health-probe:{secrets.token_hex(16)}"
        if not client.set(probe_key, "0", ex=5, nx=True):
            return False
        try:
            value = client.eval(_QUOTA_PROBE_SCRIPT, 1, probe_key)
            return int(value) == 1 and client.get(probe_key) == "1"
        finally:
            client.delete(probe_key)
    except Exception:
        return False
