"""Portfolio metrics. Pure functions over a list of weekly values.

`values` always starts with the starting cash (week 0) and has one entry per
completed week after it, so ten weeks give eleven values and ten weekly returns.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from statistics import fmean, stdev

WEEKS_PER_YEAR = 52


def weekly_returns(values: list[float]) -> list[float]:
    """Simple return of each week: this week's value over last week's, minus one."""
    return [later / earlier - 1.0 for earlier, later in zip(values, values[1:])]


def total_return(values: list[float]) -> float:
    """Growth from the starting cash to the latest value."""
    return values[-1] / values[0] - 1.0


def weekly_risk_free(annual_rate: float) -> float:
    """The weekly rate that compounds to the yearly risk-free rate."""
    return (1.0 + annual_rate) ** (1.0 / WEEKS_PER_YEAR) - 1.0


def annualised_volatility(returns: list[float]) -> float | None:
    """Sample standard deviation of weekly returns, scaled by the square root of 52.

    Needs at least two returns; with fewer there is nothing to measure.
    """
    if len(returns) < 2:
        return None
    return stdev(returns) * math.sqrt(WEEKS_PER_YEAR)


@dataclass(frozen=True)
class Sharpe:
    """A Sharpe ratio, or the reason there is none.

    status is "ok", "too_few" (not enough weeks yet) or "zero_volatility"
    (every weekly return was identical, so there is no risk to divide by).
    """

    value: float | None
    status: str


def sharpe_ratio(returns: list[float], annual_risk_free: float, min_observations: int = 4) -> Sharpe:
    """Annualised Sharpe ratio from weekly returns.

    (mean weekly return - weekly risk-free rate) / standard deviation of weekly
    returns, multiplied by the square root of 52.
    """
    if len(returns) < max(2, min_observations):
        return Sharpe(None, "too_few")
    spread = stdev(returns)
    if spread < 1e-12:
        return Sharpe(None, "zero_volatility")
    excess = fmean(returns) - weekly_risk_free(annual_risk_free)
    return Sharpe(excess / spread * math.sqrt(WEEKS_PER_YEAR), "ok")


@dataclass(frozen=True)
class Drawdown:
    """The deepest fall from a peak. `depth` is a positive fraction (0.25 = down 25%)."""

    depth: float
    peak_week: int
    trough_week: int


def max_drawdown(values: list[float]) -> Drawdown:
    """Largest peak-to-trough fall in the series. Week numbers index into `values`."""
    peak_value, peak_week = values[0], 0
    worst = Drawdown(0.0, 0, 0)
    for week, value in enumerate(values):
        if value > peak_value:
            peak_value, peak_week = value, week
        depth = (peak_value - value) / peak_value
        if depth > worst.depth:
            worst = Drawdown(depth, peak_week, week)
    return worst


def best_and_worst(returns: list[float]) -> tuple[tuple[int, float], tuple[int, float]] | None:
    """((week, return) of the best week, (week, return) of the worst). Weeks are 1-based."""
    if not returns:
        return None
    best = max(range(len(returns)), key=lambda index: (returns[index], -index))
    worst = min(range(len(returns)), key=lambda index: (returns[index], index))
    return (best + 1, returns[best]), (worst + 1, returns[worst])
