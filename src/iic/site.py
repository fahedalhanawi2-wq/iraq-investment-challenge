"""Render the leaderboard page and the JSON file that goes with it.

The page is one static HTML file. Every piece of interface text carries a
data-i18n key, so the daad script can switch it between English and Arabic; the
English is also written into the markup, so the page reads correctly before any
script runs. Numbers are formatted once, in Western digits, and kept
left-to-right inside Arabic sentences. Team names are shown exactly as entered.

Nothing here reads the clock, so the same data always gives the same files.
"""

from __future__ import annotations

import copy
import html
import json
import math
import re
from pathlib import Path
from urllib.parse import quote

from iic.config import COMPONENTS, Config
from iic.scoring import Leaderboard, TeamResult, to_dict

LANGUAGES = ("en", "ar")
MESSAGES_FILE = Path(__file__).with_name("assets") / "messages.json"

MINUS = "−"
LRI, PDI = "⁦", "⁩"          # left-to-right isolate ... pop directional isolate
LIST_JOIN = {"en": ", ", "ar": "، "}
CURRENCY_SIGNS = {"USD": "$", "EUR": "€", "GBP": "£"}
SAFE_ID = re.compile(r"[A-Za-z0-9_-]+")

#: Leaderboard columns, in order. `sort` is the default direction when a column is first chosen.
COLUMNS = (
    ("rank", "asc"), ("team", "asc"), ("school", "asc"), ("score", "desc"), ("return", "desc"),
    ("sharpe", "desc"), ("drawdown", "asc"), ("thesis", "desc"), ("trend", None), ("flags", "desc"),
)
#: The measures a narrow screen can show in its one spare column.
METRICS = ("return", "sharpe", "drawdown", "thesis")
COSTLY_FLAGS = ("missing_week", "position_cap", "min_holdings", "idle_cash")


# --- formatting ------------------------------------------------------------------


def esc(value: object) -> str:
    return html.escape(str(value), quote=True)


def ltr(text: str) -> str:
    """Wrap a number so its sign and percent mark keep their places inside Arabic text."""
    return f"{LRI}{text}{PDI}"


def number(value: float, places: int = 1) -> str:
    text = f"{value:,.{places}f}"
    if float(text.replace(",", "")) == 0:
        text = text.lstrip("-")
    return text.replace("-", MINUS)


def signed_percent(value: float, places: int = 1) -> str:
    text = f"{value * 100:+,.{places}f}"
    if float(text.replace(",", "")) == 0:
        return f"{text[1:]}%"
    return text.replace("-", MINUS) + "%"


def percent(value: float, places: int = 1) -> str:
    return number(value * 100, places) + "%"


def trim(value: float) -> str:
    """25.0 -> 25, 2.5 -> 2.5: settings as the organiser typed them."""
    return f"{value:g}".replace("-", MINUS)


def count_of(value: float) -> int | float:
    """A number for plural rules: whole numbers as integers."""
    return int(value) if value == int(value) else value


def money(value: float, currency: str) -> str:
    amount = number(value, 0)
    sign = CURRENCY_SIGNS.get(currency)
    return f"{sign}{amount}" if sign else f"{currency} {amount}"


def nice_scale(low: float, high: float, target: int = 4) -> tuple[float, float, float]:
    """(bottom, top, step): round tick values that cover low..high."""
    if high - low < 1e-9:
        low, high = low * 0.95, high * 1.05
    raw = (high - low) / target
    magnitude = 10 ** math.floor(math.log10(raw))
    step = next(m * magnitude for m in (1, 2, 2.5, 5, 10) if m * magnitude >= raw - 1e-12)
    return math.floor(low / step + 1e-9) * step, math.ceil(high / step - 1e-9) * step, step


# --- translation, with the same rules as the daad script --------------------------


def plural_category(lang: str, count: float) -> str:
    """The CLDR plural category of a number, for the two languages the page ships."""
    if lang == "ar":
        if count != int(count):
            return "other"
        whole = abs(int(count))
        if whole <= 2:
            return ("zero", "one", "two")[whole]
        if 3 <= whole % 100 <= 10:
            return "few"
        return "many" if whole % 100 >= 11 else "other"
    return "one" if count == 1 else "other"


def lookup(messages: dict, key: str) -> object:
    node: object = messages
    for part in key.split("."):
        if not isinstance(node, dict) or part not in node:
            return None
        node = node[part]
    return node


def translate(messages: dict, lang: str, key: str, values: dict | None = None) -> str:
    """Resolve a key the way daad.t() does: plural forms by `count`, then {placeholders}."""
    message = lookup(messages[lang], key)
    if message is None:
        message = lookup(messages["en"], key)
    if message is None:
        raise KeyError(f"No message for {key!r}")
    values = values or {}
    if isinstance(message, dict):
        count = values.get("count")
        if not isinstance(count, (int, float)) or isinstance(count, bool):
            raise KeyError(f"{key!r} has plural forms and needs a numeric count")
        exact = f"={count_of(count)}"
        message = message.get(exact) or message.get(plural_category(lang, count)) or message["other"]

    def fill(match: re.Match) -> str:
        name = match.group(1)
        if name not in values:
            raise KeyError(f"{key!r} needs a value for {{{name}}}")
        value = values[name]
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return f"{value:,}" if value == int(value) else f"{value:,.3f}".rstrip("0").rstrip(".")
        return str(value)

    return re.sub(r"\{(\w+)\}", fill, str(message))


