"""Pure — `kohle/infrastructure/value_codec.py`: the lossless trail codec (issue 138,
design `dev/design/undo-delete-edit.md` §3.4, §17.1).
"""

from datetime import date, datetime
from decimal import Decimal
from enum import Enum

import pytest
from sqlalchemy import Column

from kohle.db.connection import base
from kohle.domain.models import JournalEntry, JournalLine, UnitKind
from kohle.infrastructure.value_codec import decode_value, encode_value

# One value per column type the ledger uses. A column of any other type has no
# sample here and fails the round trip until the codec is known to handle it.
_SAMPLES: dict[type, list] = {
    bool: [True, False],
    int: [0, 7],
    str: ["Groceries", "", "None"],
    Decimal: [Decimal("200.00000000"), Decimal("-0.5")],
    date: [date(2026, 1, 1), date.min],
    datetime: [datetime(2026, 1, 1, 9, 30, 15, 250)],  # noqa: DTZ001 - naive UTC, as stored
}


def _samples(column: Column) -> list[object]:
    python_type = column.type.python_type
    values: list[object] = list(python_type) if issubclass(python_type, Enum) else [*_SAMPLES[python_type]]
    return [*values, None] if column.nullable else values


_COLUMNS = [column for table in base.metadata.sorted_tables for column in table.columns]


@pytest.mark.parametrize("column", _COLUMNS, ids=str)
def test_every_column_round_trips(column: Column) -> None:
    for value in _samples(column):
        decoded = decode_value(column, encode_value(value))

        assert (type(decoded), decoded) == (type(value), value)


def test_the_empty_string_is_not_null() -> None:
    description = JournalEntry.__table__.c.description

    assert (encode_value(""), decode_value(description, "")) == ("", "")
    assert (encode_value(None), decode_value(description, None)) == (None, None)


def test_a_decimal_keeps_its_scale() -> None:
    quantity = JournalLine.__table__.c.quantity

    assert str(decode_value(quantity, encode_value(Decimal("200.00000000")))) == "200.00000000"


def test_an_enum_is_encoded_by_name() -> None:
    assert encode_value(UnitKind.security) == "security"


@pytest.mark.parametrize("text", ["TRUE", "true", "1", "True"])
def test_bool_text_for_true_decodes_case_insensitively(text: str) -> None:
    assert decode_value(JournalLine.__table__.c.is_debit, text) is True


@pytest.mark.parametrize("text", ["FALSE", "false", "0", "False"])
def test_bool_text_for_false_decodes_case_insensitively(text: str) -> None:
    assert decode_value(JournalLine.__table__.c.is_debit, text) is False


@pytest.mark.parametrize("text", ["yes", "", "2", "tru"])
def test_an_unrecognised_bool_text_raises(text: str) -> None:
    with pytest.raises(ValueError):
        decode_value(JournalLine.__table__.c.is_debit, text)
