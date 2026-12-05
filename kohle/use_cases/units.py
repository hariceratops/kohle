from kohle.core.result import Result
from kohle.domain.domain_errors import EmptyUnitIdentifier, UnitError, UnitIdNotFound
from kohle.domain.models import Unit, UnitKind
from kohle.infrastructure.transaction_context import DbTransactionContext
from kohle.infrastructure.uow import UnitOfWork
from kohle.services.unit_services import (
    add_unit_service,
    get_unit_by_identifier_service,
    list_units_service,
    rename_unit_service,
    units_by_id_service,
)
from kohle.use_cases.edits import Edited


def get_or_create_unit(
    ctx: DbTransactionContext, identifier: str, name: str, kind: UnitKind
) -> Result[Unit, UnitError]:
    existing = get_unit_by_identifier_service(ctx, identifier)
    if existing.is_ok:
        return existing
    return add_unit_service(ctx, identifier, name, kind)


class AddUnit(UnitOfWork[Unit, UnitError]):
    def execute(self, identifier: str, name: str, kind: UnitKind) -> Result[Unit, UnitError]:
        def use_case(ctx: DbTransactionContext) -> Result[Unit, UnitError]:
            ident = identifier.strip()
            if not ident:
                return Result.err(EmptyUnitIdentifier())
            ctx.label = f"add-unit {ident}"
            return add_unit_service(ctx, ident, name.strip() or ident, kind)

        return self._run(use_case)


class FindUnitId(UnitOfWork[int, UnitError]):
    def execute(self, identifier: str) -> Result[int, UnitError]:
        def use_case(ctx: DbTransactionContext) -> Result[int, UnitError]:
            return get_unit_by_identifier_service(ctx, identifier).map(lambda unit: unit.id)

        return self._run(use_case)


class RenameUnit(UnitOfWork[Edited[str], UnitError]):
    def execute(self, unit_id: int, name: str) -> Result[Edited[str], UnitError]:
        def use_case(ctx: DbTransactionContext) -> Result[Edited[str], UnitError]:
            found = units_by_id_service(ctx, [unit_id])
            if found.is_err:
                return Result.err(found.unwrap_err())
            unit = found.unwrap().get(unit_id)
            if unit is None:
                return Result.err(UnitIdNotFound(unit_id))
            old = unit.name
            new = name.strip() or unit.identifier
            if new == old:
                return Result.ok(Edited(old, old))

            ctx.label = f"rename-unit {unit.identifier}: {old} → {new}"
            return rename_unit_service(ctx, unit_id, new).map(lambda _: Edited(old, new))

        return self._run(use_case)


class ListUnits(UnitOfWork[list[Unit], UnitError]):
    def execute(self) -> Result[list[Unit], UnitError]:
        def use_case(ctx: DbTransactionContext) -> Result[list[Unit], UnitError]:
            return list_units_service(ctx)

        return self._run(use_case)