class Page:
    """Builds the markup and collects the messages the page ships with."""

    def __init__(self, board: Leaderboard, messages: dict):
        self.board = board
        self.config: Config = board.config
        self.messages = copy.deepcopy(messages)
        for lang in LANGUAGES:
            self.messages[lang]["d"] = {}
        self.teams = len(board.teams)
        self.currency = self.config.currency
        ids = [team.team_id for team in board.teams]
        plain = all(SAFE_ID.fullmatch(team_id) for team_id in ids)
        self.dom_ids = {team_id: (team_id if plain else f"n{index}") for index, team_id in enumerate(ids, start=1)}
        low, high = board.value_low, board.value_high
        self.scale = nice_scale(low, high)
        self._derive()

    # -- messages --

    def t(self, key: str, values: dict | None = None, lang: str = "en") -> str:
        return translate(self.messages, lang, key, values)

    def define(self, name: str, en: str, ar: str = "") -> str:
        """Add a message whose wording comes from the data (a school, a criterion) and return its key."""
        node_en, node_ar = self.messages["en"]["d"], self.messages["ar"]["d"]
        *path, leaf = name.split(".")
        for part in path:
            node_en, node_ar = node_en.setdefault(part, {}), node_ar.setdefault(part, {})
        node_en[leaf], node_ar[leaf] = en, ar or en
        return f"d.{name}"

    def define_from(self, name: str, key: str, values: dict[str, dict] | None = None) -> str:
        """Like define(), from a template whose values differ by language."""
        values = values or {}
        return self.define(name, *(self.t(key, values.get(lang, values.get("en")), lang) for lang in LANGUAGES))

    def _derive(self) -> None:
        config, board = self.config, self.board
        self.define("name", config.name, config.name_ar)
        names = {"en": {"name": config.name}, "ar": {"name": config.name_ar or config.name}}
        self.define_from("title", "meta.title_sample" if config.sample_data else "meta.title", names)
        self.define("built", *(f"{self.t('footer.built', lang=lang)} {author}" for lang, author in
                               (("en", config.author), ("ar", config.author_ar or config.author))))
        for school in config.schools:
            self.define(f"school.{school.id}", school.name, school.name_ar)
        places = {
            "en": [school.city or school.name for school in config.schools],
            "ar": [school.city_ar or school.city or school.name_ar or school.name for school in config.schools],
        }
        self.define_from("schools", "facts.schools_value", {
            lang: {"count": len(config.schools), "places": LIST_JOIN[lang].join(dict.fromkeys(places[lang]))}
            for lang in LANGUAGES
        })
        for criterion in config.criteria:
            self.define(f"criterion.{criterion.key}", criterion.label, criterion.label_ar)
        self.define_from("thesis_body", "scoring.body.thesis", {
            "en": {"criteria": LIST_JOIN["en"].join(criterion.label.lower() for criterion in config.criteria)},
            "ar": {"criteria": LIST_JOIN["ar"].join(criterion.label_ar or criterion.label for criterion in config.criteria)},
        })
        for index, rule in enumerate(config.house_rules):
            self.define(f"house.{index}", rule["en"], rule["ar"])
        if board.pending:
            self.define_from("provisional", "standings.provisional", {
                "en": {"parts": LIST_JOIN["en"].join(self.t(f"part.{name}").lower() for name in board.pending)},
                "ar": {"parts": LIST_JOIN["ar"].join(self.t(f"part.{name}", lang="ar") for name in board.pending)},
            })

    # -- elements --

    def el(self, tag: str, key: str, values: dict | None = None, cls: str = "", **attrs: object) -> str:
        """An element whose text daad keeps translated. The English text is written in as well."""
        parts = [f"<{tag}"]
        if cls:
            parts.append(f' class="{cls}"')
        for name, value in attrs.items():
            parts.append(f' {name.rstrip("_").replace("_", "-")}="{esc(value)}"')
        parts.append(f' data-i18n="{esc(key)}"{self.values_attr(values)}>')
        parts.append(text_of(self.t(key, values)))
        parts.append(f"</{tag}>")
        return "".join(parts)

    @staticmethod
    def values_attr(values: dict | None) -> str:
        if not values:
            return ""
        packed = json.dumps(values, ensure_ascii=False, separators=(",", ":"))
        packed = packed.replace(LRI, "\\u2066").replace(PDI, "\\u2069")
        return f' data-i18n-vars="{esc(packed)}"'

    def label(self, attribute: str, key: str, values: dict | None = None) -> str:
        """A translated attribute, such as aria-label."""
        return (f' {attribute}="{esc(strip_isolates(self.t(key, values)))}" '
                f'data-i18n-attr="{attribute}:{esc(key)}"{self.values_attr(values)}')

    def money(self, value: float) -> str:
        return money(value, self.currency)

    def school_key(self, school_id: str) -> str:
        return f"d.school.{school_id}"


def text_of(text: str) -> str:
    """Escape text for the page, writing the invisible direction marks as visible references."""
    return esc(text).replace(LRI, "&#x2066;").replace(PDI, "&#x2069;")


def strip_isolates(text: str) -> str:
    return text.replace(LRI, "").replace(PDI, "")


def num(text: str, cls: str = "", tag: str = "span") -> str:
    """A number on its own: Western digits, left to right, in the figures face."""
    return f'<{tag} class="num{" " + cls if cls else ""}">{esc(text)}</{tag}>'


# --- charts ----------------------------------------------------------------------


def sparkline(values: list[float], bottom: float, top: float, start: float, cls: str = "spark") -> str:
    """A word-sized line of the portfolio value. Every row shares one scale, so a bumpy ride looks bumpy."""
    width, height, pad = 120, 32, 4
    span = (top - bottom) or 1.0
    steps = max(len(values) - 1, 1)

    def x(index: int) -> float:
        return pad + (width - 2 * pad) * index / steps

    def y(value: float) -> float:
        return pad + (height - 2 * pad) * (1 - (value - bottom) / span)

    points = " ".join(f"{x(index):.1f},{y(value):.1f}" for index, value in enumerate(values))
    return (
        f'<svg class="{cls}" viewBox="0 0 {width} {height}" width="{width}" height="{height}" '
        'aria-hidden="true" focusable="false">'
        f'<line class="spark-base" x1="0" x2="{width}" y1="{y(start):.1f}" y2="{y(start):.1f}"/>'
        + (f'<polyline class="spark-line" points="{points}"/>' if len(values) > 1 else "")
        + f'<circle class="spark-dot" cx="{x(len(values) - 1):.1f}" cy="{y(values[-1]):.1f}" r="3.25"/></svg>'
    )


