"""Core data types shared across the package."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum


class Kind(StrEnum):
    RECEIVED = "received"
    BUSINESS_RECEIVED = "business_received"
    SENT = "sent"
    PAYBILL = "paybill"
    TILL = "till"
    WITHDRAWAL = "withdrawal"
    DEPOSIT = "deposit"
    AIRTIME = "airtime"
    REVERSAL = "reversal"
    BALANCE = "balance"
    FULIZA_DRAW = "fuliza_draw"
    FULIZA_REPAY = "fuliza_repay"


SPEND_KINDS = frozenset({Kind.SENT, Kind.PAYBILL, Kind.TILL, Kind.WITHDRAWAL, Kind.AIRTIME})
INCOME_KINDS = frozenset({Kind.RECEIVED, Kind.BUSINESS_RECEIVED, Kind.DEPOSIT})
FULIZA_KINDS = frozenset({Kind.FULIZA_DRAW, Kind.FULIZA_REPAY})
# Kinds that name a payee worth tracking (recurring, anomalies, suggestions).
PAYEE_KINDS = frozenset(
    {Kind.SENT, Kind.PAYBILL, Kind.TILL, Kind.RECEIVED, Kind.BUSINESS_RECEIVED, Kind.AIRTIME}
)

UNCATEGORISED = "Uncategorised"

_WS = re.compile(r"\s+")


def normalise_phone(phone: str) -> str:
    """'0700 000 001' / '+254700000001' -> '254700000001'. Masked digits ('*') are kept."""
    digits = re.sub(r"[^\d*]", "", phone)
    if digits.startswith("0") and len(digits) == 10:
        return "254" + digits[1:]
    return digits


@dataclass(frozen=True, slots=True)
class Split:
    category: str
    amount_cents: int
    note: str | None = None


@dataclass(frozen=True, slots=True)
class Transaction:
    code: str
    kind: Kind
    ts: datetime  # naive local (East Africa) wall-clock time, as printed in the SMS
    amount_cents: int
    cost_cents: int = 0
    cost_known: bool = True
    balance_cents: int | None = None
    account: str = "mpesa"  # "mpesa" or "utility" (business-side receipts)
    name: str | None = None
    phone: str | None = None
    paybill: str | None = None
    reference: str | None = None
    agent: str | None = None
    related_code: str | None = None
    raw: str = ""
    source: str = ""
    category: str | None = None
    category_source: str | None = None  # "rule" | "manual"
    tags: tuple[str, ...] = ()
    note: str | None = None
    splits: tuple[Split, ...] = field(default=())

    def wallet_delta(self, cost_cents: int | None = None) -> int:
        """Effect of this message on the account balance, in cents.

        Fuliza draws add to the wallet; their access fee is charged to the Fuliza
        balance, not the wallet, so the fee is not deducted here.
        """
        cost = self.cost_cents if cost_cents is None else cost_cents
        if self.kind in SPEND_KINDS or self.kind == Kind.FULIZA_REPAY:
            return -(self.amount_cents + cost)
        if self.kind in INCOME_KINDS or self.kind == Kind.REVERSAL:
            return self.amount_cents - cost
        if self.kind == Kind.FULIZA_DRAW:
            return self.amount_cents
        return -cost  # balance statements: only a possible enquiry charge

    @property
    def counterparty(self) -> str:
        return self.name or self.phone or self.reference or "Unknown"

    @property
    def payee_key(self) -> str:
        """Stable identity for 'the same payee' across messages."""
        if self.kind == Kind.PAYBILL:
            return _norm(f"{self.paybill or self.name or ''}|{self.reference or ''}")
        if self.phone and "*" not in self.phone:
            return normalise_phone(self.phone)
        return _norm(self.name or self.phone or "")

    @property
    def haystack(self) -> str:
        """Text the categoriser matches against."""
        parts = [self.name, self.reference, self.paybill, self.phone, self.agent]
        return " ".join(p for p in parts if p)

    def category_amounts(self) -> list[tuple[str, int]]:
        """(category, cents) pairs; splits if present, else the whole amount."""
        if self.splits:
            return [(s.category, s.amount_cents) for s in self.splits]
        return [(self.category or UNCATEGORISED, self.amount_cents)]


@dataclass(frozen=True, slots=True)
class Unparsed:
    raw: str
    reason: str
    source: str = ""
    received_at: datetime | None = None


def _norm(text: str) -> str:
    return _WS.sub(" ", text).strip().upper()
