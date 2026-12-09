"""Store settings business logic.

The delivery-charge calculator lives here because it is business policy, not
presentation: cart, checkout and the standalone quote endpoint all call the
same function so the numbers can never disagree.
"""

import logging
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from apps.store_settings.models import DeliverySlab, StoreHoliday, StoreSettings
from apps.store_settings.selectors import resolve_delivery_slab
from common.exceptions import BusinessRuleError, ResourceNotFoundError
from common.utils import round_money

logger = logging.getLogger("apps.store_settings")

ZERO = Decimal("0.00")


@transaction.atomic
def update_store_settings(settings_obj: StoreSettings, **data) -> StoreSettings:
    for field_name, value in data.items():
        setattr(settings_obj, field_name, value)
    settings_obj.save()
    logger.info("Store settings updated fields=%s", sorted(data))
    return settings_obj


def _compute_free_delivery_progress(
    subtotal: Decimal,
    settings_obj: StoreSettings,
) -> tuple[Decimal, Decimal]:
    """Compute ``(effective_free_threshold, amount_to_free_delivery)`` for a paid subtotal."""
    base_threshold = round_money(settings_obj.free_delivery_threshold or ZERO)
    active_slabs = list(DeliverySlab.objects.filter(is_active=True))

    if not active_slabs:
        if base_threshold > ZERO and base_threshold > subtotal:
            return base_threshold, round_money(base_threshold - subtotal)
        return base_threshold, ZERO

    # 1. Any active free slab (delivery_charge == 0) starting above subtotal.
    free_slab_mins = [
        round_money(s.min_order_value)
        for s in active_slabs
        if round_money(s.delivery_charge) == ZERO and s.min_order_value > subtotal
    ]
    next_free_slab = min(free_slab_mins) if free_slab_mins else None

    # 2. If no unbounded paid slab blocks it, find where base_threshold (or the
    #    end of any paid slab covering base_threshold/subtotal) becomes free.
    paid_slabs = [s for s in active_slabs if round_money(s.delivery_charge) > ZERO]
    has_unbounded_paid = any(s.max_order_value is None for s in paid_slabs)

    threshold_candidate = None
    if base_threshold > ZERO and not has_unbounded_paid:
        candidate = max(base_threshold, subtotal)
        for s in sorted(paid_slabs, key=lambda x: x.min_order_value):
            if (
                s.max_order_value is not None
                and s.min_order_value <= candidate <= s.max_order_value
            ):
                candidate = round_money(s.max_order_value + Decimal("0.01"))
        if candidate > subtotal:
            threshold_candidate = candidate

    # Also check if an unbounded free slab (e.g. "499 and above => 0") becomes
    # active right after a bounded paid slab (e.g. "499–1500 => 20") ends.
    unbounded_free_slabs = [
        s for s in active_slabs
        if round_money(s.delivery_charge) == ZERO and s.max_order_value is None
    ]
    unbounded_free_after_paid = None
    if unbounded_free_slabs and not has_unbounded_paid:
        min_free_start = min(round_money(s.min_order_value) for s in unbounded_free_slabs)
        candidate = max(min_free_start, subtotal)
        for s in sorted(paid_slabs, key=lambda x: x.min_order_value):
            if (
                s.max_order_value is not None
                and s.min_order_value <= candidate <= s.max_order_value
            ):
                candidate = round_money(s.max_order_value + Decimal("0.01"))
        if candidate > subtotal:
            unbounded_free_after_paid = candidate

    candidates = [
        c
        for c in (next_free_slab, threshold_candidate, unbounded_free_after_paid)
        if c is not None and c > subtotal
    ]
    if not candidates:
        return base_threshold, ZERO

    effective_threshold = min(candidates)
    return effective_threshold, max(ZERO, round_money(effective_threshold - subtotal))


def calculate_delivery_charge(subtotal, settings_obj: StoreSettings | None = None) -> dict:
    """Resolve the delivery charge for a cart subtotal.

    Order of precedence:
        1. Explicit active :class:`DeliverySlab` matching ``subtotal`` always
           wins (so a configured band such as ``499–1500 => ₹20`` is honoured
           even when ``free_delivery_threshold`` is ``499``).
        2. When no slab matches, subtotals at/above ``free_delivery_threshold``
           are free.
        3. Otherwise the flat ``delivery_charge`` from the store settings.
    """
    settings_obj = settings_obj or StoreSettings.load()
    subtotal = round_money(subtotal or ZERO)

    slab = resolve_delivery_slab(subtotal)
    if slab is not None:
        charge = round_money(slab.delivery_charge)
        applied_slab = slab.name
    elif settings_obj.free_delivery_threshold and subtotal >= settings_obj.free_delivery_threshold:
        return {
            "delivery_charge": ZERO,
            "is_free_delivery": True,
            "applied_slab": None,
            "free_delivery_threshold": round_money(settings_obj.free_delivery_threshold),
            "amount_to_free_delivery": ZERO,
        }
    else:
        charge = round_money(settings_obj.delivery_charge)
        applied_slab = None

    if charge == ZERO:
        return {
            "delivery_charge": ZERO,
            "is_free_delivery": True,
            "applied_slab": applied_slab,
            "free_delivery_threshold": round_money(settings_obj.free_delivery_threshold),
            "amount_to_free_delivery": ZERO,
        }

    effective_threshold, amount_to_free = _compute_free_delivery_progress(
        subtotal, settings_obj
    )
    return {
        "delivery_charge": charge,
        "is_free_delivery": False,
        "applied_slab": applied_slab,
        "free_delivery_threshold": effective_threshold,
        "amount_to_free_delivery": amount_to_free,
    }


