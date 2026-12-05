"""Comparing a command-script oracle with today's output."""


def without_list_operations(transcript: str) -> list[str]:
    """The transcript's blocks except `list-operations`, whose output
    undo-delete-edit changes. The captured fixtures stay as they are: they
    cannot be recaptured."""
    blocks = transcript.rstrip("\n").split("\n$ ")
    return [b.rstrip("\n") for b in blocks if b.removeprefix("$ ").partition("\n")[0] != "list-operations"]
