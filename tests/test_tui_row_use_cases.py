"""Row dataclasses returned by list use cases.

Design §8.2, issues 153 and 154."""

import dataclasses

import pytest

from kohle.domain.models import Account, AccountType
from kohle.use_cases.accounts import AccountRow, AddAccount, ListAccount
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
    assert cli(["list-accounts"], session_factory).output == (
        "account      type    iban\n"
        "-----------  ------  ----------------------\n"
        "Assets/      asset   -\n"
        "|- Checking  asset   DE89370400440532013000\n"
    )


def test_account_statement_matches_entries_in_period() -> None:
    # TODO: `QueryAccountStatement` lines equal `entries-in-period` for the same account and range
    pytest.skip("scaffold")
