"""Command-line interface: ``mpesa-ledger <command>``."""

from __future__ import annotations

import argparse
import os
import re
import sys
from collections import Counter
from collections.abc import Sequence
from pathlib import Path

from rich.console import Console
from rich.table import Table

from . import __version__
from .anomalies import detect_anomalies
from .budgets import BudgetError, budget_status, load_budget
from .categorise import (
    RuleError,
    apply_rules,
    default_rules_text,
    load_rules,
    suggest_rules,
)
from .demo import write_demo
from .export import build_journal, check_journal, write_csv
from .fees import TariffError, analyse_fees, load_tariff
from .ingest import ImportReport, import_file
from .integrity import analyse
from .models import Split
from .money import MoneyError, kes, parse_amount
from .reconcile import (
    DEFAULT_MIN_CONFIDENCE,
    InvoiceError,
    load_invoices,
    reconcile,
    write_report_csv,
)
from .recurring import detect_recurring
from .report import render_report
from .sources import SourceError
from .store import Store, StoreError
from .summary import (
    available_months,
    default_summary_month,
    ledger_paths,
    spend_by_category,
    summarise_month,
)

_MONTH = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")
_DOMAIN_ERRORS = (
    SourceError,
    RuleError,
    BudgetError,
    TariffError,
    InvoiceError,
    StoreError,
    MoneyError,
)


def _month(value: str) -> str:
    if not _MONTH.match(value):
        raise argparse.ArgumentTypeError("month must look like 2025-03")
    return value


def build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "--home",
        type=Path,
        default=argparse.SUPPRESS,
        help="ledger folder (database, rules, budgets); default $MPESA_LEDGER_HOME or ./mpesa-ledger-data",
    )
    parser = argparse.ArgumentParser(
        prog="mpesa-ledger",
        description="A private, local-first ledger built from M-Pesa SMS receipts. Nothing leaves this machine.",
        parents=[common],
    )
    parser.add_argument("--version", action="version", version=f"mpesa-ledger {__version__}")
    sub = parser.add_subparsers(dest="command", required=True, metavar="command")

    def add(name: str, help_: str) -> argparse.ArgumentParser:
        return sub.add_parser(name, help=help_, description=help_, parents=[common])

    add("init", "create the ledger folder with editable rules and example config")

    p = add("import", "import messages from a text file, SMS Backup & Restore XML, or CSV")
    p.add_argument("paths", nargs="+", type=Path)
    p.add_argument("--format", choices=["auto", "text", "xml", "csv"], default="auto")
    p.add_argument("--sender", default="MPESA", help="XML only: sender address to keep")

    p = add("categorise", "apply category rules; suggest rules; set categories, splits, notes")
    p.add_argument("--suggest", action="store_true", help="propose rules for frequent payees")
    p.add_argument("--min-count", type=int, default=3)
    p.add_argument(
        "--write", action="store_true", help="with --suggest: append learned rules to rules.yaml"
    )
    p.add_argument("--set", nargs=2, metavar=("CODE", "CATEGORY"), help="set a category by hand")
    p.add_argument("--note", nargs=2, metavar=("CODE", "TEXT"), help="attach a note")
    p.add_argument(
        "--split", nargs="+", metavar="CODE|CATEGORY=AMOUNT",
        help="split one transaction: CODE Food=500 Transport=250.50",
    )  # fmt: skip

    p = add("budget", "show budget progress for a month")
    p.add_argument("--month", type=_month)

    p = add("check", "integrity (missing messages), anomalies, unparsed messages")
    p.add_argument("--show-unparsed", action="store_true")

    p = add("insights", "recurring payments and transaction-cost analysis")

    p = add("report", "write the self-contained HTML monthly report")
    p.add_argument("--month", type=_month)
    p.add_argument("--out", type=Path, default=Path("report.html"))
    p.add_argument("--synthetic", action="store_true", help="label the report as sample data")
    p.add_argument("--title")

    p = add("reconcile", "match incoming payments to a CSV of invoices")
    p.add_argument("invoices", type=Path)
    p.add_argument("--min-confidence", type=float, default=DEFAULT_MIN_CONFIDENCE)
    p.add_argument("--out", type=Path, help="write the result as CSV")

    p = add("export", "export CSV or an hledger/beancount journal")
    p.add_argument("--format", choices=["csv", "hledger", "beancount"], required=True)
    p.add_argument("--out", type=Path, required=True)

    p = sub.add_parser(
        "demo",
        help="write synthetic sample messages",
        description="Write synthetic sample data (fake names, numbers and amounts).",
    )
    p.add_argument("--out", type=Path, default=Path("demo-data"))
    p.add_argument("--seed", type=int, default=8)
    return parser


