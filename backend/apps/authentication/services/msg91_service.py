"""MSG91 OTP Widget verification and configuration service.

Architecture
------------
1. The browser loads ``otp-provider.js`` from ``verify.msg91.com`` (with
   automatic fallback to ``verify.phone91.com``) and initialises the widget
   with ``widgetId`` and ``tokenAuth`` using ``exposeMethods: true``.
2. ``window.sendOtp``, ``window.retryOtp``, and ``window.verifyOtp`` run inside
   the customer storefront and admin dashboard custom login screens.
3. Upon successful OTP entry, MSG91 returns a signed widget ``access-token`` to
   the browser, which sends it to our backend.
4. This service verifies that ``access-token`` server-to-server against
   ``https://control.msg91.com/api/v5/widget/verifyAccessToken`` using the
   server-only ``MSG91_AUTH_KEY``, checks that the verified mobile/email
   matches the account being signed into, and prevents token replay.
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import re

import requests
from django.conf import settings
from django.db import IntegrityError, transaction

from apps.authentication.models import ConsumedWidgetToken

from common.exceptions import BusinessRuleError, ValidationError

logger = logging.getLogger("apps.authentication.msg91")

PLACEHOLDER_TOKENS = {"", "{token}", "<token>", "your-token-auth"}


def msg91_widget_active() -> bool:
    """Return True when MSG91 OTP Widget is enabled and fully configured."""
    if not getattr(settings, "MSG91_OTP_ENABLED", False):
        return False
    widget_id = (getattr(settings, "MSG91_WIDGET_ID", "") or "").strip()
    token_auth = (getattr(settings, "MSG91_TOKEN_AUTH", "") or "").strip()
    auth_key = (getattr(settings, "MSG91_AUTH_KEY", "") or "").strip()
    return bool(
        widget_id
        and token_auth
        and token_auth.lower() not in PLACEHOLDER_TOKENS
        and auth_key
    )


def widget_public_config() -> dict:
    """Safe configuration payload for browser clients (never includes authkey)."""
    active = msg91_widget_active()
    widget_id = (getattr(settings, "MSG91_WIDGET_ID", "") or "").strip()
    token_auth = (getattr(settings, "MSG91_TOKEN_AUTH", "") or "").strip()
    if token_auth.lower() in PLACEHOLDER_TOKENS:
        token_auth = ""
    script_urls = list(
        getattr(
            settings,
            "MSG91_SCRIPT_URLS",
            [
                "https://verify.msg91.com/otp-provider.js",
                "https://verify.phone91.com/otp-provider.js",
            ],
        )
    )
    otp_length = (
        getattr(settings, "MSG91_OTP_LENGTH", 4)
        if active
        else getattr(settings, "OTP_LENGTH", 6)
    )
    return {
        "provider": "msg91" if active else "local",
        "enabled": active,
        "widget_id": widget_id,
        "token_auth": token_auth if active else "",
        "otp_length": otp_length,
        "script_urls": script_urls,
    }


def format_msg91_mobile(mobile_number: str) -> str:
    """Format an Indian mobile number for MSG91 widget (`91XXXXXXXXXX`, no `+`)."""
    digits = "".join(ch for ch in (mobile_number or "") if ch.isdigit())
    if len(digits) == 10:
        return f"91{digits}"
    if len(digits) == 11 and digits.startswith("0"):
        return f"91{digits[1:]}"
    if len(digits) == 12 and digits.startswith("91"):
        return digits
    return digits


def _last10_digits(value: str) -> str:
    digits = "".join(ch for ch in (value or "") if ch.isdigit())
    if len(digits) >= 10:
        return digits[-10:]
    return ""


def _decode_jwt_payload_unverified(token: str) -> dict:
    """Read JWT claims ONLY after MSG91's server endpoint confirmed validity."""
    parts = (token or "").split(".")
    if len(parts) != 3:
        return {}
    payload_b64 = parts[1]
    padding = "=" * (-len(payload_b64) % 4)
    try:
        raw = base64.urlsafe_b64decode(payload_b64 + padding)
        parsed = json.loads(raw.decode("utf-8"))
        return parsed if isinstance(parsed, dict) else {}
    except Exception:
        return {}


