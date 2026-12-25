# Portfolio dashboard — latest flow (25 Dec 2026)

One system, three jobs: track what you own, update it when you trade,
and refresh its value every day after market close. No API keys, no
broker login. Prices are free public closes.

## The big picture

```
BUY / SELL (at IBKR, Syfe, or any broker)
        ↓  update_holdings.py  (or edit holdings.csv by hand)
holdings.csv  =  WHAT YOU OWN NOW  (one row per ticker per broker)
        ↓  portfolio.py  (runs daily, after market close)
prices fetched: Yahoo (ETFs/stocks/gold) + CoinGecko (BTC, ALGO)
        ↓
dashboard.xlsx  +  daily_snapshot.csv  +  docs/index.html
        =  total value, % per ticker, % per category, daily history
```

## Files in this folder

| File | What it is | You touch it when |
|---|---|---|
| `holdings.csv` | What you own now. Ticker, quantity, avg cost, broker, category | You buy or sell |
| `update_holdings.py` | Helper that updates `holdings.csv` after a trade | You buy or sell |
| `trades.csv` | History of your buys/sells (created by the helper) | Never by hand |
| `portfolio.py` | Fetches prices, calculates value, saves the dashboard | Daily, automatically |
| `generate_site.py` | Builds the web page `docs/index.html` | Daily, automatically |
| `daily_snapshot.csv` | One row per day: total + per-category value | Never by hand |
| `dashboard.xlsx` | Today's dashboard, rebuilt by `portfolio.py` | Never by hand |
| `excel-templates/portfolio-dashboard-template.xlsx` | Excel dashboard, also updated by `portfolio.py` | Never by hand |
| `excel-templates/broker-transactions-template.xlsx` | Excel trade log, also updated by `update_holdings.py` | Never by hand |
| `docs/index.html` | Web dashboard for GitHub Pages | Never by hand |
| `.github/workflows/daily.yml` | Runs the whole thing on GitHub every morning | Never |
| `requirements.txt` | `requests` + `openpyxl` only | Never |

The Excel templates in `your_files/` are the same idea in spreadsheet
form: `portfolio-dashboard-template.xlsx` (Holdings / Prices / Dashboard /
Daily Log) and `broker-transactions-template.xlsx` (one row per trade,
IBKR + Syfe examples). Use either the Python version or the Excel
version — don't try to keep both in sync.

## 1. First time setup — fill in holdings.csv

`holdings.csv` is **not** downloaded from a broker. It is a file you
fill in once, from each broker's Holdings / Positions page:

- **IBKR:** Client Portal / app > Portfolio > Positions — Symbol,
  Quantity, Avg Cost. Or Reports > Activity Statement > Open Positions.
- **Syfe:** App > Portfolio > Brokerage / Trade > Holdings — symbol,
  units, avg price.

You only need 3 things per holding: **ticker, quantity, avg cost**.
Name, category and broker are labels.

Example row:
```
VOO,Vanguard S&P 500 ETF,ETF,IBKR,10,650,VOO,yahoo
```

Rules:
- One row per ticker **per broker**. Same ticker at IBKR and Syfe = 2 rows.
- US ticker as-is: `VOO`, `URA`. London: add `.L` — `ACWD.L`, `CNDX.L`.
  Singapore: `.SI`. Hong Kong: `.HK`. Crypto: CoinGecko id
  (`bitcoin`, `algorand`), not the ticker.
- Cash is a holding too: `CASH-USD,Cash in USD,Cash,—,1000,1,CASH-USD,manual`
- Categories — use exactly these spellings: `ETF`, `Individual stock`,
  `Crypto`, `Cash`, `Gold / Commodity`. Gold via GLD is an ETF;
  spot/physical gold uses `Gold / Commodity`.
