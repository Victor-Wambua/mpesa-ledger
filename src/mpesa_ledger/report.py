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
  --bg:#f6f3ec;--surface:#fffdf9;--ink:#14213d;--muted:#566075;--line:#e4dfd3;--track:#ece7da;
  --accent:#1f6f5c;--accent-soft:#dcebe5;--warn:#8a5a00;--warn-soft:#f8ecd0;--bad:#a8231a;--bad-soft:#f7dcd8;
  --c1:#1f6f5c;--c2:#d9902f;--c3:#3e5c8a;--c4:#b5547a;--c5:#7a8b3a;--c6:#8a6fb3;--c7:#9aa3b2;
  --radius:14px;--shadow:0 1px 2px rgba(20,33,61,.05),0 6px 20px rgba(20,33,61,.05);
  --serif:ui-serif,"Iowan Old Style","Palatino Linotype",Palatino,Georgia,serif;
  --sans:ui-sans-serif,system-ui,-apple-system,"Segoe UI",Roboto,"Helvetica Neue",Arial,sans-serif;
}
@media (prefers-color-scheme:dark){:root{
  --bg:#0f1624;--surface:#172033;--ink:#eef1f7;--muted:#a3adc2;--line:#27324a;--track:#202b42;
  --accent:#58c4a6;--accent-soft:#17382f;--warn:#f0b755;--warn-soft:#3a2d12;--bad:#ff8b7e;--bad-soft:#40201d;
  --c1:#58c4a6;--c2:#f0b755;--c3:#7ea2dc;--c4:#e48bb0;--c5:#a9bd62;--c6:#b9a0e0;--c7:#7f8aa3;
  --shadow:0 1px 2px rgba(0,0,0,.3),0 6px 20px rgba(0,0,0,.25);}}
