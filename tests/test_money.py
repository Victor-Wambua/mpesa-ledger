import pytest
from hypothesis import given
from hypothesis import strategies as st

from mpesa_ledger.money import MoneyError, fmt, kes, parse_amount, plain, to_cents


@pytest.mark.parametrize(
    ("text", "cents"),
    [
        ("1,500.00", 150000),
        ("1500", 150000),
        ("0.5", 50),
        ("12,345,678.9", 1234567890),
        ("7.00", 700),
    ],
)
def test_parse_amount_valid(text: str, cents: int) -> None:
    assert parse_amount(text) == cents


@pytest.mark.parametrize("text", ["", "abc", "1,23,4", "15,00", "1.234", "-5", "1,2OO.00", "Ksh5"])
def test_parse_amount_rejects(text: str) -> None:
    with pytest.raises(MoneyError):
        parse_amount(text)


def test_to_cents_avoids_float_error() -> None:
    assert to_cents(0.1) == 10
    assert to_cents("1,200.50") == 120050
    assert to_cents(5) == 500
    with pytest.raises(MoneyError):
        to_cents("1.005")
    with pytest.raises(MoneyError):
        to_cents(True)


def test_formatting() -> None:
    assert fmt(150000) == "1,500"
    assert fmt(150050) == "1,500.50"
    assert fmt(-5) == "-0.05"
    assert kes(100, always_decimals=True) == "KES 1.00"
    assert plain(-12345) == "-123.45"


@given(st.integers(min_value=0, max_value=10**12))
def test_roundtrip(cents: int) -> None:
    assert parse_amount(fmt(cents, always_decimals=True)) == cents
