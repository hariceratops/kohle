"""The Spending view. Design `dev/design/tui-graphs.md` §5, §9, §12 (165)."""

import re
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
import time_machine
from rich.text import Text
from textual.binding import Binding

from kohle.app.tui import colours
from kohle.app.tui.tui import KohleApp
from kohle.app.tui.views.spending import (
    SpendingView,
    below_zero_text,
    spending_bars,
    spending_strip,
)
from kohle.app.tui.widgets.charts.bar_chart import BarChart
from kohle.core.result import Result
from kohle.domain.domain_errors import AccountError, DeviceIsReader
from kohle.use_cases.spending import QuerySpending, SpendingRow
from tests.tui_helpers import chart_text, cli, drive, help_lines, status

TODAY = date(2026, 6, 30)


def _seed(session_factory, reader: DeviceIsReader | None = None) -> KohleApp:
    for args in (
        ["account", "add", "People", "--type", "asset"],
        ["account", "add", "Unclassified Expense"],
        ["account", "add", "Food"],
        ["account", "add", "Groceries", "--parent", "Food"],
        ["account", "add", "Restaurants", "--parent", "Food"],
        ["account", "add", "Rent"],
        ["account", "add", "Gifts"],
        ["account", "add", "Cash", "--type", "asset"],
    ):
        assert cli(args, session_factory).exit_code == 0
    for day, amount, account, refund in (
        ("2026-06-03", "450", "Groceries", False),
        ("2026-06-05", "150", "Restaurants", False),
        ("2026-06-01", "600", "Rent", False),
        ("2026-06-09", "24.56", "Unclassified Expense", False),
        ("2026-06-10", "10", "Gifts", True),
    ):
        sides = ("--from", account, "--to", "Cash") if refund else ("--from", "Cash", "--to", account)
        assert cli(["record", day, "x", amount, *sides], session_factory).exit_code == 0
    return KohleApp(session_factory, Path("test.db"), reader)


def _view(app: KohleApp) -> SpendingView:
    return app.shell.query_one(SpendingView)


def _chart(app: KohleApp) -> BarChart:
    return _view(app).query_one(BarChart)


def _cli_levels(session_factory, *args: str) -> dict[str | None, list[tuple[str, str, str]]]:
    """`kohle-cli report spending`'s rows as (name, spent, share), by parent name (None at the top)."""
    with time_machine.travel(TODAY, tick=True):
        output = cli(["report", "spending", *args], session_factory).output
    levels: dict[str | None, list[tuple[str, str, str]]] = {None: []}
    parent: str | None = None
    for line in output.splitlines()[2:-1]:
        label, spent, share = re.split(r"\s{2,}", line.strip())
        if label.startswith("|- "):
            levels[parent].append((label.removeprefix("|- "), spent, share))
            continue
        name = label.removesuffix("/")
        levels[None].append((name, spent, share))
        if label.endswith("/"):
            parent = name
            levels[parent] = []
    return levels


def _shown(app: KohleApp) -> list[tuple[str, str, str]]:
    shown = []
    for bar in _chart(app).rows:
        spent, share = bar.label.plain.split("  ")
        shown.append((bar.name.removesuffix("/"), spent, share))
    return shown


def _status_style(app: KohleApp) -> str:
    content = app.shell.status_bar.content
    assert isinstance(content, Text)
    return str(content.style)


def _text(widget) -> str:
    content = widget.content
    return content.plain if isinstance(content, Text) else str(content)


def _row(account_id: int, name: str, spent: str, parent_id: int | None = None, has_children: bool = False) -> SpendingRow:
    share = None if Decimal(spent) < 0 else Decimal("0.5")
    return SpendingRow(account_id, name, parent_id, 0 if parent_id is None else 1, Decimal(spent), share, has_children)


# pure


