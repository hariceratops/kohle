from kohle.core.result import Result
from kohle.plugin.importer_plugin import (
    ImportError,
    StatementImporterPlugin,
    StatementRow,
    StatementUnreadable,
)


class MissingFieldError(ImportError):
    def __init__(self, field: str):
        super().__init__()
        self.field = field

    def __str__(self) -> str:
        return f"Field {self.field} is missing"


class MissingSectionError(ImportError):
    def __init__(self, section: str):
        super().__init__()
        self.section = section

    def __str__(self) -> str:
        return f"Statement is missing its {self.section}"


class InvalidStructureError(ImportError):
    def __init__(self, message: str):
        super().__init__()
        self.message = message

    def __str__(self) -> str:
        return f"Invalid statement structure: {self.message}"


class CsvError(ImportError):
    def __init__(self, message: str):
        super().__init__()
        self.message = message

    def __str__(self) -> str:
        return f"Cannot parse statement table: {self.message}"


class DeustcheBankStatementImporter(StatementImporterPlugin):
    """A Deutsche Bank account CSV export: semicolon-separated, EUR, cash rows only.

    Both the English and the German-language export are read. The file must carry the account line, the period, the old and closing
    balances and the 18-column transaction header. A debit card payment is
    dated from the timestamp in its payment details, other rows by booking
    date. The bank gives no per-row id, so the reference is a hash of date,
    amount and description.
    """

    @property
    def name(self) -> str:
        return "kohle-deutsche-bank"

    def import_statement(self, statement_path: str) -> Result[list[StatementRow], ImportError]:
        try:
            with open(statement_path, "r") as f:
                text = f.read()
        except (OSError, UnicodeDecodeError) as e:
            return Result.err(StatementUnreadable(statement_path, str(e)))

        # Imported here: pandas and its companions cost ~0.5 s, which every report
        # would pay because it loads every entry point.
        from kohle.app.plugins._deutsche_bank_statement import StatementParser, cash_rows

        parsing_res = StatementParser().parse(text)
        if parsing_res.is_err:
            return Result.err(parsing_res.unwrap_err())

        return Result.ok(list(cash_rows(parsing_res.unwrap())))


def _optional_cell(value: object) -> str | None:
    import pandas as pd

    return None if pd.isna(value) else str(value)
