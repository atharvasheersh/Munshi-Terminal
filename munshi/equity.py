"""OpenBB's Yahoo Finance provider, called directly without an API server."""

import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from functools import lru_cache

import pandas as pd

from .clock import ET, IST, session
from .instruments import broker, exchange, yahoo


def delayed_quotes(symbols):
    """Unauthenticated, explicitly labelled daily snapshot for the India screen."""
    import yfinance as yf

    prices = yf.download(
        [yahoo(name) for name in symbols],
        period="5d",
        interval="1d",
        group_by="ticker",
        auto_adjust=False,
        ignore_tz=True,
        progress=False,
        threads=4,
        timeout=8,
    )
    result = {}
    for symbol in symbols:
        if yahoo(symbol) not in prices:
            continue
        rows = prices[yahoo(symbol)].dropna(subset=["Close"])
        if rows.empty:
            continue
        latest = rows.iloc[-1]
        move = None
        if len(rows) > 1 and rows.Close.iloc[-2]:
            move = 100 * (latest.Close / rows.Close.iloc[-2] - 1)
        result[broker(symbol)] = {
            "ltp": latest.Close,
            "chp": move,
            "open_price": latest.Open,
            "high_price": latest.High,
            "low_price": latest.Low,
            "vol_traded_today": latest.Volume,
        }
    if not result:
        raise ValueError(
            "Yahoo unavailable. Sign into FYERS to enable Indian market data."
        )
    return result


@lru_cache(maxsize=1)
def _fetchers():
    # Import the extension lazily to keep cold starts out of the UI thread.
    from openbb_yfinance.models.balance_sheet import YFinanceBalanceSheetFetcher
    from openbb_yfinance.models.cash_flow import YFinanceCashFlowStatementFetcher
    from openbb_yfinance.models.company_news import YFinanceCompanyNewsFetcher
    from openbb_yfinance.models.equity_historical import YFinanceEquityHistoricalFetcher
    from openbb_yfinance.models.equity_profile import YFinanceEquityProfileFetcher
    from openbb_yfinance.models.income_statement import YFinanceIncomeStatementFetcher

    return {
        "history": YFinanceEquityHistoricalFetcher,
        "news": YFinanceCompanyNewsFetcher,
        "profile": YFinanceEquityProfileFetcher,
        "income": YFinanceIncomeStatementFetcher,
        "balance": YFinanceBalanceSheetFetcher,
        "cash": YFinanceCashFlowStatementFetcher,
    }


def _fetch(kind, symbol, **params) -> list[dict]:
    try:
        fetcher = _fetchers()[kind]
        rows = asyncio.run(fetcher.fetch_data({"symbol": symbol, **params}))
        return [row.model_dump() for row in rows]
    except Exception:  # noqa: BLE001 - keep provider errors out of the UI
        raise ValueError(
            f"No {kind} data from OpenBB / Yahoo for {symbol}. Check ticker or retry."
        ) from None


def history(symbol: str, slow: int = 200) -> pd.DataFrame:
    """Consistently adjusted daily OHLC, with extra sessions for SMA warm-up."""
    venue = exchange(symbol)
    now = datetime.now(ET if venue == "NYSE" else IST)
    start = (pd.Timestamp(now.date()) - pd.DateOffset(years=10)).date()
    rows = _fetch(
        "history",
        yahoo(symbol),
        start_date=start - timedelta(days=slow * 2 + 90),
        interval="1d",
        adjustment="splits_and_dividends",
    )
    if not rows:
        raise ValueError(f"No daily prices for {symbol}.")
    bars = pd.DataFrame(rows).set_index("date").sort_index()
    bars.index = pd.DatetimeIndex(bars.index)
    bars = bars[["open", "high", "low", "close", "volume"]].astype(float)
    bars = bars.dropna(subset=["open", "high", "low", "close"])
    # An unfinished daily candle must never enter a backtest.
    today = session(now.date(), venue)
    if today and now < today[1]:
        bars = bars[bars.index.date < now.date()]
    if len(bars) < 2:
        raise ValueError(f"Insufficient daily bars for {symbol}.")
    return bars


def headlines(symbol: str) -> list[dict]:
    rows = _fetch("news", yahoo(symbol))
    return sorted(rows, key=lambda row: row["date"], reverse=True)


def profile(symbol: str) -> dict:
    rows = _fetch("profile", symbol)
    if not rows:
        raise ValueError(f"No company description for {symbol}.")
    return rows[0]


def financials(symbol: str) -> dict:
    """Align fiscal periods across all three statements, retaining partial results."""
    periods = {}
    with ThreadPoolExecutor(max_workers=3) as pool:
        futures = [
            pool.submit(_fetch, kind, symbol, period="annual", limit=5)
            for kind in ("income", "balance", "cash")
        ]
        for future in futures:
            try:
                rows = future.result()
            except ValueError:
                continue
            for row in rows:
                periods.setdefault(row["period_ending"], {}).update(
                    {k: v for k, v in row.items() if v is not None}
                )
    if not periods:
        raise ValueError(f"No financials from OpenBB / Yahoo for {symbol}.")
    return dict(sorted(periods.items(), reverse=True))
