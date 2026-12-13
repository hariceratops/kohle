"""Permanent guards on the command tree.

Design: dev/design/cli-command-naming.md §3, §6.2, §8.1.
"""

import pytest


@pytest.mark.skip(reason="TODO issue 175: every group has a heading in the rendered reference")
def test_every_group_has_a_section_in_the_reference() -> None:
    # TODO 175: render docs/reference.md with attr_list + mkdocs-click, check a heading id per group.
    ...


@pytest.mark.skip(reason="TODO issue 175: config and setting help text")
def test_config_and_setting_help_say_which_is_which() -> None:
    # TODO 175: top-level and per-group --help name config.toml and the ledger.
    ...


@pytest.mark.skip(reason="TODO issue 175: --help works with a bad config or no ledger")
def test_help_works_at_every_level_without_config_or_ledger() -> None:
    # TODO 175: walk the command tree; bad config file, then no ledger.
    ...


@pytest.mark.skip(reason="TODO issue 175: quoted invocations resolve")
def test_quoted_invocations_resolve() -> None:
    # TODO 175: every `kohle-cli <words>` in kohle/, docs/, README, AGENTS.md, tapes,
    # dev/docs and dev/beta-sandbox.sh resolves against the real command tree (design §8.1).
    ...
