# Financial engine specification

## Decimal rules (approved)

- All money uses Python `Decimal` with precision 28 and `ROUND_HALF_UP`. No `float`, anywhere.
- Precision 28 means 28 significant digits, not decimal places.

Implementation rules:

1. Build Decimals from strings only. Turn on the `FloatOperation` trap so mixing in a float raises an error.
2. Run every calculation inside an explicit `localcontext`. Setting the context once at startup is not enough,
   because other threads start from their own default.
3. Do not round inside a calculation. Quantize to `0.01` once, at the edge: a stored result or an API response.
4. If a rate is applied per line and the lines must add up to a total, define which one is rounded and book the
   difference explicitly. Never spread it silently.
5. Format for the API as fixed-point text with two decimals, such as `"1250.50"`. Never send a JSON number,
   `"1E+3"` or `"-0.00"`.
6. Read spreadsheets without passing through a float. Many readers return a float for a numeric cell. Read the
   stored text, or reject values whose scale is not plausible.

`ROUND_HALF_UP` rounds ties away from zero: `0.005` gives `0.01` and `-0.005` gives `-0.01`. The frontend's
`rateOfFils` does the same.

## Figures

Definitions follow the sample engine in `frontend/lib/mock-api.ts`. Refunds reduce net sales (D4).

| Figure | Definition | Caution |
| --- | --- | --- |
| Net Sales (Ex-VAT) | Sales without VAT, less refunded sales | |
| Marketplace costs | Commission, fulfilment, advertising and other fees, without VAT | |
| Contribution after Marketplace Costs | Net sales less marketplace costs | Before COGS and expenses. Never "profit" on its own |
| Expected payout | Contribution + VAT collected - VAT on fees - reserve held + reserve released + adjustments | Cash, not profit. It is the sum of all lines, so it is known even if the VAT is not |
| Adjustments | Reimbursements, penalties and other corrections, as printed | In the payout, not in the contribution (confirmed on 2026-12-24) |
| Operating expenses | Live `operating` expenses, not scheduled | Excludes inventory |

The core is `backend/app/engine.py`, without files or the database. It follows these rules:

- Lines are saved already rounded or as printed. A figure is their exact sum, and the API rounds it once.
- VAT lines belong to the sales on Amazon.ae and to the fees on Noon.
- If the VAT of a line is unknown, its net amount lies between the amount without 5% VAT and the whole amount. The figure then has a lowest
  and a highest value, no amount, and the status `incomplete`.
- The bridge is given only if every step is known, and it must lead exactly to the payout.
- No lines give `incomplete`, never a finished zero.

The bridge from contribution to payout is an explanation. It is always labelled "Explanation only — not proof of
profit". The frontend's `profit_to_payout_bridge` field keeps its name.

## Labels from the marketplaces

The product owner's rule (2026-12-24): Amazon publishes no fixed list of `amount-description` values, so a label that the app does not
know is shown as unmapped, with its name. It is never dropped, and never added to a sale, a fee or a refund. Since 2026-12-27 (D32) it is
converted into a line of the type `unmapped` and no longer held, so the payout is complete. The bridge from gross sales to payout has a step
"Not mapped yet" for it, and the contribution leaves it out.

- The meaning of an Amazon line comes from three columns together: `transaction-type`, `amount-type` and `amount-description`.
- A Noon row holds several amounts. Validate must check that they add up to the row's own total, so that an amount in a column that
  was dropped is noticed.
- Noon's payments for lost and damaged stock, and corrections of them, are reimbursements. A row of a delivered item whose net proceeds are
  negative is a partial refund, whatever its label (D44). A live export must confirm both.
- Noon's statement detail report states its fees without VAT and gives the VAT as separate lines. Real transactions exports can say
  "including VAT" in the header instead. The stored mapping keeps the header that was found, so Validate can tell. It never guesses.

### How a row is read (Validate, `backend/app/cells.py` and `lines.py`)

