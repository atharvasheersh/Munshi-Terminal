import time
from datetime import datetime

from rich.text import Text

from .clock import IST
from .paper import risk
from .plots import AMBER, DIM, LIGHT, signed


def rupees(paise):
    return f"{paise / 100:,.2f}"


def view(code, sim, status):
    data = sim.state
    out = Text("SIMULATION ONLY    /    INR    /    " + status + "\n", AMBER)
    out.append(sim.message + "\n\n", LIGHT)
    if not data:
        return out
    total = data["equity"] - data["seed"]
    out.append(
        f"Equity  {rupees(data['equity'])}    Cash  {rupees(data['cash'])}    Open orders  {data['pending']}\n",
        AMBER,
    )
    out.append(
        f"P&L  {rupees(total)}    Realized  {rupees(total - data['unreal'])}    Open  {rupees(data['unreal'])}    Fees  {rupees(data['fees'])}\n\n",
        signed(total),
    )
    if code == "RISK":
        dd, sharpe = risk(data["seed"], data["daily"])
        win = f"{100 * data['wins'] / data['sells']:.1f}%" if data["sells"] else "—"
        ratio = f"{sharpe:.2f}" if sharpe is not None else "—"
        out.append(
            f"Win rate per exit  {win}    Sales  {data['sells']}\nMaximum drawdown  {dd:.2%}    Sharpe  {ratio}\n",
            LIGHT,
        )
        out.append(
            f"{len(data['daily'])} observed session marks • last available equity per day\n252 sessions per year, zero risk-free rate. Missing sessions omitted.",
            DIM,
        )
    elif code in ("TRADES", "ORDERS"):
        out.append(
            "    ID  DATE / IST       SIDE  SYMBOL                 QTY  TYPE      LIMIT/SL       FILL  STATUS / FEE / P&L\n",
            AMBER,
        )
        for r in data[code.lower()]:
            stamp = datetime.fromtimestamp(r["updated"], IST)
            detail = (
                r["status"]
                if code == "ORDERS"
                else f"{rupees(r['fee'])} / {rupees(r['pnl'])}"
            )
            price = rupees(r["price"]) if r["price"] else "—"
            target = rupees(r["target"]) if r["target"] else "—"
            out.append(
                f"{r['id']:6}  {stamp:%d %b %H:%M:%S}  {r['side']:<5} {r['symbol']:<20} {r['qty']:5}  {r['kind']:<5}{target:>12}{price:>11}  {detail}\n",
                LIGHT,
            )
        out.append(
            "\nLatest 200 entries plus pending orders in ORDERS. CANCEL 1 cancels pending order #1.",
            DIM,
        )
    else:
        out.append(
            f"{'SYMBOL':<24}{'QTY':>7}{'AVG COST':>14}{'MARK':>14}{'OPEN P&L':>15}   AGE\n",
            AMBER,
        )
        for sym, qty, cost, mark, pnl, stamp in data["positions"]:
            age = f"{int(time.time() - stamp)}s" if stamp else "saved"
            out.append(
                f"{sym:<24}{qty:7}{rupees(cost):>14}{rupees(mark):>14}{rupees(pnl):>15}   {age}\n",
                signed(pnl),
            )
        if not data["positions"]:
            out.append("No virtual positions.\n", DIM)
        out.append(
            "\nBUY RELIANCE 10 MKT    SELL TCS 5 LMT 3500    SL RELIANCE 1150\nORDERS    TRADES    PNL    RISK    CANCEL 1    RESET PAPER\n",
            LIGHT,
        )
        out.append(
            "Long only • full cash • orders wait for fresh NSE bid/ask during session.\nPending orders persist. Reopen PAPER after restart to resume matching.",
            DIM,
        )
    return out
