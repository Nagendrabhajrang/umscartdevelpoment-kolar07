"""Rewrite opaque encrypted URL tokens before Django URL resolution.

The token is the only URL visible to the client. Once authenticated, the
middleware restores the logical path and query string on the request so all
normal Django middleware, authentication, CSRF and view handling continue to
work without a second proxy or a second application server.
"""

from __future__ import annotations

import json
import re
from urllib.parse import urljoin, urlsplit

from django.conf import settings
from django.http import JsonResponse, QueryDict

from .url_security import (
    KIND_API,
    InvalidEncryptedURL,
    decrypt_logical_url,
    encrypt_logical_url,
    secure_url_for,
    secure_url_prefix,
)


class EncryptedURLMiddleware:
    """Authenticate ``/_secure/<token>/`` requests and restore their target."""

    def __init__(self, get_response):
        self.get_response = get_response

    @staticmethod
    def _error(status: int = 400) -> JsonResponse:
        return JsonResponse(
            {
                "error": {
                    "code": "invalid_encrypted_url",
                    "message": "The encrypted URL is invalid.",
                    "status": status,
                }
            },
            status=status,
        )

    @staticmethod
    def _rewrite_redirect(request, response):
        """Keep Django redirects from revealing a decrypted API destination."""

        if not hasattr(request, "secure_url_original_path_info"):
            return
        location = response.get("Location")
        if not location:
            return
        try:
            parts = urlsplit(location)
            if parts.scheme or parts.netloc:
                # Only same-host absolute redirects belong to this gateway.
                if parts.netloc != request.get_host():
                    return
            elif not parts.path.startswith("/"):
                location = urljoin(request.path_info, location)
                parts = urlsplit(location)
            path = parts.path
            if not (path == "/api" or path.startswith("/api/")):
                return
            if path.startswith(secure_url_prefix()):
                return
            fragment = f"#{parts.fragment}" if parts.fragment else ""
            logical = (
                path
                + (f"?{parts.query}" if parts.query else "")
                + fragment
            )
            token = encrypt_logical_url(logical, kind=KIND_API)
            response["Location"] = secure_url_for(token, kind=KIND_API)
        except (InvalidEncryptedURL, TypeError, ValueError):
            # If a redirect cannot be represented safely, do not emit its
            # plaintext logical API destination.
            if response.get("Location") and "/api" in response["Location"]:
                # Never emit a plaintext API redirect as a fallback.
                del response["Location"]

    @staticmethod
    def _rewrite_pagination_value(request, value):
        """Return an opaque URL for a same-site API pagination link.

        DRF builds ``next``/``previous`` from the request's logical path.  The
        middleware has already restored that path for view code, so rewrite the
        link here instead of allowing it to disclose the plaintext API route.
        External links and non-API links are left alone.
        """

        if not isinstance(value, str) or not value:
            return value
        try:
            parts = urlsplit(value)
            if parts.scheme or parts.netloc:
                if not parts.netloc or parts.netloc.lower() != request.get_host().lower():
                    return value
                path = parts.path
                query = parts.query
                fragment = parts.fragment
            else:
                logical_base = getattr(
                    request, "secure_url_logical_path_info", request.path_info
                )
                resolved = urlsplit(urljoin(logical_base, value))
                path = resolved.path
                query = resolved.query
                fragment = resolved.fragment
            if not (path == "/api" or path.startswith("/api/")):
                return value
            logical = (
                path
                + (f"?{query}" if query else "")
                + (f"#{fragment}" if fragment else "")
            )
            token = encrypt_logical_url(logical, kind=KIND_API)
            secure = secure_url_for(token, kind=KIND_API)
            if parts.scheme or parts.netloc:
                return request.build_absolute_uri(secure)
            return secure
        except (InvalidEncryptedURL, TypeError, ValueError):
            # Do not fall back to a plaintext API pagination URL when it cannot
            # be represented safely. The caller omits that link.
            return None

    @classmethod
    def _rewrite_pagination(cls, request, value):
        """Recursively rewrite next/previous fields in JSON envelopes."""

        changed = False
        if isinstance(value, dict):
            for key, item in list(value.items()):
                if key in {"next", "previous"} and isinstance(item, str):
                    rewritten = cls._rewrite_pagination_value(request, item)
                    if rewritten is None:
                        del value[key]
                        changed = True
                    elif rewritten != item:
                        value[key] = rewritten
                        changed = True
                else:
                    changed = cls._rewrite_pagination(request, item) or changed
        elif isinstance(value, list):
            for item in value:
                changed = cls._rewrite_pagination(request, item) or changed
        return changed

    @classmethod
    def _rewrite_json_response(cls, request, response):
        """Keep paginated API responses opaque without changing other data."""

        if getattr(response, "streaming", False):
            return
        content_type = response.get("Content-Type", "").split(";", 1)[0].strip().lower()
        if content_type != "application/json":
            return
        # DRF responses are normally rendered by Django after the view. Render
        # here when necessary so this middleware sees the actual JSON bytes.
        if hasattr(response, "render") and not getattr(response, "is_rendered", True):
            response.render()
        try:
            payload = json.loads(response.content.decode("utf-8"))
        except (AttributeError, UnicodeDecodeError, TypeError, ValueError):
            return
        if not cls._rewrite_pagination(request, payload):
            return
        content = json.dumps(
            payload, ensure_ascii=False, separators=(",", ":")
        ).encode("utf-8")
        response.content = content
        if response.has_header("Content-Length"):
            response["Content-Length"] = str(len(content))

    def __call__(self, request):
        if not getattr(settings, "ENCRYPTED_URL_ENABLED", False):
            return self.get_response(request)

        prefix = secure_url_prefix()
        if not request.path_info.startswith(prefix):
            return self.get_response(request)

        # The token alphabet is deliberately small and URL-safe. Invalid
        # gateway requests never fall through to a normal application route.
        match = re.fullmatch(
            re.escape(prefix) + r"([A-Za-z0-9_-]+)/?", request.path_info
        )
        if match is None:
            return self._error(status=404)

        try:
            decoded = decrypt_logical_url(
                match.group(1), expected_kind=KIND_API
            )
        except InvalidEncryptedURL:
            return self._error()

        target = urlsplit(decoded.path)
        path = target.path or "/"
        query = target.query
        script_name = request.META.get("SCRIPT_NAME", "")

        # Keep the opaque URL available to Django's outer error logger and to
        # diagnostics. The logical path is needed only while the view and
        # response rewriters are running.
        original_path = request.path
        original_path_info = request.path_info
        original_meta_path = request.META.get("PATH_INFO")
        original_query_string = request.META.get("QUERY_STRING", "")
        original_get = request.GET
        original_resolver_match = getattr(request, "resolver_match", None)
        request.secure_url_original_path = original_path
        request.secure_url_original_path_info = original_path_info
        request.secure_url_logical_path_info = path

        request.path_info = path
        request.path = f"{script_name.rstrip('/')}{path}" if script_name else path
        request.META["PATH_INFO"] = path
        request.META["QUERY_STRING"] = query
        # Keep REQUEST_URI as the opaque request URI. Django routing uses
        # PATH_INFO/QUERY_STRING; leaving REQUEST_URI unchanged also prevents
        # downstream logging from accidentally exposing the decrypted query.
        request.GET = QueryDict(query, mutable=False)
        request.resolver_match = None

        try:
            response = self.get_response(request)
            self._rewrite_redirect(request, response)
            self._rewrite_json_response(request, response)
            return response
        finally:
            # BaseHandler logs >=400 responses after the middleware chain has
            # returned. Do not let it log the decrypted API path then.
            request.path = original_path
            request.path_info = original_path_info
            if original_meta_path is None:
                request.META.pop("PATH_INFO", None)
            else:
                request.META["PATH_INFO"] = original_meta_path
            request.META["QUERY_STRING"] = original_query_string
            request.GET = original_get
            request.resolver_match = original_resolver_match
            if hasattr(request, "secure_url_logical_path_info"):
                del request.secure_url_logical_path_info
