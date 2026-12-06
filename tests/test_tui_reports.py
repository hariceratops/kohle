"""Net worth and budget views.

Issues 155 and 156."""

import pytest


def test_net_worth_matches_the_cli() -> None:
    # TODO: totals and flags equal `kohle-cli net-worth`
    pytest.skip("scaffold")


def test_budget_matches_the_cli() -> None:
    # TODO: rows equal `kohle-cli budget`
    pytest.skip("scaffold")


def test_budget_range_refusals_are_shown() -> None:
    # TODO: end after today, start after end
    pytest.skip("scaffold")
