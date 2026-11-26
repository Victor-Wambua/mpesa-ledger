"""Exports: CSV, and plain-text accounting journals (hledger and beancount)."""

from __future__ import annotations

import csv
import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from .integrity import IntegrityReport, analyse
from .models import INCOME_KINDS, SPEND_KINDS, UNCATEGORISED, Kind, Transaction
from .money import plain

CURRENCY = "KES"
_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def safe_cell(value: str) -> str:
    """Neutralise spreadsheet formula injection in text cells (payee names are untrusted)."""
    return "'" + value if value.startswith(_FORMULA_PREFIXES) else value


def direction_of(t: Transaction) -> str:
    if t.kind in SPEND_KINDS or t.kind == Kind.FULIZA_REPAY:
        return "out"
    if t.kind in INCOME_KINDS or t.kind in {Kind.REVERSAL, Kind.FULIZA_DRAW}:
        return "in"
    return "info"


CSV_COLUMNS = [
    "date", "time", "code", "kind", "direction", "counterparty", "phone", "paybill", "reference",
    "amount", "cost", "balance", "wallet", "category", "splits", "tags", "note", "source",
]  # fmt: skip


def write_csv(transactions: list[Transaction], path: Path) -> int:
    ordered = sorted(transactions, key=lambda t: (t.ts, t.code))
    with path.open("w", newline="", encoding="utf-8") as handle:
        w = csv.writer(handle)
        w.writerow(CSV_COLUMNS)
        for t in ordered:
            splits = ";".join(f"{s.category}={plain(s.amount_cents)}" for s in t.splits)
            w.writerow(
                [
                    f"{t.ts:%Y-%m-%d}", f"{t.ts:%H:%M}", t.code, t.kind.value, direction_of(t),
                    safe_cell(t.counterparty if t.kind != Kind.BALANCE else ""),
                    t.phone or "", t.paybill or "", safe_cell(t.reference or ""),
                    plain(t.amount_cents), plain(t.cost_cents) if t.cost_known else "",
                    plain(t.balance_cents) if t.balance_cents is not None else "",
                    t.account, safe_cell(t.category or UNCATEGORISED), safe_cell(splits),
                    ",".join(t.tags), safe_cell(t.note or ""), t.source,
                ]
            )  # fmt: skip
    return len(ordered)


# --- journals ----------------------------------------------------------------------------


def account_name(prefix: str, category: str) -> str:
    """'Expenses' + 'Food:Eating out' -> 'Expenses:Food:Eating-out' (valid in both formats)."""
    parts = [p for p in category.split(":") if p.strip()]
    if parts and parts[0].lower() == prefix.lower():
        parts = parts[1:]
    cleaned: list[str] = []
    for part in parts or [UNCATEGORISED]:
        s = re.sub(r"[^A-Za-z0-9]+", "-", part).strip("-") or "Other"
        cleaned.append(s[0].upper() + s[1:])
    return ":".join([prefix, *cleaned])


def wallet_account(t: Transaction) -> str:
    return "Assets:MPesa:Utility" if t.account == "utility" else "Assets:MPesa"


@dataclass(slots=True)
class Entry:
    day: date
    payee: str
    narration: str
    postings: list[tuple[str, int]]
    code: str | None = None
    tags: tuple[str, ...] = ()
    category: str | None = None
    kind: str | None = None


@dataclass(slots=True)
class JournalPlan:
    entries: list[Entry] = field(default_factory=list)


def _fee(t: Transaction, report: IntegrityReport) -> int:
    return t.cost_cents if t.cost_known else report.inferred_costs.get(t.code, 0)


