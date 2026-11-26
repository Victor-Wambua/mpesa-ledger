"""Balance-continuity check: finds missing messages from the balances themselves.

Every receipt states the balance *after* it. So for consecutive messages on one account:

    previous balance + this message's effect on the wallet == this message's balance

When that does not hold, something happened that we have no message for. We cannot know
how many messages are missing (only that the balance moved by a given net amount), so we
report the window and the net unexplained amount, and never invent the missing entries.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from itertools import permutations

from .models import SPEND_KINDS, Transaction
from .money import kes

# Messages stamped with the same minute have an ambiguous order (a payment and its Fuliza
# top-up often arrive together). We try the orderings that make the balances chain.
_MAX_PERMUTED_GROUP = 6
DEFAULT_MAX_INFERRED_COST_CENTS = 50_000  # sanity cap on a cost inferred from balances, KES 500


@dataclass(frozen=True, slots=True)
class Gap:
    account: str
    start: datetime  # last message we have before the gap
    end: datetime  # first message after the gap
    residual_cents: int  # > 0: balance rose unexplained; < 0: balance fell unexplained
    before_code: str
    after_code: str

    def describe(self) -> str:
        window = f"{self.start:%d %b %H:%M} and {self.end:%d %b %H:%M}"
        direction = "rose" if self.residual_cents > 0 else "fell"
        label = "M-PESA" if self.account == "mpesa" else "Utility"
        return (
            f"At least 1 message missing between {window}: the {label} balance {direction} "
            f"by {kes(abs(self.residual_cents), always_decimals=True)} with no receipt to explain it"
        )


@dataclass(slots=True)
class IntegrityReport:
    ordered: list[Transaction] = field(default_factory=list)
    gaps: list[Gap] = field(default_factory=list)
    inferred_costs: dict[str, int] = field(default_factory=dict)
    checked: int = 0  # messages whose balance was verified against the previous one
    unchecked: int = 0  # messages with no balance, or the first of their account

    @property
    def ok(self) -> bool:
        return not self.gaps

    @property
    def unaccounted_cents(self) -> int:
        return sum(abs(g.residual_cents) for g in self.gaps)


@dataclass(frozen=True, slots=True)
class _Step:
    status: str  # "start" | "ok" | "inferred" | "gap" | "unchecked"
    new_last: int | None
    residual: int = 0
    inferred_cost: int = 0


def _step(last: int | None, t: Transaction, max_inferred: int) -> _Step:
    cost = t.cost_cents if t.cost_known else 0
    delta = t.wallet_delta(cost)
    if t.balance_cents is None:
        return _Step("unchecked", None if last is None else last + delta)
    if last is None:
        return _Step("start", t.balance_cents)
    residual = t.balance_cents - (last + delta)
    if residual == 0:
        return _Step("ok", t.balance_cents)
    if not t.cost_known and t.kind in SPEND_KINDS and -max_inferred <= residual < 0:
        return _Step("inferred", t.balance_cents, inferred_cost=-residual)
    return _Step("gap", t.balance_cents, residual=residual)


def _best_order(group: list[Transaction], last: int | None, max_inferred: int) -> list[Transaction]:
    if len(group) < 2 or len(group) > _MAX_PERMUTED_GROUP or last is None:
        return group
    best, best_score = group, -1
    for perm in permutations(group):
        cursor: int | None = last
        score = 0
        for t in perm:
            s = _step(cursor, t, max_inferred)
            if s.status in {"ok", "inferred"}:
                score += 1
            cursor = s.new_last
            if cursor is None:
                break
        if score > best_score:
            best, best_score = list(perm), score
        if score == len(group):
            break
    return best


def analyse(
    transactions: list[Transaction], max_inferred_cost_cents: int = DEFAULT_MAX_INFERRED_COST_CENTS
) -> IntegrityReport:
    report = IntegrityReport()
    by_account: dict[str, list[Transaction]] = {}
    for t in sorted(transactions, key=lambda x: (x.ts, x.code)):
        by_account.setdefault(t.account, []).append(t)

    for account, txns in by_account.items():
        last: int | None = None
        prev: Transaction | None = None
        i = 0
        ordered: list[Transaction] = []
        while i < len(txns):
            j = i
            while j < len(txns) and txns[j].ts == txns[i].ts:
                j += 1
            for t in _best_order(txns[i:j], last, max_inferred_cost_cents):
                s = _step(last, t, max_inferred_cost_cents)
                if s.status in {"ok", "inferred"}:
                    report.checked += 1
                else:
                    report.unchecked += s.status in {"start", "unchecked"}
                if s.status == "inferred":
                    report.inferred_costs[t.code] = s.inferred_cost
                if s.status == "gap" and prev is not None:
                    report.gaps.append(Gap(account, prev.ts, t.ts, s.residual, prev.code, t.code))
                    report.checked += 1
                last = s.new_last if s.new_last is not None else last
                prev = t
                ordered.append(t)
            i = j
        report.ordered.extend(ordered)
    report.ordered.sort(key=lambda x: x.ts)  # stable: keeps each account's chain order
    return report
