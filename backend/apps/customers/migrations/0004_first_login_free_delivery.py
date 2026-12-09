"""Add Customer.first_login_free_delivery and backfill logged-in customers with no orders."""

from django.db import migrations, models


def backfill_first_login_free_delivery(apps, schema_editor):
    Customer = apps.get_model("customers", "Customer")
    CustomerProfile = apps.get_model("accounts", "CustomerProfile")
    Order = apps.get_model("orders", "Order")

    linked_customer_ids = set(
        CustomerProfile.objects.values_list("customer_id", flat=True)
    )
    candidates = Customer.objects.filter(
        models.Q(last_login_at__isnull=False) | models.Q(id__in=linked_customer_ids),
        is_deleted=False,
        first_login_free_delivery=False,
    )
    customers_with_orders = set(
        Order.objects.exclude(status="cancelled").values_list("customer_id", flat=True)
    )
    eligible_ids = [
        cid for cid in candidates.values_list("id", flat=True)
        if cid not in customers_with_orders
    ]
    if eligible_ids:
        Customer.objects.filter(id__in=eligible_ids).update(
            first_login_free_delivery=True
        )


class Migration(migrations.Migration):

    dependencies = [
        ("customers", "0003_email_primary_identity"),
        ("accounts", "0002_email_primary_identity"),
        ("orders", "0005_compact_order_numbers"),
    ]

    operations = [
        migrations.AddField(
            model_name="customer",
            name="first_login_free_delivery",
            field=models.BooleanField(
                default=False,
                help_text="Granted when a customer logs in for the first time; valid for one non-cancelled order.",
            ),
        ),
        migrations.RunPython(
            backfill_first_login_free_delivery,
            migrations.RunPython.noop,
        ),
    ]
