"""Authenticated encryption for opaque URL tokens.

The encryption key stays on the server. Clients receive an opaque token and
send it to the gateway; they never need the key. The gateway middleware rewrites
an authenticated token back to its logical URL before Django resolves the
request, so normal middleware, authentication and view handling still run.

This module deliberately uses AES-256-GCM rather than Base64 or a plain
obfuscation function. Tokens are authenticated: changing any byte makes them
invalid instead of silently changing the destination.
"""

from __future__ import annotations

import base64
import binascii
import json
import os
import re
from dataclasses import dataclass
from urllib.parse import unquote, urlsplit

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured


VERSION = 1
KIND_API = "api"
KIND_PAGE = "page"
PAGE_APPS = frozenset({"customer", "admin", "mobile"})
ASSET_PREFIX = "/__secure_assets/"
_KIND_BYTES = {KIND_API: b"A", KIND_PAGE: b"P"}
_BYTE_KINDS = {value: key for key, value in _KIND_BYTES.items()}
_NONCE_SIZE = 12
_TAG_SIZE = 16
_TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]+$")
_AAD_PREFIX = b"ums-mart-encrypted-url-v1:"


class InvalidEncryptedURL(ValueError):
    """Raised when a token is malformed, tampered with, or for another key."""


@dataclass(frozen=True)
class DecodedURL:
    """A validated logical URL and the gateway/application it belongs to."""

    path: str
    kind: str
    app: str | None = None


def _key() -> bytes:
    """Read a 32-byte base64url key without ever logging its value."""

    encoded = getattr(settings, "ENCRYPTED_URL_KEY", "") or ""
    if not encoded:
        raise ImproperlyConfigured(
            "ENCRYPTED_URL_KEY is required when encrypted URLs are enabled. "
            "Set it to a base64url-encoded 32-byte random key in the VPS "
            "environment; do not commit it."
        )
    try:
        raw = encoded.encode("ascii")
        raw += b"=" * (-len(raw) % 4)
        key = base64.b64decode(raw, altchars=b"-_", validate=True)
    except (UnicodeEncodeError, ValueError, binascii.Error) as exc:
        raise ImproperlyConfigured(
            "ENCRYPTED_URL_KEY must be a base64url-encoded 32-byte key."
        ) from exc
    if len(key) != 32:
        raise ImproperlyConfigured(
            "ENCRYPTED_URL_KEY must decode to exactly 32 bytes."
        )
    return key


def _cipher():
    # Import lazily so installations with the feature disabled do not need to
    # initialize cryptography during Django startup. The dependency is pinned
    # in requirements.txt for installations that enable the feature.
    try:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    except ImportError as exc:  # pragma: no cover - dependency installation issue
        raise ImproperlyConfigured(
            "Encrypted URLs require the cryptography package. Install the "
            "updated backend requirements before enabling the feature."
        ) from exc
    return AESGCM(_key())


def _prefix() -> str:
    prefix = getattr(settings, "ENCRYPTED_URL_PREFIX", "/_secure/") or "/_secure/"
    if not prefix.startswith("/") or prefix == "/" or "?" in prefix or "#" in prefix:
        raise ImproperlyConfigured("ENCRYPTED_URL_PREFIX must be a URL path prefix.")
    return prefix if prefix.endswith("/") else prefix + "/"


def secure_url_prefix() -> str:
    """Return the public API gateway prefix used in generated URLs."""

    return _prefix()


def secure_page_prefix() -> str:
    """Return the separate prefix used for browser page tokens."""

    prefix = getattr(settings, "ENCRYPTED_PAGE_PREFIX", "/_pages/") or "/_pages/"
    if not prefix.startswith("/") or prefix == "/" or "?" in prefix or "#" in prefix:
        raise ImproperlyConfigured("ENCRYPTED_PAGE_PREFIX must be a URL path prefix.")
    return prefix if prefix.endswith("/") else prefix + "/"


def secure_url_for(token: str, kind: str = KIND_API, app: str = "customer") -> str:
    """Build the opaque browser/API URL for an encrypted token."""

    if kind == KIND_PAGE:
        if not isinstance(app, str) or app not in PAGE_APPS:
            raise InvalidEncryptedURL("Unsupported page application.")
        return f"{secure_page_prefix()}{token}/"
    return f"{_prefix()}{token}/"