def test_bars_are_the_rows_at_or_above_zero_on_one_money_scale() -> None:
    level = [_row(1, "Food", "600", has_children=True), _row(2, "Idle", "0"), _row(3, "Gifts", "-10")]

    bars = spending_bars(level)

    assert [(b.key, b.name, b.value, b.mark, b.overshoot, b.note, b.group) for b in bars] == [
        ("1", "Food/", Decimal(600), None, None, None, None),
        ("2", "Idle", Decimal(0), None, None, None, None),
    ]
    assert [b.label.plain for b in bars] == ["600.00  50.0%", "0.00  50.0%"]
    assert all(not b.label.spans for b in bars)


def test_below_zero_text_lists_only_the_negative_rows() -> None:
    level = [_row(1, "Food", "600"), _row(2, "Gifts", "-10"), _row(3, "Returns", "-3.2")]

    text = below_zero_text(level)

    assert text is not None and text.plain == "Below zero: Gifts -10.00 · Returns -3.20"
    assert below_zero_text(level[:1]) is None


def test_the_strip_totals_the_level_with_negatives_and_names_the_path() -> None:
    level = [_row(1, "Food", "600"), _row(2, "Gifts", "-10")]
    start, end = date(2026, 6, 1), date(2026, 6, 30)

    top = spending_strip(level, start, end, [])
    drilled = spending_strip(level, start, end, ["Food", "Groceries"])

    assert top.plain == "Net spending 590.00, 2026-06-01 to 2026-06-30 · all categories"
    assert drilled.plain == "Net spending 590.00, 2026-06-01 to 2026-06-30 · Food › Groceries"


# the screen


def test_spending_starts_on_thirty_days_ending_today_and_matches_the_cli(session_factory) -> None:
    app = _seed(session_factory)
    expected = _cli_levels(session_factory)

    async def scenario(pilot) -> None:
        await pilot.press("3")
        await pilot.pause()
        view = _view(app)
        assert app.shell._current == "spending"
        assert view.range == (date(2026, 6, 1), TODAY)
        assert (view.bar.start_input.value, view.bar.end_input.value) == ("2026-06-01", "2026-06-30")
        assert _shown(app) == [r for r in expected[None] if not r[1].startswith("-")]
        assert _text(view.below) == "Below zero: Gifts -10.00"
        assert _text(view.strip) == "Net spending 1214.56, 2026-06-01 to 2026-06-30 · all categories"
        assert app.focused is _chart(app)

    with time_machine.travel(TODAY, tick=True):
        drive(app, scenario)


def test_the_default_range_is_the_cli_default(session_factory) -> None:
    app = _seed(session_factory)

    async def scenario(pilot) -> None:
        await pilot.press("3")
        await pilot.pause()
        assert _view(app).range == (date(2026, 6, 2), date(2026, 7, 1))
        total = _text(_view(app).strip).split(" · ")[0]
        assert total == "Net spending 614.56, 2026-06-02 to 2026-07-01"

    with time_machine.travel(date(2026, 7, 1), tick=True):
        drive(app, scenario)


def test_bars_are_largest_first_and_share_one_scale(session_factory) -> None:
    app = _seed(session_factory)

    async def scenario(pilot) -> None:
        await pilot.press("3")
        await pilot.pause()
        lines = chart_text(app, "spending").splitlines()
        assert [b.name for b in _chart(app).rows] == ["Food/", "Rent", "Unclassified Expense"]
        food, rent, unclassified = (next(ln for ln in lines if ln.lstrip().startswith(n)) for n in ("Food/", "Rent", "Unclassified"))
        assert food.count("█") == rent.count("█") > 20
        assert 0 < unclassified.count("█") + unclassified.count("▌") + unclassified.count("▏") < food.count("█") // 10
        assert "600.00  49.0%" in food

    with time_machine.travel(TODAY, tick=True):
        drive(app, scenario)


