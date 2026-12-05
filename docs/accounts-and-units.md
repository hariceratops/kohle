# Accounts and units

Accounts say where money and holdings are; units say what they are counted in.
Every entry kohle records, covered in [Recording entries](recording-entries.md),
moves quantities of units between accounts.

## Accounts

An account has a name, a type and, optionally, an IBAN. The type is one of
`asset`, `liability`, `income` or `expense`; leave `--type` out and you get
`expense`, so give it explicitly for money you hold. Names are unique across
the whole ledger, even between different parents, because commands refer to an
account by its name alone. An IBAN is unique too.

A fresh ledger is not empty. It already has one account, `People`, which is the
root for the people you share costs with. Leave it alone for now;
[People and splitting](people-and-splitting.md) explains it.

```console
$ kohle-cli list-accounts
account    type    iban
---------  ------  ------
People     asset   -
$ kohle-cli add-account Checking --type asset --iban DE89370400440532013000
Added account Checking (asset) with id 2
$ kohle-cli add-account Cash --type asset
Added account Cash (asset) with id 3
$ kohle-cli add-account Cash --type asset
Error: Account Cash already exists
```

The IBAN is optional and kohle only stores it: it is a label for your own
reference, not something an import is matched against.

### Fixing a mistyped account

`rename-account OLD NEW` gives an account another name. Everything recorded
against the account stays with it, so caps, entries and balances read the same
under the new name:

```console
$ kohle-cli add-account Checking --type asset
Added account Checking (asset) with id 2
$ kohle-cli add-account Groceris
Added account Groceris (expense) with id 3
$ kohle-cli record 2026-03-05 "Corner shop" 80 --from Checking --to Groceris
Recorded 80 EUR: credited Checking, debited Groceris
$ kohle-cli set-cap Groceris 200 "day 1" --from 2026-01-01
Set cap on Groceris from 2026-01-01: 200.00, day 1
$ kohle-cli rename-account Groceris Groceries
Renamed account Groceris to Groceries
$ kohle-cli list-caps
account    from           cap  rule
---------  ----------  ------  ------
Groceries  2026-01-01  200.00  day 1
$ kohle-cli entries-in-period Groceries 2026-03-01 2026-03-31
  entry_id  date        description    counterparty    side      quantity  unit      value
----------  ----------  -------------  --------------  ------  ----------  ------  -------
         1  2026-03-05  Corner shop    -               dr           80.00  EUR       80.00
$ kohle-cli balance Groceries
unit                     quantity  price    price date      market value  status      average cost
---------------------  ----------  -------  ------------  --------------  --------  --------------
EUR                         80.00  -        -                      80.00  -                   1.00
Total (base currency)       80.00  -        -                      80.00  -                   -
$ kohle-cli rename-account Groceries Groceries
Account Groceries already has that name; nothing changed
$ kohle-cli undo
Undid group 6: rename-account Groceris → Groceries
$ kohle-cli list-caps
account    from           cap  rule
---------  ----------  ------  ------
Groceris   2026-01-01  200.00  day 1
$ kohle-cli redo
Redid group 6: rename-account Groceris → Groceries
```

The new name is trimmed. It cannot be empty or the name of another account.
Renaming an account to the name it already has changes nothing and adds nothing
to `list-operations`. Otherwise a rename is one group, which
[`undo` and `redo`](undo.md) take back and put back. Undoing it is refused once
another account has taken the old name.

Four names are reserved, because kohle finds its own accounts by them:
`People`, `Unclassified Expense`, `Unclassified Income` and
`Pending Remittances`. No account can be renamed to or from one of them, even
before an account of that name exists. The match is exact, including case.

```console
$ kohle-cli add-account Sundries
Added account Sundries (expense) with id 2
$ kohle-cli rename-account Sundries "Unclassified Expense"
Error: 'Unclassified Expense' is reserved: kohle finds its own account by that name
$ kohle-cli rename-account People Friends
Error: 'People' is kohle's own account and cannot be renamed
```

A rename does not reach text that already holds the old name:

- a rule file written out before the rename is refused by `apply-rules` as
  stale, when one of its rules names the account. A fresh `show-rules` shows the
  new name;
- your own scripts that pass the old name no longer find the account;
- the labels in `list-operations` keep the names used at the time.

An account that nothing uses yet can also be taken away with `undo` and added
again under the right name:

```console
$ kohle-cli add-account Chekcing --type asset
Added account Chekcing (asset) with id 2
$ kohle-cli undo
Undid group 2: add-account Chekcing
$ kohle-cli add-account Checking --type asset
Added account Checking (asset) with id 3
$ kohle-cli list-accounts
account    type    iban
---------  ------  ------
Checking   asset   -
People     asset   -
```

Only live accounts count for the name, so the mistyped one does not stand in
the way. Once something has been recorded to an account, adding it cannot be
undone until those entries are: the message names the group
([Undo and redo](undo.md) explains it), and a rename is the simpler fix. Undoing
the addition works for `add-unit` and `add-group` too.

### Account trees

`--parent` puts an account under another one, so that related accounts can be
read together. A common use is a virtual envelope: a sub-account of `Cash`
that sets aside money for one purpose, such as groceries, without a second
bank account behind it.

`list-accounts` draws the tree, marking a parent with a trailing `/`. Name an
account to see just its subtree:

