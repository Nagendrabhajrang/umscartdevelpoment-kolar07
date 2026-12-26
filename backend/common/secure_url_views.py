"""Client-facing issuance endpoint for opaque encrypted URL tokens.

The endpoint accepts a same-site logical path over HTTPS and returns only an
opaque gateway URL. It does not return or expose the encryption key. The
feature is disabled by default and returns 404 while disabled.
"""

from __future__ import annotations

from django.conf import settings
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView
from drf_spectacular.utils import extend_schema

from .url_security import (
    KIND_API,
    KIND_PAGE,
    InvalidEncryptedURL,
    decrypt_logical_url,
    encrypt_logical_url,
    secure_page_prefix,
    secure_url_for,
)


@extend_schema(exclude=True)
class SecureURLIssueView(APIView):
    """Issue an opaque token for a logical API URL."""

    authentication_classes = []
    permission_classes = [AllowAny]

    def get(self, request):
        """Expose only the feature flag so clients can choose a transport."""

        return Response(
            {
                "enabled": bool(getattr(settings, "ENCRYPTED_URL_ENABLED", False)),
                "page_prefix": secure_page_prefix(),
            },
            headers={"Cache-Control": "no-store"},
        )

    def post(self, request):
        if not getattr(settings, "ENCRYPTED_URL_ENABLED", False):
            return Response(status=404)

        if not isinstance(request.data, dict):
            return Response(
                {
                    "error": {
                        "code": "invalid_request",
                        "message": "Provide a JSON object with a path.",
                        "status": 400,
                    }
                },
                status=400,
            )
        logical_url = request.data.get("path")
        kind = request.data.get("kind", KIND_API)
        app = request.data.get("app", "customer")
        try:
            token = encrypt_logical_url(logical_url, kind=kind, app=app)
        except InvalidEncryptedURL:
            return Response(
                {
                    "error": {
                        "code": "invalid_logical_url",
                        "message": "Provide a valid same-site URL path.",
                        "status": 400,
                    }
                },
                status=400,
            )
        return Response(
            {"url": secure_url_for(token, kind=kind, app=app)},
            headers={"Cache-Control": "no-store"},
        )


@extend_schema(exclude=True)
class SecureURLDecodeView(APIView):
    """Decode a token for the SPA bootstrap without changing the browser URL."""

    authentication_classes = []
    permission_classes = [AllowAny]

    def post(self, request):
        if not getattr(settings, "ENCRYPTED_URL_ENABLED", False):
            return Response(status=404)
        if not isinstance(request.data, dict) or not isinstance(
            request.data.get("token"), str
        ):
            return Response(
                {
                    "error": {
                        "code": "invalid_token",
                        "message": "Provide an encrypted URL token.",
                        "status": 400,
                    }
                },
                status=400,
            )
        # This endpoint is exclusively for SPA bootstrap. Accepting an API
        # token here would turn an otherwise opaque gateway URL into a public
        # plaintext API path and query string.
        if request.data.get("kind") != KIND_PAGE:
            return Response(
                {
                    "error": {
                        "code": "invalid_token",
                        "message": "Provide an encrypted page URL token.",
                        "status": 400,
                    }
                },
                status=400,
                headers={"Cache-Control": "no-store"},
            )
        try:
            decoded = decrypt_logical_url(
                request.data["token"], expected_kind=KIND_PAGE
            )
        except InvalidEncryptedURL:
            return Response(
                {
                    "error": {
                        "code": "invalid_token",
                        "message": "The encrypted URL token is invalid.",
                        "status": 400,
                    }
                },
                status=400,
                headers={"Cache-Control": "no-store"},
            )
        return Response(
            {"path": decoded.path, "kind": decoded.kind, "app": decoded.app},
            headers={"Cache-Control": "no-store"},
        )
