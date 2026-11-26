"""Match incoming payments to invoices (for small businesses).

Scoring, per (invoice, payment) pair - the weights are the whole story, nothing hidden:

    reference text from the invoice found in the payment's reference/message   +0.50
    payment amount equals the invoice amount exactly                           +0.30
    payer name resembles the customer name (0 at 50% similarity, full at 100%) up to +0.20

A pair is accepted at 0.45 or more (configurable). A payment is used at most once; an
invoice can be settled by several payments (partial payments). Confidence of an invoice
is the lowest confidence among its accepted pairs, so one weak link is visible.
"""

from __future__ import annotations

import csv
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from difflib import SequenceMatcher
from pathlib import Path

from .models import INCOME_KINDS, Kind, Transaction
from .money import MoneyError, parse_amount, plain

W_REF, W_AMOUNT, W_NAME = 0.50, 0.30, 0.20
DEFAULT_MIN_CONFIDENCE = 0.45


class InvoiceError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class Invoice:
    ref: str
    customer: str
    amount_cents: int
    due: date | None


@dataclass(frozen=True, slots=True)
class Pairing:
    payment: Transaction
    confidence: float
    reasons: tuple[str, ...]


@dataclass(slots=True)
class InvoiceResult:
    invoice: Invoice
    status: str  # "matched" | "partial" | "overpaid" | "unmatched"
    pairings: list[Pairing] = field(default_factory=list)

    @property
    def paid_cents(self) -> int:
        return sum(p.payment.amount_cents for p in self.pairings)

    @property
    def balance_cents(self) -> int:
        return self.invoice.amount_cents - self.paid_cents

    @property
    def confidence(self) -> float:
        return min((p.confidence for p in self.pairings), default=0.0)


@dataclass(slots=True)
class ReconcileReport:
    results: list[InvoiceResult]
    unmatched_payments: list[Transaction]

    def count(self, status: str) -> int:
        return sum(1 for r in self.results if r.status == status)


_NON_ALNUM = re.compile(r"[^a-z0-9]+")


def _compact(text: str) -> str:
    return _NON_ALNUM.sub("", text.lower())


def _tokens(name: str) -> str:
    return " ".join(sorted(t for t in _NON_ALNUM.split(name.lower()) if t))


def name_similarity(a: str, b: str) -> float:
    """0..1 similarity, insensitive to case, punctuation and word order."""
    ta, tb = _tokens(a), _tokens(b)
    if not ta or not tb:
        return 0.0
    return SequenceMatcher(None, ta, tb).ratio()


def _parse_date(text: str) -> date | None:
    text = text.strip()
    if not text:
        return None
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d/%m/%y"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    raise InvoiceError(f"unreadable date {text!r} (use YYYY-MM-DD or DD/MM/YYYY)")


def load_invoices(path: Path) -> list[Invoice]:
    """CSV with columns ref, customer, amount, due_date (case-insensitive headers)."""
    if not path.is_file():
        raise InvoiceError(f"no such file: {path}")
    with path.open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        cols = {(c or "").strip().lower(): c for c in (reader.fieldnames or [])}
        missing = [c for c in ("ref", "customer", "amount") if c not in cols]
        if missing:
            raise InvoiceError(f"invoice CSV is missing column(s): {', '.join(missing)}")
        due_col = cols.get("due_date") or cols.get("due")
        invoices: list[Invoice] = []
        seen: set[str] = set()
        for line_no, row in enumerate(reader, start=2):
            ref = (row[cols["ref"]] or "").strip()
            if not ref:
                raise InvoiceError(f"line {line_no}: empty invoice ref")
            if ref in seen:
                raise InvoiceError(f"line {line_no}: duplicate invoice ref {ref!r}")
            seen.add(ref)
            try:
                amount = parse_amount((row[cols["amount"]] or "").replace("KES", "").strip())
            except MoneyError as exc:
                raise InvoiceError(f"line {line_no}: {exc}") from exc
            if amount <= 0:
                raise InvoiceError(f"line {line_no}: amount must be positive")
            invoices.append(
                Invoice(
                    ref=ref,
                    customer=(row[cols["customer"]] or "").strip(),
                    amount_cents=amount,
                    due=_parse_date(row[due_col] or "") if due_col else None,
                )
            )
    return invoices


