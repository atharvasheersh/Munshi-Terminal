"""FYERS SDK subprocess. Only normalized public quote fields leave this process."""

import json
import logging
import os
import sys
import tempfile
import threading
import time

FIELDS = (
    "symbol",
    "ask_price",
    "bid_price",
    "ask_size",
    "bid_size",
    "ltp",
    "chp",
    "prev_close_price",
    "open_price",
    "high_price",
    "low_price",
    "vol_traded_today",
    "exch_feed_time",
    "last_traded_time",
)


def main():
    logging.disable(logging.CRITICAL)
    from fyers_apiv3.FyersWebsocket.data_ws import FyersDataSocket

    request = json.loads(sys.stdin.readline())
    symbols = request["symbols"]
    if not 1 <= len(symbols) <= 100:
        return

    lock = threading.Lock()
    connected = False

    def on_message(message):
        received = time.perf_counter_ns()
        arrival = time.time()
        if (
            isinstance(message, dict)
            and message.get("symbol") in symbols
            and "ltp" in message
        ):
            print(
                json.dumps(
                    {
                        "received_ns": received,
                        "arrival": arrival,
                        **{key: message[key] for key in FIELDS if key in message},
                    }
                ),
                flush=True,
            )

    def on_connect():
        nonlocal connected
        with lock:
            socket.subscribe(symbols=symbols, data_type="SymbolUpdate")
            connected = True

    # The SDK creates file handlers even with write_to_file disabled.
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        os.chdir(folder)
        socket = FyersDataSocket(
            access_token=request["auth"],
            write_to_file=False,
            reconnect=True,
            reconnect_retry=3,
            on_connect=on_connect,
            on_message=on_message,
            on_error=lambda _: None,
            on_close=lambda _: None,
        )
        socket.connect()
        for line in sys.stdin:
            requested = json.loads(line)
            if not 1 <= len(requested) <= 100:
                continue
            with lock:
                remove = sorted(set(symbols) - set(requested))
                add = sorted(set(requested) - set(symbols))
                symbols = requested
                if connected and remove:
                    socket.unsubscribe(symbols=remove, data_type="SymbolUpdate")
                if connected and add:
                    socket.subscribe(symbols=add, data_type="SymbolUpdate")
        socket.close_connection()


if __name__ == "__main__":
    main()
