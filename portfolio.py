#!/usr/bin/env python3
"""
Personal portfolio dashboard — automated daily update.

What it does, in order:
  1. Reads holdings.csv — what you own. Edit this file when you buy/sell.
  2. Fetches the latest close price for each ticker (after market close).
       - ETFs / stocks / gold futures: Yahoo Finance chart API (no API key, no yfinance)
       - Crypto: CoinGecko free API (no API key)
       - Cash: price is always 1
  3. Calculates value, cost, unrealised P/L, % of total, and % by category.
  4. Prints a dashboard to the terminal.
  5. Appends one row to daily_snapshot.csv — but only once per price date,
     so re-running it the same day does not duplicate the row.
  6. Rebuilds dashboard.xlsx from holdings + the snapshot history.

Run it:
  python portfolio.py            # normal run
  python portfolio.py --dry-run  # fetch prices and print, do not write files

Schedule it daily after US close (about 6:30am SGT next morning, or 5:30pm SGT
for LSE closes):
  - Mac/Linux cron:   30 6 * * 1-5  cd /path/to/portfolio-automation && /path/to/.venv/bin/python portfolio.py
  - Windows: Task Scheduler, run python.exe portfolio.py daily at 06:30
  - Or run it in GitHub Actions on a schedule — see README.md.

No API keys, no broker login. Prices are public delayed closes.
This is not investment advice.
"""

import argparse
import csv
import sys
from collections import defaultdict
from datetime import date
from pathlib import Path

import requests
from datetime import datetime, timezone

BASE = Path(__file__).resolve().parent
HOLDINGS_CSV = BASE / "holdings.csv"
SNAPSHOT_CSV = BASE / "daily_snapshot.csv"
MANUAL_PRICES_CSV = BASE / "manual_prices.csv"
DASHBOARD_XLSX = BASE / "dashboard.xlsx"
# The Excel templates in workspace/your_files — updated by portfolio.py too.
def _find_template(name):
    local = BASE / "excel-templates" / name
    if local.exists():
        return local
    return BASE.parent / "your_files" / name


EXCEL_TEMPLATE = _find_template("portfolio-dashboard-template.xlsx")

# ---------------------------------------------------------------- prices

def fetch_yahoo(ticker: str):
    """Return (price, price_date) for a Yahoo ticker, or (None, None).

    Uses Yahoo's public chart API directly (no yfinance, no API key).
    Returns the latest available daily close — on a holiday that is the
    previous trading day's close.
    """
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{ticker}"
    resp = requests.get(url, params={"range": "5d", "interval": "1d"},
                        headers={"User-Agent": "Mozilla/5.0"}, timeout=20)
    resp.raise_for_status()
    result = resp.json()["chart"]["result"][0]
    closes = result["indicators"]["quote"][0]["close"]
    stamps = result["timestamp"]
    for close, ts in zip(reversed(closes), reversed(stamps)):
        if close is not None:
            return float(close), datetime.fromtimestamp(ts, tz=timezone.utc).date()
    return None, None


def fetch_coingecko(ids):
    """Return {id: price} from CoinGecko's free simple-price endpoint."""
    url = "https://api.coingecko.com/api/v3/simple/price"
    resp = requests.get(url, params={"ids": ",".join(ids), "vs_currencies": "usd"}, timeout=20)
    resp.raise_for_status()
    data = resp.json()
    return {coin: float(data[coin]["usd"]) for coin in ids if coin in data}


def load_manual_prices():
    """Read manual_prices.csv -> {ticker: (price, date, source)}.

    For unit trusts / ILPs like Manulife MGTE2, which Yahoo does not
    carry, put the latest NAV per unit here by hand.
    """
    out = {}
    if not MANUAL_PRICES_CSV.exists():
        return out
    with open(MANUAL_PRICES_CSV, newline="") as f:
        for row in csv.DictReader(f):
            try:
                price = float(row["price"])
            except (KeyError, TypeError, ValueError):
                continue
            pdate = None
            if row.get("date"):
                try:
                    pdate = date.fromisoformat(row["date"].strip())
                except ValueError:
                    pdate = None
            out[row["ticker"].strip().upper()] = (price, pdate or date.today(), row.get("source", "manual").strip() or "manual")
    return out


