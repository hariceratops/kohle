"""Reading the audit trail, and undoing and redoing its groups."""

from collections.abc import Collection, Mapping, Sequence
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
    LotError,
    NothingToRedo,
    NothingToUndo,
    OperationError,
    UndoBlocked,
)
from kohle.domain.models import Operation
from kohle.domain.row_ref import RowRef
from kohle.infrastructure.crud import column_of
from kohle.infrastructure.transaction_context import DbTransactionContext
from kohle.infrastructure.uow import UnitOfWork
from kohle.infrastructure.value_codec import decode_value
from kohle.services.operation_services import (
    group_links_service,
    group_service,
    later_touches_service,
    list_operation_groups_service,
    list_operations_service,
    writers_of_service,
)
from kohle.services.revert_services import (
    Referrer,
    live_referrers_service,
    referenced_rows_service,
    restore_row_service,
    set_columns_service,
    soft_delete_row_service,
    undone_targets_service,
    unique_conflicts_service,
)
from kohle.use_cases.accounts import revert_tree_break
from kohle.use_cases.lots import replay_ledger


@dataclass(frozen=True, slots=True)
class Change:
    entity_type: str
    entity_id: int
    action: str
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


def undo_target(links: Mapping[int, int | None], group_id: int | None) -> Result[int, OperationError]:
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


def redo_target(links: Mapping[int, int | None]) -> Result[int, OperationError]:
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


def _blockers(ctx: DbTransactionContext, group_ids: Collection[int]) -> Result[list[Blocker], OperationError]:
    """The groups as blockers, newest first."""
    blockers = []
    for group_id in sorted(group_ids, reverse=True):
        group_res = group_service(ctx, group_id)
        if group_res.is_err:
            return Result.err(group_res.unwrap_err())
        blockers.append(Blocker(group_id, group_res.unwrap().label))
    return Result.ok(blockers)


def _writer_blockers(
    ctx: DbTransactionContext, referrers: Sequence[Referrer], live: frozenset[int]
) -> Result[list[Blocker], OperationError]:
    """For each referrer, the newest live group that wrote it: the one that
    created the row, or last set the column that points. A row no live group
    wrote is named by table and id."""
    rows = {r.row for r in referrers}
    writers_res = writers_of_service(ctx, rows, {r.row: r.column for r in referrers if r.column})
    if writers_res.is_err:
        return Result.err(writers_res.unwrap_err())
    writers = writers_res.unwrap()
    groups: set[int] = set()
    unrecorded = []
    for row in sorted(rows):
        newest = [group_id for group_id in writers.get(row, []) if group_id in live]
        if newest:
            groups.add(max(newest))
        else:
            unrecorded.append(Blocker(None, None, row))
    blockers_res = _blockers(ctx, groups)
    if blockers_res.is_err:
        return Result.err(blockers_res.unwrap_err())
    return Result.ok([*blockers_res.unwrap(), *unrecorded])


def _lots_blocked(
    ctx: DbTransactionContext, base_id: int, label: str, redo: bool, live: frozenset[int], restored: Collection[RowRef]
) -> Result[None, OperationError]:
    """Refuse when the lots no longer replay. The ledger is read as the revert
    leaves it, so the replay is the one every report would run."""
    replayed = replay_ledger(ctx)
    if replayed.is_ok:
        return Result.ok(None)
    err = replayed.unwrap_err()
    if not isinstance(err, LotError):
        return Result.err(OperationError(str(err)))
    failing = RowRef("journal_entries", err.entry_id)
    # A redo that brings back the entry which fails has nobody else to blame.
    if failing in restored:
        return Result.err(UndoBlocked(base_id, label, redo, BlockReason.lots, (), str(err)))
    blockers_res = _writer_blockers(ctx, [Referrer(failing, None)], live)
    if blockers_res.is_err:
        return Result.err(blockers_res.unwrap_err())
    return Result.err(
        UndoBlocked(base_id, label, redo, BlockReason.lots, tuple(blockers_res.unwrap()), str(err))
    )


