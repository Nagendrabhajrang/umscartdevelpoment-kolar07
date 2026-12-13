"""Regression tests for the first production commerce access hardening layer."""
from django.test import override_settings
from rest_framework.test import APITestCase

from apps.accounts.models import CustomerProfile, User
from common.tests.factories import make_address, make_customer, make_order


@override_settings(ENFORCE_COMMERCE_ACCESS=True)
class CommerceSecurityTests(APITestCase):
    def setUp(self):
        self.a = make_customer()
        self.b = make_customer()
        self.address_a = make_address(self.a)
        self.address_b = make_address(self.b)
        self.order_a = make_order(self.a, address=self.address_a)
        self.order_b = make_order(self.b, address=self.address_b)
        self.user_a = User.objects.create_user(email="ownera@example.com")
        CustomerProfile.objects.create(user=self.user_a, customer=self.a)
        self.admin = User.objects.create_user(username="secure-admin", role="ADMIN")

    def test_anonymous_sensitive_lists_rejected_even_with_spoofed_customer_header(self):
        for path in ("/api/v1/customers/", "/api/v1/addresses/", "/api/v1/orders/",
                     "/api/v1/payments/", "/api/v1/inventory/stock/", "/api/v1/cart/carts/"):
            response = self.client.get(path, HTTP_X_CUSTOMER_ID=str(self.a.pk))
            self.assertIn(response.status_code, (401, 403), (path, response.status_code))

    def test_header_cannot_impersonate_a_customer_for_my_addresses(self):
        response = self.client.get("/api/v1/addresses/mine/", HTTP_X_CUSTOMER_ID=str(self.a.pk))
        self.assertIn(response.status_code, (401, 403))

    def test_customer_may_only_see_owned_addresses_and_orders(self):
        self.client.force_authenticate(user=self.user_a)
        for path in (f"/api/v1/addresses/{self.address_b.pk}/", f"/api/v1/orders/{self.order_b.pk}/"):
            self.assertIn(self.client.get(path).status_code, (403, 404))
        own_order = self.client.get(f"/api/v1/orders/{self.order_a.pk}/")
        self.assertEqual(own_order.status_code, 200)
        self.assertNotIn("internal_notes", own_order.data)
        response = self.client.get("/api/v1/addresses/", {"customer": self.b.pk})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(all(row["customer"] == self.a.pk for row in response.data["results"]))
        response = self.client.get("/api/v1/orders/", {"customer": self.b.pk})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(all(row["id"] == self.order_a.pk for row in response.data["results"]))
        self.assertIn(self.client.get("/api/v1/orders/stats/").status_code, (401, 403))
        self.assertIn(self.client.get("/api/v1/customers/").status_code, (401, 403))

    def test_admin_can_read_management_lists(self):
        self.client.force_authenticate(user=self.admin)
        for path in ("/api/v1/customers/", "/api/v1/addresses/", "/api/v1/orders/", "/api/v1/payments/", "/api/v1/inventory/stock/"):
            self.assertEqual(self.client.get(path).status_code, 200, path)

    def test_catalogue_remains_public(self):
        self.assertEqual(self.client.get("/api/v1/catalog/products/").status_code, 200)

    def test_production_default_denies_unclassified_and_allows_only_explicit_public_routes(self):
        from types import SimpleNamespace
        from django.contrib.auth.models import AnonymousUser
        from common.commerce_security import ProductionDefaultPermission

        guard = ProductionDefaultPermission()
        request = SimpleNamespace(user=AnonymousUser(), method="GET")
        def view(module, name, action=None):
            return type(name, (), {"__module__": module, "action": action})()
        self.assertTrue(guard.has_permission(request, view("apps.catalog.views", "ProductViewSet", "list")))
        self.assertFalse(guard.has_permission(request, view("apps.wishlist.views", "WishlistViewSet", "list")))
        self.assertFalse(guard.has_permission(request, view("apps.promotions.views", "CouponRedemptionViewSet", "list")))
        request.method = "POST"
        self.assertFalse(guard.has_permission(request, view("apps.catalog.views", "ProductViewSet", "create")))
        self.assertFalse(guard.has_permission(request, view("apps.orders.views", "GuestCheckoutView")))
        self.assertFalse(guard.has_permission(request, view("apps.orders.views", "GuestOrderLookupView")))

    def test_payment_proof_requires_admin_cookie_and_is_not_cached(self):
        import tempfile
        from django.conf import settings
        from django.core.files.base import ContentFile
        from apps.payments.models import Payment
        from apps.payments.serializers import PaymentSerializer

        with tempfile.TemporaryDirectory() as root, override_settings(MEDIA_ROOT=root):
            payment = Payment.objects.create(order=self.order_a, customer=self.a, amount="20.00")
            payment.payment_proof.save("receipt.png", ContentFile(b"test receipt"), save=True)
            url = f"/api/v1/payments/secure-proofs/payment/{payment.pk}/"
            self.assertEqual(PaymentSerializer(payment).data["proof_url"], url)
            self.assertIn(self.client.get(url).status_code, (401, 403))
            self.client.force_login(self.user_a)
            self.client.cookies["ums_mart_admin_sessionid"] = self.client.cookies[settings.SESSION_COOKIE_NAME].value
            self.assertIn(self.client.get(url).status_code, (401, 403))
            self.client.force_login(self.admin)
            self.client.cookies["ums_mart_admin_sessionid"] = self.client.cookies[settings.SESSION_COOKIE_NAME].value
            response = self.client.get(url)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response["Cache-Control"], "private, no-store")
            self.assertEqual(b"".join(response.streaming_content), b"test receipt")

    def test_actual_default_guard_blocks_unreviewed_routes_and_guest_checkout(self):
        from django.conf import settings
        if "common.commerce_security.ProductionDefaultPermission" not in settings.REST_FRAMEWORK["DEFAULT_PERMISSION_CLASSES"]:
            self.skipTest("Requires production settings at Django startup")
        self.assertEqual(self.client.get("/api/v1/catalog/products/").status_code, 200)
        for method, path in (("get", "/api/v1/wishlist/lists/"), ("get", "/api/v1/promotions/redemptions/"), ("post", "/api/v1/orders/checkout/guest/"), ("get", "/api/v1/orders/lookup/"), ("post", "/api/v1/catalog/products/")):
            response = getattr(self.client, method)(path)
            self.assertIn(response.status_code, (401, 403), (path, response.status_code))

    def test_guest_key_requires_uuid4_and_does_not_allow_short_predictable_keys(self):
        from uuid import uuid4
        from apps.cart.services import normalise_guest_key
        from common.exceptions import BusinessRuleError
        key = str(uuid4())
        self.assertEqual(normalise_guest_key(key), key)
        for weak in ("12345678", "a" * 32, "00000000-0000-0000-0000-000000000000"):
            with self.assertRaises(BusinessRuleError):
                normalise_guest_key(weak)

    def test_signed_in_cart_checkout_and_customer_payment_isolation(self):
        from apps.payments.models import Payment
        from common.tests.factories import make_product, make_store
        make_store()
        product = make_product(quantity=8)
        self.client.force_authenticate(user=self.user_a)
        response = self.client.post("/api/v1/cart/items/", {"product": product.pk, "quantity": 1}, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        response = self.client.post("/api/v1/orders/checkout/", {"address": self.address_a.pk, "payment_method": "cod"}, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        order_id = response.data["id"]
        self.assertEqual(self.client.get(f"/api/v1/orders/{order_id}/").status_code, 200)
        other_payment = Payment.objects.create(order=self.order_b, customer=self.b, amount="20.00")
        for path in (f"/api/v1/payments/{other_payment.pk}/", f"/api/v1/payments/order/{self.order_b.pk}/"):
            self.assertIn(self.client.get(path).status_code, (403, 404), path)
        self.assertIn(self.client.post(f"/api/v1/payments/{other_payment.pk}/approve/", {}, format="json").status_code, (403, 404))
