from math import isnan, sqrt

import numpy as np
import pandas as pd
import pytest

from munshi.backtest import run_backtest


@pytest.fixture
def bars():
    index = pd.bdate_range("2014-01-01", "2024-12-31")
    return pd.DataFrame({"open": 100.0, "close": 100.0}, index=index)


def test_next_open_execution_and_two_sided_costs(bars):
    # SMA(1) crosses above SMA(2) at the first close, then below at the second.
    # Gap the opens to detect a mistaken fill at the signal or execution close.
    first = bars.loc["2015":].index[:3]
    bars.loc[first, "open"] = [100, 120, 80]
    bars.loc[first, "close"] = [110, 100, 100]
    result = run_backtest(bars, 1, 2).train
    shares = 100 / (120 * 1.001 * 1.001)
    cash = shares * 80 * 0.999 * 0.999
    assert result.strategy.orders == 2
    assert result.strategy.equity.iloc[:3].tolist() == pytest.approx(
        [100, shares * 100, cash]
    )
    assert result.strategy.equity.iloc[-1] == pytest.approx(cash)
    assert result.strategy.max_drawdown == pytest.approx(cash / 100 - 1)
    assert result.benchmark.orders == 1
    assert result.benchmark.equity.iloc[0] == pytest.approx(110 / 1.001**2)


def test_holdout_is_disjoint_and_cannot_change_training(bars):
    bars["close"] = bars["open"] = np.linspace(100, 200, len(bars))
    window = bars.loc["2015":].index
    split = len(window) * 7 // 10
    before = run_backtest(bars, 50, 200)
    train = before.train.strategy
    test = before.test.strategy
    pd.testing.assert_index_equal(train.equity.index, window[:split])
    pd.testing.assert_index_equal(test.equity.index, window[split:])
    # Both begin in a bullish regime and should enter immediately from fresh cash.
    for leg in (train, test):
        assert leg.orders == 1
        assert leg.equity.iloc[0] == pytest.approx(100 / 1.001**2)
        assert leg.max_drawdown == pytest.approx(1 / 1.001**2 - 1)

    bars.loc[window[split:], ["open", "close"]] = 1
    after = run_backtest(bars, 50, 200)
    pd.testing.assert_series_equal(train.equity, after.train.strategy.equity)
    pd.testing.assert_series_equal(
        before.train.benchmark.equity, after.train.benchmark.equity
    )
    assert after.test.strategy.orders == 2
    assert after.test.strategy.cagr != test.cagr


def test_initial_costs_in_metrics_and_flat_cash_sharpe(bars):
    result = run_backtest(bars, 50, 200).test
    assert result.strategy.orders == 0
    assert isnan(result.strategy.sharpe)
    assert result.strategy.cagr == result.strategy.max_drawdown == 0
    bench = result.benchmark
    days = (bench.equity.index[-1] - bench.equity.index[0]).days + 1
    assert bench.cagr == pytest.approx((1 / 1.001**2) ** (365.25 / days) - 1)
    assert bench.max_drawdown == pytest.approx(1 / 1.001**2 - 1)
    # A single negative return, followed by zero returns for all remaining days.
    assert bench.sharpe == pytest.approx(-sqrt(252 / len(bench.equity)))


def test_require_daily_history_and_warmup(bars):
    with pytest.raises(ValueError, match="prior sessions"):
        run_backtest(bars.loc["2015":], 50, 200)
    with pytest.raises(ValueError, match="ascending"):
        run_backtest(bars.iloc[::-1], 50, 200)
    with pytest.raises(ValueError, match="SMA periods"):
        run_backtest(bars, 200, 50)
    bars.iloc[-1, 0] = np.nan
    with pytest.raises(ValueError, match="finite"):
        run_backtest(bars, 50, 200)
