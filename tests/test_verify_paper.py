import time

import pytest

from munshi import paper
from munshi import verify_paper as check


@pytest.mark.asyncio
async def test_closed_session_never_connects(monkeypatch):
    monkeypatch.setattr(check, "is_open", lambda *_: False)
    monkeypatch.setattr(
        check.fyers, "quotes", lambda *_: pytest.fail("unexpected API call")
    )
    with pytest.raises(check.VerificationError, match="closed"):
        await check.verify()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "scenario", ["success", "stale", "duplicate", "wrong symbol", "missing book"]
)
async def test_release_check_uses_disposable_ledger(monkeypatch, tmp_path, scenario):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(paper, "is_open", lambda *_: True)

    async def fixtures():
        start = time.time()
        for i in range(2):
            now = time.time()
            yield {
                "symbol": "NSE:TCS-EQ" if scenario == "wrong symbol" else check.SYMBOL,
                "exch_feed_time": start
                if scenario == "duplicate"
                else now - 10
                if scenario == "stale"
                else now,
                "arrival": now,
                "ltp": 101,
                "bid_price": 100.95,
                "ask_price": 101,
                "bid_size": 5,
                "ask_size": 0 if scenario == "missing book" else 10,
            }

    if scenario == "success":
        assert await check.round_trip(fixtures())
    else:
        with pytest.raises(check.VerificationError, match="Stream ended"):
            await check.round_trip(fixtures())
    assert not (tmp_path / ".local").exists()
