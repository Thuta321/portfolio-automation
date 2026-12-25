#!/usr/bin/env python3
"""Build a static web dashboard (docs/index.html) from the portfolio data.

Reads holdings.csv + daily_snapshot.csv, reuses portfolio.py to fetch
current prices, and writes a single self-contained HTML file — no server,
no JavaScript framework, no API keys.

By category, By ticker and By broker are charts (not tables), each with
a $ / % toggle. The full data for each chart is downloadable as CSV
from a button below the chart — no data table is shown on the page.

Run after portfolio.py:
    python portfolio.py
    python generate_site.py

The GitHub Actions workflow does both steps every morning, then commits
docs/index.html so GitHub Pages can serve it.
"""

import csv
import html
import json
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

from portfolio import BASE, HOLDINGS_CSV, SNAPSHOT_CSV, build_rows, get_prices

OUT = BASE / "docs" / "index.html"


def pcts_rounded(fractions):
    """Round fractions to 0.1% (one decimal) so they sum to exactly 100.0.

    Plain rounding can give 99.9% or 100.1% — e.g. 73.74 + 13.05 + 9.09
    + 3.58 + 0.54 rounds to 73.7 + 13.0 + 9.1 + 3.6 + 0.5 = 99.9.
    Largest-remainder: floor each to 0.1%, then hand the leftover 0.1s
    to the values with the largest remainders.
    """
    exact = [f * 1000 for f in fractions]  # tenths of a percent
    base = [int(x) for x in exact]
    leftover = 1000 - sum(base)
    order = sorted(range(len(fractions)), key=lambda i: -(exact[i] - base[i]))
    for i in order[:leftover]:
        base[i] += 1
    return [b / 10 for b in base]


def load_history():
    rows = []
    if SNAPSHOT_CSV.exists():
        with open(SNAPSHOT_CSV, newline="") as f:
            rows = list(csv.DictReader(f))
    return rows


def brow(label, sub, value, pct, max_pct):
    """One horizontal bar row. data-value / data-pct let the $ / % toggle
    switch the label (and bar width) without reloading the page."""
    width = (pct / max_pct * 100 if max_pct else 0)
    sub_html = f" <span class=muted>{html.escape(sub)}</span>" if sub else ""
    return (
        f"<div class=brow data-value=\"{value:.2f}\" data-pct=\"{pct:.1f}\">"
        f"<span class=blabel>{html.escape(label)}{sub_html}</span>"
        f"<span class=bbar><span style='width:{width:.1f}%'></span></span>"
        f"<span class=bval>{pct:.1f}%</span></div>"
    )


CSS = """
body{font-family:system-ui,-apple-system,sans-serif;max-width:760px;margin:32px auto;padding:0 16px;color:#1a1a1a;line-height:1.5}
.muted{color:#666;font-size:.85em} .num{text-align:right;white-space:nowrap}
h1{margin-bottom:0} h2{margin-top:32px}
.cards{display:flex;gap:12px;flex-wrap:wrap;margin:16px 0}
.card{border:1px solid #ddd;border-radius:10px;padding:12px 16px;flex:1;min-width:140px}
.card .big{font-size:1.5em;font-weight:700} .up{color:#0a7a2f} .down{color:#b00020}
table{width:100%;border-collapse:collapse} th,td{padding:8px 6px;border-bottom:1px solid #eee;text-align:left} th{color:#666;font-size:.85em}
.chart{width:100%;height:auto} .chart-label{font-size:11px;fill:#666}
.brow{display:flex;align-items:center;gap:10px;margin:6px 0} .blabel{width:190px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.bbar{flex:1;background:#e8eef4;border-radius:4px;height:14px} .bbar span{display:block;background:#1f4e79;height:14px;border-radius:4px} .bval{width:90px;text-align:right;font-weight:600;white-space:nowrap}
.toggle{display:inline-flex;border:1px solid #ccc;border-radius:8px;overflow:hidden;margin:4px 0 12px}
.toggle button{border:0;background:#fff;color:#1a1a1a;padding:6px 14px;font-size:.9em;cursor:pointer}
.toggle button.active{background:#1f4e79;color:#fff;font-weight:600}
.dl{border:1px solid #1f4e79;background:#fff;color:#1f4e79;border-radius:8px;padding:6px 12px;font-size:.9em;cursor:pointer;margin-top:10px}
.dl:hover{background:#e8eef4}
footer{margin-top:32px;color:#666;font-size:.85em}
@media (prefers-color-scheme: dark){
body{background:#121212;color:#e8e8e8}
.muted{color:#999} .card{border-color:#333;background:#1a1a1a}
th,td{border-bottom-color:#2a2a2a} th{color:#999}
.bbar{background:#2a3440} .bbar span{background:#6ea8d8}
.up{color:#4ade80} .down{color:#f87171}
.chart polyline{stroke:#6ea8d8} .chart-label{fill:#999}
.toggle{border-color:#444} .toggle button{background:#1a1a1a;color:#e8e8e8} .toggle button.active{background:#6ea8d8;color:#121212}
.dl{border-color:#6ea8d8;background:#1a1a1a;color:#6ea8d8} .dl:hover{background:#2a3440}
footer{color:#999}
}
"""

