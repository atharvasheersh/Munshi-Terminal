"""Chronological SMA research on consistently adjusted daily open/close prices."""

from dataclasses import dataclass
from math import nan, sqrt

import numpy as np
import pandas as pd

INITIAL_CASH = 100.0
FEE = 0.001
SLIPPAGE = 0.001


@dataclass(frozen=True)
class Performance:
    equity: pd.Series
    cagr: float
    max_drawdown: float
    sharpe: float
    orders: int


@dataclass(frozen=True)
class Period:
    strategy: Performance
    benchmark: Performance


@dataclass(frozen=True)
class Backtest:
    train: Period
    test: Period


def _simulate(bars: pd.DataFrame, long_at_open: pd.Series) -> Performance:
    import vectorbt as vbt  # Load Numba only when the terminal runs a backtest.

    portfolio = vbt.Portfolio.from_signals(
        close=bars["close"],
        entries=long_at_open,
        exits=~long_at_open,
        price=bars["open"],
        init_cash=INITIAL_CASH,
        size=np.inf,
        direction="longonly",
        accumulate=False,
        fees=FEE,
        slippage=SLIPPAGE,
        freq="1D",
    )
    equity = portfolio.value()
    # Measure from cash before the first fill so day-one costs enter all metrics.
    previous = equity.shift(1, fill_value=INITIAL_CASH)
    returns = equity / previous - 1
    volatility = returns.std(ddof=1)
    peak = equity.cummax().clip(lower=INITIAL_CASH)
    days = (equity.index[-1] - equity.index[0]).days + 1
    return Performance(
        equity=equity,
        cagr=float((equity.iloc[-1] / INITIAL_CASH) ** (365.25 / days) - 1),
        max_drawdown=float((equity / peak - 1).min()),
        sharpe=float(sqrt(252) * returns.mean() / volatility) if volatility else nan,
        orders=int(portfolio.orders.count()),
    )


def _period(bars: pd.DataFrame, fast: int, slow: int) -> Period:
    # Each slice begins with exactly 'slow' prior closes for warm-up only.
    close = bars["close"]
    long_at_close = close.rolling(fast).mean() > close.rolling(slow).mean()
    long_at_open = long_at_close.shift(1, fill_value=False).iloc[slow:]
    sample = bars.iloc[slow:]
    return Period(
        strategy=_simulate(sample, long_at_open),
        benchmark=_simulate(sample, pd.Series(True, index=sample.index)),
    )


def run_backtest(bars: pd.DataFrame, fast: int, slow: int) -> Backtest:
    """Test a fixed long/cash rule over the last ten years, split by session.

    Each segment starts in cash and acts on the previous session's close at
    the next open. Historical prices can warm the test averages, but no
    position or P&L carries over. Open positions end marked to market.
    """
    if type(fast) is not int or type(slow) is not int or not 0 < fast < slow:
        raise ValueError("Expected integer SMA periods with 0 < fast < slow.")
    dates = bars.index
    if (
        bars.empty
        or not isinstance(dates, pd.DatetimeIndex)
        or not dates.is_monotonic_increasing
        or not dates.normalize().is_unique
        or not {"open", "close"}.issubset(bars.columns)
    ):
        raise ValueError(
            "Expected daily open and close prices in ascending date order."
        )
    start = dates.searchsorted(dates[-1] - pd.DateOffset(years=10), side="right")
    count = len(bars) - start
    if start < slow or count < 2000:
        raise ValueError(
            f"Need ten years of daily bars plus {slow} prior sessions for SMA warm-up."
        )
    prices = bars.iloc[start - slow :][["open", "close"]].astype(float)
    if not np.isfinite(prices).all().all() or (prices <= 0).any().any():
        raise ValueError("Daily open and close prices must be finite and positive.")

    split = count * 7 // 10
    return Backtest(
        train=_period(prices.iloc[: slow + split], fast, slow),
        test=_period(prices.iloc[split:], fast, slow),
    )
