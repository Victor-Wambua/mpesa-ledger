"""Synthetic M-Pesa message generator.

Everything here is invented: names, phone numbers (0700 000 0xx), paybill numbers
(000xxx), receipt codes and amounts. Balances are simulated so the messages chain
correctly, which is what lets the integrity check work on them. Charges for sends use
the *illustrative* example tariff shipped with the package, not real M-Pesa charges.

The generator deliberately removes two messages and appends three unreadable ones, so a
fresh demo shows the gap detector and the "unparsed" bucket doing their jobs.
"""

from __future__ import annotations

import csv
import io
import random
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from functools import partial
from pathlib import Path
from xml.sax.saxutils import quoteattr

import yaml

from .fees import Tariff, parse_tariff
from .money import fmt
from .sources import EAT

ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ0123456789"


@dataclass(frozen=True, slots=True)
class DemoMessage:
    ts: datetime
    body: str
    address: str = "MPESA"
    kind: str = ""
    account: str = "mpesa"


@dataclass(slots=True)
class DemoData:
    messages: list[DemoMessage] = field(default_factory=list)
    invoices: list[tuple[str, str, str, str]] = field(default_factory=list)
    dropped: list[DemoMessage] = field(default_factory=list)


def _amt(cents: int) -> str:
    return f"Ksh{fmt(cents, always_decimals=True)}"


def _when(ts: datetime) -> str:
    hour = ts.hour % 12 or 12
    return f"{ts.day}/{ts.month}/{ts:%y} at {hour}:{ts.minute:02d} {'AM' if ts.hour < 12 else 'PM'}"


def _demo_tariff() -> Tariff:
    from importlib import resources

    text = resources.files("mpesa_ledger").joinpath("data/tariffs.example.yaml").read_text("utf-8")
    return parse_tariff(yaml.safe_load(text))


def _withdraw_cost(cents: int) -> int:
    # Synthetic stand-in for agent withdrawal charges; not a real tariff.
    return 2800 if cents <= 100_000 else 6000 if cents <= 500_000 else 11000


