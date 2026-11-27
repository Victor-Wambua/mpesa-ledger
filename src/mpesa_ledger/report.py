"""Render a MonthSummary as one self-contained HTML file (inline CSS and SVG, no scripts)."""

from __future__ import annotations

from collections import Counter
from datetime import date
from html import escape

from . import __version__
from .money import fmt
from .summary import MonthSummary

_CSS = """
:root{
  --bg:#f6f3ec;--ink:#14213d;--muted:#4f5a70;--line:#d6d0c1;--track:#e6e1d3;
  --accent:#1f6f5c;--flag:#8a5a00;--focus:#3e5c8a;
  --serif:ui-serif,"Iowan Old Style","Palatino Linotype",Palatino,Georgia,serif;
  --sans:ui-sans-serif,system-ui,-apple-system,"Segoe UI",Roboto,"Helvetica Neue",Arial,sans-serif;
}
@media (prefers-color-scheme:dark){:root{
  --bg:#0f1624;--ink:#eef1f7;--muted:#a9b3c8;--line:#2c3852;--track:#243049;
  --accent:#58c4a6;--flag:#f0b755;--focus:#8fb3ea;}}
*{box-sizing:border-box}
html{-webkit-text-size-adjust:100%}
body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.55 var(--sans);font-variant-numeric:tabular-nums}
.wrap{max-width:1120px;margin:0 auto;padding:24px 20px 56px}
.skip{position:absolute;left:12px;top:-60px;background:var(--ink);color:var(--bg);padding:10px 14px;z-index:9}
.skip:focus{top:12px}
header.top{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:12px 16px;padding-bottom:16px;border-bottom:1px solid var(--line)}
.brand{display:flex;align-items:center;gap:12px}
.brand svg{width:36px;height:36px;flex:none}
.brand b{display:block;font-size:1rem;letter-spacing:.01em}
.brand span{display:block;color:var(--muted);font-size:.875rem}
.tag{font-size:.8125rem;font-weight:700;letter-spacing:.07em;text-transform:uppercase;color:var(--flag)}
.tag.plain{color:var(--ink)}
.sample{border-left:3px solid var(--flag);padding-left:10px}
.kicker{margin:28px 0 0;color:var(--muted);font-size:.875rem;font-weight:600;letter-spacing:.08em;text-transform:uppercase}
h1{font:600 clamp(2rem,5vw,3rem)/1.1 var(--serif);margin:2px 0 6px;letter-spacing:-.01em}
.sub{color:var(--muted);margin:0 0 24px;max-width:60ch}
h2{font:600 1.25rem/1.25 var(--serif);margin:0}
.hint{color:var(--muted);font-size:.875rem;margin:4px 0 0}
.figs{display:grid;margin:0;border-top:2px solid var(--ink);border-bottom:1px solid var(--line)}
.figs.kpis{grid-template-columns:repeat(auto-fit,minmax(168px,1fr))}
.figs>div{display:flex;flex-direction:column;padding:14px 16px 14px 0;min-width:0}
.figs dd{order:1}.figs dt{order:2}.figs dd.note{order:3}
.figs.kpis>div{border-top:1px solid var(--line)}
.figs.kpis>div:first-child{border-top:0}
.figs dt{color:var(--muted);font-size:.875rem;font-weight:600}
.figs dd{margin:0}
.figs .value{font:600 clamp(1.5rem,3.4vw,1.95rem)/1.2 var(--serif);white-space:nowrap}
.figs .value i{font:500 .875rem var(--sans);font-style:normal;color:var(--muted);margin-right:5px}
.figs .note{color:var(--muted);font-size:.8125rem;margin-top:2px}
@media (min-width:900px){
  .figs.kpis>div{border-top:0;border-left:1px solid var(--line);padding-left:16px}
  .figs.kpis>div:first-child{border-left:0;padding-left:0}
}
.pos{color:var(--accent)}.neg{color:var(--flag)}
.fine{color:var(--muted);font-size:.8125rem;margin:0}
.fuliza{margin:10px 0 0}
.sec{display:grid;grid-template-columns:minmax(0,210px) minmax(0,1fr);gap:10px 40px;padding:20px 0 28px;border-top:1px solid var(--ink);margin-top:28px}
.sec.attn{border-top:4px solid var(--flag)}
.sec.attn+.sec.attn{margin-top:0}
.sec .body{min-width:0}
.sec .body>*+*{margin-top:14px}
.sec .body>p{margin-bottom:0}
@media (max-width:760px){.sec{grid-template-columns:minmax(0,1fr);gap:8px}}
.tbl{width:100%;border-collapse:collapse;font-size:.9375rem}
.tbl th,.tbl td{padding:9px 14px 9px 0;border-bottom:1px solid var(--line);text-align:left;vertical-align:baseline}
.tbl thead th{font-size:.8125rem;font-weight:600;color:var(--muted);border-bottom:1px solid var(--ink);padding-top:0}
.tbl tbody th{font-weight:400}
.tbl .n{text-align:right;white-space:nowrap}
.tbl th:last-child,.tbl td:last-child{padding-right:0}
.tbl tfoot th,.tbl tfoot td{font-weight:700;border-bottom:0;border-top:1px solid var(--ink)}
.tbl .sub2{display:block;color:var(--muted);font-size:.8125rem}
.tbl .w{width:34%}
@media (max-width:480px){.tbl{font-size:.875rem}.tbl th,.tbl td{padding-right:8px}.tbl .w{width:22%}}
.bar{display:block;height:6px;background:var(--track);min-width:40px}
.bar i{display:block;height:100%;background:var(--accent)}
.bar.flag i{background:var(--flag)}.bar.rest i{background:var(--muted)}
.st b{color:var(--ink)}.st.over b{color:var(--flag)}
.st .bar{margin-top:6px}
.caption{color:var(--muted);font-size:.875rem;margin:0}
.daily{display:block;width:100%;height:150px}
.daily .d{fill:var(--accent)}.daily .dpk{fill:var(--flag)}
.daily .avg{stroke:var(--muted);stroke-dasharray:4 4;stroke-width:1;vector-effect:non-scaling-stroke}
.daily .base{stroke:var(--ink);stroke-width:1;vector-effect:non-scaling-stroke}
.axis{display:grid;font-size:.75rem;color:var(--muted);margin-top:4px;line-height:1.2}
details{font-size:.9375rem}
summary{cursor:pointer;color:var(--accent);font-weight:600;padding:4px 0}
details .tbl{margin-top:8px;max-width:420px}
.finds{list-style:none;margin:0;padding:0}
.finds li{padding:12px 0;border-bottom:1px solid var(--line)}
.finds li:first-child{padding-top:0}
.finds li:last-child{border-bottom:0;padding-bottom:0}
.finds .main{display:flex;justify-content:space-between;gap:16px;align-items:baseline}
.finds .why{color:var(--muted);font-size:.9375rem;margin:2px 0 0}
.finds .tags{display:block;margin-bottom:2px}
.tags .tag+.tag::before{content:"/";margin:0 8px;color:var(--muted)}
.muted{color:var(--muted)}
.empty{color:var(--muted);margin:0}
.dq .figs{border-top:1px solid var(--line)}
.dq .figs{grid-template-columns:repeat(auto-fit,minmax(130px,1fr))}
.dq .figs .value{font-size:1.5rem}
.unp{margin:6px 0 0;padding-left:20px;font-size:.9375rem}
footer{margin-top:40px;padding-top:14px;border-top:1px solid var(--line);color:var(--muted);font-size:.8125rem;display:flex;flex-wrap:wrap;gap:6px 32px;justify-content:space-between}
.sr{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0);white-space:nowrap}
a{color:var(--accent)}
:focus-visible{outline:3px solid var(--focus);outline-offset:2px}
@media (prefers-reduced-motion:reduce){*{animation:none!important;transition:none!important;scroll-behavior:auto!important}}
@media print{
  :root{--bg:#fff;--ink:#000;--muted:#333;--line:#999;--track:#ddd;--accent:#000;--flag:#000;--focus:#000}
  body{background:#fff;color:#000;font-size:10pt}
  .wrap{padding:0;max-width:none}
  .skip{display:none}
  footer{margin-top:12px}
  .sec{margin-top:14px;padding:12px 0 14px;grid-template-columns:150px minmax(0,1fr);gap:8px 24px;break-inside:avoid}
  .sec.attn{border-top:3px solid #000}
  .tbl tr,.finds li,.figs>div{break-inside:avoid}
  .tbl thead{display:table-header-group}
  .bar,.bar i,.daily rect,.daily line{-webkit-print-color-adjust:exact;print-color-adjust:exact}
  .bar{border:1px solid #000;background:#fff}.bar i{background:#000}
  .daily .d{fill:#000}.daily .dpk{fill:#555}
  .tag{color:#000}.sample{border-left-color:#000}
  details>*:not(summary){display:block}
  a{color:#000}
}
"""