| Cell | Read | Quarantined |
| --- | --- | --- |
| Amount | `1250.50`, `-12`, `1,250.50`, `(12.00)`, `12.00-`, `AED 5`, Arabic digits, at most 4 decimals | `1,50`, `1e3`, another currency. An empty amount is missing, not zero |
| Amount that Excel stores as a number | The stored text, rounded to the 15 digits that Excel shows. Never a float | More than 4 decimals after that |
| Date | `2026-01-31`, `2026/1/31`, `31.01.2026`, `31 Jan 2026`, with or without a time, and Excel dates | Text that is no date |
| Time with a zone | The date in the UAE | |
| Time without a zone | The date as printed | |
| Date with slashes | `31/01/2026` and `01/31/2026`, which can be read in one way only. `01/02/2026` has the day first, unless the file proves the opposite or the member says so (D36) | |
| Product code | Anything up to 100 characters. It never stops a line of a statement | An order line without a usable code |
| Order, statement or payout number | Letters, digits, `-` and `_`, up to 64 | All else, because it could be a name or a phone number |

- **Sign of Noon's deductions:** Noon does not say whether a fee of 10 is written as 10 or -10. For each file, Validate tries both and
  takes the one with which more rows give their own stated total. A row that then does not fit is held as `amounts_do_not_add_up`, or as
  `conflicting_signs` if it fits the other way only. If neither way wins, no such row is converted.
- **Noon transactions:** a row called Payment or Payout is a payout, not a sale or a fee. A balance transfer is unknown and becomes an `unmapped` line.
- **Amazon orders** are not lines of a statement. Cancelled, pending and unshipped orders are counted as ignored. Whether `item-price`
  includes VAT is not known, and the answer says so.
- **Two columns for one fee**, such as "Referral Fee" and "Referral Fee including VAT": a row is converted if only one is filled, if both
  have the same amount, or if the second is the first plus 5% to the fils. A row in which they differ otherwise is held as
  `conflicting_columns`. The 5% only compares two printed amounts. For Noon, the one that gives the row's own total counts. In an Amazon
  settlement such a column is never added up, because the fee has a line of its own.
- **Headers and labels:** capitals, spaces, signs, plurals and a short list of known spellings ("Fullfilment", "Nr", "incl.") make no
  difference. A header of 8 letters or more may have one typo, if only one known name is that close. A label may not. "Including VAT" and another currency always stay a difference.
- **Amazon statement facts** (period, total, payout date) that are unreadable or contradict each other are not used and are named in
  `unclear`. The lines are still converted, and the balance is then `not_possible`. If more than half of the rows agree on a date, that
  date counts, and the row that differs is held. A total or currency never goes by majority.
- **Rows of another marketplace:** a row of an Amazon settlement that names Noon or another Amazon site in `marketplace-name` is held as
  `other_marketplace`. It must not enter the figures of an Amazon.ae account. "Non-Amazon" is a service of Amazon and is read.
- **Total rows and repeated headers** in a sheet are left out and counted as `total_row` and `repeated_header`. A row is a total only if every
  text in it says so.
- **The same row in two files or sheets** of one upload is held as `duplicate_row`. Equal rows inside one sheet all count, because Amazon
  prints them for equal units.
- **Formulas without a saved result** (`backend/app/inspect_worker.py`): `+ - * /`, SUM and ROUND over cells of the same row are worked out
  with decimals. Anything else, and a cell such as `#REF!`, holds its row and is named. A saved result is used as it is.
- **Currency:** none is ever assumed, converted or added to another. A report is in one currency, which a member confirms. If its files name none
  or more than one, the member must say it first, and rows in another currency are held. Text about a currency that cannot be read never
  stops a file: it is kept as printed and marked. Currencies with three decimals (BHD, IQD, JOD, KWD, LYD, OMR, TND) are recognised and
  refused, because amounts are kept with two.
- **Settlement overview:** a table with one row for each settlement (number, date, gross, fees, refunds, net). Each row must add up. It is saved
  as `overview-<number>`, so it never replaces the marketplace's own report.
- **VAT that Amazon keeps** (`ItemWithheldTax`, `MarketplaceFacilitatorVAT-...`) is a VAT line. Nothing says whether it reached the tax authority.
- **"Including VAT" fees** are shown as they are printed. Confirm splits the VAT off, see "VAT fields".
- **Statement and payout numbers** may have separators: `2026/01` becomes `2026-01`. Marks that keep a number as text (`'123`, `="123"`, `123.0`)
  are dropped. A number that a spreadsheet program rounded (`1.1E+10`) is held. The label of a held row says which number is meant and
  what is wrong with it, and never shows the value.
- **An empty posted date** in an Amazon settlement is no reason to hold the row if the settlement states its period. The line is saved without
  a day (migration 16), and the statement shows how many there are. A date that is filled and unreadable is still held.
