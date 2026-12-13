"""Atomic request quotas with Redis-backed production state."""
from __future__ import annotations

import hashlib
import threading
from datetime import datetime, timedelta, timezone

from backend.services.shared_state import redis_client

_lock = threading.Lock()
_local_counts: dict[str, int] = {}

_RESERVE_REQUEST_SCRIPT = """
local daily = tonumber(redis.call('GET', KEYS[1]) or '0')
local window = tonumber(redis.call('GET', KEYS[2]) or '0')
local amount = tonumber(ARGV[1])
local daily_limit = tonumber(ARGV[2])
local window_limit = tonumber(ARGV[3])
if daily + amount > daily_limit then
  return -1
end
if window + 1 > window_limit then
  return -2
end
local daily_value = redis.call('INCRBY', KEYS[1], amount)
if daily_value == amount then
  redis.call('EXPIRE', KEYS[1], tonumber(ARGV[4]))
end
local window_value = redis.call('INCR', KEYS[2])
if window_value == 1 then
  redis.call('EXPIRE', KEYS[2], tonumber(ARGV[5]))
end
return daily_value
"""


def usage_day() -> str:
    return datetime.now(timezone.utc).date().isoformat()


def _subject_digest(subject: str) -> str:
    return hashlib.sha256(subject.encode("utf-8")).hexdigest()


def _key(subject: str, day: str) -> str:
    return f"cinesentiment:daily-usage:{day}:{_subject_digest(subject)}"


def _window_key(subject: str, bucket: int) -> str:
    return f"cinesentiment:window-usage:{bucket}:{_subject_digest(subject)}"


def reserve_request_quota(
    subject: str,
    daily_limit: int,
    window_limit: int,
    *,
    amount: int = 1,
    window_seconds: int = 60,
) -> tuple[int | None, str | None]:
    """Reserve daily and short-window quota together, or reserve neither.

    The return status is ``daily``, ``window``, or ``None`` when successful.
    """
    amount = max(1, int(amount))
    daily_limit = max(0, int(daily_limit))
    window_limit = max(0, int(window_limit))
    window_seconds = max(1, int(window_seconds))
    now = datetime.now(timezone.utc)
    bucket = int(now.timestamp()) // window_seconds
    daily_key = _key(subject, now.date().isoformat())
    window_key = _window_key(subject, bucket)
    client = redis_client()
    if client is not None:
        next_day = datetime.combine(
            now.date() + timedelta(days=1), datetime.min.time(), timezone.utc
        )
        daily_ttl = max(60, int((next_day - now).total_seconds()) + 3600)
        result = int(
            client.eval(
                _RESERVE_REQUEST_SCRIPT,
                2,
                daily_key,
                window_key,
                amount,
                daily_limit,
                window_limit,
                daily_ttl,
                window_seconds + 5,
            )
        )
        if result == -1:
            return None, "daily"
        if result == -2:
            return None, "window"
        return result, None

    with _lock:
        current_daily = _local_counts.get(daily_key, 0)
        current_window = _local_counts.get(window_key, 0)
        if current_daily + amount > daily_limit:
            return None, "daily"
        if current_window + 1 > window_limit:
            return None, "window"
        daily_value = current_daily + amount
        _local_counts[daily_key] = daily_value
        _local_counts[window_key] = current_window + 1
        if len(_local_counts) > 4096:
            current_day = now.date().isoformat()
            first_live_bucket = bucket - 1
            for stale_key in tuple(_local_counts):
                if (
                    stale_key.startswith("cinesentiment:daily-usage:")
                    and f":{current_day}:" not in stale_key
                ):
                    _local_counts.pop(stale_key, None)
                elif stale_key.startswith("cinesentiment:window-usage:"):
                    try:
                        key_bucket = int(stale_key.split(":")[-2])
                    except ValueError:
                        _local_counts.pop(stale_key, None)
                    else:
                        if key_bucket < first_live_bucket:
                            _local_counts.pop(stale_key, None)
        return daily_value, None


def daily_usage(subject: str) -> int:
    key = _key(subject, usage_day())
    client = redis_client()
    if client is not None:
        return int(client.get(key) or 0)
    with _lock:
        return _local_counts.get(key, 0)
