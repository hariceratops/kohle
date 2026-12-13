"""Temporary: removed with the old-name hints at the January rollout.

Design: dev/design/cli-command-naming.md §4.4, §8.2.
"""

import re

import click
import pytest
from click.testing import CliRunner

from kohle.app.cli.cli import REMOVED_COMMANDS, RENAMED_COMMANDS, cli
from tests.cli_tree import ROOT, leaf_commands, quote_scope, walk

pytestmark = pytest.mark.old_command_names

SPEC = ROOT / "dev" / "specs" / "cli-command-naming.md"
_ROW = re.compile(r"^\| `([a-z-]+)` \| (.+?) \|$", re.MULTILINE)
_REMOVED_CELL = re.compile(r"removed \(use `(.+)`\)")

_ALL = {**RENAMED_COMMANDS, **REMOVED_COMMANDS}


def _spec_rows() -> dict[str, str]:
    text = SPEC.read_text()
    mapping = text[text.index("### Mapping") : text.index("## Non-Goals")]
    return dict(_ROW.findall(mapping))


def _hint(old: str) -> str:
    if old in RENAMED_COMMANDS:
        return f"Error: `{old}` was renamed to `kohle-cli {RENAMED_COMMANDS[old]}`\n"
    return f"Error: `{old}` was removed; use `kohle-cli {REMOVED_COMMANDS[old]}`\n"


@pytest.mark.parametrize("old", sorted(_ALL))
def test_every_old_name_fails_naming_its_replacement(old: str, write_config) -> None:
    write_config("this is not toml\n")

    result = CliRunner().invoke(cli, [old, "x", "--yes"])

    assert result.exit_code == 1
    assert result.output == _hint(old)


@pytest.mark.parametrize("old", sorted(_ALL))
def test_a_hint_points_at_a_working_command(old: str) -> None:
    words = []
    for word in _ALL[old].split():
        if not re.fullmatch(r"[a-z][a-z-]*", word):
            break
        words.append(word)
    _, used = walk(words)
    assert used == len(words)

    result = CliRunner().invoke(cli, [*words, "--help"], prog_name="kohle-cli")

    assert result.exit_code == 0
    assert result.output.startswith(f"Usage: kohle-cli {' '.join(words)}")


def test_no_old_name_is_a_current_command() -> None:
    assert set(_ALL).isdisjoint(cli.commands)
    assert not set(RENAMED_COMMANDS) & set(REMOVED_COMMANDS)


def test_hint_table_is_a_subset_of_the_spec_mapping() -> None:
    rows = _spec_rows()

    for old, new in RENAMED_COMMANDS.items():
        assert rows[old].replace("`", "") == new
    for old, new in REMOVED_COMMANDS.items():
        removed = _REMOVED_CELL.fullmatch(rows[old])
        assert removed is not None
        assert removed.group(1) == new


def test_every_spec_mapping_row_is_kept_or_hinted() -> None:
    rows = _spec_rows()

    assert len(rows) == 59
    for old, cell in rows.items():
        if cell.replace("`", "") == old:
            assert isinstance(cli.commands.get(old), click.Command)
            assert not isinstance(cli.commands[old], click.Group)
        else:
            assert (old in RENAMED_COMMANDS) != (old in REMOVED_COMMANDS), old
    assert set(_ALL) <= set(rows)


def _sweep_files():
    return [
        *quote_scope(),
        *sorted((ROOT / "tests").rglob("*.py")),
        *sorted((ROOT / "tests" / "fixtures").glob("*.txt")),
    ]


def _current_names() -> set[str]:
    return set(cli.commands) | {path.split()[-1] for path in leaf_commands()}


@pytest.mark.parametrize("old", sorted(_ALL))
def test_no_old_name_remains_outside_the_hint_table(old: str) -> None:
    name = re.escape(old)
    patterns = [
        re.compile(rf"`{name}[ `]"),
        re.compile(rf"kohle-cli {name}(?![\w-])"),
        re.compile(rf"^\$ {name}(?![\w-])", re.MULTILINE),
    ]
    if "-" in old and old not in _current_names():
        patterns.append(re.compile(rf"(?<![\w-]){name}(?![\w-])"))
    exempt = f'"{old}": '

    found = []
    for file in _sweep_files():
        text = file.read_text().replace(exempt, "")
        for pattern in patterns:
            for match in pattern.finditer(text):
                line = text.count("\n", 0, match.start()) + 1
                found.append(f"{file.relative_to(ROOT)}:{line}")

    assert found == []
