"""Exact cent conversion and fixed two-decimal USD formatting."""

from decimal import Decimal, InvalidOperation

from bonterra.services.errors import ValidationError


MAX_SQLITE_INTEGER = 9_223_372_036_854_775_807


def amount_to_cents(amount: Decimal | str | int) -> int:
    """Validate a positive USD amount with at most two places and return cents."""
    if isinstance(amount, bool) or isinstance(amount, float):
        raise ValidationError("Amount must be an exact decimal value, not a float")
    if not isinstance(amount, (Decimal, str, int)):
        raise ValidationError("Amount must be a decimal USD value")

    try:
        value = amount if isinstance(amount, Decimal) else Decimal(amount)
    except (InvalidOperation, ValueError):
        raise ValidationError("Amount is not a valid decimal USD value") from None

    if not value.is_finite() or value <= 0:
        raise ValidationError("Amount must be a positive finite value")
    if value.as_tuple().exponent < -2:
        raise ValidationError("Amount must have no more than two decimal places")
    if value > Decimal(MAX_SQLITE_INTEGER) / 100:
        raise ValidationError("Amount exceeds SQLite's supported integer range")

    cents_value = value * 100
    if cents_value != cents_value.to_integral_value():
        raise ValidationError("Amount must have no more than two decimal places")
    cents = int(cents_value)
    return cents


def cents_to_usd(amount_cents: int) -> str:
    """Format integer cents as a fixed two-decimal USD amount string."""
    sign = "-" if amount_cents < 0 else ""
    absolute_cents = abs(amount_cents)
    return f"{sign}{absolute_cents // 100}.{absolute_cents % 100:02d}"
