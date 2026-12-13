"""Application environment helpers with compatibility for legacy FLASK_ENV."""
from __future__ import annotations

import os


def environment_name() -> str:
    return (
        os.getenv("APP_ENV") or os.getenv("FLASK_ENV") or "development"
    ).strip().lower()


def is_development() -> bool:
    return environment_name() in {"development", "dev", "local"}
