"""Temporary: removed with the old-name hints at the January rollout.

Design: dev/design/cli-command-naming.md §4.4, §8.2.
"""

import pytest


@pytest.mark.skip(reason="TODO issue 175: hint table, one test per old name, replacement named")
def test_every_old_name_fails_naming_its_replacement() -> None:
    # TODO 175: parametrise over RENAMED_COMMANDS / REMOVED_COMMANDS; exit 1, nothing runs.
    ...


@pytest.mark.skip(reason="TODO issue 175: hint table is a subset of the spec mapping")
def test_hint_table_is_a_subset_of_the_spec_mapping() -> None:
    # TODO 175: parse the spec's mapping tables; every new name resolves.
    # TODO 181: also assert the reverse, every spec row is in the table.
    ...


@pytest.mark.skip(reason="TODO issue 175: sweep for old names, per slice")
def test_no_old_name_remains_outside_the_hint_table() -> None:
    # TODO 175-181: parametrise by the hint table; scan the sweep scope of design §8.2.
    ...
