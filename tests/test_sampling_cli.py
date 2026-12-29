"""Layer 3 — net-worth-sampling set/list, workday-calendar set/list, net-worth-history --role (issues 065, 068-070). Design §18.7."""

from datetime import date

import pytest
from click.testing import CliRunner
from sqlalchemy import func, select

from kohle.app.cli.cli import cli
from kohle.domain.models import (
    START,
    CalendarEntry,
    Operation,
    OperationGroup,
    Price,
    SamplingRuleList,
)
from tests.test_portfolio_cli import _ledger, _pin_today


def _history(runner: CliRunner, session_factory, *args: str):
    return runner.invoke(cli, ["report", "net-worth-history", *args], obj=session_factory)


def _paid_ledger(session_factory, rule: str = "last workday") -> CliRunner:
    """A new ledger has no payday, so a test that expects salary rows records one."""
    runner = _ledger(session_factory)
    result = runner.invoke(cli, ["payday", "set", "--from", "start", rule], obj=session_factory)
    assert result.exit_code == 0, result.output
    return runner


def test_the_role_column_lists_roles_and_leaves_the_non_sample_to_row_empty(session_factory, monkeypatch) -> None:
    _pin_today(monkeypatch, date(2026, 11, 20))
    runner = _paid_ledger(session_factory)

    result = _history(runner, session_factory, "--from", "2026-10-01", "--to", "2026-11-10")

    lines = result.output.splitlines()
    assert result.exit_code == 0, result.output
    assert lines[0].split()[-1] == "role"
    assert [ln.split()[0] for ln in lines[2:]] == ["2026-10-15", "2026-10-30", "2026-11-10"]
    assert [ln.split()[-1] for ln in lines[2:]] == ["mid-month", "salary", "-"]


def test_a_date_reached_by_several_roles_is_one_row_listing_every_role(session_factory, monkeypatch) -> None:
    _pin_today(monkeypatch, date(2026, 11, 20))
    runner = _paid_ledger(session_factory, "day 15")
    with session_factory() as session:
        session.add(SamplingRuleList(rules="mid-month: day 15"))
        session.commit()

    result = _history(runner, session_factory, "--from", "2026-10-01", "--to", "2026-10-15")

    rows = result.output.splitlines()[2:]
    assert result.exit_code == 0, result.output
    assert len(rows) == 1
    assert rows[0].split()[0] == "2026-10-15"
    assert rows[0].endswith("mid-month, salary")


def test_the_highest_id_rule_list_is_the_one_in_force(session_factory, monkeypatch) -> None:
    _pin_today(monkeypatch, date(2026, 11, 20))
    runner = _paid_ledger(session_factory, "last day")
    with session_factory() as session:
        session.add(SamplingRuleList(rules="mid-month: day 25"))
        session.commit()

    result = _history(runner, session_factory, "--from", "2026-10-01", "--to", "2026-10-31")

    assert [ln.split()[0] for ln in result.output.splitlines()[2:]] == ["2026-10-25", "2026-10-31"]


def test_role_filters_rows_and_always_shows_the_to_row(session_factory, monkeypatch) -> None:
    _pin_today(monkeypatch, date(2026, 11, 20))
    runner = _paid_ledger(session_factory)

    result = _history(runner, session_factory, "--from", "2026-10-01", "--to", "2026-10-15", "--role", "salary")

    rows = result.output.splitlines()[2:]
    assert result.exit_code == 0, result.output
    assert [ln.split()[0] for ln in rows] == ["2026-10-15"]
    assert rows[0].split()[-1] == "mid-month"


def test_an_unknown_role_exits_2_naming_the_choices_and_opens_no_session(monkeypatch) -> None:
    def no_session():
        raise AssertionError("session opened")

    result = CliRunner().invoke(cli, ["report", "net-worth-history", "--role", "bogus"], obj=no_session)

    assert result.exit_code == 2
    assert "mid-month" in result.output
    assert "salary" in result.output


def test_period_end_is_gone(session_factory) -> None:
    result = CliRunner().invoke(cli, ["report", "net-worth-history", "--period-end", "month-end"], obj=session_factory)

    assert result.exit_code == 2
    assert "No such option" in result.output


