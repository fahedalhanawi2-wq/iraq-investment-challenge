"""Read the organiser's CSV files and check them.

The files are typed by hand, usually in a spreadsheet, so this module is strict
and specific: every problem names the file, the line and what to change, and a
single run reports all of them.
"""

from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from iic.config import Config, load_config
from iic.errors import DataError, Problems

CASH = "CASH"

#: A weekly change larger than this is almost certainly a typing slip (a dropped or doubled digit).
SUSPECT_WEEKLY_CHANGE = 0.5

#: The names scripts/make_sample_data.py gives its invented students.
SAMPLE_MEMBER = re.compile(r"^Sample Student \d+$")


@dataclass(frozen=True)
class Team:
    team_id: str
    name: str
    school: str
    members: tuple[str, ...] = ()


@dataclass
class Inputs:
    config: Config
    teams: list[Team]
    #: team_id -> {week number: portfolio value}
    values: dict[str, dict[int, float]]
    #: team_id -> {week number: {ticker: weight in percent}}; None when holdings.csv is absent
    holdings: dict[str, dict[int, dict[str, float]]] | None
    #: team_id -> {judge: {criterion key: score}}; empty when no thesis has been scored yet
    thesis: dict[str, dict[str, dict[str, float]]]
    warnings: list[str] = field(default_factory=list)

    @property
    def weeks_done(self) -> int:
        """The latest week that has a reading from any team."""
        return max((week for readings in self.values.values() for week in readings), default=0)


# --- low-level helpers ---------------------------------------------------------


def _read_table(path: Path, required: set[str], problems: Problems) -> list[tuple[int, dict[str, str]]]:
    """Return (line number, row) pairs with tidy headers and trimmed cells."""
    try:
        text = path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        problems.error(
            f"{path.name} is not saved as UTF-8, so its letters cannot be read reliably. "
            'In Excel, choose "CSV UTF-8 (Comma delimited)" when saving.'
        )
        return []
    # Spreadsheets in some regional settings write semicolons or tabs between the columns.
    first_line = next((line for line in text.splitlines() if line.strip()), "")
    delimiter = ","
    if "," not in first_line:
        delimiter = ";" if ";" in first_line else "\t" if "\t" in first_line else ","
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter)
    header: list[str] | None = None
    rows: list[tuple[int, dict[str, str]]] = []
    try:
        for raw in reader:
            cells = [cell.strip() for cell in raw]
            if not any(cells):
                continue
            if header is None:
                header = [cell.lower().replace(" ", "_") for cell in cells]
                missing = sorted(required - set(header))
                if missing:
                    problems.error(
                        f"{path.name}: the first line must name the columns. Missing: {', '.join(missing)}. "
                        f"Found: {', '.join(header) or 'nothing'}."
                    )
                    return []
                continue
            cells += [""] * (len(header) - len(cells))
            rows.append((reader.line_num, dict(zip(header, cells))))
    except csv.Error as error:
        problems.error(f"{path.name} line {reader.line_num}: this line cannot be read as CSV ({error}).")
        return []
    if header is None:
        problems.error(f"{path.name} is empty. It needs a first line naming the columns: {', '.join(sorted(required))}.")
    return rows


_NUMBER = re.compile(r"[+-]?(\d{1,3}(,\d{3})+|\d+)(\.\d+)?")


def parse_number(text: str) -> float | None:
    """Accept 101250.5, 101,250.50, $101,250.50 and 25%. Anything else is None.

    Commas are accepted only as thousands separators. "101250,50" is refused
    rather than guessed at: read as a number it would be a hundred times too big.
    """
    cleaned = text.replace(" ", "").replace("\u00a0", "").replace("\u202f", "")
    cleaned = cleaned.removeprefix("$").removesuffix("%")
    if not _NUMBER.fullmatch(cleaned):
        return None
    return float(cleaned.replace(",", ""))


