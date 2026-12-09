"""What the user typed, shared by the CLI and the TUI.

Separate from `kohle/infrastructure/value_codec.py`: the codec is lossless
storage for the trail; this module reads what people type, with messages."""

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path

from kohle.core.result import Result
from kohle.domain.models import START


@dataclass(frozen=True, slots=True)
class ParseError(Exception):
    field: str
    text: str
    expected: str

    @property
    def problem(self) -> str:
        return f"{self.text!r} is not {self.expected}"

    def __str__(self) -> str:
        return f"{self.field}: {self.problem}"

DEFAULT_DAYS = 30


def parse_decimal(field: str, text: str) -> Result[Decimal, ParseError]:
    try:
        return Result.ok(Decimal(text))
    except InvalidOperation:
        return Result.err(ParseError(field, text, "a valid decimal"))


def _strict_date(text: str) -> date | None:
    try:
        return datetime.strptime(text, "%Y-%m-%d").date()  # noqa: DTZ007 - a calendar date, no zone
    except ValueError:
        return None


def parse_date(field: str, text: str) -> Result[date, ParseError]:
    parsed = _strict_date(text)
    if parsed is None:
        return Result.err(ParseError(field, text, "a date YYYY-MM-DD"))
    return Result.ok(parsed)


def parse_effective_from(field: str, text: str) -> Result[date, ParseError]:
    if text == "start":
        return Result.ok(START)
    parsed = _strict_date(text)
    if parsed is None:
        return Result.err(ParseError(field, text, "start or a date YYYY-MM-DD"))
    return Result.ok(parsed)


def parse_path(field: str, text: str) -> Result[str, ParseError]:
    trimmed = text.strip()
    if not trimmed:
        return Result.err(ParseError(field, text, "a file path"))
    return Result.ok(str(Path(trimmed).expanduser()))


@dataclass(frozen=True, slots=True)
class RangeError(Exception):
    field: str
    problem: str

    def __str__(self) -> str:
        return f"{self.field}: {self.problem}"


def _refusal(start: date | None, end: date, today: date) -> RangeError | None:
    if end > today:
        return RangeError("to", f"{end.isoformat()} is after today")
    if start is not None and start > end:
        return RangeError("from", f"{start.isoformat()} is after the last date {end.isoformat()}")
    return None


def _checked[S: date | None](start: S, end: date, today: date) -> Result[tuple[S, date], RangeError]:
    refusal = _refusal(start, end, today)
    return Result.ok((start, end)) if refusal is None else Result.err(refusal)


def budget_range(start: date | None, end: date | None, today: date) -> Result[tuple[date, date], RangeError]:
    end = end if end is not None else today
    return _checked(start if start is not None else date(end.year, 1, 1), end, today)


def spending_range(start: date | None, end: date | None, today: date) -> Result[tuple[date, date], RangeError]:
    end = end if end is not None else today
    return _checked(start if start is not None else end - timedelta(days=DEFAULT_DAYS - 1), end, today)


def history_range(
    start: date | None, end: date | None, today: date
) -> Result[tuple[date | None, date], RangeError]:
    """`start` stays `None`: the earliest ledger entry is the use case's to find."""
    return _checked(start, end if end is not None else today, today)
