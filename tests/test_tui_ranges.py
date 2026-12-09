"""`typed_range` and `shifted`, shared by the views that read a typed range.
Design `dev/design/tui-graphs.md` §8.2."""

from datetime import date

from kohle.app.parsing import budget_range
from kohle.app.tui.ranges import shifted, typed_range

TODAY = date(2026, 2, 12)


def budget(start: str, end: str):
    return typed_range(start, end, lambda s, e: budget_range(s, e, TODAY))


def test_shifted_moves_by_the_ranges_own_inclusive_length() -> None:
    start, end = date(2026, 3, 1), date(2026, 3, 31)

    assert shifted(start, end, forward=True) == (date(2026, 4, 1), date(2026, 5, 1))
    assert shifted(start, end, forward=False) == (date(2026, 1, 29), date(2026, 2, 28))


def test_shifted_never_overlaps_the_range_it_moved_from() -> None:
    start, end = date(2026, 3, 2), date(2026, 3, 31)

    assert shifted(start, end, forward=True) == (date(2026, 4, 1), date(2026, 4, 30))
    assert shifted(start, end, forward=False) == (date(2026, 1, 31), date(2026, 3, 1))


def test_emptied_fields_mean_the_checks_defaults() -> None:
    assert budget("", "").unwrap() == (date(2026, 1, 1), TODAY)
    assert budget("  ", "2026-02-05").unwrap() == (date(2026, 1, 1), date(2026, 2, 5))


def test_typed_dates_are_trimmed_and_checked() -> None:
    assert budget(" 2026-01-10 ", "2026-02-05").unwrap() == (date(2026, 1, 10), date(2026, 2, 5))


def test_a_parse_error_names_the_field() -> None:
    assert str(budget("2026-13-01", "").unwrap_err()) == "from: '2026-13-01' is not a date YYYY-MM-DD"
    assert str(budget("", "soon").unwrap_err()) == "to: 'soon' is not a date YYYY-MM-DD"


def test_a_range_error_is_passed_through() -> None:
    assert str(budget("", "2026-02-13").unwrap_err()) == "to: 2026-02-13 is after today"
    assert str(budget("2026-02-02", "2026-02-01").unwrap_err()) == "from: 2026-02-02 is after the last date 2026-02-01"
