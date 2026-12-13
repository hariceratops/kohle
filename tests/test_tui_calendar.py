"""The calendar popup on the Accounts range.

Issue 172, design `dev/design/tui-panes-layout.md` §6."""

from datetime import date
from pathlib import Path

import pytest
import time_machine
from textual.binding import Binding
from textual.widgets import Static

from kohle.app.tui.tui import KohleApp
from kohle.app.tui.views import statement as statement_module
from kohle.app.tui.widgets.date_picker import BOX, CalendarPopup
from kohle.domain.domain_errors import DeviceIsReader, EndDatePrecedesStartDateError
from tests import test_tui_account_lines as lines
from tests.tui_helpers import drive, status, table_rows


def _popup(app: KohleApp) -> CalendarPopup:
    assert isinstance(app.screen, CalendarPopup)
    return app.screen


def _reads(monkeypatch) -> list[tuple]:
    reads: list[tuple] = []
    original = statement_module.QueryAccountStatement.execute

    def counted(self, *args):
        reads.append(args)
        return original(self, *args)

    monkeypatch.setattr(statement_module.QueryAccountStatement, "execute", counted)
    return reads


def _run(app: KohleApp, scenario, size: tuple[int, int] = (140, 40)) -> None:
    with time_machine.travel(lines.TODAY, tick=True):
        drive(app, scenario, size)


def test_down_opens_on_the_fields_date_and_focusing_alone_does_not(session_factory) -> None:
    app = lines._seed(session_factory)

    async def scenario(pilot) -> None:
        await pilot.pause()
        bar = lines.pane(app).bar
        await pilot.press("f")
        assert not isinstance(app.screen, CalendarPopup)
        await pilot.press("down")
        await pilot.pause()
        assert (_popup(app).field, _popup(app).cursor) == ("from", date(2026, 3, 1))
        await pilot.press("escape")
        await pilot.pause()
        await pilot.press("tab")
        assert bar.end_input.has_focus
        assert not isinstance(app.screen, CalendarPopup)
        await pilot.press("down")
        await pilot.pause()
        assert (_popup(app).field, _popup(app).cursor) == ("to", date(2026, 3, 30))

    _run(app, scenario)


def test_a_field_that_is_not_a_date_opens_on_the_applied_date(session_factory) -> None:
    app = lines._seed(session_factory)

    async def scenario(pilot) -> None:
        await pilot.pause()
        bar = lines.pane(app).bar
        await pilot.press("f")
        bar.start_input.value = "soon"
        await pilot.press("down")
        await pilot.pause()
        assert _popup(app).cursor == date(2026, 3, 1)

    _run(app, scenario)


def test_an_emptied_field_with_nothing_applied_opens_on_today(session_factory) -> None:
    app = lines._seed(session_factory)

    async def scenario(pilot) -> None:
        await pilot.pause()
        bar = lines.pane(app).bar
        bar.applied = None
        await pilot.press("f")
        bar.start_input.value = ""
        await pilot.press("down")
        await pilot.pause()
        assert _popup(app).cursor == lines.TODAY

    _run(app, scenario)


@pytest.mark.parametrize(
    ("keys", "expected"),
    [
        (["h"], date(2026, 3, 29)),
        (["left", "left"], date(2026, 3, 28)),
        (["l"], date(2026, 3, 31)),
        (["right"], date(2026, 3, 31)),
        (["k"], date(2026, 3, 23)),
        (["up"], date(2026, 3, 23)),
        (["j"], date(2026, 4, 6)),
        (["down"], date(2026, 4, 6)),
        (["left_square_bracket"], date(2026, 2, 28)),
        (["right_square_bracket"], date(2026, 4, 30)),
        (["left_curly_bracket"], date(2025, 3, 30)),
        (["right_curly_bracket"], date(2027, 3, 30)),
        (["l", "l", "t"], lines.TODAY),
    ],
)
def test_the_keys_move_the_cursor(session_factory, keys: list[str], expected: date) -> None:
    app = lines._seed(session_factory)

    async def scenario(pilot) -> None:
        await pilot.pause()
        await pilot.press("f", "tab", "down")
        await pilot.pause()
        await pilot.press(*keys)
        assert _popup(app).cursor == expected

    _run(app, scenario)


