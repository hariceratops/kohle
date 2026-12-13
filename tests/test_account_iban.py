"""`account set-iban`, and the normalised IBAN check on `account add`.

Issue 148. Design `dev/design/edit-and-update.md` §4, §9 and §13.1.
"""

import pytest
from click.testing import CliRunner
from click.testing import Result as CliResult
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from kohle.app.cli.cli import cli
from kohle.db.connection import base
from kohle.domain.domain_errors import AccountIdNotFound, DuplicateIBAN, EmptyIBAN
from kohle.domain.models import Account, Operation, OperationGroup
from kohle.use_cases.accounts import FindAccountId, SetAccountIban
from kohle.use_cases.edits import Edited

_SPACED = "DE89 3704 0044 0532 0130 00"
_PACKED = "DE89370400440532013000"
_OTHER = "DE02120300000000202051"


def _kohle(session_factory: sessionmaker, *args: str) -> CliResult:
    return CliRunner().invoke(cli, list(args), obj=session_factory)


def _ok(session_factory: sessionmaker, *args: str) -> str:
    result = _kohle(session_factory, *args)
    assert result.exit_code == 0, result.output
    return result.output


def _snapshot(session_factory: sessionmaker) -> dict[str, list[tuple]]:
    with session_factory() as session:
        return {
            table.name: [tuple(row) for row in session.execute(select(table).order_by(table.c.id))]
            for table in base.metadata.sorted_tables
        }


def _refused(session_factory: sessionmaker, *args: str) -> str:
    before = _snapshot(session_factory)
    result = _kohle(session_factory, *args)
    assert result.exit_code == 1, result.output
    assert _snapshot(session_factory) == before
    return result.output


def _id(session_factory: sessionmaker, name: str) -> int:
    return FindAccountId(session_factory()).execute(name).unwrap()


def _iban(session_factory: sessionmaker, name: str) -> str | None:
    with session_factory() as session:
        return session.scalars(select(Account.iban).where(Account.name == name, Account.deleted_at.is_(None))).one()


def _labels(session_factory: sessionmaker) -> list[str]:
    with session_factory() as session:
        return list(session.scalars(select(OperationGroup.label).order_by(OperationGroup.id)))


def _add(session_factory: sessionmaker, name: str, iban: str | None = None) -> None:
    _ok(session_factory, "account", "add", name, "--type", "asset", *(["--iban", iban] if iban else []))


@pytest.mark.parametrize(
    ("old", "new", "label"),
    [
        (None, _SPACED, f"account set-iban Checking: - → {_SPACED}"),
        (_OTHER, _SPACED, f"account set-iban Checking: {_OTHER} → {_SPACED}"),
        (_OTHER, None, f"account set-iban Checking: {_OTHER} → -"),
    ],
    ids=["set", "replace", "clear"],
)
def test_a_change_is_one_labelled_group_that_undoes_and_redoes(
    session_factory: sessionmaker, old: str | None, new: str | None, label: str
) -> None:
    _add(session_factory, "Checking", old)
    account_id = _id(session_factory, "Checking")

    edited = SetAccountIban(session_factory()).execute(account_id, new).unwrap()

    assert edited == Edited(old, new)
    assert _iban(session_factory, "Checking") == new
    assert _labels(session_factory)[1:] == [label]
    with session_factory() as session:
        (op,) = session.scalars(select(Operation).where(Operation.action == "update")).all()
        assert (op.entity_type, op.entity_id, op.field) == ("accounts", account_id, "iban")
        assert (op.state, op.after_state) == (old, new)

    _ok(session_factory, "undo")
    assert _iban(session_factory, "Checking") == old
    _ok(session_factory, "redo")
    assert _iban(session_factory, "Checking") == new


def test_the_cli_says_what_it_did(session_factory: sessionmaker) -> None:
    _add(session_factory, "Checking")

    assert _ok(session_factory, "account", "set-iban", "Checking", _SPACED) == f"Set the IBAN of Checking to {_SPACED}\n"
    assert _ok(session_factory, "account", "set-iban", "Checking", "--clear") == "Cleared the IBAN of Checking\n"


@pytest.mark.parametrize(
    ("held", "args", "message"),
    [
        (_SPACED, [_SPACED], "Checking already has that IBAN; nothing changed\n"),
        (None, ["--clear"], "Checking has no IBAN; nothing changed\n"),
    ],
)
def test_setting_the_current_value_writes_nothing(
    session_factory: sessionmaker, held: str | None, args: list[str], message: str
) -> None:
    _add(session_factory, "Checking", held)
    before = _snapshot(session_factory)

    assert _ok(session_factory, "account", "set-iban", "Checking", *args) == message
    assert _snapshot(session_factory) == before


