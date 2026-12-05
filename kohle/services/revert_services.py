"""Writes that revert rows named by table and id, whatever their model, and the
reads that say whether a revert may make them.

A revert works on soft-deleted rows too, so rows are loaded by primary key with
the live-row filter off."""

from collections.abc import Collection, Mapping
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from kohle.core.result import Result
from kohle.db.connection import base
from kohle.domain.domain_errors import OperationError
from kohle.domain.models import Operation, OperationGroup, SoftDeletable
from kohle.domain.row_ref import RowRef
from kohle.infrastructure.crud import (
    crud_delete,
    crud_restore,
    crud_retrieve,
    crud_update,
    owned_rows,
    soft_delete_stamp,
)
from kohle.infrastructure.transaction_context import DbTransactionContext


@dataclass(frozen=True, slots=True)
class Referrer:
    """A live row that holds a foreign key to a row a revert would remove. A row
    owned by another (a line, by its entry) is named by its owner, with no
    column: it was written with its owner."""

    row: RowRef
    column: str | None


def model_for_table(table: str) -> type[SoftDeletable]:
    return next(m.class_ for m in base.registry.mappers if m.local_table.name == table)


def _row(session: Session, table: str, row_id: int) -> SoftDeletable:
    return session.get_one(model_for_table(table), row_id, execution_options={"include_deleted": True})


@crud_delete
def soft_delete_row_service(
    ctx: DbTransactionContext, table: str, row_id: int
) -> Result[SoftDeletable, OperationError]:
    def op(session: Session) -> SoftDeletable:
        row = _row(session, table, row_id)
        stamp = soft_delete_stamp()
        for each in [row, *owned_rows(row)]:
            each.deleted_at = stamp
        return row

    return ctx.run(op).map_err(lambda err: OperationError(str(err)))


@crud_restore
def restore_row_service(ctx: DbTransactionContext, table: str, row_id: int) -> Result[SoftDeletable, OperationError]:
    def op(session: Session) -> SoftDeletable:
        row = _row(session, table, row_id)
        for each in [row, *owned_rows(row)]:
            each.deleted_at = None
        return row

    return ctx.run(op).map_err(lambda err: OperationError(str(err)))


@crud_update
def set_columns_service(
    ctx: DbTransactionContext, table: str, row_id: int, values: Mapping[str, object]
) -> Result[SoftDeletable, OperationError]:
    # One flush of every column: a CHECK may span several, so setting them one
    # at a time could pass through a state it refuses.
    def op(session: Session) -> SoftDeletable:
        row = _row(session, table, row_id)
        for column, value in values.items():
            setattr(row, column, value)
        return row

    return ctx.run(op).map_err(lambda err: OperationError(str(err)))


@crud_retrieve
def unique_conflicts_service(
    ctx: DbTransactionContext, table: str, row_id: int, values: Mapping[str, object]
) -> Result[list[RowRef], OperationError]:
    """The other live rows holding a unique key that the row would hold, live and
    with `values` set."""

    def op(session: Session) -> list[RowRef]:
        # Any: every table here has an `id`, which SoftDeletable does not declare.
        model: Any = model_for_table(table)
        row = _row(session, table, row_id)
        found: set[RowRef] = set()
        for index in base.metadata.tables[table].indexes:
            if not index.unique:
                continue
            key = {c.name: values.get(c.name, getattr(row, c.name)) for c in index.columns}
            # SQL holds NULLs distinct, so a key with one clashes with nothing.
            if None in key.values():
                continue
            query = select(model.id).where(
                model.id != row_id, *(getattr(model, name) == value for name, value in key.items())
            )
            found.update(RowRef(table, other) for other in session.scalars(query))
        return sorted(found)

    return ctx.run(op).map_err(lambda err: OperationError(str(err)))


def _owner_of(table: str) -> tuple[str, str] | None:
    """The table that owns the rows of `table` through a delete-orphan cascade,
    and the column of `table` that names the owner."""
    for mapper in base.registry.mappers:
        for relationship in mapper.relationships:
            if relationship.cascade.delete_orphan and relationship.mapper.local_table.name == table:
                ((_, child_column),) = relationship.synchronize_pairs
                return mapper.local_table.name, child_column.name
    return None


@crud_retrieve
def live_referrers_service(
    ctx: DbTransactionContext, table: str, row_ids: Collection[int]
) -> Result[list[Referrer], OperationError]:
    """The live rows, of any table, that hold a foreign key to one of `row_ids`."""

    def op(session: Session) -> list[Referrer]:
        found: set[Referrer] = set()
        for source in base.metadata.tables.values():
            for foreign_key in source.foreign_keys:
                if foreign_key.column.table.name != table:
                    continue
                # Any: every table here has an `id`, which SoftDeletable does not declare.
                model: Any = model_for_table(source.name)
                column = foreign_key.parent.name
                owner = _owner_of(source.name)
                keep = getattr(model, owner[1]) if owner else model.id
                query = select(keep).where(getattr(model, column).in_(row_ids))
                for value in session.scalars(query):
                    if owner:
                        found.add(Referrer(RowRef(owner[0], value), None))
                    else:
                        found.add(Referrer(RowRef(source.name, value), column))
        return sorted(found, key=lambda r: (r.row, r.column or ""))

    return ctx.run(op).map_err(lambda err: OperationError(str(err)))


@crud_retrieve
def referenced_rows_service(
    ctx: DbTransactionContext, rows: Collection[RowRef], columns: Mapping[RowRef, Collection[str]] | None = None
) -> Result[list[RowRef], OperationError]:
    """The rows that `rows` and the rows they own point at. Where `columns` names
    columns for a row, only those of it are followed."""

    def op(session: Session) -> list[RowRef]:
        found: set[RowRef] = set()
        for ref in rows:
            row = _row(session, ref.table, ref.row_id)
            named = (columns or {}).get(ref)
            for each, restricted in [(row, named), *((owned, None) for owned in owned_rows(row))]:
                for foreign_key in each.__table__.foreign_keys:
                    name = foreign_key.parent.name
                    value = getattr(each, name)
                    if value is not None and (restricted is None or name in restricted):
                        found.add(RowRef(foreign_key.column.table.name, value))
        return sorted(found)

    return ctx.run(op).map_err(lambda err: OperationError(str(err)))


@crud_retrieve
def undone_targets_service(
    ctx: DbTransactionContext, refs: Collection[RowRef]
) -> Result[dict[RowRef, int], OperationError]:
    """Which of `refs` are not live because a group undid their creation, each
    with that undo group. A row retired by a command, or recorded by no group,
    is left out: it stays a valid thing to point at."""

    def level(session: Session, group_id: int) -> int:
        links = 0
        while (undone := session.get_one(OperationGroup, group_id).undoes_group_id) is not None:
            group_id = undone
            links += 1
        return links

    def op(session: Session) -> dict[RowRef, int]:
        found: dict[RowRef, int] = {}
        for ref in refs:
            if _row(session, ref.table, ref.row_id).deleted_at is None:
                continue
            newest = session.scalars(
                select(Operation.group_id)
                .where(
                    Operation.entity_type == ref.table, Operation.entity_id == ref.row_id, Operation.action == "delete"
                )
                .order_by(Operation.id.desc())
                .limit(1)
            ).first()
            # A delete in an undo, of odd level, reverts a creation; one in a
            # write or a redo, of even level, is a retirement.
            if newest is not None and level(session, newest) % 2 == 1:
                found[ref] = newest
        return found

    return ctx.run(op).map_err(lambda err: OperationError(str(err)))
