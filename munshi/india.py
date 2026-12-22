"""Indian market views. All values are in rupees except indices and percentages."""

from math import isfinite

from rich.text import Text

from .instruments import INDICES, WATCH, broker
from .plots import AMBER, DIM, DOWN, LIGHT, UP, signed
from .views import lines, link

TITLES = {
    "INDIA": "INDIA  /  CASH MARKET",
    "OMON": "OPTIONS MONITOR",
    "PCR": "PUT / CALL RATIO",
    "OI": "OPEN INTEREST",
    "DEPTH": "MARKET DEPTH",
    "PORT": "HOLDINGS",
    "POS": "OPEN POSITIONS",
    "VIX": "INDIA VIX",
}


def number(x):
    try:
        value = float(x)
    except (TypeError, ValueError):
        return None
    return value if isfinite(value) else None


def num(x, decimals=2):
    value = number(x)
    return "—" if value is None else f"{value:,.{decimals}f}"


def dashboard(data, width):
    rows = []
    fields = [
        ("open_price", "OPEN"),
        ("high_price", "HIGH"),
        ("low_price", "LOW"),
        ("vol_traded_today", "VOLUME"),
    ]
    fields = fields[: max(0, (width - 39) // 15)]
    for i, name in enumerate(WATCH):
        if i in (0, len(INDICES)):
            if i:
                rows.append(Text())
            header = "INDICES" if not i else "NSE EQUITIES"
            rows.append(
                Text(
                    f"{header:<15}{'LAST':>13}{'CHG %':>11}"
                    + "".join(f"{title:>15}" for _, title in fields),
                    "bold " + AMBER,
                )
            )
        tick = data.get(broker(name), {})
        move = number(tick.get("chp"))
        row = link(Text(f"{name.removesuffix('.NS'):<15}", LIGHT), f"watch({i})")
        row.append(f"{num(tick.get('ltp')):>13}", AMBER)
        row.append(
            f"{float(move):>+10.2f}%" if move is not None else "          —",
            signed(float(move)) if move is not None else DIM,
        )
        for key, _ in fields:
            row.append(
                f"{num(tick.get(key), 0 if key == 'vol_traded_today' else 2):>15}",
                LIGHT,
            )
        rows.append(row)
    rows.append(
        Text(
            "\nSelect an instrument for GP    /    NIFTY OMON    /    RELIANCE DEPTH",
            DIM,
        )
    )
    return lines(rows)


def options(data, code):
    strikes = {}
    for contract in data.get("optionsChain", []):
        side = contract.get("option_type")
        if side in ("CE", "PE"):
            strikes.setdefault(float(contract["strike_price"]), {})[side] = contract
    if not strikes:
        return Text("No contracts for this underlying or expiry.", DIM)
    expiry = (data.get("expiryData") or [{}])[0].get("date", "Nearest expiry")
    sums = [
        sum(float(pair.get(side, {}).get("oi") or 0) for pair in strikes.values())
        for side in ("CE", "PE")
    ]
    calls, puts = sums
    ratio = num(puts / calls) if calls else "—"
    rows = [
        Text(
            f"{expiry}    /    {len(strikes)} returned strikes    /    OI PCR  {ratio}",
            AMBER,
        ),
        Text(
            f"Calls  {num(calls, 0)}    Puts  {num(puts, 0)}    •    Returned strikes only\n",
            DIM,
        ),
    ]
    if code == "PCR":
        rows.append(Text("Put OI divided by call OI for the displayed chain.\n", LIGHT))
        rows.append(
            Text(f"{'STRIKE':>12}{'CALL OI':>16}{'PUT OI':>16}{'PCR':>12}", AMBER)
        )
    elif code == "OI":
        rows.append(
            Text(
                f"{'STRIKE':>12}{'CALL OI':>16}{'PUT OI':>16}{'Δ CALL':>14}{'Δ PUT':>14}",
                AMBER,
            )
        )
    else:
        rows.append(
            Text(
                f"{'CALL OI':>14}{'CALL LTP':>13}{'STRIKE':>13}{'PUT LTP':>13}{'PUT OI':>14}",
                AMBER,
            )
        )
    for strike, pair in sorted(strikes.items()):
        call, put = pair.get("CE", {}), pair.get("PE", {})
        c, p = call.get("oi"), put.get("oi")
        if code == "OMON":
            row = Text(f"{num(c, 0):>14}{num(call.get('ltp')):>13}", UP)
            row.append(f"{num(strike):>13}", LIGHT)
            row.append(f"{num(put.get('ltp')):>13}{num(p, 0):>14}", DOWN)
        else:
            row = Text(f"{num(strike):>12}", LIGHT)
            row.append(f"{num(c, 0):>16}", UP)
            row.append(f"{num(p, 0):>16}", DOWN)
            if code == "PCR":
                value = (
                    num(float(p) / float(c))
                    if c and float(c) and p is not None
                    else "—"
                )
                row.append(f"{value:>12}", AMBER)
            else:
                row.append(
                    f"{num(call.get('oich'), 0):>14}{num(put.get('oich'), 0):>14}",
                    AMBER,
                )
        rows.append(row)
    return lines(rows)


def snapshot(data, code):
    if code in ("OMON", "PCR", "OI"):
        return options(data, code)
    if code == "DEPTH":
        bids, asks = data.get("bids", []), data.get("ask", data.get("asks", []))
        rows = [Text(f"{'BID QTY':>14}{'BID':>14}{'ASK':>14}{'ASK QTY':>14}", AMBER)]
        for i in range(max(len(bids), len(asks))):
            bid = bids[i] if i < len(bids) else {}
            ask = asks[i] if i < len(asks) else {}
            row = Text(
                f"{num(bid.get('volume'), 0):>14}{num(bid.get('price')):>14}", UP
            )
            row.append(
                f"{num(ask.get('price')):>14}{num(ask.get('volume'), 0):>14}", DOWN
            )
            rows.append(row)
        if len(rows) == 1:
            rows.append(Text("No orders in this book.", DIM))
        return lines(rows)
    if not data:
        return Text("No holdings." if code == "PORT" else "No open positions.", DIM)
    rows = [Text(f"{'SYMBOL':<24}{'QTY':>9}{'AVG':>12}{'LAST':>12}{'P&L':>14}", AMBER)]
    for item in data:
        qty, avg, pnl = (
            ("quantity", "costPrice", "pl")
            if code == "PORT"
            else ("netQty", "netAvg", "pl")
        )
        row = Text(
            f"{item['symbol']:<24}{num(item.get(qty), 0):>9}{num(item.get(avg)):>12}{num(item.get('ltp')):>12}",
            LIGHT,
        )
        row.append(f"{num(item.get(pnl)):>14}", signed(float(item.get(pnl) or 0)))
        rows.append(row)
    return lines(rows)
