"""The Budget screen's bars and the `v` toggle. Design `dev/design/tui-graphs.md`
§4, §7, §9, §12 (164)."""

from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
import time_machine
from rich.text import Text
from textual.geometry import Size
from textual.widgets import ContentSwitcher

from kohle.app.tui import colours
from kohle.app.tui.tui import KohleApp
from kohle.app.tui.views.budget import (
    OVERSHOOT_TOP,
    TICKS,
    BudgetView,
    budget_bars,
    budget_totals,
)
from kohle.app.tui.widgets.charts.bar_chart import BarChart, render_bars
from kohle.core.result import Result
from kohle.domain.domain_errors import CapError
from kohle.use_cases.budgeting import BudgetReport, BudgetRow, Period, QueryBudget
from tests.test_tui_reports import BUDGET_TODAY, _cli_budget, _seed_budget
from tests.tui_helpers import chart_text, cli, drive, help_lines, status, table_rows

SUMMARY = ("Unclassified Expense", "(uncapped)")


def _view(app: KohleApp) -> BudgetView:
    return app.shell.query_one(BudgetView)


def _chart(app: KohleApp) -> BarChart:
    return _view(app).query_one(BarChart)


def _cap_rows(rows: list[list[str]]) -> list[list[str]]:
    return [r for r in rows if r[0] not in SUMMARY]


def _flat(text: str) -> str:
    return " ".join(text.split())


def _row(account: str, start: str, spent: str, cap: str = "300", day: int | None = None) -> BudgetRow:
    first = date.fromisoformat(start)
    return BudgetRow(account, Period(first, first.replace(day=28), Decimal(cap), False), Decimal(spent), day)


OVER_REPORT = BudgetReport(
    [_row("Food", "2026-01-01", "100"), _row("Food", "2026-02-01", "950", day=12)], Decimal(7), Decimal(0)
)


def _red(line: Text) -> list[str]:
    return [line.plain[s.start : s.end] for s in line.spans if s.style == colours.ERROR]


# pure


def test_budget_bars_scale_each_period_to_its_own_cap() -> None:
    bars = budget_bars(OVER_REPORT)

    assert [(b.group, b.name, b.key) for b in bars] == [
        ("Food", "2026-01-01", "Food/2026-01-01"),
        ("Food", "2026-02-01", "Food/2026-02-01"),
    ]
    assert [(b.value, b.mark) for b in bars] == [(Decimal(100) / 300, Decimal(1)), (Decimal(950) / 300, Decimal(1))]
    assert [b.label.plain for b in bars] == ["100.00 / 300.00", "950.00 / 300.00"]
    assert [b.overshoot for b in bars] == [None, "+650.00"]
    assert [b.note for b in bars] == [None, "day 12 of 28"]
    assert OVERSHOOT_TOP == Decimal("1.5")
    assert [(t.at, t.label) for t in TICKS] == [(0, "0"), (1, "cap"), (Decimal("1.5"), "150%")]


def test_a_cap_of_zero_is_clipped_when_spent_and_empty_when_not() -> None:
    report = BudgetReport([_row("Fun", "2026-01-01", "5", "0"), _row("Fun", "2026-02-01", "0", "0")], Decimal(0), Decimal(0))

    spent, idle = budget_bars(report)

    assert spent.value > OVERSHOOT_TOP
    assert spent.overshoot == "+5.00"
    assert idle.value == 0
    assert idle.overshoot is None


def test_a_refunded_period_draws_no_bar_and_labels_the_negative_figure() -> None:
    (bar,) = budget_bars(BudgetReport([_row("Food", "2026-01-01", "-20")], Decimal(0), Decimal(0)))

    assert bar.label.plain == "-20.00 / 300.00"
    assert bar.value <= 0


def test_totals_name_the_two_uncapped_figures() -> None:
    assert budget_totals(OVER_REPORT).plain == "Unclassified Expense 7.00 · (uncapped) 0.00"


@pytest.mark.parametrize("width", range(40, 121))
def test_the_overshoot_is_red_and_whole_at_every_width_from_the_minimum(width: int) -> None:
    bars = budget_bars(OVER_REPORT)

    lines = render_bars(bars, OVERSHOOT_TOP, TICKS, Size(width, 20), 0, 0)

    over = next(line for line in lines if "+650.00" in line.plain)
    assert "+650.00" in _red(over)
    assert all("+" not in line.plain for line in lines if line is not over)


