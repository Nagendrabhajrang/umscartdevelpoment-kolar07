"""Quantity options (500 g / 1 kg / 1 L …): admin CRUD, cart pricing, checkout.

The feature contract under test:

* the admin can attach any number of quantity options to a product, each with
  its own old price (MRP), selling price and stock,
* the storefront sees the options on the product detail endpoint,
* the cart snapshots the chosen option's prices and keeps one line per option,
* checkout prices the order from the option, deducts the option's stock (the
  product-level row is not touched by option lines), and cancellation gives
  the units back.
"""

from decimal import Decimal

from django.test import TestCase
from rest_framework import status
from rest_framework.test import APIClient, APITestCase

from apps.cart.services import (
    add_to_cart,
    get_or_create_active_cart,
    refresh_cart_prices,
    update_cart_item,
)
from apps.catalog.models import ProductVariant
from apps.orders.models import OrderItem, OrderStatus, PaymentMethod
from apps.orders.services import cancel_order, checkout
from common.exceptions import InsufficientStockError
from common.tests.factories import (
    make_address,
    make_customer,
    make_product,
    make_store,
)

VARIANT_URL = "/api/v1/catalog/product-variants/"


def make_variant(product, label="1 kg", mrp=Decimal("100.00"),
                 selling_price=Decimal("80.00"), stock=10, **overrides):
    defaults = {
        "product": product,
        "label": label,
        "mrp": mrp,
        "selling_price": selling_price,
        "stock": stock,
    }
    defaults.update(overrides)
    return ProductVariant.objects.create(**defaults)


