"""The line chart's pure rendering. Design `dev/design/tui-graphs.md` §3.4, §9,
§12 (166)."""

from collections.abc import Sequence
from datetime import date, timedelta
from decimal import Decimal

import pytest
from rich.text import Text
from textual.geometry import Size

from kohle.app.tui import colours
from kohle.app.tui.widgets.charts.fit import too_small_text, wrapped
from kohle.app.tui.widgets.charts.line_chart import LinePoint, LineSeries, render_lines

ALLOWED_STYLES = {colours.ERROR, colours.ESTIMATE, "dim", "reverse", ""}
BRAILLE = range(0x2800, 0x2900)


def point(day: int, value: str, style: str = "") -> LinePoint:
    return LinePoint(date(2026, 1, 1) + timedelta(days=day), Decimal(value), style)


def plain(lines: Sequence[Text]) -> list[str]:
    return [line.plain for line in lines]


def dots(lines: Sequence[Text]) -> int:
    return sum((ord(c) - 0x2800).bit_count() for line in lines for c in line.plain if ord(c) in BRAILLE)


def styled(lines: Sequence[Text]) -> list[tuple[int, int, str]]:
    return [
        (y, s.start, str(s.style)) for y, line in enumerate(lines) for s in line.spans if s.style and line.plain[s.start] in map(chr, BRAILLE)
    ]


def braille_cells(lines: Sequence[Text]) -> list[tuple[int, int, str]]:
    return [(y, x, c) for y, line in enumerate(lines) for x, c in enumerate(line.plain) if ord(c) in BRAILLE and c != "⠀"]


RISING = LineSeries([point(0, "100"), point(30, "200"), point(60, "400")], "")
SAMPLE = [RISING, LineSeries([point(0, "90", "dim"), point(60, "300", "dim")], "dim")]


def test_the_axes_carry_the_max_mid_and_min_and_the_first_and_last_date() -> None:
    lines = plain(render_lines([RISING], Size(60, 12)))

    assert len(lines) == 12
    assert lines[0].startswith("400.00┤")
    assert lines[5].startswith("250.00┤")
    assert lines[9].startswith("100.00┤")
    assert all(line.startswith("      │") for i, line in enumerate(lines[:10]) if i not in (0, 5, 9))
    assert lines[10] == "      └" + "─" * 53
    assert lines[11] == "       2026-01-01" + " " * 33 + "2026-03-02"


def test_a_short_plot_drops_the_mid_label() -> None:
    lines = plain(render_lines([RISING], Size(60, 6)))

    assert [line[:6] for line in lines[:4] if line[6] == "┤"] == ["400.00", "100.00"]


def test_one_line_joins_two_points_and_rises_to_the_right() -> None:
    series = LineSeries([point(0, "0"), point(10, "10")], "")

    cells = braille_cells(render_lines([series], Size(30, 3)))

    first_x, last_x = min(x for _, x, _ in cells), max(x for _, x, _ in cells)
    assert max(y for y, x, _ in cells if x == first_x) == 2
    assert min(y for y, x, _ in cells if x == last_x) == 0
    assert len({y for y, *_ in cells}) == 3


def test_the_dot_map_is_the_standard_braille_one() -> None:
    (line,) = render_lines([LineSeries([point(0, "0"), point(1, "1")], "")], Size(1, 1))

    assert line.plain == "\u285c"


def test_a_single_dot_sets_exactly_its_bit() -> None:
    (line,) = render_lines([LineSeries([point(0, "5"), point(0, "5")], "")], Size(3, 1))

    assert line.plain.strip() != ""
    assert dots([line]) == 1


def test_one_sample_sits_in_the_middle_column() -> None:
    lines = render_lines([LineSeries([point(0, "5")], "")], Size(61, 12))

    cells = braille_cells(lines)

    assert len(cells) == 1
    _, x, _ = cells[0]
    label_w = len("4.00")
    plot_w = 61 - label_w - 1
    assert x == label_w + 1 + (2 * plot_w - 1) // 2 // 2
    assert plain(lines)[-1].strip() == "2026-01-01"


def test_a_flat_series_widens_to_plus_and_minus_one() -> None:
    lines = plain(render_lines([LineSeries([point(0, "50"), point(9, "50")], "")], Size(60, 12)))

    assert lines[0].startswith("51.00┤") or lines[0].startswith(" 51.00┤")
    assert lines[9].strip().startswith("49.00┤")
    assert any("50.00┤" in line for line in lines)


