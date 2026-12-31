"""After-close accounting check using FYERS closing marks and simulated quotes."""

import tempfile
import time
from contextlib import closing
from datetime import datetime
from pathlib import Path

from . import fyers
from .clock import IST, session
from .commands import parse
from .instruments import WATCH, broker
from .paper import CAPITAL, Book, costs, money
from .verify_paper import VerificationError

EQUITIES = tuple(s for s in WATCH if s.endswith(".NS"))


def closing_marks(day):
    quotes = fyers.quotes(EQUITIES)
    marks = {}
    for name in EQUITIES:
        time.sleep(0.3)
        bars = fyers.daily(name)
        close = money(bars.close.iloc[-1])
        quote = quotes.get(broker(name), {})
        if bars.index[-1].date() != day or close != money(quote.get("ltp")):
            raise VerificationError(f"Unconfirmed closing mark for {name}.")
        marks[name] = close
    return marks


def replay(marks, end):
    """Use the real matching engine, with an explicit replay clock and no live ledger."""
    if not marks:
        raise VerificationError("No marks to replay.")
    expected = []
    with tempfile.TemporaryDirectory(prefix="munshi-close-") as folder:
        path = Path(folder) / "test.sqlite3"
        book = Book(path)
        with closing(book.db):
            for i, (name, mark) in enumerate(marks.items()):
                # Same closing mark for both sides. Neither spread nor depth
                # is observable from a daily candle.
                tick = {
                    "symbol": broker(name),
                    "ltp": mark / 100,
                    "bid_price": (mark - 5) / 100,
                    "ask_price": (mark + 5) / 100,
                    "bid_size": 1,
                    "ask_size": 1,
                }
                for j, side in enumerate(("BUY", "SELL")):
                    stamp = end - 4 * (len(marks) - i) + 2 * j
                    book.command(parse(f"{side} {name} 1 MKT").action, stamp - 1)
                    if book.tick({**tick, "exch_feed_time": stamp}, stamp) != 1:
                        raise VerificationError(f"Missing simulated {side} for {name}.")
                    base = mark + 5 if side == "BUY" else mark - 5
                    slip = (base + 9999) // 10000
                    price = base + slip if side == "BUY" else base - slip
                    expected.append((broker(name), side, price, costs(price, side)))
            book.checkpoint()
            # Submit a separate market order after the bell. Even a fresh
            # quote with a full book must leave the order unfilled.
            book.command(parse(f"BUY {name} 1 MKT").action, end + 1)
            if (
                book.tick({**tick, "exch_feed_time": end + 2}, end + 2)
                or len(book.pending) != 1
            ):
                raise VerificationError("After-hours protection failed.")
            book.command(("CANCEL", book.pending[0]["id"]), end + 3)

        reopened = Book(path)
        with closing(reopened.db):
            data = reopened.snapshot()
        fills = sorted(data["trades"], key=lambda row: row["id"])
        actual = [(r["symbol"], r["side"], r["price"], r["fee"]) for r in fills]
        if actual != expected or any(r["qty"] != 1 for r in fills):
            raise VerificationError("Unexpected fills or costs after reopen.")
        fees = sum(r[3] for r in expected)
        net = (
            sum(price if side == "SELL" else -price for _, side, price, _ in expected)
            - fees
        )
        if (
            data["pending"]
            or data["positions"]
            or data["fees"] != fees
            or data["cash"] != CAPITAL + net
            or data["equity"] != data["cash"]
            or sum(r["pnl"] for r in fills) != net
        ):
            raise VerificationError("Paper ledger failed reconciliation.")
        return len(fills), fees, net


def verify():
    now = datetime.now(IST)
    window = session(now.date(), "NSE")
    if not window or now < window[1]:
        raise VerificationError("Requires today's completed NSE cash session.")
    marks = closing_marks(now.date())
    count, fees, net = replay(marks, int(window[1].timestamp()))
    print(
        f"PASS  {now.date()} FYERS close replay | {len(marks)} matched marks | {count} simulated fills"
    )
    print(
        f"Modeled spread and size | fees INR {fees / 100:.2f} | net INR {net / 100:.2f}"
    )
    print("Flat after reopen | cash and P&L reconciled | after-hours fill blocked")


if __name__ == "__main__":
    try:
        verify()
    except VerificationError as exc:
        raise SystemExit(f"BLOCKED  {exc}") from None
    except Exception:  # noqa: BLE001 - keep provider data out of logs
        raise SystemExit(
            "BLOCKED  Check FYERS session, closing prices and local storage."
        ) from None
