from datetime import date, datetime

import pandas as pd

from munshi import equity
from munshi.clock import ET


def test_history_adjustment_and_incomplete_day(monkeypatch):
    class Noon(datetime):
        @classmethod
        def now(cls, tz):
            assert tz == ET
            return datetime(2025, 2, 5, 12, tzinfo=tz)

    def prices(kind, symbol, **kwargs):
        assert kwargs["adjustment"] == "splits_and_dividends"
        assert kwargs["start_date"] < date(2014, 1, 1)
        return [
            {
                "date": date(2025, 2, day),
                "open": 50,
                "high": 60,
                "low": 48,
                "close": 56,
                "volume": 200,
            }
            for day in (5, 3, 4)
        ]

    monkeypatch.setattr(equity, "datetime", Noon)
    monkeypatch.setattr(equity, "_fetch", prices)
    result = equity.history("MSFT")
    assert result.index.tolist() == [
        pd.Timestamp("2025-02-03"),
        pd.Timestamp("2025-02-04"),
    ]


def test_financial_period_alignment(monkeypatch):
    def rows(kind, symbol, **kwargs):
        if kind == "cash":
            raise ValueError("Unavailable")
        if kind == "balance":
            return [{"period_ending": date(2024, 1, 1), "total_debt": 345}]
        return [
            {"period_ending": date(year, 1, 1), "net_income": year}
            for year in [2024, 2025]
        ]

    monkeypatch.setattr(equity, "_fetch", rows)
    result = equity.financials("NVDA")
    assert next(iter(result)).year == 2025
    assert result[date(2024, 1, 1)]["net_income"] == 2024
    assert result[date(2024, 1, 1)]["total_debt"] == 345
    assert "total_debt" not in result[date(2025, 1, 1)]
