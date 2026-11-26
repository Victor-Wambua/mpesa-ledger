import csv
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from mpesa_ledger.export import (
    CSV_COLUMNS,
    account_name,
    build_journal,
    check_journal,
    safe_cell,
    write_csv,
)
from mpesa_ledger.models import Kind, Split, Transaction

from .samples import txn

T0 = datetime(2025, 3, 1, 8, 0)


def build_chain(
    specs: list[tuple[Kind, int, int]], start: int = 500_000
) -> tuple[list[Transaction], int]:
    out: list[Transaction] = []
    bal = start
    for i, (kind, amount, cost) in enumerate(specs):
        proto = txn(
            kind,
            ts=T0 + timedelta(hours=i),
            amount=amount,
            cost=cost,
            name="PAYEE",
            related_code=None,
        )
        bal += proto.wallet_delta()
        has_balance = kind != Kind.FULIZA_DRAW
        out.append(
            txn(
                kind, ts=proto.ts, amount=amount, cost=cost, name="PAYEE", code=proto.code,
                balance=bal if has_balance else None,
                category="Food:Eating out" if kind == Kind.TILL else None,
            )
        )  # fmt: skip
    return out, bal


SPEND = [Kind.SENT, Kind.PAYBILL, Kind.TILL, Kind.WITHDRAWAL, Kind.AIRTIME]
INCOME = [
    Kind.RECEIVED,
    Kind.DEPOSIT,
    Kind.REVERSAL,
    Kind.FULIZA_DRAW,
    Kind.FULIZA_REPAY,
    Kind.BALANCE,
]


@st.composite
def specs(draw: st.DrawFn) -> list[tuple[Kind, int, int]]:
    n = draw(st.integers(min_value=3, max_value=25))
    items = []
    for _ in range(n):
        kind = draw(st.sampled_from(SPEND + INCOME))
        amount = 0 if kind == Kind.BALANCE else draw(st.integers(min_value=1, max_value=2_000_000))
        cost = draw(st.integers(min_value=0, max_value=20_000)) if kind in SPEND else 0
        if kind == Kind.FULIZA_DRAW:
            cost = draw(st.integers(min_value=0, max_value=5_000))
        items.append((kind, amount, cost))
    # last message must carry a balance so a final check is possible
    if items[-1][0] == Kind.FULIZA_DRAW:
        items.append((Kind.RECEIVED, 100, 0))
    return items


@pytest.mark.parametrize("fmt", ["hledger", "beancount"])
@given(specs())
@settings(max_examples=60, deadline=None)
def test_journal_always_balances_and_matches_final_balance(
    fmt: str, spec: list[tuple[Kind, int, int]]
) -> None:
    msgs, final = build_chain(spec)
    text = build_journal(msgs, fmt)
    check = check_journal(text, fmt)
    assert check.ok, check.errors[:3]
    wallet = check.balances.get("Assets:MPesa", 0)
    assert wallet == final  # opening balance + every entry == the balance on the last receipt


@pytest.mark.parametrize("fmt", ["hledger", "beancount"])
@given(specs(), st.data())
@settings(max_examples=40, deadline=None)
def test_journal_stays_balanced_with_missing_messages(
    fmt: str, spec: list[tuple[Kind, int, int]], data: st.DataObject
) -> None:
    msgs, final = build_chain(spec)
    drop = data.draw(st.integers(min_value=1, max_value=len(msgs) - 2))
    gone = msgs.pop(drop)
    text = build_journal(msgs, fmt)
    check = check_journal(text, fmt)
    assert check.ok, check.errors[:3]
    if gone.balance_cents is not None:  # explicit "Unaccounted" entry keeps totals honest
        assert check.balances.get("Assets:MPesa", 0) == final


def test_beancount_declares_accounts_and_hledger_codes() -> None:
    msgs, _ = build_chain([(Kind.TILL, 10_000, 0), (Kind.SENT, 5_000, 700)])
    bean = build_journal(msgs, "beancount")
    assert 'option "operating_currency" "KES"' in bean and "open Expenses:Food:Eating-out" in bean
    hl = build_journal(msgs, "hledger")
    assert f"({msgs[0].code})" in hl and "Expenses:Fees:MPesa" in hl


def test_splits_become_multiple_postings() -> None:
    t = txn(
        Kind.TILL,
        amount=10_000,
        balance=490_000,
        name="SHOP",
        splits=(Split("Food", 6_000), Split("Home:Cleaning", 4_000)),
    )
    text = build_journal([t], "hledger")
    assert "Expenses:Food" in text and "Expenses:Home:Cleaning" in text
    assert check_journal(text, "hledger").ok


