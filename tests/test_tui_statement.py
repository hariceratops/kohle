"""Statement view.

Issue 154."""

import pytest


def test_statement_matches_entries_in_period() -> None:
    # TODO: cells equal the CLI's rows
    pytest.skip("scaffold")


def test_bracket_keys_shift_the_range() -> None:
    # TODO: `[` and `]` shift by the range's own length
    pytest.skip("scaffold")


def test_invalid_date_shows_a_message() -> None:
    # TODO: status bar, TUI stays up
    pytest.skip("scaffold")
