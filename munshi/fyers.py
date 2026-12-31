"""Read-only FYERS v3 calls. Never display broker payloads or credentials on failure."""

import time
from collections import deque
from datetime import datetime, timedelta
from threading import Lock

import httpx
import pandas as pd

from .clock import IST
from .fyers_login import API, credentials
from .instruments import broker

DATA = "https://api-t1.fyers.in/data"
_lock = Lock()
_calls = deque()
_resume = 0.0


class SessionRejected(ValueError):
    """The broker rejected the current access token."""


def _reserve():
    # Per session, stay below the Standard data call limits even on repeated F5.
    with _lock:
        now = time.monotonic()
        while _calls and now - _calls[0] >= 60:
            _calls.popleft()
        if (
            now < _resume
            or len(_calls) >= 48
            or (len(_calls) >= 5 and now - _calls[-5] < 1)
        ):
            raise ValueError("FYERS rate limit. Wait a minute before refreshing.")
        _calls.append(now)


def _get(path, **params):
    global _resume
    account = path in ("holdings", "positions")
    if not account and path not in ("history", "quotes", "depth", "options-chain-v3"):
        raise ValueError("Unsupported FYERS request.")
    auth = credentials()
    _reserve()
    try:
        response = httpx.get(
            f"{API if account else DATA}/{path}",
            params=params,
            headers={
                "Authorization": auth,
                "version": "3",
                "Content-Type": "application/json",
            },
            timeout=10,
        )
        if response.status_code == 429:
            _resume = time.monotonic() + 60
            raise ValueError("FYERS rate limit. Wait a minute.")
        if response.status_code in (401, 403):
            raise SessionRejected("FYERS authorization failed. Sign in with LOGIN.")
        try:
            data = response.json()
        except ValueError:
            raise ValueError("Invalid response from FYERS.") from None
    except httpx.HTTPError:
        raise ValueError("Could not reach FYERS. Retry with F5.") from None
    if not isinstance(data, dict):
        raise ValueError("Unexpected FYERS response.")  # noqa: TRY004
    if response.is_error or data.get("s") != "ok":
        if data.get("code") in (-8, -15, -16, -17, -18, -19, -99):
            raise SessionRejected("FYERS token invalid or expired. Enter LOGIN.")
        raise ValueError(
            "FYERS request failed. Check symbol, session and market permissions."
        )
    return data


def quotes(symbols):
    ids = [broker(s) for s in symbols]
    result = {}
    for row in _get("quotes", symbols=",".join(ids)).get("d", []):
        v = row.get("v", {})
        if row.get("n") in ids and v.get("lp") is not None:
            result[row["n"]] = {
                "ltp": v["lp"],
                "chp": v.get("chp"),
                "open_price": v.get("open_price"),
                "high_price": v.get("high_price"),
                "low_price": v.get("low_price"),
                "vol_traded_today": v.get("volume"),
                "prev_close_price": v.get("prev_close_price"),
                "last_traded_time": v.get("tt"),
            }
    if not result:
        raise ValueError("No FYERS quotes returned. Check symbols or session.")
    return result


def daily(symbol):
    today = datetime.now(IST).date()
    rows = _get(
        "history",
        symbol=broker(symbol),
        resolution="D",
        date_format="1",
        range_from=str(today - timedelta(days=364)),
        range_to=str(today),
        cont_flag="1",
    ).get("candles", [])
    if len(rows) < 2:
        raise ValueError("No daily candles returned by FYERS.")
    bars = pd.DataFrame(
        [row[:6] for row in rows],
        columns=["date", "open", "high", "low", "close", "volume"],
    )
    bars.index = (
        pd.to_datetime(bars.pop("date"), unit="s", utc=True)
        .dt.tz_convert(IST)
        .dt.tz_localize(None)
        .dt.normalize()
    )
    return bars[~bars.index.duplicated(keep="last")].sort_index().astype(float)


def update_bar(bars, tick):
    # Never create a new day's candle from a previous session's last price.
    stamp = tick.get("last_traded_time") or tick.get("exch_feed_time")
    price = tick.get("ltp")
    if not stamp or price is None:
        return bars
    date = pd.Timestamp(float(stamp), unit="s", tz=IST).tz_localize(None).normalize()
    if date < bars.index[-1] or date.date() > datetime.now(IST).date():
        return bars
    if date > bars.index[-1] and not tick.get("open_price"):
        return bars
    result = bars.copy()
    opening = tick.get("open_price") or bars.open.iloc[-1]
    current = date == bars.index[-1]
    result.loc[date] = [
        opening,
        max(
            price,
            opening,
            tick.get("high_price") or (bars.high.iloc[-1] if current else price),
        ),
        min(
            price,
            opening,
            tick.get("low_price") or (bars.low.iloc[-1] if current else price),
        ),
        price,
        tick.get("vol_traded_today") or (bars.volume.iloc[-1] if current else 0),
    ]
    return result


def snapshot(cmd):
    if cmd.code == "PORT":
        return _get("holdings")["holdings"]
    if cmd.code == "POS":
        return [
            row
            for row in _get("positions")["netPositions"]
            if float(row["netQty"]) != 0
        ]
    symbol = broker(cmd.symbol)
    if cmd.code == "DEPTH":
        return _get("depth", symbol=symbol, ohlcv_flag=1)["d"][symbol]
    return _get("options-chain-v3", symbol=symbol, strikecount=15, timestamp="")["data"]
