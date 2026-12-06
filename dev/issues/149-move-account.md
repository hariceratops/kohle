# [feat] `move-account`

An account can be moved to another parent without breaking the tree or kohle's own lookups. Depends on 146 and 150. Spec: edit-and-update.

## Acceptance Criteria

- `move-account` moves an account under another parent or to the top level; the types need not match.
- A move is refused, writing nothing, when the new parent has postings, is targeted by a live rule, or is `Unclassified Expense`, `Unclassified Income` or `Pending Remittances`.
- A move is refused when it would create a cycle, move an account into or out of the `People` subtree, or move one of kohle's four own accounts.
- `add-account --parent` also refuses a parent that a live rule targets or that is one of the three buckets.
- A move is one labelled group that undoes and redoes; moving to the current parent writes nothing and says so.
- Undo or redo of a move is refused when it would create a cycle, or restore a parent that has postings, is targeted by a live rule or is a bucket.
- Move Groceries from Food to Home, record to Food, then `undo` the move: refused.
- Record to Food, `undo`, move Groceries under Food, then `redo`: refused.
- The guide has checked `console` examples with fictional data.
- The guide shows how to give an account with entries a child, as a checked example: rename it, `add-account` a new parent under the old name, `move-account` the old one under it.
