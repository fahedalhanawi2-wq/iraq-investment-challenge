"""Turn the inputs into a ranked leaderboard.

The composite score is a weighted sum of three percentile ranks, minus rule
penalties:

    composite = w_risk * P(Sharpe) + w_return * P(total return) + w_thesis * P(thesis) - penalties

P(x) is the team's percentile rank in the field on that measure: 0 for the lowest
team, 100 for the highest, ties sharing the midpoint. Ranking the three measures
first puts them on one scale, so the weights mean what they say.

Each part's points (weight * percentile rank) are rounded to one decimal place
before they are added, so the arithmetic shown to a team adds up exactly.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field
from statistics import fmean, median

from iic import metrics, rules
from iic.config import COMPONENTS, Config
from iic.loader import Inputs
from iic.rules import Flag


#: Decimal places kept in points and in the composite score.
POINT_PLACES = 1


def round_half_up(value: float, places: int = POINT_PLACES) -> float:
    """Round the way a person does by hand: 14.55 becomes 14.6, never 14.5.

    Python's round() works on the binary value, where 0.3 * 12.5 is a hair under
    3.75 and would round down. The tiny nudge removes that noise first.
    """
    scale = 10 ** places
    return math.floor(value * scale + 0.5 + 1e-9) / scale


def percentile_ranks(values: dict[str, float | None]) -> dict[str, float]:
    """Percentile rank of each entry: 0 = lowest, 100 = highest, ties share the midpoint.

    None means "no value" (no thesis handed in, no Sharpe ratio) and always gets 0;
    it counts as lower than every real value.
    """
    count = len(values)
    ranks: dict[str, float] = {}
    for key, value in values.items():
        if value is None:
            ranks[key] = 0.0
        elif count == 1:
            ranks[key] = 100.0
        else:
            lower = sum(1 for other in values.values() if other is None or other < value)
            ties = sum(1 for name, other in values.items() if name != key and other is not None and other == value)
            ranks[key] = 100.0 * (lower + 0.5 * ties) / (count - 1)
    return ranks


def positions(values: dict[str, float | None]) -> dict[str, int | None]:
    """Place in the field, 1 = highest. Equal values share a place; None has no place."""
    ordered = sorted((value for value in values.values() if value is not None), reverse=True)
    return {key: (ordered.index(value) + 1 if value is not None else None) for key, value in values.items()}


def effective_weights(config: Config, pending: set[str]) -> dict[str, float]:
    """The configured weights, re-scaled over the parts that can be scored today."""
    live = {name: (0.0 if name in pending else config.weights[name]) for name in COMPONENTS}
    total = sum(live.values())
    return {name: (weight / total if total else 0.0) for name, weight in live.items()}


@dataclass
class Component:
    value: float | None      # the raw measure: Sharpe ratio, total return, or thesis score
    percentile: float        # 0-100, what the score uses
    position: int | None     # place in the field on this measure, 1 = best
    weight: float            # share of the composite today (0 while the part is pending)
    points: float            # weight * percentile, rounded to one decimal place
    max_points: float        # the most this part can give today: weight * 100
    status: str              # ok | pending | undefined


@dataclass
class ThesisResult:
    score: float | None                 # 0-100, average across judges
    judges: int
    spread: float | None                # highest judge minus lowest judge, in points
    criteria: dict[str, float] = field(default_factory=dict)  # average per criterion, on the rubric scale


@dataclass
class TeamResult:
    team_id: str
    team_name: str
    school: str
    members: list[str]
    rank: int                        # 1 = first; teams level on points and on drawdown share a rank
    rank_shared: bool
    composite: float
    composite_before_penalty: float
    penalty: float
    gap_to_next: float | None        # points behind the team placed directly above; None for the first
    values: list[float]
    returns: list[float]
    carried_weeks: list[int]
    total_return: float
    volatility: float | None
    sharpe: float | None
    sharpe_status: str
    max_drawdown: float
    drawdown_peak_week: int
    drawdown_trough_week: int
    best_week: dict[str, float | int] | None
    worst_week: dict[str, float | int] | None
    thesis: ThesisResult
    components: dict[str, Component]
    flags: list[Flag]


@dataclass
class Leaderboard:
    config: Config
    weeks_done: int
    pending: list[str]
    weights: dict[str, float]
    teams: list[TeamResult]
    median_values: list[float]
    value_low: float
    value_high: float
    example: dict[str, str] | None
    warnings: list[str]

    def team(self, team_id: str) -> TeamResult | None:
        return next((team for team in self.teams if team.team_id == team_id), None)


def _thesis_result(cards: dict[str, dict[str, float]] | None, config: Config) -> ThesisResult:
    if not cards:
        return ThesisResult(score=None, judges=0, spread=None)
    weight_sum = sum(criterion.weight for criterion in config.criteria)
    span = config.thesis_max - config.thesis_min
    per_judge = []
    for judge in sorted(cards):
        card = cards[judge]
        mean = sum(card[criterion.key] * criterion.weight for criterion in config.criteria) / weight_sum
        per_judge.append((mean - config.thesis_min) / span * 100.0)
    criteria = {
        criterion.key: fmean(cards[judge][criterion.key] for judge in sorted(cards))
        for criterion in config.criteria
    }
    return ThesisResult(
        score=fmean(per_judge),
        judges=len(per_judge),
        spread=max(per_judge) - min(per_judge),
        criteria=criteria,
    )


def _pick_example(config: Config, teams: list[TeamResult]) -> dict[str, str] | None:
    """Two teams for the worked example: one steady, one volatile."""
    if not config.show_example:
        return None
    by_id = {team.team_id: team for team in teams}
    steady = by_id.get(config.example_steady)
    volatile = by_id.get(config.example_volatile)
    if steady is None or volatile is None or steady is volatile:
        with_sharpe = [team for team in teams if team.sharpe is not None]
        if len(with_sharpe) < 2:
            return None
        steady = max(with_sharpe, key=lambda team: (team.sharpe, team.team_id))
        others = [team for team in teams if team is not steady and team.volatility is not None]
        if not others:
            return None
        volatile = max(others, key=lambda team: (team.volatility, team.team_id))
    if steady.sharpe is None or volatile.sharpe is None:
        return None
    # The page only says "earned more, yet scores lower on risk" when the data shows exactly that.
    earned_more = volatile.total_return > steady.total_return
    lower_sharpe = volatile.sharpe < steady.sharpe
    return {
        "steady": steady.team_id,
        "volatile": volatile.team_id,
        "kind": "more_return_lower_sharpe" if earned_more and lower_sharpe else "plain",
    }


def score(inputs: Inputs) -> Leaderboard:
    """Compute every team's metrics, flags and composite score, and rank the field."""
    config = inputs.config
    weeks_done = inputs.weeks_done
    any_thesis = bool(inputs.thesis)

    pending: set[str] = set()
    if weeks_done == 0:
        pending.update(("risk_adjusted", "total_return"))
    elif weeks_done < max(2, config.min_weeks_for_sharpe):
        pending.add("risk_adjusted")
    if not any_thesis:
        pending.add("thesis")
    weights = effective_weights(config, pending)

    drafts: list[dict] = []
    for team in inputs.teams:
        readings = inputs.values.get(team.team_id, {})
        flags = rules.missing_weeks(readings, weeks_done, config)
        values = [config.starting_cash]
        for week in range(1, weeks_done + 1):
            values.append(readings.get(week, values[-1]))  # a missing week carries the last value forward
        returns = metrics.weekly_returns(values)
        sharpe = metrics.sharpe_ratio(returns, config.risk_free_rate, config.min_weeks_for_sharpe)
        drawdown = metrics.max_drawdown(values)
        extremes = metrics.best_and_worst(returns)
        thesis = _thesis_result(inputs.thesis.get(team.team_id), config)

        if inputs.holdings is not None:
            flags += rules.position_rules(inputs.holdings.get(team.team_id, {}), weeks_done, config)
        if sharpe.status == "zero_volatility":
            flags.append(Flag("flat_portfolio"))
        if any_thesis and thesis.score is None:
            flags.append(Flag("no_thesis"))
        if thesis.spread is not None and thesis.spread > config.judge_spread_alert:
            flags.append(Flag("judge_spread", detail={"spread": round(thesis.spread, 1)}))

        drafts.append({
            "team": team,
            "values": values,
            "returns": returns,
            "carried": [flag.week for flag in flags if flag.code == "missing_week"],
            "sharpe": sharpe,
            "drawdown": drawdown,
            "extremes": extremes,
            "thesis": thesis,
            "flags": flags,
            "total_return": metrics.total_return(values),
            "volatility": metrics.annualised_volatility(returns),
        })

    raw = {
        "risk_adjusted": {draft["team"].team_id: draft["sharpe"].value for draft in drafts},
        "total_return": {draft["team"].team_id: (draft["total_return"] if weeks_done else None) for draft in drafts},
        "thesis": {draft["team"].team_id: draft["thesis"].score for draft in drafts},
    }
    percentiles = {name: percentile_ranks(series) for name, series in raw.items()}
    if config.thesis_scale == "rubric":
        percentiles["thesis"] = {team_id: (value or 0.0) for team_id, value in raw["thesis"].items()}
    places = {name: positions(series) for name, series in raw.items()}

    results: list[TeamResult] = []
    for draft in drafts:
        team = draft["team"]
        components: dict[str, Component] = {}
        for name in COMPONENTS:
            value = raw[name][team.team_id]
            if name in pending:
                status, percentile = "pending", 0.0
            elif value is None:
                status, percentile = "undefined", 0.0
            else:
                status, percentile = "ok", percentiles[name][team.team_id]
            components[name] = Component(
                value=value,
                percentile=percentile,
                position=places[name][team.team_id] if status == "ok" else None,
                weight=weights[name],
                points=round_half_up(weights[name] * percentile),
                max_points=round_half_up(weights[name] * 100.0),
                status=status,
            )
        # Sums of one-decimal numbers; the outer rounding only removes binary noise (41.800000000000004).
        before = round(sum(component.points for component in components.values()), 6)
        penalty = rules.total_penalty(draft["flags"], config)
        extremes = draft["extremes"]
        results.append(TeamResult(
            team_id=team.team_id,
            team_name=team.name,
            school=team.school,
            members=list(team.members) if config.show_members else [],
            rank=0,
            rank_shared=False,
            composite=round_half_up(max(0.0, before - penalty)),
            composite_before_penalty=before,
            penalty=penalty,
            gap_to_next=None,
            values=draft["values"],
            returns=draft["returns"],
            carried_weeks=draft["carried"],
            total_return=draft["total_return"],
            volatility=draft["volatility"],
            sharpe=draft["sharpe"].value,
            sharpe_status=draft["sharpe"].status,
            max_drawdown=draft["drawdown"].depth,
            drawdown_peak_week=draft["drawdown"].peak_week,
            drawdown_trough_week=draft["drawdown"].trough_week,
            best_week={"week": extremes[0][0], "return": extremes[0][1]} if extremes else None,
            worst_week={"week": extremes[1][0], "return": extremes[1][1]} if extremes else None,
            thesis=draft["thesis"],
            components=components,
            flags=draft["flags"],
        ))

    # Highest composite first. Level on points: the smaller max drawdown is placed first.
    # Level on both: the teams share the rank, and the team id only fixes the order they are listed in.
    def standing(result: TeamResult) -> tuple[float, float]:
        return (-result.composite, round(result.max_drawdown, 6))

    results.sort(key=lambda result: (*standing(result), result.team_id))
    for index, result in enumerate(results):
        above = results[index - 1] if index else None
        if above is not None and standing(above) == standing(result):
            result.rank = above.rank
            result.rank_shared = above.rank_shared = True
        else:
            result.rank = index + 1
        result.gap_to_next = round(above.composite - result.composite, 6) if above is not None else None

    every_value = [value for result in results for value in result.values] or [config.starting_cash]
    medians = [median(result.values[week] for result in results) for week in range(weeks_done + 1)] if results else []
    return Leaderboard(
        config=config,
        weeks_done=weeks_done,
        pending=[name for name in COMPONENTS if name in pending],
        weights=weights,
        teams=results,
        median_values=medians,
        value_low=min(every_value),
        value_high=max(every_value),
        example=_pick_example(config, results) if "risk_adjusted" not in pending else None,
        warnings=list(inputs.warnings),
    )


