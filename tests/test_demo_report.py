import re
from pathlib import Path

import pytest

from mpesa_ledger.budgets import load_budget
from mpesa_ledger.demo import generate, write_demo
from mpesa_ledger.fees import load_tariff
from mpesa_ledger.ingest import import_file
from mpesa_ledger.integrity import analyse
from mpesa_ledger.models import Transaction, Unparsed
from mpesa_ledger.parser import parse_message
from mpesa_ledger.report import render_report
from mpesa_ledger.store import Store
from mpesa_ledger.summary import summarise_month


def parsed(data) -> list[Transaction]:  # type: ignore[no-untyped-def]
    out = [parse_message(m.body, received_at=m.ts) for m in data.messages]
    return [t for t in out if isinstance(t, Transaction)]


def test_demo_is_deterministic() -> None:
    assert [m.body for m in generate(seed=3).messages] == [
        m.body for m in generate(seed=3).messages
    ]
    assert [m.body for m in generate(seed=3).messages] != [
        m.body for m in generate(seed=4).messages
    ]


def test_demo_data_is_obviously_synthetic() -> None:
    text = " ".join(m.body for m in generate().messages)
    phones = set(re.findall(r"\b0?7\d{8}\b|\b2547\d{8}\b", text))
    assert phones and all(p.replace("254", "0", 1).startswith("070000") for p in phones)
    assert not re.findall(r"\b(?:01|07)(?!0000)\d{8}\b", text)


def test_demo_messages_parse_and_exactly_the_planted_junk_is_unparsed() -> None:
    data = generate()
    results = [parse_message(m.body, received_at=m.ts) for m in data.messages]
    unparsed = [r for r in results if isinstance(r, Unparsed)]
    assert len(unparsed) == 3
    assert {u.reason.split(" (")[0] for u in unparsed} == {
        "not an M-Pesa receipt",
        "unrecognised message format",
    }


def test_gap_detector_finds_exactly_the_dropped_messages() -> None:
    data = generate()
    assert len(data.dropped) == 2
    report = analyse(parsed(data))
    assert len(report.gaps) == 2
    # the net unaccounted amount equals what the dropped messages moved
    from mpesa_ledger.parser import parse_message as pm

    dropped_total = sum(
        abs(t.wallet_delta())
        for t in (pm(m.body, received_at=m.ts) for m in data.dropped)
        if isinstance(t, Transaction)
    )
    assert report.unaccounted_cents == dropped_total
    for gap, gone in zip(report.gaps, sorted(data.dropped, key=lambda m: m.ts), strict=True):
        assert gap.start <= gone.ts <= gap.end


def test_without_dropping_the_demo_chain_is_perfect() -> None:
    data = generate(drop=0)
    rep = analyse(parsed(data))
    assert rep.ok and not rep.inferred_costs


def test_demo_balances_never_go_negative_and_include_fuliza() -> None:
    txns = parsed(generate())
    assert all((t.balance_cents or 0) >= 0 for t in txns)
    kinds = {t.kind.value for t in txns}
    assert {
        "fuliza_draw",
        "fuliza_repay",
        "reversal",
        "withdrawal",
        "business_received",
        "balance",
    } <= kinds


@pytest.mark.parametrize("name", ["messages.xml", "messages.csv", "messages.txt"])
def test_all_three_input_formats_import(tmp_path: Path, name: str) -> None:
    write_demo(tmp_path)
    with Store(":memory:") as s:
        rep = import_file(s, tmp_path / name)
        if name == "messages.txt":
            # plain text carries no SMS timestamps: Fuliza messages cannot be placed in time
            assert any("no timestamp" in r for r in rep.reasons)
        else:
            assert rep.unparsed == 3
        assert rep.new > 120


def test_xml_filters_other_senders(tmp_path: Path) -> None:
    write_demo(tmp_path)
    with Store(":memory:") as s:
        rep = import_file(s, tmp_path / "messages.xml")
    assert rep.messages == len(generate().messages)  # the BANKDEMO message was not read


