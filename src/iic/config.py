"""Read and check challenge.toml.

Every number in that file is a proposal the organisers can change. This module
turns it into one immutable `Config` and reports every problem it finds in
plain language, with the name of the setting to fix.
"""

from __future__ import annotations

import difflib
import tomllib
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path

from iic.errors import DataError, Problems

STATUSES = ("proposal", "running", "finished")
THESIS_SCALES = ("percentile", "rubric")
COMPONENTS = ("risk_adjusted", "total_return", "thesis")

# Every setting this tool reads, by section. Anything else in challenge.toml is
# reported, because a mistyped name would otherwise switch a rule off in silence.
KNOWN_SETTINGS: dict[str, tuple[str, ...]] = {
    "": ("challenge", "schools", "scoring", "thesis", "rules", "penalties", "site"),
    "challenge": (
        "name", "name_ar", "status", "sample_data", "start_date", "dates_confirmed", "weeks",
        "valuation_dates", "team_size", "starting_cash", "currency", "platform", "show_members",
    ),
    "schools": ("id", "name", "name_ar", "city", "city_ar"),
    "scoring": ("risk_free_rate", "min_weeks_for_sharpe", "weights"),
    "thesis": ("scale", "min_score", "max_score", "judge_spread_alert", "criteria"),
    "thesis.criteria": ("key", "label", "label_ar", "weight"),
    "rules": (
        "grace_weeks", "max_position_weight", "drift_allowance", "min_holdings",
        "max_cash_weight", "max_cash_weeks", "weights_tolerance",
    ),
    "penalties": ("position_cap", "min_holdings", "idle_cash", "missing_week", "max_total"),
    "site": ("repo_url", "author", "author_ar", "author_url", "worked_example", "house_rules"),
}


@dataclass(frozen=True)
class School:
    id: str
    name: str
    name_ar: str = ""
    city: str = ""
    city_ar: str = ""


@dataclass(frozen=True)
class Criterion:
    key: str
    label: str
    label_ar: str = ""
    weight: float = 1.0


@dataclass(frozen=True)
class Config:
    # challenge
    name: str
    name_ar: str
    status: str
    sample_data: bool
    start_date: date
    dates_confirmed: bool
    weeks: int
    team_size: int
    starting_cash: float
    currency: str
    platform: str
    show_members: bool
    valuation_dates: tuple[date, ...]
    schools: tuple[School, ...]
    # scoring
    risk_free_rate: float
    min_weeks_for_sharpe: int
    weights: dict[str, float]
    # thesis
    thesis_scale: str
    thesis_min: float
    thesis_max: float
    judge_spread_alert: float
    criteria: tuple[Criterion, ...]
    # rules (None or 0 switches a rule off)
    grace_weeks: int
    max_position_weight: float | None
    drift_allowance: float
    min_holdings: int
    max_cash_weight: float | None
    max_cash_weeks: int
    weights_tolerance: float
    # penalties, in points taken off the composite score
    penalty_position_cap: float
    penalty_min_holdings: float
    penalty_idle_cash: float
    penalty_missing_week: float
    penalty_max_total: float
    # site
    repo_url: str = ""
    author: str = ""
    author_ar: str = ""
    author_url: str = ""
    show_example: bool = True
    example_steady: str = ""
    example_volatile: str = ""
    house_rules: tuple[dict[str, str], ...] = field(default_factory=tuple)

    def school(self, school_id: str) -> School | None:
        return next((school for school in self.schools if school.id == school_id), None)

    def week_of(self, day: date) -> int | None:
        """Week number (1-based) of a valuation date, or None if it is not one."""
        try:
            return self.valuation_dates.index(day) + 1
        except ValueError:
            return None


def _as_date(value: object) -> date | None:
    if isinstance(value, datetime):
        return value.date()  # a date-time in the file would never match a plain date in the CSVs
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        try:
            return date.fromisoformat(value.strip())
        except ValueError:
            return None
    return None


def _number(table: dict, key: str, where: str, problems: Problems, *, default: float | None = None,
            minimum: float | None = None, maximum: float | None = None, required: bool = False) -> float | None:
    if key not in table:
        if required:
            problems.error(f"challenge.toml: [{where}] needs a `{key}` setting.")
        return default
    value = table[key]
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        problems.error(f"challenge.toml: [{where}] {key} = {value!r} is not a number.")
        return default
    if minimum is not None and value < minimum:
        problems.error(f"challenge.toml: [{where}] {key} = {value} is too small; the minimum is {minimum}.")
    if maximum is not None and value > maximum:
        problems.error(f"challenge.toml: [{where}] {key} = {value} is too large; the maximum is {maximum}.")
    return float(value)


