#!/usr/bin/env python3
"""Update holdings.csv after a buy or sell — so you don't have to
recalculate avg cost by hand.

The dashboard script (portfolio.py) does NOT log into your broker,
so it cannot see your trades. This helper is the manual step, made
one command instead of a spreadsheet edit.

Usage:
    python update_holdings.py VOO buy 5 680.68 --commission 1
    python update_holdings.py VOO sell 5 680.68 --commission 1
    python update_holdings.py URA buy 50 30.71 --broker Syfe --commission 0.99
    python update_holdings.py NVDA buy 2 190 --broker IBKR --category "Individual stock" --name "NVIDIA"

Rules it applies:
  - BUY:  new qty = old qty + bought
          new avg cost = (old qty x old avg + bought qty x price + commission) / new qty
          Commission is included in avg cost, so your unrealised P/L is honest.
  - SELL: qty goes down, avg cost stays the SAME.
          Selling does not change what the remaining units cost you.
          Sell everything (qty -> 0) and the row is removed.
  - Same ticker at two brokers = two rows. Use --broker to pick one;
    without it, the script refuses to guess if there are two matches.

Every trade is also appended to trades.csv, so you have a history
of buys/sells — that file is the same idea as the broker-transactions
template, just in CSV form.

Add --dry-run to see what it would do without changing any file.
"""

import argparse
import csv
import sys
from datetime import date
from pathlib import Path

BASE = Path(__file__).resolve().parent
HOLDINGS_CSV = BASE / "holdings.csv"
TRADES_CSV = BASE / "trades.csv"
def _find_template(name):
    local = BASE / "excel-templates" / name
    if local.exists():
        return local
    return BASE.parent / "your_files" / name


BROKER_TEMPLATE = _find_template("broker-transactions-template.xlsx")


def load():
    with open(HOLDINGS_CSV, newline="") as f:
        return list(csv.DictReader(f))


def save(rows):
    fields = ["ticker", "name", "category", "broker", "quantity", "avg_cost", "price_ticker", "price_source", "currency"]
    with open(HOLDINGS_CSV, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)


