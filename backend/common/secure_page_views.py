"""Serve SPA shells and assets for opaque browser-page tokens.

A page token keeps the browser on ``/_pages/<token>/``. The React router asks
the decode endpoint for the logical route and renders it internally, so the
address bar never has to expose the original page path or query string.
"""

from __future__ import annotations

import json
import mimetypes
import re
from pathlib import Path

from django.conf import settings
from django.http import Http404, HttpResponse
from django.views import View
from django.views.static import serve

from .url_security import (
    ASSET_PREFIX,
    KIND_PAGE,
    PAGE_APPS,
    InvalidEncryptedURL,
    decrypt_logical_url,
    encrypt_logical_url,
    secure_page_prefix,
    secure_url_for,
)


_DIST_SETTINGS = {
    "customer": "CUSTOMER_WEB_DIST",
    "admin": "ADMIN_DASHBOARD_DIST",
    "mobile": "MOBILE_WEB_DIST",
}
_TEXT_SUFFIXES = {".css", ".html", ".js", ".json", ".svg", ".txt", ".webmanifest"}
# The admin production build uses VITE_ADMIN_BASE_PATH=/console/. Keep the
# local root build working too, while mapping both forms to the dist directory.
_BASE_PREFIXES = {"admin": ("", "console/")}
_STATIC_FILES = {
    "manifest.json",
    "manifest.webmanifest",
    "site.webmanifest",
    "favicon.ico",
    "favicon.png",
    "robots.txt",
    "main.dart.js",
    "main.dart.js.map",
    "flutter.js",
    "flutter_bootstrap.js",
    "flutter_service_worker.js",
    "flutter_web_autodetect.js",
    "sw.js",
}
_STATIC_DIRECTORIES = ("assets/", "icons/", "canvaskit/")


def _dist(app: str) -> Path:
    setting = _DIST_SETTINGS.get(app)
    if setting is None:
        raise Http404
    return Path(getattr(settings, setting))


def _enabled() -> bool:
    return bool(getattr(settings, "ENCRYPTED_URL_ENABLED", False))


def _asset_root(app: str) -> str:
    return f"{ASSET_PREFIX}{app}/"


def _base_prefixes(app: str) -> tuple[str, ...]:
    return _BASE_PREFIXES.get(app, ("",))


def _normalise_asset_path(app: str, asset_path: str) -> str:
    """Map a Vite base-path-prefixed asset to its actual dist path."""

    for prefix in _base_prefixes(app):
        if prefix and asset_path.startswith(prefix):
            return asset_path[len(prefix) :]
    return asset_path


def _is_static_asset(asset_path: str) -> bool:
    return asset_path.startswith(_STATIC_DIRECTORIES) or asset_path in _STATIC_FILES


def _secure_asset_url(app: str, raw_path: str) -> str | None:
    """Map an HTML/manifest asset reference into the app's secure namespace.

    Flutter uses relative URLs while Vite uses root-relative ones. Both forms
    are accepted here; query strings and fragments are preserved, and non-static
    links are returned untouched.
    """

    if not raw_path or raw_path.startswith(("#", "data:", "http:", "https:", "//")):
        return None
    path = raw_path
    suffix = ""
    suffix_at = re.search(r"[?#]", path)
    if suffix_at:
        path = path[: suffix_at.start()]
        suffix = raw_path[suffix_at.start() :]
    if path.startswith("/"):
        path = path[1:]
    elif path.startswith("./"):
        path = path[2:]
    elif path.startswith("../") or path in {".", ".."}:
        return None
    if not path:
        return None
    normalised = _normalise_asset_path(app, path)
    if not _is_static_asset(normalised):
        return None
    return f"{_asset_root(app)}{normalised}{suffix}"


def _rewrite_html_assets(content: str, app: str) -> str:
    """Keep HTML assets inside this SPA's secure namespace."""

    def replace(match: re.Match) -> str:
        secure = _secure_asset_url(app, match.group("path"))
        if secure is None:
            return match.group(0)
        return (
            f"{match.group('prefix')}{match.group('quote')}{secure}"
            f"{match.group('quote')}"
        )

    content = re.sub(
        r"(?P<prefix>\b(?:src|href)=)(?P<quote>[\"'])(?P<path>[^\"']+)(?P=quote)",
        replace,
        content,
        flags=re.IGNORECASE,
    )
    if app == "mobile":
        # Flutter's loader resolves worker and dart URLs against document.baseURI.
        # A secure base keeps those runtime-relative requests in the same namespace.
        content = re.sub(
            r"(<base\b[^>]*\bhref=)([\"'])[^\"']*\2",
            lambda match: (
                f"{match.group(1)}{match.group(2)}{_asset_root(app)}"
                f"{match.group(2)}"
            ),
            content,
            flags=re.IGNORECASE,
        )
    return content


