# Message formats

mpesa-ledger reads M-Pesa receipts from SMS text. This page documents every format the
parser understands, the **synthetic** example each pattern was modelled from, and what is
extracted.

**Honest limit.** These patterns are modelled from publicly shared examples of M-Pesa
receipts and from the general shape of such messages, not validated against a private
archive of real messages. Wording differs between years and account types, and providers
change it without notice. When a message does not match, it goes to the *unparsed* bucket
with a reason; it is never guessed at. If your phone's messages differ, add a pattern in
`src/mpesa_ledger/parser.py` and a test next to the others.

All names, numbers, codes and amounts below are invented.

## Common rules

| Piece | Rule |
| --- | --- |
| Receipt code | 10 uppercase letters or digits at the very start, followed by `Confirmed`. Missing or lowercase: unparsed. |
| Amounts | `Ksh`, `Kshs`, `KES` (any case), optional dot or space, then digits with optional `,` thousands separators and at most 2 decimals. `1,500.00`, `1500`, `1,234,567.89` are fine; `1,23,4`, `15,00`, `5OO` are rejected. Parsed with `Decimal` into integer cents. |
| Date and time | `d/m/yy` or `dd/mm/yyyy`, then `at h:mm AM/PM` (also `a.m.`, `pm`, `11:59PM`). Day first. Calendar-validated (`29/2/25` is rejected). A time without AM/PM is rejected. The result is a **timezone-less** datetime: East Africa wall-clock time as printed. |
| Balance | `New M-PESA balance is KshX` (or `New M-PESA account balance`, or `New Utility balance` for business receipts). Missing is tolerated (the balance is unknown). |
| Transaction cost | `Transaction cost, KshX`. Missing is tolerated: recorded as *unknown*, and the integrity check may infer it from the balances. |
| Whitespace | Newlines, runs of spaces and non-breaking spaces are collapsed first. Real messages are sloppy (`Confirmed.You`, `PM.New`). |
| Phone numbers | `07..`, `+254..`, `254..`, masked digits (`*`) allowed. Stored as `2547XXXXXXXX`. |
| Trailing text | Promotional tails ("Earn interest daily...") are ignored. |

## Formats

### Money received (`received`)

```
QJK1A2B3C4 Confirmed. You have received Ksh1,500.00 from JOHN KAMAU 0700000001 on 12/3/25 at 2:02 PM. New M-PESA balance is Ksh5,320.50.
```
Extracts: amount, sender name, sender phone (optional), datetime, balance. No cost.

### Money sent to a person (`sent`)

```
QJK1A2B3C5 Confirmed. Ksh500.00 sent to JANE WANJIRU 0700000002 on 12/3/25 at 2:30 PM. New M-PESA balance is Ksh4,813.50. Transaction cost, Ksh7.00.
```
Extracts: amount, recipient name and phone, datetime, balance, cost. The phone is required;
this is what separates a send from a Pay Bill.

### Pay Bill (`paybill`)

```
QJK1A2B3C6 Confirmed. Ksh2,300.00 sent to KPLC PREPAID for account 14100000001 on 12/3/25 at 3:10 PM New M-PESA balance is Ksh2,513.50. Transaction cost, Ksh0.00.
QJK1A2B3C6 Confirmed. Ksh2,300.00 sent to 000102 - KPLC PREPAID for account 14100000001 on 12/3/25 at 3:10 PM New M-PESA balance is Ksh2,513.50. Transaction cost, Ksh0.00.
```
Extracts: amount, business name, account reference, datetime, balance, cost, and the paybill
number when the message includes one (second variant; the number is optional because not
every message shows it). An account number that looks like a phone number is still a
Pay Bill: `for account` wins.

### Buy Goods / Lipa Na M-PESA till (`till`)

```
QJK1A2B3C7 Confirmed. Ksh450.00 paid to GREENFIELD SUPERMARKET. on 12/3/25 at 5:20 PM.New M-PESA balance is Ksh2,063.50. Transaction cost, Ksh0.00.
```
Extracts: amount, merchant name, datetime, balance, cost. Lipa Na M-PESA is the umbrella
brand: a customer paying a till produces this message, and a business receiving money
through a paybill or till produces the *business receipt* below.

### Business receipt (`business_received`, Lipa Na M-PESA, merchant side)

```
QJK1A2B3D6 Confirmed. Ksh1,200.00 received from 254700000001 JOHN KAMAU. Account Number INV-1001 on 12/3/25 at 2:02 PM New Utility balance is Ksh5,300.00
```
Extracts: amount, payer phone and name, **account reference** (used by `reconcile`), datetime,
and the balance of the *utility* account. Utility and wallet balances are tracked as
separate chains.

