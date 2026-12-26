"""Layer 1 — pure unit tests for the period builder and spending attribution.

Design §16.2. Worked examples are the spec's Testable list, with its numbers.
"""

from datetime import date
from decimal import Decimal

from kohle.app.plugins.kohle_german_calendar import GermanCalendarPlugin
from kohle.domain.models import START, JournalEntry, JournalLine, Unit, UnitKind
from kohle.plugin.calendar_plugin import Calendar
from kohle.use_cases.budgeting import (
    Cap,
    CapChange,
    CappedAccount,
    cap_periods,
    in_force,
    net_spent,
    parse_cap_rule,
    period_rows,
    render_cap_rule,
    uncapped_spent,
)
from kohle.use_cases.payday import PaydayChange, PaydayRule
from kohle.use_cases.recurrence import Yearly, parse_recurrence


def _cap(amount: str, rule: str, effective_from: date) -> CapChange:
    return CapChange(effective_from, Cap(Decimal(amount), parse_recurrence(rule).unwrap()))


def _state(_: date) -> Calendar:
    raise AssertionError("no shifting kind here")


def _line(day: date, quantity: str, is_debit: bool = True, account_id: int = 1) -> JournalLine:
    return JournalLine(
        account_id=account_id,
        quantity=Decimal(quantity),
        unit_price=Decimal(1),
        is_debit=is_debit,
        entry=JournalEntry(entry_date=day),
        unit=Unit(identifier="EUR", name="EUR", kind=UnitKind.currency),
    )


def test_day_one_cap_yields_calendar_months() -> None:
    periods = cap_periods([_cap("300", "day 1", date(2026, 1, 1))], [], _state, date(2026, 3, 15))

    assert [(p.start, p.end, p.cap, p.short) for p in periods] == [
        (date(2026, 1, 1), date(2026, 1, 31), Decimal(300), False),
        (date(2026, 2, 1), date(2026, 2, 28), Decimal(300), False),
        (date(2026, 3, 1), date(2026, 3, 31), Decimal(300), False),
    ]


def test_month_end_anchor_periods_clamp_without_drifting() -> None:
    history = [_cap("10", "every 1 months from 2026-01-31", date(2026, 1, 31))]

    periods = cap_periods(history, [], _state, date(2026, 3, 31))

    assert [(p.start, p.end) for p in periods] == [
        (date(2026, 1, 31), date(2026, 2, 27)),
        (date(2026, 2, 28), date(2026, 3, 30)),
        (date(2026, 3, 31), date(2026, 4, 29)),
    ]


def test_a_first_period_before_the_first_occurrence_is_short() -> None:
    history = [_cap("10", "every 3 months from 2026-01-15", date(2026, 1, 1))]

    periods = cap_periods(history, [], _state, date(2026, 1, 20))

    assert [(p.start, p.end, p.short) for p in periods] == [
        (date(2026, 1, 1), date(2026, 1, 14), True),
        (date(2026, 1, 15), date(2026, 4, 14), False),
    ]


def test_periods_starting_after_through_are_not_generated() -> None:
    periods = cap_periods([_cap("300", "day 1", date(2026, 1, 1))], [], _state, date(2026, 1, 31))

    assert [p.start for p in periods] == [date(2026, 1, 1)]


def test_refund_reduces_net_spending_and_a_period_can_go_negative() -> None:
    lines = [
        _line(date(2026, 1, 3), "100"),
        _line(date(2026, 1, 9), "30", is_debit=False),
        _line(date(2026, 2, 1), "5"),
    ]

    assert net_spent(lines, date(2026, 1, 1), date(2026, 1, 31)) == Decimal(70)
    assert net_spent(lines[2:] + [_line(date(2026, 2, 2), "9", is_debit=False)], date(2026, 2, 1), date(2026, 2, 28)) == Decimal(-4)


