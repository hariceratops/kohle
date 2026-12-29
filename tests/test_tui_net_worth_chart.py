"""The Net worth screen's line chart and the `v` toggle. Design
`dev/design/tui-graphs.md` §6, §7, §9, §12 (166)."""

import re
from datetime import date
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import time_machine
from rich.text import Text
from textual.widgets import ContentSwitcher

from kohle.app.tui import colours
from kohle.app.tui.tui import KohleApp
from kohle.app.tui.views.net_worth import NO_SAMPLES, NetWorthView, history_summary
from kohle.app.tui.widgets.charts.line_chart import LineChart
from kohle.core.result import Result
from kohle.domain.domain_errors import DeviceIsReader, EmptySamplingRules
from kohle.infrastructure.transaction_context import DbTransactionContext
from kohle.services.price_services import add_price_service
from kohle.services.unit_services import get_unit_by_identifier_service
from kohle.use_cases.operations import ListOperations
from kohle.use_cases.reporting import NetWorthHistory
from kohle.use_cases.sampling import Role
from tests.tui_helpers import cli, drive, help_lines, status, table_rows

TODAY = date(2026, 4, 10)
ROLES = (None, Role.mid_month, Role.salary)


def _seed(session_factory, reader: DeviceIsReader | None = None, payday: bool = True) -> KohleApp:
    """One price on 2026-02-14: the 2026-02-15 sample is fresh, the later ones
    stale, and the ones before it have no price (at cost)."""
    commands = [
        ["account", "add", "People", "--type", "asset"],
        ["account", "add", "Girokonto", "--type", "asset"],
        ["account", "add", "Demat", "--type", "asset"],
        ["account", "add", "Opening", "--type", "income"],
        ["unit", "add", "EUR", "Euro", "--kind", "currency"],
        ["unit", "add", "ACME", "ACME", "--kind", "security"],
        ["workday-calendar", "set", "--from", "start", "DE-BY"],
        *([["payday", "set", "--from", "start", "last workday"]] if payday else []),
        ["record", "2026-01-01", "Opening", "1000", "--from", "Opening", "--to", "Girokonto"],
        ["record", "2026-01-03", "Buy", "10", "--from", "Opening", "--to", "Demat", "--to-unit", "ACME", "--total", "100"],
    ]
    for args in commands:
        result = cli(args, session_factory)
        assert result.exit_code == 0, (args, result.output)
    with session_factory() as session:
        ctx = DbTransactionContext(session)
        unit = get_unit_by_identifier_service(ctx, "ACME").unwrap().id
        add_price_service(ctx, unit, date(2026, 2, 14), Decimal(12), "file", "EUR").unwrap()
        session.commit()
    return KohleApp(session_factory, Path("test.db"), reader)


def _cli_history(session_factory, *args: str) -> list[dict[str, str]]:
    with time_machine.travel(TODAY, tick=True):
        output = cli(["report", "net-worth-history", *args], session_factory).output
    lines = output.splitlines()
    return [
        {"date": cells[0], "cost": cells[1], "market": cells[2], "estimated": f"{cells[3]} {cells[4]} {cells[5]}"}
        for cells in (re.split(r"\s+", line.strip()) for line in lines[2:])
    ]


def _view(app: KohleApp) -> NetWorthView:
    return app.shell.query_one(NetWorthView)


def _chart(app: KohleApp) -> LineChart:
    return _view(app).chart


def _plotted(app: KohleApp) -> list[dict[str, Any]]:
    market, cost = _chart(app).series
    return [
        {"date": m.on.isoformat(), "cost": f"{c.value:.2f}", "market": f"{m.value:.2f}", "amber": m.style == colours.ESTIMATE}
        for m, c in zip(market.points, cost.points, strict=True)
    ]


def _flat(text: str) -> str:
    return " ".join(text.split())


def _styled(text: Text) -> list[tuple[str, str]]:
    return [(text.plain[s.start : s.end], str(s.style)) for s in text.spans if s.style]


async def _open(pilot) -> None:
    await pilot.press("2", "v")
    await pilot.pause()


# the rows


def test_the_plotted_rows_equal_the_cli_for_the_default_range_and_each_role(session_factory) -> None:
    app = _seed(session_factory)

    async def scenario(pilot) -> None:
        await _open(pilot)
        for role in (*ROLES, None):
            expected = _cli_history(session_factory, *(["--role", role.value] if role else []))
            assert _view(app).role == role
            plotted = _plotted(app)
            assert [{k: v for k, v in row.items() if k != "amber"} for row in plotted] == [
                {k: row[k] for k in ("date", "cost", "market")} for row in expected
            ], role
            assert plotted[-1]["date"] == TODAY.isoformat()
            assert [r["amber"] for r in plotted] == [not row["estimated"].startswith("0 of") for row in expected]
            await pilot.press("s")
            await pilot.pause()

    with time_machine.travel(TODAY, tick=True):
        drive(app, scenario)


