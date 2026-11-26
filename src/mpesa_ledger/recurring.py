"""Detect recurring payments (rent, subscriptions, chama contributions) from timing."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from itertools import pairwise
from statistics import mean, median, pstdev

from .models import PAYEE_KINDS, Kind, Transaction

_PERIODS = (("weekly", 7, 2), ("fortnightly", 14, 3), ("monthly", 30, 5), ("quarterly", 91, 10))


@dataclass(frozen=True, slots=True)
class Recurring:
    label: str
    direction: str  # "in" | "out"
    period: str
    count: int
    typical_cents: int
    amount_stable: bool
    last: date
    next_expected: date
    confidence: float


def _classify(median_days: float) -> tuple[str, int] | None:
    for name, centre, tolerance in _PERIODS:
        if abs(median_days - centre) <= tolerance:
            return name, tolerance
    return None


def detect_recurring(transactions: list[Transaction], min_occurrences: int = 3) -> list[Recurring]:
    groups: dict[tuple[str, str], list[Transaction]] = defaultdict(list)
    for t in transactions:
        if t.kind in PAYEE_KINDS and t.kind != Kind.AIRTIME and t.payee_key:
            direction = "in" if t.kind in (Kind.RECEIVED, Kind.BUSINESS_RECEIVED) else "out"
            groups[(direction, t.payee_key)].append(t)

    found: list[Recurring] = []
    for (direction, _key), items in groups.items():
        by_day: dict[date, list[Transaction]] = defaultdict(list)
        for t in items:
            by_day[t.ts.date()].append(t)
        days = sorted(by_day)
        if len(days) < min_occurrences:
            continue
        gaps = [(b - a).days for a, b in pairwise(days)]
        period = _classify(median(gaps))
        if period is None:
            continue
        name, tolerance = period
        centre = median(gaps)
        regular = sum(1 for g in gaps if abs(g - centre) <= tolerance) / len(gaps)
        if regular < 0.75:
            continue
        amounts = [sum(t.amount_cents for t in by_day[d]) for d in days]
        avg = mean(amounts)
        stable = avg > 0 and pstdev(amounts) / avg <= 0.10
        confidence = round(regular * (1.0 if stable else 0.8), 2)
        last = days[-1]
        found.append(
            Recurring(
                label=items[0].counterparty,
                direction=direction,
                period=name,
                count=len(days),
                typical_cents=int(median(amounts)),
                amount_stable=stable,
                last=last,
                next_expected=last + timedelta(days=round(centre)),
                confidence=confidence,
            )
        )
    found.sort(key=lambda r: (-r.confidence, -r.typical_cents))
    return found
