from dataclasses import replace
from datetime import datetime, timedelta

from mpesa_ledger.integrity import analyse
from mpesa_ledger.models import Kind, Transaction

from .samples import txn

T0 = datetime(2025, 3, 12, 9, 0)


def chain(specs: list[tuple[Kind, int, int]], start: int = 100_000) -> list[Transaction]:
    """Build messages whose balances chain correctly: (kind, amount, cost) each."""
    out, bal = [], start
    for i, (kind, amount, cost) in enumerate(specs):
        t = txn(kind, ts=T0 + timedelta(hours=i), amount=amount, cost=cost)
        bal += t.wallet_delta()
        out.append(txn(kind, ts=t.ts, amount=amount, cost=cost, balance=bal, code=t.code))
    return out


SPECS = [
    (Kind.TILL, 10_000, 0),
    (Kind.SENT, 20_000, 700),
    (Kind.RECEIVED, 50_000, 0),
    (Kind.WITHDRAWAL, 30_000, 2_800),
    (Kind.AIRTIME, 1_000, 0),
]


def test_clean_chain_has_no_gaps() -> None:
    rep = analyse(chain(SPECS))
    assert rep.ok and rep.gaps == []
    assert rep.checked == len(SPECS) - 1  # first message only anchors the chain
    assert rep.unchecked == 1


def test_missing_message_is_reported_with_window_and_amount() -> None:
    msgs = chain(SPECS)
    gone = msgs.pop(2)  # the KES 500 receipt is missing
    rep = analyse(msgs)
    assert len(rep.gaps) == 1
    gap = rep.gaps[0]
    assert (
        gap.residual_cents == gone.amount_cents
    )  # balance is KES 500 higher than the chain implies
    assert gap.start == msgs[1].ts and gap.end == msgs[2].ts
    assert (
        "KES 500.00" in gap.describe()
        and "rose" in gap.describe()
        and "between 12 Mar 10:00 and 12 Mar 12:00" in gap.describe()
    )


def test_missing_spend_shows_balance_fell() -> None:
    msgs = chain(SPECS)
    msgs.pop(1)  # a send of 200 + 7 cost vanished -> balance lower than the chain implies
    gap = analyse(msgs).gaps[0]
    assert gap.residual_cents == -20_700
    assert "fell" in gap.describe()


def test_two_missing_messages_are_summed_not_counted() -> None:
    msgs = chain(SPECS)
    del msgs[1:3]
    rep = analyse(msgs)
    assert len(rep.gaps) == 1
    assert rep.unaccounted_cents == abs(sum(t.wallet_delta() for t in chain(SPECS)[1:3]))


def test_chain_continues_after_a_gap() -> None:
    msgs = chain(SPECS + SPECS)
    del msgs[2]
    rep = analyse(msgs)
    assert len(rep.gaps) == 1  # later messages chain from the new balance, no cascade


def test_unknown_cost_is_inferred_from_balance() -> None:
    msgs = chain(SPECS)
    sent = msgs[1]
    broken = replace(sent, cost_cents=0, cost_known=False)
    msgs[1] = broken
    rep = analyse(msgs)
    assert rep.ok
    assert rep.inferred_costs == {sent.code: 700}


def test_inferred_cost_has_a_sanity_cap() -> None:
    start = txn(Kind.RECEIVED, ts=T0, amount=500_000, balance=500_000)
    # a "cost" of KES 900 on a KES 100 send is not a cost; it is a missing message
    odd = txn(Kind.SENT, ts=T0 + timedelta(hours=1), amount=10_000, cost=0, balance=400_000)
    odd = replace(odd, cost_known=False)
    rep = analyse([start, odd])
    assert not rep.ok and not rep.inferred_costs


def test_same_minute_messages_are_ordered_by_the_balances() -> None:
    # Fuliza top-up and the payment it funded share a minute; the draw must come first.
    start = txn(Kind.RECEIVED, ts=T0, amount=100_000, balance=100_000, code="START00001")
    draw = txn(
        Kind.FULIZA_DRAW, ts=T0 + timedelta(hours=1), amount=50_000, balance=None, code="AAAAAAAAAA"
    )
    pay = txn(
        Kind.TILL, ts=T0 + timedelta(hours=1), amount=140_000, balance=10_000, code="ZZZZZZZZZZ"
    )
    rep = analyse([start, pay, draw])
    assert rep.ok, [g.describe() for g in rep.gaps]
    assert [t.code for t in rep.ordered] == ["START00001", "AAAAAAAAAA", "ZZZZZZZZZZ"]


def test_utility_and_wallet_chains_are_independent() -> None:
    wallet = chain(SPECS)
    util = [
        txn(
            Kind.BUSINESS_RECEIVED,
            ts=T0 + timedelta(minutes=5),
            amount=1000,
            balance=1000,
            account="utility",
        ),
        txn(
            Kind.BUSINESS_RECEIVED,
            ts=T0 + timedelta(hours=7),
            amount=500,
            balance=1500,
            account="utility",
        ),
    ]
    assert analyse(wallet + util).ok


def test_balance_statement_is_a_checkpoint() -> None:
    msgs = chain(SPECS)
    stmt = txn(
        Kind.BALANCE,
        ts=T0 + timedelta(hours=9),
        amount=0,
        balance=(msgs[-1].balance_cents or 0) + 123,
    )
    assert len(analyse([*msgs, stmt]).gaps) == 1


def test_messages_without_balance_do_not_break_the_chain() -> None:
    msgs = chain(SPECS)
    middle = msgs[2]
    nobal = replace(middle, balance_cents=None)
    msgs[2] = nobal
    rep = analyse(msgs)
    assert rep.ok


def test_empty_input() -> None:
    rep = analyse([])
    assert rep.ok and rep.ordered == []
