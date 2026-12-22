from datetime import datetime

import httpx
import pandas as pd
import pytest

from munshi import app, fyers, fyers_login, india, stream
from munshi.clock import IST, is_open
from munshi.commands import parse
from munshi.instruments import WATCH, broker, yahoo


@pytest.mark.parametrize(
    ("line", "fy", "yf"),
    [
        ("RELIANCE IN GP", "NSE:RELIANCE-EQ", "RELIANCE.NS"),
        ("RELIANCE.BO GP", "BSE:RELIANCE-EQ", "RELIANCE.BO"),
        ("NIFTY GP", "NSE:NIFTY50-INDEX", "^NSEI"),
        ("BANKNIFTY GP", "NSE:NIFTYBANK-INDEX", "^NSEBANK"),
        ("SENSEX GP", "BSE:SENSEX-INDEX", "^BSESN"),
        ("VIX", "NSE:INDIAVIX-INDEX", "^INDIAVIX"),
        ("M&M DEPTH", "NSE:M&M-EQ", "M&M.NS"),
    ],
)
def test_route(line, fy, yf):
    cmd = parse(line)
    assert broker(cmd.symbol) == fy
    assert yahoo(cmd.symbol) == yf


@pytest.mark.parametrize("venue", ["NSE", "BSE"])
def test_cash_hours(venue):
    for hm, expected in [
        ((9, 14), False),
        ((9, 15), True),
        ((15, 29), True),
        ((15, 30), False),
    ]:
        assert is_open(datetime(2026, 12, 21, *hm, tzinfo=IST), venue) == expected
    assert not is_open(datetime(2026, 12, 20, 12, tzinfo=IST), venue)


@pytest.fixture
def rest(monkeypatch):
    monkeypatch.setattr(fyers, "credentials", lambda: "demo:dummy")
    monkeypatch.setattr(fyers, "_resume", 0)
    monkeypatch.setattr(fyers, "_calls", type(fyers._calls)())

    def install(response, status=200):
        calls = []

        def get(url, params, headers, timeout):
            assert headers["Authorization"] == "demo:dummy"
            calls.append((url, params))
            return httpx.Response(status, json=response)

        monkeypatch.setattr(fyers.httpx, "get", get)
        return calls

    return install


def test_quotes_and_throttle(rest):
    key = broker("NIFTY")
    calls = rest({"s": "ok", "d": [{"n": key, "v": {"lp": 22100, "chp": 0.5}}]})
    for _ in range(5):
        assert fyers.quotes(["NIFTY"])[key]["ltp"] == 22100
    with pytest.raises(ValueError, match="limit"):
        fyers.quotes(["NIFTY"])
    assert len(calls) == 5 and calls[0][1] == {"symbols": key}


def test_no_auth_details_in_errors(rest):
    rest({"s": "error", "message": "demo:dummy"}, 401)
    with pytest.raises(ValueError, match="sign in|Sign in") as error:
        fyers.snapshot(parse("PORT"))
    assert "dummy" not in str(error.value)


def test_history_and_tick_use_ist_and_no_duplicate_candles(rest):
    stamps = [int(datetime(2025, 2, i, tzinfo=IST).timestamp()) for i in (3, 4, 5)]
    rest({"s": "ok", "candles": [[t, 100, 105, 92, 99, 50] for t in stamps[:2]]})
    bars = fyers.daily("RELIANCE.NS")
    assert bars.index[-1] == pd.Timestamp("2025-02-04")
    assert fyers.update_bar(bars, {"ltp": 34, "last_traded_time": stamps[0]}) is bars
    update = {"ltp": 110, "open_price": 102, "last_traded_time": stamps[2]}
    bars = fyers.update_bar(bars, update)
    bars = fyers.update_bar(bars, dict(update, ltp=101))
    assert list(bars.iloc[-1]) == [102, 110, 101, 101, 0]
    assert len(bars) == 3


