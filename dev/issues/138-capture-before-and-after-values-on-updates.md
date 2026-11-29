# [feat] Store each update's before and after values

`crud_update` records one Operation per changed column, holding the column name in `field`, the before-value in `state`, and the after-value in a new column. After this issue the audit trail is complete and readable even if no later slice lands. Depends on 137.

## Acceptance Criteria

- The after-value column `after_state` exists (added by 137's migration).
- `kohle/infrastructure/model_serde.py` gains public `encode_value` and `decode_value(column, text)`; `""` stays `""`, `date` decodes, and both deserializers call `decode_value` instead of their duplicate converters (design §3.4).
- `tests/test_model_serde.py` round-trips every column type in use, including `""` and `date`.
- An update that changes no column records nothing.
- An update records one Operation per changed column; creates and deletes carry no values.
- `list-operations` shows each change, e.g. "cap 12: amount 200 → 250".
- A guard test fails any runtime write recorded without its before-values.
