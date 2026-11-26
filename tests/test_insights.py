from datetime import date, datetime, timedelta
from pathlib import Path

import pytest
import yaml

from mpesa_ledger.anomalies import detect_anomalies
from mpesa_ledger.budgets import BudgetError, budget_status, load_budget, parse_budget, spent_in
from mpesa_ledger.fees import TariffError, analyse_fees, load_tariff, parse_tariff
from mpesa_ledger.models import Kind
from mpesa_ledger.recurring import detect_recurring

from .samples import txn

D0 = datetime(2025, 1, 5, 10, 0)

# --- budgets -------------------------------------------------------------------------------


def test_budget_covers_children_and_flags_status() -> None:
    b = parse_budget({"warn_at": 0.8, "monthly": {"Food": 10000, "Fun": 1000, "Rent": 5000}})
    spent = {"Food:Groceries": 600_000, "Food:Eating out": 250_000, "Fun": 150_000, "Rent": 10_000}
    lines = {ln.category: ln for ln in budget_status(b, "2025-03", spent)}
    assert lines["Food"].spent_cents == 850_000 and lines["Food"].status == "warn"
    assert lines["Fun"].status == "over" and lines["Fun"].remaining_cents == -50_000
    assert lines["Rent"].status == "ok"


def test_budget_prefix_is_not_a_substring_match() -> None:
    assert spent_in("Food", {"Foodstuff": 100, "Food:Fruit": 5}) == 5


def test_month_override_replaces_monthly_limit() -> None:
    b = parse_budget({"monthly": {"Food": 100}, "months": {"2025-03": {"Food": 50}}})
    assert b.limits_for("2025-03")["Food"] == 5000 and b.limits_for("2025-04")["Food"] == 10000


@pytest.mark.parametrize(
    "bad",
    [
        [],
        {"warn_at": 2},
        {"monthly": {"Food": -5}},
        {"monthly": {"Food": "lots"}},
        {"monthly": ["Food"]},
        {"months": ["x"]},
    ],
)
def test_bad_budget_files(bad: object) -> None:
    with pytest.raises(BudgetError):
        parse_budget(bad)


def test_load_budget_missing_file_is_none(tmp_path: Path) -> None:
    assert load_budget(tmp_path / "nope.yaml") is None
    f = tmp_path / "b.yaml"
    f.write_text(yaml.safe_dump({"monthly": {"Food": 100}}))
    b = load_budget(f)
    assert b is not None and b.monthly == {"Food": 10000}


# --- recurring -----------------------------------------------------------------------------


def monthly(name: str, amounts: list[int], kind: Kind = Kind.PAYBILL) -> list:  # type: ignore[type-arg]
    return [
        txn(kind, name=name, ts=D0 + timedelta(days=30 * i), amount=a, reference="R")
        for i, a in enumerate(amounts)
    ]


def test_detects_monthly_fixed_amount() -> None:
    (r,) = detect_recurring(monthly("LANDLORD", [1_800_000] * 4))
    assert (r.period, r.count, r.amount_stable, r.direction) == ("monthly", 4, True, "out")
    assert r.next_expected == (D0 + timedelta(days=90 + 30)).date()
    assert r.confidence == 1.0


def test_variable_amount_is_marked_and_less_confident() -> None:
    (r,) = detect_recurring(monthly("POWER", [100_000, 220_000, 150_000]))
    assert r.period == "monthly" and not r.amount_stable and r.confidence == 0.8


def test_weekly_and_income_direction() -> None:
    items = [
        txn(Kind.RECEIVED, name="CLIENT", ts=D0 + timedelta(days=7 * i), phone="254700000031")
        for i in range(4)
    ]
    (r,) = detect_recurring(items)
    assert r.period == "weekly" and r.direction == "in"


def test_irregular_or_too_few_are_not_recurring() -> None:
    assert detect_recurring(monthly("A", [100, 100])) == []
    irregular = [txn(name="B", ts=D0 + timedelta(days=d)) for d in (0, 3, 31, 90)]
    assert detect_recurring(irregular) == []


def test_same_day_payments_count_once() -> None:
    items = monthly("RENT", [100, 100, 100]) + monthly("RENT", [100, 100, 100])
    (r,) = detect_recurring(items)
    assert r.count == 3


# --- anomalies -----------------------------------------------------------------------------


def base_history() -> list:  # type: ignore[type-arg]
    return [txn(name=f"SHOP{i % 3}", ts=D0 + timedelta(days=i), amount=50_000) for i in range(40)]


def test_duplicate_within_window_flagged_but_not_outside_it() -> None:
    a = txn(Kind.TILL, name="CAFE", ts=D0, amount=120_000)
    b = txn(Kind.TILL, name="CAFE", ts=D0 + timedelta(minutes=4), amount=120_000)
    c = txn(Kind.TILL, name="CAFE", ts=D0 + timedelta(minutes=40), amount=120_000)
    flags = detect_anomalies([a, b, c])
    assert [f.code for f in flags] == [b.code] and flags[0].kinds == ("duplicate",)
    assert a.code in flags[0].reason


