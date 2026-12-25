"""Scalable Capital text statement parser."""

from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy.orm import Session

from kohle.app.plugins.kohle_scalable_capital_importer import (
    MalformedEntry,
    MissingAccountLines,
    ScalableCapitalStatementImporter,
)
from kohle.domain.models import AccountType, UnitKind
from kohle.plugin.importer_plugin import CashRow, SecurityRow, StatementUnreadable
from kohle.use_cases.accounts import AddAccount
from kohle.use_cases.journal import ImportStatement, QueryAccountBalance
from kohle.use_cases.units import AddUnit

FIXTURE = Path(__file__).parent / "fixtures" / "scalable_capital.txt"
HEADER = ("DE00 0000 0000 0000 0000 00", "1234567")


def _statement(tmp_path: Path, *lines: str, header: tuple[str, ...] = HEADER) -> str:
    path = tmp_path / "statement.txt"
    path.write_text("\n".join([*header, *lines]) + "\n", encoding="utf-8")
    return str(path)


def _import(path: str):
    return ScalableCapitalStatementImporter().import_statement(path)


def test_parses_every_entry_type_in_statement_order() -> None:
    rows = _import(str(FIXTURE)).unwrap()

    assert rows == [
        SecurityRow(
            entry_date=date(2026, 12, 4),
            reference="SCALnJq5kxJ2WRb",
            description="Savings Plan Vanguard S&P 500 (Dist)",
            instrument_identifier="IE00B3XXRP09",
            quantity=Decimal("0.77"),
            unit_price=Decimal(100) / Decimal("0.77"),
            total=Decimal("100.00"),
        ),
        CashRow(
            entry_date=date(2021, 11, 20),
            reference="4KISNF5CC1YGNSJB3I22KK",
            description="Scalable Capital Broker 2x savings plans",
            amount=Decimal("200.00"),
            counterparty_name=None,
            counterparty_iban=None,
        ),
        CashRow(
            entry_date=date(2021, 11, 20),
            reference="999198_qmjJAvoPsYyMtUUEBPjuad",
            description="Distribution Apple",
            amount=Decimal("0.24"),
            counterparty_name=None,
            counterparty_iban=None,
        ),
        CashRow(
            entry_date=date(2020, 4, 18),
            reference="e86248f4-837f-4f15-afaf-d94b0e9c200",
            description="Interest",
            amount=Decimal("0.91"),
            counterparty_name=None,
            counterparty_iban=None,
        ),
        SecurityRow(
            entry_date=date(2020, 4, 18),
            reference="SCALTpH6RsnpadE",
            description="Buy iShares Core MSCI World UCITS ETF",
            instrument_identifier="IE00B4L5Y983",
            quantity=Decimal(1),
            unit_price=Decimal("80.18"),
            total=Decimal("80.18"),
        ),
    ]


def test_thousands_separators_in_an_amount_are_read(tmp_path: Path) -> None:
    path = _statement(tmp_path, "Friday, 4 December 2026", "Deposit", "€1,200.50", "R-1")

    row = _import(path).unwrap()[0]

    assert isinstance(row, CashRow)
    assert row.amount == Decimal("1200.50")
    assert row.description == "Deposit"


def test_a_utf8_bom_is_ignored(tmp_path: Path) -> None:
    path = tmp_path / "statement.txt"
    path.write_text("\n".join([*HEADER, "Friday, 4 December 2026", "Interest", "€0.10", "R-1"]), encoding="utf-8-sig")

    assert len(_import(str(path)).unwrap()) == 1


def test_a_weekday_that_does_not_match_the_date_is_accepted(tmp_path: Path) -> None:
    path = _statement(tmp_path, "Tuesday, 20 November 2021", "Interest", "€0.10", "R-1")

    assert _import(path).unwrap()[0].entry_date == date(2021, 11, 20)


@pytest.mark.parametrize("header", [(), ("only one line",), ("a", "b", "c")])
def test_the_two_account_lines_are_required(tmp_path: Path, header: tuple[str, ...]) -> None:
    path = _statement(tmp_path, "Friday, 4 December 2026", "Interest", "€0.10", "R-1", header=header)

    error = _import(path).unwrap_err()

    assert isinstance(error, MissingAccountLines)
    assert error.found == len(header)


def test_a_file_with_no_date_is_refused(tmp_path: Path) -> None:
    error = _import(_statement(tmp_path)).unwrap_err()

    assert isinstance(error, MissingAccountLines)


def _entry_error(tmp_path: Path, *entry: str) -> MalformedEntry:
    error = _import(_statement(tmp_path, "Friday, 4 December 2026", *entry)).unwrap_err()
    assert isinstance(error, MalformedEntry)
    return error


def _trade(tmp_path: Path, *entry: str) -> SecurityRow:
    row = _import(_statement(tmp_path, "Friday, 4 December 2026", *entry)).unwrap()[0]
    assert isinstance(row, SecurityRow)
    return row


