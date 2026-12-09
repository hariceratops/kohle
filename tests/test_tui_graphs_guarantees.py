"""Feature-wide guarantees of the TUI graphs feature.

Issue 167. Design `dev/design/tui-graphs.md` §9, §12 (167)."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

import pytest
import time_machine
from textual.pilot import Pilot
from textual.widgets import Input

from kohle.app.tui.tui import KohleApp, startup
from kohle.app.tui.widgets.charts.line_chart import LineChart
from kohle.core.result import Result
from kohle.domain.domain_errors import AccountError
from kohle.use_cases.accounts import ListAccount
from kohle.use_cases.journal import QueryAccountStatement
from kohle.use_cases.operations import ListOperations
from kohle.use_cases.reporting import ValuedNetWorth
from tests.test_tui_guarantees import _snapshot
from tests.tui_helpers import chart_text, cli, drive, status, table_rows

TODAY = date(2026, 3, 30)
TOO_SMALL = "Too small for the chart"

COMMANDS = [
    ["add-account", "Unclassified Expense"],
    ["add-account", "Food"],
    ["add-account", "Groceries", "--parent", "Food"],
    ["add-account", "Rent"],
    ["add-account", "Cash", "--type", "asset"],
    ["add-account", "Opening", "--type", "income"],
    ["set-cap", "Food", "300", "day 1", "--from", "2026-01-01"],
    ["record", "2026-01-01", "Opening", "1000", "--from", "Opening", "--to", "Cash"],
    ["record", "2026-03-05", "market", "200", "--from", "Cash", "--to", "Groceries"],
    ["record", "2026-03-10", "landlord", "150", "--from", "Cash", "--to", "Rent"],
]
MEMORY_ONLY = [
    ["add-account", "People", "--type", "asset"],
    ["add-unit", "EUR", "Euro", "--kind", "currency"],
    ["move-state", "--from", "start", "BY"],
]


def _seed(obj: Any, extra: list[list[str]]) -> None:
    for args in [*extra, *COMMANDS]:
        result = cli(args, obj)
        assert result.exit_code == 0, (args, result.output)


@dataclass
class Device:
    app: KohleApp
    obj: Any


@pytest.fixture(params=["writer", "reader"])
def device(request: pytest.FixtureRequest) -> Device:
    if request.param == "writer":
        factory = request.getfixturevalue("session_factory")
        _seed(factory, MEMORY_ONLY)
        return Device(KohleApp(factory, Path("test.db"), None), factory)
    request.getfixturevalue("write_init_toml")('state = "BW"\n')
    assert request.getfixturevalue("run_init")().exit_code == 0
    _seed(None, [])
    request.getfixturevalue("write_config")('ledger.mode = "reader"\n')
    return Device(startup().unwrap(), None)


@pytest.fixture
def app(session_factory) -> KohleApp:
    _seed(session_factory, MEMORY_ONLY)
    return KohleApp(session_factory, Path("test.db"), None)


async def _press(pilot: Pilot, *keys: str) -> None:
    await pilot.press(*keys)
    await pilot.pause()


def test_opening_toggling_drilling_and_refreshing_every_chart_writes_nothing(device: Device) -> None:
    app = device.app
    before = _snapshot(app.make_session)
    operations = cli(["list-operations"], device.obj).output

    async def scenario(pilot: Pilot) -> None:
        for keys in (
            ("3", "v", "r", "s", "r", "s", "s", "v", "r", "v"),
            ("4", "r", "v", "r", "v"),
            ("7", "enter", "r", "escape", "r", "left_square_bracket", "right_square_bracket", "r"),
        ):
            for key in keys:
                await _press(pilot, key)
        assert app.is_running

    with time_machine.travel(TODAY, tick=True):
        drive(app, scenario)

    assert _snapshot(app.make_session) == before
    assert cli(["list-operations"], device.obj).output == operations


@pytest.mark.parametrize(
    ("keys", "view_id", "text"),
    [
        (("4", "v"), "budget", lambda app: chart_text(app, "budget")),
        (("3", "v"), "net-worth", lambda app: app.shell.query_one(LineChart).render().plain),
        (("7",), "spending", lambda app: chart_text(app, "spending")),
    ],
    ids=["budget", "net-worth", "spending"],
)
def test_each_chart_is_too_small_below_the_minimum_and_recovers_on_resize(
    app: KohleApp, keys: tuple[str, ...], view_id: str, text: Callable[[KohleApp], str]
) -> None:
    seen: list[str] = []

    async def scenario(pilot: Pilot) -> None:
        await _press(pilot, *keys)
        for size in ((30, 8), (140, 40), (20, 5), (140, 40)):
            await pilot.resize_terminal(*size)
            await pilot.pause()
            seen.append(text(app))
            assert app.is_running

    with time_machine.travel(TODAY, tick=True):
        drive(app, scenario)

    small, big, smaller, back = seen
    assert big == back
    if view_id == "spending":
        assert all(TOO_SMALL not in t and "Food" in t and "█" not in t for t in (small, smaller))
        assert "█" in big
    else:
        assert small.startswith("Too small") and smaller.startswith("Too small")
        assert TOO_SMALL not in big


@dataclass
class Screen:
    use_case: type
    keys: tuple[str, ...]
    ready: Callable[[KohleApp], bool]


def _rows(view_id: str) -> Callable[[KohleApp], bool]:
    return lambda app: bool(table_rows(app, view_id))


# Accounts, Budget, Spending and the Net worth chart have their own Result-error tests
# (test_tui_shell, test_tui_budget_chart, test_tui_spending, test_tui_net_worth_chart).
SCREENS = {
    "statement": Screen(QueryAccountStatement, ("1", "enter", "2"), _rows("statement")),
    "net-worth": Screen(ValuedNetWorth, ("3",), _rows("net-worth")),
    "history": Screen(ListOperations, ("6",), _rows("history")),
    "import": Screen(ListAccount, ("5",), lambda app: True),
}


@pytest.mark.parametrize("name", sorted(SCREENS))
def test_a_result_error_from_the_read_empties_the_screen_and_r_restores_it(
    app: KohleApp, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    screen = SCREENS[name]
    original = screen.use_case.execute  # type: ignore[attr-defined]

    async def suggestion(pilot: Pilot) -> str | None:
        field = app.shell.query_one("#import").query_one("#import-cash", Input)
        assert field.suggester is not None
        return await field.suggester.get_suggestion("cas")

    async def scenario(pilot: Pilot) -> None:
        await _press(pilot, *screen.keys)
        if name == "import":
            assert await suggestion(pilot) == "Cash"
        else:
            assert screen.ready(app)
        monkeypatch.setattr(screen.use_case, "execute", lambda self, *a: Result.err(AccountError("the read failed")))
        await _press(pilot, "r")
        assert status(app) == "the read failed"
        if name == "import":
            assert await suggestion(pilot) is None
        else:
            assert not screen.ready(app)
        assert app.is_running
        monkeypatch.setattr(screen.use_case, "execute", original)
        await _press(pilot, "r")
        if name == "import":
            assert await suggestion(pilot) == "Cash"
        else:
            assert screen.ready(app)

    with time_machine.travel(TODAY, tick=True):
        drive(app, scenario)

