# Recording entries

An entry is one event that moves quantities between accounts: an expense, a
transfer, a purchase, a shared bill. Entries are what the whole ledger is made
of; balances and reports are only ways of reading them.

## Why entries balance

kohle is double-entry. Every entry has at least two lines, and each line either
debits an account or credits one. The debits and credits of an entry must
balance, and kohle refuses an entry that does not. That rule is what keeps the
ledger honest: money is never created or lost by a typo, it only moves, so a
missing or doubled amount shows up at once as a refusal rather than weeks later
as a total that is wrong.

On the asset accounts that make up most of a personal ledger, a debit adds to
the account and a credit takes from it. Spending 80 euros on groceries is a
credit to the account the money left and a debit to the one it went to.

Entries balance by value, not by quantity. A line's value is its quantity times
its price, or the total you stated for it, in the base unit (EUR, see [Accounts and units](accounts-and-units.md)).
This is what lets ten shares at 100 euros balance 1000 euros. An entry paid in
another currency balances in that currency instead, as
[Buying with a currency](#buying-with-a-currency) shows.

## A simple entry

`record` is the two-line case. `--from` is the account that is credited, `--to`
the one that is debited:

```console
$ kohle-cli account add Checking --type asset
Added account Checking (asset) with id 2
$ kohle-cli account add Groceries --type asset
Added account Groceries (asset) with id 3
$ kohle-cli record 2026-03-05 "Corner shop" 80 --from Checking --to Groceries
Recorded 80 EUR: credited Checking, debited Groceries
```

The date is `YYYY-MM-DD`, the description is free text, and the quantity is in
euros. The same command records a transfer between your own accounts or an
allocation to an envelope; only the accounts differ. Both accounts must exist
and be leaves, so a wrong name or a parent account is refused:

```console
$ kohle-cli account add Checking --type asset
Added account Checking (asset) with id 2
$ kohle-cli record 2026-03-05 "Corner shop" 80 --from Checking --to Groceries
Error: Account 'Groceries' not found
```

## Buying and selling units

An entry in a unit other than euros names the side that carries it, with that
unit and its price. A purchase of ten shares for 100 euros each credits the
cash account with 1000 euros and debits the depot with ten shares:

```console
$ kohle-cli account add Checking --type asset
Added account Checking (asset) with id 2
$ kohle-cli account add Broker --type asset
Added account Broker (asset) with id 3
$ kohle-cli unit add ACME "Acme Global Equity" --kind security
Added unit ACME (security) with id 1
$ kohle-cli record 2026-03-06 "Buy ACME" 10 --from Checking --to Broker --to-unit ACME --to-price 100
Recorded 10 ACME @ 100: credited Checking, debited Broker
$ kohle-cli record 2026-03-07 "Sell ACME" 4 --from Broker --to Checking --from-unit ACME --from-price 110
Recorded 4 ACME @ 110: credited Broker, debited Checking
```

The quantity is now in the unit, 10 shares and then 4, and the price makes the
other side's euros: 1000 for the purchase and 440 for the sale. A unit and its
price go together; one without the other is refused, and so is naming a unit on
both sides. Use `record-split` for anything more involved. The unit has to
exist, so [add it first](accounts-and-units.md#units).

## Sending money abroad

A remittance takes euros from a euro account and puts a foreign currency into
one of your own accounts. You give the quantity that arrives, in its currency,
and `--total`, the euros that actually left, fees included. kohle works out the
rate from the two, so you never type one:

```console
$ kohle-cli account add Checking --type asset
Added account Checking (asset) with id 2
$ kohle-cli account add IndianBank --type asset
Added account IndianBank (asset) with id 3
$ kohle-cli unit add INR "Indian rupee" --kind currency
Added unit INR (currency) with id 1
$ kohle-cli record 2026-03-05 "Remittance" 90000 --from Checking --to IndianBank --to-unit INR --total 1000
Recorded 90000 INR for 1000 EUR: credited Checking, debited IndianBank
$ kohle-cli report balance IndianBank
unit      quantity  price    price date      market value  status                average cost
------  ----------  -------  ------------  --------------  ------------------  --------------
INR       90000.00  -        -                    1000.00  no price (at cost)            0.01

Market value: 1000.00
1 of 1 holdings estimated (0 stale, 1 at cost)
```

The account now holds 90,000 INR, and that holding costs exactly 1,000.00 euros,
because the cost is the total you stated and not a rounded rate times the
quantity. `average cost` prints at two decimals, so it reads 0.01 here; the
cost behind it is 1000 divided by 90000. Like a purchase of shares, each
remittance is its own lot, and a later one at a different rate keeps its own
cost. The `--total` form needs `--from-unit` or `--to-unit`, cannot be combined
with a price, and both the quantity and the total must be above 0.

Recording reads no fetched rate: the cost comes from the entry alone, so a
rate fetched later never changes it. The currency unit has to exist first, and
is added like any other (see [Accounts and units](accounts-and-units.md#currencies)).

When the euros left through an imported card payment and the rupees are only
known later, a remittance rule parks the payment in a pending bucket and
`kohle-cli remittance complete ENTRY_ID AMOUNT` posts this same two-amount form once you
have the amount received, dated at the original payment (see
[Remittances](import-and-classification.md#remittances)).

The same command completes a euro inflow from such a service, the rupees
changed back. There `AMOUNT` is the rupees that left, and the completing entry
is the reverse two-amount form described in
[Changing a currency back into euros](#changing-a-currency-back-into-euros): it
takes the rupees out of the account oldest lot first and clears the euros
received from the pending bucket, dated at the original line. The gain over the
lots' cost shows in `kohle-cli report realised-gains` under the currency's unit. If the account holds
fewer rupees than `AMOUNT`, the command fails and writes nothing.

If the amount was mistyped, `kohle-cli remittance uncomplete ENTRY_ID` reverses the
completion and puts the remittance back in pending, and `kohle-cli remittance complete`
then redoes it with the right amount. It works in both directions. The reversal
is a new entry dated like the completion and linked to it, so nothing is
edited or deleted and the audit trail keeps every step. The lot replay treats
the completion and its reversal as if neither had been recorded: for an
incoming remittance the consumed lots come back with their dates and costs and
the gain disappears from `kohle-cli report realised-gains`, and for an outgoing one the lot is gone
without any gain or loss being booked. Reversing an outgoing completion fails
and writes nothing if a later spend of the currency would then be short, and a
remittance that is not completed cannot be reversed.

## Opening balances

Holdings you already have when you start enter as an opening entry, not as a
backdated history. It is the remittance form with `--from` an account you name
for the purpose. Make that account an `income` account: the opening then raises
your net worth, whereas an asset account would cancel it out. You state the
quantity and the total euro cost you paid for it, and the lot's cost is that
total. It works the same for a currency and for a security:

```console
$ kohle-cli account add Opening --type income
Added account Opening (income) with id 2
$ kohle-cli account add IndianBank --type asset
Added account IndianBank (asset) with id 3
$ kohle-cli account add Demat --type asset
Added account Demat (asset) with id 4
$ kohle-cli unit add INR "Indian rupee" --kind currency
Added unit INR (currency) with id 1
$ kohle-cli unit add INFY "Infosys" --kind security
Added unit INFY (security) with id 2
$ kohle-cli record 2026-01-01 "Opening" 90000 --from Opening --to IndianBank --to-unit INR --total 1000
Recorded 90000 INR for 1000 EUR: credited Opening, debited IndianBank
$ kohle-cli record 2026-01-01 "Opening" 100 --from Opening --to Demat --to-unit INFY --total 1500
Recorded 100 INFY for 1500 EUR: credited Opening, debited Demat
```

The rules are those of [Sending money abroad](#sending-money-abroad): the
quantity and the total must be above 0, and the units must exist first.

## Buying with a currency

A purchase paid in a foreign currency states its price in that currency, with
`--currency`. It takes the euros it cost from the currency's own lots, oldest
first, in the account that pays: the shares cost what the rupees that bought
them cost, and the purchase realises no gain. Take two remittances, then a
purchase of 100 shares at 1,200 rupees each, which is 120,000 rupees:

```console
$ kohle-cli account add Checking --type asset
Added account Checking (asset) with id 2
$ kohle-cli account add IndianBank --type asset
Added account IndianBank (asset) with id 3
$ kohle-cli account add Demat --type asset
Added account Demat (asset) with id 4
$ kohle-cli unit add INR "Indian rupee" --kind currency
Added unit INR (currency) with id 1
$ kohle-cli unit add INFY "Infosys" --kind security
Added unit INFY (security) with id 2
$ kohle-cli record 2026-03-05 "Remittance" 90000 --from Checking --to IndianBank --to-unit INR --total 1000
Recorded 90000 INR for 1000 EUR: credited Checking, debited IndianBank
$ kohle-cli record 2026-03-12 "Remittance" 100000 --from Checking --to IndianBank --to-unit INR --total 1100
Recorded 100000 INR for 1100 EUR: credited Checking, debited IndianBank
$ kohle-cli record 2026-03-20 "Buy INFY" 100 --from IndianBank --to Demat --to-unit INFY --to-price 1200 --currency INR
Recorded 100 INFY @ 1200 INR: credited IndianBank, debited Demat
$ kohle-cli report balance Demat
unit      quantity  price    price date      market value  status                average cost
------  ----------  -------  ------------  --------------  ------------------  --------------
INFY        100.00  -        -                    1330.00  no price (at cost)           13.30

Market value: 1330.00
1 of 1 holdings estimated (0 stale, 1 at cost)
$ kohle-cli report balance IndianBank
unit      quantity  price    price date      market value  status                average cost
------  ----------  -------  ------------  --------------  ------------------  --------------
INR       70000.00  -        -                     770.00  no price (at cost)            0.01

Market value: 770.00
1 of 1 holdings estimated (0 stale, 1 at cost)
$ kohle-cli report realised-gains
No sales

Realised gain: 0.00
```

The purchase used up the first remittance's 90,000 rupees, which cost 1,000
euros, and 30,000 of the second's 100,000, which cost 1,100: 330 euros. The
shares therefore cost 1,330.00 euros, and the 70,000 rupees left are the rest of
the second remittance, 770.00 euros. Nothing is realised, because no rupees
were changed back into euros. You pay with the account's own rupees. A purchase
for more than that account holds still records, since recording reads no lots,
but `kohle-cli report balance`, `kohle-cli report net-worth`, `kohle-cli report open-positions` and `kohle-cli report realised-gains` then fail, naming the
shortfall, until the missing remittance is recorded.

The price, or `--total` for what the whole purchase cost, is in the currency,
and `--currency` takes a currency unit other than EUR. It goes with `--to-unit`
only. Recording still reads no fetched rate: the cost comes from your own earlier
entries.

For a currency, `average cost` in `kohle-cli report balance` is the FIFO cost of what is left,
not a moving average, so that the shares and the rupees together still add up to
the euros you sent. Shares in euros keep the moving average, as before. The
price and total you typed for the shares are in rupees, and `kohle-cli ledger-entries list`
lists them as typed.

## Spending a currency

`--currency` on its own, with no `--to-unit` or `--from-unit`, spends that
currency on a plain entry. Both lines carry the rupees at par, and the euros the
expense is worth come from the lots the rupees leave, oldest first:

```console
$ kohle-cli account add Checking --type asset
Added account Checking (asset) with id 2
$ kohle-cli account add IndianBank --type asset
Added account IndianBank (asset) with id 3
$ kohle-cli unit add INR "Indian rupee" --kind currency
Added unit INR (currency) with id 1
$ kohle-cli record 2026-03-05 "Remittance" 90000 --from Checking --to IndianBank --to-unit INR --total 1000
Recorded 90000 INR for 1000 EUR: credited Checking, debited IndianBank
$ kohle-cli record 2026-03-12 "Remittance" 100000 --from Checking --to IndianBank --to-unit INR --total 1100
Recorded 100000 INR for 1100 EUR: credited Checking, debited IndianBank
$ kohle-cli account add Groceries --type expense
Added account Groceries (expense) with id 4
$ kohle-cli record 2026-03-25 "Groceries" 95000 --from IndianBank --to Groceries --currency INR
Recorded 95000 INR: credited IndianBank, debited Groceries
```

With the two remittances above, 95,000 rupees take the whole first lot, 1,000.00
euros, and 5,000 rupees of the second, 55.00 euros, so `kohle-cli report budget` counts the
groceries as 1,055.00 euros. Nothing is realised, because no rupees were changed
back into euros, and what stays in `IndianBank` keeps the rest of the cost:
`kohle-cli report open-positions` shows 95,000 rupees at 1,045.00 euros. As with a purchase, spending
more than the account holds records, but `kohle-cli report budget`, `kohle-cli report balance`, `kohle-cli report net-worth`,
`kohle-cli report open-positions` and `kohle-cli report realised-gains` then fail until the missing remittance is recorded.

`kohle-cli ledger-entries list` lists the entry as typed, 95000.00 for the rupee line, and
adds a `priced in` column naming the currency whenever a listed line has one:

```console
$ kohle-cli account add Checking --type asset
Added account Checking (asset) with id 2
$ kohle-cli account add IndianBank --type asset
Added account IndianBank (asset) with id 3
$ kohle-cli unit add INR "Indian rupee" --kind currency
Added unit INR (currency) with id 1
$ kohle-cli record 2026-03-05 "Remittance" 90000 --from Checking --to IndianBank --to-unit INR --total 1000
Recorded 90000 INR for 1000 EUR: credited Checking, debited IndianBank
$ kohle-cli record 2026-03-12 "Remittance" 100000 --from Checking --to IndianBank --to-unit INR --total 1100
Recorded 100000 INR for 1100 EUR: credited Checking, debited IndianBank
$ kohle-cli account add Groceries --type expense
Added account Groceries (expense) with id 4
$ kohle-cli record 2026-03-25 "Groceries" 95000 --from IndianBank --to Groceries --currency INR
Recorded 95000 INR: credited IndianBank, debited Groceries
$ kohle-cli ledger-entries list Groceries --from 2026-03-01 --to 2026-04-01
  entry_id  date        description    counterparty    side      quantity  unit       value  priced in
----------  ----------  -------------  --------------  ------  ----------  ------  --------  -----------
         3  2026-03-25  Groceries      -               dr        95000.00  INR     95000.00  INR
```

The column is left out when no listed line has one, so a euro-only account reads
as before. `--currency` has to name a currency unit other than EUR, and it
cannot be combined with `--from-unit`.

## Changing a currency back into euros

Taking a currency out of one of your own accounts and putting euros into a euro
account is the remittance in reverse, and it is written the same way, as two
amounts: the quantity that leaves, in its currency, and `--total`, the euros
that arrive. This is the one place an exchange-rate gain is realised. Take the
two remittances above and change 70,000 of the 190,000 rupees back:

```console
$ kohle-cli account add Checking --type asset
Added account Checking (asset) with id 2
$ kohle-cli account add IndianBank --type asset
Added account IndianBank (asset) with id 3
$ kohle-cli unit add INR "Indian rupee" --kind currency
Added unit INR (currency) with id 1
$ kohle-cli record 2026-03-05 "Remittance" 90000 --from Checking --to IndianBank --to-unit INR --total 1000
Recorded 90000 INR for 1000 EUR: credited Checking, debited IndianBank
$ kohle-cli record 2026-03-12 "Remittance" 100000 --from Checking --to IndianBank --to-unit INR --total 1100
Recorded 100000 INR for 1100 EUR: credited Checking, debited IndianBank
$ kohle-cli record 2026-04-02 "Back to euros" 70000 --from IndianBank --to Checking --from-unit INR --total 800
Recorded 70000 INR for 800 EUR: credited IndianBank, debited Checking
$ kohle-cli report realised-gains
date        account     unit    name            quantity    proceeds    FIFO cost    gain    gain %
----------  ----------  ------  ------------  ----------  ----------  -----------  ------  --------
2026-04-02  IndianBank  INR     Indian rupee    70000.00      800.00       777.78   22.22      2.86

Realised gain: 22.22 (2.86%)
```

The rupees leave oldest lot first, so these 70,000 come out of the first
remittance and cost 1000 × 70000 / 90000 = 777.78 euros, and 800.00 euros came
back: a gain of 22.22. `kohle-cli report realised-gains` lists it as a row with the unit `INR`, under
the same total as the sales of shares. Asking for more rupees than the
account's lots hold records, but `kohle-cli report realised-gains`, `kohle-cli report open-positions`, `kohle-cli report balance` and
`kohle-cli report net-worth` then fail, naming the shortfall, until the missing remittance is
recorded. The quantity and `--total` must be above 0, and the entry reads no
fetched rate.

## Moving a currency between your own accounts

Rupees moving from one of your own accounts to another, to a broker's cash
account for instance, are recorded like any `--currency` entry. Each lot
keeps its date and its euro cost on the way, and nothing is realised:

```console
$ kohle-cli account add Checking --type asset
Added account Checking (asset) with id 2
$ kohle-cli account add IndianBank --type asset
Added account IndianBank (asset) with id 3
$ kohle-cli account add DematCash --type asset
Added account DematCash (asset) with id 4
$ kohle-cli unit add INR "Indian rupee" --kind currency
Added unit INR (currency) with id 1
$ kohle-cli record 2026-03-05 "Remittance" 90000 --from Checking --to IndianBank --to-unit INR --total 1000
Recorded 90000 INR for 1000 EUR: credited Checking, debited IndianBank
$ kohle-cli record 2026-03-10 "To demat" 50000 --from IndianBank --to DematCash --currency INR
Recorded 50000 INR: credited IndianBank, debited DematCash
$ kohle-cli report realised-gains
No sales

Realised gain: 0.00
```

What `DematCash` later spends is valued from the lots that crossed, so the
50,000 rupees still cost 1000 × 50000 / 90000 euros. Moving more rupees than
the sending account's lots hold fails `kohle-cli report realised-gains`, `kohle-cli report open-positions`, `kohle-cli report balance` and
`kohle-cli report net-worth` with a shortfall naming the unit, the account, the date and the
amount, until the missing remittance is recorded.

A currency cannot move to or from a `People` account, nor can a line be priced
in one: people owe euros only. Such an entry records, but the same four
commands fail as a whole, naming the entry, until it is corrected.

## Rupees that arrive from outside

Rupees that did not come from your own accounts, such as the proceeds of a
share sale in India or a dividend, have no euro figure of their own. You supply
one with `--rate`, the euros one rupee is worth that day, and the new rupee lot
costs the amount times the rate. kohle never fills the rate in from fetched
prices, because a recorded entry must not depend on what a price source said on
any day.

To sell shares for rupees, name the shares with `--from-unit` and their price
in rupees, and add `--currency` and `--rate`. The sale realises its gain in
euros on the sale date: the rupees received times the rate, less what the
shares cost: 50 shares sold for 65,000 rupees at 0.0104 are 676.00 euros.

```console
$ kohle-cli account add Checking --type asset
Added account Checking (asset) with id 2
$ kohle-cli account add Demat --type asset
Added account Demat (asset) with id 3
$ kohle-cli account add DematCash --type asset
Added account DematCash (asset) with id 4
$ kohle-cli unit add INR "Indian rupee" --kind currency
Added unit INR (currency) with id 1
$ kohle-cli unit add INFY Infosys --kind security
Added unit INFY (security) with id 2
$ kohle-cli record 2026-03-01 "Buy INFY" 50 --from Checking --to Demat --to-unit INFY --to-price 12
Recorded 50 INFY @ 12: credited Checking, debited Demat
$ kohle-cli record 2026-03-10 "Sell INFY" 50 --from Demat --to DematCash --from-unit INFY --from-price 1300 --currency INR --rate 0.0104
Recorded 50 INFY @ 1300 INR at 0.0104 EUR: credited Demat, debited DematCash
$ kohle-cli report realised-gains
date        account    unit    name       quantity    proceeds    FIFO cost    gain    gain %
----------  ---------  ------  -------  ----------  ----------  -----------  ------  --------
2026-03-10  Demat      INFY    Infosys       50.00      676.00       600.00   76.00     12.67

Realised gain: 76.00 (12.67%)
```

A dividend or interest payment has no shares to name. Credit the income
account and give the rate:

```console
$ kohle-cli account add Dividends --type income
Added account Dividends (income) with id 2
$ kohle-cli account add DematCash --type asset
Added account DematCash (asset) with id 3
$ kohle-cli unit add INR "Indian rupee" --kind currency
Added unit INR (currency) with id 1
$ kohle-cli record 2026-03-10 "Dividend" 2000 --from Dividends --to DematCash --currency INR --rate 0.0104
Recorded 2000 INR at 0.0104 EUR: credited Dividends, debited DematCash
```

The 2,000 rupees are a lot costing 20.80 euros. The product is rounded to
8 decimal places, as every stored amount is. Leave `--rate` off and the entry
is refused, with nothing recorded:

```console
$ kohle-cli account add Dividends --type income
Added account Dividends (income) with id 2
$ kohle-cli account add DematCash --type asset
Added account DematCash (asset) with id 3
$ kohle-cli unit add INR "Indian rupee" --kind currency
Added unit INR (currency) with id 1
$ kohle-cli record 2026-03-10 "Dividend" 2000 --from Dividends --to DematCash --currency INR
Error: 'Dividends' is credited in INR with no euro value; currency arriving needs a rate (record --rate)
```

A sale for rupees without `--rate` is a usage error, and so is `--rate`
without `--currency` or together with `--to-unit`: a purchase takes its cost
from the lots, and a rate there would silently realise an exchange gain.

## Entries with more than two lines

`record-split` takes every line in full, as
`ACCOUNT:QUANTITY:UNIT:PRICE:SIDE`, where `SIDE` is `debit` or `credit`. Use it
when an event involves more than two accounts, such as a bill paid by you and
shared with someone else:

```console
$ kohle-cli account add Checking --type asset
Added account Checking (asset) with id 2
$ kohle-cli account add Alice --type asset
Added account Alice (asset) with id 3
$ kohle-cli account add Dining --type asset
Added account Dining (asset) with id 4
$ kohle-cli record-split 2026-03-08 "Shared dinner" --line Checking:120:EUR:1:credit --line Alice:60:EUR:1:debit --line Dining:60:EUR:1:debit
Recorded entry with 3 lines
```

Here you paid 120, Alice owes half and the rest is your own cost. If the sides
do not add up, nothing is recorded:

```console
$ kohle-cli account add Checking --type asset
Added account Checking (asset) with id 2
$ kohle-cli account add Dining --type asset
Added account Dining (asset) with id 3
$ kohle-cli record-split 2026-03-08 "Shared dinner" --line Checking:120:EUR:1:credit --line Dining:50:EUR:1:debit
Error: Entry does not balance: debits 50 against credits 120
```

### Currencies in `record-split`

`record-split` writes every form the two-amount `record` does. Two extensions
to the line:

- A price written `=TOTAL` states the whole euro value of the line instead of
  a price per unit, as `--total` does. It needs a quantity and a total above 0.
- An optional sixth field names the currency the price is stated in. It
  defaults to `EUR`, and any other value has to be a currency unit.

```console
$ kohle-cli account add Girokonto --type asset
Added account Girokonto (asset) with id 2
$ kohle-cli account add IndianBank --type asset
Added account IndianBank (asset) with id 3
$ kohle-cli account add Demat --type asset
Added account Demat (asset) with id 4
$ kohle-cli account add DematCash --type asset
Added account DematCash (asset) with id 5
$ kohle-cli account add Groceries --type expense
Added account Groceries (expense) with id 6
$ kohle-cli unit add INR "Indian rupee" --kind currency
Added unit INR (currency) with id 1
$ kohle-cli unit add INFY "Infosys" --kind security
Added unit INFY (security) with id 2
$ kohle-cli record 2026-03-01 "Buy INFY" 100 --from Girokonto --to Demat --to-unit INFY --to-price 12
Recorded 100 INFY @ 12: credited Girokonto, debited Demat
$ kohle-cli record-split 2026-03-05 "Remittance" --line Girokonto:1000:EUR:1:credit --line IndianBank:90000:INR:=1000:debit
Recorded entry with 2 lines
$ kohle-cli record-split 2026-03-10 "Buy INFY" --line IndianBank:120000:INR:1:credit:INR --line Demat:100:INFY:1200:debit:INR
Recorded entry with 2 lines
$ kohle-cli record-split 2026-03-12 "Groceries" --line IndianBank:1500:INR:1:credit:INR --line Groceries:1500:INR:1:debit:INR
Recorded entry with 2 lines
$ kohle-cli record-split 2026-03-20 "Sell INFY" --line Demat:50:INFY:=676:credit --line DematCash:65000:INR:0.0104:debit
Recorded entry with 2 lines
```

The first is a remittance, the second a purchase paid in rupees, the third an
expense in rupees and the fourth a sale for rupees at a rate: the rupee line
at a euro price is how rupees arriving are valued, so a dividend is
`Dividends:2000:INR:0.0104:credit` against `DematCash:2000:INR:0.0104:debit`.
Opening balances and changing rupees back into euros take the same shapes as
the first and fourth rows of the earlier sections. The reports read the same
figures as for `record`. The rated rupee line carries no stored cost and is
valued as quantity times rate, and the displayed price is not rounded the same
way when the rate has more than 8 decimals.

[People and splitting](people-and-splitting.md) shows how to do this with
people under the `People` root, and how to split a line that came from an
imported statement.

### Moving shares between your own depots

To move shares between two of your own depots, credit one and debit the other
in the same entry, with the same price on both:

```console
$ kohle-cli account add DepotA --type asset
Added account DepotA (asset) with id 2
$ kohle-cli account add DepotB --type asset
Added account DepotB (asset) with id 3
$ kohle-cli unit add ACME "Acme Global Equity" --kind security
Added unit ACME (security) with id 1
$ kohle-cli record-split 2026-05-01 "Move to DepotB" --line DepotA:10:ACME:100:credit --line DepotB:10:ACME:100:debit
Recorded entry with 2 lines
```

The realised-profit report treats this as a move, not a sale: the lots keep
their original dates and costs, and any equal price balances the entry. An
entry that moves a different quantity out than in fails that report with
`UnbalancedOwnMove`, so record a sale or purchase as its own entry. See
[Reports](reports.md).

## Undoing a mistaken entry

An entry recorded with the wrong amount or the wrong account is taken back with
`undo`, which reverts the whole command: both lines of a `record`, or every line
of a `record-split`. Reports then read as if it had never been recorded, and the
entry is no longer listed. Here 500 euros were recorded instead of 50:

```console
$ kohle-cli account add Checking --type asset
Added account Checking (asset) with id 2
$ kohle-cli account add Groceries --type asset
Added account Groceries (asset) with id 3
$ kohle-cli record 2026-03-05 "Corner shop" 500 --from Checking --to Groceries
Recorded 500 EUR: credited Checking, debited Groceries
$ kohle-cli undo
Undid group 4: record 2026-03-05 Corner shop 500
$ kohle-cli ledger-entries list Groceries --from 2026-03-01 --to 2026-04-01
$ kohle-cli record 2026-03-05 "Corner shop" 50 --from Checking --to Groceries
Recorded 50 EUR: credited Checking, debited Groceries
$ kohle-cli ledger-entries list Groceries --from 2026-03-01 --to 2026-04-01
  entry_id  date        description    counterparty    side      quantity  unit      value
----------  ----------  -------------  --------------  ------  ----------  ------  -------
         2  2026-03-05  Corner shop    -               dr           50.00  EUR       50.00
```

`redo` brings an undone entry back. [Undo and redo](undo.md) covers what undo
refuses and why.

An entry that buys units cannot be undone while a later entry sells them,
because the sale would then dispose of units the account never held. The
refusal names the sale's group; undo that first, then the purchase:

```console
$ kohle-cli account add Checking --type asset
Added account Checking (asset) with id 2
$ kohle-cli account add Broker --type asset
Added account Broker (asset) with id 3
$ kohle-cli account add Salary --type income
Added account Salary (income) with id 4
$ kohle-cli unit add ACME "Acme Global Equity" --kind security
Added unit ACME (security) with id 1
$ kohle-cli record 2026-03-01 "Opening" 2000 --from Salary --to Checking
Recorded 2000 EUR: credited Salary, debited Checking
$ kohle-cli record 2026-03-06 "Buy ACME" 10 --from Checking --to Broker --to-unit ACME --to-price 100
Recorded 10 ACME @ 100: credited Checking, debited Broker
$ kohle-cli record 2026-03-07 "Sell ACME" 10 --from Broker --to Checking --from-unit ACME --from-price 110
Recorded 10 ACME @ 110: credited Broker, debited Checking
$ kohle-cli undo 7
Error: Cannot undo group 7 (record 2026-03-06 Buy ACME 10): without it, group 8 (record 2026-03-07 Sell ACME 10) would fail: ACME in 'Broker' on 2026-03-07: disposes of 10 more than the account holds; is an earlier purchase missing? Undo 8 first.
$ kohle-cli undo 8
Undid group 8: record 2026-03-07 Sell ACME 10
$ kohle-cli undo 7
Undid group 7: record 2026-03-06 Buy ACME 10
```

## Changing a description

`kohle-cli ledger-entries set-description` replaces the description of an entry, named by the
`entry_id` that `kohle-cli ledger-entries list` shows. The date, the lines and everything
else about the entry stay as they were:

```console
$ kohle-cli account add Checking --type asset
Added account Checking (asset) with id 2
$ kohle-cli account add Groceries --type asset
Added account Groceries (asset) with id 3
$ kohle-cli record 2026-03-05 "Corner shpo" 80 --from Checking --to Groceries
Recorded 80 EUR: credited Checking, debited Groceries
$ kohle-cli ledger-entries set-description 1 "Corner shop"
Set the description of entry 1
$ kohle-cli ledger-entries list Groceries --from 2026-03-01 --to 2026-04-01
  entry_id  date        description    counterparty    side      quantity  unit      value
----------  ----------  -------------  --------------  ------  ----------  ------  -------
         1  2026-03-05  Corner shop    -               dr           80.00  EUR       80.00
$ kohle-cli ledger-entries set-description 1 "Corner shop"
Entry 1 already has that description; nothing changed
$ kohle-cli undo
Undid group 5: ledger-entries set-description 1: Corner shpo → Corner shop
```

The new text may be empty (`""`). This works for the entries of `record` and
`record-split`, and for those kohle makes itself, such as the entry that
`kohle-cli ledger-entries split` adds.

An imported entry, whether a bank movement or a broker trade, keeps the
description the statement gave it. The `Split: …` entry made from one only copied
that text, so you can change it; the change reaches no other entry:

```console
$ kohle-cli account add Checking --type asset
Added account Checking (asset) with id 2
$ kohle-cli import kohle-deutsche-bank Checking statement.csv
Import succeeded, 9 entries imported
$ kohle-cli ledger-entries set-description 4 "Dinner"
Error: Entry 4 was imported: its description is the bank's and cannot be changed
$ kohle-cli account add Jonas --type asset --parent People
Added account Jonas (asset) with id 5
$ kohle-cli ledger-entries split 4 --mine 32 --share Jonas:32
Split entry 4: 32 own, Jonas 32
$ kohle-cli ledger-entries set-description 10 "Dinner, half is Jonas's"
Set the description of entry 10
```

## Reading the ledger

Three commands read what has been recorded. `kohle-cli report balance` shows what an account
holds, one row per unit. It rolls up the account's whole subtree, and the last
row of a euro-only account totals the base currency:

```console
$ kohle-cli account add Checking --type asset
Added account Checking (asset) with id 2
$ kohle-cli account add Groceries --type asset
Added account Groceries (asset) with id 3
$ kohle-cli record 2026-03-05 "Corner shop" 80 --from Checking --to Groceries
Recorded 80 EUR: credited Checking, debited Groceries
$ kohle-cli report balance Checking
unit                     quantity  price    price date      market value  status      average cost
---------------------  ----------  -------  ------------  --------------  --------  --------------
EUR                        -80.00  -        -                     -80.00  -                   1.00
Total (base currency)      -80.00  -        -                     -80.00  -                   -
```

The account is negative because only the spending was recorded, not the
money that arrived. Paying 80 euros out of an account that holds nothing is
allowed.

An account that holds other units gets a row for each. A unit's price, price
date and status come from the closes stored by `kohle-cli price fetch`; reports read
those and never fetch one themselves, so an account whose units have no stored
close is valued at cost and says so:

```console
$ kohle-cli account add Checking --type asset
Added account Checking (asset) with id 2
$ kohle-cli account add Broker --type asset
Added account Broker (asset) with id 3
$ kohle-cli unit add ACME "Acme Global Equity" --kind security
Added unit ACME (security) with id 1
$ kohle-cli record 2026-03-06 "Buy ACME" 10 --from Checking --to Broker --to-unit ACME --to-price 100
Recorded 10 ACME @ 100: credited Checking, debited Broker
$ kohle-cli report balance Broker
unit      quantity  price    price date      market value  status                average cost
------  ----------  -------  ------------  --------------  ------------------  --------------
ACME         10.00  -        -                    1000.00  no price (at cost)          100.00

Market value: 1000.00
1 of 1 holdings estimated (0 stale, 1 at cost)
```

`average cost` is what was paid per unit, so the market value of 1000.00 here
is the cost. The `Market value` and estimate lines print only when the account
holds a unit other than euros. [Prices](prices.md) explains the stored closes
and the `fresh`, `stale` and `no price` statuses, and `--max-age-days` is in the
[command reference](reference.md).

`kohle-cli ledger-entries list` lists the lines that hit an account between two dates. It
shows the counterparty an imported line came from, or `-` for an entry made by
hand:

```console
$ kohle-cli account add Checking --type asset
Added account Checking (asset) with id 2
$ kohle-cli account add Groceries --type asset
Added account Groceries (asset) with id 3
$ kohle-cli record 2026-03-05 "Corner shop" 80 --from Checking --to Groceries
Recorded 80 EUR: credited Checking, debited Groceries
$ kohle-cli ledger-entries list Groceries --from 2026-03-01 --to 2026-04-01
  entry_id  date        description    counterparty    side      quantity  unit      value
----------  ----------  -------------  --------------  ------  ----------  ------  -------
         1  2026-03-05  Corner shop    -               dr           80.00  EUR       80.00
```

`side` says whether the line is a debit (`dr`) or a credit (`cr`), and the
`entry_id` is the handle other commands use for that entry.

`kohle-cli history` is the audit trail: one group for each successful change to
the ledger, newest first. Each group shows:

- `group`, its number;
- `time`, when it was written, in your local time;
- `label`, the command and its main arguments;
- `undo`, which says `not undoable` for a group that can never be undone, and
  `undone by N` for one that group N reverted (see
  [Undo and redo](undo.md));
- `change`, one line for each row the command created or deleted, named by its
  table and id, and one line for each column it updated, with the value before
  and after. `-` stands for no value.

The first group is `init` recording the start workday calendar, which is not
undoable. The first entry also creates the EUR unit, so its group holds two
changes. Groups recorded before kohle kept labels have an empty `label` and are
`not undoable` too, and their updates show only `updated`, with no values.
Reading a ledger writes nothing here:

```console
$ kohle-cli account add Checking --type asset
Added account Checking (asset) with id 2
$ kohle-cli account add Groceries --type asset
Added account Groceries (asset) with id 3
$ kohle-cli record 2026-03-05 "Corner shop" 80 --from Checking --to Groceries
Recorded 80 EUR: credited Checking, debited Groceries
$ kohle-cli history
  group  time              label                             undo          change
-------  ----------------  --------------------------------  ------------  --------------------------
      4  2026-06-17 09:00  record 2026-03-05 Corner shop 80                units 1 created
                                                                           journal_entries 1 created
      3  2026-06-17 09:00  account add Groceries                           accounts 3 created
      2  2026-06-17 09:00  account add Checking                            accounts 2 created
      1  2026-06-17 09:00  init                              not undoable  calendar_entries 1 created
```

An update shows what it replaced. Setting a cap for a date that already has one
changes that entry:

```console
$ kohle-cli account add Groceries --type expense
Added account Groceries (expense) with id 2
$ kohle-cli spending-cap set Groceries 200 "day 1" --from 2026-01-01
Set cap on Groceries from 2026-01-01: 200.00, day 1
$ kohle-cli spending-cap set Groceries 250 "day 1" --from 2026-01-01
Set cap on Groceries from 2026-01-01: 250.00, day 1
$ kohle-cli history
  group  time              label                                           undo          change
-------  ----------------  ----------------------------------------------  ------------  -------------------------------
      4  2026-06-17 09:00  spending-cap set Groceries 250 from 2026-01-01                cap_entries 1: amount 200 → 250
      3  2026-06-17 09:00  spending-cap set Groceries 200 from 2026-01-01                cap_entries 1 created
      2  2026-06-17 09:00  account add Groceries                                         accounts 2 created
      1  2026-06-17 09:00  init                                            not undoable  calendar_entries 1 created
```

A column the command left as it was, here the rule, has no line, and a command
that changes nothing adds no group.

A command that fails exits non-zero and writes its message to stderr, so a
script can test for failure with `kohle-cli ... || handle-failure`, and a
redirect captures results rather than errors.
