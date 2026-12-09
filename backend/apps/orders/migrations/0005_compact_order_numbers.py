"""Normalize existing Order numbers to compact sequential IDs (USM261, USM262, ...)."""

from collections import defaultdict

from django.db import migrations
from django.utils import timezone


def renumber_orders_sequentially(apps, schema_editor):
    StoreSettings = apps.get_model("store_settings", "StoreSettings")
    Order = apps.get_model("orders", "Order")
    InventoryLog = apps.get_model("inventory", "InventoryLog")

    prefix = "USM"
    settings_row = StoreSettings.objects.order_by("pk").first()
    if settings_row is not None:
        raw_prefix = (settings_row.order_prefix or "").strip().rstrip("-").upper()
        if not raw_prefix or raw_prefix == "UMS":
            if settings_row.order_prefix != "USM":
                StoreSettings.objects.filter(pk=settings_row.pk).update(order_prefix="USM")
            prefix = "USM"
        else:
            prefix = raw_prefix

    orders = list(Order.objects.all().order_by("created_at", "id"))
    if not orders:
        return

    counters = defaultdict(int)
    renames = []

    for order in orders:
        created = order.created_at or timezone.now()
        if timezone.is_aware(created):
            created = timezone.localtime(created)
        yy = created.strftime("%y")
        stem = f"{prefix}{yy}"
        counters[stem] += 1
        new_number = f"{stem}{counters[stem]}"
        if order.order_number != new_number:
            renames.append((order.pk, order.order_number, new_number))

    if not renames:
        return

    # Pass 1: move changing rows to collision-free temporary values so the
    # unique constraint on Order.order_number never trips mid-migration.
    for pk, old_number, _new_number in renames:
        tmp_value = f"__TMP_ORD_{pk}__"
        Order.objects.filter(pk=pk).update(order_number=tmp_value)
        if old_number:
            InventoryLog.objects.filter(reference=old_number).update(reference=tmp_value)

    # Pass 2: assign the final sequential compact order numbers (USM261, USM262, ...).
    for pk, _old_number, new_number in renames:
        tmp_value = f"__TMP_ORD_{pk}__"
        Order.objects.filter(pk=pk).update(order_number=new_number)
        InventoryLog.objects.filter(reference=tmp_value).update(reference=new_number)


class Migration(migrations.Migration):

    dependencies = [
        ("orders", "0004_alter_order_payment_method"),
        ("inventory", "0001_initial"),
        ("store_settings", "0002_rebrand_usm_mart"),
    ]

    operations = [
        migrations.RunPython(
            renumber_orders_sequentially,
            migrations.RunPython.noop,
        ),
    ]
