"""Keep the SDK's exact dependency pins out of the terminal process."""

import asyncio
import json
import math
import os
import subprocess
from pathlib import Path

from .fyers_login import credentials
from .instruments import broker


class Subscriptions(list):
    """One mutable set of symbols per terminal, bounded by FYERS Standard."""

    def __init__(self, symbols):
        super().__init__(symbols)
        self.changed = asyncio.Event()

    def replace(self, symbols):
        if not 1 <= len(symbols) <= 100:
            raise ValueError("FYERS Standard supports up to 100 symbols.")
        if self != list(symbols):
            self[:] = symbols
            self.changed.set()


async def send_changes(symbols, stdin, payload):
    while True:
        await symbols.changed.wait()
        symbols.changed.clear()
        payload["symbols"] = [broker(s) for s in symbols]
        stdin.write(json.dumps(payload["symbols"]).encode() + b"\n")
        await stdin.drain()


async def ticks(symbols):
    interpreter = Path(".local/fyers") / (
        "Scripts/python.exe" if os.name == "nt" else "bin/python"
    )
    if not interpreter.is_file():
        return
    payload = {"auth": credentials(), "symbols": [broker(symbol) for symbol in symbols]}
    child = await asyncio.create_subprocess_exec(
        str(interpreter.absolute()),
        "-I",
        "-u",
        str(Path(__file__).with_name("socket_worker.py")),
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
        env={
            k: v
            for k, v in os.environ.items()
            if not k.startswith(("FYERS_", "FRED_", "SEC_"))
        },
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
    )
    sender = None
    try:
        child.stdin.write(json.dumps(payload).encode() + b"\n")
        await child.stdin.drain()
        if isinstance(symbols, Subscriptions):
            sender = asyncio.create_task(send_changes(symbols, child.stdin, payload))
        async for line in child.stdout:
            try:
                tick = json.loads(line)
            except ValueError:
                continue
            if (
                isinstance(tick, dict)
                and tick.get("symbol") in payload["symbols"]
                and isinstance(tick.get("ltp"), (float, int))
            ):
                values = {
                    key: value
                    for key, value in tick.items()
                    if isinstance(value, (int, float)) and math.isfinite(value)
                }
                if "ltp" in values:
                    yield {"symbol": tick["symbol"], **values}
    finally:
        if sender:
            sender.cancel()
            await asyncio.gather(sender, return_exceptions=True)
        child.stdin.close()
        try:
            await asyncio.wait_for(child.wait(), timeout=2)
        except TimeoutError:
            if child.returncode is None:
                child.kill()
            await child.wait()