@pytest.mark.parametrize(
    "shares, price, total, held",
    [
        ("0.77", "€129.87", "€-100.00", Decimal("0.770001")),
        ("0.03", "€312.45", "€-10.00", Decimal("0.032005")),
        ("0.77", "€129.8712", "€-100.00", Decimal("0.769994")),
    ],
)
def test_a_price_line_gives_the_share_count_total_over_price(
    tmp_path: Path, shares: str, price: str, total: str, held: Decimal
) -> None:
    row = _trade(tmp_path, "Savings Plan", "X", "IE00B3XXRP09", f"{shares} Shr.", price, total, "R-1")

    assert row.quantity == held
    assert row.total == -Decimal(total.removeprefix("€"))


def test_a_trade_without_a_price_line_keeps_the_printed_quantity(tmp_path: Path) -> None:
    row = _trade(tmp_path, "Buy", "X", "IE00B3XXRP09", "0.77 Shr.", "€-100.00", "R-1")

    assert row.quantity == Decimal("0.77")


def test_an_unknown_entry_type_names_the_line(tmp_path: Path) -> None:
    error = _entry_error(tmp_path, "Sell", "Apple", "US0378331005", "1 Shr.", "€10.00", "R-1")

    assert error.line == 4
    assert "'Sell'" in str(error)


@pytest.mark.parametrize(
    "entry, problem",
    [
        (("Buy", "X", "IE00B4L5Y983", "1 Shr.", "€80.18", "R-1"), "must be negative"),
        (("Buy", "X", "1 Shr.", "€-80.18", "R-1"), "ISIN"),
        (("Buy", "X", "IE00B4L5Y983", "€-80.18", "R-1"), "quantity"),
        (("Buy", "X", "IE00B4L5Y983", "0 Shr.", "€-80.18", "R-1"), "quantity"),
        (("Interest", "1 Shr.", "€0.10", "R-1"), "cannot have a quantity"),
        (("Interest", "0.10", "R-1"), "not like €12.34"),
        (("Interest", "R-1"), "needs an amount and a reference"),
        (("Distribution", "Apple", "€0.22"), "no reference line after the amount '€0.22'"),
        (("Interest", "€1.00", "€0.10", "R-1"), "cannot have a quantity or a price"),
        (("Buy", "X", "IE00B4L5Y983", "0.77 Shr.", "€-129.87", "€-100.00", "R-1"), "must be positive"),
        (("Buy", "X", "IE00B4L5Y983", "0.77 Shr.", "€129.87", "€129.90", "€-100.00", "R-1"), "two price lines"),
        (("Buy", "X", "IE00B4L5Y983", "0.50 Shr.", "€129.87", "€-100.00", "R-1"), "is 0.770001 shares"),
    ],
)
def test_a_malformed_entry_says_what_is_wrong(tmp_path: Path, entry: tuple[str, ...], problem: str) -> None:
    assert problem in str(_entry_error(tmp_path, *entry))


def test_a_date_that_does_not_exist_is_refused(tmp_path: Path) -> None:
    path = _statement(tmp_path, "Saturday, 31 February 2026", "Interest", "€0.10", "R-1")

    error = _import(path).unwrap_err()

    assert isinstance(error, MalformedEntry)
    assert "not a real date" in str(error)


def test_an_unreadable_file_is_returned_not_raised(tmp_path: Path) -> None:
    error = _import(str(tmp_path / "missing.txt")).unwrap_err()

    assert isinstance(error, StatementUnreadable)


def test_the_statement_imports_into_the_ledger_at_the_printed_totals(session: Session) -> None:
    for name in ("Scalable Cash", "Scalable Depot"):
        AddAccount(session).execute(name, AccountType.asset).unwrap()
    for isin in ("IE00B3XXRP09", "IE00B4L5Y983"):
        AddUnit(session).execute(isin, isin, UnitKind.security).unwrap()
    rows = _import(str(FIXTURE)).unwrap()

    assert ImportStatement(session).execute("Scalable Cash", rows, "Scalable Depot").unwrap() == 5

    cash = {p.unit_identifier: p.quantity for p in QueryAccountBalance(session).execute("Scalable Cash").unwrap()}
    assert cash == {"EUR": Decimal("200.00") + Decimal("0.24") + Decimal("0.91") - Decimal("100.00") - Decimal("80.18")}
    depot = {p.unit_identifier: p for p in QueryAccountBalance(session).execute("Scalable Depot").unwrap()}
    assert depot["IE00B3XXRP09"].quantity == Decimal("0.77")
    assert (depot["IE00B3XXRP09"].average_cost * Decimal("0.77")).quantize(Decimal("0.01")) == Decimal("100.00")
    assert ImportStatement(session).execute("Scalable Cash", rows, "Scalable Depot").unwrap() == 0
