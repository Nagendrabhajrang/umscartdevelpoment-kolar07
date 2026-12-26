"""Preset weight choices and price calculation for loose products.

The first group contains the small gram packs explicitly requested by the
store.  The accepted kilogram packs are 1, 2, 3, 25, 30, 40 and 50 kg.
Labels are stored on ProductVariant so the existing cart and order snapshots
keep working without a second pricing system.
"""

from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

WEIGHT_PRESETS = (
    ("50 g", 50),
    ("100 g", 100),
    ("250 g", 250),
    ("500 g", 500),
    ("750 g", 750),
    ("1 kg", 1000),
    ("2 kg", 2000),
    ("3 kg", 3000),
    ("25 kg", 25000),
    ("30 kg", 30000),
    ("40 kg", 40000),
    ("50 kg", 50000),
)

WEIGHT_PRESET_LABELS = frozenset(label for label, _ in WEIGHT_PRESETS)
WEIGHT_PRESET_GRAMS = dict(WEIGHT_PRESETS)
WEIGHT_BASE_LABEL = "1 kg"


def calculate_weight_price(base_price, grams):
    """Return a pack price from the 1 kg price, rounded to two decimals.

    Explicit prices are handled by the serializer; this helper is used only
    when an API client leaves a non-base price blank. Decimal arithmetic keeps
    the backend result consistent with the admin form's paise rounding.
    """
    try:
        base = Decimal(str(base_price))
        if not base.is_finite() or base < 0:
            return None
        calculated = (base * Decimal(grams) / Decimal("1000")).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        return calculated
    except (InvalidOperation, TypeError, ValueError):
        return None


def fill_missing_weight_prices(rows):
    """Fill blank non-1 kg prices from a supplied 1 kg row, if possible.

    This is an additive convenience for API clients. Existing non-blank prices
    are never overwritten, so current API clients and manual per-weight price
    overrides keep their behavior.
    """
    if not isinstance(rows, list):
        return rows
    base = next(
        (
            row for row in rows
            if isinstance(row, dict) and str(row.get("label", "")).strip() == WEIGHT_BASE_LABEL
        ),
        None,
    )
    if base is None:
        return rows
    for row in rows:
        if not isinstance(row, dict) or row is base:
            continue
        label = str(row.get("label", "")).strip()
        grams = WEIGHT_PRESET_GRAMS.get(label)
        if grams is None:
            continue
        for field in ("mrp", "selling_price"):
            value = row.get(field)
            if value is not None and (not isinstance(value, str) or value.strip()):
                continue
            calculated = calculate_weight_price(base.get(field), grams)
            if calculated is not None:
                row[field] = calculated
    return rows
