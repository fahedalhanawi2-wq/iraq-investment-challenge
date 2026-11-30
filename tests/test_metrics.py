"""The metrics, checked against series worked out by hand."""
import math

import pytest

from iic import metrics


def test_weekly_and_total_return():
    values = [100.0, 110.0, 99.0]
    assert metrics.weekly_returns(values) == pytest.approx([0.10, -0.10])
    assert metrics.total_return(values) == pytest.approx(-0.01)


def test_volatility_is_the_sample_standard_deviation_times_root_52():
    # Returns +2% and -2%: mean 0, sample variance (0.02² + 0.02²) / 1 = 0.0008.
    returns = [0.02, -0.02]
    assert metrics.annualised_volatility(returns) == pytest.approx(math.sqrt(0.0008) * math.sqrt(52))
    assert metrics.annualised_volatility([0.02]) is None


def test_sharpe_ratio_by_hand():
    returns = [0.01, 0.03, -0.01, 0.01]
    mean = 0.01
    # deviations 0, 0.02, -0.02, 0 -> sample variance 0.0008 / 3
    spread = math.sqrt(0.0008 / 3)
    weekly_safe = 1.04 ** (1 / 52) - 1
    expected = (mean - weekly_safe) / spread * math.sqrt(52)
    result = metrics.sharpe_ratio(returns, 0.04)
    assert result.status == "ok"
    assert result.value == pytest.approx(expected)


def test_sharpe_needs_enough_weeks_and_some_volatility():
    assert metrics.sharpe_ratio([0.01, 0.02], 0.04).status == "too_few"
    flat = metrics.sharpe_ratio([0.01, 0.01, 0.01, 0.01], 0.04)
    assert flat.status == "zero_volatility" and flat.value is None


def test_a_steady_team_beats_a_lucky_one_on_sharpe():
    steady = metrics.sharpe_ratio([0.010, 0.012, 0.008, 0.011, 0.009], 0.04)
    lucky = metrics.sharpe_ratio([0.15, -0.12, 0.14, -0.10, 0.02], 0.04)
    assert sum([0.15, -0.12, 0.14, -0.10, 0.02]) > sum([0.010, 0.012, 0.008, 0.011, 0.009])
    assert steady.value > lucky.value


def test_max_drawdown_finds_the_deepest_fall_from_a_peak():
    values = [100.0, 120.0, 90.0, 95.0, 130.0, 117.0]
    fall = metrics.max_drawdown(values)
    assert fall.depth == pytest.approx(0.25)  # 120 -> 90
    assert (fall.peak_week, fall.trough_week) == (1, 2)
    assert metrics.max_drawdown([100.0, 101.0, 102.0]).depth == 0.0
