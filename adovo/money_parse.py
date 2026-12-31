"""Exact Decimal major-to-minor currency parsing (zero float arithmetic)."""
from __future__ import annotations

from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any


def decimal_to_minor(value: Any) -> int:
    raw = str(value if value is not None else "0").replace(",", "").replace("¥", "").replace("$", "").replace("€", "").replace("£", "").strip()
    try:
        number = Decimal(raw or "0")
    except InvalidOperation as exc:
        raise ValueError("invalid monetary amount: %r" % (value,)) from exc
    if not number.is_finite():
        raise ValueError("monetary amount must be finite: %r" % (value,))
    return int((number * Decimal(100)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def micros_to_minor(value: Any) -> int:
    raw = str(value if value is not None else "0").replace(",", "").strip() or "0"
    try:
        micros = int(Decimal(raw))
    except (InvalidOperation, ValueError) as exc:
        raise ValueError("invalid costMicros value: %r" % (value,)) from exc
    if micros < 0:
        raise ValueError("costMicros must be non-negative")
    return (micros + 5000) // 10000
