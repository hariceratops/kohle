# [feat] Spending report and `kohle-cli spending`

A read use case that reports net spending per expense account over a range, and the CLI command that prints it. Reuses the budget's lot-cost valuation and account partition. Depends on nothing.

## Acceptance Criteria

- The use case returns net spending (debits minus credits, valued like `budget`) per expense account over an inclusive range, and reads no prices.
- A category's figure is the sum of its subtree. The top level is expense accounts with no expense-type parent; drilling lists a category's direct children.
- People are left out, `Unclassified Expense` is its own top-level row, and accounts that net below zero are returned separately.
- `kohle-cli spending [--from] [--to]` prints every level the TUI can drill to, defaulting to the 30 days ending today.
- A `to` after today or a `from` after the `to` is refused with `budget`'s messages; a one-day range is allowed.
- Over a capped account's cap period, its figure equals that period's `spent` in `kohle-cli budget`; a refund lowers a category's figure.
- Every other CLI command's output is unchanged.
- The use case sits under the price guard.
