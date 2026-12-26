from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("catalog", "0003_productvariant")]

    operations = [
        migrations.AddField(
            model_name="product",
            name="weight_options_enabled",
            field=models.BooleanField(
                default=False,
                help_text=(
                    "Show the preset gram/kilogram options for this loose product. "
                    "Existing standard quantity options are left untouched."
                ),
            ),
        ),
        migrations.AddField(
            model_name="productvariant",
            name="option_type",
            field=models.CharField(
                choices=[
                    ("standard", "Standard quantity option"),
                    ("weight", "Preset weight option"),
                ],
                default="standard",
                max_length=20,
                help_text="Standard options are the original feature; weight options are presets.",
            ),
        ),
    ]