JS = """
<script>
const CAT_DATA = __CAT_JSON__;
const TICKER_DATA = __TICKER_JSON__;
const BROKER_DATA = __BROKER_JSON__;
function setMode(chartId, mode, btn){
  var chart=document.getElementById(chartId);
  var maxVal=parseFloat(chart.dataset.maxValue);
  var maxPct=parseFloat(chart.dataset.maxPct);
  chart.querySelectorAll('.brow').forEach(function(row){
    var val=parseFloat(row.dataset.value);
    var pct=parseFloat(row.dataset.pct);
    var label=row.querySelector('.bval');
    var bar=row.querySelector('.bbar span');
    if(mode==='dollar'){
      label.textContent='$'+val.toLocaleString('en-US',{minimumFractionDigits:2,maximumFractionDigits:2});
      bar.style.width=(maxVal?val/maxVal*100:0)+'%';
    } else {
      label.textContent=pct.toFixed(1)+'%';
      bar.style.width=(maxPct?pct/maxPct*100:0)+'%';
    }
  });
  document.querySelectorAll('.toggle[data-chart="'+chartId+'"] button').forEach(function(b){b.classList.remove('active');});
  if(btn) btn.classList.add('active');
}
function csvCell(v){ v=String(v==null?'':v); return /[",\\n]/.test(v)?'"'+v.replace(/"/g,'""')+'"':v; }
function downloadCSV(kind){
  var data, headers, filename;
  if(kind==='category'){ data=CAT_DATA; headers=['category','value_usd','pct_of_total']; filename='by-category.csv'; }
  else if(kind==='broker'){ data=BROKER_DATA; headers=['broker','value_usd','pct_of_total','holdings_count']; filename='by-broker.csv'; }
  else { data=TICKER_DATA; headers=['ticker','name','category','broker','quantity','avg_cost_usd','price_usd','value_usd','pct_of_total','cost_usd','unrealised_pnl_usd','pnl_pct_from_avg']; filename='by-ticker.csv'; }
  var lines=[headers.join(',')];
  data.forEach(function(r){ lines.push(headers.map(function(h){return csvCell(r[h]);}).join(',')); });
  var blob=new Blob([lines.join('\\n')],{type:'text/csv'});
  var a=document.createElement('a'); a.href=URL.createObjectURL(blob); a.download=filename;
  document.body.appendChild(a); a.click(); a.remove();
  setTimeout(function(){URL.revokeObjectURL(a.href);},1000);
}
</script>
"""


