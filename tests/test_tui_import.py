"""Import form.

Issue 157."""

import pytest


def test_import_writes_what_the_cli_writes() -> None:
    # TODO: same entries, one group
    pytest.skip("scaffold")


def test_each_import_failure_writes_nothing() -> None:
    # TODO: plugin error, unreadable file, unknown account, validation failure
    pytest.skip("scaffold")


def test_import_refused_on_a_reader_device() -> None:
    # TODO: `DeviceIsReader`, no use case runs
    pytest.skip("scaffold")
