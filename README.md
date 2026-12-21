# Munshi Terminal

Type `NVDA GP` to see NVIDIA's daily candles, 50- and 200-session moving averages, volume, returns and company news. Run `BT NVDA SMA 50 200` to compare the moving-average rule with buying and holding the same stock. Munshi runs in a terminal or a local browser tab and has no order-entry functionality.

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

Start the app in the same directory so it finds `.env`. Other feeds work independently if either setting is absent.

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

- Equity prices, financial statements, profiles and news use the [OpenBB Yahoo Finance provider](https://pypi.org/project/openbb-yfinance/) directly. GP and BT share adjusted daily history for the active symbol. The app excludes the current US session until the regular close. Use `REFRESH` after the close for the newest completed bar. Session filtering and the market clock use the NYSE calendar, including holidays and early closes.
- WORLD requests fresh data every 60 seconds. Yahoo Finance supplies indices, futures and FX. Their changes compare the latest available daily bar to the prior session. The 10-year Treasury row shows [DGS10](https://fred.stlouisfed.org/series/DGS10) in percent with its change in basis points. Binance spot BTC/USDT and ETH/USDT use rolling 24-hour changes through ccxt.
- The refresh interval describes how often Munshi checks the feeds. Quotes can be delayed, missing or rate-limited. Check `WEI` for the underlying dates. [FRED release dates](https://fred.stlouisfed.org/docs/api/fred/releases_dates.html) are scheduled dates and can change. The clock shows scheduled regular trading hours and does not detect exceptional halts.

## Backtest method

![Two equity curves and metrics for each of the NVDA 50/200 backtest periods](docs/nvda-backtest.png)

1. Fetch split- and dividend-adjusted daily prices, including history for the slow average before the trailing ten calendar years. Require at least 2,000 sessions in the ten-year window and enough prior observations for the chosen rule.
2. Split the window chronologically by session count. Use the first 70% in sample and reserve the remaining 30% for testing the fixed rule. The app does no parameter search. Choosing new parameters after inspecting the holdout makes that comparison exploratory.
3. At each close, target a fully invested long position when the fast SMA exceeds the slow SMA, otherwise hold cash. Execute changes at the following session's open. Both periods start at 100 in cash. Only prior closes used for indicator warm-up cross the split.
4. Charge 0.1% fees and 0.1% adverse slippage on every fill. Buy and hold enters at the first open of each period with the same costs. Mark open positions at the final close without a forced exit.
5. Compare closing equity curves, calendar-time CAGR, maximum peak-to-trough drawdown, fills and annualized daily Sharpe. Sharpe uses 252 sessions per year, sample standard deviation and a zero risk-free rate. A dash means zero volatility.

The first vectorbt run can take a minute or more while Numba compiles. The simulation supports fractional positions and omits taxes, liquidity limits and market impact beyond fixed slippage. Results are historical simulations.

## Development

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
