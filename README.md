# Munshi Terminal

[Download v1.0.0 and read the release notes](https://github.com/atharvasheersh/Munshi-Terminal/releases/tag/v1.0.0)

Type `NVDA GP` to see NVIDIA's daily candles, 50- and 200-session moving averages, volume, returns and company news. Run `BT NVDA SMA 50 200` to compare the moving-average rule with buying and holding the same stock. Open `INDIA` for FYERS prices, `PAPER` for simulated trading or `LATENCY` for local measurements. Munshi runs in a terminal or a local browser tab. It cannot place real orders.

![Munshi showing NVDA GP with the world monitor and recent headlines](docs/nvda-gp.png)

## Run locally

Use Python 3.11 for the tested setup. From the repository root in PowerShell, run

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

The last command copies the [template](.env.example) only when `.env` is missing. Add the following settings locally, or use environment variables. Never commit your key or contact details.

| Setting | Where it's used |
| --- | --- |
| `FRED_API_KEY` | [Free FRED API key](https://fred.stlouisfed.org/docs/api/api_key.html) for the economic calendar and 10-year yield |
| `SEC_USER_AGENT` | Application name and contact email for [EDGAR](https://www.sec.gov/search-filings/edgar-application-programming-interfaces), e.g. `"Munshi Terminal you@example.com"` |
| `FYERS_APP_ID` | Local application ID for Indian market data |
| `FYERS_SECRET_KEY` | App secret for the local FYERS login flow |
| `FYERS_REDIRECT_URI` | Registered callback, default `http://127.0.0.1:8765/callback` |
| `FYERS_ACCESS_TOKEN` | Leave blank for initial login. Munshi writes the session token here. |

Start the app in the same directory so it finds `.env`. Each provider can be configured independently.

```powershell
python -m munshi NVDA GP
```

For the browser, use a second shell with the same virtual environment activated. Run [Textual Serve](https://textual.textualize.io/guide/devtools/#serve) and open [127.0.0.1:8000](http://127.0.0.1:8000/). Keep the server local. Each tab runs an independent session. Press Ctrl+C in the server shell to stop it.

```powershell
textual serve --host 127.0.0.1 --port 8000 --title "Munshi Terminal" --command "python -m munshi NVDA GP"
```

On macOS or Linux, create the environment with `python3.11 -m venv .venv` and activate it with `source .venv/bin/activate`. The install and launch commands are the same. Use a true-color terminal and a monospace font with Unicode box-drawing and Braille support. At widths below 95 columns, use `WEI` for the world monitor. The full layout works well at 155 × 43.

## Command directory

Commands ignore case. Replace `NVDA` with a Yahoo Finance ticker or omit the ticker on any of the first five commands to keep the active symbol.

| Command | Result |
| --- | --- |
| `NVDA GP` | Daily adjusted candles, volume, SMA 50 and SMA 200. Each column represents one session. |
| `NVDA DES` | Company description, sector, industry, exchange and market cap |
| `NVDA FA` | Annual income, balance sheet and cash flow figures aligned by fiscal year end |
| `NVDA CN` | Company headlines, publication times in Eastern time and links |
| `NVDA FIL` | Up to 25 recent SEC filing detail pages |
| `WEI` | Full world monitor, including observation dates and times |
| `ECO` | Scheduled FRED releases for 14 calendar days starting today in New York |
| `BT NVDA SMA 50 200` | Run the ten-year long/cash strategy. Periods are integers with `0 < fast < slow <= 1000`. |
| `BT` | Run the 50/200 rule on the active ticker |
| `REFRESH` | Request fresh data for the current view, news and world monitor |
| `HELP` | Open this directory in the terminal |
| `QUIT` | Close the current session |

Click a function in the command bar or a news, filing or release title to follow its link. **Esc** clears and focuses the prompt. **↑/↓** recall commands. **PgUp/PgDn** scroll the main panel. **F1** opens help, **F2** opens WEI, **F3** opens ECO, **F4** runs BT, **F5** refreshes, and **Ctrl+Q** quits. Use typed commands if your browser intercepts a shortcut.

## Data and timing

- US equity prices, financial statements, profiles and news use the [OpenBB Yahoo Finance provider](https://pypi.org/project/openbb-yfinance/). Yahoo chart and backtest history excludes the current session until the regular close. Use `REFRESH` after the close for the newest completed bar. Session filtering uses the NYSE, NSE or BSE calendar for the active instrument.
- WORLD requests fresh data every 60 seconds. Yahoo Finance supplies indices, futures and FX. Their changes compare the latest available daily bar to the prior session. The 10-year Treasury row shows [DGS10](https://fred.stlouisfed.org/series/DGS10) in percent with its change in basis points. Binance spot BTC/USDT and ETH/USDT use rolling 24-hour changes through ccxt.
- The refresh interval describes how often Munshi checks the feeds. Quotes can be delayed, missing or rate-limited. Check `WEI` for the underlying dates. [FRED release dates](https://fred.stlouisfed.org/docs/api/fred/releases_dates.html) are scheduled dates and can change. The clock shows scheduled regular trading hours and does not detect exceptional halts.

## Indian markets

Enter **INDIA** or press **F6**. Select an index or stock to open its daily chart. With no FYERS session, the dashboard and charts show labelled Yahoo daily data. An expired or rejected token raises a sign-in error. Options, depth and private account views require an authorized FYERS session.

| Command | View |
| --- | --- |
| `INDIA` | Nifty 50, Nifty Bank, Sensex, India VIX and ten NSE stocks |
| `LOGIN` or **F9** | Start or retry FYERS login without leaving the current view |
| `RELIANCE IN GP` or `RELIANCE.NS GP` | NSE stock chart |
| `RELIANCE.BO GP` | BSE stock chart |
| `NIFTY GP`, `BANKNIFTY GP`, `SENSEX GP`, `VIX` | Index charts |
| `NIFTY OMON` | Nearest-expiry calls and puts by strike |
| `NIFTY OI` | Open interest and its change by strike |
| `NIFTY PCR` | Put OI divided by call OI, by strike and across the returned strikes only |
| `RELIANCE DEPTH` | Bid and ask prices and quantities |
| `PORT`, `POS` | Private holdings and open positions, refreshed on request |
| `BT RELIANCE.NS SMA 50 200` | Ten-year Yahoo Finance backtest with a 30% holdout |

### Connect FYERS Standard

1. Register `http://127.0.0.1:8765/callback` in your FYERS API Dashboard. Save `FYERS_APP_ID` and `FYERS_SECRET_KEY` in your ignored local `.env`. If using another loopback port or path, set `FYERS_REDIRECT_URI` to the exact registered address. The integrated listener accepts only HTTP on 127.0.0.1 with an explicit port and path. Keep the file private. Its values are stored as plain text.
2. Install the [data WebSocket](https://support.fyers.in/portal/en/kb/articles/how-can-i-use-the-data-websocket-in-api-v3-to-access-real-time-data) SDK once in its own environment. This keeps its pinned dependencies separate from OpenBB.

   ```powershell
   py -3.11 -m venv .local/fyers
   .\.local\fyers\Scripts\python.exe -m pip install -r requirements-stream.txt
   ```

   On macOS and Linux use `python3.11 -m venv .local/fyers` and `.local/fyers/bin/python -m pip install -r requirements-stream.txt`.
3. Start Munshi normally. When your token is missing or expired, Munshi opens the official FYERS sign-in page in the default browser. Complete [FYERS login and 2FA](https://support.fyers.in/portal/en/kb/articles/how-does-the-authentication-and-login-flow-work-for-user-apps-on-fyers) there. Munshi validates the callback, exchanges the authorization code, writes the new token and reconnects. No daily copy and paste is needed. The terminal also checks for expiry every minute while running.

If the browser closes or sign-in times out after three minutes, enter `LOGIN` or press **F9**. Finish one sign-in at a time. Textual Serve opens the browser on the host computer, so keep the service on loopback. Anyone with access to the terminal can view the connected account. Never paste credentials, redirect URLs or one-time codes into the command bar. For a standalone sign-in, run `python -m munshi.fyers_login` in the activated environment.

**FYERS TICK** indicates a received stream update. Munshi batches dashboard and chart changes every 100 ms. The clock updates every second. **FYERS SNAPSHOT** identifies a REST quote. During scheduled sessions the app requests snapshots every 30 seconds for the active dashboard, Indian chart, option chain or depth view. Display times indicate receipt in IST. Each terminal or browser session uses its own connection and counts toward the same [FYERS limits](https://support.fyers.in/portal/en/kb/articles/what-are-the-fyers-api-rate-limits-for-standard-and-prime-plans).

The FYERS Standard stream stays open as you navigate. The terminal requests the 14 dashboard symbols, the current Indian chart and up to 80 distinct paper instruments. Subscription changes reuse the socket.

## Paper trading

Press **F8** or type `PAPER` to start or resume a local ₹10,00,000 account. Use a current FYERS token and the streaming SDK above. Orders entered outside market hours wait for an eligible quote. Only one session can own the SQLite account in `.local/paper.sqlite3`. Close that session before using it in another tab. Keep browser access local. `PORT` and `POS` remain separate read-only broker views.

| Command | Simulated action |
| --- | --- |
| `BUY RELIANCE 10 MKT` | Buy ten units at the next eligible ask plus slippage |
| `SELL RELIANCE 5 LMT 1500` | Sell five units when the bid after slippage reaches ₹1,500 |
| `SL RELIANCE 1150` | Trigger a market exit for all unreserved units when the last price falls to or below ₹1,150 |
| `ORDERS`, `CANCEL 1` | Inspect orders or cancel pending order 1 |
| `TRADES` | Inspect simulated fills, fees and realized results |
| `PAPER`, `PNL` | See cash, equity, position marks and P&L |
| `RISK` | Review winning exits, drawdown and annualized Sharpe from observed daily equity marks |
| `RESET PAPER` | Show instructions. `RESET PAPER CONFIRM` clears simulated history. `RESET PAPER 500000 CONFIRM` resets to ₹5,00,000. |

Both sides accept MKT or LMT. Enter NSE equities by ticker or with a .NS suffix. For futures and options use the exact current FYERS NSE: contract symbol and quantity in units. These are fully funded, long-only price simulations. They omit leverage, expiry settlement, exercise, lot validation and margin. Invalid or expired symbols may remain pending. Cancel those orders manually.

Every streamed tick goes to the active simulator before display batching. A single background worker serializes orders, quote matching and SQLite writes. Only fresh, in-session NSE feed timestamps within three seconds of the local clock qualify. Orders use the next received quote with a valid spread and sufficient displayed size for a full fill. A triggered stop stays triggered even if the price recovers before a fill. Orders persist until filled, rejected, cancelled or reset. Matching pauses when Munshi is closed and resumes when you open a paper view. Missed prices are never replayed. Yahoo and REST snapshots cannot trigger fills.

The model uses one basis point of adverse slippage rounded up to a paise. Illustrative costs are 0.03% brokerage capped at ₹20, 18% of brokerage for GST and 0.1% of sell value for STT across all instruments. These assumptions simplify actual costs. Buys must pass the cash check at fill time. Pending sells reserve units. Average cost includes entry fees. Queue priority at the exchange, partial fills and market impact are omitted. Risk uses the last observed mark per active day, including today, and skips missing days.

## Latency

Press **F7** or enter `LATENCY` for rolling p50, p95 and p99 timings, tick count, stream status and time since the last tick. Visit `INDIA` first to collect display samples. [Benchmark results and reproduction steps](benchmarks/README.md) explain the local measurements.

Indian charts use up to 365 calendar days of FYERS candles and may include the current session. Backtests always load separate adjusted Yahoo history. The clock follows the active exchange in IST for NSE and BSE, and ET for US views. FRED continues to supply the economic calendar and US Treasury yield.

## Backtest method

![Two equity curves and metrics for each of the NVDA 50/200 backtest periods](docs/nvda-backtest.png)

1. Fetch split- and dividend-adjusted daily prices, including history for the slow average before the trailing ten calendar years. Require at least 2,000 sessions in the ten-year window and enough prior observations for the chosen rule.
2. Split the window chronologically by session count. Use the first 70% in sample and reserve the remaining 30% for testing the fixed rule. The app does no parameter search. Choosing new parameters after inspecting the holdout makes that comparison exploratory.
3. At each close, target a fully invested long position when the fast SMA exceeds the slow SMA, otherwise hold cash. Execute changes at the following session's open. Both periods start at 100 in cash. Only prior closes used for indicator warm-up cross the split.
4. Charge 0.1% fees and 0.1% adverse slippage on every fill. Buy and hold enters at the first open of each period with the same costs. Mark open positions at the final close without a forced exit.
5. Compare closing equity curves, calendar-time CAGR, maximum peak-to-trough drawdown, fills and annualized daily Sharpe. Sharpe uses 252 sessions per year, sample standard deviation and a zero risk-free rate. A dash means zero volatility.

The first vectorbt run can take a minute or more while Numba compiles. The simulation supports fractional positions and omits taxes, liquidity limits and market impact beyond fixed slippage. Results are historical simulations.

## Development

### Optional FYERS paper verification

After the NSE cash session closes, run `python -m munshi.verify_close` with a current FYERS token. The check compares the ten watchlist equities' dated daily closes with their latest quotes. It uses these prices as fixed marks in a temporary SQLite ledger. For each mark it models one available unit per side, a bid ₹0.05 below the mark and an ask ₹0.05 above. Synthetic timestamps exercise the last seconds of the session and the after-hours guard. The check reconciles fills, fees, cash and P&L after reopening the ledger. It does not measure live execution or verify historical order-book liquidity.

### Live WebSocket verification

Run `python -m munshi.verify_paper` from the checkout during an open NSE cash session with the FYERS streaming SDK installed and a current token. This opt-in check fetches a RELIANCE quote and subscribes to the live WebSocket. It simulates buying and selling one unit on two distinct fresh quotes, checks prices and fees, then reopens the temporary ledger and reconciles cash and realized P&L. It never uses your saved paper account or places a broker order.

Only a zero exit with `PASS` verifies the round trip. A closed session, missing prices, a timeout or failed reconciliation blocks verification. The offline suite uses fixtures and does not establish live connectivity.

### Offline checks

```powershell
python -m pytest -q
ruff check munshi tests
ruff format --check munshi tests
```

The test suite runs offline with deterministic fixtures. To inspect the upstream projects, clone them into the ignored reference directory. Runtime imports come from the virtual environment.

```powershell
git clone --depth 1 https://github.com/OpenBB-finance/OpenBB.git .upstream/OpenBB
git clone --depth 1 https://github.com/Textualize/textual.git .upstream/textual
```
