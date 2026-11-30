"""Reading the audit trail, and undoing and redoing its groups."""

from collections.abc import Collection, Mapping
from dataclasses import dataclass
from datetime import datetime
from itertools import groupby

from kohle.core.result import Result
from kohle.domain.domain_errors import (
    Blocker,
    BlockReason,
    GroupAlreadyUndone,
    GroupNotFound,
    GroupNotUndoable,
    NothingToRedo,
    NothingToUndo,
    NotUndoableYet,
    OperationError,
    UndoBlocked,
    UndoError,
)
from kohle.domain.models import Operation
from kohle.infrastructure.crud import column_of
from kohle.infrastructure.model_serde import decode_value
from kohle.infrastructure.transaction_context import DbTransactionContext
from kohle.infrastructure.uow import UnitOfWork
from kohle.services.operation_services import (
    group_links_service,
    group_service,
    later_touches_service,
    list_operation_groups_service,
    list_operations_service,
)
from kohle.services.revert_services import RowRef, set_columns_service

# The tables whose creations and deletions can be reverted. Temporary: it grows
# with each slice that adds the read filter and checks a table needs, and goes
# once all are covered. Updates need neither, so they are always revertible.
_REVERTIBLE_TABLES: frozenset[str] = frozenset()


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


@dataclass(frozen=True, slots=True)
class Reverted:
    group_id: int  # the group this undo or redo was recorded as
    reverted_group_id: int  # what it reverted (its undoes_group_id)
    base_group_id: int  # the write whose effect is now gone or back
    label: str  # the base group's label
    redo: bool  # True when the base's effect is back


@dataclass(frozen=True, slots=True)
class TrailState:
    live: frozenset[int]
    undone_by: Mapping[int, int]  # group -> the live group that reverted it
    level: Mapping[int, int]  # 0: a write; odd: an undo; even > 0: a redo


def trail_state(links: Mapping[int, int | None]) -> TrailState:
    """Derive which groups are in effect. `links` maps every group id to its
    `undoes_group_id`. A group is live iff no live group undoes it."""
    undone_by: dict[int, int] = {}
    # Newest first: an undoer always has a higher id than its target, so whether
    # a group is live is settled before its own target is reached.
    for group_id in sorted(links, reverse=True):
        target = links[group_id]
        if target is not None and group_id not in undone_by:
            undone_by[target] = group_id
    level: dict[int, int] = {}
    for group_id in sorted(links):
        target = links[group_id]
        level[group_id] = 0 if target is None else level[target] + 1
    return TrailState(frozenset(links.keys() - undone_by.keys()), undone_by, level)


def undo_target(links: Mapping[int, int | None], group_id: int | None) -> Result[int, UndoError]:
    """The named group, or for a bare undo the newest write still in effect."""
    state = trail_state(links)
    if group_id is None:
        writes = [g for g in state.live if state.level[g] == 0]
        return Result.ok(max(writes)) if writes else Result.err(NothingToUndo())
    if group_id not in links:
        return Result.err(GroupNotFound(group_id))
    if group_id not in state.live:
        return Result.err(GroupAlreadyUndone(group_id, state.undone_by[group_id]))
    return Result.ok(group_id)


def redo_target(links: Mapping[int, int | None]) -> Result[int, UndoError]:
    """The newest undo still in effect."""
    state = trail_state(links)
    undos = [g for g in state.live if state.level[g] % 2 == 1]
    return Result.ok(max(undos)) if undos else Result.err(NothingToRedo())


def later_blockers(
    target: int, touching: Collection[int], links: Mapping[int, int | None]
) -> list[int]:
    """The groups, newest first, that stop `target` from being reverted.
    `touching` are the groups that wrote a row `target` wrote. An undo of a
    group newer than `target` does not count: the two have cancelled out, and
    counting it would leave `target` blocked for good."""
    live = trail_state(links).live
    blockers = []
    for group_id in touching:
        undoes = links[group_id]
        if group_id > target and group_id in live and (undoes is None or undoes <= target):
            blockers.append(group_id)
    return sorted(blockers, reverse=True)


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
            undoers = trail_state({g.id: g.undoes_group_id for g in groups}).undone_by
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


