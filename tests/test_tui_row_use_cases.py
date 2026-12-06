"""Row dataclasses returned by list use cases.

Design §8.2, issues 153 and 154."""

import pytest


def test_list_account_returns_frozen_account_rows() -> None:
    # TODO: `ListAccount` returns `AccountRow`; CLI `list-accounts` output unchanged
    pytest.skip("scaffold")


def test_account_statement_matches_entries_in_period() -> None:
    # TODO: `QueryAccountStatement` lines equal `entries-in-period` for the same account and range
    pytest.skip("scaffold")
