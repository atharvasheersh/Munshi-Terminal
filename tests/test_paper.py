import asyncio
import sqlite3
import time
from datetime import datetime

import pytest

from munshi import app, paper, stream
from munshi.clock import IST
from munshi.commands import parse
from munshi.paper import CAPITAL, Book, instruction, risk
from munshi.simulator import Simulator

NOW = datetime(2026, 12, 21, 11, 0, tzinfo=IST).timestamp()
SYM = "NSE:RELIANCE-EQ"


def quote(now=NOW, **changes):
    return {
        "symbol": SYM,
        "bid_price": 99.9,
        "ask_price": 100,
        "ltp": 100,
        "bid_size": 10,
        "ask_size": 10,
        "exch_feed_time": now,
        **changes,
    }


@pytest.fixture
def book(tmp_path):
    b = Book(tmp_path / "sim.db")
    yield b
    b.db.close()


@pytest.mark.parametrize(
    "text",
    [
        "BUY RELIANCE 0 MKT",
        "SELL TCS -1 MKT",
        "SL TCS NaN",
        "BUY TCS 1 LMT 1.001",
        "BUY NIFTY 1 MKT",
        "BUY A.BO 10 MKT",
        "RESET PAPER 0 CONFIRM",
        "CANCEL -1",
    ],
)
def test_invalid(text):
    with pytest.raises(ValueError):
        parse(text)


def test_quotes_and_funds(book):
    book.command(instruction("BUY RELIANCE 10 MKT"), NOW)
    for q in (
        quote(NOW - 5),
        quote(NOW + 1),
        quote(ask_size=9),
        quote(bid_price=101),
        quote(ask_price=0),
        quote(arrival=NOW - 0.1),
    ):
        assert not book.tick(q, NOW)
    assert not book.tick(quote(NOW + 6 * 3600), NOW + 6 * 3600)
    assert book.tick(quote(), NOW) == 1
    assert book.cash == CAPITAL - 100010 - paper.costs(100010, "BUY")
    assert book.snapshot()["trades"][0]["price"] == 10001
    book.command(instruction("BUY RELIANCE 20000 MKT"), NOW)
    assert not book.tick(quote(ask_size=30000), NOW)
    assert book.snapshot()["orders"][0]["status"] == "REJECTED"


def test_limits_size_and_reservations(book):
    for _ in range(2):
        book.command(instruction("BUY RELIANCE.NS 6 LMT 100"), NOW)
    assert not book.tick(quote(), NOW)
    assert book.tick(quote(ask_price=99.99), NOW) == 1
    book.command(instruction("CANCEL 2"), NOW)
    book.command(instruction("SELL RELIANCE 3 LMT 105"), NOW)
    with pytest.raises(ValueError):
        book.command(instruction("SELL RELIANCE 4 MKT"), NOW)
    book.command(instruction("SL RELIANCE 95"), NOW)
    assert book.pending[-1]["qty"] == 3
    assert book.tick(quote(bid_price=106, ask_price=107), NOW) == 1
    assert not book.tick(quote(ltp=94, bid_size=0), NOW)
    assert book.pending[0]["status"] == "TRIGGERED"
    assert book.tick(quote(), NOW) == 1
    data = book.snapshot()
    assert not data["positions"]
    assert sum(r["pnl"] for r in data["trades"]) == data["equity"] - CAPITAL


def test_reopen_reset_exclusive(tmp_path):
    path = tmp_path / "sim.db"
    first = Book(path)
    first.command(instruction("BUY RELIANCE 1 MKT"), NOW)
    with pytest.raises(sqlite3.OperationalError):
        Book(path)
    first.db.close()
    second = Book(path)
    assert second.tick(quote(), NOW) == 1
    second.checkpoint()
    second.db.close()
    third = Book(path)
    assert third.holdings[SYM]["qty"] == 1
    assert len(third.snapshot()["daily"]) == 1
    third.command(instruction("RESET PAPER 10000 CONFIRM"), NOW)
    assert (
        third.cash == 1000000 and not third.symbols and not third.snapshot()["orders"]
    )
    third.db.close()


def test_derivatives_and_risk():
    for sym in ("NSE:NIFTY26DECFUT", "NSE:NIFTY26DEC25000CE"):
        assert instruction(f"BUY {sym} 65 MKT")[1] == sym
    dd, ratio = risk(100, [(1, 120), (2, 90), (3, 100)])
    assert dd == -0.25 and ratio is not None


@pytest.mark.asyncio
async def test_session_and_execution_independent_of_screen(tmp_path, monkeypatch):
    monkeypatch.setattr(app, "Simulator", lambda: Simulator(tmp_path / "sim.db"))
    monkeypatch.setattr(app, "settings", lambda: ("offline", "offline"))
    monkeypatch.setattr(app.world, "world_quotes", list)
    monkeypatch.setattr(app.fyers, "quotes", lambda _: {SYM: {"ltp": 100}})
    monkeypatch.setattr(paper, "is_open", lambda *_: True)
    starts = []
    pending = asyncio.Queue()

    async def feed(symbols):
        starts.append(symbols)
        while True:
            yield await pending.get()

    monkeypatch.setattr(stream, "ticks", feed)
    terminal = app.Terminal(parse("PAPER"))

    async def wait(condition):
        async with asyncio.timeout(5):
            while not condition():
                await asyncio.sleep(0.02)

    async with terminal.run_test(size=(134, 34)) as pilot:
        await wait(lambda: terminal.sim and terminal.sim.state)
        terminal.action_execute("BUY RELIANCE 2 MKT")
        await wait(lambda: terminal.sim.state["pending"])
        terminal.action_execute("REFRESH")
        terminal.action_execute("INDIA")
        await pilot.pause()
        pending.put_nowait(quote(time.time()))
        await wait(lambda: terminal.sim.state["positions"])
        assert len(terminal.sim.state["orders"]) == 1
        terminal.action_execute("SL RELIANCE 95")
        terminal.action_execute("HELP")
        await wait(lambda: terminal.sim.state["pending"])
        pending.put_nowait(quote(time.time(), ltp=91, bid_price=90, ask_price=91))
        pending.put_nowait(quote(time.time()))
        await wait(lambda: len(terminal.sim.state["trades"]) == 2)
        assert terminal.sim.state["trades"][0]["price"] == 8999
        for cmd in ("TRADES", "PNL", "RISK", "PAPER", "LATENCY"):
            terminal.action_execute(cmd)
            await pilot.pause()
        assert len(starts) == 1
        assert terminal.metrics.count == 3
        assert "p99" in terminal.query_one("#main-data").content.plain
        assert len(terminal.metrics.samples["Paper fill + commit"]) == 2
    assert not terminal.sim.thread.is_alive()
