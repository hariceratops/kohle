# [feat] `set-account-iban`

An account's IBAN can be set or cleared, and two accounts can no longer hold one IBAN spelled differently. Depends on 146 and 150. Spec: edit-and-update.

## Acceptance Criteria

- `set-account-iban` sets the IBAN, stored as typed; an explicit option clears it, and an empty string does not.
- `set-account-iban` and `add-account` refuse an IBAN whose normalised form equals another live account's.
- Each change is one labelled group that undoes and redoes; setting the current value writes nothing and says so.
- Undo or redo of an IBAN change that would restore a normalised clash is refused, names the reason and writes nothing.
- The guide has checked `console` examples with fictional IBANs.
