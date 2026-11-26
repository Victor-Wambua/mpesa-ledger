"""Every example in docs/FORMATS.md must parse: the documentation cannot drift from the code."""

import re
from datetime import datetime
from pathlib import Path

from mpesa_ledger.models import Transaction
from mpesa_ledger.parser import parse_message

DOC = Path(__file__).resolve().parents[1] / "docs" / "FORMATS.md"


def test_every_documented_example_parses() -> None:
    text = DOC.read_text(encoding="utf-8")
    examples = [
        line
        for block in re.findall(r"```\n(.*?)```", text, re.S)
        for line in block.splitlines()
        if re.match(r"^[A-Z0-9]{10} Confirmed", line)
    ]
    assert len(examples) >= 13
    for line in examples:
        result = parse_message(line, received_at=datetime(2025, 3, 14, 16, 5))
        assert isinstance(result, Transaction), (line, result)
