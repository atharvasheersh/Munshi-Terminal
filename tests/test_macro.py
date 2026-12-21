"""Exercise provider requests without using credentials or external data."""

import logging
from datetime import date, timedelta

import httpx
import pytest

from munshi import macro


@pytest.fixture
def feed(monkeypatch):
    monkeypatch.setenv("FRED_API_KEY", "test-only-placeholder")
    monkeypatch.setenv("SEC_USER_AGENT", "Munshi test@example.org")
    macro._companies.cache_clear()
    calls, responses = [], []

    def handle(request):
        calls.append(request)
        return responses.pop(0)

    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        monkeypatch.setattr(httpx, "get", client.get)
        yield calls, responses
    macro._companies.cache_clear()


def test_requires_config_before_network(feed, monkeypatch):
    monkeypatch.delenv("FRED_API_KEY")
    monkeypatch.delenv("SEC_USER_AGENT")
    for reader in (macro.treasury, macro.economic_calendar):
        with pytest.raises(ValueError, match="FRED_API_KEY"):
            reader()
    with pytest.raises(ValueError, match="SEC_USER_AGENT"):
        macro.filings("NVDA")
    assert not feed[0]


def test_includes_unpublished_releases(feed):
    calls, responses = feed
    release = {"release_id": 10, "release_name": "CPI", "date": "2025-02-12"}
    responses.append(httpx.Response(200, json={"release_dates": [release]}))
    assert macro.economic_calendar() == [
        macro.Release(
            date(2025, 2, 12), "CPI", "https://fred.stlouisfed.org/release?rid=10"
        )
    ]
    url = calls[0].url
    assert url.path == "/fred/releases/dates"
    assert url.params["include_release_dates_with_no_data"] == "true"
    assert url.params["sort_order"] == "asc"
    start = date.fromisoformat(url.params["realtime_start"])
    assert date.fromisoformat(url.params["realtime_end"]) == start + timedelta(days=13)


def test_yield_skips_holidays_and_returns_bp(feed):
    calls, responses = feed
    rows = [
        {"date": "2025-01-21", "value": "4.32"},
        {"date": "2025-01-20", "value": "."},
        {"date": "2025-01-17", "value": "4.35"},
    ]
    responses.append(httpx.Response(200, json={"observations": rows}))
    assert macro.treasury() == (4.32, -3.0, date(2025, 1, 21))
    url = calls[0].url
    assert url.path == "/fred/series/observations"
    assert url.params["series_id"] == "DGS10"
    assert url.params["sort_order"] == "desc"


def test_fred_errors_and_logs_hide_key(feed, caplog):
    caplog.set_level(logging.INFO, logger="httpx")
    feed[1].extend(
        [
            httpx.Response(400, text="test-only-placeholder"),
            httpx.Response(200, text="invalid JSON"),
            httpx.Response(200, json={"observations": []}),
        ]
    )
    for message in ("Check FRED_API_KEY", "invalid JSON", "fewer than two"):
        with pytest.raises(ValueError, match=message) as error:
            macro.treasury()
        assert "test-only-placeholder" not in str(error.value)
    assert "test-only-placeholder" not in caplog.text


def test_edgar_looks_up_cik_and_reuses_directory(feed):
    calls, responses = feed
    directory = {"0": {"ticker": "BRK-B", "cik_str": 1067983}}
    recent = {
        "accessionNumber": ["0001067983-25-000001"],
        "primaryDocDescription": [""],
        "primaryDocument": ["report.htm"],
        "filingDate": ["2025-02-24"],
        "form": ["10-K"],
    }
    responses.append(httpx.Response(200, json=directory))
    responses.append(httpx.Response(200, json={"filings": {"recent": recent}}))
    assert macro.filings("brk.b") == [
        macro.Filing(
            date(2025, 2, 24),
            "10-K",
            "report.htm",
            "https://www.sec.gov/Archives/edgar/data/1067983/0001067983-25-000001-index.html",
        )
    ]
    with pytest.raises(ValueError, match="not found"):
        macro.filings("UNKNOWN")
    assert [request.url.path for request in calls] == [
        "/files/company_tickers.json",
        "/submissions/CIK0001067983.json",
    ]
    assert all(req.headers["user-agent"] == "Munshi test@example.org" for req in calls)