*{box-sizing:border-box}
html{-webkit-text-size-adjust:100%}
body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.55 var(--sans);font-variant-numeric:tabular-nums}
.wrap{max-width:1040px;margin:0 auto;padding:32px 16px 64px}
header.top{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:16px;margin-bottom:24px}
.brand{display:flex;align-items:center;gap:12px;color:var(--ink);text-decoration:none}
.brand svg{width:40px;height:40px;flex:none}
.brand b{font-size:1.05rem;letter-spacing:.01em}
.brand span{display:block;color:var(--muted);font-size:.85rem}
.pill{display:inline-block;padding:4px 12px;border-radius:999px;font-size:.8rem;font-weight:600;background:var(--warn-soft);color:var(--warn)}
h1{font:600 clamp(1.7rem,4vw,2.4rem)/1.15 var(--serif);margin:0 0 4px;letter-spacing:-.01em}
.sub{color:var(--muted);margin:0 0 24px}
h2{font:600 1.05rem/1.3 var(--sans);margin:0 0 16px;letter-spacing:.01em}
h2 small{font-weight:400;color:var(--muted);margin-left:8px}
.grid{display:grid;gap:16px;margin-bottom:16px}
.kpis{grid-template-columns:repeat(auto-fit,minmax(165px,1fr))}
.two{grid-template-columns:repeat(auto-fit,minmax(min(100%,440px),1fr))}
.card{background:var(--surface);border:1px solid var(--line);border-radius:var(--radius);padding:20px;box-shadow:var(--shadow);min-width:0}
.kpi .label{color:var(--muted);font-size:.85rem;margin:0}
.kpi .value{font:600 1.65rem/1.2 var(--serif);margin:4px 0 0;white-space:nowrap}
.kpi .value i{font:500 .85rem var(--sans);font-style:normal;color:var(--muted);margin-right:4px}
.kpi .note{color:var(--muted);font-size:.8rem;margin:2px 0 0}
.pos{color:var(--accent)}.neg{color:var(--bad)}
.donut-row{display:flex;flex-wrap:wrap;gap:24px;align-items:center}
.donut{width:190px;height:190px;flex:none}
.donut text{fill:var(--ink)}
ul.legend{list-style:none;margin:0;padding:0;flex:1;min-width:200px}
ul.legend li{display:grid;grid-template-columns:12px 1fr auto auto;gap:10px;align-items:center;padding:6px 0;border-bottom:1px solid var(--line);font-size:.92rem}
ul.legend li:last-child{border:0}
.dot{width:12px;height:12px;border-radius:4px}
.pct{color:var(--muted);font-size:.82rem;min-width:38px;text-align:right}
.amt{font-weight:600}
.bars svg{width:100%;height:auto;display:block}
.bars .axis{fill:var(--muted);font-size:10px}
.bars .bar{fill:var(--accent)}.bars .peak{fill:var(--c2)}
.bars .avg{stroke:var(--muted);stroke-dasharray:3 3;stroke-width:1}
.caption{color:var(--muted);font-size:.85rem;margin:8px 0 0}
.row{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:4px 12px;margin-bottom:14px}
.row:last-child{margin-bottom:0}
.row .name{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.row .num{font-weight:600}
.row .meter{grid-column:1/-1;height:8px;border-radius:99px;background:var(--track);overflow:hidden}
.row .meter span{display:block;height:100%;border-radius:99px;background:var(--accent)}
.row.warn .meter span{background:var(--c2)}.row.over .meter span{background:var(--bad)}
.row .meta{grid-column:1/-1;color:var(--muted);font-size:.8rem}
.row.over .meta b{color:var(--bad)}.row.warn .meta b{color:var(--warn)}
ul.items{list-style:none;margin:0;padding:0}
ul.items li{display:grid;grid-template-columns:auto 1fr auto;gap:4px 12px;padding:10px 0;border-bottom:1px solid var(--line);align-items:baseline}
ul.items li:last-child{border:0;padding-bottom:0}
ul.items li:first-child{padding-top:0}
ul.items .why{grid-column:2/-1;color:var(--muted);font-size:.85rem}
.chip{display:inline-block;padding:2px 9px;border-radius:999px;font-size:.72rem;font-weight:600;background:var(--warn-soft);color:var(--warn);margin-right:4px}
.chip.bad{background:var(--bad-soft);color:var(--bad)}.chip.ok{background:var(--accent-soft);color:var(--accent)}
.muted{color:var(--muted)}
.empty{color:var(--muted);font-style:italic;margin:0}
.fees-bars{display:flex;align-items:flex-end;gap:12px;height:96px;margin:8px 0 4px}
.fees-bars div{flex:1;display:flex;flex-direction:column;justify-content:flex-end;align-items:center;font-size:.75rem;color:var(--muted);gap:4px}
.fees-bars i{display:block;width:100%;max-width:56px;background:var(--c7);opacity:.5;border-radius:6px 6px 2px 2px}
.fees-bars .now i{background:var(--accent);opacity:1}
.quality{border-left:4px solid var(--accent)}
.quality.attention{border-left-color:var(--c2)}
.quality dl{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:12px;margin:0 0 12px}
.quality dt{color:var(--muted);font-size:.8rem}
.quality dd{margin:0;font:600 1.3rem var(--serif)}
.fine{color:var(--muted);font-size:.82rem}
footer{margin-top:32px;color:var(--muted);font-size:.82rem;display:flex;flex-wrap:wrap;gap:8px 24px;justify-content:space-between}
.sr{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0);white-space:nowrap}
a{color:var(--accent)}
:focus-visible{outline:3px solid var(--c3);outline-offset:2px;border-radius:4px}
@media print{
  body{background:#fff;color:#000}.wrap{padding:0;max-width:none}
  .card{box-shadow:none;break-inside:avoid;border-color:#ccc}
  :root{--surface:#fff;--bg:#fff}
}
"""

_LOGO = (
    '<svg viewBox="0 0 40 40" role="img" aria-label="mpesa-ledger logo"><rect width="40" height="40" '
    'rx="10" fill="#14213d"/><path d="M11 12h18M11 20h18M11 28h11" stroke="#f6f3ec" stroke-width="2.2" '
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
        f'<div class="card kpi"><p class="label">{escape(label)}</p>'
        f'<p class="value {cls}"><i>KES</i>{escape(_k(cents))}</p>'
        f'<p class="note">{escape(note)}</p></div>'
    )


def _donut(categories: list[tuple[str, int]]) -> str:
    total = sum(v for _, v in categories) or 1
    top = categories[:6]
    rest = sum(v for _, v in categories[6:])
    slices = top + ([("Other", rest)] if rest else [])
    circles, legend, offset = [], [], 25.0
    for i, (name, cents) in enumerate(slices):
        pct = 100 * cents / total
        colour = "var(--c7)" if name == "Other" else f"var(--c{i + 1})"
        gap = 0.7 if len(slices) > 1 else 0.0
        circles.append(
            f'<circle cx="21" cy="21" r="15.9155" fill="none" stroke="{colour}" stroke-width="5.2" '
            f'stroke-dasharray="{max(pct - gap, 0.1):.3f} {100 - max(pct - gap, 0.1):.3f}" '
            f'stroke-dashoffset="{offset:.3f}"><title>{escape(name)}: KES {escape(_k(cents))}</title></circle>'
        )
        offset -= pct
        legend.append(
            f'<li><span class="dot" style="background:{colour}"></span><span>{escape(name)}</span>'
            f'<span class="amt">{escape(_k(cents))}</span><span class="pct">{pct:.0f}%</span></li>'
        )
    label = "; ".join(f"{n} {100 * c / total:.0f}%" for n, c in slices)
    svg = (
        f'<svg class="donut" viewBox="0 0 42 42" role="img" aria-label="Spending by category: {escape(label)}">'
        '<circle cx="21" cy="21" r="15.9155" fill="none" stroke="var(--track)" stroke-width="5.2"/>'
        + "".join(circles)
        + '<text x="21" y="20" text-anchor="middle" font-size="3" style="fill:var(--muted)">spent</text>'
        f'<text x="21" y="25" text-anchor="middle" font-size="4.2" font-weight="600" '
        f'font-family="var(--serif)">{escape(_k(total))}</text></svg>'
    )
    return f'<div class="donut-row">{svg}<ul class="legend">{"".join(legend)}</ul></div>'


def _daily(daily: list[tuple[date, int]]) -> str:
    peak = max((c for _, c in daily), default=0)
    if peak == 0:
        return '<p class="empty">No spending recorded this month.</p>'
    n = len(daily)
    w, h, pad_b = 600.0, 130.0, 18.0
    slot = w / n
    bw = max(slot - 3, 2)
    avg = sum(c for _, c in daily) / n
    peak_idx = max(range(n), key=lambda i: daily[i][1])
    bars = []
    for i, (d, c) in enumerate(daily):
        bh = (h - pad_b - 12) * c / peak if c else 0
        x = i * slot + (slot - bw) / 2
        cls = "bar peak" if i == peak_idx else "bar"
        bars.append(
            f'<rect class="{cls}" x="{x:.1f}" y="{h - pad_b - bh:.1f}" width="{bw:.1f}" height="{max(bh, 0.0):.1f}" '
            f'rx="2"><title>{d:%d %b}: KES {escape(_k(c))}</title></rect>'
        )
    avg_y = h - pad_b - (h - pad_b - 12) * avg / peak
    ticks = "".join(
        f'<text class="axis" x="{i * slot + slot / 2:.1f}" y="{h - 4:.0f}" text-anchor="middle">{daily[i][0].day}</text>'
        for i in range(0, n, 5)
    )
    pd = daily[peak_idx][0]
    return (
        f'<svg viewBox="0 0 {w:.0f} {h:.0f}" role="img" aria-label="Daily spending; busiest day {pd:%d %B} at '
        f'KES {escape(_k(peak))}; average KES {escape(_k(round(avg / 100) * 100))} a day">'
        f'<line class="avg" x1="0" x2="{w:.0f}" y1="{avg_y:.1f}" y2="{avg_y:.1f}"/>{"".join(bars)}{ticks}</svg>'
        f'<p class="caption">Busiest day: {pd:%d %b}, KES {escape(_k(peak))}. Dashed line: average of '
        f"KES {escape(_k(round(avg / 100) * 100))} a day.</p>"
    )


def _payees(s: MonthSummary) -> str:
    if not s.top_payees:
        return '<p class="empty">No payments to show.</p>'
    top = s.top_payees[0].total_cents or 1
    rows = []
    for p in s.top_payees:
        rows.append(
            f'<div class="row"><span class="name">{escape(p.label.title())}</span>'
            f'<span class="num">KES {escape(_k(p.total_cents))}</span>'
            f'<div class="meter" aria-hidden="true"><span style="width:{100 * p.total_cents / top:.1f}%"></span></div>'
            f'<span class="meta">{p.count} payment{"s" if p.count != 1 else ""}</span></div>'
        )
    return "".join(rows)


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
        rows.append(
            f'<div class="row {b.status}"><span class="name">{escape(b.category)}</span>'
            f'<span class="num">{escape(_k(b.spent_cents))} / {escape(_k(b.limit_cents))}</span>'
            f'<div class="meter" role="img" aria-label="{b.fraction:.0%} of the {escape(b.category)} budget used">'
            f'<span style="width:{pct:.1f}%"></span></div><span class="meta">{meta}</span></div>'
        )
    return "".join(rows) or '<p class="empty">No budgets apply to this month.</p>'


def _fees(s: MonthSummary) -> str:
    f = s.fees
    months = list(f.by_month.items())[-6:]
    top = max((c for _, c in months), default=1) or 1
    bars = "".join(
        f'<div class="{"now" if m == s.month else ""}"><i style="height:{max(64 * c / top, 4):.0f}px" '
        f'title="KES {escape(_k(c))}"></i>{date(int(m[:4]), int(m[5:]), 1):%b}</div>'
        for m, c in months
    )
    this = s.fees_cents
    lines = [
        f'<p style="margin:0 0 4px"><b>KES {escape(_k(this))}</b> in transaction costs this month'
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
    lines.append(f'<div class="fees-bars" role="img" aria-label="Fees paid per month">{bars}</div>')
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
        chips = "".join(
            f'<span class="chip{" bad" if k == "duplicate" else ""}">{escape(_FLAG_LABELS[k])}</span>'
            for k in fl.kinds
        )
        items.append(
            f"<li><span>{chips}</span><span>{escape(fl.label.title())} "
            f'<span class="muted">&middot; {fl.ts:%d %b %H:%M}</span></span>'
            f'<b>KES {escape(_k(fl.amount_cents))}</b><span class="why">{escape(fl.reason)}</span></li>'
        )
    return f'<ul class="items">{"".join(items)}</ul>'


def _recurring(s: MonthSummary) -> str:
    out = [r for r in s.recurring if r.direction == "out"][:6]
    inc = [r for r in s.recurring if r.direction == "in"][:2]
    if not out and not inc:
        return '<p class="empty">Not enough history to spot repeating payments yet.</p>'
    items = []
    for r in inc + out:
        arrow = "In" if r.direction == "in" else "Out"
        amount = f"KES {_k(r.typical_cents)}" + ("" if r.amount_stable else " (varies)")
        items.append(
            f'<li><span class="chip {"ok" if r.direction == "in" else ""}">{arrow}</span>'
            f'<span>{escape(r.label.title())} <span class="muted">&middot; {_PERIOD_LABELS[r.period]}</span></span>'
            f"<b>{escape(amount)}</b>"
            f'<span class="why">{r.count} times; next expected around {r.next_expected:%d %b}</span></li>'
        )
    return f'<ul class="items">{"".join(items)}</ul>'


def _quality(s: MonthSummary) -> str:
    integ = s.integrity
    gaps_all = integ.gaps
    unparsed = Counter(u.reason for u in s.unparsed)
    attention = bool(gaps_all or s.unparsed)
    stats = (
        f"<dl><div><dt>Messages in ledger</dt><dd>{len(integ.ordered)}</dd></div>"
        f"<div><dt>Balance-checked</dt><dd>{integ.checked}</dd></div>"
        f"<div><dt>Unparsed</dt><dd>{len(s.unparsed)}</dd></div>"
        f"<div><dt>Gaps found</dt><dd>{len(gaps_all)}</dd></div></dl>"
    )
    body = []
    if gaps_all:
        items = "".join(
            f'<li><span class="chip">{"This month" if g in s.gaps else "Earlier"}</span>'
            f"<span>{escape(g.describe())}</span><span></span></li>"
            for g in gaps_all
        )
        body.append(f'<ul class="items">{items}</ul>')
        body.append(
            f'<p class="fine">Net KES {escape(_k(integ.unaccounted_cents))} unaccounted for. The balances prove something '
            "happened that no message in this data explains; the tool does not guess what.</p>"
        )
    else:
        body.append(
            '<p><span class="chip ok">Clean</span> Every balance follows from the one before it.</p>'
        )
    if unparsed:
        rows = "".join(
            f"<li>{n} &times; {escape(reason)}</li>" for reason, n in unparsed.most_common()
        )
        body.append(
            f'<p class="fine" style="margin-top:12px"><b>Unparsed messages</b> are kept aside, never guessed at:</p>'
            f'<ul class="fine" style="margin:4px 0 0;padding-left:18px">{rows}</ul>'
        )
    return (
        f'<section class="card quality{" attention" if attention else ""}" aria-labelledby="dq">'
        f'<h2 id="dq">Data quality<small>all imported data</small></h2>{stats}{"".join(body)}</section>'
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
    banner = '<span class="pill">Synthetic sample data</span>' if synthetic else ""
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
<div class="wrap">
<header class="top">
  <div class="brand">{_LOGO}<div><b>mpesa-ledger</b><span>Private, local-first M-Pesa ledger</span></div></div>
  {banner}
</header>
<main>
<h1>{escape(month_name)}</h1>
<p class="sub">{s.transaction_count} messages from {s.first_day:%d %b} to {s.last_day:%d %b %Y}. Amounts in Kenyan shillings (KES).</p>

<section class="grid kpis" aria-label="Month at a glance">
  {_kpi("Money in", s.money_in_cents, "Received, plus cash deposits")}
  {_kpi("Money out", s.money_out_cents, "Net of reversals")}
  {_kpi("Fees paid", s.fees_cents, "Transaction costs")}
  {_kpi("Net", s.net_cents, "In, minus out, minus fees", net_cls)}
  {closing}
</section>
<p class="fine" style="margin:-4px 2px 16px">{escape(fuliza)}</p>

<section class="grid two">
  <div class="card" aria-labelledby="cat"><h2 id="cat">Where the money went</h2>{_donut(s.categories) if s.categories else '<p class="empty">No spending this month.</p>'}</div>
  <div class="card bars" aria-labelledby="day"><h2 id="day">Spending by day</h2>{_daily(s.daily_out)}</div>
</section>

<section class="grid two">
  <div class="card" aria-labelledby="payees"><h2 id="payees">Top payees<small>excluding cash withdrawals</small></h2>{_payees(s)}</div>
  <div class="card" aria-labelledby="bud"><h2 id="bud">Budgets</h2>{_budgets(s, has_budget)}</div>
</section>

<section class="grid two">
  <div class="card" aria-labelledby="fees"><h2 id="fees">Fees</h2>{_fees(s)}</div>
  <div class="card" aria-labelledby="flags"><h2 id="flags">Worth a second look</h2>{_flags(s)}</div>
</section>

<section class="grid two">
  <div class="card" aria-labelledby="rec"><h2 id="rec">Repeating payments<small>found from timing</small></h2>{_recurring(s)}</div>
  {_quality(s)}
</section>
</main>
<footer>
  <span>Generated locally by mpesa-ledger {__version__}. Nothing in this file was sent anywhere; it loads no scripts, fonts or images.</span>
  <span>Independent open-source tool, not affiliated with any mobile-money provider.</span>
</footer>
</div>
</body>
</html>
"""