# the screen


def test_one_bar_per_cli_cap_period_row_labelled_and_noted(session_factory) -> None:
    app = _seed_budget(session_factory)
    expected = _cap_rows(_cli_budget(session_factory))

    async def scenario(pilot) -> None:
        await pilot.press("4", "v")
        await pilot.pause()
        rows = _chart(app).rows
        assert [r.key for r in rows] == [f"{e[0]}/{e[1]}" for e in expected]
        assert [r.group for r in rows] == [e[0] for r in rows for e in [r.key.split("/")]]
        for bar, row in zip(rows, expected, strict=True):
            _, start, _, cap, spent, _, note = row
            assert bar.name == start
            assert bar.label.plain == f"{spent} / {cap}"
            assert (bar.overshoot is not None) == ("over" in note)
            assert (bar.note is not None) == ("partial day" in note)
            if bar.note:
                assert bar.note == note.split("partial ")[1]

    with time_machine.travel(BUDGET_TODAY, tick=True):
        drive(app, scenario)


def test_red_fill_appears_exactly_on_the_over_cap_rows(session_factory) -> None:
    app = _seed_budget(session_factory)

    async def scenario(pilot) -> None:
        await pilot.press("4", "v")
        await pilot.pause()
        chart = _chart(app)
        assert any(r.overshoot for r in chart.rows)
        for bar in chart.rows:
            lines = render_bars([bar], chart.top, chart.ticks, Size(120, 6), 0, 0)
            red = [text for line in lines for text in _red(line)]
            assert bool(red) == (bar.overshoot is not None), bar.key
            if bar.overshoot:
                assert bar.overshoot in red

    with time_machine.travel(BUDGET_TODAY, tick=True):
        drive(app, scenario)


def test_a_far_overshoot_ends_in_a_red_guillemet_beside_its_amount(session_factory) -> None:
    app = _seed_budget(session_factory)

    async def scenario(pilot) -> None:
        await pilot.press("4", "v")
        await pilot.pause()
        line = next(line for line in chart_text(app, "budget").splitlines() if "950.00 / 300.00" in line)
        assert "»" in line
        assert "+650.00" in line
        assert "day 12 of 28" in line

    with time_machine.travel(BUDGET_TODAY, tick=True):
        drive(app, scenario)


def test_totals_are_text_equal_to_the_clis_two_summary_rows(session_factory) -> None:
    app = _seed_budget(session_factory)
    summary = {r[0]: r[4] for r in _cli_budget(session_factory) if r[0] in SUMMARY}

    async def scenario(pilot) -> None:
        await pilot.press("4", "v")
        await pilot.pause()
        totals = _view(app).totals
        assert str(totals.content) == (
            f"Unclassified Expense {summary['Unclassified Expense']} · (uncapped) {summary['(uncapped)']}"
        )
        assert summary["Unclassified Expense"] == "7.00"
        assert all(r.name not in SUMMARY for r in _chart(app).rows)

    with time_machine.travel(BUDGET_TODAY, tick=True):
        drive(app, scenario)


def test_v_round_trip_leaves_the_table_rows_and_cursor_unchanged(session_factory) -> None:
    app = _seed_budget(session_factory)

    async def scenario(pilot) -> None:
        await pilot.press("4")
        await pilot.pause()
        switcher = _view(app).query_one(ContentSwitcher)
        assert switcher.current == "budget-table"
        await pilot.press("j", "j")
        rows, cursor = table_rows(app, "budget"), _view(app).table.grid.cursor_row
        assert cursor == 2

        await pilot.press("v")
        assert switcher.current == "budget-chart"
        assert app.focused is _chart(app)
        await pilot.press("v")

        assert switcher.current == "budget-table"
        assert table_rows(app, "budget") == rows
        assert _view(app).table.grid.cursor_row == cursor
        assert app.focused is _view(app).table.grid

    with time_machine.travel(BUDGET_TODAY, tick=True):
        drive(app, scenario)