- **Letters that are neither UTF-8 nor UTF-16** become a replacement mark and are never guessed. A number or code that has one is not used.
- **A CSV row with broken quotes** is held as `broken_row`. The rows around it are read.
- **A CSV row that is wholly in quotes** is one cell. It is opened if that gives exactly as many columns as the table has, and at least four.

**To confirm on live exports before a real seller:** all headers, `item-price` with or without VAT, the sign of Noon's deductions, the header
of the partner SKU, the way dates are written (unclear ones with slashes are held), and the Amazon and Noon labels in
`lines.py`. The Amazon labels come from an unofficial list.
- In the Noon transactions export, payouts and balance transfers are rows like any other. They are not sales or fees.
- Noon does not document whether deductions are negative. Check it on a real export.
- Whether `item-price` in the orders report includes VAT is not confirmed yet. The product owner checks it on a real export. Until
  then Validate must not assume it.

## What is saved (Confirm, `backend/app/importing.py`)

- Lines, payouts, order lines and held rows, with their sheet and row number. Amounts are saved as printed, with
  the VAT fields below. `price_includes_vat` of an order line is empty, because nobody knows it yet.
- A Noon export that names no statement is saved as `export-<first day>-<last day>`. Rows of a later export inside that period are
  ignored as already imported. A row on the last day of it is held, because the earlier export may have been made during that day.
- **One source for each figure (Days 20 to 23):** a Noon transactions export, a Noon statement and a Noon payout summary can describe the same
  money. All can be saved, and the app cannot always tell that they overlap. No figure may add one kind to another.

## VAT fields

Each sale, refund and fee line stores three amounts and says where the VAT came from:

| Field | Meaning |
| --- | --- |
| `amount_ex_vat` | Net amount |
| `vat_amount` | VAT |
| `amount_inc_vat` | Gross amount. Must equal the other two added together |
| `vat_rate` | For example `0.05`. Zero-rated and exempt are different treatments, not only a rate of zero |
| `vat_treatment` | `standard`, `zero_rated`, `exempt`, `out_of_scope` or `unknown` |
| `vat_source` | `statement` or `derived` |

- A VAT amount on the statement is used as it is, never recalculated.
- If only a gross amount exists at the standard 5% rate: net = gross / 1.05 rounded to `0.01`, and
  VAT = gross - net. The two then always add up. The figure is `estimated`.
- If the treatment is `unknown`, no VAT is guessed. The line is flagged and the figure is `incomplete`.
- The app does not prepare a VAT return.

What `backend/app/vat.py` takes as known:

| Line | VAT |
| --- | --- |
| A VAT line | All of it is VAT, and nothing of it is net |
| Amazon price or discount | Net, if the VAT lines of the same settlement, order, price and direction are 5% of it. Each may be rounded by half a fils |
| Amazon fee | `unknown`, until a live export or invoice shows whether VAT is in it |
| Noon fee under a header "including VAT" | Split at 5%, `derived` |
| Noon fee in the statement detail report | Net. Noon documents it |
| Noon fee in the demo statement report | Net, if "VAT on fees" is 5% of the fees of the row |
| Any other Noon fee, and all Noon sales | `unknown` |
| Reserve | `out_of_scope` |
| Adjustment | `unknown`. It is in no net figure |

## Test Family 1: statement and payout balance

Asks: **did we account for every dirham the marketplace reported?** It runs on real batches at Validate, again inside
Confirm on the rows as they were saved, and on every Rebuild. The rules are in `backend/app/balance.py`.

| Test | Passes when |
| --- | --- |
| Statement balance | Opening balance + all lines, quarantined included = closing balance and payout |
| Stated totals | Our sum for each section = the total printed in the file |
| Line completeness | Rows read = rows classified + quarantined + deliberately ignored |
| VAT arithmetic | Net + VAT = gross on every line |
| Payout match | Statement payout = bank amount, when a member confirmed it |

How it is built:

- **Confirm reads everything back** before it finishes: rows read, lines, held rows, orders and VAT must equal the preview exactly.
  If one differs, nothing is saved. The outcomes are kept in `calculation_runs.test_outcomes`.
- **A statement has three checks:** its own stated total, Noon's list of payouts (same account and payout number), and the bank
  amount that a member confirmed. Each is `passed`, `failed` or `not_possible`. One failure makes the statement a discrepancy. No possible check
  is shown as "Cannot be checked" and never as a match.