def fetch_fx_sgd_per_usd():
    """USD/SGD rate (SGD per 1 USD) from Yahoo, e.g. ~1.30. Returns None on failure."""
    try:
        price, _ = fetch_yahoo("USDSGD=X")
        return price
    except Exception:
        return None


def get_prices(holdings):
    """Fetch one price per holding. Returns {ticker: (price, price_date, source)}."""
    prices = {}
    manual = load_manual_prices()
    crypto_ids = [h["price_ticker"] for h in holdings if h["price_source"] == "coingecko"]
    crypto_prices = fetch_coingecko(crypto_ids) if crypto_ids else {}
    today = date.today()

    for h in holdings:
        ticker, source, pticker = h["ticker"], h["price_source"], h["price_ticker"]
        if ticker.upper() in manual:
            prices[ticker] = manual[ticker.upper()]
        elif source == "manual":
            prices[ticker] = (1.0, today, "manual (cash)")
        elif source == "coingecko":
            price = crypto_prices.get(pticker)
            prices[ticker] = (price, today, "CoinGecko") if price else (None, None, "CoinGecko FAILED")
        elif source == "yahoo":
            price, pdate = fetch_yahoo(pticker)
            prices[ticker] = (price, pdate, f"Yahoo {pticker}") if price else (None, None, f"Yahoo {pticker} FAILED")
        else:
            prices[ticker] = (None, None, f"unknown source {source}")
    return prices


# ---------------------------------------------------------------- maths

def build_rows(holdings, prices):
    # Auto FX: holdings in SGD are converted to USD at the current
    # USD/SGD rate, so you can enter a Manulife NAV in SGD as-is.
    # Only fetched if at least one holding is in SGD.
    fx = None
    if any((h.get("currency") or "USD").strip().upper() == "SGD" for h in holdings):
        fx = fetch_fx_sgd_per_usd()
        if fx:
            print(f"FX: 1 USD = {fx:.4f} SGD (Yahoo USDSGD=X)")
        else:
            print("  !! FX rate unavailable — SGD holdings will be skipped", file=sys.stderr)
    rows = []
    for h in holdings:
        qty = float(h["quantity"])
        avg = float(h["avg_cost"])
        price, pdate, source = prices[h["ticker"]]
        if price is None:
            print(f"  !! no price for {h['ticker']} ({source}) — skipping it", file=sys.stderr)
            continue
        currency = (h.get("currency") or "USD").strip().upper()
        if currency == "SGD":
            if not fx:
                continue
            price_usd, avg_usd = price / fx, avg / fx
        elif currency == "USD":
            price_usd, avg_usd = price, avg
        else:
            print(f"  !! {h['ticker']}: currency {currency} not supported (use USD or SGD) — skipping it", file=sys.stderr)
            continue
        value = qty * price_usd
        cost = qty * avg_usd
        rows.append({
            **h, "quantity": qty, "avg_cost": avg_usd, "price": price_usd,
            "price_date": pdate, "source": source, "currency": currency,
            "price_native": price, "avg_native": avg,
            "value": value, "cost": cost, "pnl": value - cost,
        })
    total_value = sum(r["value"] for r in rows)
    total_cost = sum(r["cost"] for r in rows)
    for r in rows:
        r["pct"] = r["value"] / total_value if total_value else 0
    by_category = defaultdict(float)
    for r in rows:
        by_category[r["category"]] += r["value"]
    return rows, total_value, total_cost, by_category


# ---------------------------------------------------------------- output

def print_dashboard(rows, total_value, total_cost, by_category):
    print(f"\nTotal value:  ${total_value:,.2f}")
    print(f"Total cost:   ${total_cost:,.2f}")
    print(f"Unrealised:   ${total_value - total_cost:,.2f}  ({(total_value - total_cost) / total_cost * 100:.1f}%)\n")
    print(f"{'Ticker':<10} {'Category':<16} {'Qty':>10} {'Price':>12} {'Value':>14} {'% total':>8}")
    for r in sorted(rows, key=lambda x: -x["value"]):
        native = f" ({r['currency']} {r['price_native']:,.2f})" if r.get("currency") == "SGD" else ""
        print(f"{r['ticker']:<10} {r['category']:<16} {r['quantity']:>10,.4f} "
              f"${r['price']:>11,.2f} ${r['value']:>13,.2f} {r['pct']:>7.1%}{native}")
    print("\nBy category:")
    for cat, val in sorted(by_category.items(), key=lambda x: -x[1]):
        print(f"  {cat:<16} ${val:>12,.2f}  {val / total_value:.1%}")