def line_chart(page: Page, series: list[dict], aria_key: str, direct: bool = False) -> str:
    """A line chart of weekly values on the scale every chart on the page shares.

    series: [{"cls": "s-a", "values": [...], "name": "Team"} or {..., "key": "legend.median"}].
    The lines are stretched to the box with their stroke width kept, and every label is
    ordinary HTML positioned over the plot, so the chart stays sharp at any width.
    """
    bottom, top, step = page.scale
    span = top - bottom
    weeks = len(series[0]["values"]) - 1

    def x(index: int) -> float:
        return 100 * index / max(weeks, 1)

    def y(value: float) -> float:
        return 100 * (1 - (value - bottom) / span)

    start = page.config.starting_cash
    grid, y_labels = [], []
    ticks = int(round(span / step))
    for index in range(ticks + 1):
        value = bottom + index * step
        grid.append(f'<line class="grid" x1="0" x2="100" y1="{y(value):.2f}" y2="{y(value):.2f}"/>')
        y_labels.append(f'<span class="chart-y num" style="top:{y(value):.2f}%">{esc(number(value, 0))}</span>')
    grid.append(f'<line class="grid grid-start" x1="0" x2="100" y1="{y(start):.2f}" y2="{y(start):.2f}"/>')

    lines, dots, ends = [], [], []
    for item in series:
        points = " ".join(f"{x(index):.2f},{y(value):.2f}" for index, value in enumerate(item["values"]))
        lines.append(f'<polyline class="line {item["cls"]}" points="{points}"/>')
        if item.get("dot", True):
            dots.append(f'<span class="chart-dot {item["cls"]}" style="left:100%;top:{y(item["values"][-1]):.2f}%"></span>')
        ends.append(y(item["values"][-1]))
    labels = []
    if direct and len(series) == 2 and abs(ends[0] - ends[1]) >= 9:   # far enough apart not to collide
        for item, end in zip(series, ends):
            labels.append(f'<span class="chart-end" style="top:{end:.2f}%"><bdi>{esc(item["name"])}</bdi></span>')

    every = 1 if weeks <= 6 else 2 if weeks <= 14 else 5
    x_labels = [
        f'<span class="chart-x num" style="left:{x(index):.2f}%">{index}</span>'
        for index in range(0, weeks + 1) if index % every == 0 or index == weeks
    ]
    payload = json.dumps(
        [{"cls": item["cls"], "values": [round(value, 2) for value in item["values"]],
          **({"key": item["key"]} if "key" in item else {"name": item["name"]})} for item in series],
        ensure_ascii=False, separators=(",", ":"),
    )
    sign = CURRENCY_SIGNS.get(page.currency, "")
    return (
        f'<div class="chart{" chart-direct" if labels else ""}" data-series="{esc(payload)}" data-sign="{esc(sign)}">'
        f'<div class="chart-plot" role="img"{page.label("aria-label", aria_key)}>'
        '<svg class="chart-svg" viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true" focusable="false">'
        + "".join(grid) + "".join(lines) + "</svg>" + "".join(dots) + "".join(labels) + "".join(y_labels)
        + '</div><div class="chart-axis" aria-hidden="true">' + "".join(x_labels)
        + page.el("span", "table.week", cls="chart-axis-title") + "</div></div>"
    )


def legend(page: Page, series: list[dict]) -> str:
    items = []
    for item in series:
        name = page.el("span", item["key"]) if "key" in item else f'<bdi>{esc(item["name"])}</bdi>'
        items.append(f'<li><span class="key {item["cls"]}" aria-hidden="true"></span>{name}</li>')
    return '<ul class="chart-legend">' + "".join(items) + "</ul>"


# --- the page, section by section -------------------------------------------------


def favicon() -> str:
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32">'
        '<rect width="32" height="32" rx="6" fill="#f5b921"/>'
        '<path d="M6 22l7-8 5 5 8-10" fill="none" stroke="#1b2f8f" stroke-width="3.5" '
        'stroke-linecap="round" stroke-linejoin="round"/></svg>'
    )
    return "data:image/svg+xml," + quote(svg, safe="/:=' ")


def head(page: Page) -> str:
    config = page.config
    description = ("meta.description_sample" if config.sample_data
                   else "meta.description_proposal" if config.status == "proposal" else "meta.description")
    title = page.t("d.title")
    return (
        '<!DOCTYPE html>\n<html lang="en" dir="ltr" class="daad-cloak">\n<head>\n'
        '<meta charset="utf-8">\n<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f'{page.el("title", "d.title")}\n'
        f'<meta name="description" content="{esc(page.t(description))}" data-i18n-attr="content:{description}">\n'
        '<meta name="color-scheme" content="light">\n'
        f'<meta property="og:title" content="{esc(title)}">\n'
        f'<meta property="og:description" content="{esc(page.t(description))}">\n'
        '<meta property="og:type" content="website">\n'
        f'<link rel="icon" href="{esc(favicon())}">\n'
        '<link rel="preload" href="assets/fonts/readex-pro-latin-400-normal.woff2" as="font" type="font/woff2" crossorigin>\n'
        '<link rel="stylesheet" href="assets/site.css">\n'
        "<noscript><style>html.daad-cloak body{visibility:visible;animation:none}"
        ".needs-js{display:none!important}</style></noscript>\n"
        "</head>\n"
    )


def notice(page: Page) -> str:
    if not page.config.sample_data:
        return ""
    return (
        '<p class="notice" role="note"><span class="wrap">'
        + page.el("strong", "notice.sample.title") + " " + page.el("span", "notice.sample.body")
        + "</span></p>\n"
    )


def fact(page: Page, label_key: str, value: str) -> str:
    return f'<div class="fact">{page.el("dt", label_key)}<dd>{value}</dd></div>'