- **Section totals** in the Noon payout summary are checked when it is read. A row that does not add up is held.

Tolerance is `0.00`. A difference is shown as a discrepancy, never absorbed.

**Limit:** a statement can balance while the profit figure is wrong. If a fee is classified as a refund, the total does
not change. So passing Family 1 allows the label "Matched to statement". It says nothing about profit.

## Analytics (`backend/app/analytics.py`)

`GET /v1/analytics?from&to&marketplace` gives the figures of the Analytics page. The contribution is on the Overview. Every sum is
a `Decimal` with precision 28, and half a fils is rounded up.

| Figure | Definition |
| --- | --- |
| Gross sales | Products as printed, before rebates, refunds and fees, and without shipping. On Amazon.ae without VAT, which has lines of its own |
| Shipping credits, rebates, refunds, reimbursements, penalties, other adjustments, reserve held and released | Each on its own, as printed. A minus sign means that it raises the payout |
| Net payout | The sum of all converted lines of the statements. Not a profit |
| Effective fee drag | Commission, fulfilment, storage, advertising and other fees as printed, divided by gross sales. Refunds, adjustments, reserves and separate VAT on fees are shown beside it and are not in it |
| VAT | What the reports state on sales and in fees. Lines whose VAT is unknown are counted beside it. The reports do not say what was paid to the tax authority |
| VAT bounds | The known VAT plus nothing, and plus the standard rate inside each unknown amount, rounded for each line. Sales and refunds can move both ends |
| Bank | What a member confirmed on the Payouts page and its difference to the stated payouts of the same statements. Until then "Not confirmed yet" |
| Held-row rate | Held rows divided by held and converted rows |

- Gross sales + VAT on lines of its own - everything taken out = net payout, exactly.
- A statement counts as a whole on the day it ends.
- A held row that a member decided about counts from then on, where they put it. A **manual adjustment** counts in the net payout but in no balance
  check: the check compares the net payout less the typed amounts. So it can never make a check pass.
- Statements with decisions or a rebuild are badged (`manual_rows`, `manual_amount`, `typed_amount`, `is_rebuilt`).
- Rows that wait are in no amount. Any such row, failed check or missing check keeps the figures from being "Matched to statement".
- Noon reports can describe the same money. For one account and overlapping days only the most detailed kind counts: statement detail,
  then statement report, then transactions export. A settlement overview counts only where no other report does. The list of payouts only checks statements. The others are listed as "not added up".
- The change is against the month before for a month or its first days, and otherwise against the same number of days just before.

### VAT in three tiers

| Tier | Where it comes from |
| --- | --- |
| Reported in the exports | `on_sales` and `on_fees`: VAT that a statement prints or settles |
| Checked with tax invoices | `invoiced`: the VAT of the uploaded invoices and credit notes for fees whose supply period ends in the range. `matches`, `differs`, or `within_range` while the VAT of some fees is unknown |
| Incomplete, so a range | The bounds above |

An invoice changes no other figure. No tier says what was paid to the tax authority.

## Orders and the way of their money (`backend/app/lifecycle.py`)

**Matching** goes by fixed rules, and never by a similar amount or date alone:

| Match | When |
| --- | --- |
| Exact | The orders report and a statement of the same account have the same order number and product code |
| Probable | The order number differs only in `-`, `_` or capitals; or the product code differs only in signs or capitals; or it is the marketplace's own number of the product; or the statement names no product and the order has one; or the sale is posted more than 2 days before or 90 days after the order date |
| Unmatched | No orders report has the order ("needs orders export"), the orders report has it without this product, or no saved statement has it |

- If two products could be meant, nothing is chosen: the line stays an item of its own.
- Every line of every counted statement is in exactly one item, or in `without_order` if it names none. The test for it adds them up again.

**Stage** of an item, the first that fits:

| Stage | When |
| --- | --- |
| Refunded | A statement has a refund of it. In part, if it is less than the sale |
| Refund pending | A list has a refund that waits, is done or has an unknown status, or the item came back, and no statement shows a refund |
| Settled | A statement has it |
| Unverified | Only held rows or a list name it, no statement of the account is saved, or a saved statement ends more than 30 days after the sale without it |
| Awaiting payout | None of these: the sale is too recent for the saved statements |

- **Strip:** the items of all stages, on statements that end in the range, plus the lines without an order, give the net payout exactly.
  The order value of items that wait is shown as "before fees" and is in no payout.