### Cash withdrawal at an agent (`withdrawal`)

```
QJK1A2B3C8 Confirmed.on 12/3/25 at 6:15 PM Withdraw Ksh1,000.00 from 100231 - TWIGA AGENCY New M-PESA balance is Ksh1,035.50. Transaction cost, Ksh28.00.
```
Extracts: amount, agent number and name, datetime, balance, cost.

### Cash deposit at an agent (`deposit`)

```
QJK1A2B3C9 Confirmed. On 13/3/25 at 9:00 AM Give Ksh2,000.00 cash to TWIGA AGENCY - 100231 New M-PESA balance is Ksh3,035.50.
```
Extracts: amount, agent name, agent number (before or after the name), datetime, balance.

### Airtime purchase (`airtime`)

```
QJK1A2B3D1 Confirmed. You bought Ksh100.00 of airtime on 13/3/25 at 7:00 PM.New M-PESA balance is Ksh2,935.50. Transaction cost, Ksh0.00.
```
An optional `for 0700000003` after `airtime` is captured as the phone.

### Reversal (`reversal`)

```
QJK1A2B3D2 Confirmed. Reversal of transaction QJK1A2B3C5 has been successfully reversed on 14/3/25 at 4:00 PM and Ksh500.00 is credited to your M-PESA account. New M-PESA account balance is Ksh3,435.50.
```
Extracts: the credited amount, the receipt code of the original transaction (so reports
and journals credit the original's category), datetime, balance.

### Balance statement (`balance`)

```
QJK1A2B3D3 Confirmed. Your M-PESA balance was Ksh3,435.50 on 14/3/25 at 8:00 PM. Transaction cost, Ksh0.00.
```
Amount is zero; the balance acts as a checkpoint for the integrity check.

### Fuliza draw (`fuliza_draw`) and repayment (`fuliza_repay`)

```
QJK1A2B3D4 Confirmed. Fuliza M-PESA amount is Ksh200.00. Access Fee charged Ksh2.00. Total Fuliza M-PESA outstanding amount is Ksh202.00 due on 11/04/25.
QJK1A2B3D5 Confirmed. Ksh 202.00 from your M-PESA has been used to fully pay your outstanding Fuliza M-PESA. Available Fuliza M-PESA limit is Ksh 1,000.00. M-PESA balance is Ksh 3,000.00.
```
**These carry no date and time in the text** (the only date is the repayment due date), so
they need the SMS timestamp from an XML backup or a CSV `date` column. From a plain text
file they are set aside as unparsed with the reason "no timestamp in the message".

Accounting model: a draw puts money into the wallet (and the access fee onto the Fuliza
balance, not the wallet); a repayment takes money out. This is what lets a payment larger
than your balance still chain correctly.

## Input sources

**Text file.** Messages separated by blank lines, or one per line. A line that itself starts
with a receipt code begins a new message; other lines continue the previous one. Carries no
timestamps beyond the message text.

**SMS Backup & Restore-style XML** (*shaped from public documentation of that app's export,
not tested against a real export*):

```xml
<?xml version='1.0' encoding='UTF-8' standalone='yes' ?>
<smses count="2">
  <sms protocol="0" address="MPESA" date="1741780920000" type="1"
       body="QJK1A2B3C4 Confirmed. You have received Ksh1,500.00 ..." read="1" />
</smses>
```
Used: `address` (case-insensitive substring match against `--sender`, default `MPESA`),
`type` (`1` = received; others skipped), `date` (epoch milliseconds, converted to East
Africa time, Kenya having no daylight saving), and `body`. Everything else is ignored. The
file is read with `defusedxml`, so entity-expansion and external-entity tricks are rejected.

**CSV.** A header row is required with a body column (`body`, `message`, `text` or `sms`).
Optional: a date column (`date`, `received`, `received_at`, `timestamp` or `time`; epoch
milliseconds, `YYYY-MM-DD HH:MM[:SS]`, ISO 8601, or `DD/MM/YYYY HH:MM`) and a sender column
(`address`, `sender` or `from`; rows whose sender does not look like M-Pesa are skipped).

## Deduplication

The receipt code is the identity. The same code with identical content is a duplicate and is
counted, not stored twice. The same code with *different* content is a conflict: the first
copy is kept and the newcomer goes to the unparsed bucket with that reason.
