# [feat] `rename-unit` and `rename-group`

A unit's display name and a split group's name can be edited. Depends on 146. Spec: edit-and-update.

## Acceptance Criteria

- `rename-unit` changes the name `list-units` shows; the identifier and kind never change.
- A unit name is trimmed; an empty one falls back to the identifier, as in `add-unit`.
- After `rename-group`, `split-line --group` and `settle-up --group` find the group by the new name.
- A group name is trimmed; an empty or already taken one is refused.
- Each call is one labelled group that undoes and redoes; an edit to the current value writes nothing and says so.
- The guide pages have checked `console` examples for both commands.