def test_period_rows_show_whole_periods_overlapping_the_range_and_mark_today() -> None:
    capped = [CappedAccount("Groceries", [_cap("300", "day 1", date(2026, 1, 1))], frozenset({1, 2}))]
    lines = [
        _line(date(2026, 1, 31), "120"),
        _line(date(2026, 2, 1), "20", account_id=2),
        _line(date(2026, 2, 12), "310"),
        _line(date(2026, 2, 12), "999", account_id=3),
    ]

    rows = period_rows(capped, lines, [], _state, date(2026, 2, 5), date(2026, 2, 12), date(2026, 2, 12))

    assert [(r.period.start, r.period.end, r.spent, r.over, r.is_over, r.day) for r in rows] == [
        (date(2026, 2, 1), date(2026, 2, 28), Decimal(330), Decimal(30), True, 12),
    ]
    assert rows[0].period.days == 28


def test_each_period_stands_alone_without_rollover() -> None:
    capped = [CappedAccount("Groceries", [_cap("300", "day 1", date(2026, 1, 1))], frozenset({1}))]
    lines = [_line(date(2026, 1, 10), "100")]

    rows = period_rows(capped, lines, [], _state, date(2026, 1, 1), date(2026, 2, 28), date(2026, 3, 1))

    assert [(r.spent, r.over) for r in rows] == [(Decimal(100), Decimal(-200)), (Decimal(0), Decimal(-300))]


def test_yearly_period_boundary_lands_on_28_february_in_a_common_year() -> None:
    history = [CapChange(date(2027, 2, 28), Cap(Decimal(1), Yearly(2, 29)))]

    assert cap_periods(history, [], _state, date(2028, 3, 1))[0].end == date(2028, 2, 28)


def test_workday_25_runs_payday_to_payday_under_the_state_in_force() -> None:
    history = [_cap("10", "workday 25", date(2025, 9, 25))]

    periods = cap_periods(history, [], lambda _: GermanCalendarPlugin().calendar("BY"), date(2025, 12, 31))

    assert [(p.start, p.end, p.short) for p in periods] == [
        (date(2025, 9, 25), date(2025, 10, 23), False),
        (date(2025, 10, 24), date(2025, 11, 24), False),
        (date(2025, 11, 25), date(2025, 12, 22), False),
        (date(2025, 12, 23), date(2026, 1, 22), False),
    ]


def test_every_periods_never_shift_to_a_working_day() -> None:
    history = [_cap("10", "every 1 weeks from 2026-01-03", date(2026, 1, 3))]

    periods = cap_periods(history, [], _state, date(2026, 1, 10))

    assert [(p.start, p.end) for p in periods] == [
        (date(2026, 1, 3), date(2026, 1, 9)),
        (date(2026, 1, 10), date(2026, 1, 16)),
    ]


def test_a_new_cap_cuts_the_running_period_the_day_before_it_and_is_not_prorated() -> None:
    history = [_cap("300", "day 1", date(2026, 1, 1)), _cap("400", "day 1", date(2026, 3, 10))]

    periods = cap_periods(history, [], _state, date(2026, 4, 30))

    assert [(p.start, p.end, p.cap, p.short) for p in periods[2:]] == [
        (date(2026, 3, 1), date(2026, 3, 9), Decimal(300), True),
        (date(2026, 3, 10), date(2026, 3, 31), Decimal(400), True),
        (date(2026, 4, 1), date(2026, 4, 30), Decimal(400), False),
    ]


def test_an_entry_identical_to_the_one_in_force_does_not_cut() -> None:
    history = [_cap("300", "day 1", date(2026, 1, 1)), _cap("300", "day 1", date(2026, 1, 20))]

    periods = cap_periods(history, [], _state, date(2026, 2, 28))

    assert [(p.start, p.end, p.short) for p in periods] == [
        (date(2026, 1, 1), date(2026, 1, 31), False),
        (date(2026, 2, 1), date(2026, 2, 28), False),
    ]


