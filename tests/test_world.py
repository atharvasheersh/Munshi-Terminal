import json
from datetime import date
from types import SimpleNamespace

import ccxt
import pandas as pd
import pytest
import yfinance

from munshi import world


def test_world_snapshot_separates_sessions_and_change_units(monkeypatch):
    calls = []

    def download(symbols, **options):
        calls.append((symbols, options))
        return pd.DataFrame(
            {
                ("Close", "^GSPC"): [100, None, 101],
                ("Close", "^IXIC"): [100, 99, None],
                ("Close", "JPY=X"): [None, None, 145.83],
                ("Close", "GC=F"): [0, 1200, None],
                ("Close", "CL=F"): [80, float("inf"), None],
            },
            index=pd.date_range("2026-03-02", periods=3),
        )

    def ticker_24hr(params):
        calls.append(params)
        return [
            {"symbol": "ETHUSDT", "lastPrice": "NaN"},
            {
                "symbol": "BTCUSDT",
                "lastPrice": "64000.09",
                "priceChangePercent": "-1.5",
                "closeTime": 1704067200000,
            },
        ]

    client = SimpleNamespace(urls={"api": {}}, public_get_ticker_24hr=ticker_24hr)
    monkeypatch.setattr(yfinance, "download", download)
    monkeypatch.setattr(ccxt, "binance", lambda options: client)
    monkeypatch.setattr(world, "treasury", lambda: (4.08, -2, date(2026, 3, 2)))

    snapshot = world.world_quotes()
    rows = {item.name: item for item in snapshot}
    assert len(rows) == len(snapshot) == 16
    assert [item.group for item in snapshot] == (
        ["INDICES"] * 7 + ["FUTURES"] * 3 + ["FX"] * 3 + ["RATES"] + ["CRYPTO"] * 2
    )
    assert rows["S&P 500"].change == pytest.approx(1)
    assert rows["Nasdaq"].change == pytest.approx(-1)
    assert rows["Nasdaq"].asof == "2026-03-03"
    assert rows["Dow"].last is None and rows["Dow"].error
    assert rows["USD/JPY"].last == 145.83 and rows["USD/JPY"].change is None
    assert rows["Gold"].change is None
    assert rows["WTI Crude"].error
    assert rows["US 10Y"] == world.Quote("RATES", "US 10Y", 4.08, -2, asof="2026-03-02")
    assert rows["BTC/USDT"] == world.Quote(
        "CRYPTO", "BTC/USDT", 64000.09, -1.5, asof="2024-01-01 00:00 UTC"
    )
    assert rows["ETH/USDT"].error
    assert client.urls["api"]["public"] == "https://data-api.binance.vision/api/v3"
    assert len(calls) == 2
    params = next(call for call in calls if isinstance(call, dict))
    assert json.loads(params["symbols"]) == ["BTCUSDT", "ETHUSDT"]


def test_feed_failures_are_isolated_and_sanitized(monkeypatch):
    def unavailable(*args, **kwargs):
        raise ValueError("connection failed: api_key=SECRET")

    monkeypatch.setattr(yfinance, "download", unavailable)
    monkeypatch.setattr(ccxt, "binance", unavailable)
    monkeypatch.setattr(world, "treasury", unavailable)
    snapshot = world.world_quotes()
    assert len(snapshot) == 16
    assert all(row.error and row.last is None for row in snapshot)
    assert "SECRET" not in repr(snapshot)

    def missing_key():
        raise ValueError("Set FRED_API_KEY in .env, then restart Munshi.")

    monkeypatch.setattr(world, "treasury", missing_key)
    assert world.world_quotes()[13].error == "Set FRED_API_KEY"
