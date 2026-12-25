"""Local-only, fully funded simulation. No broker client or order API."""

import math
import re
import sqlite3
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal

from .clock import IST, is_open

VIEWS = {"PAPER", "ORDERS", "TRADES", "PNL", "RISK"}
ACTIONS = {"BUY", "SELL", "SL", "CANCEL", "RESET"}
CAPITAL = 100_000_000  # paise


def money(value):
    if not re.fullmatch(r"[0-9]{1,9}(?:\.[0-9]{1,2})?", str(value)):
        raise ValueError("Use a positive INR amount with at most two decimals.")
    amount = int(Decimal(str(value)) * 100)
    if amount <= 0:
        raise ValueError("Amount must be positive.")
    return amount


def rounded(n):
    return int(n.quantize(Decimal(1), rounding=ROUND_HALF_UP))


def costs(value, side):
    # Illustrative simulator settings, not a statutory calculator.
    brokerage = min(2000, rounded(Decimal(value) * Decimal("0.0003")))
    stt = rounded(Decimal(value) * Decimal("0.001")) if side == "SELL" else 0
    gst = rounded(Decimal(brokerage) * Decimal("0.18"))
    return brokerage + stt + gst


def instrument(name):
    if re.fullmatch(r"NSE:[A-Z0-9&.-]+[0-9][A-Z0-9.]*(FUT|CE|PE)", name):
        return name
    name = name.removesuffix(".NS")
    if not re.fullmatch(r"[A-Z0-9&-]{1,20}", name) or name in {
        "NIFTY",
        "BANKNIFTY",
        "SENSEX",
        "INDIAVIX",
    }:
        raise ValueError("Use an NSE equity or an exact NSE: derivative code.")
    return f"NSE:{name}-EQ"


def instruction(line):
    match line.upper().split():
        case ["BUY" | "SELL" as side, name, qty, "MKT"]:
            return side, instrument(name), quantity(qty), "MKT", 0
        case ["BUY" | "SELL" as side, name, qty, "LMT", price]:
            return side, instrument(name), quantity(qty), "LMT", money(price)
        case ["SL", name, price]:
            return "SELL", instrument(name), 0, "SL", money(price)
        case ["CANCEL", key]:
            return ("CANCEL", quantity(key))
        case ["RESET", "PAPER", "CONFIRM"]:
            return ("RESET", CAPITAL)
        case ["RESET", "PAPER", amount, "CONFIRM"]:
            return ("RESET", money(amount))
        case _:
            raise ValueError(
                "Try BUY RELIANCE 10 MKT, SELL TCS 2 LMT 3500, SL TCS 3200 or CANCEL 1."
            )


def quantity(value):
    if not re.fullmatch(r"[0-9]{1,8}", value) or int(value) < 1:
        raise ValueError("Use a positive whole quantity or order ID.")
    return int(value)


SCHEMA = """
CREATE TABLE IF NOT EXISTS account(seed INTEGER,cash INTEGER);
CREATE TABLE IF NOT EXISTS holdings(symbol TEXT PRIMARY KEY,qty INTEGER,basis INTEGER,mark INTEGER);
CREATE TABLE IF NOT EXISTS orders(id INTEGER PRIMARY KEY,side TEXT,symbol TEXT,qty INTEGER,kind TEXT,
 target INTEGER,status TEXT,created REAL,updated REAL,price INTEGER DEFAULT 0,fee INTEGER DEFAULT 0,pnl INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS daily(day TEXT PRIMARY KEY,equity INTEGER);
"""


