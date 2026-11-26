from datetime import datetime
from pathlib import Path

import pytest

from mpesa_ledger.models import Kind, Split
from mpesa_ledger.store import Store, StoreError

from .samples import txn


def test_roundtrip_preserves_everything(tmp_path: Path) -> None:
    t = txn(
        Kind.PAYBILL, amount=123_45, cost=7, balance=999, paybill="000102", reference="A1", raw="r"
    )
    with Store(tmp_path / "x" / "l.db") as s:
        s.add_transactions([t])
    with Store(tmp_path / "x" / "l.db") as s:
        got = s.get(t.code)
    assert got is not None
    assert (got.kind, got.amount_cents, got.cost_cents, got.balance_cents) == (
        Kind.PAYBILL,
        12345,
        7,
        999,
    )
    assert got.ts == datetime(2025, 3, 1, 10, 0) and got.paybill == "000102"


def test_manual_category_survives_rule_runs() -> None:
    t = txn()
    with Store(":memory:") as s:
        s.add_transactions([t])
        s.set_category(t.code, "Mine", "manual")
        s.set_categories([(t.code, "FromRule", ("x",))])
        got = s.get(t.code)
        assert got is not None and got.category == "Mine" and got.category_source == "manual"


def test_splits_must_add_up() -> None:
    t = txn(amount=1000)
    with Store(":memory:") as s:
        s.add_transactions([t])
        with pytest.raises(StoreError):
            s.set_splits(t.code, [Split("A", 600), Split("B", 300)])
        s.set_splits(t.code, [Split("A", 600), Split("B", 400)])
        got = s.get(t.code)
        assert got is not None and [x.category for x in got.splits] == ["A", "B"]
        s.set_splits(t.code, [])
        got = s.get(t.code)
        assert got is not None and got.splits == ()


def test_unknown_code_errors() -> None:
    with Store(":memory:") as s:
        assert s.set_category("NOPE", "x", "manual") is False
        assert s.set_note("NOPE", "x") is False
        with pytest.raises(StoreError):
            s.set_splits("NOPE", [])


def test_hostile_text_is_stored_verbatim_not_executed() -> None:
    nasty = "x'); DROP TABLE transactions;--"
    t = txn(name=nasty)
    with Store(":memory:") as s:
        s.add_transactions([t])
        got = s.get(t.code)
        assert got is not None and got.name == nasty and s.count() == 1


def test_newer_schema_is_refused(tmp_path: Path) -> None:
    import sqlite3

    db = tmp_path / "f.db"
    con = sqlite3.connect(db)
    con.execute("PRAGMA user_version = 99")
    con.commit()
    con.close()
    with pytest.raises(StoreError):
        Store(db)
