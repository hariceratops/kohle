"""Net worth and budget views.

Issues 155 and 156."""

import re
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import time_machine
from rich.text import Text

from kohle.app.tui.colours import ERROR, ESTIMATE
from kohle.app.tui.tui import KohleApp
from kohle.app.tui.views.budget import BudgetView
from kohle.app.tui.views.net_worth import NetWorthView
from kohle.infrastructure.transaction_context import DbTransactionContext
from kohle.services.price_services import add_price_service
from kohle.services.unit_services import get_unit_by_identifier_service
from tests.tui_helpers import cli, drive, status, table, table_rows


def _seed(session_factory, priced: bool = True) -> KohleApp:
    commands = [
        ["account", "add", "People", "--type", "asset"],
        ["account", "add", "Girokonto", "--type", "asset"],
        ["account", "add", "Demat", "--type", "asset"],
        ["account", "add", "Opening", "--type", "income"],
        ["unit", "add", "EUR", "Euro", "--kind", "currency"],
        ["record", "2026-01-01", "Opening", "1000", "--from", "Opening", "--to", "Girokonto"],
    ]
    if priced:
        commands += [
            ["unit", "add", "INR", "Indian rupee", "--kind", "currency"],
            *(["unit", "add", name, name, "--kind", "security"] for name in ("FRESH", "STALE", "NEVER", "INFY")),
            ["record", "2026-01-02", "Remit", "90000", "--from", "Girokonto", "--to", "Demat", "--to-unit", "INR", "--total", "1000"],
            ["record", "2026-01-03", "Buy", "10", "--from", "Opening", "--to", "Demat", "--to-unit", "FRESH", "--total", "100"],
            ["record", "2026-01-03", "Buy", "3", "--from", "Opening", "--to", "Demat", "--to-unit", "STALE", "--total", "150"],
            ["record", "2026-01-03", "Buy", "5", "--from", "Opening", "--to", "Demat", "--to-unit", "NEVER", "--total", "20"],
            ["record", "2026-01-03", "Buy", "100", "--from", "Opening", "--to", "Demat", "--to-unit", "INFY", "--total", "1500"],
        ]
    for args in commands:
        result = cli(args, session_factory)
        assert result.exit_code == 0, result.output
    if priced:
        today = date.today()  # noqa: DTZ011 - matches the CLI's own clock
        with session_factory() as session:
            ctx = DbTransactionContext(session)
            for unit, age, price, currency in (
                ("FRESH", 1, "12", "EUR"),
                ("STALE", 30, "60", "EUR"),
                ("INFY", 1, "1500", "INR"),
                ("INR", 1, "0.0104", "EUR"),
            ):
                unit_id = get_unit_by_identifier_service(ctx, unit).unwrap().id
                add_price_service(ctx, unit_id, today - timedelta(days=age), Decimal(price), "file", currency).unwrap()
            session.commit()
    return KohleApp(session_factory, Path("test.db"), None)


def _cli_lines(session_factory) -> list[str]:
    return cli(["report", "net-worth"], session_factory).output.splitlines()


def _statuses(lines: list[str]) -> dict[str, str]:
    """Each flagged unit's status text, as the CLI prints it."""
    found = {}
    for line in lines:
        match = re.search(r"(stale \(\d{4}-\d\d-\d\d\)|no price \(at cost\))", line)
        if match:
            found[line.split()[2]] = match.group(1)
    return found


