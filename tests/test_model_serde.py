"""Pure — `encode_value` and `decode_value` in `kohle/infrastructure/model_serde.py`.

Issue 138. Design `dev/design/undo-delete-edit.md` §3.4, §17.1.
"""

from datetime import date, datetime
from decimal import Decimal
from enum import Enum

import pytest
from sqlalchemy import Column

from kohle.db.connection import base
from kohle.domain.models import JournalEntry, JournalLine, UnitKind
from kohle.infrastructure.model_serde import (
    FlattenedDeserializer,
    PassOnly,
    PlainDeserializer,
    Record,
    SerdePolicy,
    decode_value,
    encode_value,
)

# One value per column type the ledger uses. A column of any other type has no
# sample here and fails the round trip until the codec is known to handle it.
_SAMPLES: dict[type, list] = {
    bool: [True, False],
    int: [0, 7],
    str: ["Groceries", ""],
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


@pytest.mark.parametrize("deserializer", [FlattenedDeserializer, PlainDeserializer])
def test_the_deserializers_keep_the_empty_string_and_decode_a_date(
    deserializer: type[FlattenedDeserializer] | type[PlainDeserializer],
) -> None:
    policy: SerdePolicy = SerdePolicy(PassOnly({"description", "entry_date"}), {})
    record = Record(id="1", fields={"description": "", "entry_date": "2026-01-01"})

    result = deserializer.deserialize(JournalEntry, record, policy)

    fields = result.fields if isinstance(result, Record) else vars(result)
    assert fields is not None
    assert (fields["description"], fields["entry_date"]) == ("", date(2026, 1, 1))
