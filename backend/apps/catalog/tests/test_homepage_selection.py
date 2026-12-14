from datetime import timedelta
from decimal import Decimal

from django.utils import timezone
from rest_framework.test import APITestCase

from apps.catalog.models import Product
from common.tests.factories import make_product


class HomepageSelectionTests(APITestCase):
    base = "/api/v1/catalog/products/"

    def product(self, name, mrp="100.00", price="100.00", status=Product.Status.ACTIVE, days=0, **kwargs):
        item = make_product(name=name, mrp=Decimal(mrp), selling_price=Decimal(price), status=status, **kwargs)
        Product.objects.filter(pk=item.pk).update(created_at=timezone.now() - timedelta(days=days))
        return item

    def ids(self, path):
        response = self.client.get(self.base + path)
        self.assertEqual(response.status_code, 200)
        return [item["id"] for item in response.data]

    def test_new_arrivals_only_active_recent_and_newest_first(self):
        older = self.product("Recent old", days=20)
        newest = self.product("Recent new", days=1)
        self.product("Too old", days=31)
        self.product("Draft new", status=Product.Status.DRAFT)
        self.product("Inactive new", status=Product.Status.INACTIVE)
        self.assertEqual(self.ids("new-arrivals/"), [newest.id, older.id])
        self.assertEqual(self.ids("new-arrivals/?limit=1"), [newest.id])

    def test_savings_ranks_all_active_discounted_products(self):
        small = self.product("Small saving", price="90.00", days=2)
        best_old = self.product("Old best saving", price="10.00", days=100)
        middle = self.product("Middle saving", price="50.00", days=1)
        self.product("Full price")
        self.product("Zero mrp", mrp="0.00", price="0.00")
        self.product("Inactive huge saving", price="1.00", status=Product.Status.INACTIVE)
        self.product("Draft huge saving", price="1.00", status=Product.Status.DRAFT)
        self.assertEqual(self.ids("biggest-savings/"), [best_old.id, middle.id, small.id])
        self.assertEqual(self.ids("biggest-savings/?limit=2"), [best_old.id, middle.id])

    def test_savings_search_not_limited_to_latest_40(self):
        best = self.product("Best old item", price="1.00", days=200)
        for i in range(42):
            self.product(f"New item {i}", price="90.00")
        self.assertEqual(self.ids("biggest-savings/?limit=1"), [best.id])

    def test_empty_sections_return_empty_lists(self):
        self.product("Old no discount", days=31)
        self.assertEqual(self.ids("new-arrivals/"), [])
        self.assertEqual(self.ids("biggest-savings/"), [])

    def test_featured_excludes_inactive_and_unfeatured(self):
        featured = self.product("Featured active", is_featured=True)
        self.product("Featured inactive", status=Product.Status.INACTIVE, is_featured=True)
        self.product("Not featured", is_featured=False)
        self.assertEqual(self.ids("featured/?limit=12"), [featured.id])
