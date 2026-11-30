"""Generate the invented sample data in data/.

    python scripts/make_sample_data.py

Twelve made-up teams from three placeholder schools play ten weeks. Nothing here
is real: the teams, the students ("Sample Student 01"), the tickers ("TECH1") and
every number are invented so the scoring has something to work on.

The run is seeded, so it always writes the same files. A few teams are shaped on
purpose, because each one shows something about the scoring:

    T01  steady compounder: small gains most weeks
    T02  lucky and volatile: ends with a higher return than T01 after wild swings
    T03  puts far too much into one stock in weeks 4 to 6
    T04  average returns, the strongest written thesis
    T05  misses its week 6 reading
    T08  holds only three stocks in weeks 2 and 3
    T09  loses money; the judges disagree about its thesis
    T10  sits mostly in cash for five weeks

After writing, the script scores the files and checks that each of those stories
is actually in the data. If you change the seed and a story disappears, it says so.
"""

from __future__ import annotations

import csv
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from iic.config import load_config  # noqa: E402
from iic.loader import load_inputs  # noqa: E402
from iic.scoring import score  # noqa: E402

SEED = 2027
DATA = ROOT / "data"

# team_id, team name, school, alpha (weekly drift), beta (share of the market move), noise (weekly)
TEAMS = [
    ("T01", "Steady Hands", "A", 0.0050, 0.45, 0.0040),
    ("T02", "Moonshot Club", "B", None, None, None),      # scripted below
    ("T03", "All In Partners", "C", 0.0020, 1.30, 0.0200),
    ("T04", "The Footnotes", "A", 0.0046, 0.85, 0.0060),
    ("T05", "Late Bell", "B", 0.0025, 0.95, 0.0110),
    ("T06", "Index Huggers", "C", 0.0002, 1.00, 0.0025),
    ("T07", "Dividend Desk", "A", 0.0030, 0.55, 0.0045),
    ("T08", "Two Tickers", "B", 0.0040, 1.20, 0.0180),
    ("T09", "Paper Bulls", "C", -0.0085, 1.10, 0.0150),
    ("T10", "Cash Corner", "A", 0.0008, 0.30, 0.0030),
    ("T11", "Second Opinion", "B", 0.0035, 0.90, 0.0090),
    ("T12", "Balance Sheet", "C", 0.0030, 0.75, 0.0070),
]

# T02's weeks are written out by hand: big wins, big losses, a good finish.
MOONSHOT = [0.092, -0.071, 0.108, -0.118, 0.079, -0.058, 0.121, -0.083, 0.064, 0.012]

TICKERS = [
    "BANK1", "BANK2", "CONS1", "CONS2", "ENRG1", "ENRG2", "HLTH1", "HLTH2",
    "INDU1", "MATR1", "REIT1", "TECH1", "TECH2", "TECH3", "TELE1", "UTIL1",
]

# Thesis quality per team on the 1-5 rubric: (clarity, evidence, risk, reflection)
THESIS = {
    "T01": (4.2, 4.0, 4.5, 4.0),
    "T02": (2.6, 2.0, 1.6, 2.4),
    "T03": (3.0, 2.8, 1.8, 2.6),
    "T04": (4.9, 4.8, 4.6, 4.9),
    "T05": (3.4, 3.2, 3.0, 2.8),
    "T06": (3.6, 3.8, 3.6, 3.2),
    "T07": (4.0, 3.6, 4.4, 3.6),
    "T08": (3.0, 2.6, 2.2, 3.0),
    "T09": (3.4, 3.2, 3.0, 3.6),
    "T10": (2.8, 3.0, 3.8, 2.6),
    "T11": (4.0, 4.2, 3.6, 4.0),
    "T12": (3.8, 3.6, 3.8, 3.8),
}
JUDGES = ("Judge 1", "Judge 2", "Judge 3")
JUDGE_LEAN = {"Judge 1": 0.2, "Judge 2": 0.0, "Judge 3": -0.2}


def market_moves(weeks: int) -> list[float]:
    """One shared market return per week, so the teams rise and fall together."""
    rng = random.Random(f"{SEED}:market")
    return [rng.gauss(0.0055, 0.0150) for _ in range(weeks)]


def team_returns(team_id: str, alpha: float, beta: float, noise: float, market: list[float]) -> list[float]:
    rng = random.Random(f"{SEED}:{team_id}:returns")
    return [alpha + beta * move + rng.gauss(0.0, noise) for move in market]


ALL_IN = {4: 38.0, 5: 41.0, 6: 36.0}                  # T03: one stock's share of the portfolio, by week
CASH_PARKED = {2: 64.0, 3: 68.0, 4: 61.0, 5: 58.0, 6: 55.0}   # T10: cash share, by week