class _Sim:
    def __init__(self, rng: random.Random, opening_cents: int) -> None:
        self.rng = rng
        self.balance = opening_cents
        self.utility = 0
        self.fuliza_due = 0
        self.tariff = _demo_tariff()
        self.out: list[DemoMessage] = []
        self._codes: set[str] = set()
        self.last_sent_code = ""
        self.last_sent_amount = 0

    def code(self) -> str:
        while True:
            c = self.rng.choice(ALPHABET[:24]) + "".join(self.rng.choices(ALPHABET, k=9))
            if c not in self._codes:
                self._codes.add(c)
                return c

    def _emit(self, ts: datetime, body: str, kind: str, account: str = "mpesa") -> None:
        self.out.append(DemoMessage(ts, body, kind=kind, account=account))

    def _fund(self, ts: datetime, total: int) -> tuple[int, int]:
        """If the wallet cannot cover ``total``, take a Fuliza draw. Returns (draw, fee)."""
        if total <= self.balance:
            return 0, 0
        draw = -(-(total - self.balance) // 10_000) * 10_000
        fee = max(draw // 100, 100)
        self.balance += draw
        self.fuliza_due += draw + fee
        return draw, fee

    def _fuliza_msg(self, ts: datetime, draw: int, fee: int) -> None:
        if draw:
            due = (ts + timedelta(days=30)).date()
            self._emit(
                ts,
                f"{self.code()} Confirmed. Fuliza M-PESA amount is {_amt(draw)}. Access Fee charged "
                f"{_amt(fee)}. Total Fuliza M-PESA outstanding amount is {_amt(self.fuliza_due)} "
                f"due on {due.day}/{due.month}/{due:%y}.",
                "fuliza_draw",
            )

    def receive(self, ts: datetime, name: str, phone: str | None, amount: int) -> None:
        self.balance += amount
        who = f"{name} {phone}" if phone else name
        self._emit(
            ts,
            f"{self.code()} Confirmed. You have received {_amt(amount)} from {who} on {_when(ts)}. "
            f"New M-PESA balance is {_amt(self.balance)}.",
            "received",
        )
        if self.fuliza_due and self.balance >= self.fuliza_due:
            paid, self.fuliza_due = self.fuliza_due, 0
            self.balance -= paid
            self._emit(
                ts + timedelta(minutes=1),
                f"{self.code()} Confirmed. {_amt(paid)} from your M-PESA has been used to fully pay "
                f"your outstanding Fuliza M-PESA. Available Fuliza M-PESA limit is Ksh5,000.00. "
                f"M-PESA balance is {_amt(self.balance)}.",
                "fuliza_repay",
            )

    def _spend(self, ts: datetime, amount: int, cost: int, kind: str, body: str) -> str:
        draw, fee = self._fund(ts, amount + cost)
        self.balance -= amount + cost
        code = self.code()
        self._emit(
            ts,
            body.format(
                code=code, amt=_amt(amount), when=_when(ts), bal=_amt(self.balance), cost=_amt(cost)
            ),
            kind,
        )
        self._fuliza_msg(ts, draw, fee)
        return code

    def send(self, ts: datetime, name: str, phone: str, amount: int) -> str:
        cost = self.tariff.cost_for(amount) or 0
        code = self._spend(
            ts, amount, cost, "sent",
            f"{{code}} Confirmed. {{amt}} sent to {name} {phone} on {{when}}. "
            "New M-PESA balance is {bal}. Transaction cost, {cost}.",
        )  # fmt: skip
        self.last_sent_code, self.last_sent_amount = code, amount
        return code

    def reverse_last_send(self, ts: datetime) -> None:
        self.reversal(ts, self.last_sent_code, self.last_sent_amount)

    def paybill(self, ts: datetime, paybill: str, name: str, account: str, amount: int) -> str:
        return self._spend(
            ts, amount, 0, "paybill",
            f"{{code}} Confirmed. {{amt}} sent to {paybill} - {name} for account {account} on "
            "{when} New M-PESA balance is {bal}. Transaction cost, {cost}.",
        )  # fmt: skip

    def till(self, ts: datetime, name: str, amount: int) -> str:
        return self._spend(
            ts, amount, 0, "till",
            f"{{code}} Confirmed. {{amt}} paid to {name}. on {{when}}.New M-PESA balance is "
            "{bal}. Transaction cost, {cost}.",
        )  # fmt: skip

    def airtime(self, ts: datetime, amount: int) -> str:
        return self._spend(
            ts, amount, 0, "airtime",
            "{code} Confirmed. You bought {amt} of airtime on {when}.New M-PESA balance is "
            "{bal}. Transaction cost, {cost}.",
        )  # fmt: skip

    def withdraw(self, ts: datetime, agent: str, name: str, amount: int) -> str:
        return self._spend(
            ts, amount, _withdraw_cost(amount), "withdrawal",
            f"{{code}} Confirmed.on {{when}} Withdraw {{amt}} from {agent} - {name} New M-PESA "
            "balance is {bal}. Transaction cost, {cost}.",
        )  # fmt: skip

    def deposit(self, ts: datetime, agent: str, name: str, amount: int) -> None:
        self.balance += amount
        self._emit(
            ts,
            f"{self.code()} Confirmed. On {_when(ts)} Give {_amt(amount)} cash to {name} - {agent} "
            f"New M-PESA balance is {_amt(self.balance)}.",
            "deposit",
        )

    def reversal(self, ts: datetime, original: str, amount: int) -> None:
        self.balance += amount
        self._emit(
            ts,
            f"{self.code()} Confirmed. Reversal of transaction {original} has been successfully "
            f"reversed on {_when(ts)} and {_amt(amount)} is credited to your M-PESA account. "
            f"New M-PESA account balance is {_amt(self.balance)}.",
            "reversal",
        )

    def balance_check(self, ts: datetime) -> None:
        self._emit(
            ts,
            f"{self.code()} Confirmed. Your M-PESA balance was {_amt(self.balance)} on {_when(ts)}. "
            "Transaction cost, Ksh0.00.",
            "balance",
        )

    def business_receive(self, ts: datetime, phone: str, name: str, ref: str, amount: int) -> None:
        self.utility += amount
        self._emit(
            ts,
            f"{self.code()} Confirmed. {_amt(amount)} received from {phone} {name}. Account Number "
            f"{ref} on {_when(ts)} New Utility balance is {_amt(self.utility)}",
            "business_received",
            "utility",
        )


def _at(rng: random.Random, d: date, lo: int = 7, hi: int = 21) -> datetime:
    return datetime(d.year, d.month, d.day, rng.randint(lo, hi), rng.randint(0, 59))


def _money(rng: random.Random, lo: int, hi: int, step: int = 50) -> int:
    return rng.randrange(lo, hi + 1, step) * 100


PEOPLE = {
    "mama": ("MAMA SYLVIA NJERI", "0700000011"),
    "brother": ("KEVIN MUTUA", "0700000012"),
    "chama": ("JOY WAMBUI", "0700000021"),
    "wrong": ("JOSEPH KAMAU", "0700000041"),
    "neighbour": ("HASSAN OMONDI", "0700000042"),
}
CLIENT_P2P = [("DAVID KARIUKI", "0700000031"), ("FAITH MUTHONI", "0700000032")]
GROCERS = ["GREENFIELD SUPERMARKET", "QUICKFARE MINIMART", "FRESH BASKET GROCERS"]
EATERIES = ["MAMA LUCY KITCHEN", "BEANS AND BREW CAFE", "CORNER PIZZA HUB"]
AGENTS = [("100231", "TWIGA AGENCY WESTLANDS"), ("100877", "SOKO MPYA AGENCY")]


def generate(
    seed: int = 8, months: int = 3, start: date = date(2025, 1, 1), drop: int = 2
) -> DemoData:
    rng = random.Random(seed)
    sim = _Sim(rng, opening_cents=6_000_000)

    # Every event is a (timestamp, action) pair and they run in timestamp order, so the
    # simulated balances chain exactly as a real phone's would.
    events: list[tuple[datetime, int, Callable[[], object]]] = []

    def ev(ts: datetime, action: Callable[[], object]) -> None:
        events.append((ts, len(events), action))

    for mi in range(months):
        y, m = start.year + (start.month - 1 + mi) // 12, (start.month - 1 + mi) % 12 + 1

        def day(n: int, _y: int = y, _m: int = m) -> date:
            return date(_y, _m, n)

        events.clear()

        def amount_between(lo: int, hi: int, step: int = 50) -> int:
            return _money(rng, lo, hi, step)

        t = _at(rng, day(5), 8, 11)
        ev(t, partial(sim.paybill, t, "000101", "SUNRISE RENTALS", "HSE-A12", 1_800_000))
        t = _at(rng, day(25), 9, 11)
        ev(t, partial(sim.receive, t, "ZURI DESIGNS LTD", None, 8_800_000))
        for _ in range(3):
            t, amount = _at(rng, day(rng.randint(2, 27))), amount_between(500, 2000)
            ev(t, partial(sim.paybill, t, "000102", "KPLC PREPAID", "14100000001", amount))
        t, amount = _at(rng, day(12), 9, 11), amount_between(700, 1100)
        ev(t, partial(sim.paybill, t, "000103", "CITY WATER SERVICES", "WTR-5521", amount))
        t = _at(rng, day(14), 9, 11)
        ev(t, partial(sim.paybill, t, "000104", "FIBRE HOME INTERNET", "ACC-30981", 349_900))
        t = _at(rng, day(10), 9, 12)
        ev(t, partial(sim.send, t, *PEOPLE["chama"], 500_000))
        for _ in range(rng.randint(8, 10)):
            t = _at(rng, day(rng.randint(1, 28)))
            amount, shop = amount_between(400, 2600), rng.choice(GROCERS)
            ev(t, partial(sim.till, t, shop, amount))
        for _ in range(rng.randint(3, 5)):
            t, amount = _at(rng, day(rng.randint(1, 28)), 11, 21), amount_between(350, 1900)
            ev(t, partial(sim.till, t, rng.choice(EATERIES), amount))
        for _ in range(3):
            t = _at(rng, day(rng.randint(1, 28)), 7, 18)
            amount = amount_between(2000, 3500, 100)
            ev(t, partial(sim.till, t, "PETROLINE FILLING STATION", amount))
        for _ in range(rng.randint(4, 6)):
            t, amount = _at(rng, day(rng.randint(1, 28))), amount_between(50, 250)
            ev(t, partial(sim.airtime, t, amount))
        for _ in range(rng.randint(3, 4)):
            t = _at(rng, day(rng.randint(1, 28)))
            amount, person = amount_between(1500, 5000, 100), rng.choice(["mama", "brother"])
            ev(t, partial(sim.send, t, *PEOPLE[person], amount))
        for _ in range(2):
            t = _at(rng, day(rng.randint(3, 26)), 8, 17)
            amount, agent = amount_between(1000, 6000, 500), rng.choice(AGENTS)
            ev(t, partial(sim.withdraw, t, agent[0], agent[1], amount))
        t, amount = _at(rng, day(20), 9, 12), amount_between(2000, 5000, 500)
        ev(t, partial(sim.deposit, t, AGENTS[0][0], AGENTS[0][1], amount))
        for _ in range(rng.randint(2, 3)):
            t = _at(rng, day(rng.randint(3, 24)))
            amount, client = amount_between(3000, 14000, 500), rng.choice(CLIENT_P2P)
            ev(t, partial(sim.receive, t, client[0], client[1], amount))
        t = _at(rng, day(30 if m != 2 else 27), 18, 20)
        ev(t, partial(sim.balance_check, t))
        if mi in (0, 2):
            t = _at(rng, day(8), 9, 12)
            ev(t, partial(sim.paybill, t, "000105", "BRIGHT STAR ACADEMY", "ADM-0042", 1_600_000))
        if mi == 0:
            t = _at(rng, day(17), 10, 12)
            ev(
                t,
                partial(
                    sim.business_receive,
                    t,
                    "254700000051",
                    "GRACE ACHIENG",
                    "INV-2025-001",
                    1_200_000,
                ),
            )
        if mi == 1:
            t = _at(rng, day(3), 10, 11)
            ev(t, partial(sim.send, t, *PEOPLE["mama"], 150_000))
            t2 = t + timedelta(hours=2)
            ev(t2, partial(sim.send, t2, *PEOPLE["mama"], 100_000))
            t = _at(rng, day(16), 15, 16)
            ev(t, partial(sim.send, t, *PEOPLE["wrong"], 320_000))
            t2 = t + timedelta(hours=1, minutes=12)
            ev(t2, partial(sim.reverse_last_send, t2))
            t = _at(rng, day(22), 16, 17)
            ev(t, partial(sim.till, t, "QUICKFARE MINIMART", 125_000))
            t2 = t + timedelta(minutes=3)
            ev(t2, partial(sim.till, t2, "QUICKFARE MINIMART", 125_000))
            t = _at(rng, day(1), 10, 12)
            ev(t, partial(sim.receive, t, "BRIAN OTIENO", "0700000061", 850_000))
            for offset, amount in ((6, 1_000_000), (12, 1_200_000)):
                t2 = t + timedelta(days=offset)
                ev(
                    t2,
                    partial(
                        sim.business_receive,
                        t2,
                        "254700000052",
                        "KILIMANI CATERERS",
                        "INV-2025-003",
                        amount,
                    ),
                )
            t2 = t + timedelta(days=13)
            ev(
                t2,
                partial(
                    sim.business_receive, t2, "254700000053", "S KIPROP", "inv 2025 004", 500_000
                ),
            )
        if mi == 2:
            t = _at(rng, day(11), 14, 15)
            ev(t, partial(sim.till, t, "SKYLINE EVENTS HIRE", 1_850_000))
            t = _at(rng, day(2), 10, 12)
            ev(t, partial(sim.receive, t, "PETER MWANGI", "0700000062", 900_000))
            t2 = t + timedelta(days=4)
            ev(
                t2,
                partial(
                    sim.business_receive, t2, "254700000054", "JOYCE ADHIAMBO", "GIFT", 250_000
                ),
            )
        for _ts, _seq, action in sorted(events, key=lambda e: (e[0], e[1])):
            action()

    data = DemoData(messages=sorted(sim.out, key=lambda x: x.ts))
    # Remove messages so the integrity check has something to find: one spend message in
    # the middle of each of the last ``drop`` months (never part of a Fuliza or reversal).
    months_seen = sorted({m.ts.strftime("%Y-%m") for m in data.messages})
    for month in months_seen[-drop:] if drop > 0 else []:
        pool = [
            i
            for i, msg in enumerate(data.messages)
            if msg.kind in {"till", "paybill"}
            and msg.ts.strftime("%Y-%m") == month
            and 12 <= msg.ts.day <= 19
            and data.messages[i + 1].kind not in {"fuliza_draw", "fuliza_repay"}
        ]
        if pool:
            data.dropped.append(data.messages.pop(pool[len(pool) // 2]))

    junk_ts = data.messages[-1].ts
    junk = [
        "Dear customer, you have been selected for a bonus. Reply YES to claim. (demo promo text)",
        "QX12Z9T8A1 Confirmed. You have received Ksh1,2OO.00 from DEMO SENDER 0700000099 on "
        f"{_when(junk_ts)}. New M-PESA balance is Ksh9,999.00.",
        f"QX12Z9T8A2 Confirmed. Ksh300.00 transferred to your savings pocket on {_when(junk_ts)}.",
    ]
    for j, body in enumerate(junk):
        data.messages.append(DemoMessage(junk_ts + timedelta(minutes=10 + j), body))

    data.invoices = [
        ("INV-2025-001", "GRACE ACHIENG", "12000.00", "2025-01-20"),
        ("INV-2025-002", "BRIAN OTIENO", "8500.00", "2025-01-31"),
        ("INV-2025-003", "KILIMANI CATERERS", "30000.00", "2025-02-10"),
        ("INV-2025-004", "SAMUEL KIPROP", "5000.00", "2025-02-15"),
        ("INV-2025-005", "AMINA HASSAN", "15000.00", "2025-02-28"),
        ("INV-2025-006", "PETER MWANGI", "9000.00", "2025-03-10"),
        ("INV-2025-007", "NURU LEARNING HUB", "22000.00", "2025-03-20"),
    ]
    return data


# --- writers ----------------------------------------------------------------------------


def _epoch_ms(ts: datetime) -> int:
    return int(ts.replace(tzinfo=EAT).astimezone(UTC).timestamp() * 1000)


def write_xml(messages: list[DemoMessage], path: Path) -> None:
    rows = ['<?xml version="1.0" encoding="UTF-8" standalone="yes" ?>']
    rows.append(f'<smses count="{len(messages) + 1}" backup_set="synthetic-demo">')
    for m in messages:
        rows.append(
            f'  <sms protocol="0" address={quoteattr(m.address)} date="{_epoch_ms(m.ts)}" type="1" '
            f'subject="null" body={quoteattr(m.body)} toa="null" sc_toa="null" read="1" '
            f'status="-1" locked="0" readable_date={quoteattr(f"{m.ts:%d %b %Y %H:%M:%S}")} />'
        )
    # one message from another sender, to show the sender filter at work
    other = messages[0].ts
    rows.append(
        f'  <sms protocol="0" address="BANKDEMO" date="{_epoch_ms(other)}" type="1" subject="null" '
        'body="Your demo statement is ready." toa="null" sc_toa="null" read="1" status="-1" '
        'locked="0" />'
    )
    rows.append("</smses>")
    path.write_text("\n".join(rows) + "\n", encoding="utf-8")


def write_csv(messages: list[DemoMessage], path: Path) -> None:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["address", "date", "body"])
    for m in messages:
        w.writerow([m.address, f"{m.ts:%Y-%m-%d %H:%M:%S}", m.body])
    path.write_text(buf.getvalue(), encoding="utf-8")


def write_text(messages: list[DemoMessage], path: Path) -> None:
    path.write_text("\n\n".join(m.body for m in messages) + "\n", encoding="utf-8")


def write_invoices(data: DemoData, path: Path) -> None:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["ref", "customer", "amount", "due_date"])
    w.writerows(data.invoices)
    path.write_text(buf.getvalue(), encoding="utf-8")


def write_demo(out: Path, seed: int = 8, months: int = 3) -> DemoData:
    out.mkdir(parents=True, exist_ok=True)
    data = generate(seed=seed, months=months)
    write_xml(data.messages, out / "messages.xml")
    write_csv(data.messages, out / "messages.csv")
    write_text(data.messages, out / "messages.txt")
    write_invoices(data, out / "invoices.csv")
    (out / "README.txt").write_text(
        "Synthetic sample data generated by `mpesa-ledger demo`.\n"
        "All names, numbers, codes and amounts are invented. Two messages were removed on\n"
        "purpose (to demonstrate gap detection) and three unreadable ones were added (to\n"
        "demonstrate the unparsed bucket). Send charges use the illustrative example tariff.\n",
        encoding="utf-8",
    )
    return data