_LOGO = (
    '<svg viewBox="0 0 40 40" aria-hidden="true" focusable="false"><rect width="40" height="40" '
    'rx="6" fill="#14213d"/><path d="M11 12h18M11 20h18M11 28h11" stroke="#f6f3ec" stroke-width="2.2" '
    'stroke-linecap="round"/><circle cx="29" cy="28" r="3.2" fill="#fca311"/></svg>'
)

_FLAG_LABELS = {
    "duplicate": "Possible duplicate",
    "large": "Unusually large",
    "new_payee": "New payee",
}
_PERIOD_LABELS = {
    "weekly": "weekly",
    "fortnightly": "every 2 weeks",
    "monthly": "monthly",
    "quarterly": "quarterly",
}


def _month_title(month: str) -> str:
    y, m = month.split("-")
    return date(int(y), int(m), 1).strftime("%B %Y")


def _k(cents: int) -> str:
    return fmt(cents)


def _kpi(label: str, cents: int, note: str = "", cls: str = "") -> str:
    return (
        f'<div><dt>{escape(label)}</dt><dd><span class="value {cls}"><i>KES</i>{escape(_k(cents))}</span></dd>'
        f'<dd class="note">{escape(note)}</dd></div>'
    )


def _section(sid: str, title: str, body: str, hint: str = "", cls: str = "") -> str:
    hint_html = f'<p class="hint">{escape(hint)}</p>' if hint else ""
    return (
        f'<section class="sec {cls}" aria-labelledby="{sid}"><div class="head">'
        f'<h2 id="{sid}">{escape(title)}</h2>{hint_html}</div><div class="body">{body}</div></section>'
    )