def test_the_history_reads_the_list_without_recording_anything(session_factory, monkeypatch) -> None:
    _pin_today(monkeypatch, date(2026, 11, 20))
    runner = _ledger(session_factory)
    with session_factory() as session:
        before = session.scalar(select(func.count()).select_from(OperationGroup)), session.scalar(
            select(func.count()).select_from(Operation)
        )

    assert _history(runner, session_factory, "--from", "2026-10-01").exit_code == 0

    with session_factory() as session:
        assert (
            session.scalar(select(func.count()).select_from(OperationGroup)),
            session.scalar(select(func.count()).select_from(Operation)),
        ) == before


def _counts(session_factory) -> tuple[int, int, int]:
    with session_factory() as session:
        return tuple(  # type: ignore[return-value]
            session.scalar(select(func.count()).select_from(model)) for model in (OperationGroup, Operation, Price)
        )


def _set(runner: CliRunner, session_factory, rules: str):
    return runner.invoke(cli, ["net-worth-sampling", "set", rules], obj=session_factory)


def _list(runner: CliRunner, session_factory) -> str:
    result = runner.invoke(cli, ["net-worth-sampling", "list"], obj=session_factory)
    assert result.exit_code == 0, result.output
    return result.output


def test_list_sampling_rules_prints_exactly_the_canonical_line_and_records_nothing(session_factory) -> None:
    runner = CliRunner()
    before = _counts(session_factory)

    assert _list(runner, session_factory) == "mid-month: day 15\n"
    assert _counts(session_factory) == before


def test_set_accepts_last_weekday(session_factory) -> None:
    runner = CliRunner()

    result = _set(runner, session_factory, "mid-month: day 15; mid-month: last thu")

    assert result.exit_code == 0, result.output
    assert _list(runner, session_factory) == "mid-month: day 15; mid-month: last thu\n"


@pytest.mark.parametrize(
    ("rules", "bad_part", "choice"),
    [
        ("mid-month: day 32", "day 32'", "day N with N from 1 to 31"),
        ("pay: day 15", "'pay'", "roles: mid-month"),
        ("day 15", "'day 15'", "role mid-month"),
        ("", "no sampling rules", "role mid-month"),
        (";", "no sampling rules", "role mid-month"),
        ("mid-month: day 15; mid-month: last friday", "last friday", "last <weekday> with a weekday mon, tue"),
        ("mid-month: day 15; salary: last workday", "salary rows", "kohle-cli payday set --from"),
    ],
)
def test_a_failed_set_names_the_bad_part_and_changes_nothing(session_factory, rules, bad_part, choice) -> None:
    runner = CliRunner()
    listed, before = _list(runner, session_factory), _counts(session_factory)

    result = _set(runner, session_factory, rules)

    assert result.exit_code == 1
    assert bad_part in result.output
    assert choice in result.output
    assert _list(runner, session_factory) == listed
    assert _counts(session_factory) == before


def test_set_replaces_the_list_in_canonical_form_as_one_audited_create(session_factory) -> None:
    runner = CliRunner()
    before = _counts(session_factory)

    result = _set(runner, session_factory, "mid-month:last  day ; mid-month: day 05;")

    assert result.exit_code == 0, result.output
    assert result.output == "Set sampling rules to mid-month: last day; mid-month: day 5\n"
    assert _list(runner, session_factory) == "mid-month: last day; mid-month: day 5\n"
    with session_factory() as session:
        row = session.scalars(select(SamplingRuleList).order_by(SamplingRuleList.id.desc())).first()
        op = session.scalars(select(Operation).order_by(Operation.id.desc())).first()
        assert (op.action, op.entity_type, op.entity_id) == ("create", "sampling_rule_lists", row.id)
    assert _counts(session_factory)[:2] == (before[0] + 1, before[1] + 1)


def test_an_identical_set_adds_no_group(session_factory) -> None:
    runner = CliRunner()
    assert _set(runner, session_factory, "mid-month: last day").exit_code == 0
    before = _counts(session_factory)

    result = _set(runner, session_factory, "mid-month: last day")

    assert result.exit_code == 0
    assert _counts(session_factory) == before


def test_a_role_may_repeat(session_factory) -> None:
    runner = CliRunner()

    assert _set(runner, session_factory, "mid-month: last workday; mid-month: day 15").exit_code == 0
    assert _list(runner, session_factory) == "mid-month: last workday; mid-month: day 15\n"


def test_listing_leaves_no_group_after_a_set(session_factory) -> None:
    runner = CliRunner()
    assert _set(runner, session_factory, "mid-month: last day").exit_code == 0
    before = _counts(session_factory)

    _list(runner, session_factory)

    assert _counts(session_factory) == before


