# [feat] Edit account name, IBAN and parent in the accounts view

Cell edits in the accounts tree through the `edit-and-update` use cases, with the edit-specific error behaviour. Depends on 158.

## Acceptance Criteria

- `e` edits the cell: name through `RenameAccount`, IBAN through `SetAccountIban` with an explicit way to clear it, and parent through `MoveAccount` chosen in a fuzzy picker over account names with an explicit top-level choice.
- Text-to-value parsing lives in one app-layer module shared with the CLI, separate from `kohle/infrastructure/value_codec.py`.
- A value that does not parse is refused before any use case runs, with a message naming the field.
- A refused edit, such as a duplicate name or a move under a parent with postings, shows the use case's message, keeps the editor open with what was typed, and writes nothing.
- A no-op edit writes nothing and says that nothing changed.
- Renaming Groceris to Groceries and pressing undo shows Groceris again; redo shows Groceries.
- On a reader device every edit is refused with the `DeviceIsReader` message.
- The `ctrl+d` delete binding is gone.
- The guide page covers the edits.
