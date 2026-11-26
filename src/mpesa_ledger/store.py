"""SQLite storage. All SQL is parameterised; the database never leaves the machine."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path

from .models import Kind, Split, Transaction, Unparsed

SCHEMA_VERSION = 1

_SCHEMA = """
CREATE TABLE IF NOT EXISTS transactions (
    code TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    ts TEXT NOT NULL,
    amount_cents INTEGER NOT NULL,
    cost_cents INTEGER NOT NULL,
    cost_known INTEGER NOT NULL,
    balance_cents INTEGER,
    account TEXT NOT NULL,
    name TEXT, phone TEXT, paybill TEXT, reference TEXT, agent TEXT, related_code TEXT,
    raw TEXT NOT NULL,
    source TEXT NOT NULL,
    category TEXT,
    category_source TEXT,
    tags TEXT NOT NULL DEFAULT '',
    note TEXT
);
CREATE INDEX IF NOT EXISTS idx_tx_ts ON transactions(ts);
CREATE TABLE IF NOT EXISTS splits (
    code TEXT NOT NULL REFERENCES transactions(code) ON DELETE CASCADE,
    idx INTEGER NOT NULL,
    category TEXT NOT NULL,
    amount_cents INTEGER NOT NULL,
    note TEXT,
    PRIMARY KEY (code, idx)
);
CREATE TABLE IF NOT EXISTS unparsed (
    raw_key TEXT PRIMARY KEY,
    raw TEXT NOT NULL,
    reason TEXT NOT NULL,
    source TEXT NOT NULL,
    received_at TEXT
);
"""

_COLUMNS = (
    "code, kind, ts, amount_cents, cost_cents, cost_known, balance_cents, account, name, phone, "
    "paybill, reference, agent, related_code, raw, source, category, category_source, tags, note"
)


@dataclass(frozen=True, slots=True)
class AddResult:
    new: int = 0
    duplicates: int = 0
    conflicts: int = 0


class StoreError(RuntimeError):
    pass


class Store:
    def __init__(self, path: Path | str) -> None:
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.path)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        version = self.conn.execute("PRAGMA user_version").fetchone()[0]
        if version > SCHEMA_VERSION:
            raise StoreError(f"database schema v{version} is newer than this tool understands")
        self.conn.executescript(_SCHEMA)
        self.conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        self.conn.commit()

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> Store:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    @contextmanager
    def _tx(self) -> Iterator[sqlite3.Connection]:
        try:
            yield self.conn
            self.conn.commit()
        except BaseException:
            self.conn.rollback()
            raise

    # -- writes ----------------------------------------------------------------------

    def add_transactions(self, txns: Iterable[Transaction]) -> tuple[AddResult, list[Unparsed]]:
        """Insert transactions, deduplicating on receipt code.

        A repeated code with identical content is a harmless duplicate. A repeated code
        with *different* content is a conflict: the first copy is kept and the newcomer is
        returned as ``Unparsed`` so a human can look at it.
        """
        new = duplicates = conflicts = 0
        rejected: list[Unparsed] = []
        with self._tx() as conn:
            for t in txns:
                row = conn.execute(
                    "SELECT amount_cents, kind, ts FROM transactions WHERE code = ?", (t.code,)
                ).fetchone()
                if row is None:
                    conn.execute(
                        f"INSERT INTO transactions ({_COLUMNS}) VALUES ({','.join('?' * 20)})",
                        (
                            t.code, t.kind.value, t.ts.isoformat(timespec="minutes"),
                            t.amount_cents, t.cost_cents, int(t.cost_known), t.balance_cents,
                            t.account, t.name, t.phone, t.paybill, t.reference, t.agent,
                            t.related_code, t.raw, t.source, t.category, t.category_source,
                            ",".join(t.tags), t.note,
                        ),
                    )  # fmt: skip
                    new += 1
                elif (
                    row["amount_cents"] == t.amount_cents
                    and row["kind"] == t.kind.value
                    and row["ts"] == t.ts.isoformat(timespec="minutes")
                ):
                    duplicates += 1
                else:
                    conflicts += 1
                    rejected.append(
                        Unparsed(
                            raw=t.raw,
                            reason=f"receipt code {t.code} already stored with different content",
                            source=t.source,
                        )
                    )
        return AddResult(new, duplicates, conflicts), rejected

    def add_unparsed(self, items: Iterable[Unparsed]) -> int:
        added = 0
        with self._tx() as conn:
            for u in items:
                key = " ".join(u.raw.split()).lower() + "|" + u.reason
                cur = conn.execute(
                    "INSERT OR IGNORE INTO unparsed (raw_key, raw, reason, source, received_at) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (
                        key, u.raw, u.reason, u.source,
                        u.received_at.isoformat(timespec="minutes") if u.received_at else None,
                    ),
                )  # fmt: skip
                added += cur.rowcount
        return added

    def set_category(self, code: str, category: str, source: str) -> bool:
        with self._tx() as conn:
            cur = conn.execute(
                "UPDATE transactions SET category = ?, category_source = ? WHERE code = ?",
                (category, source, code),
            )
            return cur.rowcount > 0

    def set_categories(self, updates: Iterable[tuple[str, str | None, tuple[str, ...]]]) -> None:
        """Bulk rule results: (code, category, tags). Only touches non-manual rows."""
        with self._tx() as conn:
            conn.executemany(
                "UPDATE transactions SET category = ?, category_source = ?, tags = ? "
                "WHERE code = ? AND COALESCE(category_source, '') != 'manual'",
                [
                    (cat, "rule" if cat else None, ",".join(tags), code)
                    for code, cat, tags in updates
                ],
            )

    def set_note(self, code: str, note: str | None) -> bool:
        with self._tx() as conn:
            cur = conn.execute("UPDATE transactions SET note = ? WHERE code = ?", (note, code))
            return cur.rowcount > 0

    def set_splits(self, code: str, splits: list[Split]) -> None:
        txn = self.get(code)
        if txn is None:
            raise StoreError(f"no transaction with receipt code {code}")
        if splits and sum(s.amount_cents for s in splits) != txn.amount_cents:
            raise StoreError(
                f"splits add up to {sum(s.amount_cents for s in splits)} cents, "
                f"but the transaction is {txn.amount_cents} cents"
            )
        with self._tx() as conn:
            conn.execute("DELETE FROM splits WHERE code = ?", (code,))
            conn.executemany(
                "INSERT INTO splits (code, idx, category, amount_cents, note) VALUES (?,?,?,?,?)",
                [(code, i, s.category, s.amount_cents, s.note) for i, s in enumerate(splits)],
            )

    # -- reads -----------------------------------------------------------------------

    def _row_to_txn(self, row: sqlite3.Row, splits: dict[str, list[Split]]) -> Transaction:
        return Transaction(
            code=row["code"],
            kind=Kind(row["kind"]),
            ts=datetime.fromisoformat(row["ts"]),
            amount_cents=row["amount_cents"],
            cost_cents=row["cost_cents"],
            cost_known=bool(row["cost_known"]),
            balance_cents=row["balance_cents"],
            account=row["account"],
            name=row["name"],
            phone=row["phone"],
            paybill=row["paybill"],
            reference=row["reference"],
            agent=row["agent"],
            related_code=row["related_code"],
            raw=row["raw"],
            source=row["source"],
            category=row["category"],
            category_source=row["category_source"],
            tags=tuple(t for t in row["tags"].split(",") if t),
            note=row["note"],
            splits=tuple(splits.get(row["code"], ())),
        )

    def _splits(self) -> dict[str, list[Split]]:
        out: dict[str, list[Split]] = {}
        for r in self.conn.execute("SELECT * FROM splits ORDER BY code, idx"):
            out.setdefault(r["code"], []).append(Split(r["category"], r["amount_cents"], r["note"]))
        return out

    def transactions(self) -> list[Transaction]:
        splits = self._splits()
        rows = self.conn.execute(f"SELECT {_COLUMNS} FROM transactions ORDER BY ts, code")
        return [self._row_to_txn(r, splits) for r in rows]

    def get(self, code: str) -> Transaction | None:
        row = self.conn.execute(
            f"SELECT {_COLUMNS} FROM transactions WHERE code = ?", (code,)
        ).fetchone()
        if row is None:
            return None
        return self._row_to_txn(row, self._splits())

    def unparsed(self) -> list[Unparsed]:
        rows = self.conn.execute("SELECT raw, reason, source, received_at FROM unparsed")
        return [
            Unparsed(
                r["raw"],
                r["reason"],
                r["source"],
                datetime.fromisoformat(r["received_at"]) if r["received_at"] else None,
            )
            for r in rows
        ]

    def count(self) -> int:
        return int(self.conn.execute("SELECT COUNT(*) FROM transactions").fetchone()[0])

    def reset_rule_categories(self) -> None:
        with self._tx() as conn:
            conn.execute(
                "UPDATE transactions SET category = NULL, category_source = NULL, tags = '' "
                "WHERE COALESCE(category_source, '') != 'manual'"
            )


def with_category(txn: Transaction, category: str | None) -> Transaction:
    return replace(txn, category=category)
