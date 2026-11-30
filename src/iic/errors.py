"""One error type for everything an organiser can fix in the data files."""

from __future__ import annotations


class DataError(Exception):
    """The input files have problems. `problems` lists every one found, not just the first."""

    def __init__(self, problems: list[str]):
        self.problems = list(problems)
        super().__init__("\n".join(self.problems))


class Problems:
    """Collects problems so a single run can report all of them together."""

    def __init__(self) -> None:
        self.errors: list[str] = []
        self.warnings: list[str] = []

    def error(self, message: str) -> None:
        self.errors.append(message)

    def warn(self, message: str) -> None:
        self.warnings.append(message)

    def raise_if_any(self) -> None:
        if self.errors:
            raise DataError(self.errors)
