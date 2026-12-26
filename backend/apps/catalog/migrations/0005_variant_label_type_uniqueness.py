from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("catalog", "0004_product_weight_options")]

    operations = [
        migrations.RemoveConstraint(
            model_name="productvariant",
            name="unique_variant_label_per_product",
        ),
        migrations.AddConstraint(
            model_name="productvariant",
            constraint=models.UniqueConstraint(
                fields=("product", "label", "option_type"),
                name="unique_variant_label_type_per_product",
            ),
        ),
    ]
