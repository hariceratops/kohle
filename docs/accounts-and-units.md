# Accounts and units

Accounts say where money and holdings are; units say what they are counted in.
Every entry kohle records, covered in [Recording entries](recording-entries.md),
moves quantities of units between accounts.

## Accounts

An account has a name, a type and, optionally, an IBAN. The type is one of
`asset`, `liability`, `income` or `expense`; leave `--type` out and you get
`expense`, so give it explicitly for money you hold. Names are unique across
the whole ledger, even between different parents, because commands refer to an
account by its name alone. An IBAN is unique too, and spaces and letter case do
not make two IBANs different.

You can change an account's [name](#fixing-a-mistyped-account),
[IBAN](#changing-an-iban) and [parent](#moving-an-account) later. Its type is
fixed: while nothing uses the account, [`undo`](undo.md) the addition and add it
again.

A fresh ledger is not empty. It already has one account, `People`, which is the
root for the people you share costs with. Leave it alone for now;
[People and splitting](people-and-splitting.md) explains it.

```console
$ kohle-cli account list
account    type    iban
---------  ------  ------
People     asset   -
$ kohle-cli account add Checking --type asset --iban DE89370400440532013000
Added account Checking (asset) with id 2
$ kohle-cli account add Cash --type asset
Added account Cash (asset) with id 3
$ kohle-cli account add Cash --type asset
Error: Account Cash already exists
```

The IBAN is optional and is stored as you type it. Kohle does not check its
format. It does use it: when it pairs the two sides of a
[transfer between your own accounts](import-and-classification.md#transfers-between-your-own-accounts)
and both have an IBAN, the arriving row must name the account the money came
from.

### Changing an IBAN

`kohle-cli account set-iban ACCOUNT IBAN` sets or replaces an account's IBAN, and
`--clear` removes it:

```console
$ kohle-cli account add Checking --type asset
Added account Checking (asset) with id 2
$ kohle-cli account add Savings --type asset --iban DE02120300000000202051
Added account Savings (asset) with id 3
$ kohle-cli account set-iban Checking "DE89 3704 0044 0532 0130 00"
Set the IBAN of Checking to DE89 3704 0044 0532 0130 00
$ kohle-cli account set-iban Savings de89370400440532013000
Error: IBAN de89370400440532013000 already exists as DE89 3704 0044 0532 0130 00 on Checking
$ kohle-cli account set-iban Checking "DE89 3704 0044 0532 0130 00"
Checking already has that IBAN; nothing changed
$ kohle-cli account set-iban Savings --clear
Cleared the IBAN of Savings
$ kohle-cli account list
account    type    iban
---------  ------  ---------------------------
Checking   asset   DE89 3704 0044 0532 0130 00
People     asset   -
Savings    asset   -
$ kohle-cli undo
Undid group 5: account set-iban Savings: DE02120300000000202051 → -
$ kohle-cli account set-iban Savings ""
Error: IBAN cannot be empty
```

An empty IBAN is refused and does not clear; use `--clear`. `kohle-cli account add` refuses
an IBAN that another account holds in the same way. Setting the IBAN an account
already has changes nothing; otherwise a change is one group, which
[`undo` and `redo`](undo.md) take back and put back. Transfers already paired and
lines already classified stay as they are; later imports, `kohle-cli classification-rules run` and
`kohle-cli ledger-entries reclassify` use the new IBAN.

### Fixing a mistyped account

`kohle-cli account rename OLD NEW` gives an account another name. Everything recorded
against the account stays with it, so caps, entries and balances read the same
under the new name:

```console
$ kohle-cli account add Checking --type asset
Added account Checking (asset) with id 2
$ kohle-cli account add Groceris
Added account Groceris (expense) with id 3
$ kohle-cli record 2026-03-05 "Corner shop" 80 --from Checking --to Groceris
Recorded 80 EUR: credited Checking, debited Groceris
$ kohle-cli spending-cap set Groceris 200 "day 1" --from 2026-01-01
Set cap on Groceris from 2026-01-01: 200.00, day 1
$ kohle-cli account rename Groceris Groceries
Renamed account Groceris to Groceries
$ kohle-cli spending-cap list
account    from           cap  rule
---------  ----------  ------  ------
Groceries  2026-01-01  200.00  day 1
$ kohle-cli ledger-entries list Groceries --from 2026-03-01 --to 2026-03-31
  entry_id  date        description    counterparty    side      quantity  unit      value
----------  ----------  -------------  --------------  ------  ----------  ------  -------
         1  2026-03-05  Corner shop    -               dr           80.00  EUR       80.00
$ kohle-cli report balance Groceries
unit                     quantity  price    price date      market value  status      average cost
---------------------  ----------  -------  ------------  --------------  --------  --------------
EUR                         80.00  -        -                      80.00  -                   1.00
Total (base currency)       80.00  -        -                      80.00  -                   -
$ kohle-cli account rename Groceries Groceries
Account Groceries already has that name; nothing changed
$ kohle-cli undo
Undid group 6: account rename Groceris → Groceries
$ kohle-cli spending-cap list
account    from           cap  rule
---------  ----------  ------  ------
Groceris   2026-01-01  200.00  day 1
$ kohle-cli redo
Redid group 6: account rename Groceris → Groceries
```

The new name is trimmed. It cannot be empty or the name of another account.
Renaming an account to the name it already has changes nothing and adds nothing
to `kohle-cli history`. Otherwise a rename is one group, which
[`undo` and `redo`](undo.md) take back and put back. Undoing it is refused once
another account has taken the old name.

Four names are reserved, because kohle finds its own accounts by them:
`People`, `Unclassified Expense`, `Unclassified Income` and
`Pending Remittances`. No account can be renamed to or from one of them, even
before an account of that name exists. The match is exact, including case.

```console
$ kohle-cli account add Sundries
Added account Sundries (expense) with id 2
$ kohle-cli account rename Sundries "Unclassified Expense"
Error: 'Unclassified Expense' is reserved: kohle finds its own account by that name
$ kohle-cli account rename People Friends
Error: 'People' is kohle's own account and cannot be renamed
```

A rename does not reach text that already holds the old name:

- a rule file written out before the rename is refused by `kohle-cli classification-rules load` as
  stale, when one of its rules names the account. A fresh `kohle-cli classification-rules show` shows the
  new name;
- your own scripts that pass the old name no longer find the account;
- the labels in `kohle-cli history` keep the names used at the time.

An account that nothing uses yet can also be taken away with `undo` and added
again under the right name:

```console
$ kohle-cli account add Chekcing --type asset
Added account Chekcing (asset) with id 2
$ kohle-cli undo
Undid group 2: account add Chekcing
$ kohle-cli account add Checking --type asset
Added account Checking (asset) with id 3
$ kohle-cli account list
account    type    iban
---------  ------  ------
Checking   asset   -
People     asset   -
```

Only live accounts count for the name, so the mistyped one does not stand in
the way. Once something has been recorded to an account, adding it cannot be
undone until those entries are: the message names the group
([Undo and redo](undo.md) explains it), and a rename is the simpler fix. Undoing
the addition works for `kohle-cli unit add` and `kohle-cli split-group add` too.

### Account trees

`--parent` puts an account under another one, so that related accounts can be
read together. A common use is a virtual envelope: a sub-account of `Cash`
that sets aside money for one purpose, such as groceries, without a second
bank account behind it.

`kohle-cli account list` draws the tree, marking a parent with a trailing `/`. Name an
account to see just its subtree:

```console
$ kohle-cli account add Cash --type asset
Added account Cash (asset) with id 2
$ kohle-cli account add Groceries --type asset --parent Cash
Added account Groceries (asset) with id 3
$ kohle-cli account add Rent --type asset --parent Cash
Added account Rent (asset) with id 4
$ kohle-cli account list
account       type    iban
------------  ------  ------
Cash/         asset   -
|- Groceries  asset   -
|- Rent       asset   -
People        asset   -
$ kohle-cli account list Cash
account       type    iban
------------  ------  ------
Cash/         asset   -
|- Groceries  asset   -
|- Rent       asset   -
```

Only the unmarked accounts, the leaves, can be posted to. An entry that names
`Cash` here is refused, because the money has to sit in one of its envelopes:

```console
$ kohle-cli account add Cash --type asset
Added account Cash (asset) with id 2
$ kohle-cli account add Groceries --type asset --parent Cash
Added account Groceries (asset) with id 3
$ kohle-cli account add Checking --type asset
Added account Checking (asset) with id 4
$ kohle-cli record 2026-03-05 "Top up" 50 --from Checking --to Cash
Error: Account id 2 has children and cannot be posted to directly
```

So make the envelopes before the first posting where you can. An account that
already has postings cannot become a parent, because those postings would stay
on it with no way to post to it or move them:

```console
$ kohle-cli account add Cash --type asset
Added account Cash (asset) with id 2
$ kohle-cli account add Checking --type asset
Added account Checking (asset) with id 3
$ kohle-cli record 2026-03-05 "Top up" 50 --from Checking --to Cash
Recorded 50 EUR: credited Checking, debited Cash
$ kohle-cli account add Groceries --type asset --parent Cash
Error: Account 'Cash' already has postings and cannot become a parent; its postings would be stranded on it
```

Two other accounts cannot be a parent either: one that a
[classification rule](import-and-classification.md) sends lines to, since a rule
must send lines to a leaf, and any of `Unclassified Expense`,
`Unclassified Income` and `Pending Remittances`, where kohle puts lines itself.

Reading is different: a report on a parent rolls up everything beneath it,
which is why `kohle-cli report balance Cash` totals all the envelopes.

### Moving an account

`kohle-cli account move ACCOUNT PARENT` puts an account under another parent, and
`--top-level` takes it out from under its parent. Its own sub-accounts, entries,
caps and rules go with it, and the two types need not match:

```console
$ kohle-cli account add Food
Added account Food (expense) with id 2
$ kohle-cli account add Household
Added account Household (expense) with id 3
$ kohle-cli account add Cleaning --parent Food
Added account Cleaning (expense) with id 4
$ kohle-cli account move Cleaning Household
Moved Cleaning under Household
$ kohle-cli account list
account      type     iban
-----------  -------  ------
Food         expense  -
Household/   expense  -
|- Cleaning  expense  -
People       asset    -
$ kohle-cli account move Cleaning Household
Cleaning is already under Household; nothing changed
$ kohle-cli account move Household Cleaning
Error: Account 'Household' cannot go under 'Cleaning', which is inside it
$ kohle-cli account move Cleaning People
Error: Account 'Cleaning' cannot move into People: People decides net worth for every past date
$ kohle-cli account move Cleaning --top-level
Moved Cleaning to the top level
$ kohle-cli undo
Undid group 6: account move Cleaning: Household → -
```

A move is refused, and nothing is written, when:

- the new parent has postings, is where a rule sends lines, or is
  `Unclassified Expense`, `Unclassified Income` or `Pending Remittances`;
- the new parent is the account itself or one of its sub-accounts;
- the account would move into or out of `People`, because that decides what
  [net worth](reports.md) counts, for past dates too. Moving within `People` is
  allowed;
- the account is `People` or one of the three accounts above.

Moving an account to where it already is changes nothing. Otherwise a move is
one group, which [`undo` and `redo`](undo.md) take back and put back.

### Giving an account with entries a sub-account

An account with entries cannot become a parent, but a new parent can take its
name. Rename the old account, add a new one under the old name, and move the
old one under it. Here `Groceries` has an entry and should get a `Bakery`
sub-account:

```console
$ kohle-cli account add Checking --type asset
Added account Checking (asset) with id 2
$ kohle-cli account add Groceries
Added account Groceries (expense) with id 3
$ kohle-cli record 2026-03-05 "Corner shop" 80 --from Checking --to Groceries
Recorded 80 EUR: credited Checking, debited Groceries
$ kohle-cli account add Bakery --parent Groceries
Error: Account 'Groceries' already has postings and cannot become a parent; its postings would be stranded on it
$ kohle-cli account rename Groceries "Groceries until April"
Renamed account Groceries to Groceries until April
$ kohle-cli account add Groceries
Added account Groceries (expense) with id 4
$ kohle-cli account move "Groceries until April" Groceries
Moved Groceries until April under Groceries
$ kohle-cli account add Bakery --parent Groceries
Added account Bakery (expense) with id 5
$ kohle-cli account list
account                   type     iban
------------------------  -------  ------
Checking                  asset    -
Groceries/                expense  -
|- Bakery                 expense  -
|- Groceries until April  expense  -
People                    asset    -
$ kohle-cli report balance Groceries
unit                     quantity  price    price date      market value  status      average cost
---------------------  ----------  -------  ------------  --------------  --------  --------------
EUR                         80.00  -        -                      80.00  -                   1.00
Total (base currency)       80.00  -        -                      80.00  -                   -
```

What to expect afterwards:

- Entries, rules, caps and splits stay with the renamed account. A cap on the
  new parent covers everything beneath it, so you may want to move a cap there.
- `kohle-cli report balance Groceries` includes the old entries, but
  `kohle-cli ledger-entries list Groceries` lists only entries on that account itself, so
  the old ones are listed under `Groceries until April`.
- Scripts and rule files that name `Groceries` now name the parent, which
  cannot be posted to, so they are refused instead of writing to the wrong
  account. Point them at one of the sub-accounts.
- To take it all back, undo the groups newest first.

The same works for a person under `People`.

## Units

A unit is what a quantity is counted in. There are three kinds: `currency`,
`security` and `commodity` (grams of gold, for instance). A unit has an
identifier, which is what you type everywhere else, and a free-text name.

EUR is the base unit. Every value in kohle, and every balance in a report, is
expressed in it. You never add it: kohle creates it the first time an entry
uses it, so a new ledger lists no units at all. Any other unit you hold has to
be added before it can be used:

```console
$ kohle-cli unit list
$ kohle-cli unit add ACME "Acme Global Equity" --kind security
Added unit ACME (security) with id 1
$ kohle-cli unit add GOLD-G "Gold, grams" --kind commodity
Added unit GOLD-G (commodity) with id 2
$ kohle-cli unit list
1: ACME (security) Acme Global Equity
2: GOLD-G (commodity) Gold, grams
$ kohle-cli unit add ACME "Acme again"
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

`kohle-cli unit rename IDENTIFIER NAME` changes the name that `kohle-cli unit list` shows. The
identifier and the kind stay as they are, so entries, rule files and price
sources are unaffected:

```console
$ kohle-cli unit add ACME "Acme Global Equity" --kind security
Added unit ACME (security) with id 1
$ kohle-cli unit rename ACME "Acme World Equity"
Renamed unit ACME to Acme World Equity
$ kohle-cli unit list
1: ACME (security) Acme World Equity
$ kohle-cli unit rename ACME "Acme World Equity"
Unit ACME is already named Acme World Equity; nothing changed
$ kohle-cli unit rename ACME ""
Renamed unit ACME to ACME
$ kohle-cli undo
Undid group 4: unit rename ACME: Acme World Equity → ACME
$ kohle-cli unit list
1: ACME (security) Acme World Equity
```

The new name is trimmed, and an empty one falls back to the identifier, as with
`kohle-cli unit add`. Names need not be unique. Giving a unit the name it already has
changes nothing; otherwise a rename is one group, which
[`undo` and `redo`](undo.md) take back and put back.

### Currencies

A unit of kind `currency` other than EUR is held in lots, the way a security
is: each remittance creates a lot of the currency at the euros actually sent,
so its cost is exact and does not depend on any rate fetched later. No
currency is built in; add the one you hold, for example an Indian rupee:

```console
$ kohle-cli unit add INR "Indian rupee" --kind currency
Added unit INR (currency) with id 1
```

[Sending money abroad](recording-entries.md#sending-money-abroad) shows how
to put it into an account, and
[Buying with a currency](recording-entries.md#buying-with-a-currency) how a
purchase paid in it takes its cost from those lots. A currency moved between your own accounts keeps each lot's date and cost
([Moving a currency between your own accounts](recording-entries.md#moving-a-currency-between-your-own-accounts)),
and a currency cannot be held by a `People` account: an entry putting one there
makes `kohle-cli report open-positions`, `kohle-cli report realised-gains`, `kohle-cli report balance` and `kohle-cli report net-worth` fail, naming the
entry. Until it has a price source, a currency holding is
valued at its cost and says so in `kohle-cli report balance`, like a security with no close.

Every option of `kohle-cli account add`, `kohle-cli unit add` and the list commands is in the
[command reference](reference.md).
