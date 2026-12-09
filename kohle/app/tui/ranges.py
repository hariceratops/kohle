"""Typed and stepped date ranges, shared by the views that have a range bar.

Design `dev/design/tui-graphs.md` §8.2."""

from collections.abc import Callable
from datetime import date, timedelta

from kohle.app.parsing import ParseError, RangeError, parse_date
from kohle.core.result import Result


def shifted(start: date, end: date, forward: bool) -> tuple[date, date]:
    """The adjacent range of the same inclusive length, never overlapping."""
    length = end - start
    if forward:
        return end + timedelta(days=1), end + timedelta(days=1) + length
    return start - timedelta(days=1) - length, start - timedelta(days=1)


def _typed(field: str, text: str) -> Result[date | None, ParseError | RangeError]:
    if not text.strip():
        return Result.ok(None)
    return parse_date(field, text.strip()).map(_as_optional).map_err(_as_refusal)


def _as_optional(day: date) -> date | None:
    return day


def _as_refusal(err: ParseError | RangeError) -> ParseError | RangeError:
    return err


def typed_range[T](
    start: str,
    end: str,
    check: Callable[[date | None, date | None], Result[T, RangeError]],
) -> Result[T, ParseError | RangeError]:
    """An emptied field is `None`, which `check` turns into its default."""
    return (
        _typed("from", start)
        .and_then(lambda first: _typed("to", end).map(lambda last: (first, last)))
        .and_then(lambda span: check(*span).map_err(_as_refusal))
    )
