"""Row dataclasses returned by list use cases.

Design §8.2, issues 153 and 154."""

import dataclasses
from datetime import date

import pytest

from kohle.domain.domain_errors import AccountIdNotFound, EndDatePrecedesStartDateError
from kohle.domain.models import Account, AccountType, JournalLine
from kohle.use_cases.accounts import AccountRow, AddAccount, ListAccount
from kohle.use_cases.journal import QueryAccountStatement, QueryJournalByPeriod
from tests.tui_helpers import cli


def test_list_account_returns_frozen_account_rows(session_factory) -> None:
    AddAccount(session_factory()).execute("Assets", AccountType.asset).unwrap()
    AddAccount(session_factory()).execute(
        "Checking", AccountType.asset, "DE89370400440532013000", "Assets"
    ).unwrap()

    rows = ListAccount(session_factory()).execute().unwrap()

    assert rows == [
        AccountRow(1, "Assets", AccountType.asset, None, None, None),
        AccountRow(2, "Checking", AccountType.asset, "DE89370400440532013000", 1, "Assets"),
    ]
    assert not any(isinstance(row, Account) for row in rows)
    with pytest.raises(dataclasses.FrozenInstanceError):
        rows[0].name = "Other"  # type: ignore[misc]
    assert cli(["account", "list"], session_factory).output == (
        "account      type    iban\n"
        "-----------  ------  ----------------------\n"
        "Assets/      asset   -\n"
        "|- Checking  asset   DE89370400440532013000\n"
    )


def _checking_id(session_factory) -> int:
    return next(a.id for a in ListAccount(session_factory()).execute().unwrap() if a.name == "Checking")


def _post(session_factory) -> None:
    AddAccount(session_factory()).execute("Checking", AccountType.asset).unwrap()
    AddAccount(session_factory()).execute("Groceries", AccountType.expense).unwrap()
    for day, description, amount in (("2026-03-05", "market", "12.50"), ("2026-03-10", "bakery", "4")):
        result = cli(["record", day, description, amount, "--from", "Checking", "--to", "Groceries"], session_factory)
        assert result.exit_code == 0, result.output


def test_account_statement_matches_entries_in_period(session_factory) -> None:
    _post(session_factory)
    by_name = QueryJournalByPeriod(session_factory()).execute("Checking", date(2026, 3, 1), date(2026, 3, 31)).unwrap()

    statement = QueryAccountStatement(session_factory()).execute(_checking_id(session_factory), date(2026, 3, 1), date(2026, 3, 31)).unwrap()

    assert statement.account == "Checking"
    assert statement.lines == by_name
    assert [line.description for line in statement.lines] == ["market", "bakery"]
    assert not any(isinstance(line, JournalLine) for line in statement.lines)
    with pytest.raises(dataclasses.FrozenInstanceError):
        statement.lines[0].unit = "USD"  # type: ignore[misc]
    shown = cli(["ledger-entries", "list", "Checking", "--from", "2026-03-01", "--to", "2026-03-31"], session_factory).output
    assert [(line.entry_date.isoformat(), line.description) for line in statement.lines] == [
        (row.split()[1], row.split()[2]) for row in shown.splitlines()[2:]
    ]


def test_account_statement_refuses_a_reversed_range_like_the_name_keyed_query(session_factory) -> None:
    _post(session_factory)

    by_name = QueryJournalByPeriod(session_factory()).execute("Checking", date(2026, 3, 31), date(2026, 3, 1))
    by_id = QueryAccountStatement(session_factory()).execute(_checking_id(session_factory), date(2026, 3, 31), date(2026, 3, 1))

    assert isinstance(by_id.unwrap_err(), EndDatePrecedesStartDateError)
    assert type(by_id.unwrap_err()) is type(by_name.unwrap_err())
    equal = QueryAccountStatement(session_factory()).execute(_checking_id(session_factory), date(2026, 3, 1), date(2026, 3, 1))
    assert isinstance(equal.unwrap_err(), EndDatePrecedesStartDateError)


def test_account_statement_for_a_stale_id_is_account_id_not_found(session_factory) -> None:
    _post(session_factory)

    result = QueryAccountStatement(session_factory()).execute(999, date(2026, 3, 1), date(2026, 3, 31))

    assert isinstance(result.unwrap_err(), AccountIdNotFound)
