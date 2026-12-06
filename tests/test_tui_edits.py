"""Cell edits.

Issues 159 and 160."""

import pytest


def test_rename_then_undo_and_redo() -> None:
    # TODO: Groceris to Groceries
    pytest.skip("scaffold")


def test_refused_edit_keeps_the_editor_open_with_the_typed_text() -> None:
    # TODO: duplicate name; nothing written
    pytest.skip("scaffold")


def test_move_under_a_parent_with_postings_is_refused() -> None:
    # TODO: `MoveAccount` message
    pytest.skip("scaffold")


def test_noop_edit_says_nothing_changed() -> None:
    # TODO: no group
    pytest.skip("scaffold")


def test_iban_clear_and_parent_top_level_choice() -> None:
    # TODO: explicit clear and top-level
    pytest.skip("scaffold")


def test_description_edit_refused_on_imported_entries() -> None:
    # TODO: `SetEntryDescription` message
    pytest.skip("scaffold")


def test_edits_refused_on_a_reader_device() -> None:
    # TODO: every edit
    pytest.skip("scaffold")
