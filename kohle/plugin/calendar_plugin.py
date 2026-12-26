from abc import ABC, abstractmethod
from collections.abc import Sequence
from datetime import date


class Calendar(ABC):
    """Which days are closed. A closed day is one on which nothing settles:
    a weekend, a public holiday, a bank or exchange closing day.

    Some day in any seven consecutive days must be open: kohle's shift loop
    has no guard, so a calendar that closes every day hangs the report.
    """

    @abstractmethod
    def is_closed(self, day: date) -> bool:
        """True when `day` is closed. Pure and deterministic: the same day gives
        the same answer for the life of the process, with no I/O."""


class CalendarPlugin(ABC):
    """Workday calendars for one country, chosen by the country part of a
    `workday-calendar` code (`DE` in `DE-BY`).

    Rules:
    - No I/O or heavy imports at import or in `__init__` or `calendar()`: every
      command that needs a calendar imports every entry point.
    - No state between calls.
    - `calendar(None)` is the country as a whole; `calendar(s)` is called only
      with an `s` from `subdivisions`.
    """

    @property
    @abstractmethod
    def name(self) -> str:
        """ISO 3166-1 alpha-2 code, e.g. `DE`. Unique among calendar plugins."""

    @property
    @abstractmethod
    def subdivisions(self) -> Sequence[str]:
        """ISO 3166-2 subdivision parts accepted after `<name>-`, e.g. `BY`."""

    @abstractmethod
    def calendar(self, subdivision: str | None) -> Calendar:
        """The calendar for the whole country, or for one of its subdivisions."""
