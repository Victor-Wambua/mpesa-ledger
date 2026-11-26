"""Readers for the three supported input sources.

All readers yield ``RawMessage`` objects and do no parsing of the receipts themselves.
"""

from __future__ import annotations

import csv
import re
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

from defusedxml import DefusedXmlException
from defusedxml import ElementTree as SafeET

# Kenya observes no daylight saving, so a fixed offset is exact. Naive datetimes
# elsewhere in the package mean "East Africa wall-clock time".
EAT = timezone(timedelta(hours=3), "EAT")

_CODE_START = re.compile(r"^[A-Z0-9]{10}\s+Confirmed", re.I)


class SourceError(ValueError):
    """The input file could not be read in the claimed format."""


@dataclass(frozen=True, slots=True)
class RawMessage:
    body: str
    received_at: datetime | None = None
    source: str = ""


def detect_format(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix == ".xml":
        return "xml"
    if suffix == ".csv":
        return "csv"
    if suffix in {".txt", ".text", ""}:
        return "text"
    head = path.read_text(encoding="utf-8", errors="replace")[:512].lstrip()
    if head.startswith("<?xml") or head.startswith("<smses"):
        return "xml"
    return "text"


def split_text_messages(text: str) -> list[str]:
    """Split pasted text into messages.

    Messages are separated by blank lines. Inside a block, a line that itself starts
    with a receipt code ("ABC1234567 Confirmed") begins a new message, so a file with
    one message per line works too. Wrapped lines stay attached to their message.
    """
    messages: list[str] = []
    for block in re.split(r"\n\s*\n", text.replace("\r\n", "\n").replace("\r", "\n")):
        current: list[str] = []
        for line in block.split("\n"):
            stripped = line.strip()
            if not stripped:
                continue
            if current and _CODE_START.match(stripped):
                messages.append(" ".join(current))
                current = []
            current.append(stripped)
        if current:
            messages.append(" ".join(current))
    return messages


def read_text(path: Path) -> Iterator[RawMessage]:
    text = path.read_text(encoding="utf-8", errors="replace")
    for body in split_text_messages(text):
        yield RawMessage(body=body, source=path.name)


def epoch_ms_to_eat(value: str) -> datetime | None:
    try:
        millis = int(value)
    except ValueError:
        return None
    if millis <= 0:
        return None
    moment = datetime.fromtimestamp(millis / 1000, tz=UTC).astimezone(EAT)
    return moment.replace(tzinfo=None, second=0, microsecond=0)


def read_xml(path: Path, sender: str = "MPESA") -> Iterator[RawMessage]:
    """Read an Android "SMS Backup & Restore"-style XML export.

    Shaped from the publicly documented structure: a ``<smses>`` root holding ``<sms>``
    elements with ``address``, ``date`` (epoch milliseconds), ``type`` (1 = received)
    and ``body`` attributes. Only received messages whose address contains ``sender``
    (case-insensitive) are returned.
    """
    wanted = sender.lower()
    try:
        for _event, elem in SafeET.iterparse(str(path), events=("end",)):
            if elem.tag != "sms":
                continue
            address = (elem.get("address") or "").lower()
            msg_type = elem.get("type")
            body = elem.get("body")
            if body and msg_type in (None, "1") and wanted in address:
                yield RawMessage(
                    body=body,
                    received_at=epoch_ms_to_eat(elem.get("date") or ""),
                    source=path.name,
                )
            elem.clear()
    except SafeET.ParseError as exc:
        raise SourceError(f"{path.name} is not valid XML: {exc}") from exc
    except DefusedXmlException as exc:
        raise SourceError(f"{path.name} was rejected as unsafe XML: {exc}") from exc


_BODY_HEADERS = ("body", "message", "text", "sms")
_DATE_HEADERS = ("date", "received", "received_at", "timestamp", "time")
_SENDER_HEADERS = ("address", "sender", "from")
_DATE_FORMATS = ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M:%S", "%d/%m/%Y %H:%M")


def parse_csv_date(value: str) -> datetime | None:
    value = value.strip()
    if not value:
        return None
    if value.isdigit():
        return epoch_ms_to_eat(value) if len(value) >= 12 else None
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(value, fmt)
        except ValueError:
            continue
    try:
        moment = datetime.fromisoformat(value)
    except ValueError:
        return None
    if moment.tzinfo is not None:
        moment = moment.astimezone(EAT).replace(tzinfo=None)
    return moment


def read_csv(path: Path) -> Iterator[RawMessage]:
    """CSV with a header row. Needs a body column; a date column is optional."""
    with path.open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        fields = {(name or "").strip().lower(): name for name in (reader.fieldnames or [])}
        body_col = next((fields[h] for h in _BODY_HEADERS if h in fields), None)
        if body_col is None:
            raise SourceError(
                f"{path.name}: CSV needs a header with one of {', '.join(_BODY_HEADERS)}"
            )
        date_col = next((fields[h] for h in _DATE_HEADERS if h in fields), None)
        sender_col = next((fields[h] for h in _SENDER_HEADERS if h in fields), None)
        for row in reader:
            body = (row.get(body_col) or "").strip()
            if not body:
                continue
            if sender_col and "mpesa" not in (row.get(sender_col) or "").lower().replace("-", ""):
                continue
            received = parse_csv_date(row.get(date_col) or "") if date_col else None
            yield RawMessage(body=body, received_at=received, source=path.name)


def read_messages(path: Path, fmt: str = "auto", sender: str = "MPESA") -> Iterator[RawMessage]:
    if not path.is_file():
        raise SourceError(f"no such file: {path}")
    chosen = detect_format(path) if fmt == "auto" else fmt
    if chosen == "xml":
        return read_xml(path, sender)
    if chosen == "csv":
        return read_csv(path)
    if chosen == "text":
        return read_text(path)
    raise SourceError(f"unknown format: {fmt}")
