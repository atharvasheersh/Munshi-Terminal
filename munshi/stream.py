"""Keep the SDK's exact dependency pins out of the terminal process."""

import asyncio
import json
import math
import os
import subprocess
from pathlib import Path

from .fyers_login import credentials
from .instruments import broker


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
    try:
        child.stdin.write(json.dumps(payload).encode() + b"\n")
        await child.stdin.drain()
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
        child.stdin.close()
        try:
            await asyncio.wait_for(child.wait(), timeout=2)
        except TimeoutError:
            if child.returncode is None:
                child.kill()
            await child.wait()