def test_enter_drills_over_the_same_range_and_matches_the_cli_level(session_factory) -> None:
    app = _seed(session_factory)
    expected = _cli_levels(session_factory)

    async def scenario(pilot) -> None:
        await pilot.press("3", "enter")
        await pilot.pause()
        view = _view(app)
        assert view.path == [(view.path[0][0], "Food")]
        assert _shown(app) == expected["Food"]
        assert _text(view.strip) == "Net spending 600.00, 2026-06-01 to 2026-06-30 · Food"
        assert chart_text(app, "spending").count("█") > 0
        assert view.range == (date(2026, 6, 1), TODAY)

    with time_machine.travel(TODAY, tick=True):
        drive(app, scenario)


def test_enter_on_a_leaf_says_it_has_no_sub_accounts(session_factory) -> None:
    app = _seed(session_factory)

    async def scenario(pilot) -> None:
        await pilot.press("3", "j", "enter")
        await pilot.pause()
        assert status(app) == "Rent has no sub-accounts"
        assert _status_style(app) == ""
        assert _view(app).path == []
        assert _chart(app).cursor_key == _chart(app).rows[1].key

    with time_machine.travel(TODAY, tick=True):
        drive(app, scenario)


def test_escape_goes_up_to_the_category_then_is_the_global_back(session_factory) -> None:
    app = _seed(session_factory)

    async def scenario(pilot) -> None:
        await pilot.press("2", "3", "enter", "j")
        await pilot.pause()
        assert _chart(app).cursor == 1
        await pilot.press("escape")
        await pilot.pause()
        assert _view(app).path == []
        assert app.shell._current == "spending"
        assert _chart(app).cursor_key == _chart(app).rows[0].key
        assert _text(_view(app).strip).endswith("all categories")

        await pilot.press("escape")
        await pilot.pause()
        assert app.shell._current == "net-worth"

    with time_machine.travel(TODAY, tick=True):
        drive(app, scenario)


def test_brackets_step_by_the_range_length_and_a_step_past_today_is_refused(session_factory) -> None:
    app = _seed(session_factory)

    async def scenario(pilot) -> None:
        await pilot.press("3", "left_square_bracket")
        await pilot.pause()
        view = _view(app)
        assert view.range == (date(2026, 5, 2), date(2026, 5, 31))
        assert (view.bar.start_input.value, view.bar.end_input.value) == ("2026-05-02", "2026-05-31")

        await pilot.press("right_square_bracket")
        await pilot.pause()
        assert view.range == (date(2026, 6, 1), TODAY)
        assert _shown(app)

        await pilot.press("right_square_bracket")
        await pilot.pause()
        assert status(app) == "to: 2026-07-30 is after today"
        assert view.range == (date(2026, 6, 1), TODAY)
        assert _shown(app)
        assert not view.bar.start_input.has_class("-refused")
        assert not view.bar.end_input.has_class("-refused")

    with time_machine.travel(TODAY, tick=True):
        drive(app, scenario)


def test_a_typed_range_applies_with_enter_and_keeps_the_level(session_factory) -> None:
    app = _seed(session_factory)
    expected = _cli_levels(session_factory, "--from", "2026-06-01", "--to", "2026-06-04")

    async def scenario(pilot) -> None:
        await pilot.press("3", "enter", "f")
        view = _view(app)
        view.bar.start_input.value = "2026-06-01"
        view.bar.end_input.value = "2026-06-04"
        await pilot.press("enter")
        await pilot.pause()
        assert view.range == (date(2026, 6, 1), date(2026, 6, 4))
        assert [name for _, name in view.path] == ["Food"]
        assert _shown(app) == expected["Food"] == [("Groceries", "450.00", "100.0%")]
        assert app.focused is _chart(app)

    with time_machine.travel(TODAY, tick=True):
        drive(app, scenario)


