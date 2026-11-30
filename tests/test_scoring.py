"""Ranking, the sample data end to end, validation and the build."""
import shutil
from pathlib import Path

import pytest

from iic import scoring
from iic.errors import DataError
from iic.loader import load_inputs

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"


@pytest.fixture(scope="module")
def board():
    return scoring.score(load_inputs(DATA))


def test_percentile_ranks_run_from_0_to_100_and_ties_share():
    ranks = scoring.percentile_ranks({"a": 1.0, "b": 2.0, "c": 3.0})
    assert ranks == {"a": 0.0, "b": 50.0, "c": 100.0}
    tied = scoring.percentile_ranks({"a": 1.0, "b": 2.0, "c": 2.0})
    assert tied["b"] == tied["c"] == 75.0
    assert scoring.percentile_ranks({"a": None, "b": 5.0})["a"] == 0.0
    assert scoring.percentile_ranks({"only": 3.0}) == {"only": 100.0}


def test_positions_share_a_place_on_equal_values():
    assert scoring.positions({"a": 3.0, "b": 3.0, "c": 1.0, "d": None}) == {"a": 1, "b": 1, "c": 3, "d": None}


def test_sample_board_is_ranked_by_composite(board):
    data = scoring.to_dict(board)
    teams = data["teams"]
    assert len(teams) == 12
    assert [team["rank"] for team in teams] == sorted(team["rank"] for team in teams)
    scores = [team["composite"] for team in teams]
    assert scores == sorted(scores, reverse=True)


def test_composite_is_the_weighted_parts_minus_penalties(board):
    for team in scoring.to_dict(board)["teams"]:
        assert team["composite"] == pytest.approx(
            max(0.0, team["composite_before_penalty"] - team["penalty"]), abs=0.051
        )
        assert 0.0 <= team["composite"] <= 100.0


def test_the_lucky_team_earns_more_but_ranks_lower(board):
    """The point of the scoring: the highest return does not top the table."""
    teams = {team["team_name"]: team for team in scoring.to_dict(board)["teams"]}
    steady, lucky = teams["Steady Hands"], teams["Moonshot Club"]
    assert lucky["total_return"] > steady["total_return"]
    assert steady["sharpe"] > lucky["sharpe"]
    assert steady["rank"] < lucky["rank"]


def test_rule_breaches_cost_points(board):
    teams = {team["team_name"]: team for team in scoring.to_dict(board)["teams"]}
    assert teams["All In Partners"]["penalty"] > 0   # over the position cap
    assert teams["Two Tickers"]["penalty"] > 0       # too few holdings
    assert teams["Steady Hands"]["penalty"] == 0


def test_scoring_is_deterministic():
    first = scoring.to_dict(scoring.score(load_inputs(DATA)))
    second = scoring.to_dict(scoring.score(load_inputs(DATA)))
    assert first == second


def _copy_data(tmp_path: Path) -> Path:
    target = tmp_path / "data"
    shutil.copytree(DATA, target)
    return target


def test_a_non_numeric_value_is_reported_in_plain_words(tmp_path):
    data = _copy_data(tmp_path)
    path = data / "portfolio_values.csv"
    lines = path.read_text(encoding="utf-8").splitlines()
    cells = lines[1].split(",")
    cells[-1] = "lots"
    lines[1] = ",".join(cells)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    with pytest.raises(DataError) as error:
        load_inputs(data)
    assert "portfolio_values.csv" in str(error.value)


def test_an_unknown_team_is_reported(tmp_path):
    data = _copy_data(tmp_path)
    path = data / "thesis_scores.csv"
    lines = path.read_text(encoding="utf-8").splitlines()
    lines.append(lines[1].replace(lines[1].split(",")[0], "T99", 1))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    with pytest.raises(DataError) as error:
        load_inputs(data)
    assert "T99" in str(error.value)


def test_weights_must_add_up_to_one(tmp_path):
    data = _copy_data(tmp_path)
    path = data / "challenge.toml"
    text = path.read_text(encoding="utf-8")
    assert "risk_adjusted = 0.40" in text
    path.write_text(text.replace("risk_adjusted = 0.40", "risk_adjusted = 0.60"), encoding="utf-8")
    with pytest.raises(DataError):
        load_inputs(data)


def test_the_build_writes_the_same_page_twice(tmp_path):
    from iic import site

    board = scoring.score(load_inputs(DATA))
    first = site.render(board)
    assert first == site.render(scoring.score(load_inputs(DATA)))
    assert "Sample data." in first
    assert "has not been held" in first
    committed = (ROOT / "docs" / "index.html").read_text(encoding="utf-8")
    assert committed == first, "docs/index.html is out of date: run `python -m iic build`"
