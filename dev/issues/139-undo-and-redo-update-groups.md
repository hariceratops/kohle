# [feat] `undo` and `redo` for update groups

Undo restores before-values through frontend-neutral undo and redo use cases that return what they reverted; the CLI gains `undo` and `redo`. Depends on 137 and 138.

## Acceptance Criteria

- After `set-cap` changes Groceries from 200 to 250, `undo` makes `list-caps` show 200; `redo` makes it show 250.
- `undo GROUP` reverts a named group.
- A bare `undo` takes the newest group that is not undone and not itself an undo; if that group cannot be undone it refuses and says why, never skipping to an older group.
- `redo` reverts the newest undo; a new write does not clear redo.
- Each undo or redo is recorded as one group, linked to the group it reverted.
- Refusal (a), as refined in design §7.1: if a later live group touched the same entity, the undo is refused, names the blocking groups, and writes nothing; a live undo whose target is also later than the group being undone does not block.
- Groups from before this feature are refused; a reader device refuses `undo` and `redo` through the existing guard.
- The guide gains an undo and redo section with checked `console` examples using fictional data.