- Base currency is USD, but you can enter a holding in SGD as-is.
  Add `SGD` in the `currency` column of `holdings.csv` and
  `portfolio.py` converts it automatically at the current USD/SGD
  rate from Yahoo (`USDSGD=X`, about 1.30). Example: MGTE2 NAV
  SGD 1.95 → USD $1.50, so 100 units = $150.15. Both the price and
  the avg cost are converted at that same rate, so the P/L is in USD.
  One limit: the conversion uses *today's* rate for the avg cost too,
  not the rate on the day you bought it — close enough for a
  dashboard, not exact enough for tax.

## 2. How to update after a buy or sell

**There is no buy/sell column in `holdings.csv` — on purpose.**
Holdings = what you own *now* (a state). A buy/sell = an *event*
that changes that state. The event is recorded in `trades.csv` /
the transactions template; the state change goes into `holdings.csv`.

### Option A — use the helper (recommended)

```bash
python update_holdings.py VOO buy 5 680.68 --commission 1 --broker IBKR
python update_holdings.py URA sell 20 30.71 --commission 0.99 --broker Syfe
python update_holdings.py NVDA buy 2 190 --broker IBKR --category "Individual stock" --name "NVIDIA"
python update_holdings.py VOO buy 5 680.68 --dry-run   # see what it would do, change nothing
```

What it does:
- **Buy:** quantity goes up. New avg cost =
  (old qty × old avg + new qty × price + commission) ÷ total qty.
  Example: 10 VOO @ $650 + buy 5 @ $680.68 + $1 = **15 @ $660.29**.
- **Sell part:** quantity goes down, **avg cost stays the same**.
  Example: 50 URA @ $28, sell 20 → **30 @ $28**.
- **Sell all:** quantity hits 0, the row is removed.
- Every trade is appended to `trades.csv`.
- If you hold the same ticker at two brokers, `--broker` is required —
  the script will not guess which one you meant.

Then run the dashboard update (step 3) so the new holding shows up.

### Option B — edit holdings.csv by hand

Open it in a text editor or spreadsheet and change only
**quantity** and **avg_cost** on that ticker's row, using the same
formulas above. Add a row for a brand-new ticker, delete a row when
you sell out completely. Then also add one row to your transactions
template so the trade is recorded somewhere.

## 3. Daily update — after market close (automatic)

You do **nothing** daily. `portfolio.py` does this:

1. Reads `holdings.csv`
2. Fetches the latest close: Yahoo chart API for ETFs/stocks/gold
   (`GC=F` is the gold proxy), CoinGecko for BTC/ALGO, cash = 1
3. Calculates value, cost, unrealised P/L, % of total per ticker,
   % per category
4. Prints it, appends one row to `daily_snapshot.csv` (one row per
   price date — re-running the same day does not duplicate it),
   and rebuilds `dashboard.xlsx`
5. `generate_site.py` rebuilds `docs/index.html`

Run it by hand any time:
```bash
pip install -r requirements.txt   # requests + openpyxl only
python portfolio.py               # normal run
python portfolio.py --dry-run     # fetch and print only
python generate_site.py           # rebuild the web page
```

### On GitHub (recommended — no computer left on)

Upload this whole folder to your personal GitHub repo.
`.github/workflows/daily.yml` runs `portfolio.py` + `generate_site.py`
every weekday at **22:30 UTC = 06:30 SGT Tue–Sat**, after the
Mon–Fri US close, and commits the updated snapshot, dashboard and
web page back to the repo. You can also run it manually from
Actions > Daily portfolio update > Run workflow.

For the web link, turn on GitHub Pages: Settings > Pages >
Deploy from a branch > `main` / `/docs`. Your link is
`https://<your-github-username>.github.io/<repo-name>/`

### ⚠️ Privacy — read before publishing the web link
GitHub Pages on a free personal account is **public**: anyone with
the link can see the page, and a public repo exposes `holdings.csv`
too. Safest is a **private** repo for the Actions run with Pages
off, using the Excel file as your dashboard. If you want a web link,
accept that the amounts are public, ask for a percentages-only
version of the page, or use a login-protected host instead of Pages.
Never put broker logins or passwords in the repo — this setup needs none.