def _revert(ctx: DbTransactionContext, target_id: int) -> Result[Reverted, UndoError]:
    """Revert one group, recording the revert as this transaction's group."""
    links_res = group_links_service(ctx)
    if links_res.is_err:
        return Result.err(links_res.unwrap_err())
    links = links_res.unwrap()
    target_res = group_service(ctx, target_id)
    if target_res.is_err:
        return Result.err(target_res.unwrap_err())
    target = target_res.unwrap()
    if not target.undoable:
        return Result.err(GroupNotUndoable(target.id, target.label))
    for op in target.operations:
        if op.action != "update" and op.entity_type not in _REVERTIBLE_TABLES:
            return Result.err(NotUndoableYet(target.id, op.entity_type))

    base_id = target_id
    while (undone := links[base_id]) is not None:
        base_id = undone
    base_res = group_service(ctx, base_id)
    if base_res.is_err:
        return Result.err(base_res.unwrap_err())
    # Every undoable group is labelled.
    label = str(base_res.unwrap().label)
    # Reverting an undo puts the write's effect back.
    redo = trail_state(links).level[target_id] % 2 == 1

    rows = {RowRef(op.entity_type, op.entity_id) for op in target.operations}
    touched_res = later_touches_service(ctx, target_id, rows)
    if touched_res.is_err:
        return Result.err(touched_res.unwrap_err())
    blocker_ids = later_blockers(target_id, touched_res.unwrap().keys(), links)
    if blocker_ids:
        blockers = []
        for blocker_id in blocker_ids:
            blocker_res = group_service(ctx, blocker_id)
            if blocker_res.is_err:
                return Result.err(blocker_res.unwrap_err())
            blockers.append(Blocker(blocker_id, blocker_res.unwrap().label))
        return Result.err(UndoBlocked(base_id, label, redo, BlockReason.later_change, tuple(blockers)))

    ctx.label = f"{'redo' if redo else 'undo'} {base_id}: {label}"
    ctx.undoes_group_id = target_id
    for (table, row_id), ops in groupby(reversed(target.operations), key=lambda o: (o.entity_type, o.entity_id)):
        values: dict[str, object] = {}
        # Newest first, so the earliest before-value of a column wins.
        for op in ops:
            assert op.field is not None
            values[op.field] = decode_value(column_of(table, op.field), op.state)
        set_res = set_columns_service(ctx, table, row_id, values)
        if set_res.is_err:
            return Result.err(set_res.unwrap_err())

    assert ctx.transaction_group is not None
    return Result.ok(Reverted(ctx.transaction_group.id, target_id, base_id, label, redo))


class Undo(UnitOfWork[Reverted, UndoError]):
    def execute(self, group_id: int | None = None) -> Result[Reverted, UndoError]:
        """Revert `group_id`, or the newest write still in effect. A refused
        target is reported, never skipped for an older one."""

        def use_case(ctx: DbTransactionContext) -> Result[Reverted, UndoError]:
            links_res = group_links_service(ctx)
            if links_res.is_err:
                return Result.err(links_res.unwrap_err())
            target_res = undo_target(links_res.unwrap(), group_id)
            if target_res.is_err:
                return Result.err(target_res.unwrap_err())
            return _revert(ctx, target_res.unwrap())

        return self._run(use_case)


class Redo(UnitOfWork[Reverted, UndoError]):
    def execute(self) -> Result[Reverted, UndoError]:
        """Revert the newest undo still in effect."""

        def use_case(ctx: DbTransactionContext) -> Result[Reverted, UndoError]:
            links_res = group_links_service(ctx)
            if links_res.is_err:
                return Result.err(links_res.unwrap_err())
            target_res = redo_target(links_res.unwrap())
            if target_res.is_err:
                return Result.err(target_res.unwrap_err())
            return _revert(ctx, target_res.unwrap())

        return self._run(use_case)