def _entry_for(
    t: Transaction, report: IntegrityReport, by_code: dict[str, Transaction]
) -> Entry | None:
    wallet = wallet_account(t)
    fee = _fee(t, report)
    amt = t.amount_cents
    postings: list[tuple[str, int]] = []
    payee = t.counterparty
    narration = t.note or t.kind.value.replace("_", " ")

    if t.kind in {Kind.SENT, Kind.PAYBILL, Kind.TILL, Kind.AIRTIME}:
        for category, cents in t.category_amounts():
            postings.append((account_name("Expenses", category), cents))
        postings.append(("Expenses:Fees:MPesa", fee))
        postings.append((wallet, -(amt + fee)))
        if t.kind == Kind.AIRTIME:
            payee = "Airtime"
    elif t.kind == Kind.WITHDRAWAL:
        postings = [("Assets:Cash", amt), ("Expenses:Fees:MPesa", fee), (wallet, -(amt + fee))]
    elif t.kind == Kind.DEPOSIT:
        postings = [(wallet, amt - fee), ("Expenses:Fees:MPesa", fee), ("Assets:Cash", -amt)]
    elif t.kind in {Kind.RECEIVED, Kind.BUSINESS_RECEIVED}:
        postings = [(wallet, amt - fee), ("Expenses:Fees:MPesa", fee)]
        for category, cents in t.category_amounts():
            postings.append((account_name("Income", category), -cents))
    elif t.kind == Kind.REVERSAL:
        original = by_code.get(t.related_code or "")
        category = (original.category if original else None) or UNCATEGORISED
        postings = [(wallet, amt - fee), ("Expenses:Fees:MPesa", fee)]
        postings.append((account_name("Expenses", category), -amt))
        narration = f"reversal of {t.related_code}" if t.related_code else "reversal"
        payee = "Reversal"
    elif t.kind == Kind.FULIZA_DRAW:
        postings = [
            (wallet, amt),
            ("Expenses:Fees:Fuliza", fee),
            ("Liabilities:Fuliza", -(amt + fee)),
        ]
        payee = "Fuliza"
    elif t.kind == Kind.FULIZA_REPAY:
        postings = [("Liabilities:Fuliza", amt), (wallet, -amt)]
        payee = "Fuliza"
    else:  # balance statement: only an enquiry charge, if any, moves money
        if fee == 0:
            return None
        postings = [("Expenses:Fees:MPesa", fee), (wallet, -fee)]
        payee = "M-PESA"
        narration = "balance enquiry charge"

    return Entry(
        day=t.ts.date(),
        payee=payee,
        narration=narration,
        postings=[(a, c) for a, c in postings if c != 0],
        code=t.code,
        tags=t.tags,
        category=t.category,
        kind=t.kind.value,
    )


def plan_journal(
    transactions: list[Transaction], report: IntegrityReport | None = None
) -> JournalPlan:
    """Turn transactions into balanced entries.

    The first balance seen on each account becomes an opening-balance entry, and every
    integrity gap becomes an explicit "unaccounted" entry, so each account's running total
    equals the balance printed in the receipts - the journal never hides a missing message.
    """
    report = report or analyse(transactions)
    by_code = {t.code: t for t in transactions}
    gap_before: dict[str, int] = {g.after_code: g.residual_cents for g in report.gaps}
    plan = JournalPlan()

    by_account: dict[str, list[Transaction]] = {}
    for t in report.ordered:
        by_account.setdefault(t.account, []).append(t)
    for chain in by_account.values():
        opening = None
        running = 0
        for t in chain:
            running += t.wallet_delta(_fee(t, report))
            if t.balance_cents is not None:
                opening = t.balance_cents - running
                break
        if opening:
            plan.entries.append(
                Entry(
                    day=chain[0].ts.date(),
                    payee="Opening balance",
                    narration="balance before the first message in this data",
                    postings=[
                        (wallet_account(chain[0]), opening),
                        ("Equity:Opening-Balances", -opening),
                    ],
                    kind="opening",
                )
            )

    for t in report.ordered:
        residual = gap_before.get(t.code)
        if residual:
            plan.entries.append(
                Entry(
                    day=t.ts.date(),
                    payee="Unaccounted",
                    narration="net effect of messages missing from the data (see integrity check)",
                    postings=[(wallet_account(t), residual), ("Equity:Unaccounted", -residual)],
                    kind="gap",
                )
            )
        entry = _entry_for(t, report, by_code)
        if entry:
            plan.entries.append(entry)
    plan.entries.sort(key=lambda e: (e.day, e.kind != "opening"))  # stable
    return plan


def _clean_text(text: str) -> str:
    return " ".join(text.replace('"', "'").split())


def _tag(tag: str) -> str:
    return re.sub(r"[^A-Za-z0-9_./-]+", "-", tag).strip("-")


def render_journal(plan: JournalPlan, fmt: str) -> str:
    if fmt not in {"hledger", "beancount"}:
        raise ValueError(f"unknown journal format: {fmt}")
    lines: list[str] = []
    if fmt == "beancount":
        lines += [f'option "operating_currency" "{CURRENCY}"', ""]
        first: dict[str, date] = {}
        for e in plan.entries:
            for account, _ in e.postings:
                first.setdefault(account, e.day)
        for account, day in sorted(first.items(), key=lambda kv: (kv[1], kv[0])):
            lines.append(f"{day.isoformat()} open {account}")
        lines.append("")
    else:
        lines += ["; generated by mpesa-ledger", ""]

    width = max((len(a) for e in plan.entries for a, _ in e.postings), default=20) + 2
    for e in plan.entries:
        tags = [_tag(t) for t in e.tags if _tag(t)]
        if fmt == "beancount":
            tag_text = "".join(f" #{t}" for t in tags)
            lines.append(
                f'{e.day.isoformat()} * "{_clean_text(e.payee)}" "{_clean_text(e.narration)}"{tag_text}'
            )
            if e.code:
                lines.append(f'  code: "{e.code}"')
            for account, cents in e.postings:
                lines.append(f"  {account:<{width}}{plain(cents):>12} {CURRENCY}")
        else:
            code = f"({e.code}) " if e.code else ""
            meta = [f"kind:{e.kind}"] if e.kind else []
            if e.category:
                meta.append(f"category:{_clean_text(e.category)}")
            meta += [f"{t}:" for t in tags]
            comment = f"  ; {', '.join(meta)}" if meta else ""
            lines.append(
                f"{e.day.isoformat()} * {code}{_clean_text(e.payee)} | {_clean_text(e.narration)}{comment}"
            )
            for account, cents in e.postings:
                lines.append(f"    {account:<{width}}{plain(cents):>12} {CURRENCY}")
        lines.append("")
    return "\n".join(lines)


