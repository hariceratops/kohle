"""The shared horizontal-bar widget: pure rendering, then a demo screen for the
pilot. Design `dev/design/tui-graphs.md` §3.2, §3.3, §9, §12 (163)."""

import asyncio
from collections.abc import Awaitable, Callable, Sequence
from decimal import Decimal

import pytest
from rich.text import Text
from textual.app import App, ComposeResult
from textual.geometry import Size
from textual.pilot import Pilot

from kohle.app.tui import colours
from kohle.app.tui.widgets.charts.bar_chart import (
    BarChart,
    BarRow,
    Tick,
    bar_layout,
    render_bars,
    render_plain,
)
from kohle.app.tui.widgets.charts.fit import (
    clip,
    fits,
    too_small_text,
    wrapped,
)

TOP = Decimal("1.5")
TICKS = [Tick(Decimal(0), "0"), Tick(Decimal(1), "cap"), Tick(TOP, "150%")]
ALLOWED_STYLES = {colours.ERROR, colours.ESTIMATE, "dim", "reverse", ""}
LONG_OVERSHOOT = "+12345678901234.56"


def row(
    key: str = "a",
    name: str = "2026-02-01",
    value: str = "0.5",
    label: str = "150.00 / 300.00",
    mark: str | None = "1",
    overshoot: str | None = None,
    note: str | None = None,
    group: str | None = "Food",
) -> BarRow:
    return BarRow(
        key, name, Decimal(value), Text(label), None if mark is None else Decimal(mark), overshoot, note, group
    )


OVER = row("over", "2026-02-02", "3.17", "950.00 / 300.00", overshoot="+650.00", note="day 12 of 28")
SAMPLE = [row(), OVER, row("long", "x" * 40, "1.2", overshoot=LONG_OVERSHOOT, group="Rent")]


def styles(lines: Sequence[Text]) -> set[str]:
    return {str(s.style) for line in lines for s in line.spans if s.style} | {str(line.style) for line in lines if line.style}


def red_text(line: Text) -> list[str]:
    return [line.plain[s.start : s.end] for s in line.spans if s.style == colours.ERROR]


def lines_of(rows: Sequence[BarRow], width: int, height: int = 40, cursor: int = 0, offset: int = 0) -> list[Text]:
    return render_bars(rows, TOP, TICKS, Size(width, height), cursor, offset)


def plain(lines: Sequence[Text]) -> list[str]:
    return [line.plain for line in lines]


def over_line(lines: Sequence[Text], text: str) -> Text:
    return next(line for line in lines if text in line.plain)


# fit


def test_fits_needs_both_dimensions() -> None:
    assert fits(Size(40, 10))
    assert not fits(Size(39, 10))
    assert not fits(Size(40, 9))


def test_too_small_names_the_terminal_size_that_fits() -> None:
    text = too_small_text(Size(45, 18), Size(30, 8), "v shows the table.")

    assert text.plain == (
        "Too small for the chart: make the terminal at least 55x20 (it is 45x18). v shows the table."
    )


def test_too_small_without_a_hint_has_no_trailing_space() -> None:
    assert not too_small_text(Size(20, 5), Size(20, 5), "").plain.endswith(" ")


def test_clip_counts_cells_not_characters() -> None:
    assert clip(Text("日本語日本"), 5).plain == "日本…"
    assert clip(Text("abc"), 5).plain == "abc"
    assert clip(Text("abc"), 0).plain == ""


# layout


def stage_rows() -> list[BarRow]:
    return [OVER]


@pytest.mark.parametrize(
    ("width", "stage"),
    [(120, 1), (80, 1), (70, 1), (69, 2), (60, 2), (59, 3), (44, 3), (43, 4), (40, 4)],
)
def test_stages_drop_axis_then_labels_then_notes(width: int, stage: int) -> None:
    layout = bar_layout(stage_rows(), TICKS, width)

    assert layout.stage == stage
    assert layout.axis == (stage == 1)
    assert (layout.label_w > 0) == (stage <= 2)
    assert (layout.note_w > 0) == (stage <= 3)
    assert layout.over_w == len("+650.00")


def test_stage_four_clips_the_name_before_the_overshoot() -> None:
    layout = bar_layout([row(name="x" * 30, overshoot=LONG_OVERSHOOT)], TICKS, 40)

    assert layout.stage == 4
    assert layout.over_w == len(LONG_OVERSHOOT)
    assert layout.name_w == 10
    assert layout.bar_w == 10


def test_a_row_without_a_note_or_label_has_no_such_column() -> None:
    layout = bar_layout([row(label="")], TICKS, 80)

    assert layout.label_w == 0
    assert layout.note_w == 0
    assert layout.over_w == 0


# bars