def _tree_blocked(
    ctx: DbTransactionContext,
    base_id: int,
    label: str,
    redo: bool,
    live: frozenset[int],
    restored: Collection[RowRef],
    repointed: Mapping[RowRef, Collection[str]],
) -> Result[None, OperationError]:
    """Refuse when what the revert brought back breaks a tree or IBAN rule."""
    broken_res = revert_tree_break(ctx, restored, repointed)
    if broken_res.is_err:
        return Result.err(OperationError(str(broken_res.unwrap_err())))
    broken = broken_res.unwrap()
    if broken is None:
        return Result.ok(None)
    # A row the revert itself wrote is not in the way: the revert is the problem.
    written = {*restored, *repointed}
    referrers = [Referrer(row, broken.column) for row in broken.rows if row not in written]
    blockers: list[Blocker] = []
    if referrers:
        blockers_res = _writer_blockers(ctx, referrers, live)
        if blockers_res.is_err:
            return Result.err(blockers_res.unwrap_err())
        blockers = blockers_res.unwrap()
    return Result.err(UndoBlocked(base_id, label, redo, BlockReason.tree, tuple(blockers), str(broken.error)))


def _revert_row(
    ctx: DbTransactionContext, row: RowRef, ops: Sequence[Operation]
) -> Result[list[RowRef], OperationError]:
    """Revert what one run of `ops`, newest first and all of one action, did to
    `row`. Returns the live rows whose unique keys stand in the way; when there
    are any, nothing is written."""
    action = ops[0].action
    # Newest first, so the earliest before-value of a column wins.
    values: dict[str, object] = {}
    if action == "update":
        for op in ops:
            assert op.field is not None
            values[op.field] = decode_value(column_of(row.table, op.field), op.state)
    # Checked before writing: after a failed flush the session can only be
    # rolled back, and no blocker could be looked up.
    if action in ("update", "delete"):
        conflicts_res = unique_conflicts_service(ctx, row.table, row.row_id, values)
        if conflicts_res.is_err or conflicts_res.unwrap():
            return conflicts_res

    if action == "update":
        written = set_columns_service(ctx, row.table, row.row_id, values)
    elif action == "delete":
        written = restore_row_service(ctx, row.table, row.row_id)
    else:
        written = soft_delete_row_service(ctx, row.table, row.row_id)
    if written.is_err:
        return Result.err(written.unwrap_err())
    return Result.ok([])