def top(page: Page) -> str:
    config, board = page.config, page.board
    proposal = config.status == "proposal"
    if proposal:
        status = page.el("span", "status.proposal")
    elif config.status == "finished":
        status = page.el("span", "status.finished")
    else:
        status = page.el("span", "status.running", {"week": str(board.weeks_done), "weeks": str(config.weeks)})
    if config.dates_confirmed and config.valuation_dates:
        first, last = config.start_date, config.valuation_dates[-1]
        dates = page.el(
            "span", "facts.dates_range", {"start": long_date(first), "end": long_date(last)},
            data_dates=f"{first.isoformat()},{last.isoformat()}",
        )
    else:
        dates = page.el("span", "facts.dates_tbc")
    facts = [
        fact(page, "facts.status", status),
        fact(page, "facts.schools", page.el("span", "d.schools")),
    ]
    if config.team_size:
        facts.append(fact(page, "facts.team", page.el("span", "facts.team_value", {"count": config.team_size})))
    facts += [
        fact(page, "facts.length", page.el("span", "facts.length_value", {"count": config.weeks})),
        fact(page, "facts.cash", page.el("span", "facts.cash_value", {"amount": ltr(page.money(config.starting_cash))})),
    ]
    if config.platform:
        facts.append(fact(page, "facts.platform", f'<bdi dir="ltr">{esc(config.platform)}</bdi>'))
    facts.append(fact(page, "facts.dates", dates))

    return (
        '<header class="top" id="top">\n<div class="wrap masthead">\n'
        '<span class="mark" aria-hidden="true"><svg viewBox="0 0 32 32" width="32" height="32" focusable="false">'
        '<rect width="32" height="32" rx="6"/><path d="M6 22l7-8 5 5 8-10"/></svg></span>\n'
        f'<nav class="nav"{page.label("aria-label", "nav.label")}>'
        + "".join(f'<a href="#{name}" data-i18n="nav.{name}">{esc(page.t(f"nav.{name}"))}</a>'
                  for name in ("standings", "scoring", "rules"))
        + "</nav>\n"
        f'<div class="lang needs-js" role="group"{page.label("aria-label", "lang.label")}>'
        '<button type="button" data-daad-set="en" lang="en" aria-pressed="true">English</button>'
        '<button type="button" data-daad-set="ar" lang="ar" aria-pressed="false">العربية</button></div>\n'
        '</div>\n<div class="wrap hero">\n<div class="hero-text">\n'
        f'{page.el("h1", "d.name")}\n'
        f'{page.el("p", "hero.lede_proposal" if proposal else "hero.lede", cls="lede")}\n'
        + (f'{page.el("p", "hero.draft", cls="draft")}\n' if proposal else "")
        + f'</div>\n<dl class="facts"{page.label("aria-label", "facts.title")}>\n' + "\n".join(facts) + "\n</dl>\n</div>\n</header>\n"
    )


MONTHS = ("January", "February", "March", "April", "May", "June", "July",
          "August", "September", "October", "November", "December")


def long_date(day) -> str:
    """5 February 2027: the form the page's own date formatter gives in English."""
    return f"{day.day} {MONTHS[day.month - 1]} {day.year}"


def flag_groups(team: TeamResult) -> list[tuple[str, int]]:
    """(code, how many times) in the order the flags were raised."""
    counts: dict[str, int] = {}
    for flag in team.flags:
        counts[flag.code] = counts.get(flag.code, 0) + 1
    return list(counts.items())


def chips(page: Page, team: TeamResult) -> str:
    out = []
    for code, count in flag_groups(team):
        kind = "chip-cost" if code in COSTLY_FLAGS else "chip-note"
        times = num(f"×{count}", "chip-n") if count > 1 else ""
        out.append(f'<span class="chip {kind}">{page.el("span", f"flag.short.{code}")}{times}</span>')
    return "".join(out)


def score_bar(team: TeamResult) -> str:
    segments = "".join(
        f'<i class="seg seg-{name}" style="width:{team.components[name].points:.1f}%"></i>'
        for name in COMPONENTS if team.components[name].points > 0
    )
    return f'<span class="bar" aria-hidden="true">{segments}</span>'


def measure_cell(page: Page, team: TeamResult, column: str) -> tuple[str, str]:
    """(sort value, cell markup) for one of the numeric columns."""
    board = page.board
    pending = page.el("span", "part.pending", cls="sr-only")
    dash = f'<span aria-hidden="true">–</span>'
    if column == "return":
        if not board.weeks_done:
            return "", dash + pending
        tone = "gain" if team.total_return > 0 else "loss" if team.total_return < 0 else ""
        return f"{team.total_return:.6f}", f'<span class="{tone}">{esc(signed_percent(team.total_return))}</span>'
    if column == "sharpe":
        if team.sharpe is None:
            reason = pending if "risk_adjusted" in board.pending else page.el(
                "span", "part.undefined.risk_adjusted", cls="sr-only")
            return "", dash + reason
        return f"{team.sharpe:.6f}", esc(number(team.sharpe, 2))
    if column == "drawdown":
        if not board.weeks_done:
            return "", dash + pending
        return f"{team.max_drawdown:.6f}", esc(signed_percent(-team.max_drawdown))
    if team.thesis.score is None:
        reason = pending if "thesis" in board.pending else page.el("span", "part.undefined.thesis", cls="sr-only")
        return "", dash + reason
    return f"{team.thesis.score:.6f}", esc(number(team.thesis.score))


def team_row(page: Page, team: TeamResult, order: int) -> str:
    board, config = page.board, page.config
    dom = page.dom_ids[team.team_id]
    bottom, top_value, _ = page.scale
    school_key = page.school_key(team.school)
    trend = {
        "start": ltr(page.money(team.values[0])), "end": ltr(page.money(team.values[-1])),
        "low": ltr(page.money(min(team.values))), "high": ltr(page.money(max(team.values))),
    }
    cells, sort = {}, {}
    for column in METRICS:
        sort[column], cells[column] = measure_cell(page, team, column)
    scored = bool(board.weeks_done) or "thesis" not in board.pending
    penalty = (
        f'<span class="penalty">{page.el("span", "flag.penalty", cls="sr-only")} {num(MINUS + trim(team.penalty))}</span>'
        if team.penalty else ""
    )
    flags = chips(page, team)
    return (
        f'<tr class="team" id="team-{esc(dom)}" data-school="{esc(team.school)}" data-order="{order}" '
        f'data-rank="{team.rank}" data-team="{esc(team.team_name)}" data-score="{team.composite:.1f}" '
        f'data-return="{sort["return"]}" data-sharpe="{sort["sharpe"]}" data-drawdown="{sort["drawdown"]}" '
        f'data-thesis="{sort["thesis"]}" data-flags="{team.penalty + len(team.flags) / 1000:.3f}">'
        f'<td class="num c-rank" data-col="rank">{team.rank}</td>'
        '<th scope="row" class="c-team" data-col="team">'
        f'<button type="button" class="team-toggle" aria-expanded="false" aria-controls="detail-{esc(dom)}"'
        f'{page.label("aria-label", "team.details", {"team": team.team_name})}><bdi>{esc(team.team_name)}</bdi></button>'
        f'{page.el("span", school_key, cls="team-school")}'
        f'<span class="team-spark" aria-hidden="true">{sparkline(team.values, bottom, top_value, config.starting_cash, "spark spark-small")}</span>'
        + (f'<span class="team-flags">{flags}</span>' if flags else "")
        + "</th>"
        f'{page.el("td", school_key, cls="c-school", data_col="school")}'
        '<td class="c-score" data-col="score"><span class="score">'
        + (num(number(team.composite), "score-value") + score_bar(team) + penalty if scored
           else f'<span aria-hidden="true">–</span>{page.el("span", "part.pending", cls="sr-only")}')
        + "</span></td>"
        + "".join(f'<td class="num" data-col="{column}">{cells[column]}</td>' for column in METRICS)
        + f'<td class="c-trend" data-col="trend"><span class="trend" role="img"{page.label("aria-label", "spark.label", trend)}>'
        f'{sparkline(team.values, bottom, top_value, config.starting_cash)}</span></td>'
        f'<td class="c-flags" data-col="flags">{flags or page.el("span", "flag.none", cls="sr-only")}</td>'
        "</tr>\n"
    )


