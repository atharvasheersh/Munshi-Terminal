"""Independent, read-only feeds for the world monitor."""

import json
import math
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime

from .macro import treasury


@dataclass(frozen=True)
class Quote:
    """Changes are percentages, except for rates (basis points)."""

    group: str
    name: str
    last: float | None = None
    change: float | None = None
    error: str | None = None
    asof: str = ""


_YAHOO = {
    "^GSPC": ("INDICES", "S&P 500"),
    "^IXIC": ("INDICES", "Nasdaq"),
    "^DJI": ("INDICES", "Dow"),
    "^FTSE": ("INDICES", "FTSE 100"),
    "^GDAXI": ("INDICES", "DAX"),
    "^N225": ("INDICES", "Nikkei 225"),
    "^NSEI": ("INDICES", "Nifty 50"),
    "ES=F": ("FUTURES", "S&P E-mini"),
    "CL=F": ("FUTURES", "WTI Crude"),
    "GC=F": ("FUTURES", "Gold"),
    "EURUSD=X": ("FX", "EUR/USD"),
    "JPY=X": ("FX", "USD/JPY"),
    "GBPUSD=X": ("FX", "GBP/USD"),
}
_BINANCE = {"BTCUSDT": "BTC/USDT", "ETHUSDT": "ETH/USDT"}


def _yahoo_quotes() -> list[Quote]:
    try:
        import yfinance as yf

        closes = yf.download(
            list(_YAHOO),
            period="5d",
            interval="1d",
            auto_adjust=False,
            ignore_tz=True,
            progress=False,
            threads=4,
            timeout=7,
        )["Close"]
    except Exception:  # noqa: BLE001 - isolate third-party failures at the feed boundary
        return [Quote(*labels, error="Yahoo unavailable") for labels in _YAHOO.values()]

    rows = []
    for symbol, (group, name) in _YAHOO.items():
        try:
            # Exchanges have different holidays. Drop gaps per instrument.
            series = closes[symbol].dropna().sort_index()
            last = float(series.iloc[-1])
            if not math.isfinite(last):
                raise ValueError
            change = None
            if len(series) >= 2:
                previous = float(series.iloc[-2])
                if previous and math.isfinite(previous):
                    change = (last / previous - 1) * 100
            asof = series.index[-1].date().isoformat()
            rows.append(Quote(group, name, last, change, asof=asof))
        except (KeyError, IndexError, AttributeError, ValueError, TypeError):
            rows.append(Quote(group, name, error="No Yahoo data"))
    return rows


def _us_ten_year() -> Quote:
    try:
        rate, change, day = treasury()
        return Quote("RATES", "US 10Y", rate, change, asof=day.isoformat())
    except ValueError as exc:
        missing = str(exc).startswith("Set FRED_API_KEY")
        error = "Set FRED_API_KEY" if missing else "FRED unavailable"
        return Quote("RATES", "US 10Y", error=error)


def _crypto_quotes() -> list[Quote]:
    try:
        import ccxt

        # CCXT's native spot endpoint avoids fetching the full market catalog.
        exchange = ccxt.binance({"timeout": 7000})
        exchange.urls["api"]["public"] = "https://data-api.binance.vision/api/v3"
        data = exchange.public_get_ticker_24hr(
            {"symbols": json.dumps(list(_BINANCE), separators=(",", ":"))}
        )
        tickers = {
            r["symbol"]: r for r in data if isinstance(r, dict) and "symbol" in r
        }
    except Exception:  # noqa: BLE001 - isolate third-party failures at the feed boundary
        return [
            Quote("CRYPTO", name, error="Binance unavailable")
            for name in _BINANCE.values()
        ]

    rows = []
    for symbol, name in _BINANCE.items():
        try:
            item = tickers[symbol]
            last, change = float(item["lastPrice"]), float(item["priceChangePercent"])
            if not (math.isfinite(last) and math.isfinite(change)):
                raise ValueError
            stamp = datetime.fromtimestamp(int(item["closeTime"]) / 1000, UTC)
            rows.append(
                Quote("CRYPTO", name, last, change, asof=f"{stamp:%Y-%m-%d %H:%M} UTC")
            )
        except (KeyError, ValueError, TypeError, OverflowError, OSError):
            rows.append(Quote("CRYPTO", name, error="No Binance data"))
    return rows


def world_quotes() -> list[Quote]:
    """Fetch in parallel and retain a stable order even when one feed is down."""
    with ThreadPoolExecutor(max_workers=3) as pool:
        prices = pool.submit(_yahoo_quotes)
        rate = pool.submit(_us_ten_year)
        crypto = pool.submit(_crypto_quotes)
        return [*prices.result(), rate.result(), *crypto.result()]
