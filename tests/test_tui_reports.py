"""Net worth and budget views.

Issues 155 and 156."""

import re
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from rich.text import Text

from kohle.app.tui.colours import ESTIMATE
from kohle.app.tui.tui import KohleApp
from kohle.app.tui.views.net_worth import NetWorthView
from kohle.infrastructure.transaction_context import DbTransactionContext
from kohle.services.price_services import add_price_service
from kohle.services.unit_services import get_unit_by_identifier_service
from tests.tui_helpers import cli, drive, table, table_rows


def _seed(session_factory, priced: bool = True) -> KohleApp:
    commands = [
        ["add-account", "People", "--type", "asset"],
        ["add-account", "Girokonto", "--type", "asset"],
        ["add-account", "Demat", "--type", "asset"],
        ["add-account", "Opening", "--type", "income"],
        ["add-unit", "EUR", "Euro", "--kind", "currency"],
        ["record", "2026-01-01", "Opening", "1000", "--from", "Opening", "--to", "Girokonto"],
    ]
    if priced:
        commands += [
            ["add-unit", "INR", "Indian rupee", "--kind", "currency"],
            *(["add-unit", name, name, "--kind", "security"] for name in ("FRESH", "STALE", "NEVER", "INFY")),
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
    return cli(["net-worth"], session_factory).output.splitlines()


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
        await pilot.press("3")
        await pilot.pause()
        view = app.shell.query_one(NetWorthView)
        strip = view.strip.content
        assert isinstance(strip, Text)
        assert strip.plain == (
            f"Net worth {cli_at_market} at market · {cli_at_cost} at cost"
            f" · as of {date.today().isoformat()} · {cli_estimates}"  # noqa: DTZ011
        )
        # Only the estimates line is amber, and only because something is estimated.
        assert [(strip.plain[s.start : s.end], s.style) for s in strip.spans] == [(cli_estimates, ESTIMATE)]

        rows = table_rows(app, "net-worth", 0)
        headers = [str(c.label) for c in table(app, "net-worth", 0).grid.columns.values()]
        flag = headers.index("flag")
        shown = {row[1]: row[flag] for row in rows if row[flag] != "-"}
        assert shown == _statuses(lines)
        assert len(shown) == 2

        # A flagged row's market value and flag are amber; every other cell has no colour.
        flagged_units = set(shown)
        grid = table(app, "net-worth", 0).grid
        for i in range(grid.row_count):
            row = grid.get_row_at(i)
            for column, cell in zip(headers, row, strict=True):
                style = str(cell.style) if isinstance(cell, Text) else ""
                expected = ESTIMATE if str(row[1]) in flagged_units and column in ("market value", "flag") else ""
                assert style == expected, (row[1], column)

        # Subtotals are the CLI's, in the same order.
        cli_tail = lines[lines.index(next(line for line in lines if "in EUR" in line)) + 2 :]
        expected_subtotals = [re.split(r"\s{2,}", line.strip()) for line in cli_tail]
        assert table_rows(app, "net-worth", 1) == expected_subtotals
        assert table(app, "net-worth", 1).display

    drive(app, scenario)


def test_net_worth_hides_subtotals_on_a_euro_only_ledger(session_factory) -> None:
    app = _seed(session_factory, priced=False)
    lines = _cli_lines(session_factory)

    async def scenario(pilot) -> None:
        await pilot.press("3")
        await pilot.pause()
        assert not any("in EUR" in line for line in lines)
        assert table_rows(app, "net-worth", 1) == []
        assert not table(app, "net-worth", 1).display
        strip = app.shell.query_one(NetWorthView).strip.content
        assert isinstance(strip, Text)
        assert strip.plain.endswith("0 of 0 holdings estimated")
        assert not strip.spans

    drive(app, scenario)


def test_budget_matches_the_cli() -> None:
    # TODO: rows equal `kohle-cli budget`
    pytest.skip("scaffold")


def test_budget_range_refusals_are_shown() -> None:
    # TODO: end after today, start after end
    pytest.skip("scaffold")
