# TUI findings from hands-on use

Findings from using the TUI against real statements. Append as more come in.
Each is a user observation, not yet a decision.

## Findings

1. **Statement tab is redundant.** The statement is reached with `enter` on an
   account in Accounts, and the tab is empty until then. Remove the tab; the
   statement stays as the view `enter` opens.
2. **Import should be a dialog, not a tab.** A dialog is more intuitive for a
   one-off action than a view that sits in the tab bar.
3. **Reorder the tabs.** Accounts, Net worth, Spending, then Budget.
4. **Statement `side` column is too verbose.** `dr`/`cr` should go; a positive
   or negative sign on the amount reads better.

5. **Accounts show no balance.** The accounts table lists name, type, IBAN
   and parent, but no balance for asset or expense accounts. A balance exists
   only per account, through `kohle-cli balance NAME` (`QueryValuedBalance`);
   there is no read that returns every account's balance at once.

   **Decided:** ship `tui-panes-layout` first, then add the balance as a
   `change`. An asset account's balance is its holdings valued in the base
   currency, as `balance` shows; a parent shows the sum of its subtree. The
   balance sits in the right pane, at the very right, at the top and at the
   bottom. The top right is the balance at the start of the range and the
   bottom right the balance at its end (opening and closing, as on a bank
   statement), so the two reconcile with the lines between them; this needs a
   balance as of a date, which `balance` does not offer today (it values at
   today). An expense account shows the same pair unless the user says
   otherwise.

## Considerations

- **Tab keys renumber.** `1`..`7` are bound by position today (`VIEWS` in
  `kohle/app/tui/tui.py`), so removing two tabs and reordering moves every key.
  `docs/tui.md`, the guard tests and `docs/demo/tui.tape` (and its gif) all
  name the old keys.
- **Where History goes** is not stated. It is currently tab 6, after Import.
- **Sign convention for finding 4.** The statement shows the raw debit or
  credit flag. A signed amount needs a rule: sign by the effect on this
  account's balance (a deposit into an asset is `+`), which flips meaning
  between asset and liability, income and expense accounts. The CLI's
  `entries-in-period` shows the same lines, so the two should agree.
- **Import as a dialog** keeps the reader-device rule: a reader device browses
  only, so the dialog is refused there as the tab's write action is today.
- The palette (`View.COMMANDS`) and its guard test list the views and need to
  follow.

## Open questions

- Where History sits in the new order (the recommendation: last).
- The sign rule for the statement amount, and whether the CLI listing should
  change with it.
- Whether the import dialog opens from a key, the palette, or both.