# --- JSON ------------------------------------------------------------------------


def _tidy(value: object) -> object:
    """Round floats so the JSON is stable and readable."""
    if isinstance(value, bool) or value is None:
        return value
    if isinstance(value, float):
        return round(value, 6)
    if isinstance(value, dict):
        return {key: _tidy(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_tidy(item) for item in value]
    return value


def to_dict(board: Leaderboard) -> dict:
    """The leaderboard as plain data, ready for json.dumps."""
    config = board.config
    return _tidy({
        "challenge": {
            "name": config.name,
            "name_ar": config.name_ar,
            "status": config.status,
            "sample_data": config.sample_data,
            "dates_confirmed": config.dates_confirmed,
            "start_date": config.start_date.isoformat(),
            "valuation_dates": [day.isoformat() for day in config.valuation_dates],
            "weeks": config.weeks,
            "weeks_done": board.weeks_done,
            "team_size": config.team_size,
            "starting_cash": config.starting_cash,
            "currency": config.currency,
            "platform": config.platform,
        },
        "schools": [asdict(school) for school in config.schools],
        "scoring": {
            "configured_weights": config.weights,
            "weights": board.weights,
            "pending": board.pending,
            "risk_free_rate": config.risk_free_rate,
            "min_weeks_for_sharpe": config.min_weeks_for_sharpe,
            "thesis_scale": config.thesis_scale,
            "thesis_min": config.thesis_min,
            "thesis_max": config.thesis_max,
            "judge_spread_alert": config.judge_spread_alert,
            "criteria": [asdict(criterion) for criterion in config.criteria],
        },
        "rules": {
            "grace_weeks": config.grace_weeks,
            "max_position_weight": config.max_position_weight,
            "drift_allowance": config.drift_allowance,
            "min_holdings": config.min_holdings,
            "max_cash_weight": config.max_cash_weight,
            "max_cash_weeks": config.max_cash_weeks,
            "penalties": {
                "position_cap": config.penalty_position_cap,
                "min_holdings": config.penalty_min_holdings,
                "idle_cash": config.penalty_idle_cash,
                "missing_week": config.penalty_missing_week,
                "max_total": config.penalty_max_total,
            },
            "house_rules": list(config.house_rules),
        },
        "field": {
            "teams": len(board.teams),
            "median_values": board.median_values,
            "value_low": board.value_low,
            "value_high": board.value_high,
        },
        "example": board.example,
        "teams": [asdict(team) for team in board.teams],
    })
