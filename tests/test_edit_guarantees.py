"""Feature-wide guarantees of the edit feature.

Issue 152. Design `dev/design/edit-and-update.md` §13.3. That existing commands
print what they printed before is held by the frozen oracles
(`test_undo_guarantees.py`, `test_transfer_regression.py`,
`test_pre_feature_equivalence.py`), so nothing here repeats it.
"""

from collections.abc import Callable
from types import ModuleType
from typing import Any

import pytest
from sqlalchemy.orm import sessionmaker

from kohle.use_cases import accounts, journal, splitting, units
from tests.test_rename_account import _kohle, _ok, _refused, _snapshot

# Each edit command, with the module that calls its update service.
_EDITS: list[tuple[list[str], ModuleType, str]] = [
    (["account", "rename", "Groceries", "Food"], accounts, "rename_account_service"),
    (["account", "set-iban", "Groceries", "DE89370400440532013000"], accounts, "set_account_iban_service"),
    (["account", "move", "Groceries", "Home"], accounts, "set_account_parent_service"),
    (["unit", "rename", "ACME", "Acme World Equity"], units, "rename_unit_service"),
    (["split-group", "rename", "Trip", "Lisbon 2026"], splitting, "rename_split_group_service"),
    (["ledger-entries", "set-description", "1", "Corner shop"], journal, "set_entry_description_service"),
]
_IDS = [argv[0] for argv, _, _ in _EDITS]


@pytest.fixture
def ledger(session_factory: sessionmaker) -> sessionmaker:
    """A ledger on which every command of `_EDITS` would change something."""
    for args in (
        ["account", "add", "Checking", "--type", "asset"],
        ["account", "add", "Groceries"],
        ["account", "add", "Home"],
        ["unit", "add", "ACME", "Acme Global Equity"],
        ["split-group", "add", "Trip"],
        ["record", "2026-03-05", "Corner shpo", "80", "--from", "Checking", "--to", "Groceries"],
    ):
        _ok(session_factory, *args)
    return session_factory


@pytest.mark.parametrize(("argv", "module", "service"), _EDITS, ids=_IDS)
def test_a_crash_part_way_through_an_edit_changes_nothing(
    ledger: sessionmaker, monkeypatch: pytest.MonkeyPatch, argv: list[str], module: ModuleType, service: str
) -> None:
    before = _snapshot(ledger)
    written: list[bool] = []
    real: Callable[..., Any] = getattr(module, service)

    def crashing(*args: Any, **kwargs: Any) -> Any:
        # After the real service, so that the row, and the group recording it,
        # are already flushed when the crash comes.
        written.append(real(*args, **kwargs).is_ok)
        raise RuntimeError("disk gone")

    with monkeypatch.context() as patched:
        patched.setattr(module, service, crashing)
        result = _kohle(ledger, *argv)

    assert written == [True]
    assert result.exit_code == 1
    assert "disk gone" in result.output
    # The snapshot includes the trail, so no group was recorded either.
    assert _snapshot(ledger) == before
    _ok(ledger, *argv)
    assert _snapshot(ledger) != before


@pytest.mark.parametrize("argv", [argv for argv, _, _ in _EDITS], ids=_IDS)
def test_a_reader_refuses_every_edit(ledger: sessionmaker, write_config, argv: list[str]) -> None:
    config = write_config('ledger.mode = "reader"\n')

    output = _refused(ledger, *argv)

    assert output == f"Error: this device is configured as a reader; `ledger.mode` is set in {config}\n"
