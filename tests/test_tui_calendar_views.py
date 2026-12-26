"""The calendar on Spending, Budget and the Net worth chart.

Issue 173, design `dev/design/tui-panes-layout.md` §6.5, §8.4."""

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

import pytest
import time_machine

from kohle.app.tui.tui import KohleApp
from kohle.app.tui.views.budget import BudgetView
from kohle.app.tui.views.net_worth import NetWorthView
from kohle.app.tui.views.spending import SpendingView
from kohle.app.tui.widgets.date_picker import CalendarPopup
from kohle.use_cases.budgeting import QueryBudget
from kohle.use_cases.reporting import NetWorthHistory
from kohle.use_cases.spending import QuerySpending
from tests import test_tui_net_worth_chart as net_worth_tests
from tests import test_tui_reports as report_tests
from tests import test_tui_spending as spending_tests
from tests.tui_helpers import drive, status


@dataclass(frozen=True)
class Header:
    name: str
    today: date
    keys: tuple[str, ...]
    view: type
    attr: str
    use_case: type
    seed: Any
    typed_start: str | None
    applied: tuple[date | None, date]


HEADERS = [
    Header(
        "spending",
        spending_tests.TODAY,
        ("3",),
        SpendingView,
        "range",
        QuerySpending,
        spending_tests._seed,
        None,
        (date(2026, 6, 1), date(2026, 6, 30)),
    ),
    Header(
        "budget",
        report_tests.BUDGET_TODAY,
        ("4",),
        BudgetView,
        "range",
        QueryBudget,
        report_tests._seed_budget,
        None,
        (date(2026, 1, 1), date(2026, 2, 12)),
    ),
    Header(
        "net-worth",
        net_worth_tests.TODAY,
        ("2", "v"),
        NetWorthView,
        "history",
        NetWorthHistory,
        net_worth_tests._seed,
        None,
        (None, date(2026, 4, 10)),
    ),
    Header(
        "net-worth-from",
        net_worth_tests.TODAY,
        ("2", "v"),
        NetWorthView,
        "history",
        NetWorthHistory,
        net_worth_tests._seed,
        "2026-02-01",
        (date(2026, 2, 1), date(2026, 4, 10)),
    ),
]
BOUNDED = [h for h in HEADERS if h.applied[0] is not None or h.typed_start]
EMPTIED = [h for h in HEADERS if h.name == "net-worth"]


def _ids(headers: list[Header]) -> list[str]:
    return [h.name for h in headers]


def _popup(app: KohleApp) -> CalendarPopup:
    assert isinstance(app.screen, CalendarPopup)
    return app.screen


def _reads(monkeypatch, header: Header) -> list[tuple]:
    reads: list[tuple] = []
    original = header.use_case.execute

    def counted(self, *args, **kwargs):
        reads.append(args)
        return original(self, *args, **kwargs)

    monkeypatch.setattr(header.use_case, "execute", counted)
    return reads


def _run(header: Header, session_factory, scenario) -> None:
    app = header.seed(session_factory)

    async def opened(pilot) -> None:
        await pilot.press(*header.keys)
        await pilot.pause()
        view = app.shell.query_one(header.view)
        if header.typed_start:
            await pilot.press("f")
            view.bar.start_input.value = header.typed_start
            await pilot.press("enter")
            await pilot.pause()
            assert getattr(view, header.attr) == header.applied
        await scenario(app, view, pilot)

    with time_machine.travel(header.today, tick=True):
        drive(app, opened)


@pytest.mark.parametrize("header", HEADERS, ids=_ids(HEADERS))
def test_down_opens_on_the_fields_date(session_factory, header: Header) -> None:
    start, end = header.applied

    async def scenario(app, view, pilot) -> None:
        await pilot.press("f", "down")
        await pilot.pause()
        assert (_popup(app).field, _popup(app).cursor) == (
            "from",
            start or header.today,
        )
        await pilot.press("escape")
        await pilot.pause()
        await pilot.press("tab", "down")
        await pilot.pause()
        assert (_popup(app).field, _popup(app).cursor) == ("to", end)

    _run(header, session_factory, scenario)


@pytest.mark.parametrize("header", HEADERS, ids=_ids(HEADERS))
def test_the_from_calendar_dims_the_days_after_the_to(
    session_factory, header: Header
) -> None:
    end = header.applied[1]

    async def scenario(app, view, pilot) -> None:
        await pilot.press("f", "down")
        await pilot.pause()
        popup = _popup(app)
        for offset in range(-40, 41):
            day = end + timedelta(days=offset)
            assert (popup.refusal(day) is not None) == (day > end), day

    _run(header, session_factory, scenario)


@pytest.mark.parametrize("header", BOUNDED, ids=_ids(BOUNDED))
def test_the_to_calendar_dims_before_the_from_and_after_today_not_the_from_day(
    session_factory, header: Header
) -> None:
    start = header.applied[0] or date.fromisoformat(header.typed_start or "")

    async def scenario(app, view, pilot) -> None:
        await pilot.press("f", "tab", "down")
        await pilot.pause()
        popup = _popup(app)
        for offset in range(-40, 41):
            day = start + timedelta(days=offset)
            assert (popup.refusal(day) is not None) == (
                day < start or day > header.today
            ), day
        assert popup.refusal(start) is None

    _run(header, session_factory, scenario)