def test_a_range_change_that_empties_the_drilled_category_still_lets_escape_go_up(session_factory) -> None:
    app = _seed(session_factory)

    async def scenario(pilot) -> None:
        await pilot.press("3", "enter", "left_square_bracket")
        await pilot.pause()
        assert chart_text(app, "spending").strip() == "No spending under Food in this range"
        await pilot.press("escape")
        await pilot.pause()
        assert _view(app).path == []
        assert chart_text(app, "spending").strip() == "No spending in this range"

    with time_machine.travel(TODAY, tick=True):
        drive(app, scenario)


def test_bad_input_shows_the_clis_message_and_keeps_the_last_range(session_factory) -> None:
    app = _seed(session_factory)
    attempts = [
        ("2026-06-01", "2026-07-01", "to: 2026-07-01 is after today", ["--to", "2026-07-01"],
         "Invalid value for --to: 2026-07-01 is after today"),
        ("2026-06-10", "2026-06-05", "from: 2026-06-10 is after the last date 2026-06-05",
         ["--from", "2026-06-10", "--to", "2026-06-05"], "Invalid value for --from: 2026-06-10 is after the last date 2026-06-05"),
        ("2026-13-01", "2026-06-05", "from: '2026-13-01' is not a date YYYY-MM-DD", None, ""),
    ]

    async def scenario(pilot) -> None:
        await pilot.press("3")
        await pilot.pause()
        view = _view(app)
        before = list(_chart(app).rows)
        for start, end, message, argv, cli_text in attempts:
            await pilot.press("f")
            view.bar.start_input.value = start
            view.bar.end_input.value = end
            await pilot.press("enter")
            await pilot.pause()
            assert status(app) == message
            assert view.range == (date(2026, 6, 1), TODAY)
            assert _chart(app).rows == before
            if argv:
                with time_machine.travel(TODAY, tick=True):
                    assert cli_text in cli(["report", "spending", *argv], app.make_session).output

    with time_machine.travel(TODAY, tick=True):
        drive(app, scenario)


def test_an_emptied_field_means_its_default(session_factory) -> None:
    app = _seed(session_factory)

    async def scenario(pilot) -> None:
        await pilot.press("3", "f")
        view = _view(app)
        view.bar.start_input.value = ""
        view.bar.end_input.value = "2026-06-20"
        await pilot.press("enter")
        await pilot.pause()
        assert view.range == (date(2026, 5, 22), date(2026, 6, 20))

    with time_machine.travel(TODAY, tick=True):
        drive(app, scenario)


def test_no_spending_is_one_line(session_factory) -> None:
    app = _seed(session_factory)

    async def scenario(pilot) -> None:
        await pilot.press("3", "f")
        view = _view(app)
        view.bar.start_input.value = "2026-01-01"
        view.bar.end_input.value = "2026-01-31"
        await pilot.press("enter")
        await pilot.pause()
        assert chart_text(app, "spending").strip() == "No spending in this range"
        assert _text(view.below) == ""
        assert _text(view.strip) == "Net spending 0.00, 2026-01-01 to 2026-01-31 · all categories"

    with time_machine.travel(TODAY, tick=True):
        drive(app, scenario)


def test_a_level_of_only_refunds_says_so_and_lists_them(session_factory) -> None:
    app = _seed(session_factory)

    async def scenario(pilot) -> None:
        await pilot.press("3", "f")
        view = _view(app)
        view.bar.start_input.value = "2026-06-10"
        view.bar.end_input.value = "2026-06-10"
        await pilot.press("enter")
        await pilot.pause()
        assert chart_text(app, "spending").strip() == "No spending above zero in this range"
        assert _text(view.below) == "Below zero: Gifts -10.00"

    with time_machine.travel(TODAY, tick=True):
        drive(app, scenario)


