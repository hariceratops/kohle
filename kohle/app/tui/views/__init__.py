from collections.abc import Callable
from typing import TYPE_CHECKING, Any, ClassVar, cast

from sqlalchemy.orm import Session
from textual.containers import Vertical

if TYPE_CHECKING:
    from kohle.app.tui.tui import KohleApp


class View(Vertical):
    """One screen of the shell. `reload` is what the shell calls when the view
    is shown, on refresh and after a write; it loads only through
    `KohleApp.read`, once per call."""

    # The functions declaring this view's tables, for the structural test.
    TABLES: ClassVar[tuple[Callable[..., Any], ...]] = ()

    # The palette entries for this view's toggles: (title, help, action), each
    # an `action_` method bound to a footer key of the view.
    COMMANDS: ClassVar[tuple[tuple[str, str, str], ...]] = ()

    def __init__(self, make_session: Callable[[], Session]) -> None:
        super().__init__()
        self.make_session = make_session

    @property
    def kohle(self) -> "KohleApp":
        return cast("KohleApp", self.app)

    def reload(self) -> None:
        raise NotImplementedError

    def focus_table(self) -> None:
        raise NotImplementedError