def _categories(categories: list[tuple[str, int]]) -> str:
    total = sum(v for _, v in categories) or 1
    top = categories[:6]
    rest = sum(v for _, v in categories[6:])
    rows_in = top + ([("Other", rest)] if rest else [])
    biggest = max(v for _, v in rows_in) or 1
    rows = []
    for name, cents in rows_in:
        pct = 100 * cents / total
        cls = "bar rest" if name == "Other" else "bar"
        rows.append(
            f'<tr><th scope="row">{escape(name)}</th>'
            f'<td class="w"><span class="{cls}" aria-hidden="true"><i style="width:{100 * cents / biggest:.1f}%"></i></span></td>'
            f'<td class="n">{pct:.0f}%</td><td class="n">{escape(_k(cents))}</td></tr>'
        )
    return (
        '<table class="tbl"><caption class="sr">Spending by category, largest first</caption>'
        '<thead><tr><th scope="col">Category</th><th scope="col"><span class="sr">Share, bar</span></th>'
        '<th scope="col" class="n">Share</th><th scope="col" class="n">KES</th></tr></thead>'
        f"<tbody>{''.join(rows)}</tbody>"
        f'<tfoot><tr><th scope="row">Spent</th><td></td><td class="n">100%</td>'
        f'<td class="n">{escape(_k(sum(v for _, v in categories)))}</td></tr></tfoot></table>'
    )


