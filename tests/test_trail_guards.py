"""Write guard — every runtime write is recorded with its before-values, and no service writes through bulk or raw SQL.

Issue 138, 145. Design `dev/design/undo-delete-edit.md` §3.3, §13.2, §13.3, §17.4.
The recording check itself is the autouse `write_guard` fixture in
`conftest.py`; the tests here show that it fails what it is there to fail.
"""

import ast
from datetime import date
from pathlib import Path

import pytest
from sqlalchemy.orm import Session

from kohle.core.result import Result
from kohle.domain.models import Operation, StateEntry
from kohle.infrastructure.infra_errors import InfrastructureError, LedgerBusy
from kohle.infrastructure.transaction_context import DbTransactionContext
from kohle.infrastructure.uow import DbTransaction

SERVICES = Path(__file__).parent.parent / "kohle" / "services"


def _commit(session: Session, write) -> None:
    def use_case(ctx: DbTransactionContext) -> Result[None, InfrastructureError | LedgerBusy]:
        ctx.label = "test"
        return ctx.run(lambda s: write(ctx, s))

    DbTransaction[None, InfrastructureError | LedgerBusy](session).execute(use_case).unwrap()


def _stored_state(session: Session) -> int:
    entry = StateEntry(effective_from=date(2026, 1, 1), state="BY")
    session.add(entry)
    session.commit()
    return entry.id


def _record(ctx: DbTransactionContext, entry_id: int, **values: str) -> None:
    ctx.record_transaction_step(Operation(entity_type="state_entries", entity_id=entry_id, **values))


def test_the_write_guard_fails_an_unrecorded_create(session: Session, write_guard: list[str]) -> None:
    _commit(session, lambda ctx, s: s.add(StateEntry(effective_from=date(2026, 1, 1), state="BY")))

    (violation,) = write_guard
    assert "no create recorded" in violation
    write_guard.clear()


def test_the_write_guard_fails_an_update_recorded_without_its_before_value(
    session: Session, write_guard: list[str]
) -> None:
    entry_id = _stored_state(session)

    def write(ctx: DbTransactionContext, s: Session) -> None:
        s.get_one(StateEntry, entry_id).state = "NW"
        _record(ctx, entry_id, action="update")

    _commit(session, write)

    (violation,) = write_guard
    assert "no update recorded" in violation
    write_guard.clear()


def test_the_write_guard_fails_a_wrong_before_value(session: Session, write_guard: list[str]) -> None:
    entry_id = _stored_state(session)

    def write(ctx: DbTransactionContext, s: Session) -> None:
        s.get_one(StateEntry, entry_id).state = "NW"
        _record(ctx, entry_id, action="update", field="state", state="NI", after_state="NW")

    _commit(session, write)

    (violation,) = write_guard
    assert "wrong values recorded" in violation
    write_guard.clear()


def test_the_write_guard_fails_a_physical_delete(session: Session, write_guard: list[str]) -> None:
    entry_id = _stored_state(session)

    _commit(session, lambda ctx, s: s.delete(s.get_one(StateEntry, entry_id)))

    (violation,) = write_guard
    assert "physical delete" in violation
    write_guard.clear()


def test_the_write_guard_fails_an_unlabelled_group(session: Session, write_guard: list[str]) -> None:
    def use_case(ctx: DbTransactionContext) -> Result[None, Exception]:
        _record(ctx, 1, action="create")
        return Result.ok(None)

    DbTransaction[None, Exception](session).execute(use_case).unwrap()

    (violation,) = write_guard
    assert "no label" in violation
    write_guard.clear()


# Bulk and Core DML bypass the flush events, so neither the change capture nor
# the write guard sees them.
_DML = {"insert", "update", "delete"}


def _call_chain(node: ast.expr) -> list[ast.expr]:
    """`a.b(x).c(y)` as its links, outermost first, ending at the name `a`."""
    links = [node]
    while isinstance(node, (ast.Call, ast.Attribute)):
        node = node.func if isinstance(node, ast.Call) else node.value
        links.append(node)
    return links


def _is_read(statement: ast.expr) -> bool:
    root = _call_chain(statement)[-1]
    if isinstance(root, ast.Name) and root.id == "select":
        return True
    return ast.unparse(statement) == "text('PRAGMA database_list')"


def _unrecordable_dml(source: str) -> list[str]:
    found: list[str] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.ImportFrom) and (node.module or "").split(".")[0] == "sqlalchemy":
            found += [f"imports {alias.name}" for alias in node.names if alias.name in _DML]
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)):
            continue
        method, receiver = node.func.attr, node.func.value
        on_session = isinstance(receiver, ast.Name) and receiver.id == "session"
        if method in {"update", "delete"} and any(
            isinstance(link, ast.Attribute) and link.attr == "query" for link in _call_chain(receiver)
        ):
            found.append(f"bulk .{method}() on a query")
        if method == "delete" and on_session:
            found.append("session.delete()")
        if method == "execute" and on_session and not (node.args and _is_read(node.args[0])):
            found.append(f"session.execute of {ast.unparse(node)}")
    return found


@pytest.mark.parametrize("path", sorted(SERVICES.glob("*.py")), ids=lambda path: path.name)
def test_services_write_only_through_the_orm(path: Path) -> None:
    assert _unrecordable_dml(path.read_text(encoding="utf-8")) == []


@pytest.mark.parametrize(
    "source",
    [
        "from sqlalchemy import update",
        "from sqlalchemy.dialects.sqlite import insert",
        "session.query(Price).filter(Price.id == 1).update({'price': 1})",
        "session.query(Price).delete()",
        "session.delete(row)",
        "session.execute(statement)",
        "session.execute(text('DELETE FROM prices'))",
    ],
)
def test_the_scan_finds_each_form(source: str) -> None:
    assert _unrecordable_dml(source)


def test_the_scan_allows_reads_and_dict_updates() -> None:
    source = (
        "session.execute(select(Price.id).where(Price.id == 1))\n"
        "session.execute(text('PRAGMA database_list'))\n"
        "totals.update({'a': Decimal(1)})\n"
    )

    assert _unrecordable_dml(source) == []


@pytest.mark.xfail(reason="scaffold: issue 145", strict=True)
def test_the_write_guard_runs_on_every_write_command_placeholder() -> None:
    # TODO(issue 145): assert the write guard ran on every command in test_reader.py's _WRITE_ARGV.
    raise NotImplementedError
