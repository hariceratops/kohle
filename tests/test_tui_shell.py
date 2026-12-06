"""Startup and shell.

Design §8.1, issue 153."""

import pytest


def test_starts_and_shows_the_accounts_tree() -> None:
    # TODO: startup against a `kohle-cli init` ledger
    pytest.skip("scaffold")


def test_behind_ledger_exits_with_the_cli_message() -> None:
    # TODO: `LedgerBehind` before any screen shows
    pytest.skip("scaffold")


def test_error_shows_in_status_bar_and_tui_stays_up() -> None:
    # TODO: a `Result` error never exits
    pytest.skip("scaffold")


def test_refresh_reloads_the_screen() -> None:
    # TODO: refresh key picks up an outside write
    pytest.skip("scaffold")


def test_browsing_leaves_list_operations_unchanged() -> None:
    # TODO: no group from reads
    pytest.skip("scaffold")