def _whole(table: dict, key: str, where: str, problems: Problems, *, default: int,
           minimum: int | None = None, required: bool = False) -> int:
    """A setting that counts something (weeks, students, stocks), so 2.5 is a mistake."""
    value = _number(table, key, where, problems, default=float(default), minimum=minimum, required=required)
    if value is None:
        return default
    if value != int(value):
        problems.error(f"challenge.toml: [{where}] {key} = {value:g} must be a whole number.")
    return int(value)


def _flag(table: dict, key: str, where: str, problems: Problems, *, default: bool = False) -> bool:
    """A true/false setting. "false" in quotes is text, not a switch, so it is reported."""
    value = table.get(key, default)
    if not isinstance(value, bool):
        problems.error(f"challenge.toml: [{where}] {key} = {value!r} must be true or false, without quotes.")
        return default
    return value


def _table(raw: dict, key: str, problems: Problems) -> dict:
    """A [section] of the file, or an empty one when it is missing or not a section."""
    value = raw.get(key)
    if value is None:
        return {}
    if not isinstance(value, dict):
        problems.error(f"challenge.toml: `{key}` must be a section written as [{key}], not a single value.")
        return {}
    return value


def _entries(raw: dict, key: str, where: str, problems: Problems) -> list[dict]:
    """A list of [[sections]], skipping (and reporting) anything that is not one."""
    value = raw.get(key)
    if value is None:
        return []
    if not isinstance(value, list) or not all(isinstance(item, dict) for item in value):
        problems.error(f"challenge.toml: `{where}` must be a list of sections written as [[{where}]].")
        return []
    return value


def _check_names(table: dict, section: str, problems: Problems) -> None:
    """Report settings this tool does not read, with the closest known name."""
    known = KNOWN_SETTINGS[section]
    where = f"[{section}]" if section else "the top level"
    for name in table:
        if name in known:
            continue
        close = difflib.get_close_matches(str(name), known, n=1)
        hint = f" Did you mean `{close[0]}`?" if close else f" The settings there are: {', '.join(known)}."
        problems.error(f"challenge.toml: {where} has a setting this tool does not know: `{name}`.{hint}")


