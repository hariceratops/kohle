# These strings are persisted in `operations.state` and `after_state`, so changing
# the encoding is a data-format change and needs a migration. A migration that
# renames or drops a column or enum member must also rewrite the matching trail rows.
import enum
from datetime import date, datetime


def encode_value(value: object) -> str | None:
    if value is None:
        return None

    if isinstance(value, datetime):
        return value.isoformat()

    if isinstance(value, enum.Enum):
        return value.name

    return str(value)


def decode_value(column, text: str | None) -> object:
    """The inverse of `encode_value`, typed by the column the text came from."""
    if text is None:
        return None

    target_type = column.type.python_type
    if target_type is bool:
        return _decode_bool(text)
    if target_type is datetime:
        return datetime.fromisoformat(text)
    if target_type is date:
        return date.fromisoformat(text)
    if issubclass(target_type, enum.Enum):
        return target_type[text]

    return target_type(text)


def _decode_bool(text: str) -> bool:
    lowered = text.lower()
    if lowered in ("true", "1"):
        return True
    if lowered in ("false", "0"):
        return False
    raise ValueError(f"not a bool: {text!r}")
