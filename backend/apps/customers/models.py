"""Customer domain models."""

from django.core.validators import EmailValidator
from django.db import models

from common.models import BaseModel, SoftDeleteModel
from common.validators import normalise_mobile, validate_mobile_number


class CustomerStatus(models.TextChoices):
    ACTIVE = "active", "Active"
    INACTIVE = "inactive", "Inactive"
    BLOCKED = "blocked", "Blocked"


class Customer(BaseModel, SoftDeleteModel):
    """A shopper on UMS Mart.

    ``email`` is the primary login identity (verified via Email OTP).
    ``mobile_number`` is kept for contact, delivery, and order updates.
    """

    full_name = models.CharField(max_length=150, db_index=True)
    email = models.EmailField(
        max_length=254,
        unique=True,
        db_index=True,
        null=True,
        blank=True,
        validators=[EmailValidator()],
        help_text="Primary customer login & contact email. Unique across the platform.",
    )
    mobile_number = models.CharField(
        max_length=20,
        unique=True,
        db_index=True,
        null=True,
        blank=True,
        validators=[validate_mobile_number],
        help_text="Customer contact mobile number (unique when set).",
    )
    status = models.CharField(
        max_length=20,
        choices=CustomerStatus.choices,
        default=CustomerStatus.ACTIVE,
        db_index=True,
    )
    is_email_verified = models.BooleanField(
        default=False,
        help_text="Set when verified via Email OTP authentication.",
    )
    is_mobile_verified = models.BooleanField(
        default=False,
        help_text="Kept for contact mobile verification state.",
    )
    first_login_free_delivery = models.BooleanField(
        default=False,
        help_text="Granted when a customer logs in for the first time; valid for one non-cancelled order.",
    )
    notes = models.TextField(blank=True, default="")
    last_login_at = models.DateTimeField(null=True, blank=True)

    class Meta(BaseModel.Meta):
        db_table = "customers_customer"
        verbose_name = "Customer"
        verbose_name_plural = "Customers"
        ordering = ("-created_at",)
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(mobile_number__isnull=True)
                    | models.Q(mobile_number__regex=r"^\+?[1-9]\d{7,14}$")
                ),
                name="customer_mobile_format",
            ),
        ]
        indexes = [
            models.Index(fields=["status", "created_at"], name="idx_customer_status_created"),
            models.Index(fields=["full_name"], name="idx_customer_full_name"),
        ]

    def __str__(self) -> str:
        ident = self.mobile_number or self.email or str(self.pk)
        if self.email and self.mobile_number:
            ident = f"{self.email} · {self.mobile_number}"
        return f"{self.full_name} ({ident})"

    def save(self, *args, **kwargs):
        # Normalise mobile and email so blank strings become NULL and formatting
        # variations cannot create duplicate customers.
        if self.mobile_number is not None:
            cleaned_mobile = str(self.mobile_number).strip()
            self.mobile_number = normalise_mobile(cleaned_mobile) if cleaned_mobile else None
        if self.email is not None:
            self.email = self.email.strip().lower() or None
        super().save(*args, **kwargs)

    @property
    def can_order(self) -> bool:
        return self.status == CustomerStatus.ACTIVE

    @property
    def default_address(self):
        """The customer's default delivery address (Address has no soft delete)."""
        return self.addresses.filter(is_default=True).first()

    @property
    def address_count(self) -> int:
        return self.addresses.count()

    @property
    def order_count(self) -> int:
        return self.orders.count()

    @property
    def lifetime_value(self):
        from decimal import Decimal

        from apps.orders.models import OrderStatus

        total = self.orders.filter(
            status__in=[
                OrderStatus.PACKED,
                OrderStatus.OUT_FOR_DELIVERY,
                OrderStatus.DELIVERED,
            ]
        ).aggregate(total=models.Sum("grand_total"))["total"]
        return total or Decimal("0.00")


class CustomerNote(BaseModel):
    """Audit trail of internal notes written against a customer."""

    customer = models.ForeignKey(
        Customer,
        on_delete=models.CASCADE,
        related_name="internal_notes",
    )
    note = models.TextField()
    author = models.CharField(
        max_length=150,
        blank=True,
        default="",
        help_text="Free-text author; will link to an admin user once auth exists.",
    )

    class Meta(BaseModel.Meta):
        db_table = "customers_customer_note"
        ordering = ("-created_at",)

    def __str__(self) -> str:
        return f"Note for {self.customer_id} ({self.created_at:%Y-%m-%d})"
