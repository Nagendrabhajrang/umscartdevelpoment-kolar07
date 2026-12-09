"""Tests for banner CRUD, toggle, live view tracking, click tracking, and resolved links."""

import io

from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone
from PIL import Image
from rest_framework import status
from rest_framework.test import APITestCase

from common.tests.factories import make_category, make_product


def _png_file(name="banner.png"):
    buf = io.BytesIO()
    Image.new("RGB", (60, 30), color=(16, 185, 129)).save(buf, format="PNG")
    return SimpleUploadedFile(name, buf.getvalue(), content_type="image/png")


class BannerAPITests(APITestCase):
    url = "/api/v1/banners/"

    def test_create_toggle_live_views_clicks_and_resolved_links(self):
        cat = make_category(name="Fresh Fruits")
        prod = make_product(category=cat, name="Alphonso Mango")
        today = str(timezone.localdate())

        # 1. Create hero banner linked to a category with same-day start/end
        created = self.client.post(
            self.url,
            {
                "title": "Mango Fest",
                "subtitle": "Sweet Alphonso",
                "placement": "hero",
                "link_type": "category",
                "linked_category": cat.pk,
                "start_date": today,
                "end_date": today,
                "image": _png_file(),
            },
            format="multipart",
        )
        self.assertEqual(created.status_code, status.HTTP_201_CREATED)
        banner_id = created.data["id"]
        self.assertEqual(created.data["resolved_link"], f"/products?category={cat.pk}")
        self.assertTrue(created.data["is_live"])

        # 2. Switch link_type to product via JSON PATCH (no new file upload)
        patched_prod = self.client.patch(
            f"{self.url}{banner_id}/",
            {"link_type": "product", "linked_product": prod.pk},
            format="json",
        )
        self.assertEqual(patched_prod.status_code, status.HTTP_200_OK)
        self.assertEqual(patched_prod.data["resolved_link"], f"/product/{prod.pk}")

        # 3. Switch link_type to coupon
        patched_coupon = self.client.patch(
            f"{self.url}{banner_id}/",
            {"link_type": "coupon", "linked_coupon_code": "SAVE50"},
            format="json",
        )
        self.assertEqual(patched_coupon.status_code, status.HTTP_200_OK)
        self.assertEqual(patched_coupon.data["resolved_link"], "/cart?coupon=SAVE50")

        # 4. Live endpoint increments view_count; click endpoint increments click_count
        live_res = self.client.get(f"{self.url}live/")
        self.assertEqual(live_res.status_code, status.HTTP_200_OK)
        self.assertEqual(len(live_res.data), 1)
        self.assertEqual(live_res.data[0]["view_count"], 1)

        click_res = self.client.post(f"{self.url}{banner_id}/click/", {}, format="json")
        self.assertEqual(click_res.status_code, status.HTTP_200_OK)
        self.assertEqual(click_res.data["click_count"], 1)

        # 5. Toggle endpoint works with empty body (Admin eye button)
        toggled = self.client.post(f"{self.url}{banner_id}/toggle/", {}, format="json")
        self.assertEqual(toggled.status_code, status.HTTP_200_OK)
        self.assertFalse(toggled.data["is_active"])
