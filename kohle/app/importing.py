"""The import orchestration, shared by both frontends: the plugin reads the
file with no session open, then `ImportStatement` runs in one transaction."""

from collections.abc import Callable, Mapping

from sqlalchemy.orm import Session

from kohle.core.result import Result
from kohle.domain.domain_errors import UnknownImporterPlugin
from kohle.plugin.importer_plugin import StatementImporterPlugin
from kohle.use_cases.journal import ImportStatement


def _widened(error: Exception) -> Exception:
    return error


def import_statement_file(
    make_session: Callable[[], Session],
    plugins: Mapping[str, StatementImporterPlugin],
    plugin_name: str,
    statement_path: str,
    cash_account: str,
    instrument_account: str | None,
) -> Result[int, Exception]:
    plugin = plugins.get(plugin_name)
    if plugin is None:
        return Result.err(UnknownImporterPlugin())
    read = plugin.import_statement(statement_path)
    if read.is_err:
        return Result.err(read.unwrap_err())
    return (
        ImportStatement(make_session())
        .execute(cash_account, read.unwrap(), instrument_account)
        .map_err(_widened)
    )