def parse_config(raw: dict) -> Config:
    """Build a Config from parsed TOML, raising DataError with every problem found."""
    problems = Problems()
    challenge = _table(raw, "challenge", problems)
    scoring = _table(raw, "scoring", problems)
    thesis = _table(raw, "thesis", problems)
    rules = _table(raw, "rules", problems)
    penalties = _table(raw, "penalties", problems)
    site = _table(raw, "site", problems)

    _check_names(raw, "", problems)
    for section, table in (("challenge", challenge), ("scoring", scoring), ("thesis", thesis),
                           ("rules", rules), ("penalties", penalties), ("site", site)):
        _check_names(table, section, problems)

    if not challenge:
        problems.error("challenge.toml: the [challenge] section is missing.")

    name = str(challenge.get("name") or "").strip()
    if challenge and not name:
        problems.error("challenge.toml: [challenge] needs a `name`.")

    status = str(challenge.get("status", "proposal")).strip().lower()
    if status not in STATUSES:
        problems.error(
            f"challenge.toml: [challenge] status = {status!r} is not recognised. "
            f"Use one of: {', '.join(STATUSES)}."
        )

    sample_data = _flag(challenge, "sample_data", "challenge", problems)
    dates_confirmed = _flag(challenge, "dates_confirmed", "challenge", problems)
    show_members = _flag(challenge, "show_members", "challenge", problems)

    start = _as_date(challenge.get("start_date"))
    if challenge and start is None:
        problems.error("challenge.toml: [challenge] start_date must be a date written as YYYY-MM-DD.")

    weeks = _whole(challenge, "weeks", "challenge", problems, default=0, minimum=1, required=bool(challenge))
    team_size = _whole(challenge, "team_size", "challenge", problems, default=2, minimum=0)
    starting_cash = _number(challenge, "starting_cash", "challenge", problems, default=None, required=bool(challenge))
    if starting_cash is not None and starting_cash <= 0:
        problems.error("challenge.toml: [challenge] starting_cash must be more than zero.")
    starting_cash = starting_cash or 0.0

    # Valuation dates: weekly from the start date unless listed explicitly.
    valuation_dates: tuple[date, ...] = ()
    if "valuation_dates" in challenge:
        entered = challenge["valuation_dates"]
        listed = [_as_date(item) for item in entered] if isinstance(entered, list) else [None]
        if any(item is None for item in listed):
            problems.error("challenge.toml: [challenge] valuation_dates must all be dates written as YYYY-MM-DD.")
        else:
            valuation_dates = tuple(listed)  # type: ignore[arg-type]
            if weeks and len(valuation_dates) != weeks:
                problems.error(
                    f"challenge.toml: [challenge] valuation_dates lists {len(valuation_dates)} dates "
                    f"but weeks = {weeks}. They must match."
                )
            if any(later <= earlier for earlier, later in zip(valuation_dates, valuation_dates[1:])):
                problems.error("challenge.toml: [challenge] valuation_dates must be in order, with no repeats.")
            if start and valuation_dates and valuation_dates[0] <= start:
                problems.error("challenge.toml: [challenge] the first valuation date must come after start_date.")
    elif start and weeks:
        valuation_dates = tuple(start + timedelta(days=7 * week) for week in range(1, weeks + 1))

    # Schools
    schools: list[School] = []
    seen_ids: set[str] = set()
    for index, entry in enumerate(_entries(raw, "schools", "schools", problems), start=1):
        _check_names(entry, "schools", problems)
        school_id = str(entry.get("id") or "").strip()
        school_name = str(entry.get("name") or "").strip()
        if not school_id or not school_name:
            problems.error(f"challenge.toml: school number {index} needs both an `id` and a `name`.")
            continue
        if school_id in seen_ids:
            problems.error(f"challenge.toml: school id {school_id!r} is used twice.")
            continue
        seen_ids.add(school_id)
        schools.append(School(
            id=school_id,
            name=school_name,
            name_ar=str(entry.get("name_ar") or "").strip(),
            city=str(entry.get("city") or "").strip(),
            city_ar=str(entry.get("city_ar") or "").strip(),
        ))
    if not schools:
        problems.error("challenge.toml: list at least one school under [[schools]].")

    # Scoring
    risk_free = _number(scoring, "risk_free_rate", "scoring", problems, default=0.0, minimum=-0.05, maximum=1.0) or 0.0
    min_weeks = _whole(scoring, "min_weeks_for_sharpe", "scoring", problems, default=4, minimum=2)
    raw_weights = _table(scoring, "weights", problems)
    weights: dict[str, float] = {}
    for component in COMPONENTS:
        value = _number(raw_weights, component, "scoring.weights", problems, default=None, minimum=0.0, maximum=1.0, required=True)
        weights[component] = value if value is not None else 0.0
    unknown = sorted(set(raw_weights) - set(COMPONENTS))
    if unknown:
        problems.error(
            f"challenge.toml: [scoring.weights] has settings that are not used: {', '.join(unknown)}. "
            f"The three parts are {', '.join(COMPONENTS)}."
        )
    total_weight = sum(weights.values())
    if raw_weights and abs(total_weight - 1.0) > 1e-6:
        problems.error(
            f"challenge.toml: the scoring weights add up to {total_weight:g}; they must add up to 1."
        )

    # Thesis
    thesis_scale = str(thesis.get("scale", "percentile")).strip().lower()
    if thesis_scale not in THESIS_SCALES:
        problems.error(
            f"challenge.toml: [thesis] scale = {thesis_scale!r} is not recognised. "
            f"Use one of: {', '.join(THESIS_SCALES)}."
        )
    thesis_min = _number(thesis, "min_score", "thesis", problems, default=1.0) or 0.0
    thesis_max = _number(thesis, "max_score", "thesis", problems, default=5.0) or 0.0
    if thesis_max <= thesis_min:
        problems.error("challenge.toml: [thesis] max_score must be higher than min_score.")
    spread_alert = _number(thesis, "judge_spread_alert", "thesis", problems, default=25.0, minimum=0.0, maximum=100.0) or 0.0
    criteria: list[Criterion] = []
    seen_keys: set[str] = set()
    for index, entry in enumerate(_entries(thesis, "criteria", "thesis.criteria", problems), start=1):
        _check_names(entry, "thesis.criteria", problems)
        key = str(entry.get("key") or "").strip().lower()
        label = str(entry.get("label") or "").strip()
        if not key or not label:
            problems.error(f"challenge.toml: thesis criterion number {index} needs both a `key` and a `label`.")
            continue
        if key in seen_keys or key in ("team_id", "judge"):
            problems.error(f"challenge.toml: thesis criterion key {key!r} is repeated or reserved.")
            continue
        seen_keys.add(key)
        weight = entry.get("weight", 1)
        if isinstance(weight, bool) or not isinstance(weight, (int, float)) or weight <= 0:
            problems.error(f"challenge.toml: thesis criterion {key!r} needs a weight above zero.")
            weight = 1
        criteria.append(Criterion(key=key, label=label, label_ar=str(entry.get("label_ar") or "").strip(), weight=float(weight)))
    if not criteria:
        problems.error("challenge.toml: list at least one thesis criterion under [[thesis.criteria]].")

    # Rules
    grace_weeks = _whole(rules, "grace_weeks", "rules", problems, default=0, minimum=0)
    max_position = _number(rules, "max_position_weight", "rules", problems, default=None, minimum=1.0, maximum=100.0)
    drift = _number(rules, "drift_allowance", "rules", problems, default=0.0, minimum=0.0, maximum=50.0) or 0.0
    min_holdings = _whole(rules, "min_holdings", "rules", problems, default=0, minimum=0)
    max_cash = _number(rules, "max_cash_weight", "rules", problems, default=None, minimum=0.0, maximum=100.0)
    max_cash_weeks = _whole(rules, "max_cash_weeks", "rules", problems, default=0, minimum=0)
    tolerance = _number(rules, "weights_tolerance", "rules", problems, default=1.0, minimum=0.0, maximum=10.0) or 0.0

    # Penalties. Read here, before the problems are raised, so a bad value is reported too.
    def penalty(key: str, default: float) -> float:
        return _number(penalties, key, "penalties", problems, default=default, minimum=0.0, maximum=100.0) or 0.0

    penalty_position_cap = penalty("position_cap", 2.0)
    penalty_min_holdings = penalty("min_holdings", 2.0)
    penalty_idle_cash = penalty("idle_cash", 1.0)
    penalty_missing_week = penalty("missing_week", 1.0)
    penalty_max_total = penalty("max_total", 15.0)

    # The worked example names two teams. `worked_example = false` leaves it off the page.
    worked = site.get("worked_example", {})
    show_example = worked is not False
    if not isinstance(worked, dict):
        if not isinstance(worked, bool):
            problems.error(
                "challenge.toml: [site] worked_example must name two teams, as in "
                '{ steady = "T01", volatile = "T02" }, or be false to leave the example out.'
            )
        worked = {}
    house_rules = []
    listed_rules = site.get("house_rules") or []
    if not isinstance(listed_rules, list):
        problems.error("challenge.toml: [site] house_rules must be a list written as [[site.house_rules]].")
        listed_rules = []
    for entry in listed_rules:
        if isinstance(entry, dict) and str(entry.get("en") or "").strip():
            house_rules.append({"en": str(entry["en"]).strip(), "ar": str(entry.get("ar") or "").strip()})
        elif isinstance(entry, str) and entry.strip():
            house_rules.append({"en": entry.strip(), "ar": ""})

    if problems.errors:
        raise DataError(problems.errors)

    return Config(
        name=name,
        name_ar=str(challenge.get("name_ar") or "").strip(),
        status=status,
        sample_data=sample_data,
        start_date=start,  # type: ignore[arg-type]
        dates_confirmed=dates_confirmed,
        weeks=weeks,
        team_size=team_size,
        starting_cash=starting_cash,
        currency=str(challenge.get("currency") or "USD").strip().upper(),
        platform=str(challenge.get("platform") or "").strip(),
        show_members=show_members,
        valuation_dates=valuation_dates,
        schools=tuple(schools),
        risk_free_rate=risk_free,
        min_weeks_for_sharpe=min_weeks,
        weights=weights,
        thesis_scale=thesis_scale,
        thesis_min=thesis_min,
        thesis_max=thesis_max,
        judge_spread_alert=spread_alert,
        criteria=tuple(criteria),
        grace_weeks=grace_weeks,
        max_position_weight=max_position,
        drift_allowance=drift,
        min_holdings=min_holdings,
        max_cash_weight=max_cash,
        max_cash_weeks=max_cash_weeks,
        weights_tolerance=tolerance,
        penalty_position_cap=penalty_position_cap,
        penalty_min_holdings=penalty_min_holdings,
        penalty_idle_cash=penalty_idle_cash,
        penalty_missing_week=penalty_missing_week,
        penalty_max_total=penalty_max_total,
        repo_url=str(site.get("repo_url") or "").strip(),
        author=str(site.get("author") or "").strip(),
        author_ar=str(site.get("author_ar") or "").strip(),
        author_url=str(site.get("author_url") or "").strip(),
        show_example=show_example,
        example_steady=str(worked.get("steady") or "").strip(),
        example_volatile=str(worked.get("volatile") or "").strip(),
        house_rules=tuple(house_rules),
    )


def load_config(path: Path) -> Config:
    """Read challenge.toml from disk."""
    if not path.is_file():
        raise DataError([f"{path.name} was not found in {path.parent}. It holds the challenge settings."])
    try:
        raw = tomllib.loads(path.read_text(encoding="utf-8-sig"))
    except tomllib.TOMLDecodeError as error:
        raise DataError([f"{path.name} could not be read: {error}. Check for a missing quote or bracket."]) from error
    return parse_config(raw)
