"""Offline Textual replay. Run against either checkout using its editable install."""

import asyncio
import time
from pathlib import Path
from unittest.mock import patch

import numpy as np

from munshi import app
from munshi.commands import parse
from munshi.instruments import WATCH, broker


async def main():
    pending = {}
    delays = []
    frames = []
    done = asyncio.Event()

    async def ticks(symbols):
        start = time.perf_counter()
        for i in range(600):
            await asyncio.sleep(max(0, start + i * 0.020 - time.perf_counter()))
            symbol = broker(WATCH[i % len(WATCH)])
            pending.setdefault(symbol, time.perf_counter_ns())
            yield {"symbol": symbol, "ltp": 100 + i / 100, "chp": i / 100}
        done.set()

    class Replay(app.Terminal):
        CSS_PATH = Path(app.__file__).with_name("terminal.tcss")

        def flush_ticks(self):
            if not self.ticks:
                return
            batch = list(pending.values())
            pending.clear()
            super().flush_ticks()
            self.call_after_refresh(record, batch)

    def record(batch):
        now = time.perf_counter_ns()
        frames.append(now)
        delays.extend((now - stamp) / 1e6 for stamp in batch)

    with (
        patch.object(app, "settings", return_value=("offline", "offline")),
        patch.object(app.world, "world_quotes", return_value=[]),
        patch.object(
            app.fyers, "quotes", return_value={broker(s): {"ltp": 100} for s in WATCH}
        ),
        patch.object(app.stream, "ticks", ticks),
    ):
        terminal = Replay(parse("INDIA"))
        async with terminal.run_test(size=(122, 31)) as pilot:
            await asyncio.wait_for(done.wait(), 20)
            await asyncio.sleep(1.2)
            await pilot.pause()
            assert (
                not pending
                and terminal.result[broker(WATCH[599 % len(WATCH)])]["ltp"] == 105.99
            )
            print(
                "600 ticks / 14 symbols / 50 Hz",
                len(frames),
                "frames",
                len(delays),
                "dirty symbols",
            )
            print(
                "first pending update to post-refresh p50/p95/p99 ms",
                np.round(np.percentile(delays, [50, 95, 99]), 2),
            )


if __name__ == "__main__":
    asyncio.run(main())