def test_the_x_axis_is_proportional_to_time_not_to_the_sample_index() -> None:
    series = LineSeries([point(0, "0"), point(1, "100"), point(100, "100")], "")

    cells = braille_cells(render_lines([series], Size(60, 12)))

    top_row = min(y for y, *_ in cells)
    top = [x for y, x, _ in cells if y == top_row]
    assert max(top) - min(top) > 40


def test_the_first_series_wins_a_shared_cell_and_the_merged_dots_stay() -> None:
    same = [LinePoint(date(2026, 1, 1), Decimal(1), ""), LinePoint(date(2026, 1, 2), Decimal(2), "")]
    market = LineSeries(same, "")
    cost = LineSeries(same, "dim")

    first = render_lines([market, cost], Size(40, 10))
    second = render_lines([cost, market], Size(40, 10))

    assert colours.ESTIMATE not in {s for _, _, s in styled(first)}
    assert "dim" not in {s for _, _, s in styled(first)}
    assert {s for _, _, s in styled(second)} == {"dim"}
    assert plain(first) == plain(second)


def test_cost_shows_dim_only_where_market_is_not() -> None:
    market = LineSeries([point(0, "100"), point(60, "100")], "")
    cost = LineSeries([point(0, "10", "dim"), point(60, "10", "dim")], "dim")

    lines = render_lines([market, cost], Size(60, 12))

    rows_with_dim = {y for y, _, s in styled(lines) if s == "dim"}
    rows_plain = {y for y, x, _ in braille_cells(lines)} - rows_with_dim
    assert rows_with_dim and rows_plain
    assert styled(render_lines([market], Size(60, 12))) == []


def test_amber_marks_exactly_the_cells_holding_an_estimated_point() -> None:
    series = LineSeries([point(0, "100"), point(30, "200", colours.ESTIMATE), point(60, "300")], "")

    lines = render_lines([series], Size(60, 12))

    amber = [(y, x) for y, x, s in styled(lines) if s == colours.ESTIMATE]
    assert len(amber) == 1
    y, x = amber[0]
    assert lines[y].plain[x] in map(chr, BRAILLE)
    assert braille_cells(lines)[0][:2] != (y, x)


def test_an_estimated_point_beats_the_series_style_but_a_plain_one_does_not() -> None:
    estimated = LineSeries([point(0, "1", colours.ESTIMATE), point(1, "2")], "dim")

    styles_seen = {s for _, _, s in styled(render_lines([estimated], Size(40, 10)))}

    assert styles_seen == {colours.ESTIMATE, "dim"}


def test_labels_drop_when_the_plot_would_fall_below_20_by_4() -> None:
    labelled = plain(render_lines([RISING], Size(27, 6)))
    bare = plain(render_lines([RISING], Size(26, 6)))

    assert "┤" in "".join(labelled)
    assert "┤" not in "".join(bare) and "└" not in "".join(bare)
    assert len(bare) == 6 and all(len(line) == 26 for line in bare)
    assert "┤" not in "".join(plain(render_lines([RISING], Size(60, 5))))


def test_no_points_draws_nothing() -> None:
    assert render_lines([], Size(60, 12)) == []
    assert render_lines([LineSeries([], "")], Size(60, 12)) == []


# properties

SHAPES: dict[str, list[LineSeries]] = {
    "two": SAMPLE,
    "one": [LineSeries([point(0, "5", colours.ESTIMATE)], "")],
    "flat": [LineSeries([point(0, "5"), point(3, "5")], "")],
    "wide": [LineSeries([point(0, "-123456789012.34"), point(400, "98765432109.87", colours.ESTIMATE)], "")],
}


@pytest.mark.parametrize("shape", sorted(SHAPES))
def test_never_garbled_at_any_size(shape: str) -> None:
    series = SHAPES[shape]
    message = too_small_text(Size(0, 0), Size(0, 0), "v shows the table.")
    for width in range(121):
        for height in range(41):
            size = Size(width, height)
            for out in (render_lines(series, size), wrapped(message, size)):
                assert len(out) <= height
                assert all(line.cell_len <= width for line in out)
                assert "\n" not in "".join(plain(out))


@pytest.mark.parametrize("shape", sorted(SHAPES))
def test_only_the_palette_styles_appear(shape: str) -> None:
    seen: set[str] = set()
    for width in range(0, 121, 3):
        for height in (0, 1, 3, 12, 40):
            for line in render_lines(SHAPES[shape], Size(width, height)):
                seen |= {str(s.style) for s in line.spans if s.style}
                if line.style:
                    seen.add(str(line.style))

    assert seen <= ALLOWED_STYLES
