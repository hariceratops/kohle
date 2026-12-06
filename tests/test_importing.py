"""`kohle/app/importing.py`, shared by both frontends.

Design §8.2, issue 157."""

import pytest


def test_unknown_plugin_is_refused() -> None:
    # TODO: unknown plugin
    pytest.skip("scaffold")


def test_plugin_error_makes_no_session() -> None:
    # TODO: plugin error before any session is made
    pytest.skip("scaffold")


def test_success_through_a_fake_plugin() -> None:
    # TODO: entries imported through a fake plugin
    pytest.skip("scaffold")