def test_net_worth_matches_the_cli(session_factory) -> None:
    app = _seed(session_factory)
    lines = _cli_lines(session_factory)
    cli_at_market = next(line for line in lines if line.startswith("Net worth (at market)")).split(": ")[1]
    cli_at_cost = next(line for line in lines if line.startswith("Net worth (at cost)")).split(": ")[1]
    cli_estimates = next(line for line in lines if "holdings estimated" in line)

    async def scenario(pilot) -> None:
        await pilot.press("2")
        await pilot.pause()
        view = app.shell.query_one(NetWorthView)
        strip = view.strip.content
        assert isinstance(strip, Text)
        assert strip.plain == (
            f"Net worth {cli_at_market} at market · {cli_at_cost} at cost"
            f" · as of {date.today().isoformat()} · {cli_estimates}"  # noqa: DTZ011
        )
        assert [(strip.plain[s.start : s.end], s.style) for s in strip.spans] == [(cli_estimates, ESTIMATE)]

        rows = table_rows(app, "net-worth", 0)
        headers = [str(c.label) for c in table(app, "net-worth", 0).grid.columns.values()]
        flag = headers.index("flag")
        shown = {row[1]: row[flag] for row in rows if row[flag] != "-"}
        assert shown == _statuses(lines)
        assert len(shown) == 2

        flagged_units = set(shown)
        grid = table(app, "net-worth", 0).grid
        for i in range(grid.row_count):
            row = grid.get_row_at(i)
            for column, cell in zip(headers, row, strict=True):
                style = str(cell.style) if isinstance(cell, Text) else ""
                expected = ESTIMATE if str(row[1]) in flagged_units and column in ("market value", "flag") else ""
                assert style == expected, (row[1], column)

        cli_tail = lines[lines.index(next(line for line in lines if "in EUR" in line)) + 2 :]
        expected_subtotals = [re.split(r"\s{2,}", line.strip()) for line in cli_tail]
        assert table_rows(app, "net-worth", 1) == expected_subtotals
        assert table(app, "net-worth", 1).display

    drive(app, scenario)


def test_net_worth_hides_subtotals_on_a_euro_only_ledger(session_factory) -> None:
    app = _seed(session_factory, priced=False)
    lines = _cli_lines(session_factory)

    async def scenario(pilot) -> None:
        await pilot.press("2")
        await pilot.pause()
        assert not any("in EUR" in line for line in lines)
        assert table_rows(app, "net-worth", 1) == []
        assert not table(app, "net-worth", 1).display
        strip = app.shell.query_one(NetWorthView).strip.content
        assert isinstance(strip, Text)
        assert strip.plain.endswith("0 of 0 holdings estimated")
        assert not strip.spans

    drive(app, scenario)


BUDGET_TODAY = date(2026, 2, 12)


def _seed_budget(session_factory) -> KohleApp:
    commands = [
        ["account", "add", "People", "--type", "asset"],
        ["account", "add", "Unclassified Expense"],
        ["account", "add", "Food"],
        ["account", "add", "Bakery", "--parent", "Food"],
        ["account", "add", "Groceries"],
        ["account", "add", "Fun"],
        ["account", "add", "Cash", "--type", "asset"],
        ["unit", "add", "EUR", "Euro", "--kind", "currency"],
        ["workday-calendar", "set", "--from", "start", "DE-BY"],
        ["spending-cap", "set", "Food", "300", "day 1", "--from", "2026-01-01"],
        ["spending-cap", "set", "Groceries", "100", "every 2 weeks from 2026-01-02", "--from", "2026-01-01"],
        ["spending-cap", "set", "Fun", "50", "day 1", "--from", "2026-01-01"],
        ["spending-cap", "end", "Fun", "--from", "2026-02-05"],
        ["record", "2026-01-05", "x", "100", "--from", "Cash", "--to", "Bakery"],
        ["record", "2026-02-10", "x", "950", "--from", "Cash", "--to", "Bakery"],
        ["record", "2026-01-20", "x", "130", "--from", "Cash", "--to", "Groceries"],
        ["record", "2026-02-02", "x", "20", "--from", "Cash", "--to", "Fun"],
        ["record", "2026-02-09", "x", "7", "--from", "Cash", "--to", "Unclassified Expense"],
    ]
    for args in commands:
        result = cli(args, session_factory)
        assert result.exit_code == 0, (args, result.output)
    return KohleApp(session_factory, Path("test.db"), None)


def _cli_budget(session_factory, *args: str) -> list[list[str]]:
    with time_machine.travel(BUDGET_TODAY, tick=True):
        output = cli(["report", "budget", *args], session_factory).output
    return [re.split(r"\s{2,}", line.strip()) for line in output.splitlines()[2:]]


def _budget_view(app: KohleApp) -> BudgetView:
    return app.shell.query_one(BudgetView)


