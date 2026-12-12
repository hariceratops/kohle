# [feat] Accounts as two panes, with the right pane following the cursor

Accounts shows the accounts tree on the left and the highlighted account's lines on the right, replacing the hidden Statement view. Depends on 168.

## Acceptance Criteria

- The right pane has a heading naming the highlighted account, the `from`/`to` header and the table of its lines, with today's Statement columns, signs and description edit.
- `j`/`k` in the left pane shows the next account's lines, equal to `kohle-cli entries-in-period` for that account and range; after a burst of `j` the right pane names the highlighted account, with no read per keypress; each load is one `QueryAccountStatement` through `KohleApp.read`.
- `h`/`l` (and the arrows) move between panes, Accounts opens with the left pane focused, `tab`/`shift+tab` reach the range fields and the right table, and `h`/`l` type into an open input, picker or filter instead.
- The left pane keeps showing the highlighted account while the right pane has focus, told apart without colour (reverse and dim).
- `enter` on an account opens no other view: it toggles collapse on a parent and does nothing on a leaf; collapsed accounts and the cursor survive a refresh. The Statement view, its hidden tab and `open_statement` are removed.
- An empty ledger or a filter matching nothing shows a message in the right pane, and a parent account shows its name and an empty table; neither is an error.
- The range starts as the 30 days ending today and survives cursor moves, `r`, and leaving and returning; `f`, `[` and `]` work from either pane.
- After a write (account edit, description edit, undo, redo) both panes reload and the right pane still shows the highlighted account; a failed right-pane read shows its message and empties only the right pane.
- Works on a reader device, every write refused; `docs/tui.md` replaces the Statement section in this commit.