def _score(inv: Invoice, pay: Transaction) -> tuple[float, tuple[str, ...]]:
    score, reasons = 0.0, []
    ref = _compact(inv.ref)
    if len(ref) >= 3 and ref in _compact(f"{pay.reference or ''} {pay.raw}"):
        score += W_REF
        reasons.append("invoice reference found in payment")
    if pay.amount_cents == inv.amount_cents:
        score += W_AMOUNT
        reasons.append("exact amount")
    sim = name_similarity(inv.customer, pay.name or "")
    if sim > 0.5:
        score += W_NAME * (sim - 0.5) / 0.5
        reasons.append(f"payer name {sim:.0%} similar")
    return round(score, 4), tuple(reasons)


def reconcile(
    invoices: list[Invoice],
    transactions: list[Transaction],
    min_confidence: float = DEFAULT_MIN_CONFIDENCE,
) -> ReconcileReport:
    payments = sorted(
        (t for t in transactions if t.kind in INCOME_KINDS - {Kind.DEPOSIT}),
        key=lambda t: (t.ts, t.code),
    )
    scored: list[tuple[float, date, int, int, tuple[str, ...]]] = []
    for ii, inv in enumerate(invoices):
        for pi, pay in enumerate(payments):
            score, reasons = _score(inv, pay)
            if score >= min_confidence:
                scored.append((score, inv.due or date.max, ii, pi, reasons))
    # best score first; ties go to the earliest-due invoice, then the earliest payment
    scored.sort(key=lambda s: (-s[0], s[1], s[2], s[3]))

    remaining = [inv.amount_cents for inv in invoices]
    results = [InvoiceResult(inv, "unmatched") for inv in invoices]
    used: set[int] = set()
    for score, _due, ii, pi, reasons in scored:
        if pi in used:
            continue
        has_ref = "invoice reference found in payment" in reasons
        if remaining[ii] <= 0 and not has_ref:
            continue  # already settled; an amount-only coincidence is not evidence
        results[ii].pairings.append(Pairing(payments[pi], score, reasons))
        remaining[ii] -= payments[pi].amount_cents
        used.add(pi)

    for res in results:
        paid = res.paid_cents
        if not res.pairings:
            res.status = "unmatched"
        elif paid == res.invoice.amount_cents:
            res.status = "matched"
        elif paid < res.invoice.amount_cents:
            res.status = "partial"
        else:
            res.status = "overpaid"
        res.pairings.sort(key=lambda p: p.payment.ts)
    leftovers = [p for i, p in enumerate(payments) if i not in used]
    return ReconcileReport(results, leftovers)


def write_report_csv(report: ReconcileReport, path: Path) -> None:
    with path.open("w", newline="", encoding="utf-8") as handle:
        w = csv.writer(handle)
        w.writerow(
            [
                "row_type", "ref", "customer", "invoice_amount", "due_date", "status",
                "paid", "balance", "confidence", "payment_codes", "payment_dates", "notes",
            ]
        )  # fmt: skip
        for r in report.results:
            w.writerow(
                [
                    "invoice", r.invoice.ref, r.invoice.customer, plain(r.invoice.amount_cents),
                    r.invoice.due.isoformat() if r.invoice.due else "", r.status,
                    plain(r.paid_cents), plain(r.balance_cents),
                    f"{r.confidence:.2f}" if r.pairings else "",
                    ";".join(p.payment.code for p in r.pairings),
                    ";".join(f"{p.payment.ts:%Y-%m-%d}" for p in r.pairings),
                    " | ".join(", ".join(p.reasons) for p in r.pairings),
                ]
            )  # fmt: skip
        for t in report.unmatched_payments:
            w.writerow(
                [
                    "unmatched_payment", t.reference or "", t.name or t.phone or "", "", "",
                    "unmatched", plain(t.amount_cents), "", "", t.code, f"{t.ts:%Y-%m-%d}", "",
                ]
            )  # fmt: skip