def _not_a_number(text: str, example: str) -> str:
    """The second half of a "not a number" message, with a hint when the cause is clear."""
    if re.fullmatch(r"[+-]?\d+,\d{1,2}", text.strip()):
        return f"uses a comma for the decimals. Use a full stop, as in {example}."
    return f"is not a number. Write it like {example}."


def _week_of(row: dict[str, str], config: Config, where: str, problems: Problems) -> int | None:
    """Work out the week a row belongs to, from its `week` or `date` column."""
    if row.get("week"):
        number = parse_number(row["week"])
        if number is None or number != int(number):
            problems.error(f"{where}: week {row['week']!r} is not a whole number.")
            return None
        week = int(number)
        if not 1 <= week <= config.weeks:
            problems.error(f"{where}: week {week} is outside the challenge, which runs for weeks 1 to {config.weeks}.")
            return None
        return week

    text = row.get("date", "")
    if not text:
        problems.error(f"{where}: the date is missing.")
        return None
    try:
        day = date.fromisoformat(text)
    except ValueError:
        problems.error(
            f"{where}: {text!r} is not a date this tool can read. Write dates as YYYY-MM-DD, for example "
            f"{config.valuation_dates[0].isoformat()}. In Excel, set the column to Text before typing them."
        )
        return None
    week = config.week_of(day)
    if week is None:
        nearest = min(config.valuation_dates, key=lambda candidate: abs((candidate - day).days))
        problems.error(
            f"{where}: {text} is not one of the weekly valuation dates. The closest one is "
            f"{nearest.isoformat()} (week {config.week_of(nearest)})."
        )
    return week


# --- the four files ------------------------------------------------------------


def read_teams(path: Path, config: Config, problems: Problems) -> list[Team]:
    if not path.is_file():
        problems.error(f"{path.name} was not found. It lists the teams: team_id, team_name, school, members.")
        return []
    teams: list[Team] = []
    first_seen: dict[str, int] = {}
    school_ids = {school.id for school in config.schools}
    for line, row in _read_table(path, {"team_id", "team_name", "school"}, problems):
        where = f"{path.name} line {line}"
        team_id = row["team_id"]
        if not team_id:
            problems.error(f"{where}: the team_id is missing.")
            continue
        if team_id in first_seen:
            problems.error(f"{where}: team_id {team_id!r} was already used on line {first_seen[team_id]}. Each team needs its own id.")
            continue
        first_seen[team_id] = line
        if not row["team_name"]:
            problems.error(f"{where}: team {team_id} has no team_name.")
        if row["school"] not in school_ids:
            problems.error(
                f"{where}: school {row['school']!r} is not in challenge.toml. "
                f"Known school ids: {', '.join(sorted(school_ids)) or 'none'}."
            )
        members = tuple(name.strip() for name in row.get("members", "").split(";") if name.strip())
        if config.team_size and "members" in row and len(members) != config.team_size:
            problems.error(
                f"{where}: team {team_id} lists {len(members)} member(s); teams have {config.team_size}. "
                "Separate names with a semicolon."
            )
        teams.append(Team(team_id=team_id, name=row["team_name"], school=row["school"], members=members))
    if not teams and not problems.errors:
        problems.error(f"{path.name} has no teams yet.")
    return teams


def read_values(path: Path, config: Config, team_ids: set[str], problems: Problems) -> dict[str, dict[int, float]]:
    values: dict[str, dict[int, float]] = {team_id: {} for team_id in team_ids}
    if not path.is_file():
        problems.error(f"{path.name} was not found. It holds one line per team per week: team_id, date, value.")
        return values
    rows = _read_table(path, {"team_id", "value"}, problems)
    if rows and "date" not in rows[0][1] and "week" not in rows[0][1]:
        problems.error(f"{path.name}: add a `date` column (YYYY-MM-DD) or a `week` column (1 to {config.weeks}).")
        return values
    first_seen: dict[tuple[str, int], int] = {}
    for line, row in rows:
        where = f"{path.name} line {line}"
        team_id = row["team_id"]
        if team_id not in team_ids:
            problems.error(f"{where}: team {team_id!r} is not in teams.csv.")
            continue
        week = _week_of(row, config, where, problems)
        value = parse_number(row["value"])
        if value is None:
            problems.error(f"{where}: value {row['value']!r} {_not_a_number(row['value'], '101250.50')}")
            continue
        if value <= 0:
            problems.error(f"{where}: value {row['value']} must be more than zero.")
            continue
        if week is None:
            continue
        if (team_id, week) in first_seen:
            problems.error(
                f"{where}: team {team_id} already has a value for week {week} "
                f"(line {first_seen[(team_id, week)]}). Keep one line per team per week."
            )
            continue
        first_seen[(team_id, week)] = line
        values[team_id][week] = value
    return values


