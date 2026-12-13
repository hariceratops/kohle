"""Walks the Click command tree, which is nested since cli-command-naming.

Design: dev/design/cli-command-naming.md §9.3.
"""

from pathlib import Path

import click

from kohle.app.cli.cli import cli


def leaf_commands(group: click.Group = cli) -> dict[str, click.Command]:
    leaves: dict[str, click.Command] = {}
    for name, command in group.commands.items():
        if isinstance(command, click.Group):
            leaves.update({f"{name} {path}": leaf for path, leaf in leaf_commands(command).items()})
        else:
            leaves[name] = command
    return leaves


def group_paths(group: click.Group = cli) -> list[str]:
    paths: list[str] = []
    for name, command in group.commands.items():
        if isinstance(command, click.Group):
            paths.append(name)
            paths.extend(f"{name} {path}" for path in group_paths(command))
    return paths


def walk(words: list[str]) -> tuple[click.Command, int]:
    """The deepest command the leading words name, and how many words it used."""
    node: click.Command = cli
    used = 0
    for word in words:
        if not isinstance(node, click.Group) or word not in node.commands:
            break
        node = node.commands[word]
        used += 1
    return node, used


def command_path(args: list[str]) -> str:
    """The command words at the front of an argv: `["account", "add", "X"]` is `account add`."""
    return " ".join(args[: walk(args)[1]])


ROOT = Path(__file__).resolve().parent.parent


def quote_scope() -> list[Path]:
    """Every file whose `kohle-cli …` quotes must name a real command."""
    files = [
        *sorted((ROOT / "kohle").rglob("*.py")),
        *sorted((ROOT / "docs").rglob("*.md")),
        *sorted((ROOT / "docs" / "demo").glob("*.tape")),
        ROOT / "README.md",
        ROOT / "AGENTS.md",
        *sorted((ROOT / "dev" / "docs").glob("*.md")),
        ROOT / "dev" / "beta-sandbox.sh",
    ]
    return files