def flag_line(page: Page, flag) -> str:
    detail = dict(flag.detail)
    values: dict[str, object] = {}
    if flag.week is not None:
        values["week"] = str(flag.week)
    if flag.code == "position_cap":
        values.update(ticker=ltr(str(detail["ticker"])), weight=trim(detail["weight"]), cap=trim(detail["cap"]))
    elif flag.code == "min_holdings":
        values.update(holdings=str(detail["holdings"]), minimum=str(detail["minimum"]))
    elif flag.code == "idle_cash":
        values.update(limit=trim(detail["limit"]), cash=trim(detail["cash"]), count=int(detail["run"]))
    elif flag.code == "judge_spread":
        values.update(spread=trim(detail["spread"]))
    cost = page.el("span", "flag.cost", {"count": count_of(flag.penalty)}, cls="cost") if flag.penalty else ""
    return f'<li>{page.el("span", f"flag.long.{flag.code}", values)}{" " + cost if cost else ""}</li>'


def part_block(page: Page, team: TeamResult, name: str) -> str:
    component = team.components[name]
    title = page.el("h4", f"part.{name}")
    if component.status == "pending":
        return (f'<div class="part part-{name} part-pending"><div class="part-head">'
                f'<span class="swatch seg-{name}" aria-hidden="true"></span>{title}'
                f'{page.el("span", "part.pending", cls="part-points")}</div></div>')
    points = page.el("span", "part.points", {
        "points": ltr(number(component.points)), "max": ltr(trim(component.max_points)),
    }, cls="part-points")
    share = 100 * component.points / component.max_points if component.max_points else 0
    if component.status == "undefined":
        detail = page.el("p", f"part.undefined.{name}", cls="part-detail")
    else:
        if name == "risk_adjusted":
            value = number(component.value, 2)
        elif name == "total_return":
            value = signed_percent(component.value)
        else:
            value = number(component.value)
        detail = page.el("p", f"part.detail.{name}", {
            "value": ltr(value), "position": str(component.position), "teams": str(page.teams),
        }, cls="part-detail")
    return (
        f'<div class="part part-{name}"><div class="part-head">'
        f'<span class="swatch seg-{name}" aria-hidden="true"></span>{title}{points}</div>'
        f'<div class="meter" aria-hidden="true"><i class="seg-{name}" style="width:{share:.1f}%"></i></div>'
        f"{detail}</div>"
    )


def standing_line(page: Page, team: TeamResult, order: int) -> str:
    if team.gap_to_next is None:
        return page.el("p", "panel.leader", cls="panel-gap")
    above = page.board.teams[order - 1]
    if team.gap_to_next > 0:
        return page.el("p", "panel.gap", {"gap": ltr(number(team.gap_to_next)), "next": str(above.rank)}, cls="panel-gap")
    if above.rank == team.rank:
        return page.el("p", "panel.shared", {"rank": str(team.rank)}, cls="panel-gap")
    return page.el("p", "panel.level", {"next": str(above.rank)}, cls="panel-gap")


def weekly_table(page: Page, columns: list[tuple[str, list[float]]], carried: set[int] | None = None,
                 returns: list[float] | None = None) -> str:
    """The values behind a chart, week by week. columns: (header markup, values from week 0)."""
    carried = carried or set()
    head_cells = page.el("th", "table.week", scope="col") + "".join(
        f'<th scope="col" class="num-head">{header}</th>' for header, _ in columns)
    if returns is not None:
        head_cells += page.el("th", "table.return", scope="col", cls="num-head")
    rows = []
    for week in range(len(columns[0][1])):
        label = page.el("th", "chart.start", scope="row") if week == 0 else f'<th scope="row" class="num">{week}</th>'
        cells = ""
        for index, (_, values) in enumerate(columns):
            note = (" " + page.el("span", "table.carried", cls="carried")) if index == 0 and week in carried else ""
            cells += f'<td class="num">{esc(page.money(values[week]))}{note}</td>'
        if returns is not None:
            cells += f'<td class="num">{esc(signed_percent(returns[week - 1])) if week else ""}</td>'
        rows.append(f"<tr>{label}{cells}</tr>")
    return (f'<table class="weekly-table"><thead><tr>{head_cells}</tr></thead>'
            f'<tbody>{"".join(rows)}</tbody></table>')