def _extract_identifiers(body: dict, access_token: str) -> tuple[set[str], set[str]]:
    """Collect verified 10-digit phones and lowercased emails from MSG91 response."""
    phones: set[str] = set()
    emails: set[str] = set()

    candidates: list[object] = [body]
    if isinstance(body.get("data"), dict):
        candidates.append(body["data"])
    if isinstance(body.get("message"), dict):
        candidates.append(body["message"])

    # Fallback to JWT payload claims ONLY because MSG91 already verified the token
    jwt_claims = _decode_jwt_payload_unverified(access_token)
    if jwt_claims:
        candidates.append(jwt_claims)

    keys = (
        "mobile",
        "phone",
        "phone_number",
        "mobile_number",
        "identifier",
        "email",
        "email_id",
        "receiver",
        "to",
        "sub",
        "message",
    )

    email_re = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")

    for src in candidates:
        if not isinstance(src, dict):
            continue
        for key in keys:
            val = src.get(key)
            if not isinstance(val, (str, int)):
                continue
            text = str(val).strip()
            if not text:
                continue
            if "@" in text and email_re.match(text):
                emails.add(text.lower())
            digits_only = "".join(ch for ch in text if ch.isdigit())
            if 10 <= len(digits_only) <= 13:
                phones.add(digits_only[-10:])

    return phones, emails


def _is_msg91_success(status_code: int, body: dict) -> bool:
    if status_code != 200 or not isinstance(body, dict):
        return False
    resp_type = str(body.get("type", "")).strip().lower()
    resp_status = str(body.get("status", "")).strip().lower()
    if resp_type == "error" or resp_status in {"error", "fail", "failed"}:
        return False
    if resp_type == "success" or resp_status == "success" or body.get("success") is True:
        return True
    return False


def verify_widget_access_token(
    *,
    access_token: str,
    expected_mobile: str | None = None,
    expected_email: str | None = None,
) -> dict:
    """Verify a MSG91 widget ``access-token`` server-side and check ownership."""
    token = (access_token or "").strip()
    if not token:
        raise ValidationError(
            message="Missing OTP verification token.",
            code="otp_invalid",
        )

    auth_key = (getattr(settings, "MSG91_AUTH_KEY", "") or "").strip()
    if not auth_key:
        raise BusinessRuleError(
            message="MSG91 server authentication key (MSG91_AUTH_KEY) is not configured.",
            code="otp_provider_not_configured",
            status_code=503,
        )

    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    if ConsumedWidgetToken.objects.filter(token_hash=token_hash).exists():
        raise ValidationError(
            message="This verification code has already been used. Request a new one.",
            code="otp_already_used",
        )

    verify_url = getattr(
        settings,
        "MSG91_VERIFY_TOKEN_URL",
        "https://control.msg91.com/api/v5/widget/verifyAccessToken",
    )

    try:
        response = requests.post(
            verify_url,
            json={"authkey": auth_key, "access-token": token},
            headers={
                "Content-Type": "application/json",
                "Accept": "application/json",
            },
            timeout=10,
        )
    except requests.RequestException as exc:
        logger.warning("MSG91 verifyAccessToken request failed: %s", type(exc).__name__)
        raise BusinessRuleError(
            message="Could not reach OTP verification provider. Please try again.",
            code="otp_provider_unavailable",
            status_code=503,
        ) from exc

    try:
        body = response.json()
    except ValueError as exc:
        logger.warning(
            "MSG91 verifyAccessToken returned non-JSON (status=%s)",
            response.status_code,
        )
        raise BusinessRuleError(
            message="Unexpected response from OTP verification provider.",
            code="otp_provider_unavailable",
            status_code=503,
        ) from exc

    if not _is_msg91_success(response.status_code, body):
        logger.info(
            "MSG91 rejected widget token (status=%s, keys=%s)",
            response.status_code,
            sorted(body.keys()) if isinstance(body, dict) else [],
        )
        raise ValidationError(
            message="That verification code is invalid or expired.",
            code="otp_invalid",
        )

    phones, emails = _extract_identifiers(body, token)

    # Check expected identity binding so a token verified for handset/email A
    # cannot be replayed to sign in as handset/email B.
    matched = False
    if expected_mobile and expected_email:
        want_phone = _last10_digits(expected_mobile)
        want_email = expected_email.strip().lower()
        matched = (bool(want_phone) and want_phone in phones) or (
            bool(want_email) and want_email in emails
        )
    elif expected_mobile:
        want_phone = _last10_digits(expected_mobile)
        matched = bool(want_phone) and want_phone in phones
    elif expected_email:
        want_email = expected_email.strip().lower()
        matched = bool(want_email) and want_email in emails
    else:
        matched = bool(phones or emails)

    if not matched:
        logger.warning(
            "MSG91 verified token identity mismatch (phones_found=%s, emails_found=%s)",
            bool(phones),
            bool(emails),
        )
        raise ValidationError(
            message="That verification code does not match this account.",
            code="otp_invalid",
        )

    # Database uniqueness coordinates workers and prevents concurrent replay.
    # A savepoint keeps the caller's transaction usable after a conflict.
    try:
        with transaction.atomic():
            ConsumedWidgetToken.objects.create(token_hash=token_hash)
    except IntegrityError as exc:
        raise ValidationError(
            message="This verification code has already been used. Request a new one.",
            code="otp_already_used",
        ) from exc
    return {
        "verified": True,
        "phones": sorted(phones),
        "emails": sorted(emails),
    }