class Book:
    def __init__(self, path):
        db = self.db = sqlite3.connect(path, timeout=0.2)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA locking_mode=EXCLUSIVE")
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("PRAGMA synchronous=FULL")
            db.executescript(SCHEMA)
            with db:
                db.execute("BEGIN EXCLUSIVE")
                if not db.execute("SELECT 1 FROM account").fetchone():
                    db.execute("INSERT INTO account VALUES (?,?)", (CAPITAL, CAPITAL))
        except sqlite3.Error:
            db.close()
            raise
        self.marks = {}
        self.stamps = {}
        self.reload()

    def reload(self):
        self.holdings = {
            r["symbol"]: r for r in self.db.execute("SELECT * FROM holdings")
        }
        self.pending = list(
            self.db.execute(
                "SELECT * FROM orders WHERE status IN ('OPEN','TRIGGERED') ORDER BY id"
            )
        )
        self.symbols = set(self.holdings) | {r["symbol"] for r in self.pending}
        self.seed, self.cash = self.db.execute("SELECT * FROM account").fetchone()

    def command(self, args, now):
        db = self.db
        with db:
            if args[0] == "RESET":
                for table in ("orders", "holdings", "daily"):
                    db.execute("DELETE FROM " + table)
                db.execute("UPDATE account SET seed=?,cash=?", (args[1], args[1]))
                self.marks.clear()
                self.stamps.clear()
                message = "Virtual account reset"
            elif args[0] == "CANCEL":
                if not db.execute(
                    "UPDATE orders SET status='CANCELLED',updated=? WHERE id=? AND status IN ('OPEN','TRIGGERED')",
                    (now, args[1]),
                ).rowcount:
                    raise ValueError("No pending order with that ID.")
                message = f"Cancelled #{args[1]}"
            else:
                side, symbol, qty, kind, target = args
                if len(self.symbols | {symbol}) > 80:
                    raise ValueError("Paper limit reached (80 instruments).")
                if side == "SELL":
                    held = self.holdings.get(symbol)
                    reserved = sum(
                        r["qty"]
                        for r in self.pending
                        if r["symbol"] == symbol and r["side"] == "SELL"
                    )
                    available = (held["qty"] if held else 0) - reserved
                    qty = qty or available
                    if qty < 1 or qty > available:
                        raise ValueError("Insufficient unreserved paper holdings.")
                key = db.execute(
                    "INSERT INTO orders(side,symbol,qty,kind,target,status,created,updated) VALUES (?,?,?,?,?,'OPEN',?,?)",
                    (side, symbol, qty, kind, target, now, now),
                ).lastrowid
                message = f"#{key} queued for next fresh NSE quote"
        self.reload()
        return message

    def tick(self, tick, now):
        symbol = tick["symbol"]
        stamp = tick.get("exch_feed_time", 0)
        if (
            symbol not in self.symbols
            or not 0 <= now - stamp <= 3
            or stamp < self.stamps.get(symbol, 0)
            or not is_open(datetime.fromtimestamp(now, IST), "NSE")
            or not is_open(datetime.fromtimestamp(stamp, IST), "NSE")
        ):
            return 0
        self.stamps[symbol] = stamp
        try:
            last = money(tick.get("ltp"))
        except ValueError:
            return 0
        self.marks[symbol] = last
        count = 0
        available = {
            "BUY": tick.get("ask_size") or 0,
            "SELL": tick.get("bid_size") or 0,
        }
        for row in self.pending:
            if (
                row["symbol"] != symbol
                or stamp < int(row["created"])
                or tick.get("arrival", now) < row["created"]
            ):
                continue
            side, qty = row["side"], row["qty"]
            if row["kind"] == "SL" and row["status"] == "OPEN":
                if last > row["target"]:
                    continue
                with self.db:
                    self.db.execute(
                        "UPDATE orders SET status='TRIGGERED',updated=? WHERE id=?",
                        (now, row["id"]),
                    )
                self.reload()
            buying = side == "BUY"
            try:
                bid, ask = money(tick.get("bid_price")), money(tick.get("ask_price"))
            except ValueError:
                continue
            if bid > ask or available[side] < qty:
                continue
            # One basis point adverse slippage, rounded up to a paise.
            price = (ask * 10001 + 9999) // 10000 if buying else bid * 9999 // 10000
            if price <= 0 or (
                row["kind"] == "LMT"
                and (price > row["target"] if buying else price < row["target"])
            ):
                continue
            if self.fill(row, price, last, now):
                available[side] -= qty
                count += 1
        return count

    def fill(self, row, price, last, now):
        symbol, qty, side = row["symbol"], row["qty"], row["side"]
        value = price * qty
        fee = costs(value, side)
        old = self.holdings.get(symbol)
        units, basis = (old["qty"], old["basis"]) if old else (0, 0)
        pnl = 0
        if side == "BUY":
            cash = self.cash - value - fee
            units += qty
            basis += value + fee
        else:
            if qty > units:
                raise ValueError("Insufficient holdings")
            cash = self.cash + value - fee
            released = rounded(Decimal(basis) * qty / units)
            basis -= released
            units -= qty
            pnl = value - fee - released
        with self.db as db:
            if cash < 0 or cash > 9_000_000_000_000_000:
                db.execute(
                    "UPDATE orders SET status='REJECTED',updated=? WHERE id=?",
                    (now, row["id"]),
                )
                ok = False
            else:
                db.execute("UPDATE account SET cash=?", (cash,))
                if units:
                    db.execute(
                        "INSERT OR REPLACE INTO holdings VALUES(?,?,?,?)",
                        (symbol, units, basis, last),
                    )
                else:
                    db.execute("DELETE FROM holdings WHERE symbol=?", (symbol,))
                db.execute(
                    "UPDATE orders SET status='FILLED',updated=?,price=?,fee=?,pnl=? WHERE id=?",
                    (now, price, fee, pnl, row["id"]),
                )
                ok = True
        self.reload()
        return ok

    def snapshot(self):
        positions = []
        equity = self.cash
        unreal = 0
        for sym, r in self.holdings.items():
            mark = self.marks.get(sym, r["mark"])
            value = r["qty"] * mark
            equity += value
            unreal += value - r["basis"]
            positions.append(
                (
                    sym,
                    r["qty"],
                    r["basis"] / r["qty"],
                    mark,
                    value - r["basis"],
                    self.stamps.get(sym, 0),
                )
            )
        orders = [
            dict(r)
            for r in self.db.execute(
                "SELECT * FROM orders WHERE status IN ('OPEN','TRIGGERED') OR id IN (SELECT id FROM orders ORDER BY id DESC LIMIT 200) ORDER BY id DESC"
            )
        ]
        trades = [
            dict(r)
            for r in self.db.execute(
                "SELECT * FROM orders WHERE status='FILLED' ORDER BY updated DESC,id DESC LIMIT 200"
            )
        ]
        wins, sells, fees = self.db.execute(
            "SELECT SUM(pnl>0),SUM(side='SELL'),SUM(fee) FROM orders WHERE status='FILLED'"
        ).fetchone()
        return {
            "cash": self.cash,
            "seed": self.seed,
            "equity": equity,
            "unreal": unreal,
            "positions": positions,
            "orders": orders,
            "trades": trades,
            "wins": wins or 0,
            "sells": sells or 0,
            "fees": fees or 0,
            "pending": len(self.pending),
            "symbols": self.symbols,
            "daily": list(self.db.execute("SELECT * FROM daily ORDER BY day")),
        }

    def checkpoint(self):
        if not self.stamps:
            return
        day = datetime.fromtimestamp(max(self.stamps.values()), IST).date().isoformat()
        equity = self.cash + sum(
            r["qty"] * self.marks.get(sym, r["mark"])
            for sym, r in self.holdings.items()
        )
        with self.db as db:
            db.execute("INSERT OR REPLACE INTO daily VALUES (?,?)", (day, equity))
            db.executemany(
                "UPDATE holdings SET mark=? WHERE symbol=?",
                [(p, s) for s, p in self.marks.items()],
            )


def risk(seed, daily):
    peak = previous = seed
    drawdown = 0
    returns = []
    for _, equity in daily:
        peak = max(peak, equity)
        drawdown = min(drawdown, equity / peak - 1)
        if previous:
            returns.append(equity / previous - 1)
        previous = equity
    import statistics

    sd = statistics.stdev(returns) if len(returns) > 1 else 0
    return drawdown, statistics.mean(returns) * math.sqrt(252) / sd if sd else None
