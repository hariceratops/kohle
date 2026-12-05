# [feat] Undo and redo keep the tree valid

Any undo or redo, of any kind of group, is refused when the rows it restores or re-points would break a tree rule. Built before 148 and 149. Spec: edit-and-update.

## Acceptance Criteria

- An undo or redo is refused, naming the reason and writing nothing, when it would leave postings or a live rule on an account that has children.
- It is likewise refused when it would give a bucket a child or leave two live accounts with the same normalised IBAN.
- Record to Groceries, `undo`, add a child under Groceries, then `redo`: refused.
- Retire a rule on Food, give Food a child, then `undo` the `apply-rules`: refused.
- Redo of an `add-account` whose IBAN or parent is no longer allowed is refused.
- Add Savings with an IBAN, `undo`, add Spare with the same IBAN spelled differently, then `redo`: refused.
- A ledger that already breaks one of these rules does not block an undo that does not affect it.
- The guide's undo section describes the new refusals.