def bar_of(width: int, value: str, mark: str | None = "1") -> str:
    rows = [row(name="n", label="", group=None, value=value, mark=mark)]
    (line,) = render_bars(rows, TOP, [], Size(width + 2, 5), 0, 0)
    return line.plain[2:]


def test_bar_length_has_eighth_cell_resolution() -> None:
    assert bar_of(30, "0.11", mark=None) == "██▏"
    assert bar_of(30, "0.5", mark=None) == "█" * 10
    assert bar_of(30, "0.3", mark=None) == "█" * 6
    assert bar_of(24, "0.1", mark=None) == "█▌"
    assert bar_of(24, "0.7", mark=None) == "█" * 11 + "▏"


def test_the_mark_sits_at_two_thirds_of_every_bar() -> None:
    assert bar_of(30, "0.1").index("│") == 20
    assert bar_of(60, "1.4").index("│") == 40


def test_fill_past_the_mark_is_red_and_fill_before_it_is_not() -> None:
    rows = [row(name="n", label="", group=None, value="1.25")]
    (line,) = render_bars(rows, TOP, [], Size(32, 5), 0, 0)

    assert red_text(line) == ["█" * 4]
    assert line.plain[2:].index("│") == 20


def test_a_bar_under_the_mark_draws_no_red() -> None:
    rows = [row(name="n", label="", group=None, value="0.9")]
    (line,) = render_bars(rows, TOP, [], Size(32, 5), 0, 0)

    assert red_text(line) == []


def test_a_bar_past_the_top_fills_to_the_end_with_a_red_guillemet() -> None:
    bar = bar_of(30, "3.17")

    assert bar.endswith("»")
    assert bar.index("│") == 20
    assert set(bar[21:29]) == {"█"}


def test_a_clipped_bar_without_a_mark_ends_plain() -> None:
    rows = [row(name="n", label="", group=None, value="9", mark=None)]
    (line,) = render_bars(rows, TOP, [], Size(32, 5), 0, 0)

    assert line.plain.endswith("»")
    assert red_text(line) == []


@pytest.mark.parametrize("value", ["0", "-2"])
def test_a_value_at_or_below_zero_draws_no_bar(value: str) -> None:
    assert bar_of(30, value, mark=None) == ""


def test_zero_top_draws_no_bar_and_no_mark() -> None:
    rows = [row(name="n", label="x", group=None, value="3")]
    (line,) = render_bars(rows, Decimal(0), [], Size(30, 5), 0, 0)

    assert "│" not in line.plain and "█" not in line.plain


def test_groups_get_a_heading_and_their_names_are_indented() -> None:
    rows = [row("1", "jan", group="Food"), row("2", "feb", group="Food"), row("3", "jan", group="Rent")]

    out = plain(lines_of(rows, 80))

    assert [line.split()[0] for line in out[1:]] == ["Food", "jan", "feb", "Rent", "jan"]
    assert out[2].startswith("  jan")
    assert out[1] == "Food"


def test_rows_without_groups_are_not_indented() -> None:
    out = plain(lines_of([row(group=None)], 80))

    assert out[1].startswith("2026-02-01")


def test_the_cursor_row_name_is_reverse_and_nothing_else_is() -> None:
    rows = [row("1", "jan"), row("2", "feb")]

    out = lines_of(rows, 80, cursor=1)
    selected = [line for line in out if any(s.style == "reverse" for s in line.spans)]

    assert len(selected) == 1
    (line,) = selected
    assert [line.plain[s.start : s.end] for s in line.spans if s.style == "reverse"] == ["feb"]


def test_wide_character_names_are_clipped_by_cells() -> None:
    rows = [row(name="日本語" * 10, group=None)]

    for width in range(40, 121):
        assert all(line.cell_len <= width for line in lines_of(rows, width))


def test_axis_labels_sit_at_their_columns_and_the_last_is_right_aligned() -> None:
    layout = bar_layout([OVER], TICKS, 80)
    axis = lines_of([OVER], 80)[0].plain
    bar_start = layout.name_w + 1

    assert axis[bar_start] == "0"
    assert axis[bar_start + 20 : bar_start + 23] == "cap"
    assert axis.endswith("150%")
    assert len(axis) == bar_start + layout.bar_w


def test_an_axis_label_that_overlaps_the_previous_one_is_skipped() -> None:
    ticks = [Tick(Decimal(0), "0"), Tick(Decimal(1), "100.00 max"), Tick(Decimal(1), "100.00")]
    (axis, _) = render_bars([row(name="n", group=None, label="")], TOP, ticks, Size(40, 5), 0, 0)[:2]

    assert axis.plain.count("100.00") == 1


def test_no_rows_renders_nothing() -> None:
    assert lines_of([], 80) == []