def _daily(daily: list[tuple[date, int]]) -> str:
    peak = max((c for _, c in daily), default=0)
    if peak == 0:
        return '<p class="empty">No spending recorded this month.</p>'
    n = len(daily)
    w, h = 600.0, 100.0
    slot = w / n
    bw = max(slot - 3, 2)
    avg = sum(c for _, c in daily) / n
    peak_idx = max(range(n), key=lambda i: daily[i][1])
    bars = []
    for i, (d, c) in enumerate(daily):
        bh = (h - 4) * c / peak if c else 0
        x = i * slot + (slot - bw) / 2
        cls = "dpk" if i == peak_idx else "d"
        bars.append(
            f'<rect class="{cls}" x="{x:.1f}" y="{h - bh:.1f}" width="{bw:.1f}" height="{max(bh, 0.0):.1f}">'
            f"<title>{d:%d %b}: KES {escape(_k(c))}</title></rect>"
        )
    avg_y = h - (h - 4) * avg / peak
    ticks = "".join(
        f'<span style="grid-column:{i + 1}/span {min(5, n - i)}">{daily[i][0].day}</span>'
        for i in range(0, n, 5)
    )
    pd = daily[peak_idx][0]
    avg_round = escape(_k(round(avg / 100) * 100))
    day_rows = "".join(
        f'<tr><th scope="row">{d:%d %b}</th><td class="n">{escape(_k(c))}</td></tr>'
        for d, c in daily
        if c
    )
    return (
        f'<svg class="daily" viewBox="0 0 {w:.0f} {h:.0f}" preserveAspectRatio="none" role="img" '
        f'aria-label="Daily spending; busiest day {pd:%d %B} at KES {escape(_k(peak))}; average KES {avg_round} a day">'
        f'{"".join(bars)}<line class="avg" x1="0" x2="{w:.0f}" y1="{avg_y:.1f}" y2="{avg_y:.1f}"/>'
        f'<line class="base" x1="0" x2="{w:.0f}" y1="{h:.0f}" y2="{h:.0f}"/></svg>'
        f'<div class="axis" style="grid-template-columns:repeat({n},1fr)" aria-hidden="true">{ticks}</div>'
        f'<p class="caption">Busiest day (the tallest bar): {pd:%d %b}, KES {escape(_k(peak))}. '
        f"Dashed line: average of KES {avg_round} a day. Numbers under the bars are days of the month.</p>"
        f'<details><summary>Show the figures for each day</summary><table class="tbl">'
        f'<caption class="sr">Spending per day, days with no spending left out</caption>'
        f'<thead><tr><th scope="col">Day</th><th scope="col" class="n">KES</th></tr></thead>'
        f"<tbody>{day_rows}</tbody></table></details>"
    )


def _payees(s: MonthSummary) -> str:
    if not s.top_payees:
        return '<p class="empty">No payments to show.</p>'
    rows = "".join(
        f'<tr><th scope="row">{escape(p.label.title())}</th>'
        f'<td class="n">{p.count} payment{"s" if p.count != 1 else ""}</td>'
        f'<td class="n">{escape(_k(p.total_cents))}</td></tr>'
        for p in s.top_payees
    )
    return (
        '<table class="tbl"><caption class="sr">Top payees by total paid, cash withdrawals excluded</caption>'
        '<thead><tr><th scope="col">Payee</th><th scope="col" class="n">Payments</th>'
        f'<th scope="col" class="n">KES</th></tr></thead><tbody>{rows}</tbody></table>'
    )


def _budgets(s: MonthSummary, has_budget: bool) -> str:
    if not has_budget:
        return '<p class="empty">No budgets set. Add a budgets.yaml to your ledger home to track them.</p>'
    rows = []
    for b in s.budget_lines:
        pct = min(100 * b.fraction, 100)
        if b.status == "over":
            meta = f"<b>Over budget by KES {escape(_k(-b.remaining_cents))}</b>"
        elif b.status == "warn":
            meta = f"<b>{100 * b.fraction:.0f}% used</b> &middot; KES {escape(_k(b.remaining_cents))} left"
        else:
            meta = f"{100 * b.fraction:.0f}% used &middot; KES {escape(_k(b.remaining_cents))} left"
        bar_cls = "bar flag" if b.status in ("over", "warn") else "bar"
        rows.append(
            f'<tr><th scope="row">{escape(b.category)}</th>'
            f'<td class="n">{escape(_k(b.spent_cents))} / {escape(_k(b.limit_cents))}</td>'
            f'<td class="st {b.status}">{meta}<span class="{bar_cls}" aria-hidden="true">'
            f'<i style="width:{pct:.1f}%"></i></span></td></tr>'
        )
    if not rows:
        return '<p class="empty">No budgets apply to this month.</p>'
    return (
        '<table class="tbl"><caption class="sr">Spent against budget, by category</caption>'
        '<thead><tr><th scope="col">Category</th><th scope="col" class="n">Spent / budget, KES</th>'
        f'<th scope="col">Status</th></tr></thead><tbody>{"".join(rows)}</tbody></table>'
    )


