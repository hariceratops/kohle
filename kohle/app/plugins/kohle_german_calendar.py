import functools
from dataclasses import dataclass
from datetime import date
from typing import TYPE_CHECKING

from kohle.plugin.calendar_plugin import Calendar, CalendarPlugin

if TYPE_CHECKING:
    import holidays

# Written out because `holidays.Germany.subdivisions` also lists "Augsburg",
# a city, which is not a Land.
_LAENDER = (
    "BB", "BE", "BW", "BY", "HB", "HE", "HH", "MV",
    "NI", "NW", "RP", "SH", "SL", "SN", "ST", "TH",
)  # fmt: skip


@functools.cache
def _public_holidays(subdivision: str | None) -> "holidays.HolidayBase":
    # Imported here: it costs ~0.19 s, which every other command would pay.
    import holidays

    return holidays.country_holidays("DE", subdiv=subdivision)


@dataclass(frozen=True, slots=True)
class _GermanCalendar(Calendar):
    subdivision: str | None

    def is_closed(self, day: date) -> bool:
        return (
            day.weekday() >= 5
            or day in _public_holidays(self.subdivision)
            # German banks close on 24 and 31 December, so pay moves before them.
            or (day.month, day.day) in {(12, 24), (12, 31)}
        )


class GermanCalendarPlugin(CalendarPlugin):
    """The workday-calendar codes DE and DE-BB … DE-TH: German public holidays,
    national or per Land, and the banks' closing on 24 and 31 December."""

    @property
    def name(self) -> str:
        return "DE"

    @property
    def subdivisions(self) -> tuple[str, ...]:
        return _LAENDER

    def calendar(self, subdivision: str | None) -> Calendar:
        return _GermanCalendar(subdivision)