```console
$ kohle-cli add-account Cash --type asset
Added account Cash (asset) with id 2
$ kohle-cli add-account Groceries --type asset --parent Cash
Added account Groceries (asset) with id 3
$ kohle-cli add-account Rent --type asset --parent Cash
Added account Rent (asset) with id 4
$ kohle-cli list-accounts
account       type    iban
------------  ------  ------
Cash/         asset   -
|- Groceries  asset   -
|- Rent       asset   -
People        asset   -
$ kohle-cli list-accounts Cash
account       type    iban
------------  ------  ------
Cash/         asset   -
|- Groceries  asset   -
|- Rent       asset   -
```

Only the unmarked accounts, the leaves, can be posted to. An entry that names
`Cash` here is refused, because the money has to sit in one of its envelopes:

```console
$ kohle-cli add-account Cash --type asset
Added account Cash (asset) with id 2
$ kohle-cli add-account Groceries --type asset --parent Cash
Added account Groceries (asset) with id 3
$ kohle-cli add-account Checking --type asset
Added account Checking (asset) with id 4
$ kohle-cli record 2026-03-05 "Top up" 50 --from Checking --to Cash
Error: Account id 2 has children and cannot be posted to directly
```

So make the envelopes before the first posting. An account that already has
postings cannot become a parent, because those postings would stay on it with
no way to post to it or move them:

```console
$ kohle-cli add-account Cash --type asset
Added account Cash (asset) with id 2
$ kohle-cli add-account Checking --type asset
Added account Checking (asset) with id 3
$ kohle-cli record 2026-03-05 "Top up" 50 --from Checking --to Cash
Recorded 50 EUR: credited Checking, debited Cash
$ kohle-cli add-account Groceries --type asset --parent Cash
Error: Account 'Cash' already has postings and cannot become a parent; its postings would be stranded on it
```

Reading is different: a report on a parent rolls up everything beneath it,
which is why `balance Cash` totals all the envelopes.

## Units

A unit is what a quantity is counted in. There are three kinds: `currency`,
`security` and `commodity` (grams of gold, for instance). A unit has an
identifier, which is what you type everywhere else, and a free-text name.

EUR is the base unit. Every value in kohle, and every balance in a report, is
expressed in it. You never add it: kohle creates it the first time an entry
uses it, so a new ledger lists no units at all. Any other unit you hold has to
be added before it can be used:

```console
$ kohle-cli list-units
$ kohle-cli add-unit ACME "Acme Global Equity" --kind security
Added unit ACME (security) with id 1
$ kohle-cli add-unit GOLD-G "Gold, grams" --kind commodity
Added unit GOLD-G (commodity) with id 2
$ kohle-cli list-units
1: ACME (security) Acme Global Equity
2: GOLD-G (commodity) Gold, grams
$ kohle-cli add-unit ACME "Acme again"
Error: Unit ACME already exists
```

`--kind` defaults to `security`. The identifier is the name you type in
entries and see in reports. The symbol a price source knows a security by is
a separate thing, bound to the unit later, as described in
[Prices](prices.md).

Units are what make an account hold more than money. Once `ACME` exists,
[an entry can carry it](recording-entries.md#buying-and-selling-units), and
the account that received it holds a quantity of `ACME` beside its euros.

### Renaming a unit

`rename-unit IDENTIFIER NAME` changes the name that `list-units` shows. The
identifier and the kind stay as they are, so entries, rule files and price
sources are unaffected:

```console
$ kohle-cli add-unit ACME "Acme Global Equity" --kind security
Added unit ACME (security) with id 1
$ kohle-cli rename-unit ACME "Acme World Equity"
Renamed unit ACME to Acme World Equity
$ kohle-cli list-units
1: ACME (security) Acme World Equity
$ kohle-cli rename-unit ACME "Acme World Equity"
Unit ACME is already named Acme World Equity; nothing changed
$ kohle-cli rename-unit ACME ""
Renamed unit ACME to ACME
$ kohle-cli undo
Undid group 4: rename-unit ACME: Acme World Equity → ACME
$ kohle-cli list-units
1: ACME (security) Acme World Equity
```

The new name is trimmed, and an empty one falls back to the identifier, as with
`add-unit`. Names need not be unique. Giving a unit the name it already has
changes nothing; otherwise a rename is one group, which
[`undo` and `redo`](undo.md) take back and put back.

### Currencies

A unit of kind `currency` other than EUR is held in lots, the way a security
is: each remittance creates a lot of the currency at the euros actually sent,
so its cost is exact and does not depend on any rate fetched later. No
currency is built in; add the one you hold, for example an Indian rupee:

```console
$ kohle-cli add-unit INR "Indian rupee" --kind currency
Added unit INR (currency) with id 1
```

[Sending money abroad](recording-entries.md#sending-money-abroad) shows how
to put it into an account, and
[Buying with a currency](recording-entries.md#buying-with-a-currency) how a
purchase paid in it takes its cost from those lots. A currency moved between your own accounts keeps each lot's date and cost
([Moving a currency between your own accounts](recording-entries.md#moving-a-currency-between-your-own-accounts)),
and a currency cannot be held by a `People` account: an entry putting one there
makes `positions`, `realised`, `balance` and `net-worth` fail, naming the
entry. Until it has a price source, a currency holding is
valued at its cost and says so in `balance`, like a security with no close.

Every option of `add-account`, `add-unit` and the list commands is in the
[command reference](reference.md).