class App:
    def __init__(self, home: Path, console: Console) -> None:
        self.home = home
        self.paths = ledger_paths(home)
        self.console = console

    def store(self) -> Store:
        return Store(self.paths["db"])

    def info(self, text: str) -> None:
        self.console.print(text)

    def warn(self, text: str) -> None:
        self.console.print(f"[yellow]{text}[/yellow]")

    # -- commands --------------------------------------------------------------------------

    def init(self, _args: argparse.Namespace) -> int:
        from importlib import resources

        self.home.mkdir(parents=True, exist_ok=True)
        data = resources.files("mpesa_ledger").joinpath("data")
        targets = {
            "rules.yaml": default_rules_text(),
            "budgets.example.yaml": data.joinpath("budgets.example.yaml").read_text("utf-8"),
            "tariffs.example.yaml": data.joinpath("tariffs.example.yaml").read_text("utf-8"),
        }
        for name, text in targets.items():
            dest = self.home / name
            if dest.exists():
                self.info(f"kept existing {dest}")
            else:
                dest.write_text(text, encoding="utf-8")
                self.info(f"wrote {dest}")
        self.info(
            "Rename budgets.example.yaml to budgets.yaml (and tariffs.example.yaml to tariffs.yaml, "
            "after replacing the example numbers) to switch them on."
        )
        return 0

    def import_(self, args: argparse.Namespace) -> int:
        total = ImportReport()
        with self.store() as store:
            for path in args.paths:
                rep = import_file(store, path, args.format, args.sender)
                self.info(
                    f"{path.name}: {rep.messages} messages, {rep.new} new, {rep.duplicates} duplicates, "
                    f"{rep.unparsed} unparsed"
                )
                total.merge(rep)
            count = store.count()
        if total.conflicts:
            self.warn(
                f"{total.conflicts} message(s) reused a receipt code with different content; kept the first."
            )
        if total.reasons:
            table = Table(
                title="Unparsed messages (set aside, never guessed)", title_justify="left"
            )
            table.add_column("Reason")
            table.add_column("Count", justify="right")
            for reason, n in total.reasons.most_common():
                table.add_row(reason, str(n))
            self.console.print(table)
        self.info(f"Ledger now holds {count} transactions. Next: mpesa-ledger categorise")
        return 0

    def categorise(self, args: argparse.Namespace) -> int:
        with self.store() as store:
            if args.set:
                code, category = args.set
                if not store.set_category(code, category, "manual"):
                    raise StoreError(f"no transaction with receipt code {code}")
                self.info(f"{code} -> {category} (manual)")
            if args.note:
                if not store.set_note(args.note[0], args.note[1]):
                    raise StoreError(f"no transaction with receipt code {args.note[0]}")
                self.info(f"note saved on {args.note[0]}")
            if args.split:
                code, *parts = args.split
                splits: list[Split] = []
                for part in parts:
                    cat, sep, amount = part.partition("=")
                    if not sep or not cat:
                        raise StoreError(f"split {part!r} must look like Category=Amount")
                    splits.append(Split(cat, parse_amount(amount)))
                store.set_splits(code, splits)
                self.info(f"{code} split into {len(splits)} categories")
            if args.set or args.note or args.split:
                return 0
            rules = load_rules(self.paths["rules"])
            store.set_categories(apply_rules(store.transactions(), rules))
            txns = store.transactions()
            cats = Counter(t.category or "Uncategorised" for t in txns)
            self.info(f"Applied {len(rules)} rules to {len(txns)} transactions.")
            table = Table(title="Categories", title_justify="left")
            table.add_column("Category")
            table.add_column("Transactions", justify="right")
            for cat, n in cats.most_common():
                table.add_row(cat, str(n))
            self.console.print(table)
            if args.suggest:
                return self._suggest(txns, args)
        return 0

    def _suggest(self, txns: list, args: argparse.Namespace) -> int:  # type: ignore[type-arg]
        suggestions = suggest_rules(txns, args.min_count)
        if not suggestions:
            self.info("No suggestions: every frequent payee already has a category.")
            return 0
        self.info("\nSuggested rules (paste into rules.yaml under `rules:`):\n")
        learned = [s for s in suggestions if s.category]
        for s in suggestions:
            self.console.print(s.to_yaml(), markup=False, highlight=False)
        if args.write and learned:
            path = self.paths["rules"]
            if not path.exists():
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(default_rules_text(), encoding="utf-8")
            with path.open("a", encoding="utf-8") as handle:
                handle.write("\n  # learned from your manual categorisations\n")
                for s in learned:
                    handle.write(s.to_yaml() + "\n")
            self.info(
                f"\nAppended {len(learned)} learned rule(s) to {path}. Run categorise again to apply."
            )
        elif args.write:
            self.info(
                "\nNothing to write: only suggestions with a category you chose by hand are written."
            )
        return 0

    def _months(self, store: Store, month: str | None) -> tuple[list, str]:  # type: ignore[type-arg]
        txns = store.transactions()
        chosen = month or default_summary_month(txns)
        if chosen is None:
            raise StoreError("the ledger is empty; import some messages first")
        if chosen not in available_months(txns):
            raise StoreError(
                f"no transactions in {chosen}; available: {', '.join(available_months(txns))}"
            )
        return txns, chosen

    def budget(self, args: argparse.Namespace) -> int:
        budget = load_budget(self.paths["budgets"])
        if budget is None:
            raise BudgetError(
                f"no budgets file at {self.paths['budgets']} (see budgets.example.yaml)"
            )
        with self.store() as store:
            txns, month = self._months(store, args.month)
        in_month = [t for t in txns if f"{t.ts:%Y-%m}" == month]
        spent = spend_by_category(in_month, {t.code: t for t in txns})
        lines = budget_status(budget, month, spent)
        table = Table(title=f"Budgets, {month}", title_justify="left")
        for col, right in (
            ("Category", False),
            ("Spent", True),
            ("Budget", True),
            ("Used", True),
            ("Status", False),
        ):
            table.add_column(col, justify="right" if right else "left")
        styles = {"ok": "green", "warn": "yellow", "over": "bold red"}
        for ln in lines:
            table.add_row(
                ln.category, kes(ln.spent_cents), kes(ln.limit_cents), f"{ln.fraction:.0%}",
                f"[{styles[ln.status]}]{ln.status.upper()}[/]",
            )  # fmt: skip
        self.console.print(table)
        for ln in lines:
            if ln.status == "over":
                self.warn(f"Overspent: {ln.category} by {kes(-ln.remaining_cents)}")
        return 0

    def check(self, args: argparse.Namespace) -> int:
        with self.store() as store:
            txns = store.transactions()
            unparsed = store.unparsed()
        if not txns:
            raise StoreError("the ledger is empty; import some messages first")
        report = analyse(txns)
        self.info(
            f"{len(txns)} transactions; {report.checked} balance-checked, "
            f"{len(report.gaps)} gap(s), {len(unparsed)} unparsed."
        )
        for gap in report.gaps:
            self.warn("GAP  " + gap.describe())
        if not report.gaps:
            self.info("[green]Balance chain is continuous.[/green]")
        if report.inferred_costs:
            self.info(
                f"{len(report.inferred_costs)} transaction cost(s) were inferred from balances."
            )
        recurring = frozenset(
            r.label for r in detect_recurring(report.ordered) if r.direction == "out"
        )
        flags = detect_anomalies(report.ordered, recurring_labels=recurring)
        if flags:
            table = Table(title="Flagged", title_justify="left")
            for col in ("When", "Payee", "Amount", "Why"):
                table.add_column(col)
            for f in flags:
                table.add_row(f"{f.ts:%d %b %H:%M}", f.label, kes(f.amount_cents), f.reason)
            self.console.print(table)
        if args.show_unparsed:
            for u in unparsed:
                self.console.print(f"- {u.reason}: {u.raw}", markup=False, highlight=False)
        return 1 if report.gaps else 0

    def insights(self, _args: argparse.Namespace) -> int:
        tariff = load_tariff(self.paths["tariffs"])
        with self.store() as store:
            txns = store.transactions()
        if not txns:
            raise StoreError("the ledger is empty; import some messages first")
        report = analyse(txns)
        rec = detect_recurring(report.ordered)
        table = Table(title="Repeating payments", title_justify="left")
        for col in ("Who", "Dir", "Every", "Typical", "Times", "Next expected"):
            table.add_column(col)
        for r in rec:
            table.add_row(
                r.label, r.direction, r.period,
                kes(r.typical_cents) + ("" if r.amount_stable else " (varies)"),
                str(r.count), f"{r.next_expected:%d %b %Y}",
            )  # fmt: skip
        self.console.print(table)
        fees = analyse_fees(report.ordered, report.inferred_costs, tariff)
        ft = Table(title="Transaction costs by month", title_justify="left")
        ft.add_column("Month")
        ft.add_column("Paid", justify="right")
        for m, c in fees.by_month.items():
            ft.add_row(m, kes(c, always_decimals=True))
        self.console.print(ft)
        self.info(
            f"Total: {kes(fees.total_cents, always_decimals=True)} ({fees.percent_of_sent:.1f}% of money sent)."
        )
        if tariff is None:
            self.info(
                "Batching estimate off: add a tariffs.yaml of your own (see tariffs.example.yaml)."
            )
        elif fees.batching:
            from .fees import BATCH_ASSUMPTION

            self.info(
                f"Could have saved about {kes(fees.saving_cents, always_decimals=True)} by combining same-day sends:"
            )
            for g in fees.batching:
                self.info(
                    f"  {g.day} {g.label}: {g.sends} sends, paid {kes(g.paid_cents)}, one send {kes(g.combined_cents)}"
                )
            self.info(f"Assumption: {BATCH_ASSUMPTION}")
        else:
            self.info("No same-day repeat sends to one person: nothing to combine.")
        return 0

    def report(self, args: argparse.Namespace) -> int:
        budget = load_budget(self.paths["budgets"])
        tariff = load_tariff(self.paths["tariffs"])
        with self.store() as store:
            txns, month = self._months(store, args.month)
            unparsed = store.unparsed()
        summary = summarise_month(txns, month, unparsed=unparsed, budget=budget, tariff=tariff)
        html = render_report(
            summary, has_budget=budget is not None, synthetic=args.synthetic, title=args.title
        )
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(html, encoding="utf-8")
        self.info(f"Wrote {args.out} for {month} ({len(html) // 1024} KB, self-contained).")
        return 0

    def reconcile(self, args: argparse.Namespace) -> int:
        invoices = load_invoices(args.invoices)
        with self.store() as store:
            txns = store.transactions()
        result = reconcile(invoices, txns, args.min_confidence)
        table = Table(title="Invoice reconciliation", title_justify="left")
        for col, right in (
            ("Invoice", False),
            ("Customer", False),
            ("Amount", True),
            ("Paid", True),
            ("Status", False),
            ("Confidence", True),
            ("Payments", False),
        ):
            table.add_column(col, justify="right" if right else "left")
        styles = {"matched": "green", "partial": "yellow", "overpaid": "yellow", "unmatched": "red"}
        for r in result.results:
            table.add_row(
                r.invoice.ref, r.invoice.customer, kes(r.invoice.amount_cents), kes(r.paid_cents),
                f"[{styles[r.status]}]{r.status}[/]", f"{r.confidence:.2f}" if r.pairings else "-",
                ", ".join(p.payment.code for p in r.pairings),
            )  # fmt: skip
        self.console.print(table)
        self.info(
            f"{result.count('matched')} matched, {result.count('partial')} partial, "
            f"{result.count('overpaid')} overpaid, {result.count('unmatched')} unmatched; "
            f"{len(result.unmatched_payments)} incoming payment(s) not linked to any invoice."
        )
        for t in result.unmatched_payments[-5:]:
            self.info(f"  unlinked: {t.ts:%d %b} {t.counterparty} {kes(t.amount_cents)} {t.code}")
        if args.out:
            write_report_csv(result, args.out)
            self.info(f"Wrote {args.out}")
        return 0

    def export(self, args: argparse.Namespace) -> int:
        with self.store() as store:
            txns = store.transactions()
        if not txns:
            raise StoreError("the ledger is empty; import some messages first")
        args.out.parent.mkdir(parents=True, exist_ok=True)
        if args.format == "csv":
            n = write_csv(txns, args.out)
            self.info(f"Wrote {n} rows to {args.out}")
            return 0
        text = build_journal(txns, args.format)
        check = check_journal(text, args.format)
        args.out.write_text(text, encoding="utf-8")
        status = "balanced" if check.ok else f"{len(check.errors)} problem(s)"
        self.info(f"Wrote {check.entries} entries to {args.out} (own checker: {status}).")
        for err in check.errors[:5]:
            self.warn(err)
        return 0 if check.ok else 1


