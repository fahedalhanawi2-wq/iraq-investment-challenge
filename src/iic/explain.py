"""A plain-text account of one team's rank, for `python -m iic explain TEAM_ID`."""

from __future__ import annotations

from iic.scoring import Leaderboard, TeamResult

LABELS = {
    "risk_adjusted": "Risk-adjusted performance",
    "total_return": "Total return",
    "thesis": "Investment thesis",
}

FLAG_TEXT = {
    "missing_week": "Week {week}: no reading; the previous value was carried forward",
    "position_cap": "Week {week}: {ticker} was {weight:g}% of the portfolio (limit {cap:g}%)",
    "min_holdings": "Week {week}: {holdings} stock(s) held (minimum {minimum})",
    "idle_cash": "Week {week}: cash at {cash:g}% for {run} weeks running (limit {limit:g}%)",
    "flat_portfolio": "The portfolio never moved, so it has no Sharpe ratio and no risk-adjusted points",
    "no_thesis": "No thesis was scored, so it earns no thesis points",
    "judge_spread": "The judges differ by {spread:g} points on the thesis; worth a second look",
}


#: Short names for the flags, for one-line summaries.
FLAG_LABELS = {
    "missing_week": "missed reading",
    "position_cap": "over the position cap",
    "min_holdings": "too few stocks",
    "idle_cash": "idle cash",
    "flat_portfolio": "portfolio never moved",
    "no_thesis": "no thesis scored",
    "judge_spread": "judges differ on the thesis",
}


def ordinal(number: int) -> str:
    if 10 <= number % 100 <= 20:
        suffix = "th"
    else:
        suffix = {1: "st", 2: "nd", 3: "rd"}.get(number % 10, "th")
    return f"{number}{suffix}"


def percent(value: float | None, places: int = 1) -> str:
    return "n/a" if value is None else f"{value * 100:+.{places}f}%"


def describe_flag(code: str, week: int | None, detail: dict) -> str:
    return FLAG_TEXT[code].format(week=week, **detail)


def standing_note(board: Leaderboard, team: TeamResult) -> str:
    """One line on how the team sits against the team listed directly above it."""
    if team.gap_to_next is None:
        return "Top of the table."
    above = board.teams[board.teams.index(team) - 1]
    if team.gap_to_next > 0:
        return f"{team.gap_to_next:.1f} points behind rank {above.rank}."
    if above.rank == team.rank:
        return f"Level with {above.team_name} on points and on max drawdown, so they share rank {team.rank}."
    return f"Level on points with rank {above.rank} ({above.team_name}), which has the smaller max drawdown."


def _measure(name: str, team: TeamResult) -> str:
    component = team.components[name]
    if name == "risk_adjusted":
        return "Sharpe ratio n/a" if team.sharpe is None else f"Sharpe ratio {team.sharpe:.2f}"
    if name == "total_return":
        return f"return {percent(component.value)}"
    return "no thesis score" if component.value is None else f"thesis score {component.value:.1f} of 100"


def explain(board: Leaderboard, team: TeamResult) -> str:
    """Why this team has this rank, line by line."""
    field = len(board.teams)
    config = board.config
    school = config.school(team.school)
    shared = " (shared)" if team.rank_shared else ""
    lines = [
        f"{team.team_name} ({team.team_id}), {school.name if school else team.school}",
        f"Rank {team.rank}{shared} of {field} after week {board.weeks_done} of {config.weeks}",
        "",
        f"Portfolio: {config.currency} {team.values[0]:,.2f} -> {team.values[-1]:,.2f} ({percent(team.total_return)})",
    ]
    if team.volatility is not None:
        lines.append(f"Volatility (annualised): {team.volatility * 100:.1f}%")
    lines.append(
        f"Deepest fall from a peak: -{team.max_drawdown * 100:.1f}%"
        + (f" (week {team.drawdown_peak_week} to week {team.drawdown_trough_week})" if team.max_drawdown else "")
    )
    if team.best_week and team.worst_week:
        lines.append(
            f"Best week: {percent(team.best_week['return'])} (week {team.best_week['week']}); "
            f"worst week: {percent(team.worst_week['return'])} (week {team.worst_week['week']})"
        )
    lines += ["", "Score"]
    for name in LABELS:
        component = team.components[name]
        if component.status == "pending":
            lines.append(f"  {LABELS[name]}: not scored yet")
            continue
        place = f", {ordinal(component.position)} of {field}" if component.position else ""
        lines.append(
            f"  {LABELS[name]}: {_measure(name, team)}{place} -> "
            f"{component.points:.1f} of {component.max_points:.1f} points"
        )
    lines.append(f"  Before penalties: {team.composite_before_penalty:.1f}")
    if team.penalty:
        lines.append(f"  Penalties: -{team.penalty:g} (ceiling {config.penalty_max_total:g})")
    lines.append(f"  Composite: {team.composite:.1f}")
    lines.append(f"  {standing_note(board, team)}")
    if team.flags:
        lines += ["", "Flags"]
        for flag in team.flags:
            cost = f" (-{flag.penalty:g})" if flag.penalty else ""
            lines.append(f"  {describe_flag(flag.code, flag.week, flag.detail)}{cost}")
    if board.pending:
        waiting = ", ".join(LABELS[name].lower() for name in board.pending)
        lines += ["", f"Provisional: not scored yet: {waiting}. The other parts carry the full weight until then."]
    return "\n".join(lines)
