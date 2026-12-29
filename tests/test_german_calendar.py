"""Layer 1 — the German calendar plugin (issue 183). Design §3, §13."""

import subprocess
import sys
from datetime import date
from pathlib import Path

import pytest

from kohle.app.plugins.kohle_german_calendar import GermanCalendarPlugin

ROOT = Path(__file__).resolve().parent.parent
LAENDER = ("BB", "BE", "BW", "BY", "HB", "HE", "HH", "MV", "NI", "NW", "RP", "SH", "SL", "SN", "ST", "TH")


@pytest.mark.parametrize(
    ("day", "subdivision", "closed"),
    [
        (date(2026, 10, 30), "BY", False),
        (date(2026, 10, 31), "BY", True),  # Saturday
        (date(2026, 11, 1), "BY", True),  # Sunday, and All Saints in BY
        (date(2029, 5, 31), "BY", True),  # Fronleichnam
        (date(2029, 5, 31), "BE", False),
        (date(2024, 3, 29), "BY", True),  # Karfreitag
        (date(2026, 12, 24), "BY", True),
        (date(2026, 12, 31), "BY", True),
        (date(2026, 12, 30), "BY", False),
    ],
)
def test_closed_days_are_weekends_land_holidays_and_dec_24_and_31(
    day: date, subdivision: str, closed: bool
) -> None:
    assert GermanCalendarPlugin().calendar(subdivision).is_closed(day) is closed


def test_the_country_alone_holds_national_holidays_only() -> None:
    de = GermanCalendarPlugin().calendar(None)

    assert de.is_closed(date(2026, 10, 3))  # Tag der Deutschen Einheit
    assert not de.is_closed(date(2029, 5, 31))  # Fronleichnam is a Land holiday
    assert not de.is_closed(date(2029, 11, 1))  # All Saints too
    assert de.is_closed(date(2026, 12, 24))
    assert de.is_closed(date(2026, 10, 31))  # Saturday


@pytest.mark.parametrize("land", LAENDER)
def test_dec_24_and_31_are_closed_under_every_land(land: str) -> None:
    calendar = GermanCalendarPlugin().calendar(land)

    assert calendar.is_closed(date(2027, 12, 24))  # a Friday
    assert calendar.is_closed(date(2027, 12, 31))  # a Friday


@pytest.mark.parametrize("land", LAENDER)
def test_holidays_package_accepts_all_sixteen_land_codes(land: str) -> None:
    import holidays

    holidays.country_holidays("DE", subdiv=land)


def test_augsburg_is_not_a_land() -> None:
    assert "Augsburg" not in GermanCalendarPlugin().subdivisions and len(GermanCalendarPlugin().subdivisions) == 16


def test_the_plugin_names_the_country_and_the_sixteen_laender() -> None:
    plugin = GermanCalendarPlugin()

    assert plugin.name == "DE"
    assert tuple(plugin.subdivisions) == LAENDER


def test_importing_the_plugin_and_building_a_calendar_does_not_import_holidays() -> None:
    code = (
        "import sys\n"
        "from kohle.app.plugins.kohle_german_calendar import GermanCalendarPlugin\n"
        "GermanCalendarPlugin().calendar('BY')\n"
        "print('holidays' in sys.modules)\n"
    )

    result = subprocess.run(
        [sys.executable, "-I", "-c", code], capture_output=True, text=True, cwd=ROOT, check=False
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "False"
