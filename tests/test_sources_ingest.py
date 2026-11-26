from datetime import datetime
from pathlib import Path

import pytest

from mpesa_ledger.ingest import import_file
from mpesa_ledger.sources import (
    SourceError,
    detect_format,
    epoch_ms_to_eat,
    read_messages,
    split_text_messages,
)
from mpesa_ledger.store import Store

from .samples import FULIZA_DRAW, RECEIVED, SENT, TILL


def test_split_blank_line_separated() -> None:
    assert split_text_messages(f"{RECEIVED}\n\n{SENT}\n") == [RECEIVED, SENT]


def test_split_one_per_line() -> None:
    assert split_text_messages(f"{RECEIVED}\n{SENT}\n{TILL}") == [RECEIVED, SENT, TILL]


def test_split_wrapped_lines_stay_together() -> None:
    wrapped = RECEIVED.replace("from JOHN", "from\nJOHN")
    out = split_text_messages(f"{wrapped}\r\n\r\n{SENT}")
    assert out == [RECEIVED, SENT]


def test_text_file(tmp_path: Path) -> None:
    f = tmp_path / "m.txt"
    f.write_text(f"{RECEIVED}\n\nrandom note\n", encoding="utf-8")
    msgs = list(read_messages(f))
    assert [m.body for m in msgs] == [RECEIVED, "random note"]


XML = """<?xml version='1.0' encoding='UTF-8' standalone='yes' ?>
<smses count="4">
  <sms protocol="0" address="MPESA" date="1741780920000" type="1" body="{body}" read="1" />
  <sms protocol="0" address="MPESA" date="1741780930000" type="2" body="sent by me" />
  <sms protocol="0" address="OTHERBANK" date="1741780940000" type="1" body="not for us" />
  <sms protocol="0" address="MPESA" date="1741780950000" type="1" body="" />
</smses>
"""


def test_xml_keeps_only_received_mpesa_messages_with_timestamps(tmp_path: Path) -> None:
    f = tmp_path / "backup.xml"
    f.write_text(XML.format(body=FULIZA_DRAW.replace("&", "&amp;")), encoding="utf-8")
    msgs = list(read_messages(f))
    assert len(msgs) == 1
    assert msgs[0].body == FULIZA_DRAW
    # 1741780920 s = 2025-03-12 12:02 UTC = 15:02 East Africa Time (UTC+3, no DST)
    assert msgs[0].received_at == datetime(2025, 3, 12, 15, 2)


def test_xml_sender_filter_is_configurable(tmp_path: Path) -> None:
    f = tmp_path / "b.xml"
    f.write_text(XML.format(body="x"), encoding="utf-8")
    assert [m.body for m in read_messages(f, "xml", sender="otherbank")] == ["not for us"]


def test_xml_entity_bomb_is_rejected(tmp_path: Path) -> None:
    f = tmp_path / "bomb.xml"
    f.write_text(
        '<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaaa"><!ENTITY b "&a;&a;&a;&a;">]>'
        '<smses><sms address="MPESA" type="1" body="&b;"/></smses>',
        encoding="utf-8",
    )
    with pytest.raises(SourceError):
        list(read_messages(f))


def test_malformed_xml_is_a_source_error(tmp_path: Path) -> None:
    f = tmp_path / "bad.xml"
    f.write_text("<smses><sms", encoding="utf-8")
    with pytest.raises(SourceError):
        list(read_messages(f))


def test_csv_with_and_without_dates(tmp_path: Path) -> None:
    f = tmp_path / "m.csv"
    f.write_text(
        'address,date,body\nMPESA,2025-03-12 14:42:00,"' + FULIZA_DRAW + '"\n'
        'MPESA,,"' + SENT + '"\nBANK,2025-03-12 14:42:00,"ignore"\n',
        encoding="utf-8",
    )
    msgs = list(read_messages(f))
    assert [m.received_at for m in msgs] == [datetime(2025, 3, 12, 14, 42), None]


def test_csv_needs_a_body_column(tmp_path: Path) -> None:
    f = tmp_path / "m.csv"
    f.write_text("a,b\n1,2\n", encoding="utf-8")
    with pytest.raises(SourceError):
        list(read_messages(f))


def test_missing_file_and_unknown_format(tmp_path: Path) -> None:
    with pytest.raises(SourceError):
        read_messages(tmp_path / "nope.txt")
    f = tmp_path / "x.txt"
    f.write_text("hi")
    with pytest.raises(SourceError):
        read_messages(f, "pdf")


def test_detect_format(tmp_path: Path) -> None:
    assert detect_format(Path("a.XML")) == "xml"
    assert detect_format(Path("a.csv")) == "csv"
    other = tmp_path / "dump.bak"
    other.write_text('<?xml version="1.0"?><smses/>')
    assert detect_format(other) == "xml"


def test_epoch_helper_rejects_nonsense() -> None:
    assert epoch_ms_to_eat("abc") is None
    assert epoch_ms_to_eat("0") is None


def test_import_deduplicates_by_receipt_code(tmp_path: Path) -> None:
    f = tmp_path / "m.txt"
    f.write_text(f"{RECEIVED}\n\n{SENT}\n\n{RECEIVED}\n", encoding="utf-8")
    with Store(":memory:") as store:
        first = import_file(store, f)
        assert (first.messages, first.new, first.duplicates) == (3, 2, 1)
        again = import_file(store, f)
        assert (again.new, again.duplicates) == (0, 3)
        assert store.count() == 2


def test_same_code_different_content_is_kept_aside(tmp_path: Path) -> None:
    f = tmp_path / "m.txt"
    f.write_text(f"{SENT}\n\n{SENT.replace('Ksh500.00', 'Ksh900.00')}\n", encoding="utf-8")
    with Store(":memory:") as store:
        rep = import_file(store, f)
        assert rep.conflicts == 1 and rep.unparsed == 1
        assert store.count() == 1
        assert "different content" in store.unparsed()[0].reason


def test_unparsed_are_stored_once_with_reason(tmp_path: Path) -> None:
    f = tmp_path / "m.txt"
    f.write_text("hello there\n\nhello there\n", encoding="utf-8")
    with Store(":memory:") as store:
        import_file(store, f)
        import_file(store, f)
        assert len(store.unparsed()) == 1
        assert store.unparsed()[0].reason.startswith("not an M-Pesa")
