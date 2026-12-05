from dataclasses import dataclass


@dataclass(frozen=True, slots=True, order=True)
class RowRef:
    """A row of any table, named without its model."""

    table: str
    row_id: int
