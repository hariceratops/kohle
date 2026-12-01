from collections.abc import Collection, Mapping

from sqlalchemy.orm import Session, selectinload

from kohle.core.result import Result
from kohle.domain.domain_errors import GroupNotFound, OperationError
from kohle.domain.models import Operation, OperationGroup
from kohle.domain.row_ref import RowRef
from kohle.infrastructure.crud import crud_retrieve
from kohle.infrastructure.uow import DbTransactionContext


@crud_retrieve
def list_operations_service(ctx: DbTransactionContext) -> Result[list[Operation], OperationError]:
    def op(session: Session) -> list[Operation]:
        # group_id DESC, id ASC: most recent transaction first, with the
        # steps inside one transaction in the order they happened. Groups
        # commit in id order and id is autoincrement, so group_id is a
        # reliable recency key without joining operation_groups.
        return session.query(Operation).order_by(Operation.group_id.desc(), Operation.id.asc()).all()
    return (
        ctx.run(op)
        .map_err(lambda err: OperationError(str(err)))
    )


@crud_retrieve
def list_operation_groups_service(ctx: DbTransactionContext) -> Result[list[OperationGroup], OperationError]:
    def op(session: Session) -> list[OperationGroup]:
        return session.query(OperationGroup).order_by(OperationGroup.id.desc()).all()
    return (
        ctx.run(op)
        .map_err(lambda err: OperationError(str(err)))
    )



@crud_retrieve
def group_links_service(ctx: DbTransactionContext) -> Result[dict[int, int | None], OperationError]:
    """Every group id mapped to the group it reverted, if any."""

    def op(session: Session) -> dict[int, int | None]:
        rows = session.query(OperationGroup.id, OperationGroup.undoes_group_id).all()
        return {group_id: undoes for group_id, undoes in rows}

    return ctx.run(op).map_err(lambda err: OperationError(str(err)))


@crud_retrieve
def group_service(ctx: DbTransactionContext, group_id: int) -> Result[OperationGroup, OperationError]:
    """One group with its operations in the order they happened."""

    def op(session: Session) -> OperationGroup | None:
        return session.get(OperationGroup, group_id, options=[selectinload(OperationGroup.operations)])

    return (
        ctx.run(op)
        .map_err(lambda err: OperationError(str(err)))
        .and_then(lambda group: Result.ok(group) if group is not None else Result.err(GroupNotFound(group_id)))
    )


@crud_retrieve
def later_touches_service(
    ctx: DbTransactionContext, after_group_id: int, rows: Collection[RowRef]
) -> Result[dict[int, set[RowRef]], OperationError]:
    """Which of `rows` each group after `after_group_id` wrote."""

    def op(session: Session) -> dict[int, set[RowRef]]:
        later = (
            session.query(Operation.group_id, Operation.entity_type, Operation.entity_id)
            .filter(Operation.group_id > after_group_id)
            .all()
        )
        touched: dict[int, set[RowRef]] = {}
        for group_id, table, row_id in later:
            row = RowRef(table, row_id)
            if row in rows:
                touched.setdefault(group_id, set()).add(row)
        return touched

    return ctx.run(op).map_err(lambda err: OperationError(str(err)))


@crud_retrieve
def writers_of_service(
    ctx: DbTransactionContext, rows: Collection[RowRef], fields: Mapping[RowRef, str] | None = None
) -> Result[dict[RowRef, list[int]], OperationError]:
    """The groups that wrote each of `rows`, oldest first: those that created it
    and, for a row with an entry in `fields`, those that updated that column. A
    row no group recorded is absent."""

    def op(session: Session) -> dict[RowRef, list[int]]:
        writes = (
            session.query(
                Operation.group_id, Operation.entity_type, Operation.entity_id, Operation.action, Operation.field
            )
            .filter(Operation.action.in_(("create", "update")))
            .order_by(Operation.id)
            .all()
        )
        writers: dict[RowRef, list[int]] = {}
        for group_id, table, row_id, action, field in writes:
            row = RowRef(table, row_id)
            wanted = row in rows and (action == "create" or (fields and fields.get(row) == field))
            if wanted and group_id not in writers.get(row, []):
                writers.setdefault(row, []).append(group_id)
        return writers

    return ctx.run(op).map_err(lambda err: OperationError(str(err)))