@pytest.fixture(scope="module")
def report_html(tmp_path_factory: pytest.TempPathFactory) -> str:
    d = tmp_path_factory.mktemp("demo")
    write_demo(d)
    (d / "home").mkdir()
    from mpesa_ledger.cli import main

    assert main(["--home", str(d / "home"), "init"]) == 0
    (d / "home" / "budgets.yaml").write_text((d / "home" / "budgets.example.yaml").read_text())
    (d / "home" / "tariffs.yaml").write_text((d / "home" / "tariffs.example.yaml").read_text())
    with Store(d / "home" / "ledger.db") as s:
        import_file(s, d / "messages.xml")
        txns, unparsed = s.transactions(), s.unparsed()
    summary = summarise_month(
        txns, "2025-03", unparsed=unparsed,
        budget=load_budget(d / "home" / "budgets.yaml"), tariff=load_tariff(d / "home" / "tariffs.yaml"),
    )  # fmt: skip
    return render_report(summary, has_budget=True, synthetic=True)


def test_report_is_self_contained(report_html: str) -> None:
    assert "<script" not in report_html
    assert not re.search(r"(?:src|href)=[\"']?https?:", report_html)
    assert "url(" not in report_html and "@import" not in report_html
    assert "prefers-color-scheme:dark" in report_html and "@media print" in report_html
    assert "Synthetic sample data" in report_html and 'lang="en"' in report_html


def test_report_has_every_section(report_html: str) -> None:
    for needle in ["March 2025", "Where the money went", "Spending by day", "Top payees", "Budgets",
                   "Fees", "Worth a second look", "Repeating payments", "Data quality", "Gaps found"]:  # fmt: skip
        assert needle in report_html, needle
    assert "<table" in report_html and "<rect" in report_html


def test_report_puts_findings_before_the_charts(report_html: str) -> None:
    order = [report_html.index(f'id="{i}"') for i in ("flags", "dq", "cat", "day", "payees")]
    assert order == sorted(order)
    assert "the tool does not guess what" in report_html


def test_report_structure_and_no_pill_badges(report_html: str) -> None:
    assert report_html.count("<h1") == 1 and "<main" in report_html and "<footer" in report_html
    assert 'href="#main"' in report_html and "prefers-reduced-motion" in report_html
    assert "border-radius:999px" not in report_html and "border-radius:99px" not in report_html
    # secondary text never goes below 12px
    sizes = [float(m) for m in re.findall(r"font-size:\.?(\d*\.?\d+)rem", report_html)]
    assert sizes and min(sizes) >= 0.75


def test_report_escapes_untrusted_text() -> None:
    from mpesa_ledger.summary import MonthSummary, Payee

    s = MonthSummary(
        month="2025-03",
        first_day=__import__("datetime").date(2025, 3, 1),
        last_day=__import__("datetime").date(2025, 3, 31),
    )
    s.top_payees = [Payee("<img src=x onerror=alert(1)>", 1, 100)]
    s.categories = [("<script>x</script>", 100)]
    html = render_report(s)
    assert "<img" not in html.lower() and "<script>x" not in html
    assert "&lt;" in html


def test_report_handles_an_empty_month() -> None:
    from datetime import date

    from mpesa_ledger.summary import MonthSummary

    html = render_report(
        MonthSummary(month="2025-02", first_day=date(2025, 2, 1), last_day=date(2025, 2, 28))
    )
    assert "No spending this month" in html and "Nothing unusual" in html


def test_summary_numbers_are_internally_consistent() -> None:
    txns = parsed(generate())
    s = summarise_month(txns, "2025-02")
    assert s.net_cents == s.money_in_cents - s.money_out_cents - s.fees_cents
    assert (
        sum(c for _, c in s.categories) <= s.money_out_cents + 1_000_000
    )  # categories exclude nothing but reversals
    assert len(s.daily_out) == 28
