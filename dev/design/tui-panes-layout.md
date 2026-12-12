# Design: TUI panes layout

Spec: `dev/specs/tui-panes-layout-spec.md` (frozen, revised 2026-12-12; not yet
committed when this was written).
Issues: `dev/issues/168`–`174`.

Precedents, cited by short name:

- **TW**: `dev/design/tui-wiring.md` (the shell, `KohleApp.read` / `write`, the
  table layer, the structural guards of its §8.3)
- **TG**: `dev/design/tui-graphs.md` (`ranges.py`, `typed_range`, the
  `*_range` functions in `parsing.py`, `View.COMMANDS`, `ContentSwitcher` in
  views, the chart widgets)

Layering per `AGENTS.md` stays `app -> use_cases -> services ->
infrastructure/domain`. The TUI never opens a `UnitOfWork`; every read and
write is one use-case call through `KohleApp.read` or `KohleApp.write`.

**Upstream state this design assumes.**

- The spec's precondition holds: the `tui-shell-ux` work (the hidden Statement
  tab, the Import dialog, the tab order, the signed quantity) is commit
  `3073e44`, already in this branch's history.
- The brief `dev/inbox/tui-panes-layout.md` and its sketch stay where they are.
- Issues 168–174 are not edited here. Where this design moves a criterion
  between slices, §12 says so as a gap for the user to accept or reject.
- Where the spec or the issues are silent or ambiguous, §12 lists the point
  and what this design assumes. Nothing there is decided silently.

**What this design changes in existing code, flagged.** Each line keeps the
behaviour the spec keeps; the reason column says why the code moves.

| Existing piece | Change | Why | Slice |
|---|---|---|---|
| `Shell.compose`'s `TabbedContent`, `TabPane`s and `Footer` | replaced by one `ContentSwitcher` holding the views; no footer | No tab bar and no footer (spec). `ContentSwitcher` is what `TabbedContent` wraps, and the views already use it (TG). | 168 |
| `Shell.on_tabbed_content_tab_activated`, `_tabs`, `action_tab`, the `h,left` / `l,right` shell bindings, `on_mount`'s `hide_tab` | deleted; `show_view` and `action_back` switch, reload and focus directly | The tab event was the only thing that reloaded on show. Switching synchronously also removes TG §14 (164)'s "find the view by id because `_current` lags". | 168 |
| The palette's `Keys` entry | ours, opening the help popup; Textual's `HelpPanel` is no longer offered | Spec: `Keys` opens the same popup as `?`. | 168 |
| `KohleApp.check_action` | the palette is also off while any popup screen is up | Spec: the palette does not act while a picker, the calendar or the help is open. | 168 |
| `StatementView` (a hidden view) | becomes `StatementPane`, a `Vertical` in `statement.py` that `AccountsView` composes; `open_statement` and the `statement` `VIEWS` entry go | No standalone Statement view; its content lives in the Accounts right pane (spec). | 169 |
| `TableEditor`'s `h,left` collapse, `l,right` expand, `enter` → `RowChosen` | deleted; `enter` toggles collapse in a tree | `h` / `l` now move between panes; `enter` collapses (A4). `RowChosen` had one handler, the one that opened the statement. | 169 |
| `TableEditor` | posts `Highlighted(key)` whenever the row under the cursor changes | The right pane follows the cursor (§4.4). | 169 |
| `TableEditor`'s cursor style | `reverse` when the grid has focus, `reverse dim` when not, in every table | Focus is visible without colour (spec, §4.3). | 169 |
| `accounts_table` | columns `account` and `IBAN` only; the `parent_id` editor stays, reached by `m` | A5. | 170 |
| `TableControllerBuilder.build`'s editor check | an editor on a column that is not shown is allowed when it has `choices` | `m` opens the parent picker the `parent` cell opened, through the same editor path (§4.7). | 170 |
| `_period_lines`' inline `start >= end` check | moved into `period_range` beside it, which `_period_lines` calls | The Accounts pane must refuse before it queries, with the same rule and message (§5.1). | 171 |
| Each range view's `on_range_bar_applied` chain | the chain becomes a named `check_range(start, end)` method, passed to `RangeBar` | Each view states its limits once; the refusal and the calendar's dimming both call it (§5). | 171, 172 |
| `RangeBar` | `Applied` carries the field; `refuse()` marks a field red; `show()` clears it; `RangeBar(check_range)` opens the calendar on `down` | §5.3, §6. | 171, 172 |
| `StatementView`'s "a refused range empties the table" | gone: a refused range queries nothing and keeps the lines | Spec, *Calendar*: a refused range keeps the last good one. | 171 |

---

## 1. Summary of the shape

| Concern | Decision | § |
|---|---|---|
| Choosing a view | `Shell` holds the five views in one `ContentSwitcher` (`#views`). `show_view(id)` pushes the back stack, switches, updates the header, reloads and focuses, all synchronously. The palette and `1`–`5` call it. | 2 |
| Header | `kohle  <View>  <ledger path>  READER`, the view name bold. | 2.3 |
| Help | `?` (and the palette's `Keys`) push `HelpPopup`, a modal listing the Shell's `active_bindings` at that moment, grouped Everywhere / the view / Calendar. Built on `Screen.active_bindings`, not on Textual's `KeyPanel`. | 3 |
| Accounts layout | `Horizontal`: the tree `TableEditor` (40 %) and `StatementPane` (the rest, behind a `│` rule). | 4.1 |
| Pane keys | `h` / `left` and `l` / `right` on `AccountsView` focus the left or right table. The table layer no longer binds them. An open input, filter or picker consumes them first, by Textual's own key routing. | 4.2 |
| Focus visibility | Every grid's cursor is `reverse` when focused and `reverse dim` when not. | 4.3 |
| Following the cursor | `TableEditor.Highlighted` restarts a 0.15 s one-shot timer; when it fires the right pane loads whatever row is under the cursor *then*. `reload()` loads at once and stops the timer. | 4.4 |
| `enter` collapse | `TableEditor` `enter` toggles the cursor row's collapsed state in a tree, reusing `collapsed` and `_refresh`. | 4.6 |
| `m` move | `TableEditor.edit_column("parent_id", "parent")` opens the existing `MoveAccount` column editor's picker, through the same state machine, reader refusal and `write`. | 4.7 |
| Range limits | Each view's `check_range(start_text, end_text) -> Result[range, error]` is the one statement. Applying calls it; the calendar calls it per day. Accounts' composes `parse_date` and the new `period_range` (the rule `_period_lines` uses); the other three compose `typed_range` and their `parsing.py` function. | 5 |
| Refused range | Nothing is queried; the view keeps its range and content; `RangeBar.refuse` marks the field red (`ansi_red`, the existing red) and shows the view's message. `RangeBar.show()` clears the mark. | 5.3 |
| Calendar | `CalendarPopup`, a transparent `ModalScreen` placed under (or over) its field, drawing a Monday-first month with Rich `Text`. A day is dim when the view's `check_range` refuses it. `enter` on an allowed day is exactly "type it and press `enter`". | 6 |
| Concurrency | Single-threaded on Textual's loop, unchanged. The follow timer fires between messages on the same loop. | 10 |
| Dependencies, migrations, use cases | None new. | – |

**New files**

| File | Contents | Slice |
|---|---|---|
| `kohle/app/tui/help.py` | `keymap`, `calendar_keys`, `HelpPopup` | 168 |
| `kohle/app/tui/widgets/date_picker.py` | `shift_months`, `month_lines`, `place`, `CalendarPopup` (not `calendar.py`, which would shadow the standard library module it imports) | 172 |
| `tests/test_tui_help.py` | §8 | 168 |
| `tests/test_tui_accounts_panes.py` | §8 | 169, 170 |
| `tests/test_tui_refused_ranges.py` | §8 | 171 |
| `tests/test_date_picker.py`, `tests/test_tui_calendar.py` | §8 | 172, 173 |
| `tests/test_tui_panes_guarantees.py` | §8 | 174 |

`tests/test_tui_statement.py` is renamed `tests/test_tui_account_lines.py` in
169: its tests become the right pane's (§11).

**Changed:**

- `kohle/app/tui/tui.py` (shell, `VIEWS`, header, palette, help key, palette
  gating);
- `kohle/app/tui/views/__init__.py` (docstring: a reload reads once per pane);
- `kohle/app/tui/views/accounts.py`, `views/statement.py` (the two panes);
- `views/budget.py`, `views/spending.py`, `views/net_worth.py`
  (`check_range`, `RangeBar(check_range)`, `bar.refuse`);
- `kohle/app/tui/widgets/range_bar.py`;
- `kohle/app/tui/widgets/table_editor/table_editor.py`, `table_controller.py`,
  `table_editor_build_errors.py`;
- `kohle/use_cases/journal.py` (`period_range`);
- the tests of §11, `tests/tui_helpers.py`;
- `docs/tui.md`, `docs/demo/tui.tape`, `docs/demo/tui.gif`, `AGENTS.md`.

**The existing patterns this follows.**

- **One action, one use-case call through `read` or `write`** (TW §2.4). The
  right pane's load is one `QueryAccountStatement`; `m` is one `MoveAccount`
  through the column-editor path, exactly as `e` on the `parent` cell was.
- **Results are chained, never opened, outside the allow-list** (TW §8.3). The
  range check is consumed by handlers (`map` / `map_err`), including in the
  calendar's dimming (§5.4). The allow-list is unchanged.
- **Registries that tests iterate**: `VIEWS` (palette, digits, help titles,
  `TABLES`), the read and write sets, `WRITE_DRIVERS`. `AccountsView.TABLES`
  gains `statement_table`; `MoveAccount`'s driver changes from `e` to `m`.
- **Modal popups for anything that takes the keyboard**: `FuzzyPicker` and
  `ImportDialog` are `ModalScreen`s; the calendar and the help follow them, so
  the view's and the shell's keys are out of the binding chain by construction.
- **Shared parsing in `kohle/app/`, shared rules next to their use case**:
  `typed_range` and the `*_range` functions are reused unchanged;
  `period_range` sits beside `_period_lines` because `use_cases` cannot import
  `app`.

---

## 2. The shell (issue 168)

### 2.1 Composition

```python
VIEWS: tuple[tuple[str, str, str, type[View]], ...] = (     # the key is no longer optional after 169
    ("accounts", "Accounts", "1", AccountsView),
    ("net-worth", "Net worth", "2", NetWorthView),
    ("spending", "Spending", "3", SpendingView),
    ("budget", "Budget", "4", BudgetView),
    ("history", "History", "5", HistoryView),
)

class Shell(Screen):
    def compose(self) -> ComposeResult:
        yield Static(self._header(), id="header")
        with ContentSwitcher(initial=self._current, id="views"):
            for view_id, _, _, view in VIEWS:
                widget = view(self.kohle.make_session)
                widget.id = view_id
                yield widget
        yield self.status_bar
```

- **`ContentSwitcher`, not `TabbedContent` with the tabs hidden.** The views
  already switch panes with it (TG §4.1, §6.1). Hiding `Tabs` would leave the
  asynchronous `TabActivated` round trip as the only reload trigger, which is
  what forced TG §14 (164)'s lookup by id. Direct switching keeps "a view
  reloads when shown" in one synchronous method.
- **The views keep their state while hidden**: `ContentSwitcher` only sets
  `display`, so ranges, modes, drill paths, filters, collapsed sets and cursors
  survive (TW §2.5), as they did inside tab panes.
- **No padding around the views.** The tab pane gave every view two cells of
  horizontal inset; without it a chart's region is the terminal's width. Tests
  that resized "width + 2" recompute (§11, 168).
- **In 168 the Statement view is still a sixth child**, keyless, reached by
  `open_statement` (now `show_view("statement")`). 169 removes it, so 168
  stands alone.

### 2.2 Switching, back and reload

```python
def show_view(self, view_id: str) -> None:
    if view_id == self._current:
        return
    self._back.append(self._current)
    self._show(view_id)

def _show(self, view_id: str) -> None:
    self._current = view_id
    self.query_one("#views", ContentSwitcher).current = view_id
    self.query_one("#header", Static).update(self._header())
    self.reload_current()
    self.current_view().focus_table()

def on_mount(self) -> None:
    self._show(self._current)

def action_back(self) -> None:
    self._show(self._back.pop())
```

- **Showing the view you are on is a no-op**, as selecting the active tab was
  (§12 G16). `r` reloads it.
- **`escape` (`back`) is disabled by `check_action` when the stack is empty.**
  The key then falls through to nothing, so it still does nothing on the first
  view, and the help does not list a Back that goes nowhere. On Spending the
  view's own `escape` (`up`) is nearer and wins while drilled, unchanged (TG
  §5.3).