def test_with_no_payday_the_chart_plots_the_mid_month_rows_and_the_to_row(session_factory) -> None:
    app = _seed(session_factory, payday=False)

    async def scenario(pilot) -> None:
        await _open(pilot)
        assert [row["date"] for row in _plotted(app)] == ["2026-01-15", "2026-02-15", "2026-03-15", TODAY.isoformat()]

    with time_machine.travel(TODAY, tick=True):
        drive(app, scenario)


def test_the_cost_line_is_dim_and_only_estimated_market_samples_are_amber(session_factory) -> None:
    app = _seed(session_factory)

    async def scenario(pilot) -> None:
        await _open(pilot)
        market, cost = _chart(app).series
        assert cost.style == "dim"
        assert {p.style for p in cost.points} == {"dim"}
        assert market.style == ""
        assert {p.style for p in market.points} == {colours.ESTIMATE, ""}
        drawn = {str(s.style) for s in _chart(app).render().spans}
        assert drawn == {colours.ESTIMATE, "dim"}

    with time_machine.travel(TODAY, tick=True):
        drive(app, scenario)


def test_the_summary_line_gives_first_last_change_min_and_max_at_market(session_factory) -> None:
    app = _seed(session_factory)

    async def scenario(pilot) -> None:
        await _open(pilot)
        summary = _view(app).summary.content
        assert isinstance(summary, Text)
        assert summary.plain == (
            "all samples · first 1100.00 (2026-01-15) · last 1120.00 (2026-04-10) · change +20.00"
            " · min 1100.00 (2026-01-15) · max 1120.00 (2026-02-15)"
        )
        # The first, last and min samples are estimated; the max one is fresh.
        assert _styled(summary) == [
            ("1100.00 (2026-01-15)", colours.ESTIMATE),
            ("1120.00 (2026-04-10)", colours.ESTIMATE),
            ("+20.00", colours.ESTIMATE),
            ("1100.00 (2026-01-15)", colours.ESTIMATE),
        ]

    with time_machine.travel(TODAY, tick=True):
        drive(app, scenario)


def test_the_summary_names_the_sample_selection_and_s_cycles_back_to_all(session_factory) -> None:
    app = _seed(session_factory)

    async def scenario(pilot) -> None:
        await _open(pilot)
        seen = []
        for _ in range(4):
            seen.append(str(_view(app).summary.content).split(" · ")[0])
            await pilot.press("s")
            await pilot.pause()
        assert seen == ["all samples", "mid-month samples", "salary samples", "all samples"]
        assert _view(app).role is Role.mid_month
        assert app.focused is _chart(app)

    with time_machine.travel(TODAY, tick=True):
        drive(app, scenario)


def test_summary_ties_go_to_the_earliest_date() -> None:
    def row(day: int, value: str) -> SimpleNamespace:
        report = SimpleNamespace(net_worth_at_market=Decimal(value), estimates=SimpleNamespace(estimated=0))
        return SimpleNamespace(on=date(2026, 1, day), report=report)

    rows = [row(1, "5"), row(2, "9"), row(3, "9"), row(4, "5")]

    text = history_summary(rows, None).plain  # type: ignore[arg-type]

    assert "min 5.00 (2026-01-01)" in text
    assert "max 9.00 (2026-01-02)" in text
    assert "change +0.00" in text


# the range


def test_one_sample_shows_that_sample(session_factory) -> None:
    app = _seed(session_factory)

    async def scenario(pilot) -> None:
        await _open(pilot)
        await pilot.press("f")
        _view(app).bar.start_input.value = "2026-04-10"
        await pilot.press("enter")
        await pilot.pause()
        (market, cost) = _chart(app).series
        assert [(p.on, p.value) for p in market.points] == [(TODAY, Decimal("1120.00"))]
        assert [p.value for p in cost.points] == [Decimal("1100.00")]
        summary = str(_view(app).summary.content)
        assert "first 1120.00 (2026-04-10) · last 1120.00 (2026-04-10) · change +0.00" in summary
        text = _flat(_chart(app).render().plain)
        assert text.count("⠀") < len(text)
        assert text.endswith("2026-04-10")

    with time_machine.travel(TODAY, tick=True):
        drive(app, scenario)