def test_below_the_minimum_the_rows_are_plain_text_and_enter_still_drills(session_factory) -> None:
    app = _seed(session_factory)

    async def scenario(pilot) -> None:
        await pilot.press("3")
        await pilot.resize_terminal(34, 14)
        await pilot.pause()
        plain = chart_text(app, "spending")
        assert "Too small" not in plain
        assert "Food/" in plain and "600.00" in plain
        assert not any(ch in plain for ch in "█▏▎▍▌▋▊▉│»")
        await pilot.press("enter")
        await pilot.pause()
        assert [name for _, name in _view(app).path] == ["Food"]
        assert "Groceries" in chart_text(app, "spending")
        await pilot.press("escape")
        await pilot.pause()
        assert _view(app).path == []

    with time_machine.travel(TODAY, tick=True):
        drive(app, scenario)


def test_forty_categories_scroll_with_j_G_and_gg(session_factory) -> None:
    for args in (["account", "add", "People", "--type", "asset"], ["account", "add", "Cash", "--type", "asset"]):
        assert cli(args, session_factory).exit_code == 0
    for i in range(1, 41):
        name = f"Cat{i:02d}"
        assert cli(["account", "add", name], session_factory).exit_code == 0
        assert cli(["record", "2026-06-02", "x", str(1000 - i), "--from", "Cash", "--to", name], session_factory).exit_code == 0
    app = KohleApp(session_factory, Path("test.db"), None)

    async def scenario(pilot) -> None:
        await pilot.press("3")
        await pilot.resize_terminal(140, 30)
        await pilot.pause()
        chart = _chart(app)
        assert len(chart.rows) == 40 and 10 <= chart.size.height < 40
        assert "Cat01" in chart_text(app, "spending") and "Cat40" not in chart_text(app, "spending")

        await pilot.press("j", "j", "j")
        assert chart.cursor == 3
        await pilot.press("G")
        await pilot.pause()
        assert chart.cursor == 39
        assert "Cat40" in chart_text(app, "spending") and "Cat01" not in chart_text(app, "spending")
        await pilot.press("g", "g")
        await pilot.pause()
        assert chart.cursor == 0
        assert "Cat01" in chart_text(app, "spending")
        await pilot.press("end", "home")
        assert chart.cursor == 0

    with time_machine.travel(TODAY, tick=True):
        drive(app, scenario)


def test_it_works_on_a_reader_device(session_factory) -> None:
    app = _seed(session_factory, DeviceIsReader(Path("config.toml")))
    expected = _cli_levels(session_factory)

    async def scenario(pilot) -> None:
        await pilot.press("3", "enter")
        await pilot.pause()
        assert _shown(app) == expected["Food"]
        assert not status(app)

    with time_machine.travel(TODAY, tick=True):
        drive(app, scenario)


def test_a_failed_read_shows_the_error_and_empties_the_screen(session_factory, monkeypatch: pytest.MonkeyPatch) -> None:
    app = _seed(session_factory)

    async def scenario(pilot) -> None:
        await pilot.press("3")
        await pilot.pause()
        assert _chart(app).rows
        monkeypatch.setattr(QuerySpending, "execute", lambda self, *a: Result.err(AccountError("the tree is gone")))
        await pilot.press("r")
        await pilot.pause()
        assert status(app) == "the tree is gone"
        assert _status_style(app) == colours.ERROR
        assert _chart(app).rows == []
        assert _view(app).range == (date(2026, 6, 1), TODAY)

    with time_machine.travel(TODAY, tick=True):
        drive(app, scenario)


def test_the_key_the_help_and_the_palette_entry_exist(session_factory) -> None:
    app = _seed(session_factory)

    async def scenario(pilot) -> None:
        await pilot.press("3")
        await pilot.pause()
        assert app.shell.query_one("#spending").id == "spending"
        shown = dict(await help_lines(pilot))
        assert shown["3"] == "Spending"
        assert {"f", "[", "]"} <= set(shown)
        keys = {b.key for b in Binding.make_bindings(SpendingView.BINDINGS)}
        assert keys == {"f", "left_square_bracket", "right_square_bracket", "escape"}
        assert "Spending" in [c.title for c in app.get_system_commands(app.shell)]

    with time_machine.travel(TODAY, tick=True):
        drive(app, scenario)
