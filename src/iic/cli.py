"""The command line.

    python -m iic check              validate the files in data/ and print what the scoring will flag
    python -m iic build              write docs/index.html and docs/data/leaderboard.json
    python -m iic explain TEAM_ID    print one team's score, line by line

Every command reads the same folder (data/ unless --data says otherwise) and
stops with a plain list of problems if the files cannot be scored.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from iic import __version__
from iic.errors import DataError
from iic.explain import FLAG_LABELS, explain
from iic.loader import Inputs, load_inputs
from iic.scoring import Leaderboard, score


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m iic",
        description="Score the Iraq Investment Challenge and build its leaderboard page.",
    )
    parser.add_argument("--version", action="version", version=f"iic {__version__}")
    commands = parser.add_subparsers(dest="command", metavar="COMMAND", required=True)

    def add(name: str, summary: str) -> argparse.ArgumentParser:
        command = commands.add_parser(name, help=summary, description=summary)
        command.add_argument(
            "--data", type=Path, default=Path("data"), metavar="FOLDER",
            help="folder holding challenge.toml and the CSV files (default: data)",
        )
        return command

    add("check", "Validate the input files. Nothing is written.")
    build = add("build", "Score the teams and write the leaderboard page.")
    build.add_argument(
        "--out", type=Path, default=Path("docs"), metavar="FOLDER",
        help="folder the page is written to (default: docs)",
    )
    explain_command = add("explain", "Print one team's score, line by line.")
    explain_command.add_argument("team_id", metavar="TEAM_ID", help="the team's id from teams.csv, for example T03")
    return parser


def _plural(count: int, word: str) -> str:
    return f"{count:,} {word}" if count == 1 else f"{count:,} {word}s"


def _print_notes(inputs: Inputs) -> None:
    if not inputs.warnings:
        return
    print(f"\nWorth a look ({len(inputs.warnings)}):")
    for warning in inputs.warnings:
        print(f"  - {warning}")


def _print_flags(board: Leaderboard) -> None:
    """Which teams the rules will cost points, so the organiser can double-check those rows."""
    flagged = [team for team in sorted(board.teams, key=lambda team: team.team_id) if team.flags]
    if not flagged:
        return
    print("\nFlags the scoring raises:")
    for team in flagged:
        by_code: dict[str, list[int]] = {}
        for flag in team.flags:
            by_code.setdefault(flag.code, []).extend([flag.week] if flag.week is not None else [])
        parts = []
        for code, weeks in by_code.items():
            label = FLAG_LABELS[code]
            when = f" (week{'s' if len(weeks) > 1 else ''} {', '.join(map(str, weeks))})" if weeks else ""
            parts.append(label + when)
        cost = f"  -{team.penalty:g} point{'s' if team.penalty != 1 else ''}" if team.penalty else ""
        print(f"  {team.team_id}  {team.team_name}: {'; '.join(parts)}{cost}")


def _check(inputs: Inputs, board: Leaderboard, data_dir: Path) -> int:
    config = inputs.config
    readings = sum(len(weeks) for weeks in inputs.values.values())
    print(f"Checked {data_dir}{'' if str(data_dir).endswith(('/', chr(92))) else '/'} for the {config.name}.\n")
    print(f"  Teams           {_plural(len(inputs.teams), 'team')} from {_plural(len(config.schools), 'school')}")
    if board.weeks_done:
        print(f"  Weekly values   {_plural(readings, 'reading')}, up to week {board.weeks_done} of {config.weeks}")
    else:
        print("  Weekly values   none yet")
    if inputs.holdings is None:
        print("  Holdings        no holdings.csv")
    else:
        lines = sum(len(positions) for weeks in inputs.holdings.values() for positions in weeks.values())
        print(f"  Holdings        {_plural(lines, 'line')}")
    cards = sum(len(judges) for judges in inputs.thesis.values())
    judges = {judge for cards_by_judge in inputs.thesis.values() for judge in cards_by_judge}
    print(f"  Thesis scores   {_plural(cards, 'score card')} from {_plural(len(judges), 'judge')}" if cards
          else "  Thesis scores   none yet")
    if config.sample_data:
        print("  Sample data     yes: the page will carry the sample-data notice")
    _print_notes(inputs)
    _print_flags(board)
    print("\nNo problems found. Run `python -m iic build` to update the page.")
    return 0


def _build(inputs: Inputs, board: Leaderboard, out_dir: Path) -> int:
    from iic.site import build_site  # imported here so `check` and `explain` never need the page templates

    written = build_site(board, out_dir)
    print("Wrote " + " and ".join(str(path) for path in written))
    config = inputs.config
    if board.teams and board.weeks_done:
        leader = board.teams[0]
        print(f"  {_plural(len(board.teams), 'team')}, after week {board.weeks_done} of {config.weeks}. "
              f"Top of the table: {leader.team_name} ({leader.composite:.1f}).")
    else:
        print(f"  {_plural(len(board.teams), 'team')}, no weekly values yet.")
    if board.pending:
        print(f"  Provisional: not scored yet: {', '.join(name.replace('_', ' ') for name in board.pending)}.")
    if config.sample_data:
        print("  Sample data: the page carries the sample-data notice.")
    if not (out_dir / "assets" / "site.css").is_file():
        print(f"  Note: {out_dir} has no assets folder. Copy docs/assets next to the page so it has its styles and fonts.")
    _print_notes(inputs)
    return 0


def _explain(board: Leaderboard, team_id: str) -> int:
    team = board.team(team_id) or next(
        (candidate for candidate in board.teams if candidate.team_id.lower() == team_id.lower()), None
    )
    if team is None:
        known = ", ".join(sorted(candidate.team_id for candidate in board.teams))
        print(f"No team has the id {team_id!r}. The ids in teams.csv are: {known}.", file=sys.stderr)
        return 1
    print(explain(board, team))
    return 0


def main(argv: list[str] | None = None) -> int:
    """Run a command and return the exit code: 0 done, 1 the data needs fixing, 2 wrong usage."""
    for stream in (sys.stdout, sys.stderr):
        try:  # a team name in Arabic must not crash a console that cannot draw it
            stream.reconfigure(errors="replace")
        except (AttributeError, ValueError):
            pass

    args = _parser().parse_args(argv)
    try:
        inputs = load_inputs(args.data)
        board = score(inputs)
    except DataError as error:
        count = len(error.problems)
        print(f"{count} problem{'s' if count != 1 else ''} in {args.data} to fix first:\n", file=sys.stderr)
        for number, problem in enumerate(error.problems, start=1):
            print(f"  {number}. {problem}", file=sys.stderr)
        print("\nNothing was written.", file=sys.stderr)
        return 1

    if args.command == "check":
        return _check(inputs, board, args.data)
    if args.command == "build":
        return _build(inputs, board, args.out)
    return _explain(board, args.team_id)