def detail_row(page: Page, team: TeamResult, order: int) -> str:
    board, config = page.board, page.config
    dom = page.dom_ids[team.team_id]
    members = ""
    if team.members:
        members = '<p class="panel-members">' + ", ".join(f"<bdi>{esc(name)}</bdi>" for name in team.members) + "</p>"

    why = [
        page.el("p", "panel.rankline", {
            "rank": str(team.rank), "teams": str(page.teams), "score": ltr(number(team.composite)),
        }, cls="panel-rank"),
        standing_line(page, team, order),
        '<div class="parts">' + "".join(part_block(page, team, name) for name in COMPONENTS) + "</div>",
        '<dl class="sum">'
        f'<div>{page.el("dt", "sum.before")}{num(number(team.composite_before_penalty), tag="dd")}</div>'
        f'<div>{page.el("dt", "sum.penalties")}{num(MINUS + trim(team.penalty) if team.penalty else "0", tag="dd")}</div>'
        f'<div class="sum-total">{page.el("dt", "sum.composite")}{num(number(team.composite), tag="dd")}</div></dl>',
    ]
    if team.flags:
        why.append(
            f'<div class="panel-flags">{page.el("h4", "panel.flags")}<ul>'
            + "".join(flag_line(page, flag) for flag in team.flags) + "</ul>"
            + (page.el("p", "sum.cap", {"cap": trim(config.penalty_max_total)}, cls="muted") if team.penalty else "")
            + "</div>"
        )

    side = [page.el("h4", "panel.path", {"currency": ltr(config.currency)})]
    if board.weeks_done:
        series = [
            {"cls": "s-median", "values": board.median_values, "key": "legend.median", "dot": False},
            {"cls": "s-a", "values": team.values, "name": team.team_name},
        ]
        side += [legend(page, list(reversed(series))), line_chart(page, series, "chart.aria")]
        stats = []
        if team.volatility is not None:
            stats.append(f'<div>{page.el("dt", "stat.volatility")}<dd>{num(percent(team.volatility))}</dd></div>')
        span = ""
        if team.max_drawdown > 0:
            span = " " + (
                page.el("span", "stat.span", {"from": str(team.drawdown_peak_week), "to": str(team.drawdown_trough_week)})
                if team.drawdown_peak_week else
                page.el("span", "stat.span_start", {"to": str(team.drawdown_trough_week)})
            )
        stats.append(f'<div>{page.el("dt", "stat.drawdown")}<dd>{num(signed_percent(-team.max_drawdown))}{span}</dd></div>')
        for label, week in (("stat.best", team.best_week), ("stat.worst", team.worst_week)):
            if week:
                stats.append(
                    f'<div>{page.el("dt", label)}<dd>{num(signed_percent(week["return"]))} '
                    f'{page.el("span", "stat.in_week", {"week": str(week["week"])})}</dd></div>'
                )
        side.append('<dl class="stats">' + "".join(stats) + "</dl>")
        side.append(
            f'<details class="weekly">{page.el("summary", "table.weekly")}'
            + weekly_table(
                page,
                [(page.el("span", "table.value"), team.values), (page.el("span", "table.median"), board.median_values)],
                carried=set(team.carried_weeks), returns=team.returns,
            ) + "</details>"
        )
    else:
        side.append(page.el("p", "standings.none", cls="muted"))

    side.append(page.el("h4", "panel.thesis"))
    thesis = team.thesis
    if thesis.score is None:
        side.append(page.el("p", "thesis.none", cls="muted"))
    else:
        summary = [
            page.el("span", "thesis.judges", {"count": thesis.judges}),
            page.el("span", "thesis.average", {"score": ltr(number(thesis.score))}),
        ]
        if thesis.judges > 1 and thesis.spread is not None:
            summary.append(page.el("span", "thesis.spread", {"spread": ltr(number(thesis.spread))}))
        side.append('<p class="thesis-summary">' + " ".join(summary) + "</p>")
        side.append('<dl class="criteria">' + "".join(
            f'<div>{page.el("dt", f"d.criterion.{criterion.key}")}{num(number(thesis.criteria[criterion.key]), tag="dd")}</div>'
            for criterion in config.criteria
        ) + "</dl>")
        side.append(page.el("p", "thesis.scale", {"min": trim(config.thesis_min), "max": trim(config.thesis_max)}, cls="muted"))

    return (
        f'<tr class="detail" id="detail-{esc(dom)}"><td colspan="{len(COLUMNS)}">'
        '<div class="panel">'
        f'<div class="panel-head"><h3><bdi>{esc(team.team_name)}</bdi> '
        f'{page.el("span", page.school_key(team.school), cls="panel-school")}</h3>{members}'
        f'{page.el("button", "panel.close", cls="panel-close needs-js", type="button")}</div>'
        f'<div class="panel-why">{page.el("h4", "panel.why", cls="panel-label")}' + "".join(why) + "</div>"
        '<div class="panel-side">' + "".join(side) + "</div>"
        "</div></td></tr>\n"
    )


def standings(page: Page) -> str:
    board, config = page.board, page.config
    week = {"week": str(board.weeks_done), "weeks": str(config.weeks)}
    if not board.weeks_done:
        progress = page.el("span", "standings.none")
    elif config.status == "finished":
        progress = page.el("span", "status.finished")
    else:
        progress = page.el("span", "standings.after", week)
    bricks = "".join(f'<i{" class=on" if index < board.weeks_done else ""}></i>' for index in range(config.weeks))
    sample = page.el("span", "standings.sample", cls="tag") if config.sample_data else ""

    schools = "".join(
        f'<option value="{esc(school.id)}" data-i18n="{page.school_key(school.id)}">{esc(school.name)}</option>'
        for school in config.schools
    )
    sort_options = "".join(
        f'<option value="{name}" data-i18n="col.{name}">{esc(page.t(f"col.{name}"))}</option>'
        for name, direction in COLUMNS if direction
    )
    weights = "".join(
        f'<li><span class="swatch seg-{name}" aria-hidden="true"></span>{page.el("span", f"part.{name}")} '
        f'{num(trim(board.weights[name] * 100) + "%")}</li>'
        for name in COMPONENTS if board.weights[name] > 0
    )
    headers = []
    for name, direction in COLUMNS:
        numeric = " num-head" if name in METRICS or name == "rank" else ""
        current = ' aria-sort="ascending"' if name == "rank" else ""
        if direction:
            inner = (f'<button type="button" class="sort" data-sort="{name}" data-first="{direction}">'
                     f'{page.el("span", f"col.{name}")}<span class="sort-mark" aria-hidden="true"></span></button>')
        else:
            inner = page.el("span", f"col.{name}")
        headers.append(f'<th scope="col" class="c-{name}{numeric}" data-col="{name}"{current}>{inner}</th>')
    body = "".join(
        team_row(page, team, order) + detail_row(page, team, order) for order, team in enumerate(board.teams)
    )
    total = {"shown": str(page.teams), "total": str(page.teams)}
    return (
        '<section class="section standings" id="standings" aria-labelledby="standings-title">\n<div class="wrap">\n'
        '<div class="section-head">\n<div class="section-title">'
        f'{page.el("h2", "standings.title", id="standings-title")}'
        f'<p class="progress">{progress}'
        f'<span class="weeks" role="img"{page.label("aria-label", "standings.weeks", week)}>{bricks}</span>{sample}</p></div>\n'
        '<div class="controls needs-js">'
        f'<label class="control">{page.el("span", "filter.label")}'
        f'<select id="school-filter">{page.el("option", "filter.all", value="")}{schools}</select></label>'
        f'<label class="control control-sort">{page.el("span", "sort.label")}'
        f'<select id="sort-by">{sort_options}</select></label>'
        "</div>\n</div>\n"
        + (page.el("p", "d.provisional", cls="provisional") + "\n" if board.pending and board.weeks_done else "")
        + f'<div class="legend"><ul class="legend-parts">{weights}</ul>{page.el("p", "standings.legend")}</div>\n'
        '<div class="board-wrap">\n<table class="board" id="board" data-metric="return">\n'
        f'{page.el("caption", "standings.caption", cls="sr-only")}\n'
        f'<thead><tr>{"".join(headers)}</tr></thead>\n<tbody>\n{body}</tbody>\n</table>\n</div>\n'
        f'{page.el("p", "standings.empty", cls="empty", id="board-empty", hidden="")}\n'
        f'<p class="board-foot needs-js">{page.el("span", "standings.hint")}'
        f'{page.el("span", "standings.count", total, id="board-count", role="status")}</p>\n'
        "</div>\n</section>\n"
    )