def test_an_end_entry_leaves_no_periods_and_cuts_the_running_one() -> None:
    cap = _cap("300", "day 1", date(2026, 1, 1))

    at_boundary = cap_periods([cap, CapChange(date(2026, 4, 1), None)], [], _state, date(2026, 6, 30))
    mid_period = cap_periods([cap, CapChange(date(2026, 4, 10), None)], [], _state, date(2026, 6, 30))

    assert [(p.start, p.end, p.short) for p in at_boundary] == [
        (date(2026, 1, 1), date(2026, 1, 31), False),
        (date(2026, 2, 1), date(2026, 2, 28), False),
        (date(2026, 3, 1), date(2026, 3, 31), False),
    ]
    assert [(p.start, p.end, p.short) for p in mid_period][-1] == (date(2026, 4, 1), date(2026, 4, 9), True)
    assert len(mid_period) == 4


def test_a_cap_set_again_after_an_end_entry_starts_fresh() -> None:
    history = [
        _cap("300", "day 1", date(2026, 1, 1)),
        CapChange(date(2026, 2, 1), None),
        _cap("300", "day 1", date(2026, 3, 15)),
    ]

    periods = cap_periods(history, [], _state, date(2026, 4, 30))

    assert [(p.start, p.end, p.short) for p in periods] == [
        (date(2026, 1, 1), date(2026, 1, 31), False),
        (date(2026, 3, 15), date(2026, 3, 31), True),
        (date(2026, 4, 1), date(2026, 4, 30), False),
    ]


PARENT_CAP = CappedAccount("Food", [_cap("300", "day 1", date(2026, 1, 1))], frozenset({1, 2}))
RANGE = (date(2026, 1, 1), date(2026, 12, 31))


def test_in_force_is_the_latest_entry_on_or_before_the_day() -> None:
    history = [_cap("300", "day 1", date(2026, 1, 1)), CapChange(date(2026, 4, 1), None), _cap("500", "day 1", date(2026, 6, 1))]

    assert in_force(history, date(2025, 12, 31)) is None
    assert in_force(history, date(2026, 3, 31)) == history[0].cap
    assert in_force(history, date(2026, 4, 1)) is None
    assert in_force(history, date(2026, 6, 1)) == history[2].cap


def test_a_line_on_a_child_of_a_capped_parent_is_not_uncapped() -> None:
    lines = [_line(date(2026, 2, 1), "10", account_id=1), _line(date(2026, 2, 2), "10", account_id=2), _line(date(2026, 2, 3), "7", account_id=3)]

    assert uncapped_spent([PARENT_CAP], {1, 2, 3}, lines, *RANGE) == Decimal(7)


def test_after_an_end_entry_lines_from_the_end_date_on_are_uncapped_and_earlier_ones_are_not() -> None:
    capped = CappedAccount("Food", [_cap("300", "day 1", date(2026, 1, 1)), CapChange(date(2026, 4, 10), None)], frozenset({1}))
    lines = [_line(date(2026, 4, 9), "1", account_id=1), _line(date(2026, 4, 10), "2", account_id=1), _line(date(2026, 5, 1), "4", account_id=1)]

    assert uncapped_spent([capped], {1}, lines, *RANGE) == Decimal(6)


def test_a_line_before_a_caps_first_date_is_uncapped() -> None:
    lines = [_line(date(2025, 12, 31), "5", account_id=1), _line(date(2026, 1, 1), "9", account_id=1)]

    assert uncapped_spent([PARENT_CAP], {1}, lines, date(2025, 1, 1), date(2026, 12, 31)) == Decimal(5)


def test_uncapped_spent_leaves_out_accounts_outside_the_cappable_set_and_dates_outside_the_range() -> None:
    lines = [
        _line(date(2026, 2, 1), "100", account_id=9),
        _line(date(2026, 2, 1), "3", account_id=5),
        _line(date(2026, 2, 1), "1", is_debit=False, account_id=5),
        _line(date(2027, 1, 1), "50", account_id=5),
    ]

    assert uncapped_spent([], {5}, lines, *RANGE) == Decimal(2)