def test_chain_and_zero_calls(rest):
    chain = {
        "expiryData": [{"date": "01-01-2026"}],
        "optionsChain": [
            {"option_type": "", "strike_price": -1},
            {
                "option_type": "CE",
                "oi": 125,
                "strike_price": 20000,
                "ltp": 32,
                "oich": -4,
            },
            {
                "option_type": "PE",
                "oi": 250,
                "strike_price": 20000,
                "ltp": 10,
                "oich": 10,
            },
        ],
    }
    calls = rest({"s": "ok", "data": chain})
    for code in ["OMON", "PCR", "OI"]:
        info = fyers.snapshot(parse("NIFTY " + code))
        assert "OI PCR  2.00" in india.snapshot(info, code).plain
    assert calls[0][1]["symbol"] == "NSE:NIFTY50-INDEX"
    chain["optionsChain"][1]["oi"] = 0
    assert "OI PCR  —" in india.options(chain, "PCR").plain


def test_book_and_portfolio(rest):
    key = broker("RELIANCE.NS")
    rest({"s": "ok", "d": {key: {"bids": [{"price": 990, "volume": 500}], "ask": []}}})
    assert (
        "990.00"
        in india.snapshot(fyers.snapshot(parse("RELIANCE DEPTH")), "DEPTH").plain
    )
    calls = rest(
        {"s": "ok", "netPositions": [{"netQty": 0}, {"netQty": -5, "symbol": key}]}
    )
    result = fyers.snapshot(parse("POS"))
    assert len(result) == 1 and "-5" in india.snapshot(result, "POS").plain
    assert calls[0][0].endswith("/api/v3/positions")
    rest({"s": "ok", "holdings": [{"symbol": key, "quantity": 10, "costPrice": 900}]})
    assert "900.00" in india.snapshot(fyers.snapshot(parse("PORT")), "PORT").plain


def test_login_rejects_mismatched_callback():
    for callback in [
        "https://wrong.invalid/?auth_code=x&state=ok",
        "https://demo.invalid/?auth_code=x&state=no",
    ]:
        with pytest.raises(ValueError):
            fyers_login.exchange_code(
                "demo", "test", "https://demo.invalid/", callback, "ok"
            )


@pytest.mark.asyncio
async def test_dashboard_navigation_and_backtest_separation(monkeypatch):
    monkeypatch.setattr(app, "settings", lambda: ("test", "dummy"))
    monkeypatch.setattr(app.world, "world_quotes", list)
    monkeypatch.setattr(app.equity, "headlines", lambda _: [])
    monkeypatch.setattr(fyers, "quotes", lambda _: {broker("NIFTY"): {"ltp": 24000}})
    bars = pd.DataFrame(
        {"open": 98, "close": 100, "low": 97, "high": 102, "volume": 1},
        index=pd.bdate_range("2024-01-01", periods=240),
    )
    monkeypatch.setattr(fyers, "daily", lambda _: bars)

    async def ticks(symbols):
        yield {"symbol": broker(symbols[0]), "ltp": 24015}

    monkeypatch.setattr(stream, "ticks", ticks)
    seen = []

    def history(symbol, slow):
        seen.append(symbol)
        raise ValueError("Yahoo history requested")

    monkeypatch.setattr(app.equity, "history", history)
    terminal = app.Terminal(parse("INDIA"))
    async with terminal.run_test(size=(132, 38)) as pilot:
        await terminal.workers.wait_for_complete()
        terminal.flush_ticks()
        await pilot.pause()
        assert "24,015.00" in terminal.query_one("#main-data").content.plain
        assert "IST" in str(terminal.query_one("#time").content)
        await pilot.click("#main-data", offset=(3, 1))
        await pilot.pause()
        await terminal.workers.wait_for_complete()
        assert terminal.current == parse("NIFTY GP")
        assert terminal.live_bars is bars
        terminal.action_execute("BT")
        await terminal.workers.wait_for_complete()
        assert seen == ["NIFTY"]
        assert terminal.live_bars is None
        assert "Yahoo history" in terminal.error
        assert len(WATCH) <= 100
