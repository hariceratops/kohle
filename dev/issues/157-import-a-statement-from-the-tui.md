# [feat] Import a statement from the TUI

Part 2 of `tui-wiring`: the first write from the TUI. Depends on 153.

## Acceptance Criteria

- A form takes an installed importer plugin, the cash account, the instrument account (broker plugins only) and a typed file path. A file tree is not built.
- It runs the same plugin call and `ImportStatement` as `kohle-cli import-statement`, with the orchestration moved to a shared app-layer home rather than copied.
- On success it reports the number of entries imported and `list-operations` shows one group. The entries match `import-statement` on a copy of the same ledger.
- A plugin error, an unreadable file, an unknown account, a validation failure and a failure part-way each show the error, write nothing and leave the TUI open.
- On a reader device the import is refused with the `DeviceIsReader` message before any use case runs.
- The guide page covers the screen.