- **What the buyer was charged** comes from the statement, or else from the orders report. Products, shipping, separate VAT, the seller's
  discounts and what the marketplace paid are apart. "Paid by the buyer" is empty if a source does not settle it: always for Noon, which
  states proceeds only, and after a refund.
- **Lists** (returns, refund logs, reimbursements, payout and reserve schedules) repeat what statements say. They set a stage and are in no
  sum. A newer list replaces records with the same number, or else the same order, product and day.
- **Held rows** are counted beside an item and are in none of its sums. A decision by hand is a part of its step with its own amount, and a
  conflict after a rebuild has a badge.

## Test Family 2: profit-error injection

Asks: **if we got something wrong, would we notice?** It runs in CI on synthetic data. Each test plants one known
error in a correct dataset and must see the named check fail or the figure change by the exact amount.

| Planted error | Must be caught by |
| --- | --- |
| Drop a fee line | Statement balance |
| Duplicate a line, or upload the same file twice | Line completeness, duplicate check |
| Flip the sign of a refund | Statement balance |
| Classify a commission as a refund | Classification test. Family 1 still passes |
| Count VAT as revenue | Net sales differs by exactly the VAT |
| Treat a reserve as a cost | Contribution changes when it must not |
| Move a line across a month end in UTC instead of UAE time | Period test |
| Log stock as an operating expense | Expense treatment test |
| Include a scheduled or deleted expense | Expense total test |
| Remove a product cost | Missing COGS flag appears, and no profit after COGS is shown |
| Pass an amount through a float | `FloatOperation` trap |
| Guess the meaning of an unknown label | Figures test. The row must stay an `unmapped` line |
| Leave held rows out of the balance | Statement balance |
| Lose, repeat or change a line between the preview and the save | Read-back inside Confirm. Nothing is saved |

An injected error that nothing detects is a failed build. Every production bug in a figure adds a row here.

The tests are in `tests/backend/test_profit_errors.py`. They save one month from both marketplaces, worked out by hand, and compare every
figure of the engine, the Analytics page and the Overview with it. The missing COGS flag has its test in `tests/backend/test_flags.py`, which
saves product costs and takes one away. Another test makes sure that no answer of the API is
called a profit.

## Overview (`backend/app/overview.py`)

`GET /v1/overview?from&to&marketplace` reads the same statements as Analytics, with the same decisions by hand, and leaves out the same double
reports. So its expected payout is always the net payout of Analytics, to the fils.

| Figure | Definition |
| --- | --- |
| Net sales | Sales less refunds and rebates, without VAT |
| Marketplace costs | Fees without VAT. A positive number is a cost |
| Contribution after marketplace costs | Net sales less marketplace costs. Before COGS and expenses, and never called a profit |
| Expected payout | Everything on the statements, with VAT, reserves and adjustments, and without held rows |

- **Unknown VAT makes a range.** The lowest and highest figure are given, and `amount` is null. Nothing between the two is ever shown.
- **Every figure says why it is not confirmed** (`reasons`): a failed check, held rows, unknown or worked-out VAT, or a statement that cannot be
  checked. The status follows the order of D6.
- **Decisions by hand** count where the same row of a report would. A Noon shipping credit is an adjustment either way. VAT that a member names
  goes to sales or to fees, as they said.
- **The bridge** leads from the contribution to the payout. While VAT is unknown its first three steps are ranges that move together: more VAT
  means less contribution. The step "Together, whatever the VAT is" is their exact sum. The API answers with an error rather than show a
  bridge that does not end at the payout. It explains the payout and proves no profit.
- **The points** of the chart are the days on which statements ended, or months if there are many. Statements state no daily figures.

## Flags (`backend/app/flags.py`)

`GET /v1/advisor/flags?marketplace&from&to` lists what stands between the reports and a confirmed figure. Without dates it is about everything
that is saved. Flags are worked out at each request, from the same rows as the figures, and none is stored or changes a figure. The most
serious comes first:

