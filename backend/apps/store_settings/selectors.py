"""Read-only queries for store settings."""

from decimal import Decimal

from django.db.models import QuerySet
from django.utils import timezone

from apps.store_settings.models import DeliverySlab, StoreHoliday, StoreSettings
from common.selectors import id_or_uid_q


def get_store_settings() -> StoreSettings:
    return StoreSettings.load()


def list_delivery_slabs(active_only: bool = False) -> QuerySet[DeliverySlab]:
    queryset = DeliverySlab.objects.all()
    if active_only:
        queryset = queryset.filter(is_active=True)
    return queryset.order_by("min_order_value")


def get_delivery_slab(identifier) -> DeliverySlab | None:
    query = id_or_uid_q(identifier)
    if query is None:
        return None
    return DeliverySlab.objects.filter(query).first()


def resolve_delivery_slab(subtotal) -> DeliverySlab | None:
    """Best matching active slab for ``subtotal``.

    Precedence among matching active slabs:
      1. Highest ``min_order_value`` wins.
      2. When ``min_order_value`` ties (e.g. a bounded ``499–1500`` slab added
         alongside an open-ended ``499 and above`` slab), a bounded slab
         (``max_order_value`` set) beats an open-ended slab, narrower upper
         bounds win first, and the newest slab breaks exact ties.
    """
    subtotal = Decimal(str(subtotal or 0))
    matching = [
        slab
        for slab in DeliverySlab.objects.filter(is_active=True)
        if slab.applies_to(subtotal)
    ]
    if not matching:
        return None
    matching.sort(
        key=lambda s: (
            -s.min_order_value,
            0 if s.max_order_value is not None else 1,
            s.max_order_value if s.max_order_value is not None else Decimal("0"),
            -(s.id or 0),
        )
    )
    return matching[0]


def list_holidays(upcoming_only: bool = False) -> QuerySet[StoreHoliday]:
    queryset = StoreHoliday.objects.all()
    if upcoming_only:
        queryset = queryset.filter(date__gte=timezone.localdate())
    return queryset


def is_holiday(date=None) -> bool:
    date = date or timezone.localdate()
    return StoreHoliday.objects.filter(date=date, is_active=True).exists()


def today_holiday(date=None) -> StoreHoliday | None:
    date = date or timezone.localdate()
    return StoreHoliday.objects.filter(date=date, is_active=True).first()