### On your own computer (alternative)

- Mac/Linux cron, weekdays 06:30 SGT:
  `30 6 * * 1-5 cd /path/to/portfolio-automation && python3 portfolio.py >> run.log 2>&1`
- Windows Task Scheduler: daily 06:30, run `python.exe portfolio.py`
  with Start in = the `portfolio-automation` folder.

## 4. What the dashboard shows

- **Total value (USD)**, total cost, unrealised P/L and %
- **By ticker:** price, value, % of total — e.g. CNDX 28.7%, VOO 24.4%
- **By category:** ETF / Individual stock / Crypto / Cash / Gold
- **Daily history:** total value each day, so you can see the trend
  and chart it (the web page draws a simple chart once there are
  2+ days in `daily_snapshot.csv`)

Last test run (25 Dec 2026, example holdings): total **$27,719.33**,
cost $26,250.00, unrealised +$1,469.33 (+5.6%). ETF prices that day
were the 23 Dec closes because of the Christmas holiday; BTC was
live at $49,427. Those quantities are examples, not real holdings.



## Singapore Exchange (SGX) listed stocks — works automatically

Yes. SGX stocks are exchange-listed, so Yahoo carries them — just
add `.SI` to the ticker, and put `SGD` in the currency column so the
auto-conversion applies:

```
D05,DBS Group Holdings,Individual stock,IBKR,100,55,D05.SI,yahoo,SGD
O39,OCBC,Individual stock,Syfe,100,22,O39.SI,yahoo,SGD
U11,UOB,Individual stock,IBKR,100,30,U11.SI,yahoo,SGD
Z74,Singtel,Individual stock,IBKR,100,3.80,Z74.SI,yahoo,SGD
ES3,SPDR Straits Times Index ETF,ETF,IBKR,100,4.50,ES3.SI,yahoo,SGD
```

Tested 25 Dec 2026 (last closes, SGX was shut for Christmas):
DBS `D05.SI` SGD 61.13, OCBC `O39.SI` SGD 24.86, UOB `U11.SI`
SGD 34.14, Singtel `Z74.SI` SGD 4.27, STI ETF `ES3.SI` SGD 4.89.
Example: 100 DBS @ SGD 61.13 = SGD 6,113 → **USD $4,707.01**,
14.5% of the example portfolio, category Individual stock.

Notes:
- Category is `Individual stock` for DBS/OCBC/UOB/Singtel, `ETF`
  for ES3 — the category is yours to set, the price lookup only
  cares about the `.SI` ticker.
- SGX trades in board lots of 100 shares for most stocks, but enter
  the exact quantity you hold — the script just multiplies qty × price.
- SGX closes at 5pm SGT, so its prices are already in by the time
  the 06:30 SGT morning run happens — unlike US stocks, which need
  the overnight wait.

## Unit trusts / Manulife funds like MGTE2 — manual price

**Short answer: not automatically.** I tested MGTE2 on Yahoo Finance
(`MGTE2`, `MGTE2.SI`, `MGTE2.L`, `MGTE2.SG`) — all return "No data
found". MGTE2 is a Manulife unit trust, not an exchange-listed ETF or
stock, so Yahoo does not carry it. Its price is a NAV per unit,
published by Manulife (usually one business day delayed), not a
market close.

**It still works in the dashboard — you just enter the NAV by hand:**

1. Add a row to `holdings.csv` (category `Mutual fund / Unit trust`):
   ```
   MGTE2,Manulife fund (MGTE2),Mutual fund / Unit trust,Manulife,100,1.20,MGTE2,manual
   ```
   Quantity = units you hold, avg cost = what you paid per unit.
2. Add the latest NAV to `manual_prices.csv`:
   ```
   ticker,price,date,source
   MGTE2,1.50,2026-12-24,Manulife NAV
   ```
   Get the NAV from your Manulife statement / Manulife's fund prices
   page, or wherever you bought it (e.g. Fundsupermart, your adviser).
   Update that one number when a new NAV is published — usually daily
   on business days.
