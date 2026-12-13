"""
Stripe billing — checkout sessions + webhook provisioning of Pro API keys.
"""
from __future__ import annotations

import logging
import os
from typing import Any, Dict, Optional

from backend.services.api_keys import generate_key, register_key

logger = logging.getLogger(__name__)

STRIPE_SECRET_KEY = os.getenv("STRIPE_SECRET_KEY", "").strip()
STRIPE_WEBHOOK_SECRET = os.getenv("STRIPE_WEBHOOK_SECRET", "").strip()
STRIPE_PRICE_ID = os.getenv("STRIPE_PRICE_ID", "").strip()
APP_BASE_URL = os.getenv("APP_BASE_URL", "http://127.0.0.1:8000").rstrip("/")
PRICE_ID = STRIPE_PRICE_ID
BILLING_LIFECYCLE_READY = (
    os.getenv("BILLING_CUSTOMER_LIFECYCLE_READY", "false").lower() == "true"
)


def stripe_enabled() -> bool:
    return bool(
        os.getenv("BILLING_ENABLED", "false").lower() == "true"
        and STRIPE_SECRET_KEY
        and STRIPE_WEBHOOK_SECRET
        and PRICE_ID
        and APP_BASE_URL.startswith("https://")
        and BILLING_LIFECYCLE_READY
    )


def _stripe():
    import stripe

    stripe.api_key = STRIPE_SECRET_KEY
    return stripe


def create_checkout_session(email: str) -> Dict[str, Any]:
    """Create a real Stripe Checkout session when billing is configured."""
    email = (email or "").strip()
    if not email or "@" not in email:
        return {"error": "Valid email required"}

    if not stripe_enabled():
        return {
            "code": "billing_not_configured",
            "error": (
                "Billing is disabled until Stripe is configured and customer key delivery, "
                "expiry, and subscription revocation are operational. Set "
                "BILLING_CUSTOMER_LIFECYCLE_READY=true only after those processes are ready. "
                "An API key is not needed for local inference."
            ),
        }

    stripe = _stripe()
    line_items = [{"price": PRICE_ID, "quantity": 1}]
    session = stripe.checkout.Session.create(
        mode="subscription",
        customer_email=email,
        line_items=line_items,
        success_url=f"{APP_BASE_URL}/developer.html?checkout=success",
        cancel_url=f"{APP_BASE_URL}/developer.html?checkout=cancel",
        metadata={"product": "cinesentiment_pro"},
    )
    return {"mode": "stripe", "checkout_url": session.url, "session_id": session.id}


def handle_stripe_webhook(payload: bytes, sig_header: str) -> Dict[str, Any]:
    if not stripe_enabled():
        return {"error": "Stripe not configured"}
    stripe = _stripe()
    try:
        event = stripe.Webhook.construct_event(payload, sig_header, STRIPE_WEBHOOK_SECRET)
    except Exception as exc:
        logger.warning("Stripe webhook signature validation failed (%s)", type(exc).__name__)
        return {"error": "invalid_signature"}

    if event["type"] == "checkout.session.completed":
        session = event["data"]["object"]
        email = session.get("customer_email") or session.get("customer_details", {}).get("email", "")
        api_key = generate_key("csk_live")
        register_key(
            api_key,
            tier="pro",
            email=email or "",
            stripe_session_id=session.get("id", ""),
        )
        logger.info("Provisioned Pro API key for checkout session %s", session.get("id"))
        return {"ok": True, "provisioned": True, "key_mask": api_key[:7] + "…"}

    return {"ok": True, "ignored": event["type"]}
