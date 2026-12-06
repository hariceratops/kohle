from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Edited[V]:
    """What an edit left in its field. `before == after` means the call changed
    nothing: it wrote nothing and left no group."""

    before: V
    after: V

    @property
    def changed(self) -> bool:
        return self.before != self.after
