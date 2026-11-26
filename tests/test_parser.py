from datetime import datetime

import pytest

from mpesa_ledger.models import Kind, Transaction, Unparsed
from mpesa_ledger.parser import parse_message

from .samples import ALL_FORMATS, FULIZA_DRAW, FULIZA_REPAY, FULIZA_TS, PAYBILL, SENT, TILL


def ok(body: str, **kw: object) -> Transaction:
    result = parse_message(body, **kw)  # type: ignore[arg-type]
    assert isinstance(result, Transaction), result
    return result


def bad(body: str, **kw: object) -> Unparsed:
    result = parse_message(body, **kw)  # type: ignore[arg-type]
    assert isinstance(result, Unparsed), result
    return result


@pytest.mark.parametrize(
    "kind", [k for k in ALL_FORMATS if k not in {Kind.FULIZA_DRAW, Kind.FULIZA_REPAY}]
)
def test_every_format_parses_to_its_kind(kind: Kind) -> None:
    t = ok(ALL_FORMATS[kind])
    assert t.kind == kind
    assert len(t.code) == 10


@pytest.mark.parametrize("kind", [Kind.FULIZA_DRAW, Kind.FULIZA_REPAY])
def test_fuliza_needs_a_supplied_timestamp(kind: Kind) -> None:
    assert "no timestamp" in bad(ALL_FORMATS[kind]).reason
    t = ok(ALL_FORMATS[kind], received_at=FULIZA_TS)
    assert t.kind == kind
    assert t.ts == FULIZA_TS


def test_received_fields() -> None:
    t = ok(ALL_FORMATS[Kind.RECEIVED])
    assert (t.code, t.name, t.phone) == ("QJK1A2B3C4", "JOHN KAMAU", "254700000001")
    assert t.amount_cents == 150000
    assert t.balance_cents == 532050
    assert t.ts == datetime(2025, 3, 12, 14, 2)
    assert t.cost_known and t.cost_cents == 0


def test_sent_has_cost_and_phone() -> None:
    t = ok(SENT)
    assert t.cost_cents == 700 and t.cost_known
    assert t.phone == "254700000002"
    assert t.balance_cents == 481350


def test_paybill_with_and_without_number() -> None:
    plain = ok(PAYBILL)
    numbered = ok(PAYBILL.replace("sent to KPLC", "sent to 000102 - KPLC"))
    assert plain.paybill is None and numbered.paybill == "000102"
    assert plain.name == numbered.name == "KPLC PREPAID"
    assert plain.reference == "14100000001"


def test_paybill_account_that_looks_like_a_phone_is_still_paybill() -> None:
    t = ok(PAYBILL.replace("14100000001", "0700000001"))
    assert t.kind == Kind.PAYBILL
    assert t.reference == "0700000001"


def test_till_strips_trailing_dot() -> None:
    assert ok(TILL).name == "GREENFIELD SUPERMARKET"


def test_withdrawal_agent_and_cost() -> None:
    t = ok(ALL_FORMATS[Kind.WITHDRAWAL])
    assert t.agent == "100231" and t.name == "TWIGA AGENCY" and t.cost_cents == 2800


def test_deposit_agent_number_after_name() -> None:
    t = ok(ALL_FORMATS[Kind.DEPOSIT])
    assert t.agent == "100231" and t.name == "TWIGA AGENCY"


def test_reversal_links_to_original() -> None:
    t = ok(ALL_FORMATS[Kind.REVERSAL])
    assert t.related_code == "QJK1A2B3C5" and t.amount_cents == 50000


def test_balance_statement_has_zero_amount() -> None:
    t = ok(ALL_FORMATS[Kind.BALANCE])
    assert t.amount_cents == 0 and t.balance_cents == 343550


def test_fuliza_fee_is_the_cost() -> None:
    t = ok(FULIZA_DRAW, received_at=FULIZA_TS)
    assert t.amount_cents == 20000 and t.cost_cents == 200
    assert t.balance_cents is None


def test_fuliza_repay_balance_without_new_prefix() -> None:
    t = ok(FULIZA_REPAY, received_at=FULIZA_TS)
    assert t.balance_cents == 300000 and t.amount_cents == 20200


def test_business_receipt_goes_to_utility_account() -> None:
    t = ok(ALL_FORMATS[Kind.BUSINESS_RECEIVED])
    assert t.account == "utility" and t.reference == "INV-1001" and t.balance_cents == 530000


# --- tolerance -----------------------------------------------------------------------------


def test_missing_cost_is_tolerated_and_flagged_unknown() -> None:
    t = ok(SENT.replace(" Transaction cost, Ksh7.00.", ""))
    assert t.cost_known is False and t.cost_cents == 0


def test_missing_balance_is_tolerated() -> None:
    t = ok(SENT.replace("New M-PESA balance is Ksh4,813.50. ", ""))
    assert t.balance_cents is None


@pytest.mark.parametrize("currency", ["Ksh", "KES", "KSH", "Kshs", "Ksh.", "Ksh ", "KES "])
def test_currency_spellings(currency: str) -> None:
    t = ok(SENT.replace("Ksh500.00", f"{currency}500.00"))
    assert t.amount_cents == 50000