def test_budget_matches_the_cli(session_factory) -> None:
    app = _seed_budget(session_factory)
    default = _cli_budget(session_factory)
    explicit = _cli_budget(session_factory, "--from", "2026-01-10", "--to", "2026-02-05")
    notes = [row[-1] for row in default]
    assert any("partial day" in n for n in notes)
    assert any(n == "short" for n in notes)

    async def scenario(pilot) -> None:
        await pilot.press("4")
        await pilot.pause()
        view = _budget_view(app)
        assert (view.bar.start_input.value, view.bar.end_input.value) == ("2026-01-01", "2026-02-12")
        assert table_rows(app, "budget") == default
        rows = table_rows(app, "budget")
        capped = [r for r in rows if r[0] not in ("Unclassified Expense", "(uncapped)")]
        spent = sum(Decimal(r[4]) for r in capped)
        cap = sum(Decimal(r[3]) for r in capped)
        strip = view.strip.content
        assert isinstance(strip, Text)
        assert strip.plain == f"Spent {spent:.2f} of {cap:.2f} capped, 2026-01-01 to 2026-02-12"
        assert spent > cap
        assert [(strip.plain[s.start : s.end], s.style) for s in strip.spans] == [(f"{spent:.2f}", ERROR)]

        grid = table(app, "budget").grid
        headers = [str(c.label) for c in grid.columns.values()]
        for i in range(grid.row_count):
            row = grid.get_row_at(i)
            over = "over" in str(row[headers.index("note")])
            for column, cell in zip(headers, row, strict=True):
                style = str(cell.style) if isinstance(cell, Text) else ""
                assert style == (ERROR if over and column in ("over/under", "note") else ""), (row[0], column)

        await pilot.press("f")
        view.bar.start_input.value = "2026-01-10"
        view.bar.end_input.value = "2026-02-05"
        await pilot.press("enter")
        await pilot.pause()
        assert table_rows(app, "budget") == explicit
        assert view.range == (date(2026, 1, 10), date(2026, 2, 5))

        await pilot.press("f")
        view.bar.start_input.value = ""
        view.bar.end_input.value = ""
        await pilot.press("enter")
        await pilot.pause()
        assert table_rows(app, "budget") == default

    with time_machine.travel(BUDGET_TODAY, tick=True):
        drive(app, scenario)


def test_budget_range_refusals_are_shown(session_factory) -> None:
    app = _seed_budget(session_factory)

    async def scenario(pilot) -> None:
        await pilot.press("4")
        await pilot.pause()
        view = _budget_view(app)
        before = table_rows(app, "budget")
        await pilot.press("f")
        view.bar.end_input.focus()
        view.bar.end_input.value = "2026-02-13"
        await pilot.press("enter")
        await pilot.pause()
        assert status(app) == "to: 2026-02-13 is after today"
        assert view.bar.end_input.has_class("-refused")
        assert not view.bar.start_input.has_class("-refused")
        refused = cli(["report", "budget", "--to", "2026-02-13"], session_factory)
        assert "Invalid value for --to: 2026-02-13 is after today" in refused.output

        view.bar.start_input.value = "2026-02-02"
        view.bar.end_input.value = "2026-02-01"
        await pilot.press("enter")
        await pilot.pause()
        assert status(app) == "from: 2026-02-02 is after the last date 2026-02-01"
        refused = cli(["report", "budget", "--from", "2026-02-02", "--to", "2026-02-01"], session_factory)
        assert "Invalid value for --from: 2026-02-02 is after the last date 2026-02-01" in refused.output

        view.bar.start_input.value = "2026-13-01"
        view.bar.end_input.value = "2026-02-01"
        await pilot.press("enter")
        await pilot.pause()
        assert status(app) == "from: '2026-13-01' is not a date YYYY-MM-DD"
        assert view.bar.start_input.has_class("-refused")
        assert not view.bar.end_input.has_class("-refused")
        assert table_rows(app, "budget") == before
        assert view.range == (date(2026, 1, 1), BUDGET_TODAY)

    with time_machine.travel(BUDGET_TODAY, tick=True):
        drive(app, scenario)