def test_fuliza_draw_and_repay_use_a_liability_account() -> None:
    msgs, final = build_chain(
        [(Kind.FULIZA_DRAW, 50_000, 500), (Kind.TILL, 540_000, 0), (Kind.FULIZA_REPAY, 50_500, 0)]
    )
    check = check_journal(build_journal(msgs, "beancount"), "beancount")
    assert (
        check.ok
        and check.balances["Liabilities:Fuliza"] == 0
        and check.balances["Assets:MPesa"] == final
    )


def test_reversal_credits_the_original_category() -> None:
    sent = txn(
        Kind.SENT,
        amount=30_000,
        cost=1_000,
        balance=469_000,
        category="Transfers:People",
        code="ORIGINAL001",
    )
    rev = txn(
        Kind.REVERSAL,
        amount=30_000,
        balance=499_000,
        related_code="ORIGINAL001",
        ts=T0 + timedelta(hours=1),
    )
    text = build_journal([sent, rev], "hledger")
    check = check_journal(text, "hledger")
    assert check.ok and check.balances["Expenses:Transfers:People"] == 0


def test_utility_account_is_separate() -> None:
    biz = txn(
        Kind.BUSINESS_RECEIVED,
        amount=120_000,
        balance=120_000,
        account="utility",
        reference="INV-1",
        category="Income:Sales",
    )
    check = check_journal(build_journal([biz], "beancount"), "beancount")
    assert check.ok and check.balances["Assets:MPesa:Utility"] == 120_000
    assert check.balances["Income:Sales"] == -120_000


def test_account_name_sanitising() -> None:
    assert account_name("Expenses", "Food:Eating out") == "Expenses:Food:Eating-out"
    assert account_name("Income", "Income:Sales") == "Income:Sales"
    assert account_name("Expenses", "café & bar!") == "Expenses:Caf-bar"
    assert account_name("Expenses", "") == "Expenses:Uncategorised"
    assert account_name("Expenses", "lower:case") == "Expenses:Lower:Case"


def test_checker_catches_unbalanced_and_unopened() -> None:
    bad = (
        'option "operating_currency" "KES"\n2025-01-01 open Assets:MPesa\n\n'
        '2025-01-02 * "X" "y"\n  Assets:MPesa  -10.00 KES\n  Expenses:Food  9.99 KES\n'
    )
    errors = check_journal(bad, "beancount").errors
    assert any("does not balance" in e for e in errors) and any(
        "before 'open'" in e for e in errors
    )


def test_checker_catches_garbage_lines() -> None:
    errors = check_journal(
        "2025-01-02 * x\n    Assets:A  1.00 KES\n    Assets:B  -1.00 KES\nwat\n", "hledger"
    ).errors
    assert any("cannot read" in e for e in errors)


def test_unknown_journal_format() -> None:
    with pytest.raises(ValueError, match="unknown journal format"):
        build_journal([], "ledger-cli")


def test_quotes_in_payee_cannot_break_beancount_syntax() -> None:
    t = txn(Kind.TILL, name='EVIL "QUOTE" SHOP', amount=100, balance=1)
    assert check_journal(build_journal([t], "beancount"), "beancount").ok


# --- csv -----------------------------------------------------------------------------------


@pytest.mark.parametrize("value", ["=SUM(A1)", "+1", "-2", "@x", "\tx"])
def test_formula_injection_is_neutralised(value: str) -> None:
    assert safe_cell(value).startswith("'")
    assert safe_cell("Normal") == "Normal"


def test_csv_export(tmp_path: Path) -> None:
    a = txn(
        Kind.SENT,
        name="=HYPERLINK(1)",
        phone="254700000011",
        amount=12_345,
        cost=700,
        balance=5,
        category="Transfers",
        note="hi, there",
    )
    b = txn(
        Kind.TILL, ts=T0 - timedelta(days=1), amount=500, splits=(Split("A", 200), Split("B", 300))
    )
    out = tmp_path / "x.csv"
    assert write_csv([a, b], out) == 2
    with out.open(newline="") as fh:
        rows = list(csv.DictReader(fh))
    assert list(rows[0]) == CSV_COLUMNS
    assert rows[0]["code"] == b.code and rows[0]["splits"] == "A=2.00;B=3.00"  # sorted by time
    assert rows[1]["counterparty"] == "'=HYPERLINK(1)" and rows[1]["amount"] == "123.45"
    assert (
        rows[1]["cost"] == "7.00"
        and rows[1]["note"] == "hi, there"
        and rows[1]["direction"] == "out"
    )
