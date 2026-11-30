"""Writes that revert rows named by table and id, whatever their model."""

from collections.abc import Mapping
from dataclasses import dataclass

from sqlalchemy.orm import Session

from kohle.core.result import Result
from kohle.db.connection import base
from kohle.domain.domain_errors import OperationError
from kohle.infrastructure.crud import crud_update
from kohle.infrastructure.transaction_context import DbTransactionContext


@dataclass(frozen=True, slots=True)
class RowRef:
    table: str
    row_id: int


def model_for_table(table: str) -> type:
    return next(m.class_ for m in base.registry.mappers if m.local_table.name == table)


@crud_update
def set_columns_service(
    ctx: DbTransactionContext, table: str, row_id: int, values: Mapping[str, object]
) -> Result[object, OperationError]:
    # One flush of every column: a CHECK may span several, so setting them one
    # at a time could pass through a state it refuses.
    def op(session: Session) -> object:
        row: object = session.get_one(model_for_table(table), row_id)
        for column, value in values.items():
            setattr(row, column, value)
        return row

    return ctx.run(op).map_err(lambda err: OperationError(str(err)))
