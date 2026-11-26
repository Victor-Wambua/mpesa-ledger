"""Defensive parser for M-Pesa SMS receipts.

Rules of the road:

* A message is accepted only if it starts with a 10-character receipt code and
  matches a known format. Everything else goes to the "unparsed" bucket with a reason.
* Dates, amounts and balances are validated. A bad value rejects the message; it is
  never repaired or guessed.
* A missing *transaction cost* or *balance* is tolerated and recorded as unknown,
  because real messages do omit them. The integrity check deals with the consequences.

The formats are modelled on public examples and are documented in docs/FORMATS.md.
"""

from __future__ import annotations

import re
from datetime import datetime

from .models import SPEND_KINDS, Kind, Transaction, Unparsed, normalise_phone
from .money import MoneyError, parse_amount

_WS = re.compile(r"\s+")

# --- building blocks ---------------------------------------------------------------

_CUR = r"(?:Kshs?|KES)\.?\s*"


def _money(name: str) -> str:
    return rf"{_CUR}(?P<{name}>[\d,]+(?:\.\d+)?)"


_PHONE = r"(?:\+?254|0)[\d*]{9}"
_ANY_MONEY = re.compile(_money("v"), re.I)
_CODE_PREFIX = re.compile(r"^(?P<code>(?-i:[A-Z0-9]{10}))\s+Confirmed\b\.?\s*", re.I)
_DATE = re.compile(
    r"(?<!\d)(?P<d>\d{1,2})/(?P<m>\d{1,2})/(?P<y>\d{4}|\d{2})\s+at\s+"
    r"(?P<h>\d{1,2}):(?P<mi>\d{2})\s*(?P<ap>[ap]\.?m\.?)?(?![\w])",
    re.I,
)
_BALANCE = re.compile(
    rf"(?:New\s+)?(?P<acct>M-?PESA|Utility)\s+(?:account\s+)?balance\s+is\s+{_money('bal')}", re.I
)
_BALANCE_STATEMENT = re.compile(rf"Your\s+M-?PESA\s+balance\s+was\s+{_money('bal')}", re.I)
_COST = re.compile(rf"Transaction\s+cost,?\s*{_money('cost')}", re.I)
_FULIZA_FEES = re.compile(rf"(?:Access\s+Fee|Interest)\s+charged\s+{_money('fee')}", re.I)


def _p(pattern: str) -> re.Pattern[str]:
    return re.compile(pattern, re.I)


# Order matters: the first matching format wins. Each pattern is deliberately
# anchored on distinctive wording so formats do not overlap.
_FORMATS: list[tuple[Kind, re.Pattern[str]]] = [
    (
        Kind.BUSINESS_RECEIVED,
        _p(
            rf"{_money('amt')}\s+received\s+from\s+(?P<phone>[\d*+]{{9,15}})\s+(?P<name>.+?)\.?\s+"
            r"Account\s+Number\s+(?P<ref>.+?)\s+on\s+\d"
        ),
    ),
    (
        Kind.RECEIVED,
        _p(
            rf"You\s+have\s+received\s+{_money('amt')}\s+from\s+(?P<name>.+?)"
            rf"(?:\s+(?P<phone>{_PHONE}))?\s+on\s+\d"
        ),
    ),
    (
        Kind.PAYBILL,
        _p(
            rf"{_money('amt')}\s+sent\s+to\s+(?:(?P<paybill>\d{{5,7}})\s*-\s*)?(?P<name>.+?)"
            r"\s+for\s+account\s+(?P<ref>.+?)\s+on\s+\d"
        ),
    ),
    (
        Kind.SENT,
        _p(
            rf"{_money('amt')}\s+sent\s+to\s+(?P<name>(?:(?!\bfor\s+account\b).)+?)"
            rf"\s+(?P<phone>{_PHONE})\s+on\s+\d"
        ),
    ),
    (Kind.TILL, _p(rf"{_money('amt')}\s+paid\s+to\s+(?P<name>.+?)\.?\s+on\s+\d")),
    (
        Kind.WITHDRAWAL,
        _p(
            rf"Withdraw\s+{_money('amt')}\s+from\s+(?P<agent>\d+)\s*-\s*(?P<name>.+?)"
            r"\s+New\s+(?:M-?PESA|Utility)"
        ),
    ),
    (
        Kind.DEPOSIT,
        _p(
            rf"Give\s+{_money('amt')}\s+cash\s+to\s+(?:(?P<agent1>\d+)\s*-\s*)?(?P<name>.+?)"
            r"(?:\s*-\s*(?P<agent2>\d+))?\s+New\s+(?:M-?PESA|Utility)"
        ),
    ),
    (
        Kind.AIRTIME,
        _p(
            rf"You\s+bought\s+{_money('amt')}\s+of\s+airtime(?:\s+for\s+(?P<phone>{_PHONE}))?\s+on\s+\d"
        ),
    ),
    (
        Kind.REVERSAL,
        _p(
            r"Reversal\s+of\s+transaction\s+(?P<rel>(?-i:[A-Z0-9]{10}))\s+has\s+been\s+"
            rf"successfully\s+reversed.*?\s+and\s+{_money('amt')}\s+is\s+credited"
        ),
    ),
    (Kind.BALANCE, _p(rf"Your\s+M-?PESA\s+balance\s+was\s+{_money('amt')}")),
    (Kind.FULIZA_DRAW, _p(rf"Fuliza\s+M-?PESA\s+amount\s+is\s+{_money('amt')}")),
    (
        Kind.FULIZA_REPAY,
        _p(
            rf"{_money('amt')}\s+from\s+your\s+M-?PESA\s+has\s+been\s+used\s+to\s+"
            r"(?:partially\s+|fully\s+)?pay\s+your\s+outstanding\s+Fuliza"
        ),
    ),
]