def append_snapshot(rows, total_value, by_category, price_date):
    """Save one row per price date. If the date already exists (e.g. you
    added a holding intraday, like MGTE2), UPDATE that row instead of
    skipping it — otherwise the history total stays stale and no longer
    matches the By category total. Returns True if a row was written."""
    fieldnames = ["date", "total_value", "ETF", "Individual stock", "Crypto", "Cash", "Gold / Commodity", "Mutual fund / Unit trust"]
    row = {"date": str(price_date), "total_value": round(total_value, 2)}
    for cat in fieldnames[2:]:
        row[cat] = round(by_category.get(cat, 0.0), 2)
    existing = []
    if SNAPSHOT_CSV.exists():
        with open(SNAPSHOT_CSV, newline="") as f:
            existing = list(csv.DictReader(f))
    # Backfill the new column for old rows that don't have it
    for r in existing:
        r.setdefault("Mutual fund / Unit trust", 0.0)
    updated = False
    for i, r in enumerate(existing):
        if r["date"] == str(price_date):
            existing[i] = row
            updated = True
    if not updated:
        existing.append(row)
    with open(SNAPSHOT_CSV, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        w.writeheader()
        w.writerows(existing)
    print(f"\nSnapshot {'updated' if updated else 'saved'}: {price_date} — total ${total_value:,.2f}")
    return True


def write_dashboard_xlsx(rows, total_value, total_cost):
    """Rebuild dashboard.xlsx from the current holdings + snapshot history."""
    from openpyxl import Workbook
    from openpyxl.styles import Font

    wb = Workbook()
    ws = wb.active
    ws.title = "Dashboard"
    ws["A1"] = "Portfolio Dashboard — generated by portfolio.py"
    ws["A1"].font = Font(bold=True, size=14)
    ws["A3"] = "Total value (USD)"; ws["B3"] = round(total_value, 2)
    ws["A4"] = "Total cost (USD)"; ws["B4"] = round(total_cost, 2)
    ws["A5"] = "Unrealised P/L (USD)"; ws["B5"] = round(total_value - total_cost, 2)
    headers = ["Ticker", "Category", "Broker", "Quantity", "Price", "Value (USD)", "% of total", "Cost (USD)", "Unrealised (USD)"]
    for j, h in enumerate(headers, start=1):
        ws.cell(row=7, column=j, value=h).font = Font(bold=True)
    for i, r in enumerate(sorted(rows, key=lambda x: -x["value"]), start=8):
        ws.cell(row=i, column=1, value=r["ticker"])
        ws.cell(row=i, column=2, value=r["category"])
        ws.cell(row=i, column=3, value=r["broker"])
        ws.cell(row=i, column=4, value=r["quantity"])
        ws.cell(row=i, column=5, value=round(r["price"], 4))
        ws.cell(row=i, column=6, value=round(r["value"], 2))
        ws.cell(row=i, column=7, value=round(r["pct"], 4)).number_format = "0.0%"
        ws.cell(row=i, column=8, value=round(r["cost"], 2))
        ws.cell(row=i, column=9, value=round(r["pnl"], 2))
    if SNAPSHOT_CSV.exists():
        log = wb.create_sheet("Daily Log")
        with open(SNAPSHOT_CSV, newline="") as f:
            for i, row in enumerate(csv.reader(f), start=1):
                for j, v in enumerate(row, start=1):
                    log.cell(row=i, column=j, value=v).font = Font(bold=True) if i == 1 else Font()
    wb.save(DASHBOARD_XLSX)
    print(f"Dashboard saved: {DASHBOARD_XLSX}")



def update_excel_template(rows, total_value, total_cost, by_category, snapshot_date):
    """Also update portfolio-dashboard-template.xlsx in your_files/.

    Writes the current holdings + prices into its Holdings/Prices sheets
    (its formulas then recompute Dashboard), and appends today's totals
    as values to its Daily Log. If the template file is not there
    (e.g. on GitHub, where only this folder is uploaded), it is skipped.
    Returns True if the template was updated.
    """
    if not EXCEL_TEMPLATE.exists():
        print(f"Excel template not found at {EXCEL_TEMPLATE} — skipping it.")
        return False
    from openpyxl import load_workbook
    from openpyxl.styles import Font

    wb = load_workbook(EXCEL_TEMPLATE)
    max_row = 24  # Holdings rows 5..24 (20 holdings max)
    holdings_rows = sorted(rows, key=lambda x: -x["value"])

    # --- Prices: one row per ticker, USD price, price date ---
    ws = wb["Prices"]
    for r in range(5, 31):
        for c in range(1, 5):
            ws.cell(row=r, column=c).value = None
    for i, r in enumerate(holdings_rows, start=5):
        ws.cell(row=i, column=1, value=r["price_date"]).number_format = "yyyy-mm-dd"
        ws.cell(row=i, column=2, value=r["ticker"])
        ws.cell(row=i, column=3, value=round(r["price"], 4)).number_format = "#,##0.00"
        ws.cell(row=i, column=4, value=r["source"])

    # --- Holdings: values + formulas, rows 5..24 ---
    ws = wb["Holdings"]
    for r in range(5, 26):
        for c in range(1, 13):
            ws.cell(row=r, column=c).value = None
    for i, r in enumerate(holdings_rows, start=5):
        ws.cell(row=i, column=1, value=r["ticker"])
        ws.cell(row=i, column=2, value=r.get("name", r["ticker"]))
        ws.cell(row=i, column=3, value=r["category"])
        ws.cell(row=i, column=4, value=r["broker"])
        ws.cell(row=i, column=5, value=r["quantity"]).number_format = "#,##0.0000"
        ws.cell(row=i, column=6, value=round(r["avg_cost"], 4)).number_format = "#,##0.00"
        ws.cell(row=i, column=7, value=r.get("currency", "USD"))
        ws.cell(row=i, column=8, value=f"=INDEX(Prices!C:C,MATCH(A{i},Prices!B:B,0))").number_format = "#,##0.00"
        ws.cell(row=i, column=9, value=f"=E{i}*H{i}").number_format = "#,##0.00"
        ws.cell(row=i, column=10, value=f"=E{i}*F{i}").number_format = "#,##0.00"
        ws.cell(row=i, column=11, value=f"=I{i}-J{i}").number_format = "#,##0.00"
        ws.cell(row=i, column=12, value=f"=IF(SUM($I$5:$I${max_row})=0,0,I{i}/SUM($I$5:$I${max_row}))").number_format = "0.0%"
    total_row = 5 + len(holdings_rows)
    ws.cell(row=total_row, column=1, value="TOTAL").font = Font(bold=True)
    for col in ("I", "J", "K"):
        ws.cell(row=total_row, column=ord(col) - 64, value=f"=SUM({col}5:{col}{max_row})").number_format = "#,##0.00"
        ws.cell(row=total_row, column=ord(col) - 64).font = Font(bold=True)
    ws.cell(row=total_row, column=12, value=f"=SUM(L5:L{max_row})").number_format = "0.0%"
    ws.cell(row=total_row, column=12).font = Font(bold=True)

    # --- Dashboard: widen the SUM ranges, add Mutual fund category if present ---
    ws = wb["Dashboard"]
    ws["B6"] = f"=SUM(Holdings!I5:I{max_row})"
    ws["B7"] = f"=SUM(Holdings!J5:J{max_row})"
    ws["B8"] = f"=SUM(Holdings!K5:K{max_row})"
    cats = ["ETF", "Individual stock", "Crypto", "Cash", "Gold / Commodity", "Mutual fund / Unit trust"]
    for i, cat in enumerate(cats, start=13):
        ws.cell(row=i, column=1, value=cat)
        ws.cell(row=i, column=2, value=f"=SUMIF(Holdings!C:C,A{i},Holdings!I:I)").number_format = "#,##0.00"
        ws.cell(row=i, column=3, value=f"=IF($B$6=0,0,B{i}/$B$6)").number_format = "0.0%"
    total_cat_row = 13 + len(cats)
    ws.cell(row=total_cat_row, column=1, value="TOTAL").font = Font(bold=True)
    ws.cell(row=total_cat_row, column=2, value=f"=SUM(B13:B{total_cat_row - 1})").number_format = "#,##0.00"
    ws.cell(row=total_cat_row, column=2).font = Font(bold=True)
    ws.cell(row=total_cat_row, column=3, value=f"=SUM(C13:C{total_cat_row - 1})").number_format = "0.0%"
    ws.cell(row=total_cat_row, column=3).font = Font(bold=True)
    # By ticker table, starting two rows below the category total
    hdr = total_cat_row + 2
    for r in range(total_cat_row + 1, total_cat_row + 32):
        for c in range(1, 5):
            ws.cell(row=r, column=c).value = None
    ws.cell(row=hdr, column=1, value="By ticker").font = Font(bold=True, size=13)
    ws.cell(row=hdr + 1, column=1, value="Ticker").font = Font(bold=True)
    ws.cell(row=hdr + 1, column=2, value="Value (USD)").font = Font(bold=True)
    ws.cell(row=hdr + 1, column=3, value="% of total").font = Font(bold=True)
    ws.cell(row=hdr + 1, column=4, value="Category").font = Font(bold=True)
    for i, r in enumerate(holdings_rows, start=hdr + 2):
        hr = 5 + (i - (hdr + 2))
        ws.cell(row=i, column=1, value=f"=Holdings!A{hr}")
        ws.cell(row=i, column=2, value=f"=Holdings!I{hr}").number_format = "#,##0.00"
        ws.cell(row=i, column=3, value=f"=Holdings!L{hr}").number_format = "0.0%"
        ws.cell(row=i, column=4, value=f"=Holdings!C{hr}")

    # --- Daily Log: append today as values, once per date ---
    ws = wb["Daily Log"]
    # Header: add Mutual fund as column H, Notes moves to I (once)
    if ws.cell(row=4, column=8).value != "Mutual fund (USD)":
        # Move any existing Notes in column H to column I first
        for r in range(5, ws.max_row + 1):
            if ws.cell(row=r, column=8).value is not None:
                ws.cell(row=r, column=9, value=ws.cell(row=r, column=8).value)
        ws.cell(row=4, column=8, value="Mutual fund (USD)")
        ws.cell(row=4, column=9, value="Notes")
    # Find the row for this date, or the first empty row — update in place if it exists
    target = None
    for r in range(5, ws.max_row + 2):
        if str(ws.cell(row=r, column=1).value) == str(snapshot_date):
            target = r
            break
        if ws.cell(row=r, column=1).value is None:
            target = r
            break
    r = target
    ws.cell(row=r, column=1, value=str(snapshot_date)).number_format = "yyyy-mm-dd"
    ws.cell(row=r, column=2, value=round(total_value, 2)).number_format = "#,##0.00"
    ws.cell(row=r, column=3, value=round(by_category.get("ETF", 0.0), 2)).number_format = "#,##0.00"
    ws.cell(row=r, column=4, value=round(by_category.get("Individual stock", 0.0), 2)).number_format = "#,##0.00"
    ws.cell(row=r, column=5, value=round(by_category.get("Crypto", 0.0), 2)).number_format = "#,##0.00"
    ws.cell(row=r, column=6, value=round(by_category.get("Cash", 0.0), 2)).number_format = "#,##0.00"
    ws.cell(row=r, column=7, value=round(by_category.get("Gold / Commodity", 0.0), 2)).number_format = "#,##0.00"
    ws.cell(row=r, column=8, value=round(by_category.get("Mutual fund / Unit trust", 0.0), 2)).number_format = "#,##0.00"
    ws.cell(row=r, column=9, value="Auto-generated by portfolio.py")

    wb.save(EXCEL_TEMPLATE)
    print(f"Excel template updated: {EXCEL_TEMPLATE}")
    return True


# ---------------------------------------------------------------- main

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="fetch and print, do not write files")
    args = ap.parse_args()

    with open(HOLDINGS_CSV, newline="") as f:
        holdings = list(csv.DictReader(f))
    print(f"Fetching prices for {len(holdings)} holdings...")
    prices = get_prices(holdings)
    rows, total_value, total_cost, by_category = build_rows(holdings, prices)
    if not rows:
        print("No prices fetched — check your internet connection.", file=sys.stderr)
        return 1
    print_dashboard(rows, total_value, total_cost, by_category)

    # The snapshot date is the latest ETF/stock close, not today (crypto trades 24/7).
    price_dates = [r["price_date"] for r in rows if r["price_date"]]
    snapshot_date = max(price_dates) if price_dates else date.today()
    if args.dry_run:
        print("\n--dry-run: files not written.")
        return 0
    append_snapshot(rows, total_value, by_category, snapshot_date)
    write_dashboard_xlsx(rows, total_value, total_cost)
    update_excel_template(rows, total_value, total_cost, by_category, snapshot_date)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