def _fees(s: MonthSummary) -> str:
    f = s.fees
    months = list(f.by_month.items())[-6:]
    this = s.fees_cents
    lines = [
        f"<p><b>KES {escape(_k(this))}</b> in transaction costs this month"
        + (
            f" ({f.percent_of_sent:.1f}% of all money sent, across your data)."
            if f.sent_total_cents
            else "."
        )
        + "</p>"
    ]
    if f.inferred_count:
        lines.append(
            f'<p class="fine">{f.inferred_count} cost(s) were inferred from the balances because the message did not state one.</p>'
        )
    if months:
        rows = "".join(
            f'<tr><th scope="row">{date(int(m[:4]), int(m[5:]), 1):%b %Y}'
            f"{'<span class="sub2">this report</span>' if m == s.month else ''}</th>"
            f'<td class="n">{escape(_k(c))}</td></tr>'
            for m, c in months
        )
        lines.append(
            '<table class="tbl" style="max-width:380px"><caption class="sr">Fees paid per month</caption>'
            '<thead><tr><th scope="col">Month</th><th scope="col" class="n">Fees paid, KES</th></tr></thead>'
            f"<tbody>{rows}</tbody></table>"
        )
    if f.batching_available:
        if f.batching:
            lines.append(
                f"<p><b>Possible saving: KES {escape(_k(f.saving_cents))}</b> by combining same-day sends to "
                f"the same person ({len(f.batching)} case{'s' if len(f.batching) != 1 else ''}).</p>"
            )
        else:
            lines.append(
                "<p>No same-day repeat sends to one person this month, so nothing to combine.</p>"
            )
        from .fees import BATCH_ASSUMPTION

        lines.append(f'<p class="fine">{escape(BATCH_ASSUMPTION)}</p>')
    else:
        lines.append(
            '<p class="fine">Batching estimate is off: it needs a tariffs.yaml of your own (this tool does not '
            "ship charge tables it cannot verify).</p>"
        )
    return "".join(lines)


def _flags(s: MonthSummary) -> str:
    if not s.flags:
        return '<p class="empty">Nothing unusual this month.</p>'
    items = []
    for fl in s.flags:
        tags = "".join(f'<span class="tag">{escape(_FLAG_LABELS[k])}</span>' for k in fl.kinds)
        items.append(
            f'<li><span class="tags">{tags}</span>'
            f'<div class="main"><span>{escape(fl.label.title())} '
            f'<span class="muted">&middot; {fl.ts:%d %b %H:%M}</span></span>'
            f"<b>KES {escape(_k(fl.amount_cents))}</b></div>"
            f'<p class="why">{escape(fl.reason)}</p></li>'
        )
    return f'<ol class="finds">{"".join(items)}</ol>'


def _recurring(s: MonthSummary) -> str:
    out = [r for r in s.recurring if r.direction == "out"][:6]
    inc = [r for r in s.recurring if r.direction == "in"][:2]
    if not out and not inc:
        return '<p class="empty">Not enough history to spot repeating payments yet.</p>'
    rows = []
    for r in inc + out:
        arrow = "In" if r.direction == "in" else "Out"
        amount = f"KES {_k(r.typical_cents)}" + ("" if r.amount_stable else " (varies)")
        rows.append(
            f'<tr><td><b class="tag plain">{arrow}</b></td>'
            f'<th scope="row">{escape(r.label.title())} <span class="muted">&middot; {_PERIOD_LABELS[r.period]}</span>'
            f'<span class="sub2">{r.count} times; next expected around {r.next_expected:%d %b}</span></th>'
            f'<td class="n"><b>{escape(amount)}</b></td></tr>'
        )
    return (
        '<table class="tbl"><caption class="sr">Repeating payments found from timing</caption>'
        '<thead><tr><th scope="col">Direction</th><th scope="col">Payment</th>'
        f'<th scope="col" class="n">Typical amount</th></tr></thead><tbody>{"".join(rows)}</tbody></table>'
    )