class _Reject(Exception):
    """Internal: the message is rejected with a stated reason."""


def _clean(text: str | None) -> str | None:
    if text is None:
        return None
    cleaned = _WS.sub(" ", text).strip(" .\t-")
    return cleaned or None


def _amount(text: str, what: str) -> int:
    try:
        return parse_amount(text)
    except MoneyError as exc:
        raise _Reject(f"invalid {what}: {text!r}") from exc


def _find_datetime(text: str) -> datetime | None:
    match = _DATE.search(text)
    if match is None:
        return None
    day, month, year = int(match["d"]), int(match["m"]), int(match["y"])
    if len(match["y"]) == 2:
        year += 2000
    hour, minute = int(match["h"]), int(match["mi"])
    marker = match["ap"]
    if marker is None:
        raise _Reject("time has no AM/PM marker")
    if not 1 <= hour <= 12 or minute > 59:
        raise _Reject(f"invalid time: {match[0]!r}")
    pm = marker.lower().startswith("p")
    hour = hour % 12 + (12 if pm else 0)
    try:
        return datetime(year, month, day, hour, minute)
    except ValueError as exc:
        raise _Reject(f"invalid date: {match[0]!r}") from exc


def _reject_unexpected_phone_amounts(text: str) -> None:
    # A defensive sanity check: a receipt should not contain a negative amount.
    if re.search(rf"-\s*{_CUR}\d", text, re.I):
        raise _Reject("negative amount in message")


def parse_message(
    body: str, *, received_at: datetime | None = None, source: str = ""
) -> Transaction | Unparsed:
    """Parse one SMS body. Never raises; unreadable input becomes ``Unparsed``.

    ``received_at`` is the SMS timestamp from the backup file or CSV, used only when
    the message text itself carries no date (Fuliza messages, for example).
    """

    def fail(reason: str) -> Unparsed:
        return Unparsed(raw=body, reason=reason, source=source, received_at=received_at)

    text = _WS.sub(" ", body.replace("\xa0", " ")).strip()
    if not text:
        return fail("empty message")
    head = _CODE_PREFIX.match(text)
    if head is None:
        return fail("not an M-Pesa receipt (no 10-character receipt code followed by 'Confirmed')")
    code = head["code"]
    rest = text[head.end() :]

    matched: tuple[Kind, re.Match[str]] | None = None
    for kind, pattern in _FORMATS:
        found = pattern.search(rest)
        if found:
            matched = (kind, found)
            break
    if matched is None:
        return fail("unrecognised message format")
    kind, m = matched
    groups = m.groupdict()

    try:
        _reject_unexpected_phone_amounts(rest)
        amount = _amount(groups["amt"], "amount")
        ts = _find_datetime(rest) or received_at
        if ts is None:
            raise _Reject("no timestamp in the message and none supplied by the source")

        account = "mpesa"
        balance: int | None = None
        if kind == Kind.BALANCE:
            stmt = _BALANCE_STATEMENT.search(rest)
            balance = _amount(stmt["bal"], "balance") if stmt else None
            amount = 0
        else:
            bal = _BALANCE.search(rest)
            if bal:
                balance = _amount(bal["bal"], "balance")
                if bal["acct"].lower() == "utility":
                    account = "utility"
        if kind == Kind.BUSINESS_RECEIVED:
            account = "utility"

        # Spending messages normally state a cost; if it is absent we record "unknown".
        # Other kinds carry no cost by design, so zero is a known value there.
        cost, cost_known = 0, kind not in SPEND_KINDS
        if kind == Kind.FULIZA_DRAW:
            fees = [_amount(f["fee"], "fee") for f in _FULIZA_FEES.finditer(rest)]
            cost, cost_known = sum(fees), True
        else:
            cm = _COST.search(rest)
            if cm:
                cost, cost_known = _amount(cm["cost"], "transaction cost"), True
    except _Reject as exc:
        return fail(str(exc))

    phone = groups.get("phone")
    agent = groups.get("agent") or groups.get("agent1") or groups.get("agent2")
    return Transaction(
        code=code,
        kind=kind,
        ts=ts,
        amount_cents=amount,
        cost_cents=cost,
        cost_known=cost_known,
        balance_cents=balance,
        account=account,
        name=_clean(groups.get("name")),
        phone=normalise_phone(phone) if phone else None,
        paybill=groups.get("paybill"),
        reference=_clean(groups.get("ref")),
        agent=agent,
        related_code=(groups.get("rel") or None),
        raw=text,
        source=source,
    )