def read_holdings(path: Path, config: Config, team_ids: set[str], problems: Problems) -> dict[str, dict[int, dict[str, float]]] | None:
    if not path.is_file():
        return None
    rows = _read_table(path, {"team_id", "ticker", "weight"}, problems)
    if rows and "date" not in rows[0][1] and "week" not in rows[0][1]:
        problems.error(f"{path.name}: add a `date` column (YYYY-MM-DD) or a `week` column (1 to {config.weeks}).")
        return None
    holdings: dict[str, dict[int, dict[str, float]]] = {}
    first_seen: dict[tuple[str, int, str], int] = {}
    for line, row in rows:
        where = f"{path.name} line {line}"
        team_id = row["team_id"]
        if team_id not in team_ids:
            problems.error(f"{where}: team {team_id!r} is not in teams.csv.")
            continue
        week = _week_of(row, config, where, problems)
        ticker = row["ticker"].upper()
        if not ticker:
            problems.error(f"{where}: the ticker is missing. Use CASH for uninvested cash.")
            continue
        weight = parse_number(row["weight"])
        if weight is None:
            problems.error(f"{where}: weight {row['weight']!r} {_not_a_number(row['weight'], '12.5')}")
            continue
        if not 0 <= weight <= 100:
            problems.error(f"{where}: weight {row['weight']} must be between 0 and 100 (percent of the portfolio).")
            continue
        if week is None:
            continue
        key = (team_id, week, ticker)
        if key in first_seen:
            problems.error(f"{where}: {ticker} is listed twice for team {team_id} in week {week} (first on line {first_seen[key]}).")
            continue
        first_seen[key] = line
        holdings.setdefault(team_id, {}).setdefault(week, {})[ticker] = weight

    for team_id in sorted(holdings):
        for week in sorted(holdings[team_id]):
            total = sum(holdings[team_id][week].values())
            if abs(total - 100.0) <= config.weights_tolerance:
                continue
            hint = " They look like fractions; write percentages that add up to 100." if 0.9 <= total <= 1.1 else ""
            problems.error(
                f"{path.name}: team {team_id}, week {week}: the weights add up to {total:.1f}%, "
                f"not 100% (allowed gap {config.weights_tolerance:g}).{hint} Include a CASH line for uninvested cash."
            )
    return holdings


def read_thesis(path: Path, config: Config, team_ids: set[str], problems: Problems) -> dict[str, dict[str, dict[str, float]]]:
    if not path.is_file():
        return {}
    keys = [criterion.key for criterion in config.criteria]
    rows = _read_table(path, {"team_id", "judge", *keys}, problems)
    scores: dict[str, dict[str, dict[str, float]]] = {}
    first_seen: dict[tuple[str, str], int] = {}
    for line, row in rows:
        where = f"{path.name} line {line}"
        team_id, judge = row["team_id"], row["judge"]
        if team_id not in team_ids:
            problems.error(f"{where}: team {team_id!r} is not in teams.csv.")
            continue
        if not judge:
            problems.error(f"{where}: the judge is missing.")
            continue
        if (team_id, judge) in first_seen:
            problems.error(f"{where}: {judge} already scored team {team_id} on line {first_seen[(team_id, judge)]}.")
            continue
        first_seen[(team_id, judge)] = line
        card: dict[str, float] = {}
        for key in keys:
            score = parse_number(row[key])
            if score is None:
                problems.error(f"{where}: {key} score {row[key]!r} {_not_a_number(row[key], '3.5')}")
            elif not config.thesis_min <= score <= config.thesis_max:
                problems.error(
                    f"{where}: {key} score {row[key]} is outside the scale "
                    f"{config.thesis_min:g} to {config.thesis_max:g}."
                )
            else:
                card[key] = score
        if len(card) == len(keys):
            scores.setdefault(team_id, {})[judge] = card
    return scores


