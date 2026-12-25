"""Bounded local timings. Exchange clocks never enter the latency percentiles."""

from collections import defaultdict, deque
from time import perf_counter_ns

import numpy as np
from rich.text import Text

from .plots import AMBER, DIM, LIGHT


class Latency:
    def __init__(self):
        self.samples = defaultdict(lambda: deque(maxlen=2048))
        self.count = 0
        self.last = None
        self.seen = set()
        self.pending = {}

    def ingest(self, tick):
        now = perf_counter_ns()
        self.count += 1
        self.seen.add(tick["symbol"])
        self.last = now
        if tick.get("received_ns"):
            self.samples["SDK to terminal"].append((now - tick["received_ns"]) / 1e6)
        return now

    def rendered(self, stamps):
        now = perf_counter_ns()
        self.samples["Pending to refresh"].extend((now - s) / 1e6 for s in stamps)

    def view(self, subscribed, status):
        age = (perf_counter_ns() - self.last) / 1e9 if self.last else None
        state = "NO TICKS" if age is None else f"Last tick {age:.1f}s ago"
        out = Text(f"FYERS STANDARD    {status}    {state}\n", AMBER)
        out.append(
            f"{subscribed}/100 requested    {len(self.seen)} seen    {self.count:,} ticks\n\n",
            LIGHT,
        )
        out.append(
            f"{'LOCAL TIME / ms':<23}{'N':>7}{'p50':>11}{'p95':>11}{'p99':>11}\n", AMBER
        )
        for label in (
            "SDK to terminal",
            "Tick handling",
            "Pending to refresh",
            "Paper decision",
            "Paper fill + commit",
        ):
            data = self.samples[label]
            values = (
                "".join(f"{n:11.3f}" for n in np.percentile(data, [50, 95, 99]))
                if data
                else "          —          —          —"
            )
            out.append(f"{label:<23}{len(data):>7}{values}\n", LIGHT)
        out.append(
            "\nLatest 2,048 samples per row. Local monotonic clock.\n"
            "Refresh starts at the first pending tick per visible symbol.\n"
            "Paper timings include queue time. Fills include SQLite commit.\n"
            "Exchange, network and physical screen delays are excluded.\n"
            "Open INDIA to collect display samples, then return here.",
            DIM,
        )
        return out