def test_the_cursor_crosses_month_edges_and_refused_days(session_factory) -> None:
    app = lines._seed(session_factory)

    async def scenario(pilot) -> None:
        await pilot.pause()
        await pilot.press("f", "tab", "down")
        await pilot.pause()
        popup = _popup(app)
        assert popup.refusal(date(2026, 3, 1)) is not None
        await pilot.press(*["h"] * 30)
        assert popup.cursor == date(2026, 2, 28)
        assert popup.refusal(popup.cursor) is not None
        await pilot.press("l")
        assert popup.cursor == date(2026, 3, 1)

    _run(app, scenario)


def test_the_end_of_time_leaves_the_cursor(session_factory) -> None:
    app = lines._seed(session_factory)

    async def scenario(pilot) -> None:
        await pilot.pause()
        await pilot.press("f", "tab")
        lines.pane(app).bar.end_input.value = "9999-12-31"
        await pilot.press("down", "l", "right_curly_bracket", "j")
        assert _popup(app).cursor == date(9999, 12, 31)

    _run(app, scenario)


def test_enter_applies_the_range_at_once_and_matches_the_cli(session_factory, monkeypatch) -> None:
    app = lines._seed(session_factory)

    async def scenario(pilot) -> None:
        await pilot.pause()
        pane = lines.pane(app)
        await pilot.press("f", "tab", "down", "right_square_bracket", "enter")
        await pilot.pause()
        assert not isinstance(app.screen, CalendarPopup)
        assert lines._range(app) == ("2026-03-01", "2026-04-30")
        assert pane.range == (date(2026, 3, 1), date(2026, 4, 30))
        lines._same_cells(table_rows(app, "accounts", 1), lines._cli_cells(session_factory, "2026-03-01", "2026-04-30"))
        assert pane.table.grid.has_focus

    _run(app, scenario)


def test_a_month_end_pick_clamps(session_factory) -> None:
    app = lines._seed(session_factory)

    async def scenario(pilot) -> None:
        await pilot.pause()
        bar = lines.pane(app).bar
        await pilot.press("f", "tab")
        bar.start_input.value = "2026-01-01"
        bar.end_input.value = "2026-01-31"
        await pilot.press("down", "right_square_bracket", "enter")
        await pilot.pause()
        assert bar.end_input.value == "2026-02-28"

    _run(app, scenario)


def test_the_days_the_range_refuses_are_dim_and_enter_on_one_says_why(session_factory, monkeypatch) -> None:
    app = lines._seed(session_factory)
    reads = _reads(monkeypatch)

    async def scenario(pilot) -> None:
        await pilot.pause()
        bar = lines.pane(app).bar
        await pilot.press("f", "tab", "down")
        await pilot.pause()
        to = _popup(app)
        assert [day for day in (date(2026, 3, d) for d in range(1, 32)) if to.refusal(day)] == [
            date(2026, 3, d) for d in range(1, 2)
        ]
        reads.clear()
        await pilot.press(*["h"] * 29)
        assert to.cursor == date(2026, 3, 1)
        await pilot.press("enter")
        await pilot.pause()
        assert isinstance(app.screen, CalendarPopup)
        assert status(app) == str(EndDatePrecedesStartDateError("2026-03-01", "2026-03-01"))
        assert bar.end_input.value == "2026-03-30"
        assert reads == []
        await pilot.press("escape")
        await pilot.pause()

        await pilot.press("shift+tab", "down")
        await pilot.pause()
        assert _popup(app).field == "from"
        assert [d for d in range(1, 32) if _popup(app).refusal(date(2026, 3, d))] == [30, 31]

    _run(app, scenario)


