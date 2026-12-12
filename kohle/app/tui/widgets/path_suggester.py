import os
from pathlib import Path

from textual.suggester import Suggester


class PathSuggester(Suggester):
    """A directory is suggested with a trailing `/`, so the next press of
    `right` goes on into it."""

    def __init__(self) -> None:
        # The directory changes between keystrokes, so nothing is cached.
        super().__init__(use_cache=False, case_sensitive=True)

    async def get_suggestion(self, value: str) -> str | None:
        folder = value[: value.rfind("/") + 1]
        prefix = value[len(folder) :]
        directory = Path(os.path.expanduser(folder or "."))
        try:
            names = sorted(os.listdir(directory))
        except OSError:
            return None
        for name in names:
            if name.startswith(prefix) and (prefix.startswith(".") or not name.startswith(".")):
                return folder + name + ("/" if (directory / name).is_dir() else "")
        return None