def test_scrolling_keeps_the_cursor_and_its_heading_in_view() -> None:
    rows = [row(str(i), f"p{i:02}", group="A" if i < 5 else "B") for i in range(10)]

    out = plain(render_bars(rows, TOP, [], Size(80, 3), 5, 6))

    assert out[0] == "B"
    assert out[1].startswith("  p05")


# plain


def test_plain_rows_are_name_label_overshoot_note() -> None:
    (line,) = render_plain([OVER], Size(80, 5), 0, 0)

    assert line.plain == "2026-02-02  950.00 / 300.00  +650.00  day 12 of 28"
    assert red_text(line) == ["+650.00"]


def test_plain_rows_scroll_by_offset_and_clip_to_the_width() -> None:
    rows = [row(str(i), f"p{i}", label="x" * 30) for i in range(6)]

    out = render_plain(rows, Size(12, 2), 3, 3)

    assert [line.plain for line in out] == ["p3  xxxxxxx…", "p4  xxxxxxx…"]


# properties

SHAPES: dict[str, list[BarRow]] = {
    "sample": SAMPLE,
    "plain": [row(group=None, label="", mark=None)],
    "wide": [row(name="日本語" * 12, label="日" * 9, note="注" * 9, overshoot="+" + "9" * 17)],
    "negative": [row(value="-3", mark="0")],
}


@pytest.mark.parametrize("shape", sorted(SHAPES))
def test_never_garbled_at_any_size(shape: str) -> None:
    rows = SHAPES[shape]
    message = too_small_text(Size(0, 0), Size(0, 0), "v shows the table.")
    for width in range(121):
        for height in range(41):
            size = Size(width, height)
            bars = render_bars(rows, TOP, TICKS, size, len(rows) - 1, 0)
            flat = render_plain(rows, size, 0, 0)
            folded = wrapped(message, size)
            for out in (bars, flat, folded):
                assert len(out) <= height
                assert all(line.cell_len <= width for line in out)
                assert "\n" not in "".join(plain(out))


@pytest.mark.parametrize("shape", sorted(SHAPES))
def test_only_red_amber_dim_and_reverse_styles_appear(shape: str) -> None:
    rows = SHAPES[shape]
    seen: set[str] = set()
    for width in range(0, 121, 3):
        for height in (0, 1, 3, 12, 40):
            size = Size(width, height)
            seen |= styles(render_bars(rows, TOP, TICKS, size, 0, 0)) | styles(render_plain(rows, size, 0, 0))

    assert seen <= ALLOWED_STYLES


def test_the_only_colour_is_red_and_only_past_a_mark_or_on_the_overshoot() -> None:
    rows = [row(name="n", label="plain", group=None, value="0.5")]

    assert styles(lines_of(rows, 80, cursor=-1)) == set()
    unmarked = [row(name="n", label="", group=None, value="9", mark=None)]
    assert colours.ERROR not in styles(lines_of(unmarked, 80))


@pytest.mark.parametrize("width", range(40, 121))
def test_every_overshoot_is_kept_in_red_at_every_width(width: int) -> None:
    rows = [row("a"), OVER, row("long", "x" * 40, "1.2", overshoot=LONG_OVERSHOOT, group="Rent")]
    out = lines_of(rows, width)

    for r in rows:
        if r.overshoot is None:
            continue
        line = over_line(out, r.overshoot)
        assert r.overshoot in red_text(line), (width, r.name)
    assert max(line.cell_len for line in out) <= width


@pytest.mark.parametrize("width", range(40, 121, 5))
def test_overshoot_is_kept_without_groups_too(width: int) -> None:
    rows = [row(group=None, overshoot=LONG_OVERSHOOT, note="a note"), row("b", "other", group=None)]

    out = lines_of(rows, width)

    assert LONG_OVERSHOOT in red_text(over_line(out, LONG_OVERSHOOT))


# the demo screen


class Demo(App[None]):
    def __init__(self, rows: Sequence[BarRow], plain_when_small: bool = False) -> None:
        super().__init__()
        self.rows = rows
        self.plain_when_small = plain_when_small
        self.chosen: list[str] = []

    def compose(self) -> ComposeResult:
        yield BarChart(hint="v shows the table.", plain_when_small=self.plain_when_small)

    def on_mount(self) -> None:
        chart = self.query_one(BarChart)
        chart.show(self.rows, TOP, TICKS, "nothing here")
        chart.focus()

    def on_bar_chart_chosen(self, event: BarChart.Chosen) -> None:
        self.chosen.append(event.key)


def screen_text(app: Demo) -> str:
    return app.query_one(BarChart).render().plain


def drive_demo(app: Demo, scenario: Callable[[Pilot[None]], Awaitable[None]], size: tuple[int, int] = (120, 20)) -> None:
    async def run() -> None:
        async with app.run_test(size=size) as pilot:
            await pilot.pause()
            await scenario(pilot)

    asyncio.run(run())