def log_trade(args, new_qty, new_avg):
    fields = ["date", "ticker", "broker", "type", "quantity", "price", "commission", "new_quantity", "new_avg_cost"]
    exists = TRADES_CSV.exists()
    with open(TRADES_CSV, "a", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        if not exists:
            w.writeheader()
        w.writerow({
            "date": args.date, "ticker": args.ticker.upper(), "broker": args.broker or "",
            "type": args.action, "quantity": args.quantity, "price": args.price,
            "commission": args.commission, "new_quantity": new_qty,
            "new_avg_cost": round(new_avg, 4) if new_avg is not None else "",
        })



def append_to_broker_template(args, currency, new_qty, new_avg):
    """Append this trade to broker-transactions-template.xlsx, before its
    TOTALS row. Returns True if the template was updated."""
    if not BROKER_TEMPLATE.exists():
        print(f"Broker template not found at {BROKER_TEMPLATE} — skipping it.")
        return False
    from openpyxl import load_workbook
    wb = load_workbook(BROKER_TEMPLATE)
    ws = wb["Transactions"]
    totals_row = None
    for r in range(1, ws.max_row + 1):
        if str(ws.cell(row=r, column=1).value or "").startswith("TOTALS"):
            totals_row = r
            break
    if totals_row is None:
        print("Broker template: no TOTALS row found — skipping it.")
        return False
    ws.insert_rows(totals_row)
    r = totals_row
    fx = 1.0 if currency.upper() == "SGD" else 1.30  # USD trades: approx USD/SGD
    ws.cell(row=r, column=1, value=args.date).number_format = "yyyy-mm-dd"
    ws.cell(row=r, column=2, value=args.broker or "")
    ws.cell(row=r, column=3, value=args.action.capitalize())
    ws.cell(row=r, column=4, value=args.ticker.upper())
    ws.cell(row=r, column=5, value=args.quantity).number_format = "#,##0.0000"
    ws.cell(row=r, column=6, value=args.price).number_format = "#,##0.00"
    ws.cell(row=r, column=7, value=currency.upper())
    ws.cell(row=r, column=8, value=f"=E{r}*F{r}").number_format = "#,##0.00"
    ws.cell(row=r, column=9, value=args.commission).number_format = "#,##0.00"
    ws.cell(row=r, column=10, value=0).number_format = "#,##0.00"
    ws.cell(row=r, column=11, value=f'=IF(C{r}="Buy",-(H{r}+I{r}+J{r}),IF(C{r}="Sell",H{r}-I{r}-J{r},""))').number_format = "#,##0.00"
    ws.cell(row=r, column=12, value=fx).number_format = "0.00"
    ws.cell(row=r, column=13, value=f"=K{r}*L{r}").number_format = "#,##0.00"
    ws.cell(row=r, column=15, value=f"{args.ticker.upper()}-{args.date}")
    ws.cell(row=r, column=16, value="Auto-added by update_holdings.py")
    # Fix the TOTALS row (now one row lower) to sum all trade rows above it
    tr = totals_row + 1
    for col in ("H", "I", "J", "K", "M"):
        ws.cell(row=tr, column=ord(col) - 64, value=f"=SUM({col}2:{col}{tr - 1})").number_format = "#,##0.00"
    wb.save(BROKER_TEMPLATE)
    print(f"Broker template updated: {BROKER_TEMPLATE}")
    return True


def main():
    ap = argparse.ArgumentParser(description="Update holdings.csv after a buy or sell.")
    ap.add_argument("ticker", help="e.g. VOO")
    ap.add_argument("action", choices=["buy", "sell"])
    ap.add_argument("quantity", type=float)
    ap.add_argument("price", type=float, help="price per unit you traded at")
    ap.add_argument("--commission", type=float, default=0.0)
    ap.add_argument("--broker", default=None, help="e.g. IBKR or Syfe — required if you hold it at two brokers")
    ap.add_argument("--date", default=str(date.today()))
    ap.add_argument("--category", default="ETF", help="only for a brand-new holding")
    ap.add_argument("--name", default="", help="only for a brand-new holding")
    ap.add_argument("--price-ticker", default=None, help="only for a brand-new holding, e.g. ACWD.L")
    ap.add_argument("--price-source", default="yahoo", choices=["yahoo", "coingecko", "manual"])
    ap.add_argument("--currency", default="USD", help="USD or SGD — only for a brand-new holding")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    ticker = args.ticker.upper()
    rows = load()
    matches = [r for r in rows if r["ticker"].upper() == ticker]
    if args.broker:
        matches = [r for r in matches if r["broker"].lower() == args.broker.lower()]
    if len(matches) > 1:
        print(f"Error: {ticker} is held at more than one broker. Re-run with --broker IBKR or --broker Syfe.", file=sys.stderr)
        return 1

    if not matches:
        if args.action == "sell":
            print(f"Error: you don't hold {ticker} — cannot sell.", file=sys.stderr)
            return 1
        # New holding
        new_avg = (args.quantity * args.price + args.commission) / args.quantity
        row = {
            "ticker": ticker, "name": args.name or ticker, "category": args.category,
            "broker": args.broker or "", "quantity": args.quantity,
            "avg_cost": round(new_avg, 4),
            "price_ticker": args.price_ticker or ticker, "price_source": args.price_source,
            "currency": args.currency.upper(),
        }
        print(f"NEW holding: {ticker} {args.quantity} @ avg ${new_avg:.4f} ({args.broker or 'no broker given'})")
        if not args.dry_run:
            rows.append(row)
            save(rows)
            log_trade(args, args.quantity, new_avg)
            append_to_broker_template(args, args.currency.upper(), args.quantity, new_avg)
        return 0

    row = matches[0]
    old_qty, old_avg = float(row["quantity"]), float(row["avg_cost"])
    if args.action == "buy":
        new_qty = old_qty + args.quantity
        new_avg = (old_qty * old_avg + args.quantity * args.price + args.commission) / new_qty
        print(f"{ticker} ({row['broker']}): {old_qty} @ ${old_avg:.4f}  ->  {new_qty} @ ${new_avg:.4f}")
        print(f"  bought {args.quantity} @ ${args.price:.4f} + ${args.commission:.2f} commission")
    else:
        if args.quantity > old_qty:
            print(f"Error: cannot sell {args.quantity} — you only hold {old_qty} {ticker}.", file=sys.stderr)
            return 1
        new_qty = old_qty - args.quantity
        new_avg = old_avg
        print(f"{ticker} ({row['broker']}): {old_qty} @ ${old_avg:.4f}  ->  {new_qty} @ ${new_avg:.4f} (avg cost unchanged)")
        print(f"  sold {args.quantity} @ ${args.price:.4f} — profit on this sale is in the transactions sheet, not here")

    if args.dry_run:
        print("--dry-run: holdings.csv not changed.")
        return 0
    row["quantity"] = new_qty
    row["avg_cost"] = round(new_avg, 4)
    if new_qty == 0:
        rows.remove(row)
        print(f"  {ticker} sold out — row removed from holdings.csv")
    save(rows)
    log_trade(args, new_qty, new_avg)
    append_to_broker_template(args, (row.get("currency") or "USD"), new_qty, new_avg)
    print("Saved. Run: python portfolio.py")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
