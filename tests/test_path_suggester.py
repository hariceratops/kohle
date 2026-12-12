import asyncio
from pathlib import Path

import pytest

from kohle.app.tui.widgets.path_suggester import PathSuggester


def _suggest(value: str) -> str | None:
    return asyncio.run(PathSuggester().get_suggestion(value))


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    for name in ("march.csv", "may.csv", ".hidden.csv"):
        (tmp_path / name).write_text("")
    (tmp_path / "archive").mkdir()
    return tmp_path


def test_completes_to_the_first_entry_by_name(folder: Path) -> None:
    assert _suggest(f"{folder}/ma") == f"{folder}/march.csv"
    assert _suggest(f"{folder}/may") == f"{folder}/may.csv"


def test_a_directory_ends_in_a_slash_so_the_next_press_goes_in(folder: Path) -> None:
    assert _suggest(f"{folder}/arc") == f"{folder}/archive/"


def test_an_empty_name_suggests_the_first_visible_entry(folder: Path) -> None:
    assert _suggest(f"{folder}/") == f"{folder}/archive/"


def test_hidden_entries_need_a_dot_to_show(folder: Path) -> None:
    assert _suggest(f"{folder}/.h") == f"{folder}/.hidden.csv"
    assert all(".hidden" not in (_suggest(f"{folder}/{prefix}") or "") for prefix in ("", "a", "m"))


def test_nothing_matches_and_a_missing_folder_suggest_nothing(folder: Path) -> None:
    assert _suggest(f"{folder}/zz") is None
    assert _suggest(f"{folder}/nowhere/a") is None


def test_a_tilde_is_expanded_to_look_but_kept_as_typed(folder: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOME", str(folder))

    assert _suggest("~/ma") == "~/march.csv"


def test_a_bare_name_is_looked_up_in_the_working_directory(folder: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(folder)

    assert _suggest("may") == "may.csv"
