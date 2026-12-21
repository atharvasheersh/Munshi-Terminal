from datetime import UTC, datetime

import numpy as np
import pandas as pd
import pytest

from munshi import app, plots, world
from munshi.app import Terminal
from munshi.commands import Command


@pytest.fixture
def samples():
    grid = pd.bdate_range("2024-01-01", periods=260)
    close = np.linspace(20, 60, 260)
    return pd.DataFrame(
        {
            "open": close - 1,
            "high": close + 2,
            "low": close - 2,
            "close": close,
            "volume": 100,
        },
        index=grid,
    )


@pytest.fixture
def offline(monkeypatch, samples):
    monkeypatch.setattr(app, "is_open", lambda _: False)
    monkeypatch.setattr(app.equity, "history", lambda *_: samples)
    monkeypatch.setattr(
        app.equity,
        "headlines",
        lambda symbol: [
            {
                "title": f"{symbol} headline",
                "source": "source",
                "date": datetime.now(UTC),
                "url": "https://example.org/story",
            }
        ],
    )
    monkeypatch.setattr(
        world, "world_quotes", lambda: [world.Quote("INDICES", "S&P 500", 100, 0.5)]
    )
    monkeypatch.setattr(
        app.equity,
        "profile",
        lambda symbol: {"name": symbol, "long_description": "Business."},
    )


async def settle(terminal, pilot):
    await terminal.workers.wait_for_complete()
    await pilot.pause()


@pytest.mark.asyncio
async def test_active_symbol_navigation_and_resize(offline, monkeypatch):
    opened = []
    terminal = Terminal(Command("HELP", "NVDA"))
    monkeypatch.setattr(terminal, "open_url", opened.append)
    async with terminal.run_test(size=(145, 43)) as pilot:
        await pilot.press(*"msft", "space", "g", "p", "enter")
        await settle(terminal, pilot)
        assert terminal.current == Command("GP", "MSFT")
        assert "MSFT headline" in terminal.query_one("#news-data").content.plain
        assert "SMA 200" in terminal.query_one("#main-data").content.plain
        await pilot.click("#news-data", offset=(26, 0))
        await pilot.pause()
        assert opened == ["https://example.org/story"]
        await pilot.click("#nav-DES")
        await settle(terminal, pilot)
        assert "Business." in terminal.query_one("#main-data").content.plain
        await pilot.press("up")
        assert terminal.prompt.value == "MSFT DES"
        await pilot.press("escape", "f2")
        await settle(terminal, pilot)
        assert "S&P 500" in terminal.query_one("#main-data").content.plain
        await pilot.resize_terminal(80, 24)
        await pilot.press("g", "p", "enter")
        await settle(terminal, pilot)
        assert terminal.current == Command("GP", "MSFT")
        assert "SMA 50" in terminal.query_one("#main-data").content.plain
        assert terminal.panel("main").max_scroll_y == 0


@pytest.mark.asyncio
async def test_feed_failure_recovery_and_refresh(offline, monkeypatch):
    def no_key():
        raise ValueError("Set FRED_API_KEY in .env")

    monkeypatch.setattr(app.macro, "economic_calendar", no_key)
    terminal = Terminal()
    async with terminal.run_test(size=(110, 31)) as pilot:
        await pilot.press("f3")
        await settle(terminal, pilot)
        assert "FRED_API_KEY" in terminal.query_one("#main-data").content.plain
        monkeypatch.setattr(app.macro, "economic_calendar", list)
        await pilot.press("f5")
        await settle(terminal, pilot)
        assert not terminal.error
        assert terminal.current.code == "ECO"
        assert terminal.quotes[0].last == 100


def test_chart_dimensions_and_full_history_averages(samples):
    text = plots.chart(samples, 100, 23)
    assert len(text.plain.splitlines()) == 23
    assert max(map(len, text.plain.splitlines())) <= 100
    for days in (50, 200):
        assert f"{samples.close.tail(days).mean():.2f}" in text.plain
    assert "SMA 200  —" in plots.chart(samples.tail(100), 100, 23).plain


@pytest.mark.asyncio
async def test_resize_loaded_chart_without_reissuing_gp(offline):
    terminal = Terminal()
    async with terminal.run_test(size=(92, 36)) as pilot:
        await settle(terminal, pilot)
        for width, height in [(84, 35), (155, 43), (118, 31), (80, 24)]:
            await pilot.resize_terminal(width, height)
            await settle(terminal, pilot)
            box = terminal.panel("main")
            text = terminal.query_one("#main-data").content
            assert len(text.plain.splitlines()) == box.content_size.height
            assert max(map(len, text.plain.splitlines())) <= box.content_size.width
            assert box.max_scroll_y == 0
            assert "NVDA headline" in terminal.query_one("#news-data").content.plain