def build_journal(
    transactions: list[Transaction], fmt: str, report: IntegrityReport | None = None
) -> str:
    return render_journal(plan_journal(transactions, report), fmt)


# --- our own journal checker ---------------------------------------------------------------

_HLEDGER_HEAD = re.compile(r"^(\d{4}-\d{2}-\d{2})\s+[*!]?\s*(.*)$")
_BEAN_HEAD = re.compile(r'^(\d{4}-\d{2}-\d{2})\s+[*!]\s+"')
_BEAN_OPEN = re.compile(r"^(\d{4}-\d{2}-\d{2})\s+open\s+(\S+)\s*$")
_POSTING = re.compile(r"^\s+([A-Z][A-Za-z0-9:-]*)\s+(-?\d+(?:\.\d{1,2})?)\s+([A-Z]{3})\s*$")
_ACCOUNT_OK = re.compile(r"^(Assets|Liabilities|Equity|Income|Expenses)(:[A-Z0-9][A-Za-z0-9-]*)+$")


@dataclass(slots=True)
class JournalCheck:
    errors: list[str] = field(default_factory=list)
    entries: int = 0
    balances: dict[str, int] = field(default_factory=dict)  # account -> cents

    @property
    def ok(self) -> bool:
        return not self.errors


def check_journal(text: str, fmt: str) -> JournalCheck:
    """Validate a journal produced by this package: balanced entries and sane syntax.

    This is a checker for the subset of syntax mpesa-ledger emits, not a general parser.
    It runs everywhere with no extra tools. If hledger or bean-check happen to be installed
    you can run them on the same file as a second opinion.
    """
    result = JournalCheck()
    opened: dict[str, date] = {}
    current: list[tuple[str, int]] = []
    head_line = 0
    head_day: date | None = None

    def close_entry() -> None:
        nonlocal current
        if head_day is None:
            return
        result.entries += 1
        if len(current) < 2:
            result.errors.append(f"line {head_line}: entry has fewer than two postings")
        if sum(c for _, c in current) != 0:
            result.errors.append(
                f"line {head_line}: entry does not balance (off by {sum(c for _, c in current)} cents)"
            )
        for account, cents in current:
            result.balances[account] = result.balances.get(account, 0) + cents
            if fmt == "beancount" and (account not in opened or opened[account] > head_day):
                result.errors.append(f"line {head_line}: account {account} used before 'open'")
        current = []

    for number, line in enumerate(text.splitlines(), start=1):
        if not line.strip() or line.lstrip().startswith(";") or line.startswith("option "):
            continue
        if fmt == "beancount":
            op = _BEAN_OPEN.match(line)
            if op:
                try:
                    opened.setdefault(op[2], date.fromisoformat(op[1]))
                except ValueError:
                    result.errors.append(f"line {number}: bad date")
                if not _ACCOUNT_OK.match(op[2]):
                    result.errors.append(f"line {number}: bad account name {op[2]}")
                continue
            head = _BEAN_HEAD.match(line)
        else:
            head = _HLEDGER_HEAD.match(line) if not line[0].isspace() else None
        if head:
            close_entry()
            head_line = number
            try:
                head_day = date.fromisoformat(head[1])
            except ValueError:
                head_day = None
                result.errors.append(f"line {number}: invalid date {head[1]}")
            continue
        posting = _POSTING.match(line)
        if posting:
            if not _ACCOUNT_OK.match(posting[1]):
                result.errors.append(f"line {number}: bad account name {posting[1]}")
            if posting[3] != CURRENCY:
                result.errors.append(f"line {number}: unexpected commodity {posting[3]}")
            whole, _, frac = posting[2].lstrip("-").partition(".")
            cents = int(whole) * 100 + int((frac + "00")[:2])
            current.append((posting[1], -cents if posting[2].startswith("-") else cents))
            continue
        if line[0].isspace() and fmt == "beancount" and re.match(r"^\s+\w+:\s", line):
            continue  # metadata line
        result.errors.append(f"line {number}: cannot read: {line.strip()[:60]}")
    close_entry()
    return result