| Flag | Raised when |
| --- | --- |
| `statement_mismatch` | A statement fails its balance check. The gaps are added up without their signs, so that two cannot cancel out |
| `quarantined_lines` | Rows wait for review. Their amount is in no figure |
| `decision_conflicts` | A decision by hand was kept against a newer reading of the report |
| `cannot_check` | A statement has no total to compare with |
| `vat_unknown` | The VAT of a line is not known |
| `needs_orders_export` | A statement names an order that is in no saved orders report |
| `unverified_orders` | An order is "Unverified", with the rule of 30 days or because its rows are unclear |
| `buyer_paid_unknown` | A Noon item does not state what the buyer paid. It stays blank |
| `missing_cogs` | A product was sold on a day for which no product cost is saved |
| `decided_by_hand` | Rows count because a member said so |
| `bank_mismatch` | A member confirmed a deposit that is not the expected amount |
| `unconfirmed_payout` | A payout waits for a member to confirm it at the bank |
| `header_check` | A saved Noon orders report, or an Amazon returns or reimbursement report. Their headers are a best guess |
| `live_checks` | Other open checks on a live export that concern a saved report |

## Payouts (`backend/app/payouts.py`)

`GET /v1/payouts?from&to&marketplace` lists one payout for each account and payout number.

- **Expected at the bank** is the total that the statement states. If it states none, it is the amount on Noon's list, and then the
  sum of the converted lines, named as worked out. It is rounded to fils for the comparison.
- **A payout that only stands on Noon's list** is shown apart and is in no total, because no statement explains it.
- **States:** `confirmed` (exactly equal), `differs`, `waiting`, and `no_deposit_due` when nothing or less than nothing is expected.
- **A confirmation** holds the amount and day that a member read on the bank statement. It changes no other figure. It is refused if the
  expected amount changed since the member saw it. Taking it back keeps it in the history.

## Fees and refunds (`backend/app/fees.py`)

`GET /v1/fees?from&to&marketplace` splits the fees and refunds of Analytics by the name that the marketplace prints, and adds up to them.

- **Unusual commission:** the rate of a sale is compared with the median of the same product in the same account, from three whole sales on.
  It is listed when it is at least 1 percentage point and AED 1.00 away. It is a question for the marketplace, not proof of an error. The
  app knows no published rates.

## Products and unit costs (`backend/app/products.py`)

`GET /v1/products?from&to&marketplace` gives the contribution of each product, and what cannot be given to one.

- **Units** come from the orders report. An order that is spread over several statements counts its units once, on the first statement
  that has its sale.
- **The cost** is the unit cost that was in force on the day of the sale. Members enter it, with the day from which it holds. A correction
  replaces it and keeps the old one in the history.
- **A result after product costs** exists only when every sold item has units and a cost. Otherwise it is missing, never zero, and
  `missing_cogs` is raised. It is not a net profit: the expenses are not in it.
- **The same code in another shop** is only a suggestion. A member joins two codes, and can separate them again.

## Quarantine rules

A line is quarantined when its needed amount or reference cannot be read, its currency is not the one of its report, its VAT does not add up, its amounts
do not give the total that the row states, or it repeats another row. An unknown label, a renamed or a missing column is no reason (D32).

- **A sheet without all amount columns** is read in part. If its columns do not explain the total of a row, the rest becomes an `unmapped`
  line called "Not in the columns that were read". If all columns were read, such a row is held.

- It is in no reported figure, but it **is** in the statement balance, so the gap stays visible.
- While lines are quarantined, every figure they could affect is at best `incomplete`.
- A line leaves quarantine only through a new rule version followed by a Rebuild, or a member's recorded decision.
- Every held row has one exact reason, from the list `REASONS` in `backend/app/validation.py`. It is saved apart from the lines, with
  that reason, when the member confirms.
- **A row with a readable amount** keeps that amount. A member says only what it is, or leaves out a row that is held as a double.
- **A row without a readable amount in the currency of its report cannot be marked as resolved.** A member can enter a manual adjustment, which is saved as such.
- Holding rows never changes a stated total, and no total is adjusted to make a balance pass.
- Nothing is guessed. A similar fee name is a suggestion for a person, not a classification.

## Statuses

The API sends one of five values per figure, exactly as in `frontend/lib/contract.ts`. If several apply, the first
in this order wins (D6):

| Order | Status | When |
| --- | --- | --- |
| 1 | `discrepancy` | A balance test failed |
| 2 | `incomplete` | Data is known to be missing: quarantine, absent statement, unknown VAT |
| 3 | `estimated` | Any part is derived or not final |
| 4 | `matched` | Every line comes from a statement and Family 1 passes |
| 5 | `complete` | All expected input is present, but there is no statement to match against |

Statuses are set for each figure on its own. A matched net sales figure does not make the contribution matched.
