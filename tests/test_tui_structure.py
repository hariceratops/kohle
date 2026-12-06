"""Structural guards for the TUI.

Design §8.3."""

import pytest


def test_every_tui_module_imports() -> None:
    # TODO: 153
    pytest.skip("scaffold")


def test_tui_imports_no_services_or_uow() -> None:
    # TODO: 153
    pytest.skip("scaffold")


def test_unwrap_only_where_allowed() -> None:
    # TODO: 153: AST scan of `kohle/app/tui/`
    pytest.skip("scaffold")


def test_table_specs_name_fields_of_frozen_row_types() -> None:
    # TODO: 153
    pytest.skip("scaffold")


def test_no_delete_or_add_bindings() -> None:
    # TODO: 159: no `ctrl+d` or `ctrl+a`
    pytest.skip("scaffold")


def test_write_use_cases_are_exactly_the_covered_set() -> None:
    # TODO: 161: ImportStatement, Undo, Redo, RenameAccount, SetAccountIban, MoveAccount, SetEntryDescription
    pytest.skip("scaffold")


def test_footer_keys_appear_in_the_guide() -> None:
    # TODO: 161: every `show=True` key is in `docs/tui.md`
    pytest.skip("scaffold")