def test_the_mode_survives_leaving_the_screen(session_factory) -> None:
    app = _seed_budget(session_factory)

    async def scenario(pilot) -> None:
        await pilot.press("4", "v", "1", "4")
        await pilot.pause()
        assert _view(app).query_one(ContentSwitcher).current == "budget-chart"
        assert app.focused is _chart(app)

    with time_machine.travel(BUDGET_TODAY, tick=True):
        drive(app, scenario)


def test_a_range_applied_in_chart_mode_changes_both_panes(session_factory) -> None:
    app = _seed_budget(session_factory)
    explicit = _cap_rows(_cli_budget(session_factory, "--from", "2026-01-10", "--to", "2026-02-05"))

    async def scenario(pilot) -> None:
        await pilot.press("4", "v", "f")
        view = _view(app)
        view.bar.start_input.value = "2026-01-10"
        view.bar.end_input.value = "2026-02-05"
        await pilot.press("enter")
        await pilot.pause()

        assert [r.key for r in _chart(app).rows] == [f"{e[0]}/{e[1]}" for e in explicit]
        assert _cap_rows(table_rows(app, "budget")) == explicit
        assert "2026-01-10 to 2026-02-05" in str(view.strip.content)
        assert app.focused is _chart(app)

        await pilot.press("f")
        view.bar.start_input.value = "2026-02-02"
        view.bar.end_input.value = "2026-02-01"
        await pilot.press("escape")
        await pilot.pause()
        assert app.focused is _chart(app)
        assert view.bar.start_input.value == "2026-01-10"

    with time_machine.travel(BUDGET_TODAY, tick=True):
        drive(app, scenario)


def test_a_refused_range_keeps_the_chart(session_factory) -> None:
    app = _seed_budget(session_factory)

    async def scenario(pilot) -> None:
        await pilot.press("4", "v")
        before = list(_chart(app).rows)
        await pilot.press("f")
        _view(app).bar.end_input.value = "2026-02-13"
        await pilot.press("enter")
        await pilot.pause()
        assert status(app) == "to: 2026-02-13 is after today"
        assert _chart(app).rows == before

    with time_machine.travel(BUDGET_TODAY, tick=True):
        drive(app, scenario)


def test_no_caps_shows_one_line_and_the_totals(session_factory) -> None:
    for args in (
        ["account", "add", "People", "--type", "asset"],
        ["account", "add", "Unclassified Expense"],
        ["account", "add", "Cash", "--type", "asset"],
        ["account", "add", "Lunch"],
        ["unit", "add", "EUR", "Euro", "--kind", "currency"],
        ["record", "2026-01-05", "x", "12", "--from", "Cash", "--to", "Lunch"],
    ):
        assert cli(args, session_factory).exit_code == 0
    app = KohleApp(session_factory, Path("test.db"), None)

    async def scenario(pilot) -> None:
        await pilot.press("4", "v")
        await pilot.pause()
        assert status(app) == ""
        assert chart_text(app, "budget") == "No cap periods in this range"
        assert str(_view(app).totals.content) == "Unclassified Expense 0.00 · (uncapped) 12.00"

    with time_machine.travel(BUDGET_TODAY, tick=True):
        drive(app, scenario)


def test_a_failed_read_clears_the_chart_and_totals_and_the_tui_runs_on(session_factory, monkeypatch) -> None:
    app = _seed_budget(session_factory)

    async def scenario(pilot) -> None:
        await pilot.press("4", "v")
        await pilot.pause()
        assert _chart(app).rows
        monkeypatch.setattr(QueryBudget, "execute", lambda self, *a, **kw: Result.err(CapError("the caps are gone")))
        await pilot.press("r")
        await pilot.pause()
        assert status(app) == "the caps are gone"
        assert _chart(app).rows == []
        assert str(_view(app).totals.content) == ""
        assert table_rows(app, "budget") == []
        assert app.is_running

    with time_machine.travel(BUDGET_TODAY, tick=True):
        drive(app, scenario)


