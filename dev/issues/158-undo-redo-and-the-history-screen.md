# [feat] Undo, redo and the history screen

First of part 3: global undo and redo and a history screen. Depends on 153.

## Acceptance Criteria

- `u` and `ctrl+r` undo and redo the newest group in the whole ledger, as CLI `undo` and `redo` do, with no confirmation.
- After either, the status bar shows the reverted group's label and the current screen reloads.
- A refused undo or redo shows the message naming the blocking groups and writes nothing.
- The history screen lists groups from `ListOperations` with time, label and whether each can be undone, and `u` undoes the selected group.
- On a reader device undo and redo are refused with the `DeviceIsReader` message before any use case runs.
- The guide page covers the screen and the keys.