def weights_for(team_id: str, week: int) -> dict[str, float]:
    """A plausible set of holdings, as percentages that add up to exactly 100."""
    rng = random.Random(f"{SEED}:{team_id}:holdings")
    names = rng.sample(TICKERS, 8)
    base = [rng.uniform(8.0, 14.0) for _ in names]
    cash = rng.uniform(3.0, 9.0)
    drift = random.Random(f"{SEED}:{team_id}:holdings:{week}")
    raw = {name: weight * drift.uniform(0.9, 1.1) for name, weight in zip(names, base)}

    favourite = 0.0
    if team_id == "T03" and week in ALL_IN:
        raw.pop("TECH1", None)
        favourite = ALL_IN[week]                       # one stock dominates the portfolio
    if team_id == "T08" and week in (2, 3):
        raw = dict(list(raw.items())[:3])              # only three stocks, each under the cap
        cash = 40.0
    if team_id == "T10" and week in CASH_PARKED:
        cash = CASH_PARKED[week]                       # most of the portfolio sits in cash

    spread = 100.0 - cash - favourite
    total = sum(raw.values())
    weights = {name: round(weight / total * spread, 2) for name, weight in raw.items()}
    if favourite:
        weights["TECH1"] = favourite
    weights["CASH"] = round(100.0 - sum(weights.values()), 2)
    return dict(sorted(weights.items()))


def thesis_cards(team_id: str) -> dict[str, tuple[int, ...]]:
    rng = random.Random(f"{SEED}:{team_id}:thesis")
    cards = {}
    for judge in JUDGES:
        lean = JUDGE_LEAN[judge]
        if team_id == "T09":
            lean = {"Judge 1": 1.3, "Judge 2": 0.1, "Judge 3": -1.4}[judge]   # the judges disagree
        cards[judge] = tuple(
            max(1, min(5, round(quality + lean + rng.uniform(-0.35, 0.35))))
            for quality in THESIS[team_id]
        )
    return cards


def write(name: str, header: list[str], rows: list[list[object]]) -> None:
    with open(DATA / name, "w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(header)
        writer.writerows(rows)


def main() -> None:
    config = load_config(DATA / "challenge.toml")
    market = market_moves(config.weeks)

    team_rows, value_rows, holding_rows, thesis_rows = [], [], [], []
    student = 0
    for team_id, name, school, alpha, beta, noise in TEAMS:
        members = "; ".join(f"Sample Student {student + offset:02d}" for offset in (1, 2))
        student += 2
        team_rows.append([team_id, name, school, members])

        returns = MOONSHOT if team_id == "T02" else team_returns(team_id, alpha, beta, noise, market)
        value = config.starting_cash
        for week, (day, weekly) in enumerate(zip(config.valuation_dates, returns), start=1):
            value *= 1.0 + weekly
            if team_id == "T05" and week == 6:
                continue                                              # the missed reading
            value_rows.append([team_id, day.isoformat(), f"{value:.2f}"])
            for ticker, weight in weights_for(team_id, week).items():
                holding_rows.append([team_id, day.isoformat(), ticker, f"{weight:.2f}"])

        for judge, card in thesis_cards(team_id).items():
            thesis_rows.append([team_id, judge, *card])

    criteria = [criterion.key for criterion in config.criteria]
    write("teams.csv", ["team_id", "team_name", "school", "members"], team_rows)
    write("portfolio_values.csv", ["team_id", "date", "value"], value_rows)
    write("holdings.csv", ["team_id", "date", "ticker", "weight"], holding_rows)
    write("thesis_scores.csv", ["team_id", "judge", *criteria], thesis_rows)

    # Score what was just written and check the stories are really there.
    board = score(load_inputs(DATA))
    team = {result.team_id: result for result in board.teams}
    codes = {team_id: {flag.code for flag in result.flags} for team_id, result in team.items()}
    checks = {
        "T02 ends with a higher return than T01": team["T02"].total_return > team["T01"].total_return,
        "T01 has a higher Sharpe ratio than T02": team["T01"].sharpe > team["T02"].sharpe,
        "T01 is ranked above T02": team["T01"].rank < team["T02"].rank,
        "T02 falls further from its peak than T01": team["T02"].max_drawdown > team["T01"].max_drawdown,
        "T03 breaks the position cap": "position_cap" in codes["T03"],
        "T04 has the best thesis": team["T04"].components["thesis"].position == 1,
        "T05 misses a week": "missing_week" in codes["T05"],
        "T08 holds too few stocks": "min_holdings" in codes["T08"],
        "T09 loses money": team["T09"].total_return < 0,
        "T09's judges disagree": "judge_spread" in codes["T09"],
        "T10 sits in cash too long": "idle_cash" in codes["T10"],
    }
    failed = [story for story, holds in checks.items() if not holds]
    if failed:
        raise SystemExit("The sample no longer shows: " + "; ".join(failed) + ". Adjust the seed or the team settings.")

    print(f"Wrote {len(team_rows)} teams, {len(value_rows)} values, {len(holding_rows)} holdings, "
          f"{len(thesis_rows)} thesis cards to {DATA}")
    for result in board.teams:
        print(f"  {result.rank:>2}  {result.team_id}  {result.team_name:<16} {result.composite:5.1f}  "
              f"return {result.total_return * 100:+6.1f}%  Sharpe {result.sharpe:5.2f}  "
              f"drawdown -{result.max_drawdown * 100:4.1f}%  penalty {result.penalty:g}")


if __name__ == "__main__":
    main()
