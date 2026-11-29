# [feat] Undo created accounts, units, split groups and rules

Undo covers the setup commands, and refusal (b) is added: a live row that references something the group created blocks the undo. Depends on 140.

## Acceptance Criteria

- Undo works for `add-account`, `add-unit`, `add-group`, and rule creation or retirement through `apply-rules` and `edit-rules` (`remove-rule` was removed by `retire-quick-rule-commands`).
- After undoing `add-account`, adding an account with the same name works again; account-name uniqueness applies to live accounts only.
- Refusal (b): after recording an entry to account X, undoing X's creation is refused, names the record group, and writes nothing.
- Refusal (b) in both directions (design §16.4): an undo or redo that would leave a live row referencing a row whose creation is undone is refused.
- The read guard covers accounts, units and split groups (the filter itself lands in 140).
- The guide's accounts page shows fixing a typo'd account with `undo`.
