"""Pure Rich renderers for quotes, research and backtest panels."""

from math import isfinite

from rich.style import Style
from rich.text import Text

from .clock import ET
from .commands import HELP
from .plots import AMBER, DIM, LIGHT, SLOW, amount, comparison, signed

BRIGHT = "bold " + LIGHT


def lines(rows):
    return Text("\n").join(rows)


def fit(row, width):
    row.truncate(max(1, width), overflow="ellipsis")
    return row


def link(row, action, start=0):
    row.stylize(Style(meta={"@click": f"app.{action}"}), start)
    return row


def world(quotes, width, *, expanded=False, padded=False):
    if not quotes:
        return Text("Requesting market data…", style=DIM)
    rows = []
    current = None
    stamp = expanded and width >= 56
    name_width = min(21, max(10, width - 20 - (23 if stamp else 0)))
    for q in quotes:
        if q.group != current:
            if current and padded:
                rows.append(Text())
            current = q.group
            label = f"{current:<{name_width}}{'LAST':>11}{'24H %' if current == 'CRYPTO' else 'CHG':>9}"
            if stamp:
                label += "   AS OF"
            rows.append(Text(label, style="bold " + AMBER))
        row = Text(f"{q.name:<{name_width}}", LIGHT)
        if q.last is None:
            row.append(f"{q.error or 'Unavailable':>20}", DIM)
        else:
            if q.group == "RATES":
                value = f"{q.last:.2f}%"
            elif q.group == "FX":
                value = f"{q.last:.3f}" if q.name.endswith("JPY") else f"{q.last:.4f}"
            else:
                value = f"{q.last:,.2f}"
            row.append(f"{value:>11}", AMBER)
            if q.change is None:
                row.append("        —", DIM)
            else:
                change = (
                    f"{q.change:+.0f}bp" if q.group == "RATES" else f"{q.change:+.2f}%"
                )
                row.append(f"{change:>9}", signed(q.change))
            if stamp:
                row.append(f"   {q.asof}", DIM)
        rows.append(fit(row, width))
    if expanded:
        rows.extend(
            [
                Text(),
                Text("Yahoo Finance  /  FRED DGS10  /  Binance spot", DIM),
                Text("Daily change from prior session. Crypto uses rolling 24h.", DIM),
            ]
        )
    return lines(rows)


def performance(bars, width, height):
    if bars is None:
        return Text("Waiting for prices…", DIM)
    close = bars.close
    rows = []
    for name, sessions in [
        ("1W", 5),
        ("1M", 21),
        ("3M", 63),
        ("6M", 126),
        ("1Y", 252),
        ("3Y", 756),
        ("5Y", 1260),
    ]:
        if len(close) <= sessions:
            break
        values = close.iloc[-sessions - 1 :]
        move = values.iloc[-1] / values.iloc[0] - 1
        sampled = values.iloc[[round(i * sessions / 15) for i in range(16)]]
        scaled = (sampled - sampled.min()) / max(1e-10, sampled.max() - sampled.min())
        spark = "".join("▁▂▃▄▅▆▇█"[round(x * 7)] for x in scaled)
        row = Text(f"{name}  ", AMBER)
        row.append(spark, signed(move))
        row.append(f"{move:>+{max(9, width - 20)}.2%}", signed(move))
        rows.append(row)
    if height >= 10 and len(close) >= 252:
        low, high = bars.low.tail(252).min(), bars.high.tail(252).max()
        position = (close.iloc[-1] - low) / max(1e-10, high - low)
        slot = max(0, min(width - 1, round(position * (width - 1))))
        rows.append(Text())
        rows.append(Text(f"{low:,.2f}    52W RANGE    {high:,.2f}".center(width), DIM))
        rows.append(Text("─" * slot + "◆" + "─" * (width - slot - 1), AMBER))
    return lines(rows) if rows else Text("Limited history", DIM)


def news(items, width, expanded=False):
    rows = []
    for i, item in enumerate(items):
        when = item["date"].astimezone(ET)
        source = item.get("source") or "Yahoo"
        if expanded:
            row = Text(f"{when:%d %b %Y  %H:%M} ET   ", DIM)
            row.append(source, AMBER)
            start = len(row)
            row.append("\n" + item["title"] + "  ↗\n", LIGHT)
        else:
            row = Text(f"{when:%H:%M}  ", DIM)
            if width >= 84:
                row.append(f"{source[:15]:<16} ", AMBER)
            start = len(row)
            row.append(item["title"], LIGHT)
            fit(row, width)
        rows.append(link(row, f"article({i})", start))
    return lines(rows) if rows else Text("No headlines available.", DIM)


