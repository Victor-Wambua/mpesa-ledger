"""Glue: read messages from a source, parse, deduplicate and store them."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from .models import Transaction, Unparsed
from .parser import parse_message
from .sources import read_messages
from .store import Store


@dataclass(slots=True)
class ImportReport:
    messages: int = 0
    parsed: int = 0
    new: int = 0
    duplicates: int = 0
    conflicts: int = 0
    unparsed: int = 0
    unparsed_new: int = 0
    reasons: Counter[str] = field(default_factory=Counter)

    def merge(self, other: ImportReport) -> None:
        self.messages += other.messages
        self.parsed += other.parsed
        self.new += other.new
        self.duplicates += other.duplicates
        self.conflicts += other.conflicts
        self.unparsed += other.unparsed
        self.unparsed_new += other.unparsed_new
        self.reasons.update(other.reasons)


def import_file(store: Store, path: Path, fmt: str = "auto", sender: str = "MPESA") -> ImportReport:
    report = ImportReport()
    good: list[Transaction] = []
    bad: list[Unparsed] = []
    for raw in read_messages(path, fmt, sender):
        report.messages += 1
        result = parse_message(raw.body, received_at=raw.received_at, source=raw.source)
        if isinstance(result, Unparsed):
            bad.append(result)
        else:
            good.append(result)
    report.parsed = len(good)
    added, rejected = store.add_transactions(good)
    report.new, report.duplicates, report.conflicts = added.new, added.duplicates, added.conflicts
    bad.extend(rejected)
    report.unparsed = len(bad)
    report.unparsed_new = store.add_unparsed(bad)
    report.reasons.update(u.reason.split(":")[0] for u in bad)
    return report
