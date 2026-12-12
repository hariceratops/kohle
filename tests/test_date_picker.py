"""The calendar's pure parts: month arithmetic, the grid and the placement.

Issue 172, design `dev/design/tui-panes-layout.md` §6."""

from datetime import date

import pytest
from textual.geometry import Offset, Region, Size

from kohle.app.tui.widgets.date_picker import BOX, month_lines, place, shift_months


@pytest.mark.parametrize(
    ("day", "months", "expected"),
    [
        (date(2026, 1, 31), 1, date(2026, 2, 28)),
        (date(2028, 2, 29), -12, date(2027, 2, 28)),
        (date(2026, 12, 15), 1, date(2027, 1, 15)),
        (date(2026, 1, 15), -1, date(2025, 12, 15)),
        (date(2026, 3, 31), -1, date(2026, 2, 28)),
    ],
)
def test_shift_months_clamps_to_the_last_day(day: date, months: int, expected: date) -> None:
    assert shift_months(day, months) == expected


def test_shifting_past_year_9999_raises() -> None:
    with pytest.raises(ValueError):
        shift_months(date(9999, 12, 31), 1)


def test_the_month_is_monday_first_with_six_week_rows() -> None:
    lines = month_lines(date(2026, 12, 12), lambda day: day > date(2026, 12, 12))

    assert [line.plain for line in lines] == [
        "   December 2026    ",
        "Mo Tu We Th Fr Sa Su",
        "    1  2  3  4  5  6",
        " 7  8  9 10 11 12 13",
        "14 15 16 17 18 19 20",
        "21 22 23 24 25 26 27",
        "28 29 30 31         ",
        "                    ",
    ]
    assert len(lines) == BOX.height - 2
    assert all(len(line.plain) == BOX.width - 4 for line in lines)


def test_the_cursor_is_reversed_and_refused_days_are_dim() -> None:
    lines = month_lines(date(2026, 12, 12), lambda day: day >= date(2026, 12, 12))

    assert [(span.start, span.end, str(span.style)) for span in lines[5 - 2].spans] == [
        (15, 17, "reverse dim"),
        (18, 20, "dim"),
    ]
    assert lines[2].spans == []
    assert all(str(span.style) == "dim" for span in lines[4].spans)


def test_a_cursor_on_an_allowed_day_is_only_reversed() -> None:
    lines = month_lines(date(2026, 12, 3), lambda day: False)

    assert [(span.start, span.end, str(span.style)) for span in lines[2].spans] == [(9, 11, "reverse")]


def test_the_box_goes_under_the_field_else_over_it_and_stays_on_screen() -> None:
    screen = Size(80, 24)

    assert place(Region(57, 1, 14, 3), BOX, screen) == Offset(56, 4)
    assert place(Region(2, 20, 14, 3), BOX, screen) == Offset(2, 10)
    assert place(Region(2, 1, 14, 3), BOX, Size(10, 5)) == Offset(0, 0)
