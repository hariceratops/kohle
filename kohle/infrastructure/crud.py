from datetime import UTC, datetime

from sqlalchemy import Column, inspect

from kohle.core.result import Result
from kohle.db.connection import base
from kohle.domain.models import Operation
from kohle.infrastructure.transaction_context import DbTransactionContext
from kohle.infrastructure.value_codec import encode_value


def column_of(table: str, field: str) -> Column:
    return base.metadata.tables[table].c[field]


def soft_delete_stamp() -> datetime:
    # Naive UTC, matching what Archivable.created_at defaults to: an aware
    # datetime in a naive column would compare and sort against every existing
    # timestamp inconsistently.
    return datetime.now(UTC).replace(tzinfo=None)


def owned_rows(entity) -> list:
    """The rows that are written and reverted with `entity`: those reached
    through a delete-orphan cascade."""
    return [
        row
        for relationship in inspect(entity).mapper.relationships
        if relationship.cascade.delete_orphan
        for row in getattr(entity, relationship.key)
    ]


def _operations(ctx: DbTransactionContext, entity, action: str) -> list[Operation]:
    changes = ctx.take_changes(entity)
    if action == "update":
        return [
            Operation(
                entity_type=entity.__tablename__,
                entity_id=entity.id,
                action=action,
                field=column,
                state=encode_value(before),
                after_state=encode_value(after),
            )
            for column, (before, after) in changes.items()
        ]
    # A create, delete or restore carries no values, since the row stays in its
    # table; what was captured is dropped so that no later update reports it.
    for row in owned_rows(entity):
        ctx.take_changes(row)
    return [Operation(entity_type=entity.__tablename__, entity_id=entity.id, action=action)]


def _record_write(action: str):
    # A factory rather than one decorator per verb: they differ by this one
    # string, and hand-copied audit blocks drift apart.
    def decorator(fn):
        def wrapper(ctx: DbTransactionContext, *args, **kwargs):
            result = fn(ctx, *args, **kwargs)
            if result.is_ok:
                entity = result.unwrap()
                for operation in _operations(ctx, entity, action):
                    ctx.record_transaction_step(operation)
                return Result.ok(entity)
            return Result.err(result.unwrap_err())
        return wrapper
    return decorator


crud_create = _record_write("create")

# A soft delete is recorded as a delete rather than as an update to deleted_at:
# `kohle-cli history` exists to say what happened, and "retired" is what happened.
crud_delete = _record_write("delete")

crud_update = _record_write("update")

# The inverse of a soft delete, which only undo and redo perform.
crud_restore = _record_write("restore")


def crud_retrieve(fn):
    def wrapper(ctx: DbTransactionContext, *args, **kwargs):
        return fn(ctx, *args, **kwargs)
    return wrapper