def example(page: Page) -> str:
    board = page.board
    picked = board.example
    if not picked:
        return ""
    a, b = board.team(picked["steady"]), board.team(picked["volatile"])
    names = {"a": a.team_name, "b": b.team_name}
    if picked["kind"] == "more_return_lower_sharpe":
        story = page.el("p", "example.more", {
            **names,
            "a_ret": ltr(signed_percent(a.total_return)), "b_ret": ltr(signed_percent(b.total_return)),
            "a_dd": ltr(percent(a.max_drawdown)), "b_dd": ltr(percent(b.max_drawdown)),
            "a_sharpe": ltr(number(a.sharpe, 2)), "b_sharpe": ltr(number(b.sharpe, 2)),
        })
    else:
        story = page.el("p", "example.plain", names)
    ranks = page.el("p", "example.rank", {
        **names, "a_rank": str(a.rank), "b_rank": str(b.rank), "teams": str(page.teams),
    })

    def place(team: TeamResult, position: int | None) -> str:
        return page.el("span", "example.of", {"n": str(position), "teams": str(page.teams)})

    def row(key: str, cells: list[str]) -> str:
        return f'<tr>{page.el("th", key, scope="row")}' + "".join(f"<td>{cell}</td>" for cell in cells) + "</tr>"

    risk = "risk_adjusted"
    rows = [
        row("example.row.return", [num(signed_percent(team.total_return)) for team in (a, b)]),
        row("example.row.volatility", [num(percent(team.volatility)) for team in (a, b)]),
        row("example.row.sharpe", [num(number(team.sharpe, 2)) for team in (a, b)]),
        row("example.row.drawdown", [num(signed_percent(-team.max_drawdown)) for team in (a, b)]),
        row("example.row.worst", [num(signed_percent(team.worst_week["return"])) for team in (a, b)]),
        row("example.row.place", [place(team, team.components[risk].position) for team in (a, b)]),
        row("example.row.points", [
            page.el("span", "part.points", {
                "points": ltr(number(team.components[risk].points)), "max": ltr(trim(team.components[risk].max_points)),
            }) for team in (a, b)
        ]),
        row("example.row.rank", [place(team, team.rank) for team in (a, b)]),
    ]
    series = [
        {"cls": "s-b", "values": b.values, "name": b.team_name},
        {"cls": "s-a", "values": a.values, "name": a.team_name},
    ]
    shown = list(reversed(series))
    tag = page.el("span", "example.sample", cls="tag") if page.config.sample_data else ""
    return (
        '<div class="example" id="example">\n'
        f'<div class="example-head">{page.el("h3", "example.title")}{tag}</div>\n'
        f'<div class="example-text">{story}{ranks}</div>\n'
        '<div class="example-grid">\n<figure class="example-chart">'
        f'<figcaption>{page.el("span", "panel.path", {"currency": ltr(page.currency)})}</figcaption>'
        f'{legend(page, shown)}{line_chart(page, series, "example.chart", direct=True)}'
        f'<details class="weekly">{page.el("summary", "example.weekly")}'
        + weekly_table(page, [(f"<bdi>{esc(team.team_name)}</bdi>", team.values) for team in (a, b)])
        + "</details></figure>\n"
        f'<table class="compare">{page.el("caption", "example.caption")}'
        f'<thead><tr>{page.el("th", "example.measure", scope="col")}'
        + "".join(f'<th scope="col"><span class="key {cls}" aria-hidden="true"></span><bdi>{esc(team.team_name)}</bdi></th>'
                  for team, cls in ((a, "s-a"), (b, "s-b")))
        + f'</tr></thead><tbody>{"".join(rows)}</tbody></table>\n</div>\n</div>\n'
    )


def scoring(page: Page) -> str:
    config, board = page.config, page.board
    shares = {name: config.weights[name] for name in COMPONENTS if config.weights[name] > 0}
    bar = "".join(f'<i class="seg-{name}" style="--w:{trim(share * 100)}"></i>' for name, share in shares.items())
    columns = []
    for name, share in shares.items():
        body = page.el("p", "d.thesis_body" if name == "thesis" else f"scoring.body.{name}")
        if name == "risk_adjusted":
            body += page.el("p", "scoring.rate", {"rate": ltr(trim(config.risk_free_rate * 100) + "%")}, cls="muted")
        columns.append(
            f'<div class="weight" style="--w:{trim(share * 100)}">'
            f'<p class="weight-share">{num(trim(share * 100) + "%")} {page.el("span", "scoring.of_score")}</p>'
            f'<h3><span class="swatch seg-{name}" aria-hidden="true"></span>{page.el("span", f"part.{name}")}</h3>'
            f"{body}</div>"
        )
    formula = page.el("p", "scoring.formula", {
        "ra": trim(config.weights["risk_adjusted"] * 100), "tr": trim(config.weights["total_return"] * 100),
        "th": trim(config.weights["thesis"] * 100),
    }, cls="formula")
    terms = "".join(
        f'<div>{page.el("dt", f"scoring.term.{name}")}{page.el("dd", f"scoring.term.{name}_def")}</div>'
        for name in ("return", "volatility", "sharpe", "drawdown", "percentile")
    )
    return (
        '<section class="section scoring" id="scoring" aria-labelledby="scoring-title">\n<div class="wrap">\n'
        f'<div class="prose">{page.el("h2", "scoring.title", id="scoring-title")}\n'
        f'{page.el("p", "scoring.intro", cls="intro")}\n'
        + (page.el("p", "scoring.draft", cls="note") + "\n" if config.status == "proposal" else "")
        + "</div>\n"
        f'<div class="weights">\n<div class="weights-bar" role="img"{page.label("aria-label", "scoring.weights")}>{bar}</div>\n'
        f'<div class="weights-cols">{"".join(columns)}</div>\n</div>\n'
        '<div class="how">\n<div class="how-main">'
        f'{page.el("h3", "scoring.add_title")}{page.el("p", "scoring.add_body")}'
        + (page.el("p", "scoring.add_rubric") if config.thesis_scale == "rubric" else "")
        + f'{formula}{page.el("p", "scoring.tie")}</div>\n'
        f'<div class="how-side">{page.el("h3", "scoring.terms_title")}<dl class="terms">{terms}</dl></div>\n</div>\n'
        + example(page)
        + f'<div class="caution">{page.el("h3", "scoring.caution_title")}'
        f'{page.el("p", "scoring.caution_body", {"count": config.weeks})}</div>\n'
        "</div>\n</section>\n"
    )


