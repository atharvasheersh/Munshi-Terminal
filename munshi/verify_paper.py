"""Opt-in live market-data check. Never open the user's paper account."""

import asyncio
import tempfile
import time
from contextlib import aclosing, closing
from datetime import datetime
from pathlib import Path

from . import fyers, stream
from .clock import IST, is_open
from .commands import parse
from .instruments import broker
from .paper import CAPITAL, Book, costs, money
from .simulator import Simulator

NAME = "RELIANCE.NS"
SYMBOL = broker(NAME)


class VerificationError(Exception):
    pass


async def wait_for_state(sim, ready):
    async with asyncio.timeout(5):
        while sim.thread.is_alive():
            state = sim.state
            if state and ready(state):
                return state
            await asyncio.sleep(0.01)
    raise VerificationError("Simulator stopped unexpectedly.")


async def round_trip(feed):
    with tempfile.TemporaryDirectory(prefix="munshi-smoke-") as directory:
        ledger = Path(directory) / "check.sqlite3"
        expected = []
        stamp = 0
        with closing(Simulator(ledger)) as sim:
            await wait_for_state(sim, lambda s: s["cash"] == CAPITAL)
            for side in ("BUY", "SELL"):
                sim.submit(parse(f"{side} {NAME} 1 MKT").action)
                state = await wait_for_state(sim, lambda s: s["pending"] == 1)
                submitted = state["orders"][0]["created"]
                async for tick in feed:
                    now = time.time()
                    ts = tick.get("exch_feed_time", 0)
                    if (
                        tick.get("symbol") != SYMBOL
                        or ts <= stamp
                        or not 0 <= now - ts <= 3
                        or not submitted <= tick.get("arrival", 0) <= now
                        or min(tick.get("bid_size", 0), tick.get("ask_size", 0)) < 1
                    ):
                        continue
                    try:
                        bid, ask = (
                            money(tick.get("bid_price")),
                            money(tick.get("ask_price")),
                        )
                        money(tick.get("ltp"))
                    except ValueError:
                        continue
                    if bid > ask or ts < int(submitted):
                        continue
                    price = (
                        (ask * 10001 + 9999) // 10000
                        if side == "BUY"
                        else bid * 9999 // 10000
                    )
                    sim.submit(tick)
                    result = await wait_for_state(sim, lambda s: s["pending"] == 0)
                    if len(result["trades"]) != len(expected) + 1:
                        raise VerificationError("Simulated order did not fill.")
                    expected.append((side, price, costs(price, side)))
                    stamp = ts
                    break
                else:
                    raise VerificationError(
                        "Stream ended before two distinct fresh quotes arrived."
                    )

        book = Book(ledger)
        with closing(book.db):
            saved = book.snapshot()
        fills = sorted(saved["trades"], key=lambda row: row["id"])
        actual = [(row["side"], row["price"], row["fee"]) for row in fills]
        if actual != expected or any(
            row["symbol"] != SYMBOL or row["qty"] != 1 for row in fills
        ):
            raise VerificationError("Persisted fills disagree with the quotes.")
        net = expected[1][1] - expected[0][1] - sum(item[2] for item in expected)
        if (
            saved["pending"]
            or saved["positions"]
            or saved["cash"] != CAPITAL + net
            or saved["equity"] != saved["cash"]
            or fills[1]["pnl"] != net
        ):
            raise VerificationError(
                "Cash, holdings or realized P&L failed reconciliation."
            )
        return datetime.fromtimestamp(stamp, IST)


async def verify():
    if not is_open(datetime.now(IST), "NSE"):
        raise VerificationError("NSE cash session closed. Retry during regular hours.")
    try:
        quotes = await asyncio.to_thread(fyers.quotes, [NAME])
    except ValueError as exc:
        raise VerificationError(
            "FYERS quote unavailable. Check credentials and access."
        ) from exc
    if SYMBOL not in quotes:
        raise VerificationError("Missing FYERS quote for RELIANCE.")
    async with aclosing(stream.ticks([NAME])) as feed, asyncio.timeout(90):
        return await round_trip(feed)


if __name__ == "__main__":
    try:
        stamp = asyncio.run(verify())
    except VerificationError as error:
        raise SystemExit(f"BLOCKED  {error}") from None
    except TimeoutError:
        raise SystemExit(
            "BLOCKED  Timed out waiting for fresh quotes or simulated fills."
        ) from None
    except Exception:  # noqa: BLE001 - avoid printing broker payloads
        raise SystemExit(
            "BLOCKED  Check the FYERS SDK, local storage and session."
        ) from None
    print(
        f"PASS  {stamp:%Y-%m-%d %H:%M:%S IST}  FYERS RELIANCE  2 paper fills  flat  cash and P&L reconciled after reopen"
    )