def _quality(s: MonthSummary) -> tuple[str, bool]:
    integ = s.integrity
    gaps_all = integ.gaps
    unparsed = Counter(u.reason for u in s.unparsed)
    attention = bool(gaps_all or s.unparsed)
    stats = (
        '<dl class="figs">'
        f'<div><dt>Messages in ledger</dt><dd><span class="value">{len(integ.ordered)}</span></dd></div>'
        f'<div><dt>Balance-checked</dt><dd><span class="value">{integ.checked}</span></dd></div>'
        f'<div><dt>Unparsed</dt><dd><span class="value">{len(s.unparsed)}</span></dd></div>'
        f'<div><dt>Gaps found</dt><dd><span class="value">{len(gaps_all)}</span></dd></div></dl>'
    )
    body = [stats]
    if gaps_all:
        items = "".join(
            f'<li><span class="tags"><span class="tag">{"This month" if g in s.gaps else "Earlier"}</span></span>'
            f'<p style="margin:0">{escape(g.describe())}</p></li>'
            for g in gaps_all
        )
        body.append(f'<ol class="finds">{items}</ol>')
        body.append(
            f"<p>Net KES {escape(_k(integ.unaccounted_cents))} unaccounted for. The balances prove something "
            "happened that no message in this data explains; the tool does not guess what.</p>"
        )
    else:
        body.append(
            '<p><b class="tag plain">Clean</b> Every balance follows from the one before it.</p>'
        )
    if unparsed:
        rows = "".join(
            f"<li>{n} &times; {escape(reason)}</li>" for reason, n in unparsed.most_common()
        )
        body.append(
            f"<div><p><b>Unparsed messages</b> are kept aside, never guessed at:</p>"
            f'<ul class="unp">{rows}</ul></div>'
        )
    return (
        _section(
            "dq",
            "Data quality",
            f'<div class="dq">{"".join(body)}</div>',
            hint="All imported data, not only this month.",
            cls="attn" if attention else "",
        ),
        attention,
    )


def render_report(
    s: MonthSummary, *, has_budget: bool = False, synthetic: bool = False, title: str | None = None
) -> str:
    month_name = _month_title(s.month)
    net_cls = "pos" if s.net_cents >= 0 else "neg"
    closing = (
        _kpi("Closing balance", s.closing_balance_cents, "M-PESA wallet, last message of the month")
        if s.closing_balance_cents is not None
        else ""
    )
    fuliza = (
        f"Fuliza drawn KES {_k(s.fuliza_drawn_cents)}, repaid KES {_k(s.fuliza_repaid_cents)} (not counted as income or spending)."
        if (s.fuliza_drawn_cents or s.fuliza_repaid_cents)
        else "No Fuliza activity."
    )
    page_title = title or f"Ledger report: {month_name}"
    banner = '<span class="tag sample">Synthetic sample data</span>' if synthetic else ""
    quality, _ = _quality(s)
    flags = _section("flags", "Worth a second look", _flags(s), cls="attn" if s.flags else "")
    cats = (
        _categories(s.categories)
        if s.categories
        else '<p class="empty">No spending this month.</p>'
    )
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="color-scheme" content="light dark">
<title>{escape(page_title)}</title>
<style>{_CSS}</style>
</head>
<body>
<a class="skip" href="#main">Skip to the report</a>
<div class="wrap">
<header class="top">
  <div class="brand">{_LOGO}<div><b>mpesa-ledger</b><span>Private, local-first M-Pesa ledger</span></div></div>
  {banner}
</header>
<main id="main">
<p class="kicker">Ledger report</p>
<h1>{escape(month_name)}</h1>
<p class="sub">{s.transaction_count} messages from {s.first_day:%d %b} to {s.last_day:%d %b %Y}. Amounts in Kenyan shillings (KES).</p>

<section aria-label="Month at a glance">
<dl class="figs kpis">
  {_kpi("Money in", s.money_in_cents, "Received, plus cash deposits")}
  {_kpi("Money out", s.money_out_cents, "Net of reversals")}
  {_kpi("Fees paid", s.fees_cents, "Transaction costs")}
  {_kpi("Net", s.net_cents, "In, minus out, minus fees", net_cls)}
  {closing}
</dl>
<p class="fine fuliza">{escape(fuliza)}</p>
</section>

{flags}
{quality}
{_section("cat", "Where the money went", cats)}
{_section("day", "Spending by day", _daily(s.daily_out))}
{_section("payees", "Top payees", _payees(s), hint="Excluding cash withdrawals.")}
{_section("bud", "Budgets", _budgets(s, has_budget))}
{_section("fees", "Fees", _fees(s))}
{_section("rec", "Repeating payments", _recurring(s), hint="Found from timing.")}
</main>
<footer>
  <span>Generated locally by mpesa-ledger {__version__}. Nothing in this file was sent anywhere; it loads no scripts, fonts or images.</span>
  <span>Independent open-source tool, not affiliated with any mobile-money provider.</span>
</footer>
</div>
</body>
</html>
"""
