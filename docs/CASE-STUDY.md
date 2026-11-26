# Case study: mpesa-ledger

## The problem

I work on the systems behind the money, and a lot of that money moves through M-Pesa. For
most people I know, it is the bank. But the only statement they keep is a phone full of SMS
receipts. Someone running a small shop asks "what did I spend on stock in March?" and the
honest answer is twenty minutes of scrolling and a calculator. A bookkeeper reconciling
payments against invoices does the same thing from a screenshot.

People cope with a notebook, a spreadsheet they stop updating, or the provider's own
statement, which arrives late and is not categorised. The messages are also private. I did
not want a tool that asks you to upload them anywhere.

mpesa-ledger is an independent open-source tool. It is not affiliated with any provider.

## Goals and non-goals

Goals: turn messages into a trustworthy ledger; say clearly when the data is incomplete;
run entirely offline; be readable enough that you can check the logic yourself.

Non-goals: reading the phone directly, talking to any provider API, handling multiple
currencies, being a full accounting system. It exports to hledger and beancount for that.

## What I built

A Python 3.12 package and CLI. Messages come in from a text file, an SMS Backup & Restore
style XML export, or a CSV. A defensive parser turns them into transactions in SQLite. An
integrity check walks the balances. A rules engine categorises. On top sit budgets,
recurring-payment detection, anomaly flags, a fees analysis, invoice reconciliation,
exports, and a single-file HTML report. `mpesa-ledger demo` writes realistic fake messages
so everything can be tried without real data.

![Monthly report](screenshots/report-light.png)

## Design decisions and trade-offs

**1. Unparsed bucket plus integrity check, not best-effort parsing.** The tempting design
is a forgiving parser that pulls out whatever amounts it can find. I rejected it because a
ledger that is occasionally wrong is worse than one that is visibly incomplete. Instead
the parser accepts a message only if it has a receipt code and matches a known format, and
rejects it with a stated reason if the amount, date or balance fails validation. Everything
else lands in an unparsed list. The second half of the bargain is the balance check: each
receipt states the balance after it, so a missing message shows up as a discontinuity even
if the parser never saw it. Together the two turn "I hope nothing is missing" into a
measurable statement. In the demo, 134 messages give 131 transactions, 3 unparsed with
reasons, 126 balance-checked, and 2 gaps (KES 2,800 and KES 1,150) that I planted.

**2. A gap says "at least one", not "two".** My first instinct was to report "2 messages
missing". The balances cannot support that: a net movement of KES 1,200 could be one
message or five that partly cancel. The report states the window and the net unaccounted
amount, and the journal export records it as an explicit `Equity:Unaccounted` entry so the
books still match the phone without pretending to know what happened.

**3. Same-minute ordering.** Timestamps have minute resolution. When a payment exceeds your
balance, Fuliza tops you up and the two messages arrive in the same minute, in either
order. Sorting by time then produced false gaps in my own demo. The fix: for small groups of
same-minute messages, try the orderings and keep the one that chains. This also showed me
that a Fuliza draw has to be modelled as money into the wallet, with its fee charged to the
Fuliza balance rather than the wallet, otherwise the arithmetic cannot close.

**4. Unknown costs are unknown.** Real messages sometimes omit the transaction cost. Treating
that as zero would quietly corrupt the balance check, so the parser records "unknown" and the
integrity check may infer the cost from the balance difference, but only up to a configurable
sanity cap, and every inferred cost is reported. A missing message is not allowed to
masquerade as a cost.

**5. Tariffs are configuration, not code.** The "you could have saved KES X by batching"
feature needs a charge table, and I cannot verify the provider's current one from here.
So the tool ships none. The estimate runs only from a `tariffs.yaml` you supply, states its
assumption in plain words (same-day sends to the same person combined into one), and is off
otherwise. The example file is labelled illustrative at the top and not enabled by default.
The demo uses it to generate its synthetic charges, which is stated in the demo output.

**6. Reconcile weights written down.** Matching payments to invoices is scored: invoice
reference found in the payment (0.50), exact amount (0.30), name similarity up to 0.20.
A pair is accepted at 0.45. An exact amount alone does not match: two customers who owe the
same sum would otherwise swap payments. I considered a learned model and rejected it: with a
few dozen invoices a month there is no training data, and a bookkeeper needs to be able to
see why a payment was matched. The CSV carries the reasons.

## How it's kept correct and safe

**Money.** Integer cents everywhere, parsed through `Decimal`, with strict thousands-separator
rules (`1,23,4` and `5OO` are rejected, not repaired). No floats.

**Tests.** 235 tests, 97% line coverage. Every message format has a positive test; every
documented example in `docs/FORMATS.md` is parsed by a test so docs cannot drift. Negative
tests cover empty input, lowercase codes, impossible dates (`29/2/25`), 24-hour times
with no AM/PM, malformed amounts and garbage bytes. The journal exports have Hypothesis
property tests: for any generated sequence of transactions, every entry balances, and the
journal's wallet total equals the last receipt's balance, including when I delete a message
from the middle (the gap entry has to make up the difference).

**Privacy.** There is no network code. This is enforced twice: a test blocks socket
connection and name lookup and runs the entire pipeline, and another test walks the source and
fails if any module imports a networking library. The HTML report loads no scripts, fonts or
images, and a test checks that. The report shows counts of unparsed reasons, not the raw
messages.

**Untrusted input.** Names in messages are attacker-influenced text. They are HTML-escaped
in the report, quote-stripped in journals, written with a leading apostrophe in CSV cells that
would otherwise start a spreadsheet formula, and bound as SQL parameters. The XML reader uses
`defusedxml`, with a test that an entity-expansion file is rejected.

**Validation of journals.** I validate hledger and beancount output with my own checker
(balanced entries, valid account names, beancount `open` directives). I did not have
`hledger` or `bean-check` installed, so I did not run them, and the README says so.

## What I'd do differently, and what's next

The biggest gap is data realism. The formats are modelled from public examples and from the
general shape of such messages; I did not have a large real archive to test against, and
should not put one in a public repo anyway. The right next step is a `--redact` option that
lets a user share a failing message safely, so patterns can be added from real cases.

I would also add a way to attach a recovered message to a gap by hand, and import from the
provider's downloadable statement as a second source to cross-check balances. And I would
look harder at the Fuliza accounting; I modelled it from the message shapes, and it is the
part I trust least.

## Status

Portfolio build. It runs locally and the tests pass. All sample data, including every name,
number and amount in the screenshots and the live sample report, is synthetic and generated
by the tool itself. Nothing was tested against a real account. The synthetic charges use an
illustrative tariff, not the provider's. hledger and beancount were not available, so
journals were checked with this repo's own checker only.
