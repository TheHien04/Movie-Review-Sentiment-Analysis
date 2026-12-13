"""Developer, usage, webhook, and billing endpoints."""
from __future__ import annotations

import secrets
from dataclasses import dataclass
from typing import Any, Callable

from flask import Flask, jsonify, request


@dataclass(frozen=True)
class DeveloperRouteServices:
    """Application services needed by the developer-facing HTTP routes."""

    log_request: Callable[[str], Callable]
    logger: Any
    get_api_key: Callable[[], str]
    get_api_usage: Callable[[], int]
    client_daily_limit: Callable[[], int]
    usage_day_key: Callable[[], str]
    key_tier: Callable[[str], str]
    validate_api_key: Callable[[str], bool]
    daily_limit_for_tier: Callable[[str], int]
    developer_info: Callable[[str], dict]
    get_key_record: Callable[[str], dict | None]
    update_key_webhook: Callable[[str, str, str], bool]
    register_key: Callable[..., Any]
    validate_webhook_url: Callable[[str], str | None]
    build_batch_payload: Callable[..., dict]
    dispatch_webhook: Callable[..., dict]
    model_source: str
    create_checkout_session: Callable[[str], dict]
    handle_stripe_webhook: Callable[[bytes, str], dict]
    stripe_enabled: Callable[[], bool]


def register_developer_routes(
    app: Flask, services: DeveloperRouteServices
) -> None:
    """Register routes using application-owned quota and key services."""
    s = services

    @app.get("/api/usage")
    @s.log_request("usage")
    def api_usage():
        """Usage summary for product UI (per IP or API key per day)."""
        count = s.get_api_usage()
        limit = s.client_daily_limit()
        key = s.get_api_key()
        tier = s.key_tier(key) if key and s.validate_api_key(key) else "free"
        return jsonify(
            {
                "date": s.usage_day_key(),
                "count": count,
                "daily_limit": limit,
                "remaining": max(0, limit - count),
                "tier": tier,
                "api_key_valid": bool(key and s.validate_api_key(key)),
            }
        )

    @app.get("/api/developer/me")
    @s.log_request("developer_me")
    def api_developer_me():
        """Return API-key tier and usage for the developer portal."""
        key = s.get_api_key()
        if not key:
            return jsonify(
                {"error": "X-API-Key or Authorization: Bearer required"}
            ), 401
        info = s.developer_info(key)
        if not info["valid"]:
            return jsonify({"error": "Invalid API key"}), 403
        count = s.get_api_usage()
        limit = s.daily_limit_for_tier(info["tier"])
        info["usage"] = {
            "date": s.usage_day_key(),
            "count": count,
            "daily_limit": limit,
            "remaining": max(0, limit - count),
        }
        return jsonify(info)

    @app.route("/api/developer/webhook", methods=["PUT", "POST"])
    @s.log_request("developer_webhook")
    def api_developer_webhook():
        """Configure a signed outbound webhook for an operator-managed key."""
        key = s.get_api_key()
        if not key:
            return jsonify({"error": "Valid X-API-Key required"}), 401
        try:
            key_valid = s.validate_api_key(key)
        except Exception as exc:
            s.logger.error(
                "webhook key validation failed (%s)", type(exc).__name__
            )
            return jsonify({"error": "API key service unavailable"}), 503
        if not key_valid:
            return jsonify({"error": "Valid X-API-Key required"}), 401
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return jsonify({"error": "A JSON object is required"}), 400
        url_value = data.get("webhook_url")
        if not isinstance(url_value, str):
            return jsonify({"error": "webhook_url must be a string"}), 400
        url = url_value.strip()
        supplied_secret = data.get("webhook_secret")
        if not url:
            return jsonify({"error": "webhook_url required"}), 400
        if len(url) > 2048:
            return jsonify(
                {"error": "webhook_url must be at most 2048 characters"}
            ), 400
        if supplied_secret is not None and not isinstance(
            supplied_secret, str
        ):
            return jsonify({"error": "webhook_secret must be a string"}), 400
        secret = (
            supplied_secret.strip()
            if supplied_secret
            else secrets.token_urlsafe(32)
        )
        if len(secret) < 32:
            return jsonify(
                {"error": "webhook_secret must contain at least 32 characters"}
            ), 400
        webhook_error = s.validate_webhook_url(url)
        if webhook_error:
            return jsonify({"error": webhook_error}), 400
        try:
            record = s.get_key_record(key)
            if record is None:
                if not s.validate_api_key(key):
                    return jsonify(
                        {"error": "Invalid or expired API key"}
                    ), 403
                s.register_key(
                    key,
                    tier=s.key_tier(key),
                    webhook_url=url,
                    webhook_secret=secret,
                )
            elif not s.update_key_webhook(key, url, secret):
                return jsonify(
                    {"error": "API key was revoked or expired"}
                ), 403
        except Exception as exc:
            s.logger.error(
                "webhook configuration failed (%s)", type(exc).__name__
            )
            return jsonify(
                {"error": "Webhook configuration service unavailable"}
            ), 503
        return jsonify(
            {
                "ok": True,
                "webhook_url": url[:64] + ("…" if len(url) > 64 else ""),
                "webhook_secret": secret,
                "secret_note": (
                    "Store this secret now; it is returned only when set "
                    "or rotated."
                ),
            }
        )

    @app.post("/api/webhooks/test")
    @s.log_request("webhook_test")
    def api_webhook_test():
        """Send a test payload to the configured webhook."""
        key = s.get_api_key()
        if not key or not s.validate_api_key(key):
            return jsonify({"error": "Valid X-API-Key required"}), 401
        record = s.get_key_record(key) or {}
        url = record.get("webhook_url", "")
        if not url:
            return jsonify(
                {"error": "Configure webhook_url first via PUT "
                 "/api/developer/webhook"}
            ), 400
        payload = s.build_batch_payload(
            "webhook.test",
            [
                {
                    "text": "Test review — stunning visuals.",
                    "label": 1,
                    "confidence": 0.91,
                }
            ],
            filename="test.csv",
            model_source=s.model_source,
            total=1,
        )
        result = s.dispatch_webhook(
            url, record.get("webhook_secret", ""), payload
        )
        return jsonify(result), 200 if result.get("ok") else 502

    @app.post("/api/billing/checkout")
    @s.log_request("billing_checkout")
    def api_billing_checkout():
        """Create a Stripe Checkout session when billing is configured."""
        data = request.get_json() or {}
        result = s.create_checkout_session(data.get("email", ""))
        if "error" in result:
            status = (
                503
                if result.get("code") == "billing_not_configured"
                else 400
            )
            return jsonify(result), status
        return jsonify(result)

    @app.post("/api/billing/webhook")
    def api_billing_stripe_webhook():
        """Provision Pro API keys from successful Stripe checkout events."""
        result = s.handle_stripe_webhook(
            request.get_data(), request.headers.get("Stripe-Signature", "")
        )
        if "error" in result:
            return jsonify(result), 400
        return jsonify(result)

    @app.get("/api/billing/status")
    def api_billing_status():
        return jsonify({"stripe_enabled": s.stripe_enabled()})
