"""Money handling. Amounts are integer cents (1 KES = 100 cents); never floats."""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation

# "1,500.00", "1500", "0.5", "12,345,678.9" - but not "1,23,4" or "15,00"
_AMOUNT_RE = re.compile(r"^(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d{1,2})?$")


class MoneyError(ValueError):
    """Raised when text cannot be read as an amount of money."""


def parse_amount(text: str) -> int:
    """Parse '1,500.00' (no currency symbol) into integer cents."""
    cleaned = text.strip()
    if not _AMOUNT_RE.match(cleaned):
        raise MoneyError(f"not a valid amount: {text!r}")
    try:
        value = Decimal(cleaned.replace(",", ""))
    except InvalidOperation as exc:  # pragma: no cover - regex already guards this
        raise MoneyError(f"not a valid amount: {text!r}") from exc
    return int(value * 100)


def to_cents(value: object) -> int:
    """Convert a config value (int/str/Decimal/float KES) into cents exactly.

    Floats are routed through ``str`` so 0.1 means ten cents, not 0.1000000000000000055.
    """
    if isinstance(value, bool):
        raise MoneyError(f"not a valid amount: {value!r}")
    if isinstance(value, int):
        return value * 100
    if isinstance(value, float | Decimal):
        value = str(value)
    if isinstance(value, str):
        cleaned = value.strip().replace(",", "")
        try:
            dec = Decimal(cleaned)
        except InvalidOperation as exc:
            raise MoneyError(f"not a valid amount: {value!r}") from exc
        if dec != dec.quantize(Decimal("0.01")):
            raise MoneyError(f"more than 2 decimal places: {value!r}")
        return int(dec * 100)
    raise MoneyError(f"not a valid amount: {value!r}")


def fmt(cents: int, *, always_decimals: bool = False) -> str:
    """Format cents as '1,234.50'; whole shillings drop the '.00' unless asked."""
    sign = "-" if cents < 0 else ""
    whole, frac = divmod(abs(cents), 100)
    if frac == 0 and not always_decimals:
        return f"{sign}{whole:,}"
    return f"{sign}{whole:,}.{frac:02d}"


def kes(cents: int, *, always_decimals: bool = False) -> str:
    return f"KES {fmt(cents, always_decimals=always_decimals)}"


def plain(cents: int) -> str:
    """Machine-readable '1234.50' (no separators), for CSV and journals."""
    sign = "-" if cents < 0 else ""
    whole, frac = divmod(abs(cents), 100)
    return f"{sign}{whole}.{frac:02d}"