def test_resizing_drops_the_axis_then_the_label_then_the_note_but_never_the_overshoot(session_factory) -> None:
    app = _seed_budget(session_factory)
    seen: dict[int, str] = {}

    async def scenario(pilot) -> None:
        await pilot.press("4", "v")
        for width in (120, 80, 60, 50, 40):
            await pilot.resize_terminal(width, 30)
            await pilot.pause()
            assert _chart(app).size.width == width
            seen[width] = chart_text(app, "budget")
            assert app.is_running

    with time_machine.travel(BUDGET_TODAY, tick=True):
        drive(app, scenario)

    assert all("150%" in seen[w] for w in (120, 80))
    assert all("150%" not in seen[w] for w in (60, 50, 40))
    assert all("950.00 / 300.00" in seen[w] for w in (120, 80, 60))
    assert all("950.00 / 300.00" not in seen[w] for w in (50, 40))
    assert all("day 12 of 28" in seen[w] for w in (120, 80, 60, 50))
    assert "day 12 of 28" not in seen[40]
    assert all("+650.00" in seen[w] for w in seen)


def test_below_the_minimum_the_message_points_to_v_and_resizing_back_restores_the_bars(session_factory) -> None:
    app = _seed_budget(session_factory)
    seen: list[str] = []

    async def scenario(pilot) -> None:
        await pilot.press("4", "v")
        for size in ((140, 14), (30, 30), (140, 40)):
            await pilot.resize_terminal(*size)
            await pilot.pause()
            seen.append(_flat(chart_text(app, "budget")))
            assert app.is_running

    with time_machine.travel(BUDGET_TODAY, tick=True):
        drive(app, scenario)

    assert seen[0].startswith("Too small for the chart") and seen[0].endswith("v shows the table.")
    assert seen[1].startswith("Too small for the chart") and seen[1].endswith("v shows the table.")
    assert "█" in seen[2] and "+650.00" in seen[2]


def test_the_help_says_where_v_leads(session_factory) -> None:
    app = _seed_budget(session_factory)

    async def v_reads(pilot) -> str:
        return dict(await help_lines(pilot))["v"]

    async def scenario(pilot) -> None:
        await pilot.press("4")
        await pilot.pause()
        assert await v_reads(pilot) == "Chart"
        await pilot.press("v")
        await pilot.pause()
        assert await v_reads(pilot) == "Table"
        await pilot.press("v")
        await pilot.pause()
        assert await v_reads(pilot) == "Chart"

    with time_machine.travel(BUDGET_TODAY, tick=True):
        drive(app, scenario)


def test_the_palette_toggles_the_chart_from_any_screen(session_factory) -> None:
    app = _seed_budget(session_factory)

    async def scenario(pilot) -> None:
        commands = {c.title: c for c in app.get_system_commands(app.shell)}
        assert commands["Budget chart"].help and commands["Budget table"].help
        commands["Budget chart"].callback()
        await pilot.pause()
        switcher = _view(app).query_one(ContentSwitcher)
        assert app.shell._current == "budget"
        assert switcher.current == "budget-chart"
        assert chart_text(app, "budget")
        assert app.focused is _chart(app)

        commands["Budget table"].callback()
        await pilot.pause()
        assert switcher.current == "budget-table"

    with time_machine.travel(BUDGET_TODAY, tick=True):
        drive(app, scenario)


def test_the_tui_budget_shows_day_n_of_m_and_no_overdue_marker(session_factory) -> None:
    app = _seed_budget(session_factory)
    for args in (
        ["account", "add", "Salary", "--type", "income"],
        ["account", "add", "Rent"],
        ["payday", "set", "--from", "start", "day 10", "--account", "Salary"],
        ["spending-cap", "set", "Rent", "50", "payday", "--from", "2026-01-01"],
        ["record", "2026-01-12", "pay", "2600", "--from", "Salary", "--to", "Cash"],
    ):
        result = cli(args, session_factory)
        assert result.exit_code == 0, (args, result.output)
    with time_machine.travel(BUDGET_TODAY, tick=True):
        assert "salary overdue since 2026-02-10" in cli(["report", "budget"], session_factory).output

    async def scenario(pilot) -> None:
        await pilot.press("4")
        await pilot.pause()
        table = " ".join(" ".join(r) for r in table_rows(app, "budget"))
        assert "overdue" not in table
        await pilot.press("v")
        await pilot.pause()
        chart = chart_text(app, "budget")
        assert "overdue" not in chart
        assert "day 32 of 32" in chart

    with time_machine.travel(BUDGET_TODAY, tick=True):
        drive(app, scenario)
