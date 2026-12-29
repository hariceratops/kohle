"""Layer 1 — the calendar plugin kind and its discovery (issue 183). Design §2, §13."""

from collections.abc import Sequence
from datetime import date

import pytest

from kohle.app.plugins.kohle_german_calendar import GermanCalendarPlugin
from kohle.core.result import Result
from kohle.plugin import plugin_manager
from kohle.plugin.calendar_plugin import Calendar, CalendarPlugin
from kohle.plugin.importer_plugin import (
    ImportError,
    StatementImporterPlugin,
    StatementRow,
)
from kohle.use_cases.recurrence import Workday, occurrences


class _MondaysClosed(Calendar):
    def __init__(self) -> None:
        self.asked: list[date] = []

    def is_closed(self, day: date) -> bool:
        self.asked.append(day)
        return day.weekday() == 0


def _calendar_plugin(plugin_name: str) -> type[CalendarPlugin]:
    class Plugin(CalendarPlugin):
        @property
        def name(self) -> str:
            return plugin_name

        @property
        def subdivisions(self) -> Sequence[str]:
            return ()

        def calendar(self, subdivision: str | None) -> Calendar:
            return _MondaysClosed()

    return Plugin


def _importer(plugin_name: str) -> type[StatementImporterPlugin]:
    class Importer(StatementImporterPlugin):
        @property
        def name(self) -> str:
            return plugin_name

        def import_statement(self, statement_path: str) -> Result[list[StatementRow], ImportError]:
            return Result.ok([])

    return Importer


class _EntryPoint:
    def __init__(self, name: str, cls: type) -> None:
        self.name = name
        self._cls = cls

    def load(self) -> type:
        return self._cls


def _install(monkeypatch: pytest.MonkeyPatch, *classes: type) -> None:
    eps = [_EntryPoint(f"ep{i}", cls) for i, cls in enumerate(classes)]
    monkeypatch.setattr(plugin_manager, "entry_points", lambda group: eps)


def test_calendar_plugins_are_partitioned_from_the_other_two_kinds(monkeypatch: pytest.MonkeyPatch) -> None:
    _install(monkeypatch, _importer("broker"), _calendar_plugin("DE"))

    assert list(plugin_manager.load_calendar_plugins()) == ["DE"]
    assert list(plugin_manager.load_plugins()) == ["broker"]
    assert list(plugin_manager.load_price_plugins()) == []


def test_a_duplicate_calendar_country_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    _install(monkeypatch, GermanCalendarPlugin, _calendar_plugin("DE"))

    with pytest.raises(ValueError, match="Duplicate plugin name: DE"):
        plugin_manager.load_calendar_plugins()


def test_a_class_of_no_kind_raises_type_error(monkeypatch: pytest.MonkeyPatch) -> None:
    _install(monkeypatch, _calendar_plugin("DE"), object)

    with pytest.raises(TypeError):
        plugin_manager.load_calendar_plugins()


def test_the_bundled_german_plugin_is_discovered_through_the_entry_points() -> None:
    assert isinstance(plugin_manager.load_calendar_plugins()["DE"], GermanCalendarPlugin)


def test_recurrence_asks_a_calendar_only_whether_a_day_is_closed() -> None:
    calendar = _MondaysClosed()

    # 2026-06-29 is a Monday. Weekends are the calendar's answer, and this one
    # leaves Sunday open, so the shift stops on the 28th.
    got = occurrences(Workday(29), date(2026, 6, 1), date(2026, 6, 30), lambda _: calendar)

    assert got == [date(2026, 6, 28)]
    assert calendar.asked[:2] == [date(2026, 6, 29), date(2026, 6, 28)]