def main():
    with open(HOLDINGS_CSV, newline="") as f:
        holdings = list(csv.DictReader(f))
    prices = get_prices(holdings)
    rows, total_value, total_cost, by_category = build_rows(holdings, prices)
    history = load_history()
    updated = datetime.now(timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M %Z")
    pnl = total_value - total_cost
    pnl_pct = pnl / total_cost * 100 if total_cost else 0

    rows_sorted = sorted(rows, key=lambda r: -r["pct"])
    ticker_pcts = pcts_rounded([r["pct"] for r in rows_sorted])
    for r, pct in zip(rows_sorted, ticker_pcts):
        r["pct_display"] = pct
    max_ticker_value = max((r["value"] for r in rows_sorted), default=0)
    max_ticker_pct = ticker_pcts[0] if ticker_pcts else 0

    # By ticker chart — descending by value / %.
    ticker_chart = "\n".join(
        brow(r["ticker"], f"{r['category']} · {r['broker']}",
             r["value"], r["pct_display"], max_ticker_pct)
        for r in rows_sorted
    )

    # By broker chart — value grouped by the broker column in holdings.csv,
    # descending by value. Cash has no broker ("—" in holdings.csv).
    by_broker = defaultdict(float)
    broker_counts = defaultdict(int)
    for r in rows:
        by_broker[r["broker"]] += r["value"]
        broker_counts[r["broker"]] += 1
    brokers_sorted = sorted(by_broker.items(), key=lambda x: -x[1])
    broker_pcts = pcts_rounded([val / total_value for _, val in brokers_sorted])
    max_broker_value = max((val for _, val in brokers_sorted), default=0)
    max_broker_pct = broker_pcts[0] if broker_pcts else 0
    broker_chart = "\n".join(
        brow(broker,
             f"{broker_counts[broker]} holding{'s' if broker_counts[broker] != 1 else ''}",
             val, pct, max_broker_pct)
        for (broker, val), pct in zip(brokers_sorted, broker_pcts)
    )

    cats_sorted = sorted(by_category.items(), key=lambda x: -x[1])
    cat_pcts = pcts_rounded([val / total_value for _, val in cats_sorted])
    max_cat_value = max((val for _, val in cats_sorted), default=0)
    max_cat_pct = cat_pcts[0] if cat_pcts else 0
    cat_chart = "\n".join(
        brow(cat, "", val, pct, max_cat_pct)
        for (cat, val), pct in zip(cats_sorted, cat_pcts)
    )

    # Data behind the CSV downloads (not shown as tables on the page).
    cat_data = [
        {"category": cat, "value_usd": round(val, 2), "pct_of_total": pct}
        for (cat, val), pct in zip(cats_sorted, cat_pcts)
    ]
    ticker_data = [
        {
            "ticker": r["ticker"],
            "name": r.get("name", r["ticker"]),
            "category": r["category"],
            "broker": r["broker"],
            "quantity": r["quantity"],
            "avg_cost_usd": round(r["avg_cost"], 4),
            "price_usd": round(r["price"], 4),
            "value_usd": round(r["value"], 2),
            "pct_of_total": r["pct_display"],
            "cost_usd": round(r["cost"], 2),
            "unrealised_pnl_usd": round(r["pnl"], 2),
            "pnl_pct_from_avg": round(
                (r["pnl"] / r["cost"] * 100 if r["cost"] else 0), 1),
        }
        for r in rows_sorted
    ]
    broker_data = [
        {"broker": broker, "value_usd": round(val, 2), "pct_of_total": pct,
         "holdings_count": broker_counts[broker]}
        for (broker, val), pct in zip(brokers_sorted, broker_pcts)
    ]

    hist_rows = "\n".join(
        f"<tr><td>{html.escape(h['date'])}</td><td class=num>${float(h['total_value']):,.2f}</td>"
        f"<td class=num>${float(h.get('ETF') or 0):,.2f}</td><td class=num>${float(h.get('Crypto') or 0):,.2f}</td>"
        f"<td class=num>${float(h.get('Cash') or 0):,.2f}</td><td class=num>${float(h.get('Gold / Commodity') or 0):,.2f}</td>"
        f"<td class=num>${float(h.get('Mutual fund / Unit trust') or 0):,.2f}</td></tr>"
        for h in history
    )
    # Simple SVG line chart of total value over time
    chart = ""
    if len(history) >= 2:
        vals = [float(h["total_value"]) for h in history]
        dates = [h["date"] for h in history]
        lo, hi = min(vals), max(vals)
        span = (hi - lo) or 1
        pts = []
        for i, v in enumerate(vals):
            x = 20 + i * (560 / max(len(vals) - 1, 1))
            y = 130 - (v - lo) / span * 100
            pts.append(f"{x:.0f},{y:.0f}")
        chart = f"""
        <h2>Total value over time</h2>
        <svg viewBox="0 0 600 150" class="chart"><polyline points="{' '.join(pts)}" fill="none" stroke="#1f4e79" stroke-width="2"/>
        <text x="20" y="20" class="chart-label">${hi:,.0f}</text>
        <text x="20" y="145" class="chart-label">${lo:,.0f} · {html.escape(dates[0])} to {html.escape(dates[-1])}</text></svg>"""

    js = JS.replace("__CAT_JSON__", json.dumps(cat_data)).replace(
        "__TICKER_JSON__", json.dumps(ticker_data)).replace(
        "__BROKER_JSON__", json.dumps(broker_data))

    # NOTE: keep these out of the f-string below. Python 3.11 and older
    # forbid a backslash inside an f-string {...} expression, and report
    # the error at the closing """ of the f-string (line 268 in the
    # previous version) — not at the line that actually causes it.
    pnl_class = "up" if pnl >= 0 else "down"
    hist_fallback = "<tr><td colspan=7 class=muted>No history yet — run portfolio.py on more days.</td></tr>"

    page = f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><meta name="color-scheme" content="light dark">
<title>My Portfolio</title>
<style>{CSS}</style></head><body>
<h1>My Portfolio</h1>
<p class="muted">Updated {html.escape(updated)} · Base currency USD · Prices are latest closes, not live. Not investment advice.</p>
<div class="cards">
<div class="card">Total value<div class="big">${total_value:,.2f}</div></div>
<div class="card">Total cost<div class="big">${total_cost:,.2f}</div></div>
<div class="card">Unrealised P/L<div class="big {pnl_class}">${pnl:,.2f} ({pnl_pct:+.1f}%)</div></div>
</div>

<h2>By category</h2>
<div class="toggle" data-chart="cat-chart"><button class="active" onclick="setMode('cat-chart','pct',this)">%</button><button onclick="setMode('cat-chart','dollar',this)">$</button></div>
<div id="cat-chart" data-max-value="{max_cat_value:.2f}" data-max-pct="{max_cat_pct:.1f}">
{cat_chart}
</div>
<p class="muted">Total ${total_value:,.2f} · 100.0%</p>
<button class="dl" onclick="downloadCSV('category')">Download CSV</button>

<h2>By ticker</h2>
<div class="toggle" data-chart="ticker-chart"><button class="active" onclick="setMode('ticker-chart','pct',this)">%</button><button onclick="setMode('ticker-chart','dollar',this)">$</button></div>
<div id="ticker-chart" data-max-value="{max_ticker_value:.2f}" data-max-pct="{max_ticker_pct:.1f}">
{ticker_chart}
</div>
<button class="dl" onclick="downloadCSV('ticker')">Download CSV</button>

<h2>By broker</h2>
<div class="toggle" data-chart="broker-chart"><button class="active" onclick="setMode('broker-chart','pct',this)">%</button><button onclick="setMode('broker-chart','dollar',this)">$</button></div>
<div id="broker-chart" data-max-value="{max_broker_value:.2f}" data-max-pct="{max_broker_pct:.1f}">
{broker_chart}
</div>
<button class="dl" onclick="downloadCSV('broker')">Download CSV</button>

{chart}
<h2>Daily history</h2>
<table><tr><th>Date</th><th class=num>Total</th><th class=num>ETF</th><th class=num>Crypto</th><th class=num>Cash</th><th class=num>Gold</th><th class=num>Mutual fund</th></tr>{hist_rows or hist_fallback}</table>
<footer>Built by portfolio.py + generate_site.py. Holdings are in holdings.csv — edit that file, not this page.</footer>
{js}
</body></html>"""

    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(page, encoding="utf-8")
    print(f"Site saved: {OUT}  (total ${total_value:,.2f})")


if __name__ == "__main__":
    main()