def directory():
    rows = [
        Text("COMMANDS", BRIGHT),
        Text("Replace NVDA with a ticker or omit it to keep the active symbol.\n", DIM),
    ]
    for key, label in HELP.items():
        row = Text(f"{key:<22}", AMBER)
        row.append(label, LIGHT)
        rows.append(row)
    rows.append(Text("\nBT alone runs 50 / 200 on the active ticker.\n", DIM))
    rows.append(
        Text(
            "FYERS • Register http://127.0.0.1:8765/callback and set FYERS_APP_ID and FYERS_SECRET_KEY in .env.\nUse LOGIN to start the official sign-in page. Keep credentials out of this prompt.\n",
            DIM,
        )
    )
    rows.append(
        Text(
            "F1 Help    F2 World    F3 Calendar    F4 Backtest    F5 Refresh    F6 India\n"
            "F7 Latency    F8 Paper    Esc Prompt    ↑ ↓ History    PgUp PgDn Scroll    Ctrl+Q Quit",
            AMBER,
        )
    )
    rows.append(Text("\nClick a headline, filing or release for its source.", DIM))
    return lines(rows)


def description(data):
    rows = [Text(data.get("name") or data["symbol"], BRIGHT), Text()]
    for key, value in [
        ("Exchange", data.get("stock_exchange")),
        ("Sector", data.get("sector")),
        ("Industry", data.get("industry_category")),
        ("Country", data.get("hq_country")),
        (
            "Market cap",
            f"{amount(data.get('market_cap'))} {data.get('currency') or ''}",
        ),
        ("Employees", f"{data['employees']:,}" if data.get("employees") else None),
        ("Website", data.get("company_url")),
    ]:
        row = Text(f"{key:<18}", DIM)
        row.append(str(value or "—"), LIGHT)
        rows.append(row)
    rows.append(
        Text(
            "\n"
            + (
                data.get("long_description")
                or data.get("short_description")
                or "Description unavailable."
            ),
            AMBER,
        )
    )
    return lines(rows)


STATEMENTS = {
    "INCOME": {
        "Revenue": "total_revenue",
        "Gross profit": "gross_profit",
        "Operating income": "operating_income",
        "Net income": "net_income",
        "Diluted EPS": "diluted_earnings_per_share",
    },
    "BALANCE SHEET": {
        "Cash & equivalents": "cash_and_cash_equivalents",
        "Total assets": "total_assets",
        "Total debt": "total_debt",
        "Common equity": "total_common_equity",
    },
    "CASH FLOW": {
        "Operating cash flow": "operating_cash_flow",
        "Capital expenditure": "capital_expenditure",
        "Free cash flow": "free_cash_flow",
        "Cash dividends": "cash_dividends_paid",
    },
}


def financials(periods, width):
    shown = list(periods)[: max(1, (width - 21) // 12)]
    rows = [
        Text("Fiscal year ending   " + "".join(f"{d!s:>12}" for d in shown), BRIGHT)
    ]
    for label, fields in STATEMENTS.items():
        rows.append(Text("\n" + label, "bold " + AMBER))
        for name, key in fields.items():
            row = Text(f"{name:<21}", LIGHT)
            for end in shown:
                row.append(f"{amount(periods[end].get(key)):>12}", AMBER)
            rows.append(row)
    rows.append(Text("\nReporting currency  •  EPS per share  •  — unavailable", DIM))
    return lines(rows)


def events(items, filings=False):
    rows = []
    for i, item in enumerate(items):
        row = Text(f"{item.date:%a  %d %b %Y}   ", DIM)
        if filings:
            row.append(f"{item.form:<12}", AMBER)
        start = len(row)
        row.append((item.title if filings else item.name) + "  ↗", LIGHT)
        rows.append(link(row, f"source({i})", start))
    return lines(rows) if rows else Text("No entries returned.", DIM)


def backtest(result, width, height):
    rows = [
        Text("Next open   /   0.10% fee + 0.10% slippage per fill   /   Start 100", DIM)
    ]
    chart_height = max(6, (height - 12) // 2)
    for title, period in (
        ("OUT OF SAMPLE  30%", result.test),
        ("IN SAMPLE  70%", result.train),
    ):
        dates = period.strategy.equity.index
        rows.append(
            Text(
                f"\n{title}    {dates[0]:%d %b %Y} — {dates[-1]:%d %b %Y}    {len(dates)} sessions",
                BRIGHT,
            )
        )
        rows.append(
            Text(
                f"{'PORTFOLIO':<15}{'CAGR':>10}{'MAX DD':>11}{'SHARPE':>9}{'FILLS':>7}{'END':>12}",
                DIM,
            )
        )
        for label, run, color in (
            ("━ SMA", period.strategy, AMBER),
            ("━ Buy & hold", period.benchmark, SLOW),
        ):
            ratio = f"{run.sharpe:.2f}" if isfinite(run.sharpe) else "—"
            rows.append(
                Text(
                    f"{label:<15}{run.cagr:>10.2%}{run.max_drawdown:>11.2%}{ratio:>9}{run.orders:>7}{run.equity.iloc[-1]:>12,.2f}",
                    color,
                )
            )
        rows.append(comparison(period, width, chart_height))
    return lines(rows)