def load_inputs(data_dir: Path) -> Inputs:
    """Read challenge.toml and every CSV in `data_dir`, or raise DataError listing every problem."""
    data_dir = Path(data_dir)
    if not data_dir.is_dir():
        raise DataError([
            f"The data folder {data_dir} does not exist. Run the command from the project folder, "
            "or point to the data with --data FOLDER."
        ])
    config = load_config(data_dir / "challenge.toml")
    problems = Problems()

    teams = read_teams(data_dir / "teams.csv", config, problems)
    team_ids = {team.team_id for team in teams}
    values = read_values(data_dir / "portfolio_values.csv", config, team_ids, problems)
    holdings = read_holdings(data_dir / "holdings.csv", config, team_ids, problems)
    thesis = read_thesis(data_dir / "thesis_scores.csv", config, team_ids, problems)

    # The invented sample must never be published as if it were real results.
    if not config.sample_data and any(SAMPLE_MEMBER.match(name) for team in teams for name in team.members):
        problems.error(
            "challenge.toml says sample_data = false, but teams.csv still lists the invented sample teams "
            '("Sample Student 01" and so on). Replace the sample files with real data, or set sample_data = true.'
        )
    problems.raise_if_any()

    weeks_done = max((week for readings in values.values() for week in readings), default=0)
    if weeks_done == 0:
        problems.warn("portfolio_values.csv has no readings yet, so every team is shown at its starting cash.")
    else:
        silent = sorted(team_id for team_id in team_ids if not values[team_id])
        if silent:
            problems.warn(f"No portfolio values at all for: {', '.join(silent)}.")
        have_latest = sum(1 for team_id in team_ids if weeks_done in values[team_id])
        if have_latest < len(team_ids):
            problems.warn(
                f"Week {weeks_done} has a value for {have_latest} of {len(team_ids)} teams. "
                "A team without one keeps last week's value and is marked as having missed the week."
            )
        for team in teams:
            previous = config.starting_cash
            for week in sorted(values[team.team_id]):
                value = values[team.team_id][week]
                change = value / previous - 1.0
                if abs(change) > SUSPECT_WEEKLY_CHANGE:
                    problems.warn(
                        f"portfolio_values.csv: team {team.team_id}, week {week}: {value:,.2f} is a change of "
                        f"{change * 100:+,.0f}% from {previous:,.2f}. Check for a typing slip."
                    )
                previous = value
    if holdings is None:
        problems.warn("holdings.csv is absent, so the position and cash rules were not checked.")
    elif weeks_done:
        for team in teams:
            missing = [week for week in range(1, weeks_done + 1) if week not in holdings.get(team.team_id, {})]
            if missing:
                problems.warn(
                    f"holdings.csv has nothing for team {team.team_id} in week(s) "
                    f"{', '.join(map(str, missing))}; the position rules were not checked there."
                )
    if thesis:
        unscored = sorted(team_ids - set(thesis))
        if unscored:
            problems.warn(f"No thesis scores for: {', '.join(unscored)}. They get no thesis points.")
        judge_counts = {len(cards) for cards in thesis.values()}
        if len(judge_counts) > 1:
            problems.warn("Teams were scored by different numbers of judges. Each team's average uses the judges it has.")
    else:
        problems.warn("No thesis scores yet, so the ranking is provisional and uses performance only.")

    return Inputs(config=config, teams=teams, values=values, holdings=holdings, thesis=thesis, warnings=problems.warnings)
