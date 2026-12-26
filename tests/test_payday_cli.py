"""The payday command group (issue 185). Design §7.4, §13."""

import pytest
from click.testing import CliRunner
from sqlalchemy import func, select

from kohle.app.cli.cli import cli
from kohle.domain.models import OperationGroup, PaydayEntry


def _invoke(session_factory, *args: str):
    return CliRunner().invoke(cli, ["payday", *args], obj=session_factory)


def _group_count(session_factory) -> int:
    with session_factory() as s:
        return s.scalar(select(func.count(OperationGroup.id)))


def test_set_from_start_prints_the_confirmation(session_factory) -> None:
    result = _invoke(session_factory, "set", "--from", "start", "last workday")

    assert result.exit_code == 0, result.output
    assert result.output == "Set payday from start: last workday\n"


def test_set_with_a_date_and_an_employer_prints_both(session_factory) -> None:
    result = _invoke(session_factory, "set", "--from", "2027-02-01", "last thu", "--employer", "Acme GmbH")

    assert result.exit_code == 0, result.output
    assert result.output == "Set payday from 2027-02-01: last thu, employer Acme GmbH\n"


def test_set_accepts_the_second_last_weekday(session_factory) -> None:
    result = _invoke(session_factory, "set", "--from", "start", "2nd last thu")

    assert result.exit_code == 0, result.output
    assert result.output == "Set payday from start: 2nd last thu\n"


def test_list_shows_the_history_oldest_first_with_start_and_dashes(session_factory) -> None:
    _invoke(session_factory, "set", "--from", "2027-02-01", "last thu", "--employer", "Acme GmbH")
    _invoke(session_factory, "set", "--from", "start", "last workday")

    result = _invoke(session_factory, "list")

    assert result.exit_code == 0, result.output
    lines = result.output.splitlines()
    assert lines[0].split() == ["from", "rule", "employer"]
    assert [ln.split("  ", 1)[0] for ln in lines[2:]] == ["start", "2027-02-01"]
    assert "last workday" in lines[2] and lines[2].rstrip().endswith("-")
    assert "last thu" in lines[3] and lines[3].rstrip().endswith("Acme GmbH")


def test_an_empty_list_names_the_command_that_sets_it(session_factory) -> None:
    result = _invoke(session_factory, "list")

    assert result.exit_code == 0
    assert result.output == 'No payday recorded; run `kohle-cli payday set --from start "<rule>"`\n'


def test_a_second_set_on_a_date_replaces_it_and_clears_an_omitted_employer(session_factory) -> None:
    _invoke(session_factory, "set", "--from", "start", "last workday", "--employer", "Acme GmbH")
    _invoke(session_factory, "set", "--from", "start", "last thu")

    rows = _invoke(session_factory, "list").output.splitlines()[2:]

    assert len(rows) == 1
    assert "last thu" in rows[0] and rows[0].rstrip().endswith("-")


@pytest.mark.parametrize("args", [["set", "last workday"], ["set", "--from", "soon", "last workday"], ["set", "--from", "start"]])
def test_a_missing_or_bad_from_is_a_usage_error_before_any_session_opens(args: list[str]) -> None:
    def no_session():
        raise AssertionError("a usage error must not open a session")

    result = CliRunner().invoke(cli, ["payday", *args], obj=no_session)

    assert result.exit_code == 2


def test_a_bad_rule_exits_1_and_writes_nothing(session_factory) -> None:
    result = _invoke(session_factory, "set", "--from", "start", "fortnightly")

    assert result.exit_code == 1
    assert result.output.startswith("Error: invalid rule 'fortnightly'; expected one of: day N, ")
    assert _group_count(session_factory) == 0
    with session_factory() as s:
        assert s.scalar(select(func.count(PaydayEntry.id))) == 0


def test_payday_is_not_a_payday_rule(session_factory) -> None:
    result = _invoke(session_factory, "set", "--from", "start", "payday")

    assert result.exit_code == 1
    assert "invalid rule 'payday'" in result.output
    assert _group_count(session_factory) == 0


def test_a_write_is_one_group_that_undo_and_redo_revert(session_factory) -> None:
    _invoke(session_factory, "set", "--from", "start", "last workday")

    assert CliRunner().invoke(cli, ["undo"], obj=session_factory).exit_code == 0
    assert _invoke(session_factory, "list").output.startswith("No payday recorded")
    assert CliRunner().invoke(cli, ["redo"], obj=session_factory).exit_code == 0
    assert "last workday" in _invoke(session_factory, "list").output
    history = CliRunner().invoke(cli, ["history"], obj=session_factory).output
    assert "payday set start last workday" in history


def test_the_group_and_set_help(session_factory) -> None:
    group = CliRunner().invoke(cli, ["payday", "--help"])
    set_help = CliRunner().invoke(cli, ["payday", "set", "--help"])

    assert "Payday: the dated rule your pay follows." in group.output
    assert "start or YYYY-MM-DD" in " ".join(set_help.output.split())
    assert "--employer" in set_help.output