@pytest.mark.parametrize("empty", ["", "   "])
@pytest.mark.parametrize("held", [None, _SPACED])
def test_an_empty_string_is_refused_and_clears_nothing(
    session_factory: sessionmaker, held: str | None, empty: str
) -> None:
    _add(session_factory, "Checking", held)

    assert _refused(session_factory, "account", "set-iban", "Checking", empty) == "Error: IBAN cannot be empty\n"
    res = SetAccountIban(session_factory()).execute(_id(session_factory, "Checking"), empty)
    assert isinstance(res.unwrap_err(), EmptyIBAN)


@pytest.mark.parametrize(
    ("typed", "message"),
    [
        (_SPACED, f"IBAN {_SPACED} already exists"),
        (_PACKED, f"IBAN {_PACKED} already exists as {_SPACED} on Savings"),
        (_PACKED.lower(), f"IBAN {_PACKED.lower()} already exists as {_SPACED} on Savings"),
    ],
    ids=["exact", "spaces", "case"],
)
def test_both_commands_refuse_another_accounts_iban(session_factory: sessionmaker, typed: str, message: str) -> None:
    _add(session_factory, "Savings", _SPACED)
    _add(session_factory, "Checking")

    assert _refused(session_factory, "account", "set-iban", "Checking", typed) == f"Error: {message}\n"
    assert _refused(session_factory, "account", "add", "Spare", "--iban", typed) == f"Error: {message}\n"
    res = SetAccountIban(session_factory()).execute(_id(session_factory, "Checking"), typed)
    assert isinstance(res.unwrap_err(), DuplicateIBAN)


def test_an_account_can_respell_its_own_iban(session_factory: sessionmaker) -> None:
    _add(session_factory, "Checking", _PACKED)

    _ok(session_factory, "account", "set-iban", "Checking", _SPACED)

    assert _iban(session_factory, "Checking") == _SPACED


def test_the_iban_of_an_undone_account_is_free(session_factory: sessionmaker) -> None:
    _add(session_factory, "Checking")
    _add(session_factory, "Savings", _SPACED)
    _ok(session_factory, "undo")

    _ok(session_factory, "account", "set-iban", "Checking", _PACKED)

    assert _iban(session_factory, "Checking") == _PACKED


@pytest.mark.parametrize("args", [[], [_SPACED, "--clear"], ["", "--clear"]], ids=["neither", "both", "empty+clear"])
def test_exactly_one_of_iban_and_clear_is_required(session_factory: sessionmaker, args: list[str]) -> None:
    _add(session_factory, "Checking", _OTHER)
    before = _snapshot(session_factory)

    assert _kohle(session_factory, "account", "set-iban", "Checking", *args).exit_code == 2
    assert _snapshot(session_factory) == before


def test_a_lookup_miss_and_a_stale_id_are_refused(session_factory: sessionmaker) -> None:
    assert _refused(session_factory, "account", "set-iban", "Checking", _SPACED) == (
        "Error: Account 'Checking' not found\n"
    )
    _add(session_factory, "Checking")
    account_id = _id(session_factory, "Checking")
    _ok(session_factory, "undo")

    res = SetAccountIban(session_factory()).execute(account_id, _SPACED)

    assert isinstance(res.unwrap_err(), AccountIdNotFound)


# --- Undo and redo keep IBANs unique ----------------------------------------


@pytest.mark.parametrize("command", ["set-iban", "add"])
def test_undo_is_refused_when_it_would_restore_a_clash(session_factory: sessionmaker, command: str) -> None:
    _add(session_factory, "Checking", _SPACED)
    _ok(session_factory, "account", "set-iban", "Checking", "--clear")
    if command == "add":
        _add(session_factory, "Spare", _PACKED)
        holder = "account add Spare"
    else:
        _add(session_factory, "Spare")
        _ok(session_factory, "account", "set-iban", "Spare", _PACKED)
        holder = f"account set-iban Spare: - → {_PACKED}"
    newest = len(_labels(session_factory))

    assert _refused(session_factory, "undo", "2") == (
        f"Error: Cannot undo group 2 (account set-iban Checking: {_SPACED} → -): "
        f"IBAN {_SPACED} already exists as {_PACKED} on Spare, "
        f"because of group {newest} ({holder}). Undo {newest} first.\n"
    )


def test_redo_is_refused_when_it_would_restore_a_clash(session_factory: sessionmaker) -> None:
    _add(session_factory, "Checking")
    _ok(session_factory, "account", "set-iban", "Checking", _SPACED)
    _ok(session_factory, "undo")
    _add(session_factory, "Spare", _PACKED)

    output = _refused(session_factory, "redo")

    assert output.startswith(f"Error: Cannot redo group 2 (account set-iban Checking: - → {_SPACED}): ")
    assert f"already exists as {_PACKED} on Spare" in output
    assert "(account add Spare)" in output
