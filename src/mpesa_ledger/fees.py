"""Transaction-cost insight.

Totals come straight from the receipts. The "could have saved" estimate is different: it
needs a charge table, and this package ships none it can verify. The estimate is computed
only from a tariffs file the user supplies (see data/tariffs.example.yaml) and is labelled
with the assumption it rests on.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from .models import Kind, Transaction
from .money import to_cents


class TariffError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class Tariff:
    """Bands for sending to a person: (upper bound cents, cost cents), ascending."""

    bands: tuple[tuple[int, int], ...]

    def cost_for(self, amount_cents: int) -> int | None:
        """Cost of one send of this size, or None if it is above the table's top band."""
        for upper, cost in self.bands:
            if amount_cents <= upper:
                return cost
        return None


def parse_tariff(data: Any) -> Tariff:
    bands_raw = data.get("send_to_person") if isinstance(data, dict) else None
    if not isinstance(bands_raw, list) or not bands_raw:
        raise TariffError("tariffs file needs a non-empty 'send_to_person:' list")
    bands: list[tuple[int, int]] = []
    for band in bands_raw:
        if not isinstance(band, dict) or set(band) != {"up_to", "cost"}:
            raise TariffError("each band must look like {up_to: 500, cost: 6}")
        try:
            bands.append((to_cents(band["up_to"]), to_cents(band["cost"])))
        except ValueError as exc:
            raise TariffError(str(exc)) from exc
    if [b[0] for b in bands] != sorted({b[0] for b in bands}):
        raise TariffError("bands must be in ascending, unique 'up_to' order")
    return Tariff(tuple(bands))


def load_tariff(path: Path) -> Tariff | None:
    if not path.is_file():
        return None
    try:
        return parse_tariff(yaml.safe_load(path.read_text(encoding="utf-8")))
    except yaml.YAMLError as exc:
        raise TariffError(f"tariffs file is not valid YAML: {exc}") from exc


BATCH_ASSUMPTION = (
    "Assumes sends to the same person on the same day could have been combined into one send, "
    "priced with the bands in your tariffs file. Real savings depend on whether combining was "
    "practical (the recipient may have needed the money in separate amounts)."
)


@dataclass(frozen=True, slots=True)
class BatchGroup:
    day: str
    label: str
    sends: int
    total_cents: int
    paid_cents: int
    combined_cents: int

    @property
    def saving_cents(self) -> int:
        return self.paid_cents - self.combined_cents


@dataclass(slots=True)
class FeesInsight:
    by_month: dict[str, int] = field(default_factory=dict)
    total_cents: int = 0
    by_kind: dict[str, int] = field(default_factory=dict)
    sent_total_cents: int = 0
    inferred_count: int = 0
    batching: list[BatchGroup] = field(default_factory=list)
    batching_available: bool = False
    saving_cents: int = 0

    @property
    def percent_of_sent(self) -> float:
        return 100 * self.total_cents / self.sent_total_cents if self.sent_total_cents else 0.0


def analyse_fees(
    transactions: list[Transaction],
    inferred: dict[str, int] | None = None,
    tariff: Tariff | None = None,
) -> FeesInsight:
    inferred = inferred or {}
    out = FeesInsight(batching_available=tariff is not None)
    by_month: dict[str, int] = defaultdict(int)
    by_kind: dict[str, int] = defaultdict(int)
    for t in transactions:
        cost = t.cost_cents if t.cost_known else inferred.get(t.code, 0)
        if not t.cost_known and t.code in inferred:
            out.inferred_count += 1
        if cost <= 0:
            continue
        by_month[f"{t.ts:%Y-%m}"] += cost
        by_kind[t.kind.value] += cost
        out.total_cents += cost
        if t.kind in (Kind.SENT, Kind.PAYBILL, Kind.TILL, Kind.WITHDRAWAL, Kind.AIRTIME):
            out.sent_total_cents += t.amount_cents
    out.by_month = dict(sorted(by_month.items()))
    out.by_kind = dict(sorted(by_kind.items(), key=lambda kv: -kv[1]))

    if tariff is not None:
        groups: dict[tuple[str, str], list[Transaction]] = defaultdict(list)
        for t in transactions:
            if t.kind == Kind.SENT and t.payee_key:
                groups[(f"{t.ts:%Y-%m-%d}", t.payee_key)].append(t)
        for (day, _key), items in sorted(groups.items()):
            if len(items) < 2:
                continue
            paid = sum(t.cost_cents if t.cost_known else inferred.get(t.code, 0) for t in items)
            total = sum(t.amount_cents for t in items)
            combined = tariff.cost_for(total)
            if combined is None or paid - combined <= 0:
                continue
            out.batching.append(
                BatchGroup(day, items[0].counterparty, len(items), total, paid, combined)
            )
        out.saving_cents = sum(g.saving_cents for g in out.batching)
    return out
