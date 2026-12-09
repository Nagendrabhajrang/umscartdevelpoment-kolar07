from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("authentication", "0002_delete_usersession"),
    ]

    operations = [
        migrations.AlterField(
            model_name="otpverification",
            name="purpose",
            field=models.CharField(
                choices=[
                    ("LOGIN", "Login"),
                    ("ADMIN_MFA", "Admin MFA"),
                    ("FORGOT_PASSWORD", "Forgot password"),
                    ("CHANGE_PASSWORD", "Change password"),
                    ("CHANGE_EMAIL_OLD", "Verify current email"),
                    ("CHANGE_EMAIL_NEW", "Verify new email"),
                ],
                db_index=True,
                max_length=32,
            ),
        ),
    ]
