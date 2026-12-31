from datetime import date

import pandas as pd
import pytest

from munshi import verify_close as check
from munshi.clock import session

DAY = date(2026, 12, 31)


def test_replay_reconciles_and_never_opens_user_account(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    end = int(session(DAY, "NSE")[1].timestamp())
    # INR 100 mark, fills 100.07 / 99.94 and charges 4 + 14 paise.
    assert check.replay({"RELIANCE.NS": 10000}, end) == (2, 18, -31)
    assert not (tmp_path / ".local").exists()


@pytest.mark.parametrize("day,price", [("2026-12-30", 100), ("2026-12-31", 101)])
def test_reject_stale_or_mismatched_marks(monkeypatch, day, price):
    monkeypatch.setattr(check.time, "sleep", lambda _: None)
    monkeypatch.setattr(
        check.fyers, "quotes", lambda names: {check.broker(names[0]): {"ltp": price}}
    )
    monkeypatch.setattr(
        check.fyers,
        "daily",
        lambda _: pd.DataFrame({"close": [100]}, index=pd.to_datetime([day])),
    )
    with pytest.raises(check.VerificationError, match="Unconfirmed"):
        check.closing_marks(DAY)
