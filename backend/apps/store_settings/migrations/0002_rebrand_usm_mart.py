from django.db import migrations, models


def rebrand_store_settings_forward(apps, schema_editor):
    StoreSettings = apps.get_model("store_settings", "StoreSettings")
    for row in StoreSettings.objects.all():
        updated_fields = []
        if row.store_name == "UMS Mart":
            row.store_name = "USM Mart"
            updated_fields.append("store_name")
        if row.order_prefix == "UMS":
            row.order_prefix = "USM"
            updated_fields.append("order_prefix")
        if row.upi_payee_name == "UMS Mart":
            row.upi_payee_name = "USM Mart"
            updated_fields.append("upi_payee_name")
        if row.upi_id == "umsmart@okhdfcbank":
            row.upi_id = "usmmart@okhdfcbank"
            updated_fields.append("upi_id")
        if row.contact_email == "support@umsmart.local":
            row.contact_email = "support@usmmart.local"
            updated_fields.append("contact_email")
        if updated_fields:
            row.save(update_fields=updated_fields)


def rebrand_store_settings_reverse(apps, schema_editor):
    StoreSettings = apps.get_model("store_settings", "StoreSettings")
    for row in StoreSettings.objects.all():
        updated_fields = []
        if row.store_name == "USM Mart":
            row.store_name = "UMS Mart"
            updated_fields.append("store_name")
        if row.order_prefix == "USM":
            row.order_prefix = "UMS"
            updated_fields.append("order_prefix")
        if row.upi_payee_name == "USM Mart":
            row.upi_payee_name = "UMS Mart"
            updated_fields.append("upi_payee_name")
        if row.upi_id == "usmmart@okhdfcbank":
            row.upi_id = "umsmart@okhdfcbank"
            updated_fields.append("upi_id")
        if row.contact_email == "support@usmmart.local":
            row.contact_email = "support@umsmart.local"
            updated_fields.append("contact_email")
        if updated_fields:
            row.save(update_fields=updated_fields)


class Migration(migrations.Migration):

    dependencies = [
        ("store_settings", "0001_initial"),
    ]

    operations = [
        migrations.AlterField(
            model_name="storesettings",
            name="store_name",
            field=models.CharField(default="USM Mart", max_length=150),
        ),
        migrations.AlterField(
            model_name="storesettings",
            name="order_prefix",
            field=models.CharField(default="USM", max_length=10),
        ),
        migrations.RunPython(
            rebrand_store_settings_forward,
            rebrand_store_settings_reverse,
        ),
    ]