def rules(page: Page) -> str:
    config = page.config
    proposal = config.status == "proposal"

    def cost(key: str, points: float) -> str:
        return page.el("td", key, {"count": count_of(points)})

    rows = []
    if config.max_position_weight is not None:
        if config.drift_allowance:
            rule = page.el("th", "rules.position", {
                "cap": trim(config.max_position_weight), "drift": trim(config.drift_allowance)}, scope="row")
        else:
            rule = page.el("th", "rules.position_strict", {"cap": trim(config.max_position_weight)}, scope="row")
        rows.append(rule + cost("rules.penalty", config.penalty_position_cap))
    if config.min_holdings:
        rows.append(page.el("th", "rules.holdings", {"minimum": str(config.min_holdings)}, scope="row")
                    + cost("rules.penalty", config.penalty_min_holdings))
    if config.max_cash_weight is not None:
        rows.append(page.el("th", "rules.cash", {
            "limit": trim(config.max_cash_weight), "count": config.max_cash_weeks}, scope="row")
            + cost("rules.penalty", config.penalty_idle_cash))
    rows.append(page.el("th", "rules.checkin", scope="row") + cost("rules.penalty_missing", config.penalty_missing_week))
    limits = len(rows) > 1
    notes = []
    if limits:
        notes.append(page.el("li", "rules.grace", {"count": config.grace_weeks}))
    notes.append(page.el("li", "rules.cap", {"cap": trim(config.penalty_max_total)}))

    weights = [criterion.weight for criterion in config.criteria]
    uneven = len(set(weights)) > 1
    criteria = "".join(
        f'<li>{page.el("span", f"d.criterion.{criterion.key}")}'
        + (" " + num(f"{criterion.weight / sum(weights) * 100:.0f}%") if uneven else "") + "</li>"
        for criterion in config.criteria
    )
    house = ""
    if config.house_rules:
        house = (
            f'<div class="rules-block">{page.el("h3", "rules.house_title")}'
            f'{page.el("p", "rules.house_note", cls="muted")}<ul class="rule-list">'
            + "".join(page.el("li", f"d.house.{index}") for index in range(len(config.house_rules)))
            + "</ul></div>"
        )
    return (
        '<section class="section rules" id="rules" aria-labelledby="rules-title">\n<div class="wrap">\n'
        f'<div class="prose">{page.el("h2", "rules.title" if proposal else "rules.title_live", id="rules-title")}\n'
        + (page.el("p", "rules.intro", cls="intro") + "\n" if limits else "")
        + "</div>\n"
        '<div class="rules-grid">\n<div class="rules-block rules-auto">'
        f'<table class="rules-table">{page.el("caption", "rules.auto_title")}'
        f'<thead><tr>{page.el("th", "rules.col_rule", scope="col")}{page.el("th", "rules.col_cost", scope="col")}</tr></thead>'
        f'<tbody>{"".join(f"<tr>{row}</tr>" for row in rows)}</tbody></table>'
        f'<ul class="rule-notes">{"".join(notes)}</ul></div>\n'
        f'<div class="rules-side">{house}'
        f'<div class="rules-block">{page.el("h3", "rules.criteria_title")}'
        f'{page.el("p", "rules.thesis", {"min": trim(config.thesis_min), "max": trim(config.thesis_max)})}'
        f'<ul class="rule-list">{criteria}</ul></div></div>\n'
        "</div>\n</div>\n</section>\n"
    )


def footer(page: Page) -> str:
    config = page.config
    links = []
    if config.author:
        built = page.el("a", "d.built", href=config.author_url, rel="noopener") if config.author_url else page.el("span", "d.built")
        links.append(f"<li>{built}</li>")
    if config.repo_url:
        links.append(f'<li>{page.el("a", "footer.source", href=config.repo_url, rel="noopener")}</li>')
    links.append(f'<li>{page.el("a", "footer.data", href="data/leaderboard.json")}</li>')
    return (
        '<footer class="foot">\n<div class="wrap">\n'
        + (page.el("p", "footer.proposal", cls="foot-status") + "\n" if config.status == "proposal" else "")
        + f'{page.el("p", "footer.generated")}\n<ul class="foot-links">{"".join(links)}</ul>\n</div>\n</footer>\n'
    )


def render(board: Leaderboard, messages: dict | None = None) -> str:
    """The whole page as one string."""
    if messages is None:
        messages = json.loads(MESSAGES_FILE.read_text(encoding="utf-8"))
    page = Page(board, messages)
    body = (
        f'<a class="skip" href="#standings" data-i18n="skip">{esc(page.t("skip"))}</a>\n'
        + notice(page) + top(page) + '<main id="main">\n' + standings(page) + scoring(page) + rules(page)
        + "</main>\n" + footer(page)
    )
    packed = json.dumps(page.messages, ensure_ascii=False, separators=(",", ":"))
    packed = packed.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    return (
        head(page) + "<body>\n" + body
        + f'<script type="application/json" id="iic-messages">{packed}</script>\n'
        '<script src="assets/daad.min.js"></script>\n<script src="assets/site.js"></script>\n</body>\n</html>\n'
    )


def build_site(board: Leaderboard, out_dir: Path) -> list[Path]:
    """Write index.html and data/leaderboard.json into `out_dir` and return their paths."""
    out_dir = Path(out_dir)
    page_path = out_dir / "index.html"
    data_path = out_dir / "data" / "leaderboard.json"
    data_path.parent.mkdir(parents=True, exist_ok=True)
    page_path.write_text(render(board), encoding="utf-8", newline="\n")
    data = json.dumps(to_dict(board), ensure_ascii=False, indent=2) + "\n"
    data_path.write_text(data, encoding="utf-8", newline="\n")
    return [page_path, data_path]
