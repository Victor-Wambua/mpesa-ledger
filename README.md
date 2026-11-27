# mpesa-ledger

**A private, local-first ledger built from your M-Pesa SMS receipts.** Categorised spending,
budgets, a balance check that finds missing messages, and a calm monthly report. Nothing
leaves your machine.

[![CI](https://github.com/Victor-Wambua/mpesa-ledger/actions/workflows/ci.yml/badge.svg)](https://github.com/Victor-Wambua/mpesa-ledger/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
![Python 3.12](https://img.shields.io/badge/python-3.12-3776AB?logo=python&logoColor=white)
![SQLite](https://img.shields.io/badge/storage-SQLite-003B57?logo=sqlite&logoColor=white)

**[Live sample report](https://victor-wambua.github.io/mpesa-ledger/)** (synthetic data)

![Monthly report, light mode](docs/screenshots/report-light.png)

> **Status:** portfolio build. Runs locally; all sample data is synthetic. The message
> formats are modelled from public examples and have not been checked against a real
> phone's archive (see [Limitations](#status-and-roadmap)). An independent open-source
> tool, not affiliated with any mobile-money provider.

## The problem

For most people in Kenya, M-Pesa is the bank. The only record of it is hundreds of SMS
messages. Working out where a month went, or reconciling a small business's payments
against its invoices, means scrolling a phone. A missing message silently breaks every
total you build from it, and the data is about as private as data gets.

## What it does

- **Parses 12 message types** (received, sent, Pay Bill, Buy Goods/till, withdrawal, deposit,
  airtime, reversal, balance, Fuliza draw and repayment, business receipts). Each format is
  documented with its synthetic source example in [docs/FORMATS.md](docs/FORMATS.md).
- **Never guesses.** A message it cannot read goes to an *unparsed* bucket with a reason.
  Amounts are integer cents, dates are calendar-checked.
- **Finds missing messages.** Every receipt states the balance after it, so the tool checks
  that each balance follows from the one before and reports the gap: the window, and the
  net amount unaccounted for.
- **Categorises** with a YAML rules file you own (match on name, regex, paybill number,
  kind, amount; priorities and stop flags). It learns: `categorise --suggest` proposes
  rules for frequent payees, pre-filled from categories you set by hand. Splits and notes
  are supported.
- **Budgets** per category and month with overspend warnings.
- **Spots patterns:** recurring payments (rent, subscriptions, chama contributions) from
  timing, and flags for duplicate payments, unusually large ones, and new payee plus large.
- **Fees insight:** transaction costs per month, plus a "could have saved" estimate for
  same-day repeat sends. The estimate uses a tariff file *you* supply; the repo ships no
  charge table it cannot verify.
- **Reconciles invoices** (small business): matches incoming payments by reference, amount
  and fuzzy payer name, and reports matched, partial, overpaid and unmatched with a
  confidence score and a CSV export.
- **Exports** CSV and balanced hledger or beancount journals. Missing messages appear in
  the journal as an explicit "Unaccounted" entry rather than being hidden.
- **One-file HTML report**: inline CSS and SVG, no scripts, fonts or images, dark-mode aware,
  print-friendly. Findings (flags, balance gaps) come first, then tables for the numbers.

| Report, dark mode | Report, phone width |
| --- | --- |
| ![Dark](docs/screenshots/report-dark.png) | ![Mobile](docs/screenshots/report-mobile.png) |

![Import, categorise and integrity check in the terminal](docs/screenshots/terminal-check.png)

![Invoice reconciliation and budgets in the terminal](docs/screenshots/terminal-reconcile.png)

### Report design notes

- Findings first: "Worth a second look" and "Data quality" sit directly under the summary.
- Ruled sections and real tables (right-aligned tabular figures) instead of boxed cards; every
  chart has a table or caption with the same numbers, and the daily chart a day-by-day table.
- Plain text labels instead of coloured badges; over-budget, In/Out and gap labels are words,
  so nothing depends on colour. One accent colour for findings.
- Secondary text is at least 12px, body text 16px; layout holds at 320px width and 200% zoom.
- Skip link, one `h1`, landmarks, light and dark themes, and a print stylesheet (black on white,
  rows and sections kept together). Not tested with a screen reader.

## Quick start

Needs [uv](https://docs.astral.sh/uv/) and Python 3.12 (uv fetches it if missing).

```bash
git clone https://github.com/Victor-Wambua/mpesa-ledger.git
cd mpesa-ledger
uv sync

# 1. write synthetic sample messages (XML backup, CSV, text) plus invoices
uv run mpesa-ledger demo --out demo-data

# 2. import, categorise, and build the report
uv run mpesa-ledger --home demo-data/home import demo-data/messages.xml
uv run mpesa-ledger --home demo-data/home categorise
uv run mpesa-ledger --home demo-data/home report --month 2025-02 --synthetic --out demo-data/report.html
open demo-data/report.html        # macOS; use xdg-open on Linux

# 3. try the rest
uv run mpesa-ledger --home demo-data/home check                              # gaps, flags
uv run mpesa-ledger --home demo-data/home budget --month 2025-02
uv run mpesa-ledger --home demo-data/home insights                           # recurring, fees
uv run mpesa-ledger --home demo-data/home reconcile demo-data/invoices.csv --out reconcile.csv
uv run mpesa-ledger --home demo-data/home export --format hledger --out ledger.journal
```

`make demo` runs step 1 and 2 in one go. The demo deliberately removes two messages and
adds three unreadable ones, so `check` has something to find.

### With your own messages

```bash
uv run mpesa-ledger init                      # creates ./mpesa-ledger-data with editable rules
uv run mpesa-ledger import my-backup.xml      # SMS Backup & Restore XML, a CSV, or a .txt of pasted messages
uv run mpesa-ledger categorise --suggest      # then edit mpesa-ledger-data/rules.yaml
uv run mpesa-ledger report
```

Copy `budgets.example.yaml` to `budgets.yaml` to switch budgets on. Do the same with
`tariffs.example.yaml`, **after replacing its numbers with the current published charges**:
the shipped numbers are illustrative and not real tariffs. Everything lives in one folder
(`--home`, or `$MPESA_LEDGER_HOME`) and nothing is sent anywhere.

## How it works

```mermaid
flowchart LR
  A[Text / XML / CSV] --> B[Parser]
  B -->|readable| C[(SQLite)]
  B -->|unreadable + reason| U[Unparsed bucket]
  C --> D[Integrity check<br/>balance continuity]
  C --> E[Categoriser<br/>YAML rules]
  D --> F[Gaps, inferred costs]
  E --> G[Budgets, recurring,<br/>anomalies, fees]
  F --> H[HTML report]
  G --> H
  C --> I[Reconcile invoices]
  C --> J[CSV / hledger / beancount]
  F --> J
```

Key decisions (details in [docs/CASE-STUDY.md](docs/CASE-STUDY.md)):

- **Unparsed bucket plus integrity check beats best-effort parsing.** For money, a wrong
  number is worse than a visible hole, and the balances tell you where the holes are.
- **Integer cents everywhere.** `Decimal` at the edges, never floats.
- **Privacy by architecture.** No network code exists. A test blocks sockets and runs the
  whole pipeline, and another asserts the source imports no network module.
- **Unknown costs are inferred, not assumed.** A missing "Transaction cost" is recorded as
  unknown; the balance difference can fill it in, within a configurable sanity cap.
- **Tariffs are configuration, not code.**

## Testing

```bash
uv run pytest                  # tests
uv run ruff check . && uv run ruff format --check .
uv run mypy                    # strict
```

**237 tests, all passing; 97% line coverage** (measured with `pytest-cov`, see CI). Covered:
every message format (positive), garbage and negative inputs, amount and date edge cases
(separators, `KES` vs `Ksh`, timezone-less datetimes), XML entity-bomb rejection, balance
continuity and gap detection (including same-minute Fuliza ordering), categoriser
priorities and stop flags, dedupe, reconcile scenarios, CSV formula-injection, Hypothesis
property tests that generated journals always balance and that their wallet total equals the
last receipt's balance even with messages removed, an end-to-end CLI run, and the
no-network test. Every example in `docs/FORMATS.md` is itself a test.

hledger and beancount are **not** installed in the build environment, so journals are
validated by this repo's own checker (balanced entries, valid accounts, beancount `open`
directives), not by `hledger` or `bean-check`. Run those on your export if you have them.

## Project layout

```
src/mpesa_ledger/
  parser.py       message formats -> Transaction | Unparsed
  sources.py      text, SMS Backup & Restore XML (defusedxml), CSV readers
  store.py        SQLite (parameterised SQL), dedupe by receipt code
  integrity.py    balance-continuity check, gap detection, cost inference
  categorise.py   YAML rules, priorities, stop flags, suggestions
  budgets.py  recurring.py  anomalies.py  fees.py  summary.py
  reconcile.py    invoice matching and report
  export.py       CSV, hledger, beancount, journal checker
  report.py       self-contained HTML report
  demo.py         synthetic message generator
  cli.py          mpesa-ledger command
  data/           default rules, example budgets and tariffs
tests/            237 tests
docs/             FORMATS.md, CASE-STUDY.md, screenshots/
```

## Configuration

| File (in `--home`) | Purpose | Default |
| --- | --- | --- |
| `ledger.db` | SQLite database | created on first import |
| `rules.yaml` | category rules | bundled generic defaults |
| `budgets.yaml` | monthly budgets, per-month overrides, `warn_at` | none (budgets off) |
| `tariffs.yaml` | send charges for the batching estimate | none (estimate off) |

| Command | Does |
| --- | --- |
| `init` | create the folder with editable rules and example config |
| `import PATH...` | read text, XML or CSV; dedupe; set aside unparsed |
| `categorise` | apply rules; `--suggest`, `--set`, `--split`, `--note`, `--write` |
| `budget` | budget progress for a month |
| `check` | gaps, anomaly flags, unparsed; exit code 1 if gaps |
| `insights` | recurring payments and fees |
| `report` | HTML report for a month |
| `reconcile INVOICES.csv` | match payments to invoices; `--out` CSV |
| `export` | `--format csv\|hledger\|beancount` |
| `demo` | write synthetic sample data |

## Status and roadmap

Working: everything above, on synthetic data.

Known limitations:

- Formats are modelled from public examples; real messages may differ, and providers change
  wording. Unmatched messages are set aside, never guessed.
- A balance gap proves a message is missing but cannot say how many (it reports "at least 1").
- Fuliza messages carry no timestamp, so they need an XML or CSV source.
- The reconcile weights are fixed and documented in `reconcile.py`, not learned.
- Single currency (KES), single wallet per account type.

Next:

1. Check the parser against more real-world message variants as they are contributed.
2. A `--redact` export for sharing a failing message safely.
3. Attach a recovered message to a gap by hand (`import` plus re-check already works).
4. Statement import from the provider's own downloadable statement as a cross-check.

## Author

Built by Victor Wambua, [portfolio](https://victor-wambua.github.io/victor-portfolio/) ·
[case studies](https://github.com/Victor-Wambua/case-studies)

[MIT licence](LICENSE).
