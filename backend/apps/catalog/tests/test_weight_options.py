"""Preset weight options for loose products.

These tests protect the distinction between the original quantity options and
the new checkbox-driven weight presets, including their cart price snapshots.
"""

import json
from decimal import Decimal

from rest_framework import status
from rest_framework.test import APITestCase

from apps.cart.services import add_to_cart
from apps.catalog.models import Product, ProductVariant
from apps.catalog.services import update_product
from apps.catalog.weight_options import WEIGHT_PRESETS, WEIGHT_PRESET_LABELS
from common.exceptions import BusinessRuleError
from common.tests.factories import make_category, make_customer, make_product
from apps.catalog.tests.test_api import upload


class WeightOptionTests(APITestCase):
    def setUp(self):
        self.category = make_category(name="Loose groceries")
        self.url = "/api/v1/catalog/products/"

    def test_preset_list_contains_requested_weights(self):
        expected = (
            "50 g", "100 g", "250 g", "500 g", "750 g", "1 kg",
            "2 kg", "3 kg", "25 kg", "30 kg", "40 kg", "50 kg",
        )
        self.assertEqual(tuple(label for label, _ in WEIGHT_PRESETS), expected)
        self.assertEqual(WEIGHT_PRESET_LABELS, frozenset(expected))

    def test_blank_api_prices_are_calculated_from_1kg_but_explicit_prices_win(self):
        response = self.client.post(
            self.url,
            {
                "name": "Calculated Oil",
                "category": self.category.pk,
                "mrp": "100.00",
                "selling_price": "90.00",
                "image": upload(),
                "weight_options_enabled": "true",
                "weight_options": json.dumps([
                    {"label": "1 kg", "mrp": "100.00", "selling_price": "90.00", "stock": 2},
                    {"label": "500 g", "mrp": "", "selling_price": "", "stock": 4},
                    {"label": "250 g", "mrp": "30.00", "selling_price": "25.00", "stock": 3},
                ]),
            },
            format="multipart",
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        product = Product.objects.get(pk=response.data["id"])
        variants = {variant.label: variant for variant in product.variants.all()}
        self.assertEqual(variants["500 g"].mrp, Decimal("50.00"))
        self.assertEqual(variants["500 g"].selling_price, Decimal("45.00"))
        self.assertEqual(variants["250 g"].mrp, Decimal("30.00"))
        self.assertEqual(variants["250 g"].selling_price, Decimal("25.00"))

    def test_preset_save_creates_separate_weight_row_without_touching_standard(self):
        product = make_product(category=self.category, weight_options_enabled=True)
        standard = ProductVariant.objects.create(
            product=product, label="1 kg", option_type="standard",
            mrp=Decimal("100.00"), selling_price=Decimal("90.00"), stock=8,
        )
        update_product(
            product,
            weight_options_enabled=True,
            weight_options=[
                {"label": "1 kg", "mrp": Decimal("120.00"), "selling_price": Decimal("110.00"), "stock": 1},
                {"label": "500 g", "mrp": Decimal("60.00"), "selling_price": Decimal("55.00"), "stock": 4},
            ],
        )
        standard.refresh_from_db()
        self.assertEqual(standard.mrp, Decimal("100.00"))
        self.assertEqual(standard.selling_price, Decimal("90.00"))
        self.assertEqual(standard.stock, 8)
        weight = ProductVariant.objects.get(
            product=product, label="1 kg", option_type="weight"
        )
        self.assertEqual(weight.mrp, Decimal("120.00"))
        self.assertEqual(weight.selling_price, Decimal("110.00"))
        self.assertEqual(weight.stock, 1)
        self.assertTrue(ProductVariant.objects.filter(product=product, label="500 g", option_type="weight").exists())
        # The old row is manageable in the admin but is not a customer option
        # while preset-weight mode is enabled.
        self.assertEqual(
            {variant.label for variant in product.visible_variants},
            {"1 kg", "500 g"},
        )
        self.assertTrue(all(v.option_type == "weight" for v in product.visible_variants))

    def test_create_product_with_multipart_json_weight_options(self):
        response = self.client.post(
            self.url,
            {
                "name": "Loose Rice",
                "category": self.category.pk,
                "mrp": "100.00",
                "selling_price": "90.00",
                "image": upload(),
                "weight_options_enabled": "true",
                "weight_options": json.dumps(
                    [
                        {"label": "500 g", "mrp": "50.00", "selling_price": "45.00", "stock": 4},
                        {"label": "1 kg", "mrp": "100.00", "selling_price": "90.00", "stock": 2},
                    ]
                ),
            },
            format="multipart",
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        product = Product.objects.get(pk=response.data["id"])
        self.assertTrue(product.weight_options_enabled)
        variants = list(product.variants.order_by("display_order"))
        self.assertEqual([v.label for v in variants], ["500 g", "1 kg"])
        self.assertTrue(all(v.option_type == "weight" for v in variants))
        self.assertEqual(variants[0].selling_price, Decimal("45.00"))
        self.assertEqual(response.data["variants"][0]["option_type"], "weight")

    def test_update_reuses_standard_option_and_removes_only_old_weight_presets(self):
        product = make_product(category=self.category, weight_options_enabled=True)
        standard = ProductVariant.objects.create(
            product=product, label="150 g", option_type="standard",
            mrp=Decimal("20.00"), selling_price=Decimal("18.00"), stock=8,
        )
        current = ProductVariant.objects.create(
            product=product, label="500 g", option_type="weight",
            mrp=Decimal("50.00"), selling_price=Decimal("45.00"), stock=4,
        )
        old_weight = ProductVariant.objects.create(
            product=product, label="1 kg", option_type="weight",
            mrp=Decimal("100.00"), selling_price=Decimal("90.00"), stock=2,
        )

        update_product(
            product,
            weight_options_enabled=True,
            weight_options=[{"label": "500 g", "mrp": Decimal("55.00"), "selling_price": Decimal("50.00"), "stock": 7}],
        )

        standard.refresh_from_db()
        current.refresh_from_db()
        self.assertTrue(ProductVariant.objects.filter(pk=standard.pk).exists())
        self.assertEqual(standard.option_type, "standard")
        self.assertEqual(current.selling_price, Decimal("50.00"))
        self.assertEqual(current.stock, 7)
        self.assertFalse(ProductVariant.objects.filter(pk=old_weight.pk).exists())

    def test_update_response_contains_fresh_weight_prices(self):
        product = make_product(category=self.category, weight_options_enabled=True)
        ProductVariant.objects.create(
            product=product, label="500 g", option_type="weight",
            mrp=Decimal("50.00"), selling_price=Decimal("45.00"), stock=4,
        )
        response = self.client.patch(
            f"{self.url}{product.pk}/",
            {
                "weight_options_enabled": True,
                "weight_options": [
                    {"label": "500 g", "mrp": "60.00", "selling_price": "55.00", "stock": 7}
                ],
            },
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        returned = next(v for v in response.data["variants"] if v["label"] == "500 g")
        self.assertEqual(returned["selling_price"], "55.00")
        self.assertEqual(returned["stock"], 7)

    def test_turning_flag_off_does_not_delete_options(self):
        product = make_product(category=self.category, weight_options_enabled=True)
        weight = ProductVariant.objects.create(
            product=product, label="500 g", option_type="weight",
            mrp=Decimal("50.00"), selling_price=Decimal("45.00"), stock=4,
        )
        update_product(product, weight_options_enabled=False, weight_options=[])
        self.assertTrue(ProductVariant.objects.filter(pk=weight.pk).exists())
        self.assertFalse(product.has_variants)

    def test_flagged_product_requires_weight_and_snapshots_its_price(self):
        customer = make_customer()
        product = make_product(category=self.category, quantity=0, weight_options_enabled=True)
        variant = ProductVariant.objects.create(
            product=product, label="1 kg", option_type="weight",
            mrp=Decimal("100.00"), selling_price=Decimal("90.00"), stock=3,
        )
        with self.assertRaises(BusinessRuleError) as caught:
            add_to_cart(customer, product, quantity=1)
        self.assertEqual(caught.exception.code, "weight_option_required")

        item = add_to_cart(customer, product, quantity=2, variant=variant)
        self.assertEqual(item.variant_label, "1 kg")
        self.assertEqual(item.unit_price, Decimal("90.00"))
        self.assertEqual(item.line_total, Decimal("180.00"))

    def test_standard_options_remain_visible_when_weight_mode_is_off(self):
        product = make_product(category=self.category, weight_options_enabled=False)
        standard = ProductVariant.objects.create(
            product=product, label="1 kg", option_type="standard",
            mrp=Decimal("100.00"), selling_price=Decimal("90.00"), stock=8,
        )
        ProductVariant.objects.create(
            product=product, label="1 kg", option_type="weight",
            mrp=Decimal("120.00"), selling_price=Decimal("110.00"), stock=2,
        )
        self.assertEqual(list(product.visible_variants), [standard])

    def test_hidden_variant_type_cannot_be_added_to_cart(self):
        customer = make_customer()
        product = make_product(category=self.category, weight_options_enabled=True)
        standard = ProductVariant.objects.create(
            product=product, label="1 kg", option_type="standard",
            mrp=Decimal("100.00"), selling_price=Decimal("90.00"), stock=8,
        )
        weight = ProductVariant.objects.create(
            product=product, label="1 kg", option_type="weight",
            mrp=Decimal("120.00"), selling_price=Decimal("110.00"), stock=2,
        )
        with self.assertRaises(BusinessRuleError) as caught:
            add_to_cart(customer, product, variant=standard)
        self.assertEqual(caught.exception.code, "variant_not_available")

        product.weight_options_enabled = False
        product.save(update_fields=["weight_options_enabled", "updated_at"])
        with self.assertRaises(BusinessRuleError) as caught:
            add_to_cart(customer, product, variant=weight)
        self.assertEqual(caught.exception.code, "variant_not_available")

    def test_unsupported_weight_is_rejected(self):
        product = make_product(category=self.category)
        response = self.client.patch(
            f"{self.url}{product.pk}/",
            {
                "weight_options_enabled": True,
                "weight_options": [{"label": "150 g", "mrp": "20", "selling_price": "18", "stock": 1}],
            },
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertFalse(product.variants.exists())