def test_an_own_typed_range_is_the_clis_and_emptied_fields_take_the_defaults(session_factory) -> None:
    app = _seed(session_factory)
    explicit = _cli_history(session_factory, "--from", "2026-02-01", "--to", "2026-03-20")
    default = _cli_history(session_factory)

    async def scenario(pilot) -> None:
        await _open(pilot)
        view = _view(app)
        assert view.bar.start_input.value == ""
        assert view.bar.start_input.placeholder == "earliest"
        assert view.bar.end_input.value == TODAY.isoformat()

        await pilot.press("f")
        view.bar.start_input.value = "2026-02-01"
        view.bar.end_input.value = "2026-03-20"
        await pilot.press("enter")
        await pilot.pause()
        assert [r["date"] for r in _plotted(app)] == [r["date"] for r in explicit]
        assert view.history == (date(2026, 2, 1), date(2026, 3, 20))
        assert app.focused is _chart(app)

        await pilot.press("f")
        view.bar.start_input.value = ""
        view.bar.end_input.value = ""
        await pilot.press("enter")
        await pilot.pause()
        assert [r["date"] for r in _plotted(app)] == [r["date"] for r in default]
        assert view.history == (None, TODAY)
        assert view.bar.start_input.value == ""
        assert view.bar.end_input.value == TODAY.isoformat()
        assert status(app) == ""

    with time_machine.travel(TODAY, tick=True):
        drive(app, scenario)


def test_a_refused_range_shows_the_clis_text_and_keeps_the_chart(session_factory) -> None:
    app = _seed(session_factory)

    async def scenario(pilot) -> None:
        await _open(pilot)
        before = list(_chart(app).series)
        applied = _view(app).history
        for start, end, message in (
            ("", "2026-04-11", "to: 2026-04-11 is after today"),
            ("2026-03-02", "2026-03-01", "from: 2026-03-02 is after the last date 2026-03-01"),
            ("2026-13-01", "", "from: '2026-13-01' is not a date YYYY-MM-DD"),
        ):
            await pilot.press("f")
            _view(app).bar.start_input.value = start
            _view(app).bar.end_input.value = end
            await pilot.press("enter")
            await pilot.pause()
            assert status(app) == message
            assert _chart(app).series == before
            assert _view(app).history == applied
            bar = _view(app).bar
            assert (bar.start_input.has_class("-refused"), bar.end_input.has_class("-refused")) == (True, False)

    with time_machine.travel(TODAY, tick=True):
        drive(app, scenario)


def test_escape_puts_the_applied_range_back(session_factory) -> None:
    app = _seed(session_factory)

    async def scenario(pilot) -> None:
        await _open(pilot)
        await pilot.press("f")
        _view(app).bar.start_input.value = "2026-03-02"
        await pilot.press("escape")
        await pilot.pause()
        assert _view(app).bar.start_input.value == ""
        assert app.focused is _chart(app)

    with time_machine.travel(TODAY, tick=True):
        drive(app, scenario)


def test_the_range_does_not_step(session_factory) -> None:
    app = _seed(session_factory)

    async def scenario(pilot) -> None:
        await _open(pilot)
        before = (_view(app).history, list(_chart(app).series))
        await pilot.press("left_square_bracket", "right_square_bracket")
        await pilot.pause()
        assert (_view(app).history, _chart(app).series) == before
        assert status(app) == ""

    with time_machine.travel(TODAY, tick=True):
        drive(app, scenario)


# the toggle


def test_v_round_trip_returns_to_the_unchanged_snapshot(session_factory) -> None:
    app = _seed(session_factory)

    async def scenario(pilot) -> None:
        await pilot.press("2")
        await pilot.pause()
        view = _view(app)
        switcher = view.query_one(ContentSwitcher)
        assert switcher.current == "snapshot"
        await pilot.press("j")
        strip = view.strip.content
        rows, cursor = table_rows(app, "net-worth", 0), view.holdings.grid.cursor_row
        subtotals = table_rows(app, "net-worth", 1)

        await pilot.press("v")
        assert switcher.current == "history"
        assert app.focused is _chart(app)
        await pilot.press("v")

        assert switcher.current == "snapshot"
        assert view.strip.content == strip
        assert table_rows(app, "net-worth", 0) == rows
        assert table_rows(app, "net-worth", 1) == subtotals
        assert view.holdings.grid.cursor_row == cursor
        assert app.focused is view.holdings.grid

    with time_machine.travel(TODAY, tick=True):
        drive(app, scenario)


def test_the_mode_and_the_role_survive_leaving_the_screen(session_factory) -> None:
    app = _seed(session_factory)

    async def scenario(pilot) -> None:
        await _open(pilot)
        await pilot.press("s", "1", "2")
        await pilot.pause()
        assert _view(app).query_one(ContentSwitcher).current == "history"
        assert str(_view(app).summary.content).startswith("mid-month samples")
        assert app.focused is _chart(app)

    with time_machine.travel(TODAY, tick=True):
        drive(app, scenario)