- **`run_view_command(view_id, action)`** keeps its shape: `show_view`, then
  the view's `action_<action>()`. The view is now current when the action runs.
- **`on_mount` reloads the first view.** `on_mount` runs after `compose`'s
  children are mounted, the same assumption `ImportDialog.on_mount` makes. If
  a nested view is found unmounted there, defer with `call_after_refresh`.

### 2.3 Header

`Text.assemble("kohle  ", (title, "bold"), "  ", str(ledger))`, then
`"  READER"` in `bold reverse` on a reader device, as today (§12 G25, G27). The title is the
`VIEWS` title of `_current`. One line; a long path is clipped by the `Static`.

### 2.4 Keys, gating and the palette

| Binding | Action | Change |
|---|---|---|
| `1`–`5` | `view('<id>')` | unchanged |
| `i` | `import` | unchanged |
| `h,left`, `l,right` | – | **removed** (A6 moves them to Accounts' panes) |
| `r`, `u`, `ctrl+r`, `q`, `colon` | as today | unchanged |
| `escape` | `back` | now disabled on an empty stack |
| `question_mark` | `help` | **new** (A8), description `Keys` |

- `_GLOBAL_ACTIONS = {"view", "refresh", "back", "undo", "redo", "import",
  "help"}`: none acts while a table is busy (input, filter or picker open),
  as today. `?` is printable, so an `Input` consumes it anyway; the gate covers
  the palette's route.
- **`KohleApp.check_action`**: `command_palette` is off while
  `self.shell.busy` **or `self.screen is not self.shell`**. That covers the
  calendar, the help, the picker and the Import dialog. Until now `ctrl+p`
  could open the palette over the Import dialog (§12 G21).
- **`get_system_commands`**: the five views (`Show <title>`), `Import
  statement`, each view's `COMMANDS`, `Undo`, `Redo`, `Refresh`, then **`Keys`
  → `self.shell.action_help`**, then Textual's `Quit` only. Theme, Screenshot
  and Textual's `Keys` (the side `HelpPanel`) are not offered.
- **Fuzzy matching is Textual's.** `networth` scores equally on `Net worth`,
  `Net worth chart`, `Net worth table` and `Net worth sample dates`
  (`Matcher.match` gives 17.66 for each; checked). The palette sorts by score
  with Python's stable sort, so the first yielded, the view, is first. The
  goal test asserts the chart mode did not change, which proves the view
  command ran.

---

## 3. The help popup (issue 168)

### 3.1 What it lists

```python
# kohle/app/tui/help.py
Section = tuple[str, list[tuple[str, str]]]          # heading, (keys, what they do)

def keymap(active: Mapping[str, ActiveBinding], view: View, title: str,
           display: Callable[[Binding], str]) -> list[Section]
def calendar_keys(display: Callable[[Binding], str]) -> Section

class HelpPopup(ModalScreen[None]):
    def __init__(self, sections: Sequence[Section]) -> None
```

- **The source is `Shell.active_bindings` at the moment `?` is pressed.** That
  is Textual's own resolution of the binding chain from the shell's focused
  widget up to the `App`: it calls every `check_action`, drops disabled
  bindings, lets the nearest binding of a key win, and drops keys a focused
  `Input` would consume. So "what it lists matches what the view answers to at
  that moment" holds by construction:
  - on Net worth `v` reads `Chart`, and `Table` after `v`, because the
    disabled one of the two `v` bindings is dropped;
  - `f` and `s` appear only on the chart;
  - Spending's `escape` reads `Up` while drilled and the shell's `Back` at the
    top;
  - `m` appears only while the Accounts tree has focus (§4.7).
- **`Shell.action_help` reads `self.active_bindings`, the shell's**, never
  `self.app.screen`'s. Opened from the palette, the palette is the active
  screen, but the shell still remembers its focused widget, so the list is the
  view's.
- **System bindings are skipped** (`binding.system`: Textual's `ctrl+c`
  help-quit). Everything else is listed, including the table keys the footer
  hid with `show=False` (`j`, `k`, `gg`, `G`, `w`, `b`, `enter`, `escape`).
  The spec asks for "every binding the shell and the current view have
  active", and with no footer the help is the only in-app reference (§12 G10).
- **Sections**:
  - **Everywhere**: bindings whose node is the `Shell` or the `App` (digits,
    `i`, `r`, `escape`, `u`, `ctrl+r`, `:`, `ctrl+p`, `?`, `q`, `ctrl+q`,
    `tab` / `shift+tab`).
  - **The view's title** (`Accounts`, `Net worth`, …): bindings whose node is
    the current view or inside it: the view's own (`f`, `[`, `]`, `v`, `s`,
    `h`, `l`, `m`), the focused table's or chart's, and the `RangeBar`'s when a
    field has focus.
  - **Calendar**, always last: `down` in a date field opens it (from
    `RangeBar`'s binding), then every `CalendarPopup` binding. These are static:
    the help cannot be opened from inside the calendar, and listing them is how
    the keys are learnt. 168 has no calendar, so the section arrives in 172.
- **Grouping**: within a section, bindings with the same node and action are
  one line, keys joined by a space through `App.get_key_display` (`j ↓`,
  `h ←`), in `BINDINGS` order, as Textual's `BindingsTable` groups them.
  `TableEditor`'s `g` gets `key_display="gg"` so the line says what to type.

### 3.2 Layout and keys

- A centred box (`align: center middle`), `width: auto` up to 76 columns,
  `max-height: 90%`, holding a `VerticalScroll` over one `Static`. Each section
  is a bold heading line, then rows of right-aligned keys and descriptions
  (`Table.grid`). Bold is a text attribute, as the `READER` badge already uses;
  no colour is added (§12 G27). The frame is the calendar's (§6.2).
- At 80×24 the longest list (Accounts with the tree focused: about 14 shell
  lines, 16 view lines and 12 calendar lines plus headings) is taller than the
  box, so it scrolls.
- Keys: `escape` and `?` close it (`dismiss`); `j` / `down` and `k` / `up`
  scroll, as everywhere else. The modal takes every other key, so the view's
  and the shell's keys and the palette (§2.4) do not act.
- **Not Textual's `KeyPanel` / `HelpPanel`** (Build vs. buy, §10): it docks as
  a side split rather than a popup, reads the bindings of the screen it is
  mounted on (inside a modal that is the modal's own), styles keys with
  `$text-accent` and headings with `$text-primary`, and has no place for the
  Calendar section. What it rests on, `Screen.active_bindings`, is what this
  uses.

---

## 4. Accounts: two panes (issues 169, 170)

### 4.1 Composition

```
 kohle  Accounts  ~/.local/share/kohle/kohle.db
 account               IBAN                      │ Checking
 ▾ Assets              -                         │ from [2026-11-13] to [2026-12-12]
     Checking          DE89370400440532013000    │ date        description   quantity  unit
     Savings           -                         │ 2026-12-01  market        -12.5     EUR
 ▸ Food                -                         │ 2026-12-05  bakery        -4        EUR
 Last message or error
```

```python
# views/statement.py
class StatementPane(Vertical):                      # was StatementView
    def __init__(self, make_session: Callable[[], Session]) -> None
    account: AccountRow | None                       # the row whose lines are shown
    range: tuple[date, date] | None                  # applied; None until first loaded
    def reload(self, account: AccountRow | None) -> None      # bar.show(applied) + show_account
    def show_account(self, account: AccountRow | None) -> None  # one read, or the message
    def edit_range(self) -> None
    def shift(self, forward: bool) -> None
    def focus_table(self) -> None
    def check_range(self, start: str, end: str) -> Result[tuple[date, date], ParseError | EndDatePrecedesStartDateError]   # 171

# views/accounts.py
FOLLOW_DELAY = 0.15        # seconds after the last cursor move

class AccountsView(View):
    TABLES = (accounts_table, statement_table)
    def compose(self) -> ComposeResult:
        with Horizontal():
            yield self.tree       # TableEditor(accounts_table), id "accounts-tree"
            yield self.pane       # StatementPane, id "accounts-lines"
```

- **Why `StatementPane` is a widget of its own.** The right pane is today's
  `StatementView` body almost line for line: the heading, the `RangeBar`, the
  lines table, the applied range, `_applied`, `_query`, `_apply`, the
  `RangeBar.Applied` / `Cancelled` handlers and the shift. `RangeBar`'s
  messages bubble to their nearest handler, which is the pane. Folding it into
  `AccountsView` would make one class own the tree, the follow timer, the
  range, the refusals and the calendar wiring. `AccountsView` keeps the tree,
  the pane keys and the following.
- **`statement.py` keeps** `signed`, `default_range`, `description_said`,
  `statement_table` and `NO_ACCOUNT`, now `"No account is highlighted"`
  (§12 G14). `StatementView`, `open` and the old wording go.
- **Widths** (left to the architect): the tree `width: 40%`, the pane `width:
  1fr` with `border-left: vkey $foreground 30%`, the faint rule Textual draws
  for its own key panel, so no colour is added. No minimum widths: at 80
  columns that is 32 and 48; the pane's range bar needs about 40; the tree
  scrolls horizontally to the IBAN with `w` (§12 G11). The sketch's left pane
  is about a third of the width; 40 % leaves room for a 22-character German
  IBAN beside an indented name at 140 columns.
- **`StatementPane` reaches the app** through the same `cast("KohleApp",
  self.app)` property `View` and `TableEditor` use.

### 4.2 Pane keys, tab order and the table's own keys

| Key | Bound on | Does |
|---|---|---|
| `h`, `left` | `AccountsView` (`pane('left')`) | `self.tree.focus_table()` |
| `l`, `right` | `AccountsView` (`pane('right')`) | `self.pane.focus_table()` |
| `f` | `AccountsView` (`edit_range`) | `self.pane.edit_range()`: focus `from` |
| `[`, `]` | `AccountsView` (`shift(False/True)`) | `self.pane.shift(...)` |
| `m` | `AccountsView` (`move`) | §4.7 |
| `enter` | `TableEditor` (`toggle`) | §4.6 |

- **The table layer gives `h`, `l`, `left` and `right` up.** `TableEditor`'s
  `h,left` collapse and `l,right` expand are deleted with their actions; the
  only tree is the accounts tree, where those keys now change pane. `_Grid`
  already has no bindings, so the keys reach `AccountsView` from either table.
- **Typing into an open input, filter or picker wins by Textual's routing,
  not by a check.** A key goes to the focused widget first. `Input._on_key`
  consumes printable keys (`h`, `l`, `m`, `?`, digits) and `Input` binds
  `left` / `right` for its cursor, nearer than the view. The picker is a
  modal, so the view is not in its chain at all. The tree's filter, the cell
  editors and the range fields are all `Input`s.
- **Tab order** is the DOM's: the tree grid, `from`, `to`, the lines grid,
  then back. Hidden inputs (the filter, the cell editors) are not focusable.
  That is today's Statement order with the tree in front.
- **Accounts opens with the left pane focused** on every show:
  `AccountsView.focus_table()` is `self.tree.focus_table()` (§12 G26).
- **`escape` in either table goes back to the previous view** (the shell's
  `back`), not to the other pane; `h` is the way back to the tree (§12 G23).

### 4.3 Focus visibility

```css
TableEditor > _Grid > .datatable--cursor        { background: transparent; color: $foreground; text-style: reverse dim; }
TableEditor > _Grid:focus > .datatable--cursor  { background: transparent; color: $foreground; text-style: reverse; }
```

- The focused pane's cursor is in reverse video; the other pane's cursor stays
  visible as a dimmed reverse bar. Neither uses a colour; both replace
  Textual's `$block-cursor-*` theme colours.
- **`reverse dim`, not plain `dim`, for the unfocused cursor.** A dim row reads
  as "disabled": History already dims groups that cannot be undone. A dimmed
  reverse bar still says "the cursor is here" (§12 G9).
- **In `TableEditor`, so every table gets it** (Net worth's two tables tell
  their focus apart the same way). The alternative, Accounts only, is G9's.
- The implementer checks the rendered style with
  `grid.get_component_rich_style("datatable--cursor")` (reverse, plus dim only
  when blurred) and looks once at the running app, since Textual's
  `DEFAULT_CSS` precedence decides whether these selectors beat `DataTable`'s
  nested ones.

### 4.4 Following the cursor

```python
class TableEditor:
    class Highlighted(Message):
        """The row under the cursor changed, including to no row."""
        def __init__(self, editor: "TableEditor[Any]", key: str | None) -> None
        @property
        def control(self) -> "TableEditor[Any]"

    def _note_cursor(self) -> None:      # end of _refresh(), and on the grid's Cell/RowHighlighted
        key = self._cursor_key()
        if key != self._highlighted:
            self._highlighted = key
            self.post_message(self.Highlighted(self, key))

class AccountsView:
    def on_table_editor_highlighted(self, event: TableEditor.Highlighted) -> None:
        if event.control is not self.tree:
            return
        self._stop_follow()
        if event.key != self._shown_key():
            self._follow = self.set_timer(FOLLOW_DELAY, self.follow_cursor)

    def follow_cursor(self) -> None:
        self._follow = None
        if self.display:
            self.pane.show_account(self.tree.chosen_row())
```

- **Why a message of the table's own.** `DataTable` posts `CellHighlighted`
  only when the cursor *coordinate* changes. `TableEditor._refresh()` clears
  the grid, which resets the cursor to (0, 0), and moves it back; if the
  target is (0, 0), or the coordinate is unchanged while the row there is
  another account (after a filter or a collapse), no message comes. A filter
  that matches nothing leaves no row and no message at all. `_note_cursor`
  compares row *keys*, so every change is seen, including to `None`.
- **The debounce.** Each change stops the pending timer and starts a new one;
  only a timer that survives `FOLLOW_DELAY` with no further move reads. A
  burst of `j` costs no read until it stops, then one.
- **It always ends on the highlighted account.** The timer does not carry the
  key it was started for: `follow_cursor` reads `chosen_row()` when it fires.
  Whatever moved the cursor last, the last timer loads that row. Every other
  load (`reload`) reads the current row too and stops the timer.
- **No read when nothing changed.** `_shown_key()` is the pane's account id as
  a string. A highlight equal to it (the `Highlighted` that follows a reload,
  or `w` / `b` between columns, which posts nothing anyway) starts no timer.
- **A timer that fires while Accounts is hidden reads nothing** (`if
  self.display`). Showing Accounts reloads both panes anyway.
- **`0.15` s** (§12 G12): key repeat sends a key every 30–40 ms and quick
  manual taps come 100–150 ms apart, so a held or tapped `j` reads once at the
  end, and a single `j` shows its lines before the eye has moved.
- **Deterministic tests** (§8.3) patch `accounts.FOLLOW_DELAY`: to 60 s to
  prove a burst reads nothing (no wall-clock race is possible), then call
  `follow_cursor()`, the timer's callback, to prove one read lands on the
  highlighted account. A second test with the real delay waits on a predicate
  with a timeout and asserts only the end state, so a slow machine cannot
  fail it.

### 4.5 Loads, writes and failures

```python
def reload(self) -> None:                     # on show, r, and after every write
    rows = self.kohle.read(lambda: ListAccount(self.make_session()).execute())
    self.tree.show(rows or [])
    self._stop_follow()
    self.pane.reload(self.tree.chosen_row())
```

- **One read per pane per reload**: `ListAccount` for the tree, then one
  `QueryAccountStatement` for the highlighted row, or none when there is no
  row. TW's "one read per reload" becomes "per pane" (§12 G19); the panes show
  two use cases, as Net worth reads only its visible pane (TG §6.1).
- **After a write** `KohleApp.write` calls `reload_current()`, so an account
  edit, a description edit, `m`, `u` or `ctrl+r` reload both panes; the tree
  keeps its cursor by key (`TableEditor.show`), so the right pane still shows
  the highlighted account. A refresh failure still says
  `<said> — refresh failed: <error>` (TW).
- **`StatementPane.show_account(row)`**:
  - `None`: heading `NO_ACCOUNT`, empty table, no read (empty ledger, or a
    filter matching nothing). Not an error, not red.
  - a row: `QueryAccountStatement(row.id, *applied)` through `read`. On
    success the heading is the statement's account name and the table its
    signed lines. A parent has no lines (only leaves are posted to), so it
    shows its name and an empty table from the same single read.
  - a failed read: `read` has shown the error; the heading names the row (from
    the tree), the table is emptied, the range is kept. The left pane keeps
    its rows (§12 G13).
- **The heading is the account name alone** (`Checking`). The old
  `Statement: ` prefix described a view that no longer exists.
- **The range**: `default_range(today)` at the first load, then whatever was
  applied. It lives on the pane, so it survives cursor moves, `r` and leaving
  Accounts. `[` / `]` step the applied range with `shifted`, as today.

### 4.6 `enter` collapses and expands (A4)

- `TableEditor`: `Binding("enter", "toggle", "Collapse or expand",
  show=False)`; `check_action` allows it while navigating a tree.
  `action_toggle`: on the cursor's `_Line`, a row with children is added to or
  removed from `collapsed` and `_refresh()` runs; a leaf does nothing. This is
  the existing collapsed set, `_lines()` walk and `▸` / `▾` markers.
- On a flat table `toggle` is disabled, so `enter` falls through to nothing;
  in the right pane it opens no view.
- `RowChosen`, `action_choose` and `AccountsView.on_table_editor_row_chosen`
  are deleted. `_MOVES` names `toggle` instead of `choose`.
- `h` no longer moves from a child to its parent (A4); that went with
  `action_collapse`.
- **It lands in 169, not 170** (§12 G7): 169 takes `h` / `l` from the tree, and
  without `enter` the tree would have no collapse key until 170.

### 4.7 The columns and `m` (A5, issue 170)

```python
def accounts_table(make_session):
    return (
        TableControllerBuilder.for_model(AccountRow, key="id")
        .tree(parent="parent_id")
        .edit_policy(EditPolicyBuilder.for_model(AccountRow).visible(["name", "iban"])
                     .headers({"name": "account", "iban": "IBAN"}).build())
        .editor("name", <RenameAccount>)
        .editor("iban", <SetAccountIban, clearable>)
        .editor("parent_id", <MoveAccount, choices=parent_choices>)    # not shown: reached by m
        .build(make_session)
    )

class TableEditor:
    def edit_column(self, column: str, header: str) -> None
        """Open `column`'s editor on the row under the cursor, whether or not
        the column is shown. A column that is not shown has a picker editor."""
```

- **Columns**: account (indented by the tree) and IBAN, `-` for none through
  `default_render`. Two editable columns keep the cell cursor, so `w` / `b`
  move between them and `e` edits the one under the cursor, as today.
- **`m` is the column-editor path with a key instead of a cell.**
  `AccountsView.action_move` calls `self.tree.edit_column("parent_id",
  "parent")`. `action_edit` picks the cursor column's policy as today, keeps its
  reader and read-only messages, and calls `edit_column(policy.column,
  policy.header)`. `edit_column`:
  1. refuses on a reader with the reader message before any input opens;
  2. builds the `CellContext` (the cell's geometry only for a column that is
     in the grid; a picker needs none);
  3. sends `edit`. The state machine shows the `FuzzyPicker` with
     `parent_choices` (`(top level)` first) and the row's current parent
     highlighted; a refused choice keeps it open with its filter text;
     `escape` writes nothing; a choice goes through `_submit` →
     `KohleApp.write` → `MoveAccount`, said by `moved_said`.

  So `m` is one labelled group, undone by `u`, refused like the CLI on a
  parent with postings, and while the picker is open the table is `busy`, so
  the shell's keys and the palette are off. That is exactly `e` on the old
  `parent` cell.
- **`CellContext` lives only while editing.** `hide_editor` clears
  `self.context`, and `_anchor` (on scroll and resize) runs only while the
  inline editor is shown. Otherwise a resize after `m` would ask for the
  geometry of a column that has no cell.
- **The build rule** (`TableControllerBuilder.build`): an editor on a visible
  read-only column, or on a hidden column without `choices`, is still
  `EditorOnReadonlyColumn`; its text becomes `Column X is read-only, or
  hidden without choices, but has an editor`. An editor on a hidden column
  with `choices` builds. Unknown columns are still caught by
  `UnknownColumnsRequested`.
- **`m` acts only while the tree has focus.** `AccountsView.check_action`
  returns `self.tree.grid.has_focus` for `move`, so from the right pane `m`
  does nothing and the help does not list it (§12 G6). `e` in the right pane
  keeps editing the description.
- **`action_edit`'s "`<header>` cannot be edited" branch** is no longer
  reachable from Accounts (no read-only column is left). It stays: any table
  with two editable columns and a read-only one reaches it. Its test moves to
  a test-only table (§11, 170).

---

## 5. Range limits and refused ranges (issue 171)

### 5.1 One statement per view

| View | `check_range(start_text, end_text)` | Refuses | Message |
|---|---|---|---|
| Accounts (`StatementPane`) | `parse_date("from", start)` and `parse_date("to", end)`, then `period_range(s, e, start, end)` | a field that is not a date (an emptied one included); `from >= to` | `from: '…' is not a date YYYY-MM-DD`; `End date … precedes start_date …` |
| Spending | `typed_range(start, end, lambda s, e: spending_range(s, e, today))` | non-dates; `to > today`; `from > to` | `to: … is after today`; `from: … is after the last date …` |
| Budget | `typed_range(…, budget_range)` | the same | the same |
| Net worth chart | `typed_range(…, history_range)` | the same, with `from` able to stay empty | the same |

```python
# kohle/use_cases/journal.py, beside _period_lines
def period_range(start: date, end: date, start_text: str, end_text: str
                 ) -> Result[tuple[date, date], EndDatePrecedesStartDateError]:
    """The range rule of `entries-in-period` and the Accounts lines: `to`
    after `from`. The texts are what the message quotes."""
```

- **This is the statement the spec asks for.** Each view has one method that
  says which typed range it accepts. Applying a typed or picked range calls it
  (§5.2); the calendar calls it for each day it draws (§6.4). The spec's
  "bounds a field may take given today and the other field" are the days for
  which it returns `Ok`. A day is dimmed exactly when applying it would be
  refused, and choosing it shows the message applying would show, because
  both are the same call (§12 G1).
- **The rules are the ones the CLI runs, not copies.** Spending, Budget and
  Net worth compose the same `*_range` functions their CLI commands call (TG
  §8.1), and `_refusal` keeps its `to` first, then `from` order.
  `_period_lines` calls `period_range` instead of its inline `start >= end`,
  so `entries-in-period`, `QueryAccountStatement` and the Accounts pane cannot
  drift. `period_range` lives in `journal.py` because `use_cases` cannot
  import `app`; the TUI may import a plain function from `use_cases` (the
  structural guard only collects `UnitOfWork` subclasses).
- **The Accounts message quotes the typed text**, as `entries-in-period` quotes
  its arguments. Today's Statement quoted `isoformat()`, which differs when
  someone types `2026-3-1` (strptime accepts it) (§12 G20). A picked date's
  text is its ISO form, so picks are unaffected.
- **Nothing in `parse_date`, `typed_range` or the `*_range` functions
  changes.** The `Result` error types are widened with identity functions, as
  `ranges.py` does (TG §8.2).

### 5.2 Applying

```python
# every range view (the pane for Accounts)
def on_range_bar_applied(self, event: RangeBar.Applied) -> None:
    event.stop()
    self.check_range(event.start, event.end).map(self._apply).map_err(
        lambda err: self.bar.refuse(err, event.field)
    )
```

- **A refused range queries nothing.** `_apply` (the query) runs only on `Ok`.
  For Accounts that is new: the check used to happen inside
  `QueryAccountStatement`, after a read of the account, and the failure
  emptied the table. Now the pane keeps its heading, lines and applied range.
- **The applied range still changes only after a successful read**, as today:
  a failed read after a valid check shows the read's error, empties that view
  as TW requires, and leaves the applied range.
- **`[` / `]` are unchanged**: they step the applied range with `shifted` and
  check it with the view's `*_range` (Spending) or need no check (Accounts: a
  shifted valid range is still `from < to`). A refused shift only says why
  (§12 G4).

### 5.3 The red field

```python
class RangeBar:
    class Applied(Message):
        def __init__(self, start: str, end: str, field: str) -> None   # field: "from" | "to"

    def refuse(self, error: Exception, field: str) -> None:
        """Mark the field the refusal is about and show the message."""
    def show(self, start: date | None, end: date) -> None:  # writes the applied range and clears the mark
```

- **Which field**: `error.field` when the error is a `ParseError` (the field
  whose text is not a date), else `field`, the field `enter` was pressed in or
  the calendar was opened on (§12 G3). Both marks are cleared first, so only
  the latest refusal is red.
- **The message** is `str(error)`, said through `KohleApp.say(..., error=True)`:
  the view's existing text, unchanged. Nothing else branches on the error's
  type; choosing the field from `ParseError` is the spec's own rule.
- **Clearing**: `RangeBar.show()` clears both marks. It runs when a range
  applies, when `escape` in a field puts the applied range back, and on every
  reload (`r`, after a write, on show), each of which rewrites the fields from
  the applied range. Typing in a red field does not clear it: the spec clears
  on apply or `escape`.
- **Red is the existing red.** `RangeBar Input.-refused, RangeBar
  Input.-refused:focus { border: tall ansi_red; color: ansi_red; }`.
  `ansi_red` is ANSI colour 1, which is what `colours.ERROR`'s Rich `"red"`
  names (checked: both are `ColorType.STANDARD` number 1). Textual's own
  `-invalid` class is not used: it draws `$error`, a theme colour.
- `RangeBar` now knows `KohleApp` (for `say`) and `ParseError`. Its docstring
  changes from "It parses nothing" to "the view's `check_range` decides".

---

## 6. The calendar (issues 172, 173)

### 6.1 Opening it

```python
class RangeBar(Horizontal):
    def __init__(self, check_range: Callable[[str, str], Result[Any, Any]],
                 start_placeholder: str = "YYYY-MM-DD") -> None
    BINDINGS = [Binding("escape", "cancel", "Cancel"), Binding("down", "calendar", "Calendar")]
    applied: tuple[date | None, date] | None       # set by show()
```

- **`down` on a focused field** (A3). `Input` binds neither `down` nor `up`,
  so the key reaches the `RangeBar`, which is an ancestor only of its own two
  fields. Focusing a field opens nothing, so `tab` still walks the fields.
- **Every view passes its `check_range`** (Accounts' pane, Spending, Budget,
  Net worth). Because `RangeBar` is shared, the calendar is live on all four
  headers from 172; 173 adds their tests and docs (§12 G8).
- **Where it starts** (`action_calendar`):
  1. the field's text, when `parse_date` accepts it;
  2. otherwise the field's applied date (`self.applied`, what `show()` last
     wrote);
  3. otherwise, an applied empty field (Net worth's `earliest`), today.

  The parse is chained (`parse_date(...).map(open_at).map_err(...)`), not
  opened.
- It pushes `CalendarPopup(field, start, refusal, anchor=input)` with the
  callback `partial(self._picked, field)`.

### 6.2 Drawing

```python
# kohle/app/tui/widgets/date_picker.py
def shift_months(day: date, months: int) -> date           # same day, else the month's last day
def month_lines(cursor: date, refused: Callable[[date], bool]) -> list[Text]
def place(anchor: Region, box: Size, screen: Size) -> Offset
BOX = Size(24, 10)

class CalendarPopup(ModalScreen[date | None]):
    def __init__(self, field: str, start: date, refusal: Callable[[date], Exception | None],
                 anchor: Widget) -> None
```

```
╭ to ──────────────────╮
│    December 2026     │
│ Mo Tu We Th Fr Sa Su │
│     1  2  3  4  5  6 │
│  7  8  9 10 11 12 13 │      12 in reverse (the cursor); 13 and later dim
│ 14 15 16 17 18 19 20 │
│ 21 22 23 24 25 26 27 │
│ 28 29 30 31          │
│                      │
╰──────────────────────╯
```

- **One month, Monday first**, from the standard library:
  `calendar.Calendar(firstweekday=0).monthdatescalendar(y, m)` for the weeks,
  `calendar.weekheader(2)` for `Mo Tu … Su`, `calendar.month_name` for the
  title (English: nothing in kohle sets `LC_TIME`). The month shown is always
  the cursor's, so moving past an edge shows the adjacent month.
- **Days of the adjacent months are blank**, not dim: dim means "refused"
  here (§12 G24).
- **Always six week rows**, blank when the month needs fewer, so the box does
  not change height as the cursor moves.
- **Styles**: the cursor day `reverse`; a refused day `dim`; a refused cursor
  day `reverse dim`. Nothing else is styled, and today is not marked (§12
  G18). The border title names the field (`from` / `to`).
- **Size**: 20 columns of grid inside a rounded border and one cell of
  padding: 24 × 10. The border is `round $foreground` on `$surface`, the
  picker's frame without its `$accent`, so no colour is added.
- **Position**: `place(anchor.region, BOX, screen.size)` puts the box just
  under the field, or just over it when there is no room under, with `x`
  clamped to the screen. At 80×24 a range bar sits within the top 5 rows, so
  the box ends by row 15; the Accounts `to` field, near column 57, is clamped
  to column 56. `CalendarPopup` recomputes the offset in `on_resize`, so a
  resize while it is open neither crashes nor leaves it off screen.
- **The screen's background is transparent**, not the modal's 60 % dimming:
  the field and the status line stay readable beside the box. Textual
  composites the screens below a modal and repaints their dirty regions
  (`App._background_screens`), so the status line updates while the calendar
  is open.

### 6.3 Keys

| Key | Action | Does |
|---|---|---|
| `h` / `left`, `l` / `right` | `move(-1)`, `move(1)` | a day |
| `k` / `up`, `j` / `down` | `move(-7)`, `move(7)` | a week |
| `[`, `]` | `months(-1)`, `months(1)` | `shift_months`: `2026-01-31` → `2026-02-28` |
| `{`, `}` | `months(-12)`, `months(12)` | the same clamping: `2028-02-29` → `2027-02-28` |
| `t` | `today` | today |
| `enter` | `choose` | §6.4 |
| `escape` | `close` | `dismiss(None)`: the field is unchanged and nothing is queried |

- The bindings are on the `ModalScreen`, which has no focusable widget, so the
  chain is the popup and the `App` only. The view's keys, the shell's keys
  and, by §2.4, the palette do not act. `ctrl+q` (Textual's quit) still does,
  as everywhere.
- **The cursor crosses refused days** like any other; only `enter` checks.
- **Past year 1 or 9999 the cursor stays** (§12 G15): each move goes through
  one `_go(new_day)` that catches `OverflowError` and `ValueError` (what
  `date` arithmetic and `date(0, …)` raise). Typing `9999-12-31` and pressing
  `down`, then `l`, reaches it, so it is not an impossible case.
- The help's Calendar section is these bindings plus `RangeBar`'s `down`
  (§3.1).

### 6.4 Dimming and choosing

```python
class RangeBar:
    def _refusal(self, field: str, day: date) -> Exception | None:
        """Why applying `day` in `field` would be refused, given the other
        field's text now. A parse error is the other field's: it bounds nothing."""
        start, end = (day.isoformat(), self.end_input.value) if field == "from" \
                     else (self.start_input.value, day.isoformat())
        found: list[Exception] = []
        self.check_range(start, end).map_err(found.append)
        return next((e for e in found if not isinstance(e, ParseError)), None)

    def _picked(self, field: str, day: date | None) -> None:
        if day is None:
            return
        target = self.start_input if field == "from" else self.end_input
        target.value = day.isoformat()
        target.focus()
        self.post_message(self.Applied(self.start_input.value, self.end_input.value, field))
```

- **The calendar asks the view's own check for each drawn day** (at most 42
  calls of a strptime and two comparisons per render). It is handed
  `partial(self._refusal, field)`, a closure over the live fields, so "the
  other field counts as the date it holds, applied or not, or the default its
  emptied form stands for" is whatever `check_range` does with that text.
- **Not a `(from, to)` bounds object per view.** It would state Spending's,
  Budget's, Net worth's and Accounts' rules a second time beside `parsing.py`
  and `_period_lines`, which is the drift the spec forbids (§10, Alternatives).
- **The `Result` is consumed by a handler, not opened**: `map_err` appends the
  error to a list, as the views' `map_err` shows it. The `unwrap` allow-list is
  unchanged.
- **Text in the other field that is not a date bounds nothing**: every check
  then fails with that field's `ParseError`, which `_refusal` does not count,
  so no day is dimmed. Choosing a day applies and is refused for the other
  field: it turns red with its parse message (§12 G2).
- **`enter`** on the cursor day:
  - refused (`refusal(day)` is not `None`): the popup stays open, the field is
    untouched, and the status line says `str(refusal)` in red: "does nothing
    but say why";
  - otherwise `dismiss(day)` → `_picked`: the date goes into the field as
    `YYYY-MM-DD`, the field gets focus back, and `Applied` is posted with that
    field. From there it is the typed path: `check_range`, then `_apply` or
    `refuse`. **A pick is exactly typing the date and pressing `enter`**, so a
    pick cannot be accepted where typing is refused or the other way round.
    On success the view moves focus as a typed `enter` does, to its table or
    chart (§12 G5).
- **What the exactness goal checks** (spec: "over a month either side of the
  applied range, a day is dimmed exactly when typing it and pressing `enter`
  is refused"): `refusal(day) is None` against the outcome of typing the day
  and pressing `enter`, counted by reads (§8.4). It holds by construction; the
  test pins it against a later refactor that splits the two paths.
- **Reader devices**: the calendar reads nothing and writes nothing, so it
  works the same.

### 6.5 Per view (issue 173)

Nothing in the code differs per view; the dimming is each `check_range`:

| Header | `from` calendar dims | `to` calendar dims |
|---|---|---|
| Accounts | the `to` day and later | the `from` day and earlier; the future is allowed |
| Spending, Budget, Net worth chart | after the `to` (an empty `to` is today) | before the `from` and after today; with `from` emptied (Net worth's `earliest`, the others' defaults), only after today |

On Spending, Budget and Net worth, a `to` already after today in its field
makes every `from` day dim, because every `from` would be refused with the
`to` message (§12 G1).

---

## 7. Keys

| Key | Where | Does | Slice |
|---|---|---|---|
| `?` | everywhere except in a text field | the help | 168 |
| `h` / `l` / `left` / `right` | shell | **no longer** switch views | 168 |
| `h` / `left`, `l` / `right` | Accounts | left pane, right pane | 169 |
| `h` / `left`, `l` / `right` | tree | **no longer** collapse / expand | 169 |
| `enter` | Accounts tree | collapse or expand a parent; nothing on a leaf | 169 |
| `enter` | Accounts | **no longer** opens a statement | 169 |
| `f`, `[`, `]` | Accounts, either pane | the right pane's range | 169 |
| `m` | Accounts tree | move under another parent | 170 |
| `down` | a focused date field | the calendar | 172 |
| `h l k j ← → ↑ ↓ [ ] { } t enter escape` | the calendar | §6.3 | 172 |
| `escape`, `?`, `j`, `k`, `↑`, `↓` | the help | close, scroll | 168 |

`busy` gating is unchanged (TW): while a table's input, filter or picker is
open, the shell's keys and the palette are off. The calendar and the help are
modal; their keys are theirs alone.

---

## 8. Testing

Same harness as TW §8 and TG §9: `drive()` over `asyncio.run`, `time_machine`
with `tick=True` for today (`TODAY = date(2026, 3, 30)` in the Accounts and
calendar tests, as `test_tui_statement.py` has), the in-memory
`session_factory`, `startup()` with `ledger.mode = "reader"` for reader cases,
and the CLI side by side through `CliRunner` on the same factory.

### 8.1 Helpers (`tests/tui_helpers.py`)

- `table(app, view_id, index)` and `chart_text(app, view_id)` query
  `app.shell.query_one(f"#{view_id}", View)` instead of a `TabPane` (168).
  `table(app, "accounts", 1)` is the right pane's lines.
- `async def until(pilot, done: Callable[[], bool], timeout: float = 5.0)`:
  pauses in 0.05 s steps until `done()` holds, failing at the timeout. Used
  wherever a test moves the tree cursor and then looks at the right pane.
- `help_lines(app) -> list[tuple[str, str]]`: opens the help with `?`, reads
  the popup's sections, closes it.
- `pane(app) -> StatementPane`.

### 8.2 Pure tests (no Textual)

- `period_range`: one-day refused, reversed refused, valid passes, the message
  quotes the given texts; `_period_lines` still refuses through the existing
  `tests/test_tui_row_use_cases.py` reversed-range test.
- `shift_months`: the 31st into February, a leap-day year step, December to
  January and back, `months=0`.
- `month_lines`: Monday first, six rows, blank adjacent days, the title; the
  cursor `reverse`, refused days `dim`, a refused cursor `reverse dim`;
  **palette property**: over every month of 2026–2028 with an arbitrary refusal
  predicate, every styled span is one of `reverse`, `dim`, `reverse dim`.
- `place`: under when it fits, over when not, `x` clamped, at 80×24 and at
  sizes down to the box itself.
- `keymap`: on hand-built `ActiveBinding`s, grouping by node and action, the
  section split, system bindings dropped.
- `TableControllerBuilder`: an editor on a hidden column with `choices`
  builds; without, `EditorOnReadonlyColumn` with the new text; the existing
  visible read-only case unchanged.

### 8.3 The follow-the-cursor tests (deterministic)

- **No read per keypress**: `monkeypatch.setattr(accounts, "FOLLOW_DELAY", 60)`
  and count `QueryAccountStatement` constructions (the `counting` pattern of
  `test_tui_statement.py`). Press `j` four times: zero reads, the heading still
  names the first account. Call `view.follow_cursor()`: exactly one read, and
  the heading and rows are the highlighted account's, equal to `kohle-cli
  entries-in-period` for it.
- **Ends on the highlighted account, real delay**: press `j` × 4 in one
  `pilot.press`, then `until(lambda: heading == highlighted name)`. Asserts
  only the end state.
- **Reload wins over a pending timer**: delay 60, `j`, then `r`: one read for
  the highlighted row and no pending timer.
- **Filter matching nothing**: `/` + `zzz`: after `until`, the `NO_ACCOUNT`
  message, an empty table, no error in the status line, and no read.

### 8.4 The exactness test (173, all four headers)

Parametrised over the four headers × both fields. For each day from the
applied `from` minus 31 days to the applied `to` plus 31 days:

- the other field holds its applied text; `dim = bar._refusal(field, day) is
  not None`;
- the field gets `day.isoformat()` and focus, `enter` is pressed, and
  `refused = reads did not grow` (the view's use case is wrapped in a counter);
- `assert dim == refused`; the fields are put back with `bar.show(applied)`.

About 92 days × 8 cases, each one key press: a few seconds. Net worth runs it
with `from` emptied too.

### 8.5 Per slice

The tests each slice adds are listed with its implementation notes (§11).

### 8.6 Structural guards (`tests/test_tui_structure.py`)

- `test_footer_keys_appear_in_the_guide` becomes
  `test_every_key_appears_in_the_guide`: every key of every TUI class's own
  `BINDINGS`, not only `show=True` ones, since the help lists them all. The
  name map gains `question_mark` → `?`, `left_curly_bracket` → `{`,
  `right_curly_bracket` → `}`, `g` → `gg`.
- `test_view_commands_are_footer_bindings_of_their_view` becomes
  `test_view_commands_are_bindings_of_their_view` (the `show` condition goes).
- New: no module under `kohle/app/tui/` imports `Footer`, `TabbedContent`,
  `TabPane` or `Tabs`.
- Unchanged and still green: no `UnitOfWork` or service import; the `unwrap`
  allow-list, equal to today's; every `TABLES` entry builds (now with
  `statement_table` under Accounts); the write set is exactly the seven write
  use cases.

---

## 9. Docs

Per `AGENTS.md`, each slice updates `docs/tui.md` in its own commit; 174
sweeps. Fictional accounts and amounts only.

| Page | Change | Slice |
|---|---|---|
| `docs/tui.md` "The shell" | A sketch with the header naming the view and no tab bar or footer. Views come from the palette (`:` / `ctrl+p`, fuzzy) or `1`–`5`. `?` and the palette's `Keys` show the keys; the help follows what the screen answers to. | 168 |
| `docs/tui.md` "Keys" | `h` / `l` row removed; `escape` "previous view"; `?` row; the palette list says `Keys` opens the help. The `v` rows say "the help shows `Chart` or `Table`". Import's and Spending's "tab" wording becomes "view". | 168 |
| `AGENTS.md` | the TUI sentence: "each behind a `v` toggle or on a view of its own" | 168 |
| `docs/tui.md` "Accounts" | Two panes; the right pane follows the cursor; `h` / `l`; the range keys from either pane; the empty and parent cases; focus shown by reverse and dim. Replaces "Statement", keeping its sign, columns and description-edit text. `enter` collapses. Reader and Errors sections name the Accounts range and the right pane. | 169 |
| `docs/tui.md` "Accounts" | The columns, `m` and its picker, the edit table without `parent` and `type` rows | 170 |
| `docs/tui.md` | A refused range keeps the last good one, the field turns red, `escape` or a valid range clears it. Replaces "the table is emptied". | 171 |
| `docs/tui.md` "Dates and the calendar" | One section: `down`, the keys, dimmed days, choosing applies, typing still works; linked from each range description | 172 |
| `docs/tui.md` | Spending, Budget and Net worth range descriptions name the calendar and what each dims | 173 |
| `docs/tui.md`, `docs/demo/tui.tape`, `docs/demo/tui.gif` | Sweep: no tab, footer or Statement view; every key and message. Tour: `jjj` (the right pane follows), `l`, `h`, `?`, `escape`, `:` `networth` `enter`, `v`, `v`, `3` `enter` `escape`, `f` `down` `]` `enter`, `4` `v` `v`, `5`, `1`, `q`. Regenerated with `uv run vhs docs/demo/tui.tape`. | 174 |

---

## 10. The decision categories

### State and data lifecycle

- **Nothing new writes.** Every new surface (switching, help, panes, the
  follow, the calendar, refusals) reads or does nothing. The writes reachable
  are the seven that exist, each one `KohleApp.write` call; `m` is
  `MoveAccount` through the same column-editor path as before, so it is one
  labelled `OperationGroup`, undoable as a unit.
- **What succeeds or fails as a unit**: each pane's load is one transaction.
  The right pane's heading and lines come from one `QueryAccountStatement`, so
  they agree. The two panes are two transactions; a CLI rename between them
  can make the tree show the old name while the heading shows the new one,
  until the next refresh. That is TW §2.5's freshness rule, now per pane.
- **The applied range is the unit of "last good"**: it changes only when a
  check passes and the read succeeds. A refused check changes nothing but the
  red mark and the status line; the refused text stays in the field until a
  range applies, `escape`, or a reload rewrites it.
- **Deferred state**: the follow timer is the only one. It holds no key, is
  stopped by every reload, and re-derives the account when it fires, so it
  cannot apply a stale cursor.
- **In-memory and disposable**: the back stack, the current view, the
  collapsed set, filters, cursors, the applied ranges, the shown account, the
  `RangeBar`'s applied snapshot and red mark, the calendar's cursor, the help's
  snapshot. None is reversible, replayable or auditable, and none is
  persisted. No migration.

### Error propagation

| Seam | Representation | Who knows what |
|---|---|---|
| use case → view | `Result` opened only in `KohleApp.read` / `write` (TW) | A failed tree read empties the tree, so the pane shows `NO_ACCOUNT` without a read and the status keeps the error. A failed lines read empties the lines and keeps the tree. |
| typed or picked text → range | `ParseError`, `RangeError` (`parsing.py`), `EndDatePrecedesStartDateError` (`period_range`), chained in `check_range` | The view applies on `Ok`; on `Err`, `RangeBar.refuse` shows `str(err)` and marks a field. The only type test is `ParseError`, to pick the field whose text is not a date. |
| check → calendar | the same `Result`, consumed by `map_err` into a list | The calendar knows "refused, with this message" per day. A `ParseError` (the other field's) bounds nothing. |
| `period_range` → `_period_lines` → `entries-in-period` | `Result`, unchanged for the CLI | The CLI's output is byte-identical (the TW oracle). |
| calendar arithmetic past year 1 / 9999 | `OverflowError` / `ValueError` caught in `_go` | The cursor stays. Explicit types, per `AGENTS.md`. |
| a TUI bug | not caught | TW §12 G8. |

### Concurrency and ownership

- **Single-threaded, unchanged** (TW §10). Reads run synchronously on
  Textual's loop. The follow timer is a Textual `Timer` on that loop; its
  callback runs between messages, never during a key handler, so it needs no
  lock. Two quick `j` presses cannot interleave with a load.
- **Ownership**:
  - `Shell`: the current view, the back stack, the header;
  - `AccountsView`: the follow timer;
  - the tree `TableEditor`: rows, collapsed set, filter, cursor, the last
    highlighted key;
  - `StatementPane`: the applied range and the shown account;
  - `RangeBar`: the applied snapshot and the red mark;
  - `CalendarPopup`: its cursor; it borrows the `RangeBar`'s refusal closure,
    which reads the fields when called;
  - `HelpPopup`: an immutable snapshot of sections.
- **No global mutable state.** `FOLLOW_DELAY` is a module constant that tests
  patch.

### Reuse

**Used, not rebuilt:**

- Textual: `ContentSwitcher`, `SystemCommand` and the command palette's fuzzy
  matcher, `Screen.active_bindings`, `App.get_key_display`, `ModalScreen`,
  `set_timer`, `Horizontal`, `VerticalScroll`, border titles,
  `Pilot.resize_terminal`.
- The standard library's `calendar` for weeks, headers and month lengths.
- `TableEditor`'s tree (`collapsed`, `_lines`, `_refresh`), its state machine,
  `FuzzyPicker`, `ColumnEditor` with `parent_choices` and `moved_said`, and
  `_submit` → `KohleApp.write`.
- `StatementView`'s body as `StatementPane`; `statement_table`, `signed`,
  `default_range`, `description_said`.
- `RangeBar`, `typed_range`, `shifted`, `budget_range`, `spending_range`,
  `history_range` (TG); `_period_lines`' rule, as `period_range`.
- `KohleApp.read`, `write`, `say`; `colours.ERROR`'s red as `ansi_red`.
- The tests' `drive`, `table_rows`, `status`, `cli`, `counting` wrappers,
  `WRITE_DRIVERS` and `_snapshot`.

**Introduced for the next piece of work:**

- `RangeBar(check_range)` with the calendar: any later range header gets the
  picker, the dimming and the red field by passing its check.
- `TableEditor.Highlighted`: the spec's possible Net worth inspection pane
  follows its source with the same message and the same debounce.
- `TableEditor.edit_column`: any key-driven edit of a row's field.
- `keymap` / `HelpPopup`: a new view's keys appear in the help with no edit.

**Considered and not shared:**

- **The debounce** is four lines in `AccountsView`. A `Debouncer` class waits
  for a second caller (the inspection pane), which can then extract it.

### Extension points

| Extension | Seam | Contract |
|---|---|---|
| A Net worth inspection pane (spec, later) | `TableEditor.Highlighted` + a timer, as §4.4 | load what is under the cursor when the timer fires; reload stops the timer |
| Another range header | `RangeBar(check_range)` | `check_range(start_text, end_text)` is the only statement of the limits; `ParseError` names a field |
| Another key-driven edit | `TableEditor.edit_column(column, header)` | a column not shown needs a `choices` editor |
| Another view | a `VIEWS` entry | the palette, the header and the help follow; a digit key is a decision (only `1`–`5` exist) |
| Keys of a new widget | its `BINDINGS` | the help lists them; the guide guard requires them in `docs/tui.md` |
| Themes, configurable keys (out of scope) | none reserved | the cursor and red-field rules are in CSS, so a theme would edit them there |
| Plugins | none | importer and price plugins are untouched |

### Build vs. buy

What was checked: Textual 7.5.0's widget list in the project venv (no date
picker or calendar widget; `MaskedInput`, `KeyPanel`, `HelpPanel` exist), its
`Screen.active_bindings`, `KeyPanel`, `ModalScreen`, `DataTable` and palette
sources, and the standard library's `calendar`.

| Component | Decision | Evaluated, and why not |
|---|---|---|
| View switching | **Buy**: `ContentSwitcher` | `TabbedContent` with hidden tabs keeps the async `TabActivated` round trip for no gain; one `Screen` per view would duplicate the header and the status line that `KohleApp.say` writes to. |
| Palette and fuzzy match | **Buy**: Textual's command palette, as today | – |
| Help | **Build** the popup on **bought** `Screen.active_bindings` | `KeyPanel` / `HelpPanel`: docked side split, not a popup; lists the bindings of its own screen (a modal's, if put in one); `$text-accent` / `$text-primary` colours; no room for a static Calendar section. |
| Calendar | **Build**: about 120 lines on Rich `Text` and stdlib `calendar` | Textual 7.5.0 has no date picker. Third-party Textual date pickers on PyPI are a new dependency, which the spec forbids, and they bring their own colours and keys. `MaskedInput` helps typing, which stays as it is. |
| Month arithmetic | **Buy**: stdlib `calendar` (`monthdatescalendar`, `monthrange`, `weekheader`, `month_name`) | – |
| Debounce | **Buy**: Textual `set_timer` | – |
| Range rules | **Reuse** `parsing.py` and `_period_lines`' rule | A per-view bounds table would restate them. |

### Abstractions introduced

| Abstraction | Forcing problem |
|---|---|
| `Shell._show` | Switching, back and the first show all reload and focus; with no tab event, one method does it. |
| `HelpPopup`, `keymap`, `calendar_keys` | The help must list what is active now, grouped, with the calendar's keys in their own section (spec). |
| `StatementPane` | The right pane has its own range state and `RangeBar` handlers, and the range keys must reach it from the left pane (§4.1). |
| `TableEditor.Highlighted`, `_note_cursor` | `DataTable`'s coordinate messages miss row changes after a refresh and the empty case (§4.4). |
| `FOLLOW_DELAY`, `AccountsView.follow_cursor` | No read per keystroke, ending on the highlighted account (spec); tests need to patch the delay and run the callback. |
| `TableEditor.action_toggle` | `enter` collapses (A4). |
| `TableEditor.edit_column`, the hidden-column editor rule | `m` opens the existing picker for a column no longer shown (A5). |
| `period_range` | The Accounts pane must refuse before it queries, with `_period_lines`' rule and message. |
| `check_range` on each range view | One statement of the limits, used by applying and by the calendar (spec). |
| `RangeBar.Applied.field`, `refuse`, `-refused`, `applied`, `check_range`, `_refusal`, `_picked` | The red field needs to know where `enter` came from; the calendar needs the applied date and the check. |
| `CalendarPopup`, `shift_months`, `month_lines`, `place`, `BOX` | The calendar (spec); the pure parts are tested without Textual. |

**Deliberately not introduced:**

- a pane base class or a focus manager (two panes, two `focus()` calls);
- a `Bounds` type or a per-view limits table;
- a debouncer class;
- a date-field `Input` subclass (the `RangeBar` owns both fields);
- a hand-written keymap registry beside `BINDINGS`;
- a reason line inside the calendar (the status line is visible beside it,
  §6.2);
- an optional `check_range` (§12 G8).

### Alternatives rejected

| Rejected | Why |
|---|---|
| `TabbedContent` with `Tabs` hidden by CSS | Meets "no tab bar" only visually and keeps the asynchronous reload path. |
| A `Screen` per view, switched with `switch_screen` | The header, status line and palette gating would move per screen; `KohleApp.say` targets one status bar. |
| Textual's `KeyPanel` / `HelpPanel` for help | Build vs. buy. |
| A hand-written key list in the help | Drifts from the bindings; cannot follow state. |
| Loading the right pane on every highlight | A read per keystroke (spec). |
| Loading when the event queue is idle (`call_later`) | Key repeat leaves the queue empty between keys, so it still reads per key. |
| Throttling (at most one read per interval during a burst) | Still reads mid-burst, and needs a trailing read anyway. |
| `DataTable.CellHighlighted` as the trigger | Misses row changes after a refresh and the empty tree (§4.4). |
| The right pane inside `AccountsView` with no pane widget | One class for the tree, following, range, refusals and the calendar. |
| `m` written in `AccountsView` with its own `FuzzyPicker` and `MoveAccount` call | Repeats the reader check and the write call, and the picker would not make the table `busy`, so `ctrl+p` and the shell's gating would not see it. |
| Keeping the `parent` column and its `e` edit (A5's alternative) | The sketch shows two columns; indentation shows the parent. |
| A `(earliest, latest)` bounds statement per view | Restates `parsing.py`'s and `_period_lines`' rules; the dimming and the refusal could drift. |
| An `unwrap` allow-list entry for the calendar's check | The house chains `Result`s; consuming it with `map_err` needs no new opener. |
| The calendar inside the range bar, expanding the header | Pushes the view down ten rows at 80×24, and its keys would need their own isolation; a modal isolates them. |
| Opening the calendar on focus | `tab` through the fields would open it (A3). |
| Textual's `-invalid` class for the red field | Draws `$error`, not the existing red. |
| Clearing the red mark on the next keystroke | The spec clears it on apply or `escape`. |
| A pick keeping focus in the field | §12 G5. |
| `calendar.py` as the module name | Shadows the standard library module it imports. |

---

## 11. Slices

Order: **168 → 169 → 170 → 171 → 172 → 173 → 174**. 170 and 171 both depend
only on 169 and may swap. Every slice keeps the CLI oracles byte-identical,
updates `docs/tui.md`, and leaves the `unwrap` allow-list as it is.

Tests that must change because they name **tabs, the footer or
`open_statement`** (and the Statement view it opened) are marked **(names)**
below; others listed change because the behaviour they pin changes.

### 168 — Shell without tab bar or footer, palette, digit keys and `?` help

Implementation notes, in order:

1. `tests/tui_helpers.py`: `table()` and `chart_text()` query the view by id
   (`View`), not a `TabPane`. Run the suite: nothing else changes yet.
2. `tui.py`: compose `#header`, `ContentSwitcher#views` with each view's `id`
   set, and the status bar; drop the `TabbedContent`, `TabPane` and `Footer`
   imports. The Statement view stays a keyless child.
3. `show_view`, `_show`, `on_mount`, `action_back`, `check_action` (`back`
   only with a stack); delete `on_tabbed_content_tab_activated`, `_tabs`,
   `action_tab`, the `h,left` / `l,right` bindings, `hide_tab`, and `tab` from
   `_GLOBAL_ACTIONS`. `open_statement` calls `show_view("statement")`.
   `run_view_command` drops its by-id workaround comment.
4. `_header()` with the view's title; updated in `_show`.
5. `KohleApp.check_action`: the palette is off when `shell.busy` or
   `self.screen is not self.shell`.
6. `kohle/app/tui/help.py`: `keymap`, `HelpPopup` (Everywhere and the view;
   the Calendar section arrives in 172). Shell `Binding("question_mark",
   "help", "Keys")`, `action_help`, `help` in `_GLOBAL_ACTIONS`.
7. `get_system_commands`: `Keys` → `shell.action_help`; keep only `Quit` from
   `super()`.
8. `TableEditor`: `key_display="gg"` on the `g` binding.
9. Tests, then `docs/tui.md` and `AGENTS.md` (§9).

New tests:

- `tests/test_tui_shell.py`: no `TabbedContent`, `Tabs`, `TabPane` or `Footer`
  is mounted; the header names each view as `1`–`5` show it, and the ledger
  path and the `READER` badge; `:` `networth` `enter` shows Net worth (wait for
  the palette's list with `until`), the header names it and its chart mode is
  unchanged; the palette offers no Statement; `escape` walks the back stack
  and does nothing at the bottom; `h`, `l`, `left`, `right` on Net worth,
  Budget and History leave the view unchanged; `i`, `r`, `u`, `ctrl+r`, `q`
  keep working.
- `tests/test_tui_help.py`: `?` lists exactly the non-system
  `shell.active_bindings` keys, on each view and with a range field focused
  (opened through the palette's `Keys`); `v` reads `Chart`, then `Table`;
  Spending's `escape` reads `Up` when drilled; `escape` and `?` close it; `?`
  typed in a date field and in the filter goes into it; while it is open `1`,
  `r`, `u`, `ctrl+r`, `q` and `ctrl+p` do nothing; at 80×24 it fits and
  scrolls with `j`.
- Browsing, the help and switching write no group, writer and reader (extend
  `tests/test_tui_shell.py::test_browsing_leaves_list_operations_unchanged`
  with `?`, `escape`, digits and `escape` back).

Tests edited:

- **(names)** `tests/tui_helpers.py` (`TabPane` in `table`, `chart_text`).
- **(names)** `tests/test_tui_statement.py::test_the_statement_has_no_tab_of_its_own`
  (`_tabs()`, `get_tab`): becomes "the palette and the digits offer no
  Statement".
- **(names)** `tests/test_tui_shell.py::test_escape_at_the_bottom_of_the_tab_stack_does_nothing`:
  renamed `…_of_the_view_stack_…`.
- **(names)** `tests/test_tui_budget_chart.py::test_the_footer_says_where_v_leads`:
  `test_the_help_says_where_v_leads`, through `help_lines`.
- **(names)** `tests/test_tui_net_worth_chart.py::test_the_footer_says_where_v_leads_and_offers_f_and_s_only_on_the_chart`:
  the same, through the help.
- **(names)** `tests/test_tui_spending.py::test_the_tab_the_footer_keys_and_the_palette_entry_exist`:
  `test_the_key_the_help_and_the_palette_entry_exist`; and the module
  docstring's "on tab 7".
- **(names)** `tests/test_tui_spending.py::test_tab_seven_starts_on_thirty_days_ending_today_and_matches_the_cli`:
  renamed `test_spending_starts_on_…`; its body presses `3` and is unchanged.
- **(names)** `tests/test_tui_structure.py::test_footer_keys_appear_in_the_guide`
  and `::test_view_commands_are_footer_bindings_of_their_view` (§8.6).
- `tests/test_tui_budget_chart.py::test_resizing_drops_the_axis_then_the_label_then_the_note_but_never_the_overshoot`:
  its `width + 2` came from the tab pane's inset; with none, resize to the
  chart's own width and keep the `size.width == width` assertion.
- `tests/test_tui_shell.py::test_the_palette_offers_the_screens_and_no_theme_or_screenshot`:
  `Keys` is now ours (its callback opens `HelpPopup`).
- Check, do not expect to change: the too-small tests at `(140, 14)` (Budget
  and Net worth chart regions are still under 10 rows without the tab bar and
  footer: 7 and 8).

### 169 — Accounts as two panes, the right pane following the cursor

Implementation notes, in order:

1. `TableEditor`: `Highlighted` and `_note_cursor` (called at the end of
   `_refresh` and from `on_data_table_cell_highlighted` /
   `on_data_table_row_highlighted`, which are not stopped); the cursor CSS
   (§4.3); `enter` → `toggle` and `action_toggle`; delete `h,left` /
   `l,right`, `action_collapse`, `action_expand`, `RowChosen`,
   `action_choose`; `_MOVES` names `toggle`; `_Grid`'s docstring says `h`, `l`,
   `left` and `right` reach the view.
2. `statement.py`: `StatementView` → `StatementPane(Vertical)` with
   `reload(account)`, `show_account(account)`, `edit_range`, `shift`,
   `focus_table`, its own `kohle` property; heading = account name;
   `NO_ACCOUNT = "No account is highlighted"`; the pane keeps today's
   `Applied` handler (strict parse, query, the use case's refusal) until 171.
3. `accounts.py`: `FOLLOW_DELAY`; `AccountsView` composes the `Horizontal`,
   CSS widths and rule, `TABLES = (accounts_table, statement_table)`, the pane,
   range and shift bindings, `reload`, `focus_table`,
   `on_table_editor_highlighted`, `follow_cursor`, `_stop_follow`. Delete
   `on_table_editor_row_chosen`.
4. `tui.py`: drop the `statement` `VIEWS` entry and `open_statement`; the key
   column becomes `str`; simplify `get_system_commands`' `if key`.
5. `views/__init__.py`: the `View` docstring says a reload reads once per pane.
6. Tests, then docs (§9).

New tests (`tests/test_tui_accounts_panes.py`):

- with two leaf accounts with lines, `j` from the first shows the second's
  lines, equal to `kohle-cli entries-in-period` for it and the range;
- §8.3's four follow tests;
- `enter` on a leaf opens no view (`_current` stays `accounts`) and on a
  parent toggles it; collapsed state and cursor survive `r`;
- `l` focuses the lines; `e` there edits a description; `h` returns to the
  tree with its cursor where it was; `left` / `right` the same; `h` and `l`
  typed into the open filter, the description editor and a range field do not
  change pane;
- `tab` / `shift+tab` reach `from`, `to` and the lines;
- Accounts opens with the tree focused, also after leaving from the right
  pane; the cursor styles (§4.3) differ between the two grids;
- empty ledger: `NO_ACCOUNT`, empty lines, no read; a parent: its name, no
  lines, no error;
- the range starts as the 30 days ending today, survives `j`, `r` and
  `2` then `1`; `f`, `[`, `]` work from both panes;
- after a rename, a description edit, `u` and `ctrl+r`, both panes reload and
  the heading names the highlighted account;
- `QueryAccountStatement.execute` patched to `Err`: the status shows it, the
  lines are empty, the tree keeps its rows, `r` after unpatching restores;
- a reader device browses both panes; `e` in either is refused.

Tests edited:

- **(names)** `tests/test_tui_statement.py` → `tests/test_tui_account_lines.py`:
  `_range`, `_seed` and the `counting` wrapper stay; `StatementView` →
  `pane(app)`; `table_rows(app, "statement")` → `table_rows(app, "accounts",
  1)`; `enter` → none (the first account is highlighted; `j` + `until` where
  another is needed); the heading is `Checking`, not `Statement: Checking`.
  Removed: `test_escape_returns_to_accounts` and
  `test_statement_before_an_account_is_opened` (replaced by the panes tests);
  the 168 version of `test_the_statement_has_no_tab_of_its_own` becomes part
  of `test_tui_shell.py`'s palette test. `test_a_reversed_range_shows_the_clis_message`
  keeps asserting the emptied table until 171.
- **(names)** `tests/test_tui_edits.py::_open_statement` → `_show_lines`
  (`_goto` Checking, `until` the lines, `l`), and `table(app, "statement")` →
  `table(app, "accounts", 1)` in its four users.
- **(names)** `tests/test_tui_guarantees.py::_edit_description` (`enter` →
  `until` + `l`) and `::test_browsing_every_screen_writes_no_group` (`enter` →
  `l`, `h`, a burst of `j`).
- **(names)** `tests/test_tui_graphs_guarantees.py::SCREENS["statement"]` →
  `"account-lines"`: keys `("1",)`, ready = the right pane has rows.
- `tests/test_tui_shell.py::test_collapse_and_expand_the_tree` (`h` / `l` →
  `enter`; the "leaf's `h` goes to its parent" assertion is gone) and
  `::test_collapsed_state_and_cursor_survive_a_reload` (`h` → `enter`).
- Check, do not expect to change: `table(app, "accounts")` and
  `table_rows(app, "accounts")` (index 0) in `tests/test_tui_history.py`,
  `tests/test_tui_edits.py` and `tests/test_tui_shell.py` still reach the tree,
  which comes first in the DOM.

### 170 — Accounts tree columns and `m` move

Implementation notes, in order:

1. `table_controller.py`: the hidden-column editor rule; the
   `EditorOnReadonlyColumn` text.
2. `TableEditor.edit_column(column, header)`; `action_edit` delegates after
   its reader and read-only checks; geometry only for grid columns; context
   cleared in `hide_editor`; `_anchor` only while the inline editor shows.
3. `accounts_table`: `visible(["name", "iban"])`, headers, no `type` render or
   read-only; the `parent_id` editor stays with `parent_choices`.
4. `AccountsView`: `Binding("m", "move", "Move")`, `check_action` (tree
   focused), `action_move`.
5. Tests, then docs.

New tests (in `tests/test_tui_accounts_panes.py` and `tests/test_table_controller.py`):

- the tree's cells are the indented name and the IBAN or `-`;
- `m` on `Groceris` → `home` `enter` moves it under `Home`, as `kohle-cli
  move-account Groceris Home` would (the trees from `ListAccount` match); `u`
  undoes it; `(top level)` is first;
- `m` from the right pane does nothing and the help does not list it;
- while the picker is open the shell's keys and the palette do nothing;
- `m` on a reader is refused with the reader message before the picker;
- the builder rule (§8.2).

Tests edited:

- `tests/test_tui_shell.py::test_starts_and_shows_the_accounts_tree` (two
  columns).
- `tests/test_tui_edits.py`: IBAN is column 1, not 2
  (`test_noop_edit_says_nothing_changed`, `test_iban_clear_and_parent_top_level_choice`,
  `test_a_clearable_editor_is_the_only_one_that_binds_ctrl_x`,
  `test_edits_refused_on_a_reader_device`); the `parent` cell (column 3)
  becomes `m` (`test_move_under_a_parent_with_postings_is_refused`, the parent
  half of `test_iban_clear_…`, whose "the parent column shows Home" becomes
  "Groceris is indented under Home", and the reader test);
  `test_a_read_only_column_cannot_be_edited` moves to a test-only `App` with a
  table of two editable columns and a read-only one;
  `test_the_cell_editor_sits_over_the_cursor_cell_after_scrolling` needs a
  terminal where the 40 % tree is narrower than its two columns (about 60×12
  instead of 24×12) and one `w` instead of two.
- `tests/test_tui_guarantees.py::WRITE_DRIVERS`: `SetAccountIban` column 1;
  `MoveAccount` presses `m` on `Groceris`.

### 171 — Refused ranges keep the last good range and turn the field red

Implementation notes, in order:

1. `journal.py`: `period_range`; `_period_lines` calls it. The CLI oracle and
   `tests/test_tui_row_use_cases.py` stay green.
2. `RangeBar`: `Applied.field` from `event.input`; `refuse`; `show` clears;
   the `-refused` CSS.
3. `StatementPane.check_range` (strict parse + `period_range`) and the
   `Applied` handler of §5.2.
4. `BudgetView`, `SpendingView`, `NetWorthView`: the inline chain becomes
   `check_range`; `map_err` calls `self.bar.refuse(err, event.field)`.
5. Tests, then docs.

New tests (`tests/test_tui_refused_ranges.py`, parametrised over the four
headers where the case applies):

- Accounts: a typed `to` equal to `from` and `enter` keeps the lines (no read
  counted), marks `to` red, and the status equals `kohle-cli
  entries-in-period`'s message for the same texts; then a valid range applies
  and clears it;
- Spending: a `to` after today keeps the bars and marks `to` red; `escape` puts
  the applied range back and clears it;
- a bad date in `from` while `to` was typed marks `from`;
- `r` clears the mark;
- the red is ANSI colour 1, the same as `colours.ERROR` (compare `type` and
  `number` of the rich colours);
- a refused `]` on Spending marks nothing (§12 G4).

Tests edited:

- `tests/test_tui_account_lines.py::test_a_reversed_range_shows_the_clis_message`:
  the lines are kept, not emptied, and `to` is red.
- `tests/test_tui_reports.py::test_budget_range_refusals_are_shown` and
  `tests/test_tui_net_worth_chart.py::test_a_refused_range_shows_the_clis_text_and_keeps_the_chart`:
  add the red-field assertions.
- `tests/test_tui_spending.py::test_brackets_step_by_the_range_length_and_a_step_past_today_is_refused`:
  add that no field is red after the refused step (§12 G4).

### 172 — Calendar popup on the Accounts range, choosing applies the range

Implementation notes, in order:

1. `widgets/date_picker.py`: `shift_months`, `month_lines`, `place`, `BOX`;
   pure tests.
2. `CalendarPopup`: bindings, the `Static` it renders into, `_go`, `choose`
   (refusal → `say`; else `dismiss(day)`), `close`, transparent background,
   offset on mount and resize, border title.
3. `RangeBar(check_range, start_placeholder)`: `applied` set in `show`; the
   `down` binding; `action_calendar`; `_refusal`; `_picked`.
4. All four views construct `RangeBar(self.check_range, …)` (the pane passes
   its own).
5. `help.py`: `calendar_keys` and the Calendar section.
6. Tests, then docs.

New tests (`tests/test_tui_calendar.py`, Accounts):

- `f` `down` opens on `from`'s date; `tab` `down` on `to`'s; a field holding
  text that is not a date opens on the applied date; focusing alone opens
  nothing;
- the keys of §6.3 move the cursor, crossing months and dimmed days;
- from `to` = `2026-03-30`, `]` `enter` puts `2026-04-30` in `to` and the
  lines equal `entries-in-period` for that range, with no further key;
  `to` typed `2026-01-31`, `down` `]` `enter` gives `2026-02-28`;
- on `to`, the `from` day and earlier are dim; on `from`, the `to` day and
  later; `enter` on one leaves the field and the lines unchanged (no read) and
  shows the message applying would show;
- `escape` leaves the field and reads nothing;
- a typed `to` plus `enter` still applies;
- while open, `1`, `r`, `u`, `ctrl+r`, `q`, `?` and `ctrl+p` do nothing;
- at 80×24 the box is inside the screen and the TUI runs; a resize while open
  keeps it inside;
- a reader device: the calendar opens, picks and applies; nothing is written;
- the help lists the Calendar section.

### 173 — Calendar on Spending, Budget and the Net worth chart

Implementation notes, in order:

1. No code is expected: the calendar is live on these headers since 172. A
   fix found by the tests lands here with its test.
2. Tests, then docs.

New tests:

- each header: `f` `down` opens on the field's date (Net worth's emptied
  `from`: today);
- choosing a `to` applies at once: Spending's bars equal `kohle-cli spending`
  for the range;
- the `to` calendar dims tomorrow; `enter` on it leaves the field and the view
  unchanged and shows `to: <tomorrow> is after today`;
- the `to` calendar does not dim the `from` day; choosing it applies a
  one-day range;
- Net worth with `from` emptied: the `to` calendar dims only after today, and a
  chosen `to` applies with `from` still `earliest`;
- §8.4's exactness test over all four headers and both fields.

### 174 — Guarantees, narrow terminal, docs sweep, tape and gif

Implementation notes, in order:

1. `tests/test_tui_panes_guarantees.py` (below).
2. `docs/tui.md` sweep against every key and message; `mkdocs build --strict`
   for both sites.
3. `docs/demo/tui.tape` (§9) and `uv run vhs docs/demo/tui.tape`. If `vhs`,
   `ttyd` or `ffmpeg` is missing, say so rather than commit a stale gif.
4. `AGENTS.md`: check the TUI sentence (changed in 168) and that nothing says
   "tab".

Tests (`tests/test_tui_panes_guarantees.py`):

- **No writes from browsing**, writer and reader (TG 167's `device` fixture):
  every view by digit and by palette, `?` and `escape` on each, a burst of `j`
  and `k` in Accounts with the follow settling, `l`, `h`, `enter` on a parent,
  `/` and `escape`, the calendar opened, moved, refused, chosen and closed on
  all four headers, `[` / `]`. `_snapshot` and `list-operations` unchanged.
- **Every write refused on a reader**: the existing parametrised test over
  `WRITE_DRIVERS`, now with `m`.
- **No regression**: the four CLI oracles; the structural guards (§8.6).
- **80×24**: Accounts shows both panes inside the screen; the calendar opens
  inside it; the help scrolls; each view shows; resizing through 140×40,
  80×24, 60×20, 40×12 and back never raises and leaves `app.is_running`.

---

## 12. Gaps in the spec and the issues

None of these is decided silently. Each says what this design assumes until
the user answers.

- **G1. "The bounds a field may take" is taken as the set of days
  `check_range` accepts.** The calendar evaluates each view's check per day
  instead of a separate `(earliest, latest)` per field. The two agree
  everywhere except one corner: on Spending, Budget and Net worth, when the
  `to` field holds a date after today, every `from` day is dimmed, because
  every `from` would be refused with the `to` message. The spec's table would
  dim only the days after that `to`. **Recommended: accept**, keeping "dimmed
  exactly when applying it would be refused" without exception.
- **G2. A non-date other field dims nothing at all.** That includes the `to`
  calendar's "after today" on Spending, Budget and Net worth when `from` holds
  text that is not a date. Any choice is then refused for that field, which
  turns red with its parse message. **Recommended: accept**: the parse error
  must be fixed first, and the message says which field.
- **G3. "The field just chosen or typed" is the field `enter` was pressed
  in,** or the calendar's field, not the last field edited. Typing in `from`,
  tabbing to `to` and pressing `enter` there marks `to` for a range refusal.
  **Recommended: accept**; tracking the last edit adds state for a rare case.
- **G4. A refused `[` / `]` marks no field.** The fields still show the
  applied range, so nothing in them is wrong; the status line says why, as
  today. **Recommended: accept.**
- **G5. Focus after a successful pick goes where a typed `enter` sends it**
  (the table or chart). The spec's "return focus to the field, and apply the
  range" is read as the calendar closing back onto its field before the range
  applies. After a refused pick the field keeps focus. **Recommended: accept**,
  one path for typed and picked dates. The alternative, staying in the field,
  saves `f` / `tab` before picking the other end, at the cost of a flag on
  `Applied` and a second focus rule.
- **G6. `m` acts only while the tree has focus.** The spec lists `m` under the
  left pane, while `f`, `[` and `]` are explicitly "from either pane".
  **Recommended: accept**; from the right pane `e` edits a description, and an
  `m` that moved the other pane's account would be the only cross-pane edit.
- **G7. `enter` collapse lands in 169, not 170.** 169 takes `h` / `l` from the
  tree for the panes; without `enter` the tree would have no collapse key
  until 170. Issue 170's `enter` criterion is then already met, and its tests
  stay in 170's file. **Recommended: accept.**
- **G8. The calendar is live on all four headers from 172.** `RangeBar` is
  shared, and an optional `check_range` (calendar off when absent) would be a
  temporary branch. 173 is then the three headers' tests, the exactness test
  and their docs. **Recommended: accept.**
- **G9. The focus cursor style applies to every table**, and the unfocused
  cursor is `reverse dim`, not plain `dim`. Plain dim reads as "disabled"
  (History's undone groups). **Recommended: accept.** Alternative: Accounts
  only, other tables keeping Textual's theme colours.
- **G10. The help lists every active binding, including the keys the footer
  hid** (`j`, `k`, `gg`, `w`, `b`, `enter`, `escape`), and the guide guard
  widens from `show=True` keys to all keys. **Recommended: accept**: with no
  footer the help is the only in-app reference.
- **G11. Pane widths**: the tree 40 %, the lines the rest, a faint `│` rule,
  no minimum widths (32 / 48 at 80 columns). **Recommended: accept.**
- **G12. The follow delay is 0.15 s.** **Recommended: accept**; it is one
  constant.
- **G13. A failed right-pane read keeps the heading naming the highlighted
  account** (from the tree row) and empties the table and its rows. The spec's
  "empties the right pane" could also mean a blank heading. **Recommended:
  accept**: the tree still highlights that account.
- **G14. The no-account message is `No account is highlighted`**, for both the
  empty ledger and a filter matching nothing. **Recommended: accept.**
- **G15. The calendar stops at 0001-01-01 and 9999-12-31.** Moves past them
  leave the cursor where it is. **Recommended: accept.**
- **G16. Showing the view you are on is a no-op** (digit or palette), as
  selecting the active tab was; `r` reloads. **Recommended: accept.**
- **G17. `ctrl+r` and `ctrl+p` in a focused range field act as today.** The
  spec's "while an input … is open" is read as the table's cell editor, filter
  and picker (`busy`), which is what it meant before this feature. Range
  fields are always there; printable keys type into them anyway.
  **Recommended: accept.** Alternative: count a focused range field as busy,
  which would also stop the palette's `Keys` from a field.
- **G18. Today is not marked in the calendar.** Reverse and dim are taken by
  the cursor and refused days, and the palette allows nothing else; `t` jumps
  to it. **Recommended: accept.**
- **G19. An Accounts reload reads twice**, once per pane, relaxing TW's "one
  read per reload" to "one per pane". **Recommended: accept.**
- **G20. The Accounts refusal quotes the typed text**, as `entries-in-period`
  does, where today's Statement quoted the ISO form. They differ only for
  shorthand like `2026-3-1`. **Recommended: accept**: "the `kohle-cli
  entries-in-period` message" is then literal.
- **G21. The palette is off while any popup screen is up**, including the
  Import dialog, over which `ctrl+p` opens it today. **Recommended: accept**:
  the dialog has inputs, and the spec turns the palette off while one is open.
- **G22. No reason line inside the calendar.** The refusal shows only in the
  status line, which stays visible and repaints beside the transparent popup.
  **Recommended: accept.** Alternative: also a wrapped reason under the grid,
  as the Import dialog repeats its error.
- **G23. `escape` in either Accounts table goes back to the previous view**,
  not to the other pane; `h` returns to the tree. **Recommended: accept.**
- **G24. Days of the adjacent months are blank in the grid**, since dim means
  refused. **Recommended: accept.**
- **G25. The header reads `kohle  <View>  <path>  READER`**, the view name in
  bold. **Recommended: accept.**
- **G26. Accounts always opens with the tree focused**, even when it was left
  from the right pane. The spec says "opens with the left pane focused".
  **Recommended: accept.**
- **G27. Bold and the frames are read as inside "red, amber, dim and reverse
  only".** The header's view name and the help's section headings are bold, an
  attribute the `READER` badge (`bold reverse`) already uses. The pane rule is
  the foreground at 30 % (a dim line), and the calendar's and help's frames are
  `round $foreground` on `$surface`, the surface the picker and the Import
  dialog already draw on. None adds a hue. **Recommended: accept.**
  Alternative: headings in reverse, the view name plain, and the frames in
  the default border colour.

---

## 13. Implementation notes

Discoveries made while building go here, slice by slice, as in TG §14.

### 168

- **`ContentSwitcher#views` needs `height: 1fr`.** Its default is `height:
  auto`, so with the header docked and the status bar below, the content was
  taller than the screen and the `Shell` grew a 2-cell vertical scrollbar. That
  scrollbar, not a tab pane inset, was why charts were two cells narrower than
  the terminal. `Shell #views { height: 1fr; }` fixes it; the Budget resize test
  then asserts `size.width == width` against the plain terminal width (no
  `width + 2`; the design's "tab pane inset" reason was wrong, the outcome is
  as designed). The `(140, 14)` too-small tests stayed green.
- **Help key names are Textual's display names**: `esc` and `⏎`, not `escape`
  and `enter`, so tests look them up as `esc`.
- **`key_display="gg"` is on `BarChart`'s `g` binding too**, not only
  `TableEditor`'s, since the help lists the chart's bindings and would
  otherwise say `g`.
- **`help_lines` takes the `Pilot`** (`await help_lines(pilot)`), because it
  presses keys; the design wrote `help_lines(app)`.
- `test_every_key_appears_in_the_guide` passes unchanged in substance once the
  `show` filter is gone and the name map gains the §8.6 entries: every key
  was already in the guide.
- First-show reload: `Shell.on_mount` calls `_show`, which reloads Accounts
  after the views are mounted; no `call_after_refresh` was needed (the
  starts-and-shows-the-tree test pins it).
- The Accounts tree still binds `h,left` / `l,right` (collapse and expand) in
  168; those leave in 169. In 168 `h` / `l` on Net worth, Budget and History
  do nothing.
- The cursor-CSS check (§4.3) belongs to 169 and was not touched.

### 169

- **`AccountsView.tree` is `accounts`.** `DOMNode.tree` is a read-only property
  (the DOM debug tree), so the design's `self.tree` does not type-check or
  assign. The `TableEditor` is `self.accounts` (still `id="accounts-tree"`);
  `self.pane` is as designed.
- **The collapse action is `toggle_collapse`, not `toggle`.** `DOMNode` already
  defines `action_toggle(attribute_name)`, so an `action_toggle()` fails mypy's
  override check. Binding `enter` -> `toggle_collapse`; `_MOVES` names it.
- **The cursor CSS selectors beat `DataTable`'s** with no change: a test reads
  `get_component_rich_style("datatable--cursor")` on both grids (reverse only
  when focused, reverse and dim when blurred).
- **Tests that move the tree and then arm a reader-refusal guard** (`_goto` in
  `tests/test_tui_edits.py`) now call `_stop_follow()` and `follow_cursor()`
  at the end, so a 0.15 s follow timer cannot fire a `QueryAccountStatement`
  after the guard is armed.
- `StatementPane` keeps today's `Applied` handler (strict parse, query) and its
  emptying of the table on a refused range, until 171.
- No change to `AGENTS.md`: slice 168 already dropped "on its own tab".

### 170

- **`CellContext` gained `header`, and `geometry` may be `None`.** A hidden
  column has no cell, so the picker title (`Choose parent`) cannot be looked up
  from the policies as `_header` did; `edit_column(column, header)` stores the
  header on the context and `_header` is gone. `TableCellEditor.show` asserts a
  geometry (only a column in the grid reaches the inline editor).
- **`_anchor` also checks `cell_editor.display`**, so a picker open on a hidden
  column never asks for geometry, as §4.7 says.
- **`edit_column` repeats the reader check** that `action_edit` already makes,
  because `m` calls it directly; `action_edit` keeps its own so the reader
  message still wins over "cannot be edited".
- **`AccountsView.check_action` returns `True` for every other action**, since
  `View` defines none.
- **`test_a_read_only_column_cannot_be_edited`** runs on a test-only `App`
  (`_PairApp` in `tests/test_tui_edits.py`) that stubs `reader` and `say`.

### 171

- **`check_range` returns the widened error type** `ParseError | RangeError`
  (or `| EndDatePrecedesStartDateError` on Accounts); `RangeError` also has a
  `field`, but only `ParseError` picks the field, as §5.3 says. So a `to`
  after today refused while `enter` was pressed in `from` marks `from`; tests
  focus `to` first.
- **`StatementPane._apply_typed` kept** (applies, then focuses the table);
  `QueryAccountStatement` still calls `period_range` through `_period_lines`
  with ISO texts.
- `test_the_red_is_the_error_red` compares Textual's computed `ansi_red` to
  Rich's `red` (`ansi == number`).

### 172

- **`month_lines` uses `monthdayscalendar`, not `monthdatescalendar`**: the latter builds dates of the adjacent months and raises `ValueError` when the cursor is in December 9999 (the spec's end-of-time case), so the grid is built from day numbers and blanks.
- **`CalendarPopup` keeps its field in `under`**, not `anchor`: `Screen.anchor` is a Textual method.
- **`RangeBar`'s `down` binding reads `Open the calendar`** (`show=False`); the help's Calendar section groups `RangeBar` and `CalendarPopup` bindings by action, as `keymap` does, and `Shell.action_help` appends it after `keymap`.
- **`RangeBar` takes `check_range` first**; the four views pass `self.check_range`, so Spending, Budget and Net worth open the calendar already (tests and docs in 173).
- **Tests**: `tests/test_date_picker.py` (pure), `tests/test_tui_calendar.py` (Accounts). The structural key-in-guide test needed `{`, `}`, `t` and `down` documented, which the new docs section does.

### 173

- **No code changed**: the calendar was already live on the three headers from 172; this slice is `tests/test_tui_calendar_views.py` and the docs wording.
- **The exactness test runs both fields on four headers**: Spending, Budget, Net worth with `from` emptied, and Net worth with a typed `from` (`2026-02-01`). The view's use case is wrapped by patching `execute` on its class; the other field is put back with `bar.show(applied)` each day, and the view's own range attribute is not restored (the refusal depends on the field texts and today only). The file takes about three minutes, nearly all of it this test (one key press and pause per day, 8 cases of about 100 days).
- **`docs/tui.md`**: each of the three range descriptions gets a calendar bullet; "Dates and the calendar" gains a paragraph on what the three dim, the one-day range, the tomorrow refusal and the every-`from`-dims case (§12 G1).

### 174

- **`tests/test_tui_panes_guarantees.py`** adds: browsing writes no group on a writer and on a reader (digits, palette, `?`, tree moves, `l`/`h`/`enter`, filter, the calendar opened, moved, chosen, refused and closed on all four headers, `[`/`]`) with `_snapshot`, `list-operations` and the group count unchanged; the 80x24 pilot (both panes, status bar on screen before and after `u`, calendar inside the screen, each view shows); and resizing through 140x40, 80x24, 60x20, 40x12 and back. It reuses the `ledger` fixture and helpers of `test_tui_guarantees.py`. The `m` reader refusal and the structural guards were already in place.
- **The calendar moves back (`h`, `k`) before choosing**, since on Net worth with `from` emptied the cursor starts on today and a later day is refused.
- **The tape uses `[` in the Spending calendar, not `]`**: the `from` is 2026-11-13 and the `to` 2026-12-12, so `]` lands after the `to`, is refused, and the modal stays open for the rest of the tour (the first recording stalled there).
- **`docs/tui.md`**: sections reordered to the view order (Accounts, Net worth, Spending, Budget, History, Import); the shell bullet no longer names tabs or a footer; "Narrow terminals" gains the 80 by 24 paragraph. README caption names the panes, help and calendar.
- **`docs/demo/tui.gif`** regenerated with `uv run vhs docs/demo/tui.tape` (about 1.5 MB, 1500x800, 29 s); frames show the panes, header, help, command palette, Net worth chart, the calendar and Budget.

## Gaps accepted

G1 to G27 are accepted as recommended (user, 2026-12-12). G7 moves `enter`
collapse from issue 170 into issue 169, so the tree can expand and collapse
once `h` / `l` leave it.
