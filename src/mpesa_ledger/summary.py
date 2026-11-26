"""Month summary: the numbers behind the report, as plain data (no HTML here)."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

from .anomalies import Flag, Thresholds, detect_anomalies
from .budgets import Budget, BudgetLine, budget_status
from .fees import FeesInsight, Tariff, analyse_fees
from .integrity import Gap, IntegrityReport, analyse
from .models import INCOME_KINDS, SPEND_KINDS, Kind, Transaction, Unparsed
from .recurring import Recurring, detect_recurring


@dataclass(frozen=True, slots=True)
class Payee:
    label: str
    count: int
    total_cents: int


@dataclass(slots=True)
class MonthSummary:
    month: str
    transaction_count: int = 0
    money_in_cents: int = 0
    money_out_cents: int = 0  # net of reversals
    fees_cents: int = 0
    fuliza_drawn_cents: int = 0
    fuliza_repaid_cents: int = 0
    categories: list[tuple[str, int]] = field(default_factory=list)  # spend by category
    daily_out: list[tuple[date, int]] = field(default_factory=list)
    top_payees: list[Payee] = field(default_factory=list)
    budget_lines: list[BudgetLine] = field(default_factory=list)
    flags: list[Flag] = field(default_factory=list)
    recurring: list[Recurring] = field(default_factory=list)
    fees: FeesInsight = field(default_factory=FeesInsight)
    gaps: list[Gap] = field(default_factory=list)
    unparsed: list[Unparsed] = field(default_factory=list)
    integrity: IntegrityReport = field(default_factory=IntegrityReport)
    first_day: date | None = None
    last_day: date | None = None
    opening_balance_cents: int | None = None
    closing_balance_cents: int | None = None

    @property
    def net_cents(self) -> int:
        return self.money_in_cents - self.money_out_cents - self.fees_cents


def month_of(t: Transaction) -> str:
    return f"{t.ts:%Y-%m}"


def available_months(transactions: list[Transaction]) -> list[str]:
    return sorted({month_of(t) for t in transactions})


def spend_by_category(
    transactions: list[Transaction], related: dict[str, Transaction]
) -> dict[str, int]:
    """Spend per category for the given transactions. Reversals refund the original's category."""
    totals: dict[str, int] = defaultdict(int)
    for t in transactions:
        if t.kind in SPEND_KINDS:
            for category, cents in t.category_amounts():
                totals[category] += cents
        elif t.kind == Kind.REVERSAL:
            original = related.get(t.related_code or "")
            category = (original.category if original else None) or "Reversals"
            totals[category] -= t.amount_cents
    return {k: v for k, v in totals.items() if v != 0}


def summarise_month(
    all_transactions: list[Transaction],
    month: str,
    *,
    unparsed: list[Unparsed] | None = None,
    budget: Budget | None = None,
    tariff: Tariff | None = None,
    thresholds: Thresholds | None = None,
) -> MonthSummary:
    integrity = analyse(all_transactions)
    by_code = {t.code: t for t in all_transactions}
    in_month = [t for t in integrity.ordered if month_of(t) == month]
    s = MonthSummary(month=month, transaction_count=len(in_month), integrity=integrity)

    for t in in_month:
        cost = t.cost_cents if t.cost_known else integrity.inferred_costs.get(t.code, 0)
        s.fees_cents += cost
        if t.kind in INCOME_KINDS:
            s.money_in_cents += t.amount_cents
        elif t.kind in SPEND_KINDS:
            s.money_out_cents += t.amount_cents
        elif t.kind == Kind.REVERSAL:
            s.money_out_cents -= t.amount_cents
        elif t.kind == Kind.FULIZA_DRAW:
            s.fuliza_drawn_cents += t.amount_cents
        elif t.kind == Kind.FULIZA_REPAY:
            s.fuliza_repaid_cents += t.amount_cents

    by_cat = spend_by_category(in_month, by_code)
    s.categories = sorted((kv for kv in by_cat.items() if kv[1] > 0), key=lambda kv: -kv[1])

    y, m = (int(x) for x in month.split("-"))
    first = date(y, m, 1)
    last = (date(y + (m == 12), m % 12 + 1, 1)) - timedelta(days=1)
    s.first_day, s.last_day = first, last
    per_day: dict[date, int] = defaultdict(int)
    for t in in_month:
        if t.kind in SPEND_KINDS:
            per_day[t.ts.date()] += t.amount_cents
        elif t.kind == Kind.REVERSAL:
            per_day[t.ts.date()] -= t.amount_cents
    s.daily_out = [
        (first + timedelta(days=i), max(per_day.get(first + timedelta(days=i), 0), 0))
        for i in range((last - first).days + 1)
    ]

    payees: dict[str, list[Transaction]] = defaultdict(list)
    for t in in_month:
        if t.kind in SPEND_KINDS and t.kind != Kind.WITHDRAWAL:
            payees[t.payee_key or t.counterparty.upper()].append(t)
    s.top_payees = sorted(
        (Payee(v[0].counterparty, len(v), sum(x.amount_cents for x in v)) for v in payees.values()),
        key=lambda p: -p.total_cents,
    )[:6]

    if budget is not None:
        s.budget_lines = budget_status(budget, month, dict(s.categories))

    s.recurring = detect_recurring(integrity.ordered)
    recurring_labels = frozenset(r.label for r in s.recurring if r.direction == "out")
    s.flags = [
        f
        for f in detect_anomalies(integrity.ordered, thresholds, recurring_labels)
        if f.ts.strftime("%Y-%m") == month
    ]
    s.fees = analyse_fees(list(in_month), inferred=integrity.inferred_costs, tariff=tariff)
    month_fees_all = analyse_fees(integrity.ordered, integrity.inferred_costs)
    s.fees.by_month = month_fees_all.by_month
    s.gaps = [g for g in integrity.gaps if f"{g.end:%Y-%m}" == month]
    s.unparsed = list(unparsed or [])

    balances = [
        t.balance_cents for t in in_month if t.account == "mpesa" and t.balance_cents is not None
    ]
    if balances:
        s.closing_balance_cents = balances[-1]
    prior = [
        t.balance_cents
        for t in integrity.ordered
        if t.account == "mpesa" and month_of(t) < month and t.balance_cents is not None
    ]
    if prior:
        s.opening_balance_cents = prior[-1]
    return s


def default_summary_month(transactions: list[Transaction]) -> str | None:
    months = available_months(transactions)
    return months[-1] if months else None


def ledger_paths(home: Path) -> dict[str, Path]:
    return {
        "db": home / "ledger.db",
        "rules": home / "rules.yaml",
        "budgets": home / "budgets.yaml",
        "tariffs": home / "tariffs.yaml",
    }