@pytest.mark.parametrize("header", EMPTIED, ids=_ids(EMPTIED))
def test_with_from_emptied_the_to_calendar_dims_only_after_today(
    session_factory, header: Header
) -> None:
    async def scenario(app, view, pilot) -> None:
        await pilot.press("f", "tab", "down")
        await pilot.pause()
        popup = _popup(app)
        for offset in range(-400, 31):
            day = header.today + timedelta(days=offset)
            assert (popup.refusal(day) is not None) == (day > header.today), day
        await pilot.press("h", "h", "h", "enter")
        await pilot.pause()
        assert view.bar.start_input.value == ""
        assert getattr(view, header.attr) == (None, header.today - timedelta(days=3))

    _run(header, session_factory, scenario)


@pytest.mark.parametrize("header", HEADERS, ids=_ids(HEADERS))
def test_choosing_a_to_applies_the_range_at_once(
    session_factory, header: Header
) -> None:
    start, end = header.applied
    chosen = end - timedelta(days=5)

    async def scenario(app, view, pilot) -> None:
        await pilot.press("f", "tab", "down")
        await pilot.pause()
        await pilot.press(*["h"] * 5, "enter")
        await pilot.pause()
        assert not isinstance(app.screen, CalendarPopup)
        assert getattr(view, header.attr) == (start, chosen)
        assert view.bar.end_input.value == chosen.isoformat()

    _run(header, session_factory, scenario)


def test_spending_bars_match_the_cli_for_a_chosen_to(session_factory) -> None:
    header = HEADERS[0]

    async def scenario(app, view, pilot) -> None:
        expected = spending_tests._cli_levels(
            session_factory, "--from", "2026-06-01", "--to", "2026-06-04"
        )
        await pilot.press("f", "tab", "down")
        await pilot.pause()
        await pilot.press(*["h"] * 26, "enter")
        await pilot.pause()
        assert view.range == (date(2026, 6, 1), date(2026, 6, 4))
        assert spending_tests._shown(app) == expected[None]

    _run(header, session_factory, scenario)


@pytest.mark.parametrize("header", BOUNDED, ids=_ids(BOUNDED))
def test_choosing_the_from_day_as_the_to_gives_a_one_day_range(
    session_factory, header: Header
) -> None:
    start, end = header.applied
    start = start or date.fromisoformat(header.typed_start or "")

    async def scenario(app, view, pilot) -> None:
        await pilot.press("f", "tab", "down")
        await pilot.pause()
        await pilot.press(*["h"] * (end - start).days, "enter")
        await pilot.pause()
        assert not isinstance(app.screen, CalendarPopup)
        assert getattr(view, header.attr) == (start, start)

    _run(header, session_factory, scenario)


@pytest.mark.parametrize("header", HEADERS, ids=_ids(HEADERS))
def test_tomorrow_as_a_to_is_refused_and_changes_nothing(
    session_factory, monkeypatch, header: Header
) -> None:
    tomorrow = header.today + timedelta(days=1)
    reads = _reads(monkeypatch, header)

    async def scenario(app, view, pilot) -> None:
        await pilot.press("f", "tab", "down")
        await pilot.pause()
        popup = _popup(app)
        assert popup.cursor == header.applied[1]
        before = (view.bar.start_input.value, view.bar.end_input.value)
        reads.clear()
        await pilot.press("l")
        assert popup.cursor == tomorrow
        assert popup.refusal(tomorrow) is not None
        await pilot.press("enter")
        await pilot.pause()
        assert isinstance(app.screen, CalendarPopup)
        assert status(app) == f"to: {tomorrow.isoformat()} is after today"
        assert (view.bar.start_input.value, view.bar.end_input.value) == before
        assert getattr(view, header.attr) == header.applied
        assert reads == []

    _run(header, session_factory, scenario)


@pytest.mark.parametrize("header", HEADERS, ids=_ids(HEADERS))
@pytest.mark.parametrize("field", ["from", "to"])
def test_a_day_is_dim_exactly_when_typing_it_is_refused(
    session_factory, monkeypatch, header: Header, field: str
) -> None:
    start, end = header.applied
    first = (start or end - timedelta(days=62)) - timedelta(days=31)
    reads = _reads(monkeypatch, header)

    async def scenario(app, view, pilot) -> None:
        bar = view.bar
        box = bar.start_input if field == "from" else bar.end_input
        for offset in range((end + timedelta(days=31) - first).days + 1):
            day = first + timedelta(days=offset)
            bar.show(start, end)
            box.value = day.isoformat()
            box.focus()
            dim = bar._refusal(field, day) is not None
            reads.clear()
            await pilot.press("enter")
            await pilot.pause()
            assert dim == (reads == []), (field, day)
        bar.show(start, end)

    _run(header, session_factory, scenario)
