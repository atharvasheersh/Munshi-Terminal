"""Terminal charts with half-cell candles and four-dot resolution for curves."""

from math import isfinite

import numpy as np
from rich.text import Text

AMBER = "#FFB000"
DIM = "#C18738"
LIGHT = "#FFE2A3"
UP = "#51E0AE"
DOWN = "#FF7264"
SLOW = "#79BBFF"
GRID = "#50360F"
DOTS = ((1, 2, 4, 64), (8, 16, 32, 128))


def signed(value):
    return UP if value >= 0 else DOWN


def amount(value: float) -> str:
    if value is None or not isfinite(value):
        return "—"
    for divisor, suffix in ((1e12, "T"), (1e9, "B"), (1e6, "M"), (1e3, "K")):
        if abs(value) >= divisor:
            return f"{value / divisor:.2f}{suffix}"
    return f"{value:,.2f}"


def price(value):
    return f"{value:,.2f}" if isfinite(value) else "—"


class Plot:
    """Rasterize each line separately so dots are never recolored across series."""

    def __init__(self, width, height, low, high):
        self.width, self.height = width, height
        pad = max((high - low) * 0.05, abs(high) * 0.001, 0.01)
        self.top, self.bottom = high + pad, low - pad
        self.cells = [[(0, "") for _ in range(width)] for _ in range(height)]

    def y(self, value):
        fraction = (self.top - value) / (self.top - self.bottom)
        return max(0, min(self.height * 4 - 1, round(fraction * (self.height * 4 - 1))))

    def dot(self, x, y, color):
        row, col = y // 4, x // 2
        mask, prev = self.cells[row][col]
        self.cells[row][col] = (
            (mask if prev == color else 0) | DOTS[x % 2][y % 4],
            color,
        )

    def line(self, values, color):
        prev = None
        for index, value in enumerate(values):
            if not isfinite(value):
                prev = None
                continue
            x = round(index * (2 * self.width - 1) / max(len(values) - 1, 1))
            y = self.y(value)
            x0, y0 = prev or (x, y)
            steps = max(x - x0, abs(y - y0), 1)
            for i in range(1, steps + 1):
                self.dot(
                    round(x0 + (x - x0) * i / steps),
                    round(y0 + (y - y0) * i / steps),
                    color,
                )
            prev = x, y

    def candles(self, bars):
        # The upper and lower halves of each cell may be empty, wick or body.
        # Mixed box-drawing strokes preserve wicks at each end of the body.
        glyphs = ((" ", "╷", "╻"), ("╵", "│", "╽"), ("╹", "╿", "┃"))
        for x, bar in enumerate(bars.itertuples()):
            color = signed(bar.close - bar.open)
            top, bottom = self.y(bar.high) // 2, self.y(bar.low) // 2
            start, end = sorted((self.y(bar.open) // 2, self.y(bar.close) // 2))
            halves = [0] * (self.height * 2)
            for y in range(top, bottom + 1):
                halves[y] = 2 if start <= y <= end else 1
            for row in range(top // 2, bottom // 2 + 1):
                glyph = glyphs[halves[row * 2]][halves[row * 2 + 1]]
                self.cells[row][x] = (glyph, color)

    def rows(self, last=None):
        rows = []
        marker = self.y(last) // 4 if last is not None else -10
        step = max(2, self.height // 5)
        for i, row in enumerate(self.cells):
            grid = i % step == 0 and abs(i - marker) > 1
            text = Text()
            for x, (mask, color) in enumerate(row):
                if isinstance(mask, str):
                    text.append(mask, color)
                elif mask:
                    text.append(chr(0x2800 + mask), color)
                else:
                    text.append("┄" if grid else " ", GRID)
            if i == marker:
                text.append(f" {last:>9,.2f} ", "bold black on " + AMBER)
            elif grid:
                value = self.top - (self.top - self.bottom) * (i * 4 + 1.5) / (
                    self.height * 4 - 1
                )
                text.append(f" {value:>9,.2f}", DIM)
            rows.append(text)
        return rows


def dates(index, width):
    text = Text(style=DIM)
    count = max(2, width // 16)
    for i in range(count):
        x = round(i * (width - 6) / (count - 1))
        date = index[round(i * (len(index) - 1) / (count - 1))]
        text.append(
            " " * max(0, x - len(text))
            + date.strftime("%d %b" if len(index) < 240 else "%b %y")
        )
    return text


def chart(bars, width, height, *, adjusted=True):
    """Render one daily observation per column with full-history indicators."""
    if width < 30 or height < 8:
        return Text("Enlarge chart to see prices.")
    visible = bars.tail(width - 12)
    n = len(visible)
    fast = bars.close.rolling(50).mean().tail(n).to_numpy()
    slow = bars.close.rolling(200).mean().tail(n).to_numpy()
    low = np.nanmin([visible.low, fast, slow])
    high = np.nanmax([visible.high, fast, slow])
    volume_rows = 2 if height >= 15 else 1
    plot = Plot(n, height - 3 - volume_rows, low, high)
    plot.line(fast, AMBER)
    plot.line(slow, SLOW)
    plot.candles(visible)
    last = bars.iloc[-1]
    delta = last.close - bars.close.iloc[-2]
    header = Text(f"{price(last.close)}  ", style="bold " + LIGHT)
    header.append(f"{delta:+,.2f}  {delta / bars.close.iloc[-2]:+.2%}", signed(delta))
    header.append(
        f"    O {price(last.open)}   H {price(last.high)}   L {price(last.low)}", AMBER
    )
    header.append(f"   VOL {amount(last.volume)}", LIGHT)
    header.truncate(width)
    legend = Text(f"━ SMA 50  {price(fast[-1])}   ", AMBER)
    legend.append(f"━ SMA 200  {price(slow[-1])}", SLOW)
    legend.append(
        f"    {n} SESSIONS    " + ("ADJ OHLC" if adjusted else "FYERS OHLC"), DIM
    )
    legend.truncate(width)
    lines = [header, legend, *plot.rows(last.close)]
    volume = visible.volume.fillna(0).to_numpy()
    heights = np.rint(volume / max(volume.max(), 1) * 8 * volume_rows).astype(int)
    for i in reversed(range(volume_rows)):
        row = Text()
        for level, change in zip(heights, visible.close - visible.open):
            row.append(
                " ▁▂▃▄▅▆▇█"[min(8, max(0, level - 8 * i))],
                "#348B72" if change >= 0 else "#BA5346",
            )
        if i == 0:
            row.append("    VOLUME", DIM)
        lines.append(row)
    lines.append(dates(visible.index, n))
    return Text("\n").join(lines)


def comparison(period, width, height):
    left, right = period.strategy.equity, period.benchmark.equity
    plot = Plot(
        max(12, width - 12),
        max(2, height - 1),
        min(left.min(), right.min()),
        max(left.max(), right.max()),
    )
    plot.line(right.to_numpy(), SLOW)
    plot.line(left.to_numpy(), AMBER)
    return Text("\n").join([*plot.rows(), dates(left.index, plot.width)])
