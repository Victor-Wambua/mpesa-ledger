"""Synthetic sample messages, one per supported format (all invented)."""

from __future__ import annotations

from datetime import datetime

from mpesa_ledger.models import Kind, Transaction

RECEIVED = (
    "QJK1A2B3C4 Confirmed. You have received Ksh1,500.00 from JOHN KAMAU 0700000001 "
    "on 12/3/25 at 2:02 PM. New M-PESA balance is Ksh5,320.50."
)
SENT = (
    "QJK1A2B3C5 Confirmed. Ksh500.00 sent to JANE WANJIRU 0700000002 on 12/3/25 at 2:30 PM. "
    "New M-PESA balance is Ksh4,813.50. Transaction cost, Ksh7.00."
)
PAYBILL = (
    "QJK1A2B3C6 Confirmed. Ksh2,300.00 sent to KPLC PREPAID for account 14100000001 on "
    "12/3/25 at 3:10 PM New M-PESA balance is Ksh2,513.50. Transaction cost, Ksh0.00."
)
PAYBILL_NUMBERED = (
    "QJK1A2B3C6 Confirmed. Ksh2,300.00 sent to 000102 - KPLC PREPAID for account 14100000001 on "
    "12/3/25 at 3:10 PM New M-PESA balance is Ksh2,513.50. Transaction cost, Ksh0.00."
)
TILL = (
    "QJK1A2B3C7 Confirmed. Ksh450.00 paid to GREENFIELD SUPERMARKET. on 12/3/25 at 5:20 PM."
    "New M-PESA balance is Ksh2,063.50. Transaction cost, Ksh0.00."
)
WITHDRAWAL = (
    "QJK1A2B3C8 Confirmed.on 12/3/25 at 6:15 PM Withdraw Ksh1,000.00 from 100231 - TWIGA AGENCY "
    "New M-PESA balance is Ksh1,035.50. Transaction cost, Ksh28.00."
)
DEPOSIT = (
    "QJK1A2B3C9 Confirmed. On 13/3/25 at 9:00 AM Give Ksh2,000.00 cash to TWIGA AGENCY - 100231 "
    "New M-PESA balance is Ksh3,035.50."
)
AIRTIME = (
    "QJK1A2B3D1 Confirmed. You bought Ksh100.00 of airtime on 13/3/25 at 7:00 PM."
    "New M-PESA balance is Ksh2,935.50. Transaction cost, Ksh0.00."
)
REVERSAL = (
    "QJK1A2B3D2 Confirmed. Reversal of transaction QJK1A2B3C5 has been successfully reversed on "
    "14/3/25 at 4:00 PM and Ksh500.00 is credited to your M-PESA account. "
    "New M-PESA account balance is Ksh3,435.50."
)
BALANCE = (
    "QJK1A2B3D3 Confirmed. Your M-PESA balance was Ksh3,435.50 on 14/3/25 at 8:00 PM. "
    "Transaction cost, Ksh0.00."
)
FULIZA_DRAW = (
    "QJK1A2B3D4 Confirmed. Fuliza M-PESA amount is Ksh200.00. Access Fee charged Ksh2.00. "
    "Total Fuliza M-PESA outstanding amount is Ksh202.00 due on 11/04/25."
)
FULIZA_REPAY = (
    "QJK1A2B3D5 Confirmed. Ksh 202.00 from your M-PESA has been used to fully pay your outstanding "
    "Fuliza M-PESA. Available Fuliza M-PESA limit is Ksh 1,000.00. M-PESA balance is Ksh 3,000.00."
)
BUSINESS_RECEIVED = (
    "QJK1A2B3D6 Confirmed. Ksh1,200.00 received from 254700000001 JOHN KAMAU. Account Number "
    "INV-1001 on 12/3/25 at 2:02 PM New Utility balance is Ksh5,300.00"
)

ALL_FORMATS: dict[Kind, str] = {
    Kind.RECEIVED: RECEIVED,
    Kind.SENT: SENT,
    Kind.PAYBILL: PAYBILL,
    Kind.TILL: TILL,
    Kind.WITHDRAWAL: WITHDRAWAL,
    Kind.DEPOSIT: DEPOSIT,
    Kind.AIRTIME: AIRTIME,
    Kind.REVERSAL: REVERSAL,
    Kind.BALANCE: BALANCE,
    Kind.FULIZA_DRAW: FULIZA_DRAW,
    Kind.FULIZA_REPAY: FULIZA_REPAY,
    Kind.BUSINESS_RECEIVED: BUSINESS_RECEIVED,
}
FULIZA_TS = datetime(2025, 3, 14, 16, 5)

_counter = iter(range(10**6))


def txn(
    kind: Kind = Kind.TILL,
    *,
    ts: datetime | None = None,
    amount: int = 10_000,
    cost: int = 0,
    balance: int | None = None,
    code: str | None = None,
    name: str | None = "SHOP",
    **kw: object,
) -> Transaction:
    n = next(_counter)
    return Transaction(
        code=code or f"TST{n:07d}",
        kind=kind,
        ts=ts or datetime(2025, 3, 1, 10, 0),
        amount_cents=amount,
        cost_cents=cost,
        balance_cents=balance,
        name=name,
        **kw,  # type: ignore[arg-type]
    )
