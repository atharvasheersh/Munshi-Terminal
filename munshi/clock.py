"""Regular US cash session, including exchange holidays and shortened days."""

from datetime import date, datetime
from functools import lru_cache
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")


@lru_cache(maxsize=8)
def session(day: date) -> tuple[datetime, datetime] | None:
    import pandas_market_calendars as calendars

    schedule = calendars.get_calendar("NYSE").schedule(day, day)
    if schedule.empty:
        return None
    row = schedule.iloc[0]
    return row.market_open.to_pydatetime(), row.market_close.to_pydatetime()


def is_open(now: datetime) -> bool:
    window = session(now.astimezone(ET).date())
    return window is not None and window[0] <= now < window[1]
