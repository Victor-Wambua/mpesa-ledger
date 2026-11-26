from pathlib import Path

import pytest

from mpesa_ledger.cli import main

from .samples import PAYBILL, RECEIVED, SENT, TILL


@pytest.fixture
def home(tmp_path: Path) -> Path:
    return tmp_path / "home"


def run(home: Path, *args: str) -> int:
    return main(["--home", str(home), *args])


def seed(home: Path, tmp_path: Path) -> None:
    f = tmp_path / "m.txt"
    f.write_text(f"{RECEIVED}\n\n{SENT}\n\n{PAYBILL}\n\n{TILL}\n", encoding="utf-8")
    assert run(home, "import", str(f)) == 0


def test_end_to_end_flow(home: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert run(home, "init") == 0
    assert (home / "rules.yaml").exists() and not (home / "tariffs.yaml").exists()
    seed(home, tmp_path)
    assert run(home, "categorise") == 0
    out = capsys.readouterr().out
    assert "Food:Groceries" in out and "Utilities:Electricity" in out
    assert run(home, "check") == 0
    assert run(home, "insights") == 0
    out_html = tmp_path / "r.html"
    assert run(home, "report", "--out", str(out_html)) == 0
    assert "March 2025" in out_html.read_text()
    out_csv = tmp_path / "e.csv"
    assert run(home, "export", "--format", "csv", "--out", str(out_csv)) == 0
    for fmt in ("hledger", "beancount"):
        j = tmp_path / f"e.{fmt}"
        assert run(home, "export", "--format", fmt, "--out", str(j)) == 0
        assert "Assets:MPesa" in j.read_text()


def test_manual_category_note_and_split(
    home: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    seed(home, tmp_path)
    assert run(home, "categorise", "--set", "QJK1A2B3C7", "Household") == 0
    assert run(home, "categorise", "--note", "QJK1A2B3C7", "for the party") == 0
    assert run(home, "categorise", "--split", "QJK1A2B3C7", "Food=250", "Party=200") == 0
    assert run(home, "categorise") == 0  # re-running rules keeps the manual category
    j = tmp_path / "j.journal"
    assert run(home, "export", "--format", "hledger", "--out", str(j)) == 0
    text = j.read_text()
    assert "Expenses:Food" in text and "Expenses:Party" in text and "for the party" in text
    capsys.readouterr()
    assert run(home, "categorise", "--split", "QJK1A2B3C7", "Food=1") == 2  # does not add up
    assert "add up" in capsys.readouterr().err


def test_suggest_and_write_learned_rules(
    home: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    lines = "\n\n".join(
        f"QJK1A2B3{i:02d} Confirmed. Ksh{100 + i}.00 paid to TAILOR JOE. on 1{i}/3/25 at 2:30 PM."
        f"New M-PESA balance is Ksh{9000 - i}.00. Transaction cost, Ksh0.00."
        for i in range(1, 5)
    )
    f = tmp_path / "m.txt"
    f.write_text(lines, encoding="utf-8")
    assert run(home, "import", str(f)) == 0
    assert run(home, "categorise", "--suggest") == 0
    assert "tailor joe" in capsys.readouterr().out
    assert run(home, "categorise", "--set", "QJK1A2B301", "Clothing") == 0
    assert run(home, "categorise", "--suggest", "--write") == 0
    assert "Clothing" in (home / "rules.yaml").read_text()
    assert run(home, "categorise") == 0


def test_check_reports_gaps_with_exit_code_1(
    home: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    f = tmp_path / "m.txt"
    f.write_text(f"{RECEIVED}\n\n{TILL}\n", encoding="utf-8")
    run(home, "import", str(f))
    capsys.readouterr()
    assert run(home, "check") == 1
    assert "message missing" in capsys.readouterr().out


def test_errors_are_clean_not_tracebacks(
    home: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run(home, "report") == 2
    assert "ledger is empty" in capsys.readouterr().err
    assert run(home, "import", str(tmp_path / "missing.txt")) == 2
    assert run(home, "budget") == 2
    seed(home, tmp_path)
    assert run(home, "report", "--month", "2020-01") == 2
    with pytest.raises(SystemExit):
        run(home, "report", "--month", "March")


def test_bad_rules_file_is_reported(
    home: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    seed(home, tmp_path)
    (home / "rules.yaml").write_text("rules:\n  - category: x\n")
    assert run(home, "categorise") == 2
    assert "match" in capsys.readouterr().err


def test_demo_then_full_pipeline_with_budget_and_reconcile(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    d = tmp_path / "demo"
    assert main(["demo", "--out", str(d)]) == 0
    h = d / "home"
    assert run(h, "import", str(d / "messages.xml")) == 0
    assert run(h, "categorise") == 0
    capsys.readouterr()
    assert run(h, "budget", "--month", "2025-03") == 0
    assert "Overspent" in capsys.readouterr().out
    assert run(h, "reconcile", str(d / "invoices.csv"), "--out", str(tmp_path / "rec.csv")) == 0
    out = capsys.readouterr().out
    assert "4 matched, 1 partial, 0 overpaid, 2 unmatched" in out
    assert run(h, "insights") == 0
    assert "Could have saved" in capsys.readouterr().out
    # re-importing the same file adds nothing
    assert run(h, "import", str(d / "messages.xml")) == 0
    assert "0 new" in capsys.readouterr().out