def test_amounts_with_thousands_separators_and_without() -> None:
    assert ok(SENT.replace("Ksh500.00", "Ksh1,234,567.89")).amount_cents == 123456789
    assert ok(SENT.replace("Ksh500.00", "Ksh1234567")).amount_cents == 123456700


@pytest.mark.parametrize(
    ("stamp", "expected"),
    [
        ("12/3/25 at 2:02 PM", datetime(2025, 3, 12, 14, 2)),
        ("1/12/2025 at 12:00 AM", datetime(2025, 12, 1, 0, 0)),
        ("01/02/25 at 12:30 PM", datetime(2025, 2, 1, 12, 30)),
        ("5/6/25 at 11:59PM", datetime(2025, 6, 5, 23, 59)),
        ("5/6/25 at 9:05 a.m.", datetime(2025, 6, 5, 9, 5)),
        ("5/6/25 at 9:05 pm", datetime(2025, 6, 5, 21, 5)),
    ],
)
def test_datetime_variants_are_timezone_less(stamp: str, expected: datetime) -> None:
    t = ok(SENT.replace("12/3/25 at 2:30 PM", stamp))
    assert t.ts == expected and t.ts.tzinfo is None


def test_whitespace_and_newlines_are_tolerated() -> None:
    messy = SENT.replace(". ", ".\n  ").replace("sent to", "sent  to").replace("\xa0", " ")
    assert ok(messy).amount_cents == 50000
    assert ok("\xa0" + SENT.replace(" ", "\xa0")).amount_cents == 50000


def test_body_date_wins_over_supplied_timestamp() -> None:
    assert ok(SENT, received_at=datetime(2020, 1, 1)).ts == datetime(2025, 3, 12, 14, 30)


# --- negatives: unparsed with a reason, never a crash ---------------------------------------


@pytest.mark.parametrize(
    ("body", "reason"),
    [
        ("", "empty"),
        ("   \n ", "empty"),
        ("Dear customer, win a prize now", "not an M-Pesa receipt"),
        (
            "Confirmed. You have received Ksh100.00 from A B 0700000001 on 1/1/25 at 1:00 PM.",
            "not an M-Pesa receipt",
        ),
        (
            "qjk1a2b3c4 Confirmed. Ksh5.00 sent to A B 0700000001 on 1/1/25 at 1:00 PM.",
            "not an M-Pesa receipt",
        ),
        (
            "QJK1A2B3C Confirmed. Ksh5.00 sent to A B 0700000001 on 1/1/25 at 1:00 PM.",
            "not an M-Pesa receipt",
        ),
        ("QJK1A2B3C4 Confirmed. Ksh100.00 transferred to your savings pocket", "unrecognised"),
        (SENT.replace("Ksh500.00", "Ksh5OO.00"), "unrecognised"),
        (SENT.replace("12/3/25", "32/3/25"), "invalid date"),
        (SENT.replace("12/3/25", "29/2/25"), "invalid date"),
        (SENT.replace("12/3/25", "12/13/25"), "invalid date"),
        (SENT.replace("2:30 PM", "13:30 PM"), "invalid time"),
        (SENT.replace("2:30 PM", "2:75 PM"), "invalid time"),
        (SENT.replace("at 2:30 PM", "at 14:30"), "AM/PM"),
        (SENT.replace("Ksh500.00", "Ksh5,00.00"), "invalid amount"),
        (SENT.replace("Ksh500.00 sent", "Ksh500.123 sent"), "invalid amount"),
        (SENT.replace("balance is Ksh4,813.50", "balance is Ksh4,8.50"), "invalid balance"),
        (SENT.replace("Ksh7.00", "Ksh7.999"), "invalid transaction cost"),
        (SENT.replace("on 12/3/25 at 2:30 PM", ""), "unrecognised"),
    ],
)
def test_bad_messages_are_unparsed_with_a_reason(body: str, reason: str) -> None:
    assert reason in bad(body).reason


def test_unparsed_keeps_original_text_and_source() -> None:
    u = bad("hello", source="inbox.txt")
    assert u.raw == "hello" and u.source == "inbox.txt"


def test_nothing_crashes_on_garbage() -> None:
    for junk in ["\x00\x01", "💸" * 50, "QJK1A2B3C4 Confirmed." * 3, "Ksh" * 100, "(" * 500]:
        assert isinstance(parse_message(junk), (Unparsed, Transaction))


def test_sample_messages_chain_into_a_consistent_ledger() -> None:
    from mpesa_ledger.integrity import analyse

    wallet = [
        k
        for k in ALL_FORMATS
        if k not in {Kind.FULIZA_DRAW, Kind.FULIZA_REPAY, Kind.BUSINESS_RECEIVED}
    ]
    report = analyse([ok(ALL_FORMATS[k]) for k in wallet])
    assert report.ok, [g.describe() for g in report.gaps]
    assert report.checked == len(wallet) - 1