def _rewrite_script_assets(content: str, app: str) -> str:
    """Rewrite asset URLs embedded in Vite/Flutter JS, CSS and JSON."""

    root = _asset_root(app)
    for base in _base_prefixes(app):
        for directory in _STATIC_DIRECTORIES:
            directory = directory.rstrip("/")
            for quote in ("\"", "'"):
                content = content.replace(
                    f"{quote}/{base}{directory}/",
                    f"{quote}{root}{directory}/",
                )
            for quote in ("", "\"", "'"):
                content = content.replace(
                    f"url({quote}/{base}{directory}/",
                    f"url({quote}{root}{directory}/",
                )
        for quote in ("\"", "'"):
            content = content.replace(
                f"{quote}/{base}manifest.json", f"{quote}{root}manifest.json"
            )

    if app == "mobile":
        # Flutter's generated files commonly use relative quoted URLs. Rewrite
        # those as well as the root-relative forms handled above; the secure
        # <base> in the shell covers loader URLs constructed at runtime.
        for directory in _STATIC_DIRECTORIES:
            directory = directory.rstrip("/")
            for quote in ("\"", "'"):
                content = content.replace(
                    f"{quote}./{directory}/", f"{quote}{root}{directory}/"
                )
                content = content.replace(
                    f"{quote}{directory}/", f"{quote}{root}{directory}/"
                )
            for quote in ("", "\"", "'"):
                content = content.replace(
                    f"url({quote}./{directory}/",
                    f"url({quote}{root}{directory}/",
                )
                content = content.replace(
                    f"url({quote}{directory}/",
                    f"url({quote}{root}{directory}/",
                )
        for filename in _STATIC_FILES:
            for quote in ("\"", "'"):
                for prefix in ("/", "./", ""):
                    content = content.replace(
                        f"{quote}{prefix}{filename}",
                        f"{quote}{root}{filename}",
                    )

    # Vite's preload helper turns `assets/...` into `/assets/...` (or
    # `/console/assets/...` for the admin build) at runtime. Prefix that helper
    # too, otherwise lazy route chunks bypass this namespace.
    for base in _base_prefixes(app):
        content = re.sub(
            r"return(?P<quote>[\"'])/"
            + re.escape(base)
            + r"(?P=quote)\+(?P<arg>[A-Za-z_$][\w$]*)",
            lambda match: (
                f"return{match.group('quote')}{root}{match.group('quote')}+"
                f"{match.group('arg')}"
            ),
            content,
        )
    return content


def _encrypted_page_url(logical_url: str, app: str) -> str:
    token = encrypt_logical_url(logical_url, kind=KIND_PAGE, app=app)
    return secure_url_for(token, kind=KIND_PAGE, app=app)


