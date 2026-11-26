"""Flags worth a second look: duplicate payments, unusually large ones, new payee + large."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from statistics import median

from .models import PAYEE_KINDS, SPEND_KINDS, Kind, Transaction
from .money import kes


@dataclass(frozen=True, slots=True)
class Thresholds:
    duplicate_minutes: int = 10
    large_multiple: int = 5  # larger than this many times the median spend
    large_floor_cents: int = 500_000  # ...and at least KES 5,000
    new_payee_floor_cents: int = 300_000  # new payee flagged from KES 3,000
    new_payee_history_days: int = 14  # a payee is "new" only after this much history


@dataclass(frozen=True, slots=True)
class Flag:
    code: str
    ts: datetime
    kinds: tuple[str, ...]  # "duplicate" | "large" | "new_payee"
    amount_cents: int
    label: str
    reason: str


def detect_anomalies(
    transactions: list[Transaction],
    thresholds: Thresholds | None = None,
    recurring_labels: frozenset[str] = frozenset(),
) -> list[Flag]:
    th = thresholds or Thresholds()
    txns = sorted(transactions, key=lambda t: (t.ts, t.code))
    spend = [t for t in txns if t.kind in SPEND_KINDS and t.kind != Kind.WITHDRAWAL]
    if not spend:
        return []
    typical = median(t.amount_cents for t in spend)
    large_limit = max(th.large_multiple * typical, th.large_floor_cents)
    new_limit = max(2 * typical, th.new_payee_floor_cents)
    start = txns[0].ts

    reasons: dict[str, list[tuple[str, str]]] = {}

    # duplicates: same payee, same amount, close together, different receipt codes
    window = timedelta(minutes=th.duplicate_minutes)
    last_seen: dict[tuple[str, int], Transaction] = {}
    for t in spend:
        if not t.payee_key:
            continue
        key = (t.payee_key, t.amount_cents)
        earlier = last_seen.get(key)
        if earlier and t.ts - earlier.ts <= window and earlier.code != t.code:
            mins = int((t.ts - earlier.ts).total_seconds() // 60)
            reasons.setdefault(t.code, []).append(
                (
                    "duplicate",
                    f"same payee and amount as {earlier.code} {mins} min earlier",
                )
            )
        last_seen[key] = t

    # large + new payee
    first_seen: dict[str, Transaction] = {}
    for t in txns:
        if t.kind in PAYEE_KINDS and t.payee_key and t.payee_key not in first_seen:
            first_seen[t.payee_key] = t
    for t in spend:
        if t.amount_cents >= large_limit and t.counterparty not in recurring_labels:
            reasons.setdefault(t.code, []).append(
                ("large", f"{kes(t.amount_cents)} is well above your typical {kes(int(typical))}")
            )
        first = first_seen.get(t.payee_key)
        if (
            first is not None
            and first.code == t.code
            and t.ts - start >= timedelta(days=th.new_payee_history_days)
            and t.amount_cents >= new_limit
        ):
            reasons.setdefault(t.code, []).append(
                ("new_payee", "first payment to this payee, and a large one")
            )

    by_code = {t.code: t for t in spend}
    flags = [
        Flag(
            code=code,
            ts=by_code[code].ts,
            kinds=tuple(k for k, _ in items),
            amount_cents=by_code[code].amount_cents,
            label=by_code[code].counterparty,
            reason="; ".join(r for _, r in items),
        )
        for code, items in reasons.items()
    ]
    flags.sort(key=lambda f: (f.ts, f.code))
    return flags
