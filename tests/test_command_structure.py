"""Permanent guards on the command tree.

Design: dev/design/cli-command-naming.md §3, §6.2, §8.1.
"""

import re

import click
import markdown
import pytest
from click.testing import CliRunner

from kohle.app.cli.cli import cli
from tests.cli_tree import ROOT, group_paths, leaf_commands, quote_scope, walk


def _help(*words: str, squash: bool = False) -> str:
    result = CliRunner().invoke(cli, [*words, "--help"])
    assert result.exit_code == 0, result.output
    # Click may wrap a line at the hyphen in `kohle-cli`.
    return re.sub(r"- ", "-", " ".join(result.output.split())) if squash else result.output


def _row(output: str, command: str) -> str:
    return next(line for line in output.splitlines() if line.strip().startswith(f"{command} "))


def test_every_group_has_a_section_in_the_reference() -> None:
    page = markdown.Markdown(extensions=["attr_list", "mkdocs-click"])
    html = page.convert((ROOT / "docs" / "reference.md").read_text())
    ids = set(re.findall(r'<h\d[^>]* id="([^"]+)"', html))

    missing = [path for path in group_paths() if "kohle-cli-" + path.replace(" ", "-") not in ids]

    assert group_paths()
    assert missing == []


def test_the_reference_anchors_full_command_paths() -> None:
    assert "  - attr_list\n" in (ROOT / "docs" / "mkdocs.yml").read_text()


def test_top_level_is_the_everyday_verbs_and_the_groups() -> None:
    verbs = {name for name, command in cli.commands.items() if not isinstance(command, click.Group)}

    assert verbs == {
        "init",
        "migrate",
        "snapshot",
        "import",
        "record",
        "record-split",
        "undo",
        "redo",
        "history",
    }
    top = _help()
    for name in cli.commands:
        assert _row(top, name)


def test_config_and_setting_help_say_which_is_which() -> None:
    top = _help()
    assert "config.toml" in _row(top, "config")
    assert "ledger" in _row(top, "setting")

    config = _help("config", squash=True)
    assert "config.toml" in config
    assert "kohle-cli setting" in config
    setting = _help("setting", squash=True)
    assert "ledger" in setting
    assert "kohle-cli config" in setting


@pytest.mark.parametrize("path", group_paths())
def test_every_group_help_lists_its_commands(path: str) -> None:
    group, _ = walk(path.split())
    assert isinstance(group, click.Group)

    output = _help(*path.split())

    for name in group.commands:
        assert _row(output, name)


def test_help_works_at_every_level_without_config_or_ledger(write_config, tmp_path) -> None:
    paths = ["", *group_paths(), *leaf_commands()]
    for config in ('ledger.mode = "Reader"\n', ""):
        write_config(config)
        for path in paths:
            result = CliRunner().invoke(cli, [*path.split(), "--help"])
            assert result.exit_code == 0, (path, result.output)
    assert not (tmp_path / "no-ledger").exists()


_QUOTE = re.compile(r"kohle-cli((?: [a-z][a-z0-9-]*)+)")


def _unresolved(words: list[str]) -> bool:
    node, used = walk(words)
    return used == 0 or (isinstance(node, click.Group) and used < len(words))


def test_quoted_invocations_resolve() -> None:
    bad = []
    for file in quote_scope():
        text = file.read_text().replace('"${cli[@]}"', "kohle-cli")
        for match in _QUOTE.finditer(text):
            if _unresolved(match.group(1).split()):
                line = text.count("\n", 0, match.start()) + 1
                bad.append(f"{file.relative_to(ROOT)}:{line}: kohle-cli{match.group(1)}")

    assert bad == []


def test_the_payday_group_is_in_the_reference_and_the_names_table() -> None:
    assert "payday" in group_paths()
    assert {"set", "list", "dates"} <= {path.split()[1] for path in leaf_commands() if path.startswith("payday ")}
    assert "| `payday` |" in (ROOT / "dev" / "docs" / "command-names.md").read_text()
