"""Synchronous FRED and EDGAR readers for the terminal's background workers."""

import logging
import os
import time
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from functools import lru_cache
from math import isfinite
from threading import Lock
from zoneinfo import ZoneInfo

import httpx


@dataclass(frozen=True)
class Release:
    date: date
    name: str
    url: str


@dataclass(frozen=True)
class Filing:
    date: date
    form: str
    title: str
    url: str


def _hide_fred_request(record: logging.LogRecord) -> bool:
    # FRED v1 puts the key in the URL, which HTTPX normally logs at INFO.
    return "api.stlouisfed.org/fred/" not in record.getMessage()


logging.getLogger("httpx").addFilter(_hide_fred_request)


def _get(provider: str, url: str, **kwargs) -> dict:
    """Never forward a request URL, body, or raw exception to the UI."""
    try:
        response = httpx.get(url, timeout=httpx.Timeout(10, connect=5), **kwargs)
        response.raise_for_status()
        payload = response.json()
    except httpx.HTTPStatusError as exc:
        code = exc.response.status_code
        hint = ""
        if code in (400, 401, 403):
            setting = "FRED_API_KEY" if provider == "FRED" else "SEC_USER_AGENT"
            hint = f" Check {setting}."
        elif code == 429:
            hint = " Rate limited. Try again later."
        raise ValueError(f"{provider} returned HTTP {code}.{hint}") from None
    except httpx.RequestError:
        raise ValueError(f"Could not reach {provider}. Try again later.") from None
    except ValueError:
        raise ValueError(f"{provider} returned invalid JSON.") from None
    if isinstance(payload, dict):
        return payload
    raise ValueError(f"{provider} returned an unexpected response.")


def _fred(path: str, **params) -> dict:
    key = os.getenv("FRED_API_KEY", "").strip()
    if not key:
        raise ValueError("Set FRED_API_KEY in .env, then restart Munshi.")
    return _get(
        "FRED",
        f"https://api.stlouisfed.org/fred/{path}",
        params={"api_key": key, "file_type": "json", **params},
    )


def economic_calendar() -> list[Release]:
    """Return 14 calendar days of scheduled releases including today (ET)."""
    start = datetime.now(ZoneInfo("America/New_York")).date()
    data = _fred(
        "releases/dates",
        realtime_start=start.isoformat(),
        realtime_end=(start + timedelta(days=13)).isoformat(),
        include_release_dates_with_no_data="true",
        sort_order="asc",
    )
    try:
        return [
            Release(
                date.fromisoformat(row["date"]),
                row["release_name"],
                f"https://fred.stlouisfed.org/release?rid={int(row['release_id'])}",
            )
            for row in data["release_dates"]
        ]
    except (KeyError, TypeError, ValueError):
        raise ValueError("FRED returned an invalid release calendar.") from None


def treasury() -> tuple[float, float, date]:
    """DGS10 in percent, change in basis points and observation date."""
    data = _fred("series/observations", series_id="DGS10", sort_order="desc", limit=10)
    observations = []
    try:
        for row in data["observations"]:
            if row["value"] == ".":  # Holiday or unpublished observation
                continue
            value = float(row["value"])
            if isfinite(value):
                observations.append((value, date.fromisoformat(row["date"])))
            if len(observations) == 2:
                (latest, day), (prior, _) = observations
                return latest, round((latest - prior) * 100, 2), day
    except (KeyError, TypeError, ValueError):
        raise ValueError("FRED returned invalid DGS10 observations.") from None
    raise ValueError("FRED has fewer than two recent DGS10 observations.")


_sec_lock = Lock()
_last_request = 0.0


def _sec(url: str, agent: str) -> dict:
    global _last_request
    # Leave headroom below EDGAR's ten requests per second per user.
    with _sec_lock:
        wait = 0.125 - (time.monotonic() - _last_request)
        if wait > 0:
            time.sleep(wait)
        _last_request = time.monotonic()
    return _get("SEC", url, headers={"User-Agent": agent})


@lru_cache(maxsize=1)
def _companies(agent: str, day: date) -> dict[str, int]:
    """Download EDGAR's complete ticker directory at most once a day per session."""
    data = _sec("https://www.sec.gov/files/company_tickers.json", agent)
    try:
        return {row["ticker"]: int(row["cik_str"]) for row in data.values()}
    except (KeyError, TypeError, ValueError):
        raise ValueError("SEC returned an invalid ticker directory.") from None


def filings(symbol: str) -> list[Filing]:
    """Return up to 25 recent filings, with links to the complete document lists."""
    agent = os.getenv("SEC_USER_AGENT", "").strip()
    if "@" not in agent or not agent.isascii() or not agent.isprintable():
        raise ValueError("Set SEC_USER_AGENT in .env with your name and contact email.")
    cik = _companies(agent, date.today()).get(symbol.strip().upper().replace(".", "-"))
    if cik is None:
        raise ValueError("Ticker not found in the SEC company directory.")

    data = _sec(f"https://data.sec.gov/submissions/CIK{cik:010d}.json", agent)
    try:
        recent = data["filings"]["recent"]
        records = []
        for i, accession in enumerate(recent["accessionNumber"][:25]):
            title = recent["primaryDocDescription"][i] or recent["primaryDocument"][i]
            records.append(
                Filing(
                    date.fromisoformat(recent["filingDate"][i]),
                    recent["form"][i],
                    title or accession,
                    f"https://www.sec.gov/Archives/edgar/data/{cik}/{accession}-index.html",
                )
            )
        return records
    except (KeyError, IndexError, TypeError, ValueError):
        raise ValueError("SEC returned invalid filing metadata.") from None