# ---------------------------------------------------------------------------
# Admin CRUD + product detail serialization
# ---------------------------------------------------------------------------
class ProductVariantAPITests(APITestCase):
    def setUp(self):
        self.product = make_product(quantity=5)
        self.other_product = make_product(quantity=5)

    def test_create_variant(self):
        response = self.client.post(
            VARIANT_URL,
            {
                "product": self.product.pk,
                "label": "1 kg",
                "mrp": "100.00",
                "selling_price": "80.00",
                "stock": 12,
            },
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        self.assertEqual(response.data["label"], "1 kg")
        self.assertEqual(response.data["selling_price"], "80.00")
        self.assertEqual(response.data["stock"], 12)
        self.assertTrue(response.data["in_stock"])
        self.assertEqual(response.data["product"], self.product.pk)
        self.assertTrue(
            ProductVariant.objects.filter(
                product=self.product, label="1 kg"
            ).exists()
        )

    def test_list_variants_filtered_by_product(self):
        make_variant(self.product, label="500 g", stock=3)
        make_variant(self.other_product, label="1 L")
        response = self.client.get(VARIANT_URL, {"product": self.product.pk})
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["count"], 1)
        self.assertEqual(response.data["results"][0]["label"], "500 g")

    def test_selling_price_cannot_exceed_mrp(self):
        response = self.client.post(
            VARIANT_URL,
            {
                "product": self.product.pk,
                "label": "1 kg",
                "mrp": "50.00",
                "selling_price": "60.00",
                "stock": 5,
            },
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertFalse(ProductVariant.objects.filter(label="1 kg").exists())

    def test_duplicate_label_conflict(self):
        make_variant(self.product, label="1 kg")
        response = self.client.post(
            VARIANT_URL,
            {
                "product": self.product.pk,
                "label": "1 KG",
                "mrp": "100.00",
                "selling_price": "90.00",
                "stock": 5,
            },
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_409_CONFLICT)
        self.assertEqual(
            response.data["error"]["code"], "duplicate_variant_label"
        )

    def test_update_variant(self):
        variant = make_variant(self.product, label="1 kg", stock=4)
        response = self.client.patch(
            f"{VARIANT_URL}{variant.pk}/",
            {"selling_price": "75.00", "stock": 9},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        variant.refresh_from_db()
        self.assertEqual(variant.selling_price, Decimal("75.00"))
        self.assertEqual(variant.stock, 9)

    def test_delete_variant(self):
        variant = make_variant(self.product, label="1 kg")
        response = self.client.delete(f"{VARIANT_URL}{variant.pk}/")
        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
        self.assertFalse(ProductVariant.objects.filter(pk=variant.pk).exists())

    def test_product_detail_exposes_variants(self):
        make_variant(self.product, label="500 g", stock=0)
        make_variant(self.product, label="1 kg", stock=7)
        response = self.client.get(f"/api/v1/catalog/products/{self.product.pk}/")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        labels = [v["label"] for v in response.data["variants"]]
        self.assertEqual(labels, ["500 g", "1 kg"])  # display_order, id
        self.assertEqual(response.data["variants"][1]["stock"], 7)
        # A product without options simply carries an empty list.
        bare = make_product(quantity=5)
        bare_response = self.client.get(f"/api/v1/catalog/products/{bare.pk}/")
        self.assertEqual(bare_response.data["variants"], [])

    def test_add_to_cart_with_option_from_wrong_product_is_rejected(self):
        """A variant id may only be used with its own product."""
        variant = make_variant(self.other_product, label="1 L")
        response = self.client.post(
            "/api/v1/cart/items/",
            {"product": self.product.pk, "quantity": 1, "variant": variant.pk},
            format="json",
            HTTP_X_CUSTOMER_ID=str(make_customer().pk),
        )
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
        self.assertEqual(
            response.data["error"]["code"], "variant_not_found"
        )


# ---------------------------------------------------------------------------
# Cart behaviour (service level)
# ---------------------------------------------------------------------------
class VariantCartTests(TestCase):
    def setUp(self):
        make_store(
            minimum_order_value=Decimal("0.00"),
            free_delivery_threshold=Decimal("99999.00"),
        )
        self.customer = make_customer()
        # Product-level stock is deliberately zero: option lines must not
        # depend on it.
        self.product = make_product(
            quantity=0, mrp=Decimal("100.00"), selling_price=Decimal("80.00")
        )
        self.big = make_variant(
            self.product, label="1 kg", mrp=Decimal("100.00"),
            selling_price=Decimal("80.00"), stock=10,
        )
        self.small = make_variant(
            self.product, label="500 g", mrp=Decimal("55.00"),
            selling_price=Decimal("50.00"), stock=5,
        )

    def test_add_with_variant_snapshots_option_prices(self):
        item = add_to_cart(self.customer, self.product, quantity=1,
                           variant=self.small)
        self.assertEqual(item.unit_price, Decimal("50.00"))
        self.assertEqual(item.unit_mrp, Decimal("55.00"))
        self.assertEqual(item.variant_label, "500 g")
        self.assertEqual(item.variant, self.small)

    def test_option_line_ignores_zero_product_stock(self):
        """The product row says 0, the option says 10 - the option wins."""
        self.assertEqual(self.product.stock.quantity, 0)
        item = add_to_cart(self.customer, self.product, quantity=3,
                           variant=self.big)
        self.assertEqual(item.quantity, 3)

    def test_different_options_become_separate_lines(self):
        add_to_cart(self.customer, self.product, quantity=1, variant=self.big)
        add_to_cart(self.customer, self.product, quantity=1, variant=self.small)
        cart = get_or_create_active_cart(self.customer)
        self.assertEqual(cart.items.count(), 2)

    def test_same_option_merges_quantity(self):
        add_to_cart(self.customer, self.product, quantity=1, variant=self.small)
        add_to_cart(self.customer, self.product, quantity=2, variant=self.small)
        cart = get_or_create_active_cart(self.customer)
        self.assertEqual(cart.items.count(), 1)
        self.assertEqual(cart.items.first().quantity, 3)

    def test_option_and_base_line_are_independent(self):
        add_to_cart(self.customer, self.product, quantity=1, variant=self.small)
        # A base (no-option) line is validated against product stock = 0.
        with self.assertRaises(InsufficientStockError):
            add_to_cart(self.customer, self.product, quantity=1)
        cart = get_or_create_active_cart(self.customer)
        self.assertEqual(cart.items.count(), 1)

    def test_option_stock_is_validated(self):
        with self.assertRaises(InsufficientStockError):
            add_to_cart(self.customer, self.product, quantity=6,
                        variant=self.small)

    def test_out_of_stock_option_is_rejected(self):
        make_variant(self.product, label="2 kg", stock=0)
        oos = ProductVariant.objects.get(product=self.product, label="2 kg")
        with self.assertRaises(InsufficientStockError):
            add_to_cart(self.customer, self.product, quantity=1, variant=oos)

    def test_quantity_update_uses_option_stock(self):
        item = add_to_cart(self.customer, self.product, quantity=4,
                           variant=self.small)
        with self.assertRaises(InsufficientStockError):
            update_cart_item(item, 6)
        update_cart_item(item, 5)  # exactly the option's stock
        item.refresh_from_db()
        self.assertEqual(item.quantity, 5)

    def test_refresh_price_follows_option_price(self):
        item = add_to_cart(self.customer, self.product, quantity=1,
                           variant=self.small)
        self.small.selling_price = Decimal("48.00")
        self.small.mrp = Decimal("52.00")
        self.small.save(update_fields=["selling_price", "mrp", "updated_at"])
        cart = get_or_create_active_cart(self.customer)
        refresh_cart_prices(cart)
        item.refresh_from_db()
        self.assertEqual(item.unit_price, Decimal("48.00"))
        self.assertEqual(item.unit_mrp, Decimal("52.00"))

    def test_cart_summary_reports_option_stock_shortage(self):
        from apps.cart.services import build_cart_summary

        add_to_cart(self.customer, self.product, quantity=4,
                    variant=self.small)
        self.small.stock = 2
        self.small.save(update_fields=["stock", "updated_at"])
        cart = get_or_create_active_cart(self.customer)
        summary = build_cart_summary(cart)
        codes = [issue["code"] for issue in summary["issues"]]
        self.assertIn("insufficient_stock", codes)

    def test_api_add_with_variant_returns_option_label_and_price(self):
        client = APIClient()
        response = client.post(
            "/api/v1/cart/items/",
            {"product": self.product.pk, "quantity": 2, "variant": self.small.pk},
            format="json",
            HTTP_X_CUSTOMER_ID=str(self.customer.pk),
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED,
                         response.data)
        line = response.data["item"]
        self.assertEqual(line["variant"], self.small.pk)
        self.assertEqual(line["unit_label"], "500 g")
        self.assertEqual(line["unit_price"], "50.00")
        self.assertEqual(line["current_price"], "50.00")


# ---------------------------------------------------------------------------
# Checkout: snapshots, option stock deduction and restore
# ---------------------------------------------------------------------------
class VariantCheckoutTests(TestCase):
    def setUp(self):
        make_store(
            minimum_order_value=Decimal("0.00"),
            delivery_charge=Decimal("0.00"),
            free_delivery_threshold=Decimal("99999.00"),
            default_tax_percent=Decimal("0.00"),
            packaging_charge=Decimal("0.00"),
        )
        self.customer = make_customer()
        self.address = make_address(self.customer)
        self.product = make_product(quantity=0)
        self.variant = make_variant(
            self.product, label="1 kg", mrp=Decimal("100.00"),
            selling_price=Decimal("80.00"), stock=10,
        )

    def _checkout(self, quantity=2):
        add_to_cart(self.customer, self.product, quantity=quantity,
                    variant=self.variant)
        return checkout(
            customer=self.customer, address=self.address,
            payment_method=PaymentMethod.COD,
        )

    def test_order_item_snapshots_option_label_and_price(self):
        order = self._checkout(quantity=2)
        item = order.items.get()
        self.assertEqual(item.variant, self.variant)
        self.assertEqual(item.unit_label, "1 kg")
        self.assertEqual(item.unit_price, Decimal("80.00"))
        self.assertEqual(item.unit_mrp, Decimal("100.00"))
        self.assertEqual(item.line_total, Decimal("160.00"))

    def test_checkout_deducts_option_stock_not_product_stock(self):
        order = self._checkout(quantity=3)
        self.variant.refresh_from_db()
        self.product.stock.refresh_from_db()
        self.assertEqual(self.variant.stock, 7)
        self.assertEqual(self.product.stock.quantity, 0)
        self.assertEqual(order.status, OrderStatus.PENDING)

    def test_checkout_fails_when_option_stock_too_low(self):
        add_to_cart(self.customer, self.product, quantity=2,
                    variant=self.variant)
        self.variant.stock = 1
        self.variant.save(update_fields=["stock", "updated_at"])
        with self.assertRaises(InsufficientStockError):
            checkout(
                customer=self.customer, address=self.address,
                payment_method=PaymentMethod.COD,
            )

    def test_cancel_restores_option_stock(self):
        order = self._checkout(quantity=2)
        self.variant.refresh_from_db()
        self.assertEqual(self.variant.stock, 8)
        cancel_order(order, reason="customer_request")
        self.variant.refresh_from_db()
        self.assertEqual(self.variant.stock, 10)

    def test_two_options_in_one_order(self):
        small = make_variant(
            self.product, label="500 g", mrp=Decimal("55.00"),
            selling_price=Decimal("50.00"), stock=6,
        )
        add_to_cart(self.customer, self.product, quantity=1,
                    variant=self.variant)
        add_to_cart(self.customer, self.product, quantity=2, variant=small)
        order = checkout(
            customer=self.customer, address=self.address,
            payment_method=PaymentMethod.COD,
        )
        labels = sorted(order.items.values_list("unit_label", flat=True))
        self.assertEqual(labels, ["1 kg", "500 g"])
        self.variant.refresh_from_db()
        small.refresh_from_db()
        self.assertEqual(self.variant.stock, 9)
        self.assertEqual(small.stock, 4)

    def test_order_history_survives_option_deletion(self):
        order = self._checkout(quantity=1)
        self.variant.delete()
        item = OrderItem.objects.get(order=order)
        self.assertIsNone(item.variant)  # SET_NULL keeps the row intact
        self.assertEqual(item.unit_label, "1 kg")  # label snapshot remains