def test_resizing_through_the_stages_drops_axis_then_label_then_note_and_keeps_the_overshoot() -> None:
    app = Demo([OVER])
    seen: dict[int, str] = {}

    async def scenario(pilot: Pilot[None]) -> None:
        for width in (120, 80, 60, 50, 40):
            await pilot.resize_terminal(width, 20)
            await pilot.pause()
            seen[width] = screen_text(app)
            assert app.is_running

    drive_demo(app, scenario)

    assert "150%" in seen[120] and "150%" in seen[80]
    assert all("150%" not in seen[w] for w in (60, 50, 40))
    assert all("950.00 / 300.00" in seen[w] for w in (120, 80, 60))
    assert all("950.00 / 300.00" not in seen[w] for w in (50, 40))
    assert all("day 12 of 28" in seen[w] for w in (120, 80, 60, 50))
    assert "day 12 of 28" not in seen[40]
    assert all("+650.00" in seen[w] for w in seen)


def test_below_the_minimum_a_message_names_the_size_and_resizing_back_restores_the_bars() -> None:
    app = Demo([OVER])
    seen: list[str] = []

    async def scenario(pilot: Pilot[None]) -> None:
        for size in ((39, 20), (120, 8), (30, 5), (1, 1), (120, 20)):
            await pilot.resize_terminal(*size)
            await pilot.pause()
            seen.append(screen_text(app))
            assert app.is_running

    drive_demo(app, scenario)

    assert "make the terminal at least 40x20 (it is 39x20)" in " ".join(seen[0].split())
    assert "v shows the table." in " ".join(seen[0].split())
    assert "make the terminal at least 120x10 (it is 120x8)" in " ".join(seen[1].split())
    assert "█" not in "".join(seen[:4])
    assert "█" in seen[4] and "+650.00" in seen[4]


def test_plain_when_small_shows_rows_instead_of_the_message() -> None:
    app = Demo([OVER], plain_when_small=True)
    seen: list[str] = []

    async def scenario(pilot: Pilot[None]) -> None:
        for size in ((30, 5), (120, 20)):
            await pilot.resize_terminal(*size)
            await pilot.pause()
            seen.append(screen_text(app))

    drive_demo(app, scenario)

    assert seen[0] == "2026-02-02  950.00 / 300.00  +650.00  day 12 of 28"[:30 - 1] + "…"
    assert "Too small" not in seen[0]
    assert "█" in seen[1]


def numbered(count: int) -> list[BarRow]:
    return [row(str(i), f"p{i:02}", group=None, value="0.5") for i in range(count)]


def test_cursor_keys_move_and_scroll_and_enter_posts_the_key() -> None:
    app = Demo(numbered(30))

    async def scenario(pilot: Pilot[None]) -> None:
        chart = app.query_one(BarChart)
        await pilot.press("j", "j", "j")
        assert chart.cursor_key == "3"
        await pilot.press("G")
        assert chart.cursor_key == "29"
        assert "p29" in screen_text(app) and "p00" not in screen_text(app)
        await pilot.press("k")
        assert chart.cursor_key == "28"
        await pilot.press("g", "g")
        assert chart.cursor_key == "0"
        assert "p00" in screen_text(app)
        await pilot.press("down", "down", "enter")
        await pilot.pause()
        await pilot.press("end", "enter")
        await pilot.pause()

    drive_demo(app, scenario, size=(80, 12))

    assert app.chosen == ["2", "29"]


def test_a_single_g_does_not_jump_and_another_key_cancels_it() -> None:
    app = Demo(numbered(10))

    async def scenario(pilot: Pilot[None]) -> None:
        chart = app.query_one(BarChart)
        await pilot.press("j", "j", "g", "j", "g")
        assert chart.cursor_key == "3"

    drive_demo(app, scenario, size=(80, 12))


def test_the_cursor_follows_its_row_when_rows_are_replaced() -> None:
    app = Demo(numbered(5))

    async def scenario(pilot: Pilot[None]) -> None:
        chart = app.query_one(BarChart)
        await pilot.press("j", "j")
        chart.show(numbered(5)[::-1], TOP, TICKS, "")
        assert chart.cursor_key == "2"
        chart.show(numbered(2), TOP, TICKS, "")
        assert chart.cursor_key == "1"
        chart.show(numbered(4), TOP, TICKS, "", cursor_key="3")
        assert chart.cursor_key == "3"

    drive_demo(app, scenario, size=(80, 12))


def test_no_rows_shows_the_empty_text_and_enter_posts_nothing() -> None:
    app = Demo([])

    async def scenario(pilot: Pilot[None]) -> None:
        await pilot.press("j", "enter", "G")
        assert screen_text(app) == "nothing here"

    drive_demo(app, scenario)

    assert app.chosen == []
