"""
API key registry — env keys + persisted Pro keys (Stripe-provisioned).
"""
from __future__ import annotations

import hashlib
import json
import os
import secrets
import threading
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, Iterator, Optional, Set

try:
    import fcntl
except ImportError:  # Windows development has no Gunicorn multi-process deployment.
    fcntl = None

from backend.services.shared_state import redis_client

_REGISTRY_LOCK = threading.Lock()
_PROJECT_ROOT = Path(__file__).resolve().parents[2]
REGISTRY_PATH = Path(
    os.getenv("API_KEYS_REGISTRY", _PROJECT_ROOT / "data" / "api_keys_registry.json")
)

_UPDATE_WEBHOOK_SCRIPT = """
local raw = redis.call('GET', KEYS[1])
if not raw then
  return 0
end
local record = cjson.decode(raw)
record['webhook_url'] = ARGV[1]
if ARGV[2] == '1' then
  record['webhook_secret'] = ARGV[3]
end
redis.call('SET', KEYS[1], cjson.encode(record), 'KEEPTTL')
return 1
"""


def _parse_keys(raw: str) -> Set[str]:
    return {k.strip() for k in raw.split(",") if k.strip()}


def _empty_registry() -> Dict[str, Any]:
    return {"keys": {}}


@contextmanager
def _registry_lock() -> Iterator[None]:
    """Serialize registry transactions across threads and Unix worker processes."""
    with _REGISTRY_LOCK:
        REGISTRY_PATH.parent.mkdir(parents=True, exist_ok=True)
        lock_path = REGISTRY_PATH.with_name(f"{REGISTRY_PATH.name}.lock")
        lock_flags = os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0)
        descriptor = os.open(lock_path, lock_flags, 0o600)
        locked = False
        try:
            os.fchmod(descriptor, 0o600)
            if fcntl is not None:
                fcntl.flock(descriptor, fcntl.LOCK_EX)
                locked = True
            yield
        finally:
            if locked:
                fcntl.flock(descriptor, fcntl.LOCK_UN)
            os.close(descriptor)


def _load_registry() -> Dict[str, Any]:
    if not REGISTRY_PATH.is_file():
        return _empty_registry()
    try:
        os.chmod(REGISTRY_PATH, 0o600)
        with REGISTRY_PATH.open(encoding="utf-8") as fh:
            data = json.load(fh)
        if not isinstance(data, dict) or not isinstance(data.get("keys"), dict):
            raise RuntimeError(
                "API key registry has an invalid structure; refusing to overwrite it"
            )
        return data
    except json.JSONDecodeError as exc:
        raise RuntimeError(
            "API key registry contains invalid JSON; refusing to overwrite it"
        ) from exc
    except OSError as exc:
        raise RuntimeError(
            "API key registry could not be read; check filesystem permissions"
        ) from exc


def _save_registry(data: Dict[str, Any]) -> None:
    REGISTRY_PATH.parent.mkdir(parents=True, exist_ok=True)
    records = data.setdefault("keys", {})
    for api_key in tuple(records):
        if not api_key.startswith("sha256:"):
            records.setdefault(_registry_key(api_key), records[api_key])
            records.pop(api_key, None)
    tmp = REGISTRY_PATH.with_suffix(".tmp")
    write_flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(tmp, write_flags, 0o600)
    os.fchmod(descriptor, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, REGISTRY_PATH)


def load_valid_keys() -> Set[str]:
    keys: Set[str] = set()
    env_keys = os.getenv("API_KEYS", "")
    if env_keys:
        keys |= _parse_keys(env_keys)
    if os.getenv("API_KEYS_DEMO", "false").lower() == "true":
        keys.add(os.getenv("API_KEY_DEMO", "csk_demo_cinesentiment_local"))
    with _registry_lock():
        reg = _load_registry()
        records = reg.get("keys", {})
        keys |= {
            key
            for key, record in records.items()
            if not key.startswith("sha256:") and _record_is_active(record)
        }
    return keys


def _redis_key(api_key: str) -> str:
    digest = hashlib.sha256(api_key.encode("utf-8")).hexdigest()
    return f"cinesentiment:api-key:{digest}"


def _registry_key(api_key: str) -> str:
    return "sha256:" + hashlib.sha256(api_key.encode("utf-8")).hexdigest()


def _record_is_active(record: Dict[str, Any]) -> bool:
    if not isinstance(record, dict):
        return False
    expires_at = record.get("expires_at")
    if not expires_at:
        return True
    try:
        expiry = datetime.fromisoformat(expires_at)
    except (TypeError, ValueError):
        return False
    if expiry.tzinfo is None:
        expiry = expiry.replace(tzinfo=timezone.utc)
    return expiry > datetime.now(timezone.utc)


def get_key_record(api_key: str) -> Optional[Dict[str, Any]]:
    client = redis_client()
    if client is not None:
        raw = client.get(_redis_key(api_key))
        try:
            record = json.loads(raw) if raw else None
        except (TypeError, json.JSONDecodeError):
            return None
        return record if record and _record_is_active(record) else None
    with _registry_lock():
        reg = _load_registry()
        records = reg.get("keys", {})
        record = records.get(_registry_key(api_key)) or records.get(api_key)
        return record if record and _record_is_active(record) else None


