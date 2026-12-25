"""Measure simulated matching through durable SQLite commit on synthetic quotes."""

import tempfile
import time
from pathlib import Path
from unittest.mock import patch

import numpy as np

from munshi.paper import instruction
from munshi.simulator import Simulator


def main():
    with (
        tempfile.TemporaryDirectory() as folder,
        patch("munshi.paper.is_open", return_value=True),
    ):
        sim = Simulator(Path(folder) / "replay.db")
        samples = {}
        try:
            for i in range(200):
                side = "SELL" if i % 2 else "BUY"
                sim.submit(instruction(f"{side} RELIANCE 1 MKT"))
                deadline = time.monotonic() + 5
                while (
                    not sim.state
                    or sim.state["pending"] != 1
                    or len(sim.state["orders"]) != i + 1
                ):
                    if time.monotonic() > deadline:
                        raise TimeoutError(sim.message)
                    time.sleep(0.001)
                for size in (0, 10):
                    sim.submit(
                        {
                            "symbol": "NSE:RELIANCE-EQ",
                            "exch_feed_time": time.time(),
                            "ltp": 100,
                            "bid_size": size,
                            "ask_size": size,
                            "bid_price": 99.95,
                            "ask_price": 100,
                        }
                    )
                    label, elapsed = sim.samples.get(timeout=5)
                    samples.setdefault(label, []).append(elapsed)
        finally:
            sim.close()
        assert len(sim.state["trades"]) == 200 and not sim.state["positions"]
        for name, data in samples.items():
            print(
                name,
                len(data),
                "p50/p95/p99 ms",
                np.round(np.percentile(data, [50, 95, 99]), 3),
            )


if __name__ == "__main__":
    main()