def test_different_amount_is_not_a_duplicate() -> None:
    a = txn(name="CAFE", ts=D0, amount=120_000)
    b = txn(name="CAFE", ts=D0 + timedelta(minutes=2), amount=130_000)
    assert detect_anomalies([a, b]) == []


def test_large_amount_flagged_unless_recurring() -> None:
    big = txn(Kind.PAYBILL, name="LANDLORD", ts=D0 + timedelta(days=20), amount=2_000_000)
    hist = base_history()
    assert "large" in detect_anomalies([*hist, big])[0].kinds
    quiet = detect_anomalies([*hist, big], recurring_labels=frozenset({"LANDLORD"}))
    assert all("large" not in f.kinds for f in quiet)


def test_new_payee_large_needs_history_first() -> None:
    hist = base_history()
    stranger = txn(
        Kind.SENT, name="STRANGER", phone="254700000099", ts=D0 + timedelta(days=30), amount=400_000
    )
    early = txn(
        Kind.SENT, name="EARLY", phone="254700000098", ts=D0 + timedelta(days=2), amount=400_000
    )
    flags = {f.code: f for f in detect_anomalies([*hist, stranger, early])}
    assert "new_payee" in flags[stranger.code].kinds
    assert early.code not in flags


def test_small_payments_from_new_payees_are_quiet() -> None:
    hist = base_history()
    tiny = txn(
        Kind.SENT, name="NEW", phone="254700000097", ts=D0 + timedelta(days=30), amount=20_000
    )
    assert detect_anomalies([*hist, tiny]) == []


def test_no_spend_no_flags() -> None:
    assert detect_anomalies([]) == []


# --- fees ----------------------------------------------------------------------------------

TARIFF = parse_tariff(
    {
        "send_to_person": [
            {"up_to": 100, "cost": 0},
            {"up_to": 1000, "cost": 10},
            {"up_to": 5000, "cost": 30},
        ]
    }
)


def test_tariff_lookup_boundaries() -> None:
    assert TARIFF.cost_for(10_000) == 0
    assert TARIFF.cost_for(10_001) == 1000
    assert TARIFF.cost_for(100_000) == 1000
    assert TARIFF.cost_for(500_001) is None


@pytest.mark.parametrize(
    "bad",
    [None, {}, {"send_to_person": []}, {"send_to_person": [{"up_to": 5}]},
     {"send_to_person": [{"up_to": 500, "cost": 1}, {"up_to": 100, "cost": 1}]}],
)  # fmt: skip
def test_bad_tariffs(bad: object) -> None:
    with pytest.raises(TariffError):
        parse_tariff(bad)


def test_missing_tariff_file_means_no_batching(tmp_path: Path) -> None:
    assert load_tariff(tmp_path / "tariffs.yaml") is None
    sends = [
        txn(
            Kind.SENT,
            name="MUM",
            phone="254700000011",
            ts=D0 + timedelta(hours=h),
            amount=50_000,
            cost=1000,
        )
        for h in (0, 2)
    ]
    out = analyse_fees(sends)
    assert not out.batching_available and out.batching == [] and out.total_cents == 2000


def test_batching_saving_uses_only_the_supplied_tariff() -> None:
    sends = [
        txn(
            Kind.SENT,
            name="MUM",
            phone="254700000011",
            ts=D0 + timedelta(hours=h),
            amount=50_000,
            cost=1000,
        )
        for h in (0, 2)
    ]
    other_day = txn(
        Kind.SENT,
        name="MUM",
        phone="254700000011",
        ts=D0 + timedelta(days=1),
        amount=50_000,
        cost=1000,
    )
    out = analyse_fees([*sends, other_day], tariff=TARIFF)
    assert out.batching_available and len(out.batching) == 1
    g = out.batching[0]
    assert (g.sends, g.total_cents, g.paid_cents, g.combined_cents) == (2, 100_000, 2000, 1000)
    assert out.saving_cents == 1000


def test_no_saving_when_one_combined_send_costs_the_same_or_more() -> None:
    sends = [
        txn(
            Kind.SENT,
            name="MUM",
            phone="254700000011",
            ts=D0 + timedelta(hours=h),
            amount=60_000,
            cost=1000,
        )
        for h in (0, 1)
    ]
    assert analyse_fees(sends, tariff=TARIFF).batching == []  # 1200 combined falls in the 3000 band


def test_inferred_costs_are_included_and_counted() -> None:
    from dataclasses import replace

    t = replace(txn(Kind.SENT, name="X", phone="254700000011", amount=10_000), cost_known=False)
    out = analyse_fees([t], inferred={t.code: 700})
    assert out.total_cents == 700 and out.inferred_count == 1


def test_fees_by_month_and_percent() -> None:
    a = txn(
        Kind.SENT,
        name="A",
        phone="254700000011",
        ts=datetime(2025, 1, 31, 10),
        amount=100_000,
        cost=2000,
    )
    b = txn(Kind.WITHDRAWAL, name="AG", ts=datetime(2025, 2, 1, 10), amount=100_000, cost=2800)
    out = analyse_fees([a, b])
    assert out.by_month == {"2025-01": 2000, "2025-02": 2800}
    assert round(out.percent_of_sent, 2) == 2.4
    assert date(2025, 1, 31) == a.ts.date()