3. Run `python portfolio.py` as normal. MGTE2 is then valued, and
   counted in the total and in its category, like any other holding.

I tested this: 100 units @ $1.50 NAV = $150.00, showing as 0.5% of
the example portfolio. The `manual_prices.csv` in this folder already
has an MGTE2 row waiting for a real NAV — the price field is blank
on purpose, so the script skips it until you fill it in.

**Weekly manual updates work fine.** Manulife only publishes a NAV
once a day on business days anyway, so updating it weekly just means
MGTE2's value in the dashboard stays at the last NAV you entered
until you update it again — the ETFs, stocks and crypto still move
daily. Weekly routine: copy the latest NAV from Manulife into
`manual_prices.csv` (price + date), then run `portfolio.py` — or
commit the file to GitHub and the next morning's Actions run will
pick it up. One warning: check the NAV currency on Manulife's page.
The dashboard is in USD, so if MGTE2's NAV is in SGD, enter the
USD-converted price (NAV ÷ USD/SGD rate), otherwise MGTE2 will be
overvalued by the exchange rate.

If you tell me the full fund name, where you bought MGTE2, or its
ISIN / Bloomberg ticker (from your statement or factsheet), I can
check whether any free source carries it — some Manulife funds do
have a Bloomberg ticker like `XXXX SP Equity` that can be looked up,
even if Yahoo doesn't have the short code.


## Wired up — the Excel templates are now updated by the scripts

The two Excel templates used to be separate. Now they are part of
the project, in `excel-templates/`, and the scripts update them:

- **`portfolio.py`** → also updates
  `excel-templates/portfolio-dashboard-template.xlsx`:
  its Holdings and Prices sheets are rewritten from `holdings.csv`
  and the fetched prices (its formulas then recompute the Dashboard),
  and today's totals are appended as values to its Daily Log.
  It also adds a `Mutual fund / Unit trust` category row if you
  hold one (e.g. MGTE2).
- **`update_holdings.py`** → also appends each trade to
  `excel-templates/broker-transactions-template.xlsx`, in the
  Transactions sheet just above the TOTALS row, with the same
  Gross / Net formulas the template uses. FX is 1.30 for USD
  trades (approx USD/SGD) and 1.00 for SGD trades.

Tested 25 Dec 2026: buying 5 VOO @ $680.68 updated the broker
template (new row, TOTALS now SUM to row 10) and the dashboard
template (VOO 15 @ $660.29, Daily Log appended). If the templates
are not in the project folder, the scripts fall back to
`workspace/your_files/` on desktop, or skip them on GitHub with
a message — the CSV/Excel outputs in this folder still work.

## Common mistakes

- **Don't add a new price column every day.** Prices go down as rows
  in `daily_snapshot.csv`, not across.
- **Don't keep a dashboard per broker.** Broker is a column in
  `holdings.csv`; IBKR + Syfe live in the same dashboard.
- **Don't type the buy/sell into `holdings.csv` as a new row.**
  A trade changes the existing row's quantity/avg cost.
- **Don't link the Daily Log to today's dashboard with a formula.**
  The log must be frozen values, or yesterday's total changes when
  you trade today.
- **Don't mix USD and SGD** in the same Value column. Pick one base
  currency (USD here) and convert.
- **If a price fails:** the script prints `!! no price for ...` and
  skips that holding for that run. Check the ticker — LSE needs `.L`,
  crypto needs the CoinGecko id.

## What this does NOT do

- It does not log into IBKR or Syfe and does not read your broker
  statements. Holdings come from `holdings.csv`, which you update
  when you trade. That is the safe foundation — a broker API is
  step 2, not step 1.
- It does not calculate realised profit/loss on a sale. That needs
  your buy/sell transactions matched up — use the broker-transactions
  template for that. This system is for *current value and allocation*.
