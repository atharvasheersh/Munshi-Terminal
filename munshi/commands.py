"""Command grammar shared by the prompt, shortcuts and launch arguments."""

import re
from dataclasses import dataclass

from .paper import ACTIONS, VIEWS, instruction

FUNCTIONS = {
    "GP": "Daily candles, volume and 50 / 200 day averages",
    "DES": "Company profile and business description",
    "FA": "Annual financial statements",
    "CN": "Company headlines",
    "FIL": "Recent SEC EDGAR filings",
}

HELP = {
    **{f"NVDA {key}": value for key, value in FUNCTIONS.items()},
    "INDIA": "Indian indices and stocks • F6",
    "LOGIN": "Sign in with FYERS and reconnect • F9",
    "LATENCY": "Feed and display timing percentiles • F7",
    "PAPER": "Virtual INR account • F8",
    "BUY RELIANCE 10 MKT": "Simulate a market purchase",
    "SELL TCS 5 LMT 3500": "Simulate a limit sale",
    "SL RELIANCE 1150": "Stop on all unreserved simulated units",
    "CANCEL 1": "Cancel simulated order by ID",
    "ORDERS": "Simulated order history",
    "TRADES": "Simulated fills",
    "PNL": "Virtual profit and loss",
    "RISK": "Virtual drawdown, win rate and Sharpe",
    "RESET PAPER": "Show reset confirmation instructions",
    "RELIANCE IN GP": "NSE daily chart • use RELIANCE.BO for BSE",
    "NIFTY GP": "Nifty 50 daily chart",
    "BANKNIFTY GP": "Nifty Bank daily chart",
    "SENSEX GP": "S&P BSE Sensex daily chart",
    "VIX": "India VIX",
    "NIFTY OMON": "Options chain • nearest expiry",
    "NIFTY PCR": "Put / call ratio by open interest",
    "NIFTY OI": "Call and put open interest by strike",
    "RELIANCE DEPTH": "Bid and ask ladder",
    "PORT": "FYERS holdings • read only",
    "POS": "FYERS open positions • read only",
    "WEI": "World indices, futures, FX, Treasury and crypto",
    "ECO": "FRED release calendar for the next 14 days",
    "BT NVDA SMA 50 200": "Ten-year moving average backtest",
    "REFRESH": "Reload active view, news and world quotes",
    "HELP": "Command directory",
    "QUIT": "Close this session",
}


@dataclass(frozen=True)
class Command:
    code: str
    symbol: str
    fast: int = 50
    slow: int = 200
    action: tuple = ()
    line: str = ""

    def __str__(self) -> str:
        if self.line:
            return self.line
        if self.code == "BT":
            return f"BT {self.symbol} SMA {self.fast} {self.slow}"
        if self.code in FUNCTIONS or self.code in ("OMON", "OI", "PCR", "DEPTH"):
            if self.symbol.endswith(".NS"):
                suffix = " IN" if self.code in FUNCTIONS else ""
                return f"{self.symbol[:-3]}{suffix} {self.code}"
            return f"{self.symbol} {self.code}"
        return self.code


def ticker(value: str) -> str:
    if not re.fullmatch(r"[A-Z0-9][A-Z0-9.&\-]{0,19}", value):
        raise ValueError("Enter a ticker such as NVDA, BRK-B or RELIANCE.NS.")
    return value


def parse(line: str, active: str = "NVDA") -> Command:
    parts = line.upper().split()
    if parts and parts[0] in ACTIONS:
        if parts == ["RESET", "PAPER"]:
            return Command("PAPER", active, line="RESET PAPER")
        return Command("ORDERS", active, action=instruction(line), line=" ".join(parts))
    if len(parts) == 1 and (parts[0] in VIEWS or parts[0] in ("LATENCY", "LOGIN")):
        return Command(parts[0], active)
    match parts:
        case ["INDIA" | "PORT" | "POS" as code]:
            return Command(code, active)
        case ["VIX"]:
            return Command("VIX", "INDIAVIX")
        case [symbol, "IN", code] if code in FUNCTIONS or code in (
            "OMON",
            "PCR",
            "OI",
            "DEPTH",
        ):
            return parse(
                f"{symbol} {code}"
                if symbol in ("NIFTY", "BANKNIFTY", "SENSEX", "INDIAVIX")
                else f"{symbol}.NS {code}"
            )
        case [symbol, "OMON" | "PCR" | "OI" | "DEPTH" as code]:
            if symbol not in (
                "NIFTY",
                "BANKNIFTY",
                "SENSEX",
                "INDIAVIX",
            ) and not symbol.endswith((".NS", ".BO")):
                symbol += ".NS"
            return Command(code, ticker(symbol))
        case [code] if code in FUNCTIONS or code in (
            "WEI",
            "ECO",
            "HELP",
            "REFRESH",
            "QUIT",
            "BT",
        ):
            return Command(code, active)
        case [symbol, code] if code in FUNCTIONS:
            return Command(code, ticker(symbol))
        case ["BT", symbol, "SMA", fast, slow] if fast.isdecimal() and slow.isdecimal():
            if max(len(fast), len(slow)) <= 4 and 0 < int(fast) < int(slow) <= 1000:
                return Command("BT", ticker(symbol), int(fast), int(slow))
            raise ValueError("SMA periods must satisfy 0 < fast < slow ≤ 1000.")
        case ["BT", *_]:
            raise ValueError("Usage  BT NVDA SMA 50 200")
        case _:
            raise ValueError("Unknown command. Try NVDA GP or HELP.")