def assert_store_open(settings_obj: StoreSettings | None = None, check_holiday=True) -> None:
    """Raise when checkout must be blocked store-wide."""
    settings_obj = settings_obj or StoreSettings.load()
    if not settings_obj.is_store_open:
        raise BusinessRuleError(
            message=settings_obj.maintenance_message
            or "The store is currently closed. Please try again later.",
            code="store_closed",
            status_code=409,
        )
    if check_holiday:
        today = timezone.localdate()
        if StoreHoliday.objects.filter(date=today, is_active=True).exists():
            raise BusinessRuleError(
                message="The store is not accepting orders today (holiday).",
                code="store_holiday",
                status_code=409,
            )


# ---------------------------------------------------------------------------
# Delivery slabs CRUD
# ---------------------------------------------------------------------------
@transaction.atomic
def create_delivery_slab(**data) -> DeliverySlab:
    slab = DeliverySlab(**data)
    slab.full_clean(exclude=["uid", "created_at", "updated_at"])
    slab.save()
    logger.info("Delivery slab created id=%s", slab.id)
    return slab


@transaction.atomic
def update_delivery_slab(slab: DeliverySlab, **data) -> DeliverySlab:
    for field_name, value in data.items():
        setattr(slab, field_name, value)
    slab.full_clean(exclude=["uid", "created_at", "updated_at"])
    slab.save()
    return slab


@transaction.atomic
def delete_delivery_slab(slab: DeliverySlab) -> None:
    slab.delete()


def get_slab_or_404(identifier) -> DeliverySlab:
    from apps.store_settings.selectors import get_delivery_slab

    slab = get_delivery_slab(identifier)
    if slab is None:
        raise ResourceNotFoundError(
            message=f"Delivery slab '{identifier}' was not found.",
            code="delivery_slab_not_found",
        )
    return slab


# ---------------------------------------------------------------------------
# Holidays CRUD
# ---------------------------------------------------------------------------
@transaction.atomic
def create_holiday(**data) -> StoreHoliday:
    holiday = StoreHoliday(**data)
    holiday.full_clean(exclude=["uid", "created_at", "updated_at"])
    holiday.save()
    return holiday


@transaction.atomic
def update_holiday(holiday: StoreHoliday, **data) -> StoreHoliday:
    for field_name, value in data.items():
        setattr(holiday, field_name, value)
    holiday.full_clean(exclude=["uid", "created_at", "updated_at"])
    holiday.save()
    return holiday


@transaction.atomic
def delete_holiday(holiday: StoreHoliday) -> None:
    holiday.delete()


def get_holiday_or_404(identifier) -> StoreHoliday:
    from apps.store_settings.selectors import id_or_uid_q

    query = id_or_uid_q(identifier)
    holiday = StoreHoliday.objects.filter(query).first() if query else None
    if holiday is None:
        raise ResourceNotFoundError(
            message=f"Holiday '{identifier}' was not found.", code="holiday_not_found"
        )
    return holiday


# ---------------------------------------------------------------------------
# UPI
# ---------------------------------------------------------------------------
def build_upi_uri(upi_id: str, payee_name: str = "", amount=None,
                  note: str = "", currency: str = "INR") -> str:
    """Build the standard ``upi://pay`` intent encoded in the store QR.

    Every Indian UPI app understands this scheme, so the same string works for
    GPay, PhonePe, Paytm and bank apps::

        upi://pay?pa=store@bank&pn=UMS%20Mart&am=324.80&cu=INR&tn=UMS-2026-0001
    """
    from urllib.parse import quote

    params = [f"pa={quote(upi_id.strip(), safe='')}"]
    if payee_name:
        params.append(f"pn={quote(payee_name.strip(), safe='')}")
    if amount is not None:
        params.append(f"am={Decimal(str(amount)):.2f}")
    params.append(f"cu={currency or 'INR'}")
    if note:
        params.append(f"tn={quote(str(note)[:50], safe='')}")
    return "upi://pay?" + "&".join(params)


def generate_upi_qr_image(settings_obj: StoreSettings, amount=None, note: str = "",
                          filename: str = "store_upi_qr.png") -> str | None:
    """Render the store's UPI QR into MEDIA_ROOT and attach it to the settings.

    Refuses when no UPI ID is configured. Returns the stored file name, or None
    if the ``segno`` dependency is unavailable (the storefront then just shows
    the UPI ID and a placeholder).
    """
    if not (settings_obj.upi_id or "").strip():
        raise BusinessRuleError(
            message="Set a UPI ID before generating a QR code.",
            code="missing_upi_id",
        )
    try:
        import io

        import segno
    except ImportError:  # pragma: no cover - optional dependency
        logger.warning("segno is not installed; skipping UPI QR generation")
        return None

    uri = build_upi_uri(
        settings_obj.upi_id, settings_obj.upi_payee_name or settings_obj.store_name,
        amount=amount, note=note, currency=settings_obj.currency_code,
    )
    buffer = io.BytesIO()
    segno.make_qr(uri, error="m").save(
        buffer, kind="png", scale=8, border=3, dark="#0f172a", light="#ffffff"
    )
    from django.core.files.base import ContentFile

    # Replace rather than accumulate. Two files can be in the way: the one the
    # field currently points at, and anything already sitting at the target
    # path (which would make Django hand back "name_AbC123.png" instead).
    from django.core.files.storage import default_storage

    target = f"store/upi/{filename}"
    if settings_obj.upi_qr_image:
        settings_obj.upi_qr_image.delete(save=False)
    if default_storage.exists(target):
        default_storage.delete(target)

    settings_obj.upi_qr_image.save(filename, ContentFile(buffer.getvalue()), save=True)
    logger.info("UPI QR generated for %s", settings_obj.upi_id)
    return settings_obj.upi_qr_image.name
