# [feat] Label each operation group and show the label in `list-operations`

Groups record which command wrote them and which group they undid, so the CLI and a later TUI can pick a group to undo. Groups recorded before this feature are marked as not undoable. Spec: `dev/specs/undo-delete-edit.md`, slice 1.

## Acceptance Criteria

- Before any code change, a no-regression oracle of every command's output is captured from the pre-feature code (design §16.2); the two existing oracle comparisons stop comparing `list-operations` blocks.
- A migration adds `label`, `undoes_group_id` and `undoable` to `operation_groups` and `after_state` to `operations` (design §11, migration a); existing groups get `undoable = false`; the downgrade removes them.
- Every use case that writes sets a label of its operation and key arguments, set in the use case so the CLI and TUI show the same text (e.g. "import-statement Checking (42 entries)", "reclassify 118 → Groceries").
- `list-operations` shows the group, time, label, and which group undid it.
- Groups from before the migration have no label and `list-operations` marks them "not undoable" (recognised by `undoable = false`, not by a missing label).
- `init` and `migrate` write no undoable group.
- The guide page for `list-operations` is updated with a checked `console` example using fictional data.