def _write_demo(args: argparse.Namespace, console: Console) -> int:
    data = write_demo(args.out, seed=args.seed)
    home = args.out / "home"
    home.mkdir(parents=True, exist_ok=True)
    from importlib import resources

    res = resources.files("mpesa_ledger").joinpath("data")
    (home / "budgets.yaml").write_text(
        res.joinpath("budgets.example.yaml").read_text("utf-8"), encoding="utf-8"
    )
    (home / "tariffs.yaml").write_text(
        res.joinpath("tariffs.example.yaml").read_text("utf-8"), encoding="utf-8"
    )
    console.print(
        f"Wrote {len(data.messages)} synthetic messages (xml, csv, txt), invoices.csv and a demo "
        f"ledger home to {args.out}/"
    )
    console.print(
        f"Removed {len(data.dropped)} message(s) on purpose so the gap detector has something to find."
    )
    console.print(f"Try: mpesa-ledger --home {home} import {args.out}/messages.xml")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    console = Console(file=sys.stdout, highlight=False, width=None if sys.stdout.isatty() else 110)
    args = build_parser().parse_args(argv)
    try:
        if args.command == "demo":
            return _write_demo(args, console)
        home = getattr(args, "home", None) or Path(
            os.environ.get("MPESA_LEDGER_HOME", "mpesa-ledger-data")
        )
        app = App(Path(home), console)
        handler = {
            "init": app.init, "import": app.import_, "categorise": app.categorise,
            "budget": app.budget, "check": app.check, "insights": app.insights,
            "report": app.report, "reconcile": app.reconcile, "export": app.export,
        }[args.command]  # fmt: skip
        return handler(args)
    except _DOMAIN_ERRORS as exc:
        Console(file=sys.stderr, highlight=False).print(f"error: {exc}", markup=False)
        return 2


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
