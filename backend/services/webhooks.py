"""Signed outbound webhooks with public-address pinning to prevent SSRF."""
from __future__ import annotations

import hashlib
import hmac
import http.client
import ipaddress
import json
import logging
import os
import socket
import ssl
import time
from typing import Any, Dict, Optional
from urllib.parse import urlsplit

from backend.environment import is_development

logger = logging.getLogger(__name__)


def sign_payload(secret: str, body: bytes) -> str:
    return hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()


def build_batch_payload(
    event: str,
    results: list,
    *,
    filename: str = "",
    model_source: str = "",
    total: Optional[int] = None,
) -> Dict[str, Any]:
    return {
        "event": event,
        "timestamp": time.time(),
        "filename": filename,
        "model_source": model_source,
        "total": total if total is not None else len(results),
        "results": results,
    }


def _allowed_ports() -> set[int]:
    raw = os.getenv("WEBHOOK_ALLOWED_PORTS", "443")
    ports = {int(port.strip()) for port in raw.split(",") if port.strip().isdigit()}
    return {port for port in ports if 1 <= port <= 65535}


def _resolve_destination(hostname: str, port: int) -> str:
    results = socket.getaddrinfo(hostname, port, type=socket.SOCK_STREAM)
    addresses = {item[4][0].split("%", 1)[0] for item in results}
    if not addresses:
        raise ValueError("webhook_host_unresolved")

    allow_private = is_development() and os.getenv(
        "WEBHOOK_ALLOW_PRIVATE_NETWORKS", "false"
    ).lower() == "true"
    parsed = [ipaddress.ip_address(address) for address in addresses]
    if not allow_private and any(not address.is_global for address in parsed):
        raise ValueError("webhook_destination_not_public")
    return sorted(addresses)[0]


def validate_webhook_url(url: str) -> Optional[str]:
    """Validate a callback target before saving it; dispatch still resolves and pins again."""
    if (
        not url
        or len(url) > 2048
        or any(char.isspace() or ord(char) < 0x20 or ord(char) == 0x7F for char in url)
    ):
        return "invalid_webhook_url"
    try:
        parsed = urlsplit(url)
        hostname = parsed.hostname
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        if (
            parsed.scheme not in {"https", "http"}
            or not hostname
            or parsed.username is not None
            or parsed.password is not None
            or parsed.fragment
            or port not in _allowed_ports()
        ):
            return "invalid_webhook_url"
        if parsed.scheme == "http" and not (
            is_development()
            and os.getenv("WEBHOOK_ALLOW_INSECURE_HTTP", "false").lower() == "true"
        ):
            return "webhook_https_required"
        hostname = hostname.encode("idna").decode("ascii")
        _resolve_destination(hostname, port)
        return None
    except ValueError as exc:
        return str(exc) if str(exc).startswith("webhook_") else "invalid_webhook_url"
    except Exception:
        return "webhook_host_unresolved"


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    def __init__(self, host: str, port: int, address: str, timeout: float):
        super().__init__(host, port=port, timeout=timeout, context=ssl.create_default_context())
        self._resolved_address = address

    def connect(self) -> None:
        raw = socket.create_connection(
            (self._resolved_address, self.port), self.timeout, self.source_address
        )
        self.sock = self._context.wrap_socket(raw, server_hostname=self.host)


class _PinnedHTTPConnection(http.client.HTTPConnection):
    def __init__(self, host: str, port: int, address: str, timeout: float):
        super().__init__(host, port=port, timeout=timeout)
        self._resolved_address = address

    def connect(self) -> None:
        self.sock = socket.create_connection(
            (self._resolved_address, self.port), self.timeout, self.source_address
        )


def dispatch_webhook(
    url: str,
    secret: str,
    payload: Dict[str, Any],
    *,
    timeout: float = 10.0,
) -> Dict[str, Any]:
    """POST a signed event without following redirects or resolving twice."""
    if (
        not url
        or len(url) > 2048
        or any(char.isspace() or ord(char) < 0x20 or ord(char) == 0x7F for char in url)
    ):
        return {"ok": False, "error": "invalid_webhook_url"}
    connection = None
    try:
        parsed = urlsplit(url)
        hostname = parsed.hostname
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        if (
            parsed.scheme not in {"https", "http"}
            or not hostname
            or parsed.username is not None
            or parsed.password is not None
            or parsed.fragment
            or port not in _allowed_ports()
        ):
            return {"ok": False, "error": "invalid_webhook_url"}
        if parsed.scheme == "http" and not (
            is_development()
            and os.getenv("WEBHOOK_ALLOW_INSECURE_HTTP", "false").lower() == "true"
        ):
            return {"ok": False, "error": "webhook_https_required"}

        hostname = hostname.encode("idna").decode("ascii")
        address = _resolve_destination(hostname, port)
        body = json.dumps(payload, default=str, ensure_ascii=False).encode("utf-8")
        if len(body) > 1_000_000:
            return {"ok": False, "error": "webhook_payload_too_large"}
        signature = sign_payload(secret or "", body)
        connection_type = (
            _PinnedHTTPSConnection if parsed.scheme == "https" else _PinnedHTTPConnection
        )
        connection = connection_type(hostname, port, address, timeout)
        path = parsed.path or "/"
        if parsed.query:
            path = f"{path}?{parsed.query}"
        host_header = f"[{hostname}]" if ":" in hostname else hostname
        default_port = 443 if parsed.scheme == "https" else 80
        if port != default_port:
            host_header = f"{host_header}:{port}"
        connection.request(
            "POST",
            path,
            body=body,
            headers={
                "Host": host_header,
                "Content-Type": "application/json",
                "Content-Length": str(len(body)),
                "User-Agent": "CineSentiment-Webhook/2.0",
                "X-CineSentiment-Signature": f"sha256={signature}",
                "X-CineSentiment-Event": str(payload.get("event", "unknown")),
            },
        )
        response = connection.getresponse()
        result = {"ok": 200 <= response.status < 300, "status_code": response.status}
        response.close()
        return result
    except Exception as exc:
        logger.warning("Webhook dispatch failed (%s)", type(exc).__name__)
        return {"ok": False, "error": "webhook_delivery_failed"}
    finally:
        if connection is not None:
            connection.close()
