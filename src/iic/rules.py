"""Rule checks.

Each check returns flags. A flag names the rule, the week, the numbers behind it
and the points it costs, so the leaderboard can show exactly why a team lost points.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from iic.config import Config
from iic.loader import CASH


@dataclass(frozen=True)
class Flag:
    """One finding about a team.

    code: missing_week, position_cap, min_holdings, idle_cash (these cost points),
          or flat_portfolio, no_thesis, judge_spread (shown, no points taken).
    """

    code: str
    week: int | None = None
    penalty: float = 0.0
    detail: dict[str, float | int | str] = field(default_factory=dict)


def missing_weeks(readings: dict[int, float], weeks_done: int, config: Config) -> list[Flag]:
    """A week with no reading. The last recorded value is carried forward for it."""
    return [
        Flag("missing_week", week, config.penalty_missing_week)
        for week in range(1, weeks_done + 1)
        if week not in readings
    ]


def position_rules(holdings: dict[int, dict[str, float]], weeks_done: int, config: Config) -> list[Flag]:
    """Concentration, diversification and idle-cash checks for one team.

    Rules start after the grace weeks, so teams have time to build a portfolio.
    A week without a holdings record is skipped: nothing can be said about it.
    """
    flags: list[Flag] = []
    cash_run = 0
    for week in range(1, weeks_done + 1):
        positions = holdings.get(week)
        if positions is None or week <= config.grace_weeks:
            cash_run = 0
            continue
        stocks = {ticker: weight for ticker, weight in positions.items() if ticker != CASH and weight > 0}

        if config.max_position_weight is not None and stocks:
            # Ties go to the ticker that sorts first, so the result never depends on file order.
            ticker, weight = min(stocks.items(), key=lambda item: (-item[1], item[0]))
            if weight > config.max_position_weight + config.drift_allowance:
                flags.append(Flag("position_cap", week, config.penalty_position_cap, {
                    "ticker": ticker,
                    "weight": round(weight, 2),
                    "cap": config.max_position_weight,
                }))

        if config.min_holdings and len(stocks) < config.min_holdings:
            flags.append(Flag("min_holdings", week, config.penalty_min_holdings, {
                "holdings": len(stocks),
                "minimum": config.min_holdings,
            }))

        if config.max_cash_weight is not None:
            cash = positions.get(CASH, 0.0)
            cash_run = cash_run + 1 if cash > config.max_cash_weight else 0
            if cash_run > config.max_cash_weeks:
                flags.append(Flag("idle_cash", week, config.penalty_idle_cash, {
                    "cash": round(cash, 2),
                    "limit": config.max_cash_weight,
                    "run": cash_run,
                }))
    return flags


def total_penalty(flags: list[Flag], config: Config) -> float:
    """Points taken off, never more than the configured ceiling."""
    return min(sum(flag.penalty for flag in flags), config.penalty_max_total)
