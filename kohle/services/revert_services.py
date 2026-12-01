"""Writes that revert rows named by table and id, whatever their model, and the
reads that say whether a revert may make them.

A revert works on soft-deleted rows too, so rows are loaded by primary key with
the live-row filter off."""

from collections.abc import Mapping
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from kohle.core.result import Result
from kohle.db.connection import base
from kohle.domain.domain_errors import OperationError
from kohle.domain.models import SoftDeletable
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
