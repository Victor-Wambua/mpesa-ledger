from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

from mpesa_ledger.models import Kind, Transaction
from mpesa_ledger.reconcile import (
    Invoice,
    InvoiceError,
    load_invoices,
    name_similarity,
    reconcile,
    write_report_csv,
)

from .samples import txn

D0 = datetime(2025, 2, 1, 10, 0)


def inv(ref: str, customer: str, amount: int, due: date | None = date(2025, 2, 15)) -> Invoice:
    return Invoice(ref, customer, amount * 100, due)


def pay(
    name: str, amount: int, *, ref: str | None = None, days: int = 0, kind: Kind = Kind.RECEIVED
) -> Transaction:
    return txn(kind, name=name, amount=amount * 100, reference=ref, ts=D0 + timedelta(days=days))


def test_reference_plus_amount_is_full_confidence() -> None:
    p = pay("GRACE A", 12000, ref="INV-001", kind=Kind.BUSINESS_RECEIVED)
    rep = reconcile([inv("INV-001", "Grace Achieng", 12000)], [p])
    r = rep.results[0]
    assert r.status == "matched" and r.confidence >= 0.8 and r.pairings[0].payment is p
    assert rep.unmatched_payments == []


def test_reference_match_ignores_case_spacing_and_punctuation() -> None:
    p = pay("S KIPROP", 5000, ref="inv 2025 004")
    r = reconcile([inv("INV-2025-004", "Samuel Kiprop", 5000)], [p]).results[0]
    assert r.status == "matched"


def test_amount_plus_name_without_reference_is_medium_confidence() -> None:
    p = pay("PETER MWANGI", 9000)
    r = reconcile([inv("INV-9", "Peter Mwangi", 9000)], [p]).results[0]
    assert r.status == "matched" and 0.45 <= r.confidence < 0.8


def test_amount_alone_is_not_enough() -> None:
    p = pay("COMPLETE STRANGER", 9000)
    rep = reconcile([inv("INV-9", "Peter Mwangi", 9000)], [p])
    assert rep.results[0].status == "unmatched" and rep.unmatched_payments == [p]


def test_partial_payments_accumulate() -> None:
    ps = [
        pay("KILIMANI CATERERS", 10000, ref="INV-3", days=1),
        pay("KILIMANI CATERERS", 12000, ref="INV-3", days=8),
    ]
    r = reconcile([inv("INV-3", "Kilimani Caterers", 30000)], ps).results[0]
    assert r.status == "partial" and r.paid_cents == 2_200_000 and r.balance_cents == 800_000
    assert len(r.pairings) == 2


def test_overpayment_is_reported() -> None:
    p = pay("A B", 7000, ref="INV-5")
    assert reconcile([inv("INV-5", "A B", 5000)], [p]).results[0].status == "overpaid"


def test_a_payment_settles_only_one_invoice() -> None:
    p = pay("JOY K", 5000)
    rep = reconcile(
        [inv("INV-A", "Joy K", 5000), inv("INV-B", "Joy K", 5000, date(2025, 3, 1))], [p]
    )
    assert [r.status for r in rep.results] == ["matched", "unmatched"]  # earliest due first


def test_two_identical_invoices_two_payments() -> None:
    ps = [pay("JOY K", 5000, days=1), pay("JOY K", 5000, days=20)]
    rep = reconcile([inv("INV-A", "Joy K", 5000), inv("INV-B", "Joy K", 5000)], ps)
    assert [r.status for r in rep.results] == ["matched", "matched"]


def test_settled_invoice_does_not_absorb_a_coincidental_second_payment() -> None:
    ps = [pay("JOY K", 5000, ref="INV-A", days=1), pay("JOY K", 5000, days=5)]
    rep = reconcile([inv("INV-A", "Joy K", 5000)], ps)
    assert rep.results[0].status == "matched" and len(rep.unmatched_payments) == 1


def test_outgoing_and_cash_deposits_are_not_payments() -> None:
    out = pay("JOY K", 5000, ref="INV-A", kind=Kind.SENT)
    dep = pay("JOY K", 5000, ref="INV-A", kind=Kind.DEPOSIT)
    assert reconcile([inv("INV-A", "Joy K", 5000)], [out, dep]).results[0].status == "unmatched"


def test_min_confidence_is_adjustable() -> None:
    p = pay("PETER MWANGI", 9000)
    assert (
        reconcile([inv("I", "Peter Mwangi", 9000)], [p], min_confidence=0.9).results[0].status
        == "unmatched"
    )


def test_name_similarity() -> None:
    assert name_similarity("Grace Achieng", "ACHIENG, GRACE") == 1.0
    assert name_similarity("Grace Achieng", "Grace Achieng Ltd") > 0.8
    assert name_similarity("Grace", "") == 0.0
    assert name_similarity("Alpha", "Zulu") < 0.5


def test_load_invoices(tmp_path: Path) -> None:
    f = tmp_path / "i.csv"
    f.write_text(
        'Ref,Customer,Amount,Due_Date\nA1,Jo,"1,200.50",2025-03-01\nA2,Al,KES 300,15/03/2025\nA3,Bo,5,\n'
    )
    items = load_invoices(f)
    assert [(i.ref, i.amount_cents, i.due) for i in items] == [
        ("A1", 120050, date(2025, 3, 1)),
        ("A2", 30000, date(2025, 3, 15)),
        ("A3", 500, None),
    ]


@pytest.mark.parametrize(
    "csv_text",
    [
        "ref,customer\nA,B\n",
        "ref,customer,amount\n,B,5\n",
        "ref,customer,amount\nA,B,abc\n",
        "ref,customer,amount\nA,B,-5\n",
        "ref,customer,amount\nA,B,5\nA,C,6\n",
        "ref,customer,amount,due_date\nA,B,5,yesterday\n",
    ],
)
def test_bad_invoice_files(tmp_path: Path, csv_text: str) -> None:
    f = tmp_path / "i.csv"
    f.write_text(csv_text)
    with pytest.raises(InvoiceError):
        load_invoices(f)


def test_report_csv(tmp_path: Path) -> None:
    ps = [pay("A B", 5000, ref="INV-1"), pay("NOBODY", 100)]
    rep = reconcile([inv("INV-1", "A B", 5000), inv("INV-2", "C D", 100)], ps)
    out = tmp_path / "r.csv"
    write_report_csv(rep, out)
    rows = out.read_text().splitlines()
    assert rows[0].startswith("row_type,ref,customer")
    assert any(r.startswith("invoice,INV-1") and ",matched," in r for r in rows)
    assert any(r.startswith("unmatched_payment") for r in rows)
