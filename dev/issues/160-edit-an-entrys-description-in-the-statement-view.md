# [feat] Edit an entry's description in the statement view

`SetEntryDescription` from the statement screen. Depends on 154 and 159.

## Acceptance Criteria

- `e` on a statement row edits the entry's description through `SetEntryDescription`.
- An edit of an imported entry is refused with the use case's message and the editor stays open.
- A no-op edit and a refusal behave as in 159, and the edit is undoable.
- On a reader device it is refused with the `DeviceIsReader` message.
- The guide page covers the edit.
