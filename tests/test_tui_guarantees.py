"""Feature-wide guarantees of the TUI feature.

Issue 161. Design §8.3 and §8.4."""

import pytest


def test_cli_output_matches_the_baseline() -> None:
    # TODO: byte for byte against `tests/fixtures/tui_wiring_baseline.txt`
    pytest.skip("scaffold")


def test_crash_mid_write_leaves_the_ledger_unchanged() -> None:
    # TODO: no group recorded
    pytest.skip("scaffold")


def test_every_write_action_is_refused_on_a_reader_device() -> None:
    # TODO: covers the write set
    pytest.skip("scaffold")


def test_smoke_start_import_edit_undo() -> None:
    # TODO: end-to-end flow
    pytest.skip("scaffold")


def test_browsing_every_screen_writes_no_group() -> None:
    # TODO: list-operations unchanged
    pytest.skip("scaffold")
