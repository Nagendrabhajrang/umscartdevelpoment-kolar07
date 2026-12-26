"""Tests for authenticated encrypted URL tokens and gateway rewriting.

These are deliberately database-free tests. Keys are generated randomly for
each test run and are never written to a file, log, or fixture.
"""

import base64
import json
import secrets
from pathlib import Path
from tempfile import TemporaryDirectory

from django.http import Http404, HttpResponse, JsonResponse
from django.test import RequestFactory, SimpleTestCase, override_settings
from rest_framework.test import APIRequestFactory

from common.encrypted_url_middleware import EncryptedURLMiddleware
from common.secure_page_views import (
    SecureAssetView,
    SecurePageView,
    SecureServiceWorkerView,
)
from common.secure_url_views import SecureURLDecodeView, SecureURLIssueView
from common.url_security import (
    KIND_API,
    KIND_PAGE,
    InvalidEncryptedURL,
    decrypt_logical_url,
    encrypt_logical_url,
    validate_logical_url,
)


def _new_key() -> str:
    return base64.urlsafe_b64encode(secrets.token_bytes(32)).rstrip(b"=").decode("ascii")


class EncryptedURLTests(SimpleTestCase):
    def setUp(self):
        self.key = _new_key()
        self.settings_override = override_settings(
            ENCRYPTED_URL_ENABLED=True,
            ENCRYPTED_URL_KEY=self.key,
            ENCRYPTED_URL_PREFIX="/_secure/",
        )
        self.settings_override.enable()
        self.addCleanup(self.settings_override.disable)
        self.factory = RequestFactory()

    def test_round_trip_hides_logical_path_and_query(self):
        logical = "/api/v1/catalog/products/?category=10&page=2"
        token = encrypt_logical_url(logical)

        self.assertNotIn(logical, token)
        self.assertNotIn("category=10", token)
        decoded = decrypt_logical_url(token, expected_kind=KIND_API)
        self.assertEqual(decoded.path, logical)
        self.assertEqual(decoded.kind, KIND_API)

    def test_page_tokens_use_the_same_authenticated_format(self):
        token = encrypt_logical_url("/products?category=10", kind=KIND_PAGE)
        decoded = decrypt_logical_url(token, expected_kind=KIND_PAGE)
        self.assertEqual(decoded.path, "/products?category=10")
        with self.assertRaises(InvalidEncryptedURL):
            decrypt_logical_url(token, expected_kind=KIND_API)

    def test_tampered_token_and_wrong_key_are_rejected(self):
        token = encrypt_logical_url("/api/v1/catalog/products/")
        with self.assertRaises(InvalidEncryptedURL):
            decrypt_logical_url(token + "AA")

        with override_settings(ENCRYPTED_URL_KEY=_new_key()):
            with self.assertRaises(InvalidEncryptedURL):
                decrypt_logical_url(token)

    def test_only_safe_same_site_logical_paths_are_accepted(self):
        for value in (
            "https://example.com/api/v1/catalog/products/",
            "/api/v1/../admin/",
            "/api/v1/catalog/products/#fragment",
            "/api/v1/secure-url",
            "/api/v1/secure-url/decode",
            "/_secure/nested",
        ):
            with self.subTest(value=value):
                with self.assertRaises(InvalidEncryptedURL):
                    validate_logical_url(value)

    def test_middleware_restores_path_query_method_and_body(self):
        logical = "/api/v1/catalog/products/?category=10&page=2"
        token = encrypt_logical_url(logical)
        captured = {}

        def get_response(request):
            captured.update(
                path=request.path_info,
                url_path=request.path,
                query=request.META["QUERY_STRING"],
                category=request.GET.get("category"),
                method=request.method,
                body=request.body,
                request_uri=request.META.get("REQUEST_URI", ""),
                original=getattr(request, "secure_url_original_path", None),
            )
            return HttpResponse("ok")

        request = self.factory.post(
            f"/_secure/{token}/",
            data='{"quantity": 2}',
            content_type="application/json",
        )
        request.META["REQUEST_URI"] = f"/_secure/{token}/"
        response = EncryptedURLMiddleware(get_response)(request)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(captured["path"], "/api/v1/catalog/products/")
        self.assertEqual(captured["url_path"], "/api/v1/catalog/products/")
        self.assertEqual(captured["query"], "category=10&page=2")
        self.assertEqual(captured["category"], "10")
        self.assertEqual(captured["method"], "POST")
        self.assertEqual(captured["body"], b'{"quantity": 2}')
        self.assertTrue(captured["request_uri"].startswith("/_secure/"))
        self.assertTrue(captured["original"].startswith("/_secure/"))
        self.assertEqual(request.path, f"/_secure/{token}/")
        self.assertEqual(request.path_info, f"/_secure/{token}/")
        self.assertEqual(request.META["QUERY_STRING"], "")
        self.assertFalse(hasattr(request, "secure_url_logical_path_info"))

    def test_middleware_rewrites_api_redirect_to_opaque_url(self):
        token = encrypt_logical_url("/api/v1/catalog/products")

        def get_response(request):
            return HttpResponse(
                status=301,
                headers={"Location": "/api/v1/catalog/products/?page=2"},
            )

        request = self.factory.get(f"/_secure/{token}/")
        response = EncryptedURLMiddleware(get_response)(request)

        self.assertEqual(response.status_code, 301)
        location = response["Location"]
        self.assertTrue(location.startswith("/_secure/"))
        self.assertNotIn("/api/", location)
        redirected_token = location.rstrip("/").rsplit("/", 1)[-1]
        decoded = decrypt_logical_url(redirected_token, expected_kind=KIND_API)
        self.assertEqual(decoded.path, "/api/v1/catalog/products/?page=2")

    def test_middleware_rewrites_pagination_links_in_json_envelopes(self):
        token = encrypt_logical_url("/api/v1/catalog/products/?page=1")

        def get_response(request):
            return JsonResponse(
                {
                    "next": "http://testserver/api/v1/catalog/products/?page=2",
                    "meta": {
                        "previous": "/api/v1/catalog/products/?page=1",
                        "count": 8,
                    },
                    "results": [{"name": "Rice"}],
                }
            )

        request = self.factory.get(f"/_secure/{token}/")
        response = EncryptedURLMiddleware(get_response)(request)
        payload = json.loads(response.content)
        self.assertEqual(payload["results"], [{"name": "Rice"}])
        self.assertNotIn("/api/", response.content.decode("utf-8"))
        next_token = payload["next"].rstrip("/").rsplit("/", 1)[-1]
        previous_token = payload["meta"]["previous"].rstrip("/").rsplit("/", 1)[-1]
        self.assertEqual(
            decrypt_logical_url(next_token, expected_kind=KIND_API).path,
            "/api/v1/catalog/products/?page=2",
        )
        self.assertEqual(
            decrypt_logical_url(previous_token, expected_kind=KIND_API).path,
            "/api/v1/catalog/products/?page=1",
        )

    def test_middleware_omits_unsafe_pagination_links(self):
        token = encrypt_logical_url("/api/v1/catalog/products/?page=1")

        def get_response(request):
            return JsonResponse(
                {"next": "/api/v1/catalog/products/#private", "previous": None}
            )

        request = self.factory.get(f"/_secure/{token}/")
        response = EncryptedURLMiddleware(get_response)(request)
        payload = json.loads(response.content)
        self.assertNotIn("next", payload)
        self.assertIsNone(payload["previous"])

    def test_page_fragment_is_encrypted_and_restored(self):
        token = encrypt_logical_url(
            "/products?category=10#details", kind=KIND_PAGE, app="customer"
        )
        decoded = decrypt_logical_url(token, expected_kind=KIND_PAGE)
        self.assertEqual(decoded.path, "/products?category=10#details")
        self.assertNotIn("details", token)

    def test_middleware_rejects_invalid_token_without_calling_app(self):
        called = False

        def get_response(request):  # pragma: no cover - must not be called
            nonlocal called
            called = True
            return HttpResponse("unexpected")

        request = self.factory.get("/_secure/not-a-valid-token/")
        response = EncryptedURLMiddleware(get_response)(request)
        self.assertEqual(response.status_code, 400)
        self.assertFalse(called)

    def test_api_gateway_rejects_page_tokens(self):
        token = encrypt_logical_url(
            "/products", kind=KIND_PAGE, app="customer"
        )
        called = False

        def get_response(request):  # pragma: no cover - must not be called
            nonlocal called
            called = True
            return HttpResponse("unexpected")

        request = self.factory.get(f"/_secure/{token}/")
        response = EncryptedURLMiddleware(get_response)(request)
        self.assertEqual(response.status_code, 400)
        self.assertFalse(called)

    def test_disabled_feature_leaves_legacy_requests_untouched(self):
        with override_settings(ENCRYPTED_URL_ENABLED=False):
            request = self.factory.get("/api/v1/catalog/products/?category=10")
            seen = {}

            def get_response(incoming):
                seen["path"] = incoming.path_info
                seen["query"] = incoming.META["QUERY_STRING"]
                return HttpResponse("ok")

            response = EncryptedURLMiddleware(get_response)(request)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(seen["path"], "/api/v1/catalog/products/")
            self.assertEqual(seen["query"], "category=10")

    def test_disabled_service_worker_serves_the_legacy_pwa_file(self):
        with TemporaryDirectory() as dist:
            root = Path(dist)
            (root / "sw.js").write_text(
                "self.addEventListener('install', () => {});",
                encoding="utf-8",
            )
            with override_settings(
                ENCRYPTED_URL_ENABLED=False, CUSTOMER_WEB_DIST=root
            ):
                response = SecureServiceWorkerView.as_view()(
                    self.factory.get("/sw.js")
                )
                self.assertEqual(response.status_code, 200)
                content = b"".join(response.streaming_content)
                response.close()
                self.assertIn(b"addEventListener", content)

    def test_disabled_control_does_not_issue_secure_tokens(self):
        with override_settings(ENCRYPTED_URL_ENABLED=False):
            factory = APIRequestFactory()
            get_response = SecureURLIssueView.as_view()(
                factory.get("/api/v1/secure-url/")
            )
            self.assertEqual(get_response.status_code, 200)
            self.assertFalse(get_response.data["enabled"])
            post_response = SecureURLIssueView.as_view()(
                factory.post(
                    "/api/v1/secure-url/",
                    {"path": "/api/v1/catalog/products/"},
                    format="json",
                )
            )
            self.assertEqual(post_response.status_code, 404)

    def test_issuance_view_returns_only_opaque_gateway_url(self):
        factory = APIRequestFactory()
        request = factory.post(
            "/api/v1/secure-url/",
            {"path": "/api/v1/catalog/products/?category=10"},
            format="json",
        )
        response = SecureURLIssueView.as_view()(request)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers.get("Cache-Control"), "no-store")
        self.assertTrue(response.data["url"].startswith("/_secure/"))
        self.assertNotIn("category=10", response.data["url"])
        self.assertNotIn("/api/v1/catalog/products/", response.data["url"])

    def test_issuance_view_rejects_unsafe_paths(self):
        factory = APIRequestFactory()
        request = factory.post(
            "/api/v1/secure-url/",
            {"path": "https://example.com/not-allowed"},
            format="json",
        )
        response = SecureURLIssueView.as_view()(request)
        self.assertEqual(response.status_code, 400)

    def test_decode_view_rejects_api_tokens_and_wrong_kinds(self):
        factory = APIRequestFactory()
        api_token = encrypt_logical_url("/api/v1/catalog/products/?private=1")
        page_token = encrypt_logical_url("/products", kind=KIND_PAGE)
        for token, kind in (
            (api_token, KIND_API),
            (api_token, KIND_PAGE),
            (page_token, KIND_API),
            (page_token, None),
        ):
            with self.subTest(kind=kind, token_kind=api_token == token):
                payload = {"token": token}
                if kind is not None:
                    payload["kind"] = kind
                response = SecureURLDecodeView.as_view()(
                    factory.post(
                        "/api/v1/secure-url/decode/", payload, format="json"
                    )
                )
                self.assertEqual(response.status_code, 400)
                self.assertEqual(response.data["error"]["code"], "invalid_token")
                self.assertEqual(response.headers.get("Cache-Control"), "no-store")
                self.assertNotIn("private=1", str(response.data))

    def test_page_token_decodes_and_serves_spa_shell_and_assets(self):
        with TemporaryDirectory() as dist:
            root = Path(dist)
            (root / "assets").mkdir()
            (root / "index.html").write_text(
                '<script type="module" src="/assets/app.js"></script>',
                encoding="utf-8",
            )
            (root / "assets" / "app.js").write_text("console.log('ok');", encoding="utf-8")

            with override_settings(CUSTOMER_WEB_DIST=root):
                factory = APIRequestFactory()
                issue_request = factory.post(
                    "/api/v1/secure-url/",
                    {
                        "path": "/products?category=10",
                        "kind": "page",
                        "app": "customer",
                    },
                    format="json",
                )
                issued = SecureURLIssueView.as_view()(issue_request)
                self.assertEqual(issued.status_code, 200)
                secure_url = issued.data["url"]
                self.assertTrue(secure_url.startswith("/_pages/"))
                token = secure_url.rstrip("/").rsplit("/", 1)[-1]

                decode_request = factory.post(
                    "/api/v1/secure-url/decode/",
                    {"token": token, "kind": "page"},
                    format="json",
                )
                decoded = SecureURLDecodeView.as_view()(decode_request)
                self.assertEqual(decoded.status_code, 200)
                self.assertEqual(decoded.headers.get("Cache-Control"), "no-store")
                self.assertEqual(decoded.data["path"], "/products?category=10")
                self.assertEqual(decoded.data["app"], "customer")

                page_response = SecurePageView.as_view()(
                    self.factory.get(secure_url), token=token
                )
                self.assertEqual(page_response.status_code, 200)
                self.assertIn(
                    b"/__secure_assets/customer/assets/app.js",
                    page_response.content,
                )

                asset_response = SecureAssetView.as_view()(
                    self.factory.get("/__secure_assets/customer/assets/app.js"),
                    app="customer",
                    asset_path="assets/app.js",
                )
                self.assertEqual(asset_response.status_code, 200)

    def test_mobile_flutter_shell_and_manifest_stay_in_secure_namespace(self):
        with TemporaryDirectory() as dist:
            root = Path(dist)
            (root / "icons").mkdir()
            (root / "assets").mkdir()
            (root / "index.html").write_text(
                '<base href="/"><link rel="manifest" href="manifest.json">'
                '<link rel="icon" href="icons/Icon-192.png">'
                '<script src="flutter_bootstrap.js"></script>',
                encoding="utf-8",
            )
            (root / "manifest.json").write_text(
                json.dumps(
                    {
                        "start_url": ".",
                        "scope": ".",
                        "icons": [{"src": "icons/Icon-192.png"}],
                        "shortcuts": [
                            {
                                "name": "Cart",
                                "url": "cart",
                                "icons": [{"src": "icons/Icon-192.png"}],
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            (root / "flutter_bootstrap.js").write_text(
                'const worker = "flutter_service_worker.js"; '
                'const main = "/main.dart.js"; '
                'const icon = "icons/Icon-192.png";',
                encoding="utf-8",
            )
            for name in (
                "flutter_service_worker.js",
                "main.dart.js",
                "icons/Icon-192.png",
            ):
                (root / name).write_bytes(b"test")
            (root / "main.dart.js.map").write_text(
                '{"sources":["/api/v1/catalog/products/"]}', encoding="utf-8"
            )

            with override_settings(MOBILE_WEB_DIST=root):
                token = encrypt_logical_url(
                    "/", kind=KIND_PAGE, app="mobile"
                )
                page_response = SecurePageView.as_view()(
                    self.factory.get(f"/_pages/{token}/"), token=token
                )
                html = page_response.content.decode("utf-8")
                self.assertIn('href="/__secure_assets/mobile/manifest.json"', html)
                self.assertIn(
                    'src="/__secure_assets/mobile/flutter_bootstrap.js"', html
                )
                self.assertIn('href="/__secure_assets/mobile/"', html)
                self.assertIn(
                    'href="/__secure_assets/mobile/icons/Icon-192.png"', html
                )

                manifest_response = SecureAssetView.as_view()(
                    self.factory.get("/__secure_assets/mobile/manifest.json"),
                    app="mobile",
                    asset_path="manifest.json",
                )
                manifest = json.loads(manifest_response.content)
                self.assertTrue(manifest["start_url"].startswith("/_pages/"))
                self.assertEqual(manifest["id"], "/_pages/mobile/")
                self.assertEqual(manifest["scope"], "/_pages/")
                self.assertEqual(
                    manifest["icons"][0]["src"],
                    "/__secure_assets/mobile/icons/Icon-192.png",
                )
                self.assertTrue(
                    manifest["shortcuts"][0]["url"].startswith("/_pages/")
                )
                second_manifest = json.loads(
                    SecureAssetView.as_view()(
                        self.factory.get("/__secure_assets/mobile/manifest.json"),
                        app="mobile",
                        asset_path="manifest.json",
                    ).content
                )
                self.assertEqual(second_manifest["id"], manifest["id"])

                bootstrap_response = SecureAssetView.as_view()(
                    self.factory.get(
                        "/__secure_assets/mobile/flutter_bootstrap.js"
                    ),
                    app="mobile",
                    asset_path="flutter_bootstrap.js",
                )
                bootstrap = bootstrap_response.content.decode("utf-8")
                self.assertIn(
                    '"/__secure_assets/mobile/flutter_service_worker.js"',
                    bootstrap,
                )
                self.assertIn('"/__secure_assets/mobile/main.dart.js"', bootstrap)
                self.assertIn(
                    '"/__secure_assets/mobile/icons/Icon-192.png"', bootstrap
                )
                for asset_path in (
                    "flutter_service_worker.js",
                    "main.dart.js",
                    "icons/Icon-192.png",
                ):
                    asset_response = SecureAssetView.as_view()(
                        self.factory.get(
                            f"/__secure_assets/mobile/{asset_path}"
                        ),
                        app="mobile",
                        asset_path=asset_path,
                    )
                    self.assertEqual(asset_response.status_code, 200)

                with self.assertRaises(Http404):
                    SecureAssetView.as_view()(
                        self.factory.get(
                            "/__secure_assets/mobile/main.dart.js.map"
                        ),
                        app="mobile",
                        asset_path="main.dart.js.map",
                    )

    def test_admin_base_path_assets_stay_in_secure_namespace(self):
        with TemporaryDirectory() as dist:
            root = Path(dist)
            (root / "assets").mkdir()
            (root / "index.html").write_text(
                '<script type="module" src="/console/assets/app.js"></script>',
                encoding="utf-8",
            )
            (root / "assets" / "app.js").write_text(
                'const preload = (e) => { return"/console/"+e };',
                encoding="utf-8",
            )
            token = encrypt_logical_url(
                "/console/login?tab=orders", kind=KIND_PAGE, app="admin"
            )
            with override_settings(ADMIN_DASHBOARD_DIST=root):
                page_response = SecurePageView.as_view()(
                    self.factory.get(f"/_pages/{token}/"), token=token
                )
                self.assertEqual(page_response.status_code, 200)
                self.assertIn(
                    b"/__secure_assets/admin/assets/app.js",
                    page_response.content,
                )
                self.assertNotIn(b'src="/console/assets/', page_response.content)

                asset_response = SecureAssetView.as_view()(
                    self.factory.get("/__secure_assets/admin/console/assets/app.js"),
                    app="admin",
                    asset_path="console/assets/app.js",
                )
                self.assertEqual(asset_response.status_code, 200)
                self.assertIn(
                    b'return"/__secure_assets/admin/"+e', asset_response.content
                )
