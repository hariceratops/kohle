"""Reading the audit trail."""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime

from kohle.core.result import Result
from kohle.domain.domain_errors import OperationError
from kohle.domain.models import Operation
from kohle.infrastructure.crud import column_of
from kohle.infrastructure.model_serde import decode_value
from kohle.infrastructure.transaction_context import DbTransactionContext
from kohle.infrastructure.uow import UnitOfWork
from kohle.services.operation_services import (
    list_operation_groups_service,
    list_operations_service,
)


@dataclass(frozen=True, slots=True)
class Change:
    entity_type: str
    entity_id: int
    action: str  # create | update | delete | restore
    # Set only for an update that kept its values: the changed column, and
    # what it held before and after, decoded to the column's type.
    field: str | None
    before: object | None
    after: object | None


@dataclass(frozen=True, slots=True)
class GroupView:
    group_id: int
    created_at: datetime  # naive UTC, as stored
    label: str | None
    undoable: bool
    undoes_group_id: int | None
    undone_by: int | None  # the live group that reverted it
    changes: list[Change]


def undone_by(links: Mapping[int, int | None]) -> dict[int, int]:
    """Map each undone group to the live group that reverted it. `links` maps
    every group id to its `undoes_group_id`. A group is live iff no live group
    undoes it, so a group absent from the result is live."""
    undoers: dict[int, int] = {}
    # Newest first: an undoer always has a higher id than its target, so whether
    # a group is live is settled before its own target is reached.
    for group_id in sorted(links, reverse=True):
        target = links[group_id]
        if target is not None and group_id not in undoers:
            undoers[target] = group_id
    return undoers


def _change(op: Operation) -> Change:
    # An update recorded before values were kept names no field.
    if op.field is None:
        return Change(op.entity_type, op.entity_id, op.action, None, None, None)
    column = column_of(op.entity_type, op.field)
    return Change(
        op.entity_type,
        op.entity_id,
        op.action,
        op.field,
        decode_value(column, op.state),
        decode_value(column, op.after_state),
    )


class ListOperations(UnitOfWork[list[GroupView], OperationError]):
    def execute(self) -> Result[list[GroupView], OperationError]:
        """Every group, newest first, each with its changes in the order they
        happened."""

        def use_case(ctx: DbTransactionContext) -> Result[list[GroupView], OperationError]:
            groups_res = list_operation_groups_service(ctx)
            if groups_res.is_err:
                return Result.err(groups_res.unwrap_err())
            operations_res = list_operations_service(ctx)
            if operations_res.is_err:
                return Result.err(operations_res.unwrap_err())

            changes: dict[int, list[Change]] = {}
            for op in operations_res.unwrap():
                changes.setdefault(op.group_id, []).append(_change(op))
            groups = groups_res.unwrap()
            undoers = undone_by({g.id: g.undoes_group_id for g in groups})
            return Result.ok(
                [
                    GroupView(
                        group_id=g.id,
                        created_at=g.created_at,
                        label=g.label,
                        undoable=g.undoable,
                        undoes_group_id=g.undoes_group_id,
                        undone_by=undoers.get(g.id),
                        changes=changes.get(g.id, []),
                    )
                    for g in groups
                ]
            )

        return self._run(use_case)
