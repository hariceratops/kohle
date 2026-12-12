# [feat] Accounts tree columns and `m` move

The left pane shows the account and IBAN only and `m` moves an account (assumption A5); `enter` collapse landed in 169 (gap G7). Depends on 169.

## Acceptance Criteria

- The tree shows the account name, indented by parent, and the IBAN with `-` for none; the `type` and `parent` columns are gone; `e` edits the name or IBAN and `w`/`b` move between the two columns.
- `m` on the highlighted account opens the parent picker, with `(top level)` first, and moves the account as `kohle-cli move-account` does; `u` undoes it.
- `m` is refused on a reader device before any input opens, with the message `kohle-cli` prints, and the write guarantee tests name it.
- `docs/tui.md` describes the columns and `m` in this commit.