def validate_logical_url(logical_url: str, kind: str = KIND_API) -> str:
    """Validate and return a relative logical URL before encrypting it.

    Only same-site absolute paths are accepted. This prevents the issuance
    endpoint from becoming an open redirect or a way to encrypt arbitrary
    external URLs. API tokens are restricted to the API namespace.
    """

    if not isinstance(kind, str) or kind not in _KIND_BYTES:
        raise InvalidEncryptedURL("Unsupported URL kind.")
    if not isinstance(logical_url, str) or not logical_url:
        raise InvalidEncryptedURL("A logical URL is required.")
    if len(logical_url) > 2048:
        raise InvalidEncryptedURL("The logical URL is too long.")
    if any(ord(char) < 32 or ord(char) == 127 for char in logical_url):
        raise InvalidEncryptedURL("The logical URL contains control characters.")
    if "\\" in logical_url:
        raise InvalidEncryptedURL("The logical URL contains an invalid character.")

    try:
        parts = urlsplit(logical_url)
    except ValueError as exc:
        raise InvalidEncryptedURL("The logical URL is invalid.") from exc
    if parts.scheme or parts.netloc:
        raise InvalidEncryptedURL("Only same-site URL paths are allowed.")
    # API fragments never reach a server. Page tokens can carry a fragment so
    # the SPA can restore it after decoding without putting it in the address
    # bar in plaintext.
    if parts.fragment and kind != KIND_PAGE:
        raise InvalidEncryptedURL("API URL fragments are not allowed.")
    path = parts.path
    if not path.startswith("/") or path.startswith("//") or "//" in path:
        raise InvalidEncryptedURL("The logical URL must be an absolute path.")
    decoded_path = unquote(path)
    if any(segment == ".." for segment in decoded_path.split("/")):
        raise InvalidEncryptedURL("Parent path segments are not allowed.")

    prefixes = (_prefix(), secure_page_prefix(), ASSET_PREFIX)
    if any(path == item.rstrip("/") or path.startswith(item) for item in prefixes):
        raise InvalidEncryptedURL("Encrypted URLs cannot be nested.")
    control_path = path.rstrip("/") or "/"
    if control_path in {"/api/v1/secure-url", "/api/v1/secure-url/decode"}:
        raise InvalidEncryptedURL("The token control endpoint cannot be encrypted.")
    if kind == KIND_API and not (path == "/api" or path.startswith("/api/")):
        raise InvalidEncryptedURL("API tokens must target the API namespace.")
    if kind == KIND_PAGE and (path == "/api" or path.startswith("/api/")):
        raise InvalidEncryptedURL("Page tokens cannot target the API namespace.")

    # Keep the original query encoding. A page fragment is encrypted too; API
    # fragments remain forbidden because they are not sent to the gateway.
    fragment = f"#{parts.fragment}" if kind == KIND_PAGE and parts.fragment else ""
    return path + (f"?{parts.query}" if parts.query else "") + fragment


def encrypt_logical_url(
    logical_url: str, kind: str = KIND_API, app: str | None = None
) -> str:
    """Encrypt a logical URL into a URL-safe authenticated token."""

    logical_url = validate_logical_url(logical_url, kind=kind)
    if kind == KIND_PAGE:
        app = app or "customer"
        if not isinstance(app, str) or app not in PAGE_APPS:
            raise InvalidEncryptedURL("Unsupported page application.")
        payload_data = {"path": logical_url, "app": app}
    else:
        app = None
        payload_data = {"path": logical_url}
    kind_byte = _KIND_BYTES[kind]
    payload = json.dumps(
        payload_data, separators=(",", ":"), sort_keys=True
    ).encode("utf-8")
    nonce = os.urandom(_NONCE_SIZE)
    associated_data = _AAD_PREFIX + kind_byte
    ciphertext = _cipher().encrypt(nonce, payload, associated_data)
    raw = bytes((VERSION,)) + kind_byte + nonce + ciphertext
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def decrypt_logical_url(token: str, expected_kind: str | None = None) -> DecodedURL:
    """Authenticate and decrypt a token, returning its validated destination."""

    if not isinstance(token, str) or not token or len(token) > 8192:
        raise InvalidEncryptedURL("Invalid encrypted URL.")
    if not _TOKEN_RE.fullmatch(token):
        raise InvalidEncryptedURL("Invalid encrypted URL.")
    try:
        encoded = token.encode("ascii")
        encoded += b"=" * (-len(encoded) % 4)
        raw = base64.b64decode(encoded, altchars=b"-_", validate=True)
    except (UnicodeEncodeError, ValueError, binascii.Error) as exc:
        raise InvalidEncryptedURL("Invalid encrypted URL.") from exc

    minimum = 1 + 1 + _NONCE_SIZE + _TAG_SIZE + 2
    if len(raw) < minimum or raw[0] != VERSION:
        raise InvalidEncryptedURL("Invalid encrypted URL.")
    kind = _BYTE_KINDS.get(raw[1:2])
    if kind is None or (expected_kind is not None and kind != expected_kind):
        raise InvalidEncryptedURL("Invalid encrypted URL.")

    nonce = raw[2 : 2 + _NONCE_SIZE]
    ciphertext = raw[2 + _NONCE_SIZE :]
    associated_data = _AAD_PREFIX + raw[1:2]
    try:
        plaintext = _cipher().decrypt(nonce, ciphertext, associated_data)
        payload = json.loads(plaintext.decode("utf-8"))
    except Exception as exc:
        # AES-GCM's InvalidTag and JSON decoding errors are intentionally not
        # exposed to callers; all invalid tokens have the same public error.
        if isinstance(exc, ImproperlyConfigured):
            raise
        raise InvalidEncryptedURL("Invalid encrypted URL.") from exc

    expected_keys = {"path", "app"} if kind == KIND_PAGE else {"path"}
    if not isinstance(payload, dict) or set(payload) != expected_keys:
        raise InvalidEncryptedURL("Invalid encrypted URL.")
    app = payload.get("app") if kind == KIND_PAGE else None
    if kind == KIND_PAGE and (not isinstance(app, str) or app not in PAGE_APPS):
        raise InvalidEncryptedURL("Invalid encrypted URL.")
    try:
        logical_url = validate_logical_url(payload["path"], kind=kind)
    except (InvalidEncryptedURL, TypeError) as exc:
        raise InvalidEncryptedURL("Invalid encrypted URL.") from exc
    return DecodedURL(path=logical_url, kind=kind, app=app)
