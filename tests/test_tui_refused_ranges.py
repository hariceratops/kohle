"""A refused range keeps the last good range and turns the field red.

Issue 171, design `dev/design/tui-panes-layout.md` §5."""

from datetime import date

import time_machine
from rich.color import Color as RichColor
from textual.color import Color

from kohle.app.tui import colours
from kohle.app.tui.views import statement as statement_module
from kohle.domain.domain_errors import EndDatePrecedesStartDateError
from tests import test_tui_account_lines as lines
from tests import test_tui_spending as spending
from tests.tui_helpers import cli, drive, status, table_rows


def _red(bar) -> list[str]:
    return [name for name, box in (("from", bar.start_input), ("to", bar.end_input)) if box.has_class("-refused")]


def test_accounts_a_to_equal_to_the_from_keeps_the_lines_and_marks_to(session_factory, monkeypatch) -> None:
    app = lines._seed(session_factory)
    reads: list[tuple] = []
    original = statement_module.QueryAccountStatement.execute

    def counted(self, *args):
        reads.append(args)
        return original(self, *args)

    monkeypatch.setattr(statement_module.QueryAccountStatement, "execute", counted)

    async def scenario(pilot) -> None:
        await pilot.pause()
        pane = lines.pane(app)
        before = table_rows(app, "accounts", 1)
        applied = pane.range
        assert before
        reads.clear()
        await pilot.press("f")
        pane.bar.start_input.value = "2026-03-10"
        pane.bar.end_input.focus()
        pane.bar.end_input.value = "2026-03-10"
        await pilot.press("enter")
        await pilot.pause()
        refused = cli(["ledger-entries", "list", "Checking", "--from", "2026-03-10", "--to", "2026-03-10"], session_factory)
        assert refused.output == f"Error: {status(app)}\n"
        assert status(app) == str(EndDatePrecedesStartDateError("2026-03-10", "2026-03-10"))
        assert reads == []
        assert table_rows(app, "accounts", 1) == before
        assert pane.range == applied
        assert _red(pane.bar) == ["to"]

        pane.bar.end_input.value = "2026-03-30"
        await pilot.press("enter")
        await pilot.pause()
        assert _red(pane.bar) == []
        assert pane.range == (date(2026, 3, 10), date(2026, 3, 30))

    with time_machine.travel(lines.TODAY, tick=True):
        drive(app, scenario)


def test_spending_a_to_after_today_keeps_the_bars_and_escape_clears(session_factory) -> None:
    app = spending._seed(session_factory)

    async def scenario(pilot) -> None:
        await pilot.press("3")
        await pilot.pause()
        view = spending._view(app)
        before = list(spending._chart(app).rows)
        applied = view.range
        await pilot.press("f")
        view.bar.end_input.focus()
        view.bar.end_input.value = "2026-07-01"
        await pilot.press("enter")
        await pilot.pause()
        assert status(app) == "to: 2026-07-01 is after today"
        assert list(spending._chart(app).rows) == before
        assert view.range == applied
        assert _red(view.bar) == ["to"]

        await pilot.press("escape")
        await pilot.pause()
        assert _red(view.bar) == []
        assert view.bar.end_input.value == applied[1].isoformat()

    with time_machine.travel(spending.TODAY, tick=True):
        drive(app, scenario)


def test_a_bad_date_in_from_marks_from_though_to_was_typed(session_factory) -> None:
    app = spending._seed(session_factory)

    async def scenario(pilot) -> None:
        await pilot.press("3")
        await pilot.pause()
        view = spending._view(app)
        await pilot.press("f")
        view.bar.start_input.value = "2026-13-01"
        view.bar.end_input.focus()
        view.bar.end_input.value = "2026-06-05"
        await pilot.press("enter")
        await pilot.pause()
        assert status(app) == "from: '2026-13-01' is not a date YYYY-MM-DD"
        assert _red(view.bar) == ["from"]

        view.bar.start_input.value = "2026-06-01"
        view.bar.end_input.value = "2026-07-01"
        await pilot.press("enter")
        await pilot.pause()
        assert _red(view.bar) == ["to"]

    with time_machine.travel(spending.TODAY, tick=True):
        drive(app, scenario)


def test_r_clears_the_mark(session_factory) -> None:
    app = spending._seed(session_factory)

    async def scenario(pilot) -> None:
        await pilot.press("3")
        await pilot.pause()
        view = spending._view(app)
        await pilot.press("f")
        view.bar.end_input.focus()
        view.bar.end_input.value = "2026-07-01"
        await pilot.press("enter")
        await pilot.pause()
        assert _red(view.bar)
        await pilot.press("escape")
        await pilot.press("r")
        await pilot.pause()
        assert _red(view.bar) == []

    with time_machine.travel(spending.TODAY, tick=True):
        drive(app, scenario)


def test_a_refused_step_marks_nothing(session_factory) -> None:
    app = spending._seed(session_factory)

    async def scenario(pilot) -> None:
        await pilot.press("3", "right_square_bracket")
        await pilot.pause()
        assert status(app) == "to: 2026-07-30 is after today"
        assert _red(spending._view(app).bar) == []

    with time_machine.travel(spending.TODAY, tick=True):
        drive(app, scenario)


def test_the_red_is_the_error_red(session_factory) -> None:
    app = spending._seed(session_factory)

    async def scenario(pilot) -> None:
        await pilot.press("3")
        await pilot.pause()
        view = spending._view(app)
        await pilot.press("f")
        view.bar.end_input.focus()
        view.bar.end_input.value = "2026-07-01"
        await pilot.press("enter")
        await pilot.pause()
        style = view.bar.end_input.styles
        error = Color.parse("ansi_red")
        assert style.color == error
        assert style.border_top[1] == error
        assert error.ansi == RichColor.parse(colours.ERROR).number

    with time_machine.travel(spending.TODAY, tick=True):
        drive(app, scenario)