def test_a_line_under_two_capped_ancestors_counts_toward_both_and_is_not_uncapped() -> None:
    capped = [PARENT_CAP, CappedAccount("Bakery", [_cap("50", "day 1", date(2026, 1, 1))], frozenset({2}))]
    lines = [_line(date(2026, 1, 15), "20", account_id=2)]

    rows = period_rows(capped, lines, [], _state, date(2026, 1, 1), date(2026, 1, 31), date(2026, 2, 1))

    assert [(r.account, r.spent) for r in rows] == [("Food", Decimal(20)), ("Bakery", Decimal(20))]
    assert uncapped_spent(capped, {1, 2}, lines, *RANGE) == Decimal(0)


def _payday(rule: str, on: date = START) -> PaydayChange:
    return PaydayChange(on, parse_recurrence(rule).unwrap())


def _payday_cap(effective_from: date, amount: str = "10") -> CapChange:
    return CapChange(effective_from, Cap(Decimal(amount), PaydayRule()))


def test_payday_cap_periods_run_payday_to_the_day_before_the_next() -> None:
    periods = cap_periods([_payday_cap(date(2026, 1, 25))], [_payday("day 25")], _state, date(2026, 3, 31))

    assert [(p.start, p.end, p.short) for p in periods] == [
        (date(2026, 1, 25), date(2026, 2, 24), False),
        (date(2026, 2, 25), date(2026, 3, 24), False),
        (date(2026, 3, 25), date(2026, 4, 24), False),
    ]


def test_a_payday_change_moves_the_next_boundary_without_cutting_a_period() -> None:
    paydays = [_payday("day 25"), _payday("day 20", date(2026, 3, 1))]

    periods = cap_periods([_payday_cap(date(2026, 1, 25))], paydays, _state, date(2026, 5, 31))

    assert [(p.start, p.end, p.short) for p in periods] == [
        (date(2026, 1, 25), date(2026, 2, 24), False),
        (date(2026, 2, 25), date(2026, 3, 19), False),
        (date(2026, 3, 20), date(2026, 4, 19), False),
        (date(2026, 4, 20), date(2026, 5, 19), False),
        (date(2026, 5, 20), date(2026, 6, 19), False),
    ]


def test_a_payday_cap_dated_off_a_payday_starts_short() -> None:
    periods = cap_periods([_payday_cap(date(2026, 1, 10))], [_payday("day 25")], _state, date(2026, 2, 28))

    assert [(p.start, p.end, p.short) for p in periods] == [
        (date(2026, 1, 10), date(2026, 1, 24), True),
        (date(2026, 1, 25), date(2026, 2, 24), False),
        (date(2026, 2, 25), date(2026, 3, 24), False),
    ]


def test_an_identical_payday_entry_collapses_into_the_one_before() -> None:
    history = [_payday_cap(date(2026, 1, 25)), _payday_cap(date(2026, 2, 10))]

    periods = cap_periods(history, [_payday("day 25")], _state, date(2026, 2, 28))

    assert [(p.start, p.end, p.short) for p in periods] == [
        (date(2026, 1, 25), date(2026, 2, 24), False),
        (date(2026, 2, 25), date(2026, 3, 24), False),
    ]


def test_a_day_one_cap_ignores_the_payday_history() -> None:
    history = [_cap("10", "day 1", date(2026, 1, 1))]

    a = cap_periods(history, [_payday("day 25")], _state, date(2026, 3, 31))
    b = cap_periods(history, [_payday("day 20")], _state, date(2026, 3, 31))

    assert a == b


def test_parse_cap_rule_reads_payday_and_the_recurrence_kinds() -> None:
    assert parse_cap_rule("payday").unwrap() == PaydayRule()
    assert parse_cap_rule("  payday ").unwrap() == PaydayRule()
    assert parse_cap_rule("workday 25").unwrap() == parse_recurrence("workday 25").unwrap()
    assert render_cap_rule(PaydayRule()) == "payday"
    assert render_cap_rule(parse_cap_rule("day  1").unwrap()) == "day 1"


def test_a_bad_cap_rule_lists_payday_and_a_bad_sampling_rule_does_not() -> None:
    assert "payday" in str(parse_cap_rule("fortnightly").unwrap_err())
    assert "payday" not in str(parse_recurrence("fortnightly").unwrap_err())
    assert parse_recurrence("payday").is_err