def _revert(ctx: DbTransactionContext, target_id: int) -> Result[Reverted, OperationError]:
    """Revert one group, recording the revert as this transaction's group."""
    links_res = group_links_service(ctx)
    if links_res.is_err:
        return Result.err(links_res.unwrap_err())
    links = links_res.unwrap()
    target_res = group_service(ctx, target_id)
    if target_res.is_err:
        return Result.err(target_res.unwrap_err())
    target = target_res.unwrap()
    # An update recorded before before-values were kept names no column, so
    # there is nothing to put back.
    if not target.undoable or any(op.action == "update" and op.field is None for op in target.operations):
        return Result.err(GroupNotUndoable(target.id, target.label))

    base_id = target_id
    while (undone := links[base_id]) is not None:
        base_id = undone
    base_res = group_service(ctx, base_id)
    if base_res.is_err:
        return Result.err(base_res.unwrap_err())
    # Every undoable group is labelled.
    label = str(base_res.unwrap().label)
    redo = trail_state(links).level[target_id] % 2 == 1

    rows = {RowRef(op.entity_type, op.entity_id) for op in target.operations}
    touched_res = later_touches_service(ctx, target_id, rows)
    if touched_res.is_err:
        return Result.err(touched_res.unwrap_err())
    blocker_ids = later_blockers(target_id, touched_res.unwrap().keys(), links)
    if blocker_ids:
        blockers_res = _blockers(ctx, blocker_ids)
        if blockers_res.is_err:
            return Result.err(blockers_res.unwrap_err())
        return Result.err(
            UndoBlocked(base_id, label, redo, BlockReason.later_change, tuple(blockers_res.unwrap()))
        )

    ctx.label = f"{'redo' if redo else 'undo'} {base_id}: {label}"
    ctx.undoes_group_id = target_id
    # Every step is tried, so that a refusal names all the rows in the way.
    conflicts: set[RowRef] = set()
    removed: dict[str, list[int]] = {}
    restored: list[RowRef] = []
    repointed: dict[RowRef, set[str]] = {}
    for (table, row_id, action), run in groupby(
        reversed(target.operations), key=lambda o: (o.entity_type, o.entity_id, o.action)
    ):
        ops = list(run)
        step_res = _revert_row(ctx, RowRef(table, row_id), ops)
        if step_res.is_err:
            return Result.err(step_res.unwrap_err())
        conflicts.update(step_res.unwrap())
        if action == "update":
            repointed.setdefault(RowRef(table, row_id), set()).update(str(op.field) for op in ops)
        elif action == "delete":
            restored.append(RowRef(table, row_id))
        else:
            removed.setdefault(table, []).append(row_id)
    if conflicts:
        writers_res = writers_of_service(ctx, conflicts)
        if writers_res.is_err:
            return Result.err(writers_res.unwrap_err())
        writers = writers_res.unwrap()
        blockers_res = _blockers(ctx, {group_id for ids in writers.values() for group_id in ids})
        if blockers_res.is_err:
            return Result.err(blockers_res.unwrap_err())
        unrecorded = [Blocker(None, None, row) for row in sorted(conflicts - writers.keys())]
        return Result.err(
            UndoBlocked(base_id, label, redo, BlockReason.same_key, (*blockers_res.unwrap(), *unrecorded))
        )

    live = trail_state(links).live
    # Only an undo removes what a group created. Reverting an undo retires rows
    # again, as the command did, and that leaves the rows that name them alone.
    if not redo:
        referrers: list[Referrer] = []
        for table, row_ids in removed.items():
            referrers_res = live_referrers_service(ctx, table, row_ids)
            if referrers_res.is_err:
                return Result.err(referrers_res.unwrap_err())
            referrers.extend(referrers_res.unwrap())
        if referrers:
            blockers_res = _writer_blockers(ctx, referrers, live)
            if blockers_res.is_err:
                return Result.err(blockers_res.unwrap_err())
            return Result.err(
                UndoBlocked(base_id, label, redo, BlockReason.referenced, tuple(blockers_res.unwrap()))
            )

    # A row brought back, or pointed elsewhere, must not use a row whose
    # creation has been undone: a retired row is still fine to name.
    columns = {row: names for row, names in repointed.items() if row not in restored}
    targets_res = referenced_rows_service(ctx, [*restored, *columns], columns)
    if targets_res.is_err:
        return Result.err(targets_res.unwrap_err())
    undone_res = undone_targets_service(ctx, targets_res.unwrap())
    if undone_res.is_err:
        return Result.err(undone_res.unwrap_err())
    if undone_res.unwrap():
        blockers_res = _blockers(ctx, set(undone_res.unwrap().values()))
        if blockers_res.is_err:
            return Result.err(blockers_res.unwrap_err())
        return Result.err(
            UndoBlocked(base_id, label, redo, BlockReason.uses_undone, tuple(blockers_res.unwrap()))
        )

    tree_res = _tree_blocked(ctx, base_id, label, redo, live, restored, repointed)
    if tree_res.is_err:
        return Result.err(tree_res.unwrap_err())

    if removed.get("journal_entries") or any(row.table == "journal_entries" for row in restored):
        lots_res = _lots_blocked(ctx, base_id, label, redo, live, restored)
        if lots_res.is_err:
            return Result.err(lots_res.unwrap_err())

    # A group that changed a column and changed it back leaves the revert with
    # nothing to write. The revert is recorded all the same: its link is what
    # makes the target undone, and a bare undo must not stall on it.
    group = ctx.ensure_group()
    return Result.ok(Reverted(group.id, target_id, base_id, label, redo))


class Undo(UnitOfWork[Reverted, OperationError]):
    def execute(self, group_id: int | None = None) -> Result[Reverted, OperationError]:
        """Revert `group_id`, or the newest write still in effect. A refused
        target is reported, never skipped for an older one."""

        def use_case(ctx: DbTransactionContext) -> Result[Reverted, OperationError]:
            links_res = group_links_service(ctx)
            if links_res.is_err:
                return Result.err(links_res.unwrap_err())
            target_res = undo_target(links_res.unwrap(), group_id)
            if target_res.is_err:
                return Result.err(target_res.unwrap_err())
            return _revert(ctx, target_res.unwrap())

        return self._run(use_case)


class Redo(UnitOfWork[Reverted, OperationError]):
    def execute(self) -> Result[Reverted, OperationError]:
        """Revert the newest undo still in effect."""

        def use_case(ctx: DbTransactionContext) -> Result[Reverted, OperationError]:
            links_res = group_links_service(ctx)
            if links_res.is_err:
                return Result.err(links_res.unwrap_err())
            target_res = redo_target(links_res.unwrap())
            if target_res.is_err:
                return Result.err(target_res.unwrap_err())
            return _revert(ctx, target_res.unwrap())

        return self._run(use_case)
