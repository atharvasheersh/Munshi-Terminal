import io
import json
import sys
import time
from types import SimpleNamespace

import pytest

from munshi import socket_worker, stream
from munshi.latency import Latency


def test_subscription_cap_and_latest_set():
    symbols = stream.Subscriptions(["NIFTY"])
    symbols.replace(["NIFTY"])
    assert not symbols.changed.is_set()
    symbols.replace(["NIFTY", "TCS.NS"])
    assert symbols.changed.is_set()
    with pytest.raises(ValueError):
        symbols.replace(list(range(101)))
    assert symbols == ["NIFTY", "TCS.NS"]


def test_sdk_deltas_and_filtered_timing(monkeypatch, tmp_path, capsys):
    events = []
    first = "NSE:TCS-EQ"
    second = "NSE:RELIANCE-EQ"

    class FakeSocket:
        def __init__(self, **opts):
            self.opts = opts

        def connect(self):
            self.opts["on_connect"]()

        def subscribe(self, symbols, data_type):
            events.append(("add", symbols))
            self.opts["on_message"](
                {
                    "symbol": symbols[0],
                    "ltp": 100,
                    "bid_size": 10,
                    "ask_price": 101,
                    "irrelevant": "private",
                }
            )

        def unsubscribe(self, symbols, data_type):
            events.append(("drop", symbols))

        def close_connection(self):
            events.append(("close", []))

    monkeypatch.setitem(
        sys.modules,
        "fyers_apiv3.FyersWebsocket.data_ws",
        SimpleNamespace(FyersDataSocket=FakeSocket),
    )
    lines = [{"auth": "test", "symbols": [first]}, [first, second], [second]]
    monkeypatch.setattr(
        sys, "stdin", io.StringIO("".join(json.dumps(s) + "\n" for s in lines))
    )
    monkeypatch.setattr(socket_worker.logging, "disable", lambda *_: None)
    monkeypatch.chdir(tmp_path)
    socket_worker.main()
    assert events == [
        ("add", [first]),
        ("add", [second]),
        ("drop", [first]),
        ("close", []),
    ]
    rows = [json.loads(s) for s in capsys.readouterr().out.splitlines()]
    assert rows[-1]["symbol"] == second and rows[-1]["bid_size"] == 10
    assert all(
        "irrelevant" not in r and r["received_ns"] <= time.perf_counter_ns()
        for r in rows
    )


def test_bounded_local_metrics():
    metrics = Latency()
    for _ in range(2100):
        metrics.ingest({"symbol": "demo", "received_ns": time.perf_counter_ns()})
    assert metrics.count == 2100 and len(metrics.samples["SDK to terminal"]) == 2048
    assert "p99" in metrics.view(14, "TEST").plain
