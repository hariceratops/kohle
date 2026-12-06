# [test] Guarantees that cover the whole TUI feature

Closes the spec's feature-wide guarantees that no single slice owns. Depends on 153 to 160.

## Acceptance Criteria

- Every CLI command gives exactly today's output.
- Browsing every screen leaves `list-operations` unchanged.
- A crash part-way through a TUI write leaves the ledger unchanged and records no group.
- Every write action, import, edit, undo and redo, is refused on a reader device with the `DeviceIsReader` message and runs no use case.
- No `Result` error from any screen exits the TUI or shows a traceback.
- The TUI guide page lists every screen, the key bindings and the reader-device behaviour with fictional data and no checked `console` examples, and `AGENTS.md` and the README no longer say the TUI is unwired.
