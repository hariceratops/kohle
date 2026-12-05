# [feat] `rename-account`

An account's name can be fixed without losing history. This is the first edit use case and sets the shape the others follow: keyed by id, one labelled group per call, with the CLI resolving the name. Spec: edit-and-update.

## Acceptance Criteria

- After `rename-account Groceris Groceries`, `balance Groceries`, `list-caps` and `entries-in-period` show the same figures under the new name.
- The rename is one operation group with a label naming old and new name; `undo` restores the old name everywhere and `redo` the new one.
- The new name is trimmed; an empty name or one held by another live account is refused and nothing is written.
- `People`, `Unclassified Expense`, `Unclassified Income` and `Pending Remittances` are reserved: renaming to or from any of them is refused, even when no account holds the name yet. Renaming one to its own name is a quiet no-op.
- Renaming to the current name succeeds, says nothing changed and leaves `list-operations` unchanged.
- Undoing a rename is refused when a live account has since taken the old name.
- The guide has checked `console` examples with fictional data and states what a rename does not reach: rule files rendered earlier, the user's scripts, audit-trail labels.
- `test_undo_guarantees` runs the edit commands after its oracle script, which stays unedited, so its every-write-command check passes.