def test_only_the_visible_pane_is_read(session_factory, monkeypatch) -> None:
    app = _seed(session_factory)
    calls: list[str] = []
    real = NetWorthHistory.execute

    def counted(self, *args, **kwargs):
        calls.append("history")
        return real(self, *args, **kwargs)

    monkeypatch.setattr(NetWorthHistory, "execute", counted)

    async def scenario(pilot) -> None:
        await pilot.press("2")
        await pilot.pause()
        assert calls == []
        await pilot.press("v")
        await pilot.pause()
        assert calls == ["history"]
        await pilot.press("r")
        await pilot.pause()
        assert calls == ["history", "history"]

    with time_machine.travel(TODAY, tick=True):
        drive(app, scenario)


def test_the_help_says_where_v_leads_and_offers_f_and_s_only_on_the_chart(session_factory) -> None:
    app = _seed(session_factory)

    async def scenario(pilot) -> None:
        await pilot.press("2")
        await pilot.pause()
        lines = dict(await help_lines(pilot))
        assert lines["v"] == "Chart"
        assert "s" not in lines and "f" not in lines
        await pilot.press("v")
        await pilot.pause()
        lines = dict(await help_lines(pilot))
        assert lines["v"] == "Table"
        assert lines["s"] == "Samples"
        assert lines["f"] == "Range"

    with time_machine.travel(TODAY, tick=True):
        drive(app, scenario)


def test_the_palette_toggles_the_chart_and_cycles_the_samples_from_any_screen(session_factory) -> None:
    app = _seed(session_factory)

    async def scenario(pilot) -> None:
        commands = {c.title: c for c in app.get_system_commands(app.shell)}
        assert all(commands[t].help for t in ("Net worth chart", "Net worth table", "Net worth sample dates"))
        commands["Net worth chart"].callback()
        await pilot.pause()
        assert app.shell._current == "net-worth"
        assert _view(app).query_one(ContentSwitcher).current == "history"
        assert _plotted(app)
        assert app.focused is _chart(app)

        commands["Net worth sample dates"].callback()
        await pilot.pause()
        assert _view(app).role is Role.mid_month

        commands["Net worth table"].callback()
        await pilot.pause()
        assert _view(app).query_one(ContentSwitcher).current == "snapshot"

        await pilot.press("1")
        commands["Net worth sample dates"].callback()
        await pilot.pause()
        assert _view(app).query_one(ContentSwitcher).current == "history"
        assert _view(app).role is Role.salary

    with time_machine.travel(TODAY, tick=True):
        drive(app, scenario)


# size, errors, readers


def test_below_the_minimum_the_message_points_to_v_and_resizing_back_restores_the_chart(session_factory) -> None:
    app = _seed(session_factory)
    seen: list[str] = []

    async def scenario(pilot) -> None:
        await _open(pilot)
        for size in ((140, 14), (30, 30), (140, 40)):
            await pilot.resize_terminal(*size)
            await pilot.pause()
            seen.append(_flat(_chart(app).render().plain))
            assert app.is_running

    with time_machine.travel(TODAY, tick=True):
        drive(app, scenario)

    for message in seen[:2]:
        assert message.startswith("Too small for the chart") and message.endswith("v shows the table.")
    assert "┤" in seen[2] and "2026-04-10" in seen[2]


def test_a_failed_read_clears_the_chart_and_the_tui_runs_on(session_factory, monkeypatch) -> None:
    app = _seed(session_factory)

    async def scenario(pilot) -> None:
        await _open(pilot)
        assert _plotted(app)
        monkeypatch.setattr(NetWorthHistory, "execute", lambda self, *a, **kw: Result.err(EmptySamplingRules()))
        await pilot.press("r")
        await pilot.pause()
        assert status(app) == str(EmptySamplingRules())
        assert _chart(app).series == []
        assert _chart(app).render().plain == NO_SAMPLES
        assert str(_view(app).summary.content) == ""
        assert app.is_running

    with time_machine.travel(TODAY, tick=True):
        drive(app, scenario)


def test_the_chart_works_on_a_reader_and_writes_nothing(session_factory) -> None:
    app = _seed(session_factory, DeviceIsReader(Path("config.toml")))
    expected = _cli_history(session_factory)
    before = ListOperations(session_factory()).execute().unwrap()

    async def scenario(pilot) -> None:
        await _open(pilot)
        await pilot.press("s", "s", "s", "v", "v")
        await pilot.pause()
        assert status(app) == ""
        await pilot.press("v")
        await pilot.pause()
        assert [r["date"] for r in _plotted(app)] == [r["date"] for r in expected]

    with time_machine.travel(TODAY, tick=True):
        drive(app, scenario)

    assert ListOperations(session_factory()).execute().unwrap() == before