def test_escape_closes_and_queries_nothing(session_factory, monkeypatch) -> None:
    app = lines._seed(session_factory)
    reads = _reads(monkeypatch)

    async def scenario(pilot) -> None:
        await pilot.pause()
        bar = lines.pane(app).bar
        reads.clear()
        await pilot.press("f", "tab", "down", "right_square_bracket", "escape")
        await pilot.pause()
        assert not isinstance(app.screen, CalendarPopup)
        assert lines._range(app) == ("2026-03-01", "2026-03-30")
        assert reads == []
        assert bar.end_input.has_focus

    _run(app, scenario)


def test_a_typed_date_and_enter_still_applies(session_factory) -> None:
    app = lines._seed(session_factory)

    async def scenario(pilot) -> None:
        await pilot.pause()
        bar = lines.pane(app).bar
        await pilot.press("f", "tab")
        bar.end_input.value = "2026-04-15"
        await pilot.press("enter")
        await pilot.pause()
        assert lines.pane(app).range == (date(2026, 3, 1), date(2026, 4, 15))

    _run(app, scenario)


def test_the_views_keys_the_shells_keys_and_the_palette_do_not_act(session_factory, monkeypatch) -> None:
    app = lines._seed(session_factory)
    reads = _reads(monkeypatch)

    async def scenario(pilot) -> None:
        await pilot.pause()
        await pilot.press("f", "down")
        await pilot.pause()
        popup = _popup(app)
        reads.clear()
        before = (app.shell._current, status(app))
        await pilot.press("1", "2", "r", "u", "ctrl+r", "q", "i", "question_mark", "ctrl+p", "colon", "f", "m")
        await pilot.pause()
        assert app.screen is popup
        assert (app.shell._current, status(app)) == before
        assert reads == []
        assert popup.cursor == date(2026, 3, 1)

    _run(app, scenario)


def test_it_fits_80_by_24_and_a_resize_keeps_it_inside(session_factory) -> None:
    app = lines._seed(session_factory)

    async def scenario(pilot) -> None:
        await pilot.pause()
        await pilot.press("f", "tab", "down")
        await pilot.pause()
        box = _popup(app).query_one("#calendar", Static)
        assert (box.region.width, box.region.height) == (BOX.width, BOX.height)
        assert app.screen.region.contains_region(box.region)
        await pilot.resize_terminal(60, 20)
        await pilot.pause()
        assert app.screen.region.contains_region(box.region)
        assert not box.region.overlaps(lines.pane(app).bar.end_input.region)

    _run(app, scenario, (80, 24))


def test_on_a_reader_device_it_opens_picks_and_writes_nothing(session_factory) -> None:
    app = lines._seed(session_factory)
    app.reader = DeviceIsReader(Path("config.toml"))

    async def scenario(pilot) -> None:
        await pilot.pause()
        await pilot.press("f", "tab", "down", "right_square_bracket", "enter")
        await pilot.pause()
        assert lines._range(app) == ("2026-03-01", "2026-04-30")

    _run(app, scenario)
    assert lines.cli(["ledger-entries", "list", "Checking", "--from", "2026-03-01", "--to", "2026-04-30"], session_factory).exit_code == 0


def test_the_help_lists_the_calendar_keys_under_their_own_heading(session_factory) -> None:
    app = lines._seed(session_factory)

    async def scenario(pilot) -> None:
        await pilot.pause()
        await pilot.press("question_mark")
        await pilot.pause()
        sections = dict(app.screen.sections)
        keys = dict(sections["Calendar"])

        def shown(*names: str) -> str:
            return " ".join(app.get_key_display(Binding(name, "")) for name in names)

        assert list(sections)[-1] == "Calendar"
        assert keys[shown("down")] == "Open the calendar"
        assert keys[shown("h", "left")] == "Day back"
        assert keys[shown("left_square_bracket")] == "Month back"
        assert keys[shown("left_curly_bracket")] == "Year back"
        assert keys[shown("t")] == "Today"
        assert keys[shown("enter")] == "Choose the day"
        assert keys[shown("escape")] == "Close"

    _run(app, scenario)