def _sample_months(output: str) -> list[str]:
    return [ln.split()[0][:7] for ln in output.splitlines()[2:] if ln[:1].isdigit()]


@pytest.mark.parametrize(
    ("rules", "to", "last_row_is_to"),
    [
        ("mid-month: day 25", "2026-10-31", True),
        ("mid-month: workday 25", "2026-10-31", True),
        ("mid-month: last day", "2026-10-31", False),
    ],
)
def test_one_sample_row_per_month_plus_the_to_row(session_factory, monkeypatch, rules, to, last_row_is_to) -> None:
    _pin_today(monkeypatch, date(2026, 11, 20))
    runner = _ledger(session_factory)
    assert _set(runner, session_factory, rules).exit_code == 0

    result = _history(runner, session_factory, "--from", "2026-01-01", "--to", to)

    assert result.exit_code == 0, result.output
    months = _sample_months(result.output)
    samples = months[:-1] if last_row_is_to else months
    assert samples == [f"2026-{m:02d}" for m in range(1, 11)]
    if last_row_is_to:
        last = [ln for ln in result.output.splitlines() if ln[:1].isdigit()][-1]
        assert last.split()[0] == to
        assert last.split()[-1] == "-"


def test_set_and_list_never_touch_prices_or_plugins(session_factory, monkeypatch) -> None:
    def boom(*args, **kwargs):
        raise AssertionError("no price plugin may load")

    monkeypatch.setattr("kohle.app.cli.cli.load_price_plugins", boom)
    runner = CliRunner()
    before = _counts(session_factory)[2]

    assert _set(runner, session_factory, "mid-month: last day").exit_code == 0
    _list(runner, session_factory)

    assert _counts(session_factory)[2] == before


def test_list_states_prints_the_history_oldest_first_and_leaves_no_group(session_factory) -> None:
    with session_factory() as session:
        session.add_all([
            CalendarEntry(effective_from=date(2026, 1, 1), code="DE-NI"),
            CalendarEntry(effective_from=START, code="DE-BY"),
        ])
        session.commit()
    before = _counts(session_factory)

    result = CliRunner().invoke(cli, ["workday-calendar", "list"], obj=session_factory)

    assert result.exit_code == 0, result.output
    assert [ln.split() for ln in result.output.splitlines()] == [
        ["from", "calendar"], ["----------", "----------"], ["start", "DE-BY"], ["2026-01-01", "DE-NI"],
    ]
    assert _counts(session_factory) == before


def test_list_states_on_an_empty_history_points_to_move_state(session_factory) -> None:
    result = CliRunner().invoke(cli, ["workday-calendar", "list"], obj=session_factory)

    assert result.exit_code == 0, result.output
    assert result.output == "No workday calendar recorded; run `kohle-cli workday-calendar set --from start <code>`\n"


def _move(runner: CliRunner, session_factory, *args: str):
    return runner.invoke(cli, ["workday-calendar", "set", *args], obj=session_factory)


def _states(runner: CliRunner, session_factory) -> list[list[str]]:
    result = runner.invoke(cli, ["workday-calendar", "list"], obj=session_factory)
    assert result.exit_code == 0, result.output
    return [ln.split() for ln in result.output.splitlines()[2:]]


def test_move_state_start_then_dated_entries_confirm_and_list(session_factory) -> None:
    runner = CliRunner()

    first = _move(runner, session_factory, "--from", "start", "DE-BY")
    later = _move(runner, session_factory, "--from", "2030-01-01", "DE-NI")

    assert first.output == "Set workday calendar from start to DE-BY\n"
    assert later.output == "Set workday calendar from 2030-01-01 to DE-NI\n"
    assert _states(runner, session_factory) == [["start", "DE-BY"], ["2030-01-01", "DE-NI"]]


def test_repeating_a_date_replaces_it_as_one_audited_update(session_factory) -> None:
    runner = CliRunner()
    assert _move(runner, session_factory, "--from", "2026-01-01", "DE-NI").exit_code == 0
    before = _counts(session_factory)

    result = _move(runner, session_factory, "--from", "2026-01-01", "DE-HH")

    assert result.exit_code == 0, result.output
    assert _states(runner, session_factory) == [["2026-01-01", "DE-HH"]]
    with session_factory() as session:
        op = session.scalars(select(Operation).order_by(Operation.id.desc())).first()
        assert (op.action, op.entity_type) == ("update", "calendar_entries")
    assert _counts(session_factory) == (before[0] + 1, before[1] + 1, before[2])


