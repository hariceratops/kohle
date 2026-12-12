"""Helpers for driving the TUI under pytest.

Design `dev/design/tui-wiring.md` §8.1."""

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

from click.testing import CliRunner
from click.testing import Result as CliResult
from rich.text import Text
from textual.pilot import Pilot

from kohle.app.cli.cli import cli as kohle_cli
from kohle.app.tui.help import HelpPopup
from kohle.app.tui.tui import KohleApp
from kohle.app.tui.views import View
from kohle.app.tui.widgets.charts.bar_chart import BarChart
from kohle.app.tui.widgets.table_editor.table_editor import TableEditor


def drive[T](app: KohleApp, scenario: Callable[[Pilot], Awaitable[T]], size: tuple[int, int] = (140, 40)) -> T:
    """Run `scenario` against the running app, from an ordinary synchronous test."""

    async def run() -> T:
        async with app.run_test(size=size) as pilot:
            await pilot.pause()
            return await scenario(pilot)

    return asyncio.run(run())


def table(app: KohleApp, view_id: str, index: int = 0) -> TableEditor[Any]:
    return list(app.shell.query_one(f"#{view_id}", View).query(TableEditor))[index]


def table_rows(app: KohleApp, view_id: str, index: int = 0) -> list[list[str]]:
    """The plain text of every row's cells."""
    grid = table(app, view_id, index).grid
    return [
        [cell.plain if isinstance(cell, Text) else str(cell) for cell in grid.get_row_at(i)]
        for i in range(grid.row_count)
    ]


async def until(pilot: Pilot, done: Callable[[], bool], timeout: float = 5.0) -> None:
    """Pause in short steps until `done()` holds; fail at the timeout."""
    waited = 0.0
    while not done():
        assert waited < timeout, "timed out waiting"
        await pilot.pause(0.05)
        waited += 0.05


async def help_lines(pilot: Pilot) -> list[tuple[str, str]]:
    """The keys and descriptions the help popup lists for the shell and the view,
    opened with `?` and closed again. The static Calendar section is left out."""
    await pilot.press("question_mark")
    await pilot.pause()
    popup = pilot.app.screen
    assert isinstance(popup, HelpPopup)
    lines = [line for heading, rows in popup.sections if heading != "Calendar" for line in rows]
    await pilot.press("escape")
    await pilot.pause()
    return lines


def status(app: KohleApp) -> str:
    return app.shell.status_bar.text


def cli(args: list[str], obj: Any) -> CliResult:
    return CliRunner().invoke(kohle_cli, args, obj=obj)


def chart_text(app: KohleApp, view_id: str) -> str:
    """The plain text of the view's bar chart as it renders at its current size."""
    return app.shell.query_one(f"#{view_id}", View).query_one(BarChart).render().plain