def _rewrite_manifest(content: str, app: str) -> str:
    """Encrypt same-site PWA entry points instead of leaking app routes."""

    try:
        data = json.loads(content)
    except (TypeError, ValueError):
        return _rewrite_script_assets(content, app)
    if not isinstance(data, dict):
        return _rewrite_script_assets(content, app)

    root_url = _encrypted_page_url("/", app)

    def page_url(value):
        if not isinstance(value, str) or not value:
            return value
        if value.startswith((secure_page_prefix(), ASSET_PREFIX)):
            return value
        if value.startswith(("http:", "https:", "//", "#", "data:")):
            return value
        if value in {".", "./", "index.html", "./index.html"}:
            logical = "/"
        elif value.startswith("/"):
            logical = value
        else:
            # Flutter manifests commonly use '.' or a relative route such as
            # 'cart'. Resolve those against the application's root.
            logical = "/" + (value[2:] if value.startswith("./") else value)
        try:
            return _encrypted_page_url(logical, app)
        except InvalidEncryptedURL:
            # A malformed manifest entry must not turn into a plaintext route.
            return root_url

    # ``id`` is a stable PWA identity, not a per-request encrypted URL. A
    # stable app-scoped namespace avoids changing the installed app's identity
    # whenever the manifest is revalidated.
    if "id" not in data or (
        isinstance(data.get("id"), str)
        and data["id"].startswith(("/", "."))
    ):
        data["id"] = f"{secure_page_prefix()}{app}/"
    if isinstance(data.get("start_url"), str):
        data["start_url"] = page_url(data["start_url"])
    if isinstance(data.get("scope"), str) and (
        data["scope"].startswith("/") or data["scope"] in {".", "./"}
    ):
        data["scope"] = secure_page_prefix()
    elif app == "mobile" and "scope" not in data:
        data["scope"] = secure_page_prefix()

    shortcuts = data.get("shortcuts")
    if isinstance(shortcuts, list):
        for shortcut in shortcuts:
            if isinstance(shortcut, dict) and isinstance(shortcut.get("url"), str):
                shortcut["url"] = page_url(shortcut["url"])

    def rewrite_icon_sources(value):
        if isinstance(value, dict):
            if isinstance(value.get("src"), str):
                secure = _secure_asset_url(app, value["src"])
                if secure is not None:
                    value["src"] = secure
            for item in value.values():
                rewrite_icon_sources(item)
        elif isinstance(value, list):
            for item in value:
                rewrite_icon_sources(item)

    rewrite_icon_sources(data)
    return _rewrite_script_assets(json.dumps(data, indent=2), app)


class SecurePageView(View):
    """Validate a page token and return the appropriate SPA shell."""

    def get(self, request, token: str):
        if not _enabled():
            raise Http404
        try:
            decoded = decrypt_logical_url(token, expected_kind=KIND_PAGE)
        except InvalidEncryptedURL as exc:
            raise Http404 from exc
        if decoded.app not in PAGE_APPS:  # defensive; decrypt validates this too
            raise Http404

        index = _dist(decoded.app) / "index.html"
        if not index.is_file():
            raise Http404
        try:
            content = index.read_text(encoding="utf-8")
        except OSError as exc:
            raise Http404 from exc
        response = HttpResponse(
            _rewrite_html_assets(content, decoded.app),
            content_type="text/html; charset=utf-8",
        )
        response["Cache-Control"] = "no-cache"
        return response


class SecureAssetView(View):
    """Serve only static files belonging to an encrypted SPA shell."""

    def get(self, request, app: str, asset_path: str):
        if not _enabled() or app not in PAGE_APPS:
            raise Http404
        asset_path = _normalise_asset_path(app, asset_path)
        # Source maps can contain source code and logical API paths. Production
        # clients do not need them, and serving them raw would defeat the
        # encrypted-route boundary.
        if asset_path.endswith(".map"):
            raise Http404
        if not _is_static_asset(asset_path) or asset_path.endswith("index.html"):
            raise Http404
        if any(part == ".." for part in asset_path.split("/")):
            raise Http404

        root = _dist(app).resolve()
        target = (root / asset_path).resolve()
        if target != root and root not in target.parents:
            raise Http404
        if not target.is_file():
            raise Http404

        if target.suffix.lower() in _TEXT_SUFFIXES:
            try:
                content = target.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError) as exc:
                raise Http404 from exc
            is_manifest = asset_path in {
                "manifest.json",
                "manifest.webmanifest",
                "site.webmanifest",
            }
            if is_manifest:
                content = _rewrite_manifest(content, app)
            else:
                content = _rewrite_script_assets(content, app)
            content_type = mimetypes.guess_type(target.name)[0] or "text/plain"
            response = HttpResponse(content, content_type=content_type)
            if is_manifest:
                response["Cache-Control"] = "no-cache"
            return response
        return serve(request, asset_path, document_root=str(root))


class SecureServiceWorkerView(View):
    """Serve the customer PWA worker in legacy or encrypted mode.

    The root worker URL remains available when encryption is off. When it is
    on, use the same app-scoped static delivery as the rest of the SPA shell.
    """

    def get(self, request):
        if _enabled():
            response = SecureAssetView.as_view()(
                request, app="customer", asset_path="sw.js"
            )
            response["Cache-Control"] = "no-cache"
            return response
        return serve(
            request, "sw.js", document_root=str(_dist("customer"))
        )