def register_key(
    api_key: str,
    *,
    tier: str = "pro",
    email: str = "",
    stripe_session_id: str = "",
    webhook_url: str = "",
    webhook_secret: str = "",
    expires_in_days: Optional[int] = None,
) -> Dict[str, Any]:
    now = datetime.now(timezone.utc)
    expires_at = None
    ttl = None
    if expires_in_days is not None:
        expires_in_days = int(expires_in_days)
        if not 1 <= expires_in_days <= 3650:
            raise ValueError("expires_in_days must be between 1 and 3650")
        expiry = now + timedelta(days=expires_in_days)
        expires_at = expiry.isoformat()
        ttl = max(1, int((expiry - now).total_seconds()))
    record = {
        "tier": tier,
        "email": email,
        "stripe_session_id": stripe_session_id,
        "webhook_url": webhook_url,
        "webhook_secret": webhook_secret or secrets.token_urlsafe(32),
        "created_at": now.isoformat(),
        "expires_at": expires_at,
        "key_id": api_key[:14],
    }
    client = redis_client()
    if client is not None:
        if ttl is None:
            client.set(_redis_key(api_key), json.dumps(record))
        else:
            client.set(_redis_key(api_key), json.dumps(record), ex=ttl)
        return record
    with _registry_lock():
        reg = _load_registry()
        reg.setdefault("keys", {})[_registry_key(api_key)] = record
        _save_registry(reg)
    return record


def update_key_webhook(api_key: str, webhook_url: str, webhook_secret: Optional[str] = None) -> bool:
    if get_key_record(api_key) is None:
        return False
    client = redis_client()
    if client is not None:
        key = _redis_key(api_key)
        return bool(
            client.eval(
                _UPDATE_WEBHOOK_SCRIPT,
                1,
                key,
                webhook_url.strip(),
                "1" if webhook_secret is not None else "0",
                webhook_secret.strip() if webhook_secret is not None else "",
            )
        )
    with _registry_lock():
        reg = _load_registry()
        records = reg.get("keys", {})
        record_key = _registry_key(api_key)
        legacy_key = api_key if api_key in records else None
        stored_key = record_key if record_key in records else legacy_key
        if stored_key is None:
            return False
        records[stored_key]["webhook_url"] = webhook_url.strip()
        if webhook_secret is not None:
            records[stored_key]["webhook_secret"] = webhook_secret.strip()
        _save_registry(reg)
    return True


def revoke_key(api_key: str) -> bool:
    """Revoke an operator-managed key; environment keys must be rotated in deployment config."""
    if not api_key:
        return False
    if api_key in _parse_keys(os.getenv("API_KEYS", "")):
        raise ValueError(
            "This key is configured via API_KEYS; remove it and redeploy to revoke it"
        )
    if (
        os.getenv("API_KEYS_DEMO", "false").lower() == "true"
        and api_key == os.getenv("API_KEY_DEMO", "csk_demo_cinesentiment_local")
    ):
        raise ValueError(
            "The demo key is configuration-managed; disable API_KEYS_DEMO to revoke it"
        )

    client = redis_client()
    if client is not None:
        return bool(client.delete(_redis_key(api_key)))

    with _registry_lock():
        reg = _load_registry()
        records = reg.get("keys", {})
        record_key = _registry_key(api_key)
        stored_key = record_key if record_key in records else api_key
        if stored_key not in records:
            return False
        records.pop(stored_key, None)
        _save_registry(reg)
        return True


def key_tier(api_key: str) -> str:
    if not api_key:
        return "free"
    rec = get_key_record(api_key)
    if rec:
        return rec.get("tier", "pro")
    if api_key.startswith("csk_live_"):
        return "pro"
    if api_key.startswith("csk_demo_"):
        return "developer"
    return "pro" if api_key in load_valid_keys() else "free"


def validate_api_key(api_key: Optional[str]) -> bool:
    if not api_key:
        return False
    if api_key in _parse_keys(os.getenv("API_KEYS", "")):
        return True
    if (
        os.getenv("API_KEYS_DEMO", "false").lower() == "true"
        and api_key == os.getenv("API_KEY_DEMO", "csk_demo_cinesentiment_local")
    ):
        return True
    client = redis_client()
    if client is not None:
        return get_key_record(api_key) is not None
    return get_key_record(api_key) is not None or api_key in load_valid_keys()


def daily_limit_for_tier(tier: str) -> int:
    return {
        "free": int(os.getenv("FREE_DAILY_LIMIT", "50")),
        "developer": int(os.getenv("DEVELOPER_DAILY_LIMIT", "500")),
        "pro": int(os.getenv("PRO_DAILY_LIMIT", "10000")),
    }.get(tier, 50)


def mask_key(api_key: str) -> str:
    if len(api_key) <= 8:
        return "***"
    return api_key[:7] + "…" + api_key[-4:]


def generate_key(prefix: str = "csk_live") -> str:
    return f"{prefix}_{secrets.token_urlsafe(24)}"


def developer_info(api_key: str) -> Dict[str, Any]:
    tier = key_tier(api_key) if validate_api_key(api_key) else "invalid"
    rec = get_key_record(api_key) or {}
    webhook_url = rec.get("webhook_url", "")
    return {
        "valid": tier != "invalid",
        "tier": tier,
        "key_mask": mask_key(api_key),
        "daily_limit": daily_limit_for_tier(tier) if tier != "invalid" else 0,
        "expires_at": rec.get("expires_at"),
        "webhook_configured": bool(webhook_url),
        "webhook_url_mask": (webhook_url[:32] + "…") if len(webhook_url) > 35 else webhook_url,
        "features": [
            "predict",
            "analyze",
            "explain",
            "batch_stream",
            "aspects",
            "webhooks",
            "multilingual",
        ],
    }