def test_a_new_date_is_one_audited_create_and_an_identical_repeat_adds_no_group(session_factory) -> None:
    runner = CliRunner()
    before = _counts(session_factory)

    assert _move(runner, session_factory, "--from", "start", "DE-BY").exit_code == 0

    with session_factory() as session:
        op = session.scalars(select(Operation).order_by(Operation.id.desc())).first()
        assert (op.action, op.entity_type) == ("create", "calendar_entries")
    after = _counts(session_factory)
    assert after == (before[0] + 1, before[1] + 1, before[2])
    assert _move(runner, session_factory, "--from", "start", "DE-BY").exit_code == 0
    assert _counts(session_factory) == after


@pytest.mark.parametrize(
    ("args", "code", "bad_part"),
    [
        (["--from", "start", "DE-XX"], 1, "'DE-XX'"),
        (["--from", "start", "de-by"], 1, "'de-by'"),
        (["--from", "start", "BY"], 1, "write DE-BY"),
        (["--from", "2026-13-01", "DE-NI"], 2, "'2026-13-01'"),
        (["--from", "20260101", "DE-NI"], 2, "'20260101'"),
        (["--from", "yesterday", "DE-NI"], 2, "'yesterday'"),
    ],
)
def test_an_invalid_state_or_date_writes_nothing_and_names_the_bad_part(
    session_factory, args, code, bad_part
) -> None:
    runner = CliRunner()
    before = _counts(session_factory)

    result = _move(runner, session_factory, *args)

    assert result.exit_code == code
    assert bad_part in result.output
    if code == 1:
        assert ("write DE-BY" if bad_part == "write DE-BY" else "accepted: DE, DE-BB, DE-BE") in result.output
    else:
        assert "start or a date YYYY-MM-DD" in result.output
    assert _states(runner, session_factory) == []
    assert _counts(session_factory) == before


def test_from_is_required(session_factory) -> None:
    result = _move(CliRunner(), session_factory, "DE-NI")

    assert result.exit_code == 2
    assert "--from" in result.output


def test_a_dated_move_alters_only_samples_from_its_date(session_factory, monkeypatch) -> None:
    _pin_today(monkeypatch, date(2028, 11, 20))
    runner = _paid_ledger(session_factory)
    args = ["--from", "2025-10-01", "--to", "2028-10-31", "--role", "salary"]

    def salary_days() -> list[str]:
        out = _history(runner, session_factory, *args).output
        return [ln.split()[0] for ln in out.splitlines()[2:] if ln.split()[-1] == "salary" and ln.split()[0][5:7] == "10"]

    assert salary_days() == ["2025-10-31", "2026-10-30", "2027-10-29", "2028-10-31"]
    assert _move(runner, session_factory, "--from", "2026-01-01", "DE-NI").exit_code == 0

    assert salary_days() == ["2025-10-31", "2026-10-30", "2027-10-29", "2028-10-30"]


def test_move_state_never_touches_prices_or_plugins(session_factory, monkeypatch) -> None:
    def boom(*args, **kwargs):
        raise AssertionError("no price plugin may load")

    monkeypatch.setattr("kohle.app.cli.cli.load_price_plugins", boom)
    runner = CliRunner()
    before = _counts(session_factory)[2]

    assert _move(runner, session_factory, "--from", "start", "DE-BY").exit_code == 0

    assert _counts(session_factory)[2] == before


def test_there_is_no_way_to_remove_an_entry(session_factory) -> None:
    result = _move(CliRunner(), session_factory, "--from", "start", "--delete")

    assert result.exit_code == 2


def test_a_to_after_today_is_refused_with_its_exact_text(session_factory, monkeypatch) -> None:
    _pin_today(monkeypatch, date(2026, 11, 20))

    result = _history(CliRunner(), session_factory, "--to", "2026-11-21")

    assert result.exit_code == 2
    assert result.output.splitlines()[-1] == "Error: Invalid value for --to: 2026-11-21 is after today"


def test_a_from_after_the_to_is_refused_with_its_exact_text(session_factory, monkeypatch) -> None:
    _pin_today(monkeypatch, date(2026, 11, 20))

    result = _history(CliRunner(), session_factory, "--from", "2026-11-10", "--to", "2026-11-09")

    assert result.exit_code == 2
    assert result.output.splitlines()[-1] == (
        "Error: Invalid value for --from: 2026-11-10 is after the last date 2026-11-09"
    )
