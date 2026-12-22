"""Exchange-local regular cash sessions."""

from datetime import date, datetime
from functools import lru_cache
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")
IST = ZoneInfo("Asia/Kolkata")


@lru_cache(maxsize=8)
def session(day: date, exchange="NYSE") -> tuple[datetime, datetime] | None:
    import pandas_market_calendars as calendars

    schedule = calendars.get_calendar(exchange).schedule(day, day)
    if schedule.empty:
        return None
    row = schedule.iloc[0]
    return row.market_open.to_pydatetime(), row.market_close.to_pydatetime()


def is_open(now: datetime, exchange="NYSE") -> bool:
    window = session(now.astimezone(ET if exchange == "NYSE" else IST).date(), exchange)
    return window is not None and window[0] <= now < window[1]
