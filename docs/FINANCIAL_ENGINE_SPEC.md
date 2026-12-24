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
know goes to quarantine with its name. It is shown as unmapped. It is never dropped, and never added to a figure.

- The meaning of an Amazon line comes from three columns together: `transaction-type`, `amount-type` and `amount-description`.
- A Noon row holds several amounts. Validate must check that they add up to the row's own total, so that an amount in a column that
  was dropped is noticed.
- Noon's statement detail report states its fees without VAT and gives the VAT as separate lines. Real transactions exports can say
  "including VAT" in the header instead. The stored mapping keeps the header that was found, so Validate can tell. It never guesses.

### How a row is read (Validate, `backend/app/cells.py` and `lines.py`)

| Cell | Read | Quarantined |
| --- | --- | --- |
| Amount | `1250.50`, `-12`, `1,250.50`, at most 4 decimals | `1,50`, `(12.00)`, `AED 5`, `1e3`. An empty amount is missing, not zero |
| Amount that Excel stores as a number | The stored text, rounded to the 15 digits that Excel shows. Never a float | More than 4 decimals after that |
| Date | `2026-01-31`, `31.01.2026`, with or without a time, and Excel dates | `01/02/2026`, unless other dates prove the order |
| Time with a zone | The date in the UAE | |
| Time without a zone | The date as printed | |
| Date with slashes | `31/01/2026` and `01/31/2026`, which can be read in one way only. `01/02/2026` is read if such dates in the same file prove the order | `01/02/2026` if nothing proves it, or if two dates disagree |
| Product code | Anything up to 100 characters. It never stops a line of a statement | An order line without a usable code |
| Order, statement or payout number | Letters, digits, `-` and `_`, up to 64 | All else, because it could be a name or a phone number |

- **Sign of Noon's deductions:** Noon does not say whether a fee of 10 is written as 10 or -10. For each file, Validate tries both and
  takes the one with which more rows give their own stated total. A row that then does not fit is held as `amounts_do_not_add_up`, or as
  `conflicting_signs` if it fits the other way only. If neither way wins, no such row is converted.
- **Noon transactions:** a row called Payment or Payout is a payout, not a sale or a fee. A balance transfer is unknown and is quarantined.
- **Amazon orders** are not lines of a statement. Cancelled, pending and unshipped orders are counted as ignored. Whether `item-price`
  includes VAT is not known, and the answer says so.
- **Two columns for one fee**, such as "Referral Fee" and "Referral Fee including VAT": a row in which both have the same amount, or only
  one is filled, is converted. A row in which they differ is held as `conflicting_columns`.
- **Headers and labels:** capitals, spaces, signs, plurals and a short list of known spellings ("Fullfilment", "Nr", "incl.") make no
  difference. No other similar name is accepted. "Including VAT" and another currency always stay a difference.
- **Amazon statement facts** (period, total, payout date) that are unreadable or contradict each other are not used and are named in
  `unclear`. The lines are still converted, and the balance is then `not_possible`.
- **"Including VAT" fees** are shown as they are printed. Confirm splits the VAT off, see "VAT fields".
- **Statement and payout numbers** may have separators: `2026/01` becomes `2026-01`. Marks that keep a number as text (`'123`, `="123"`, `123.0`)
  are dropped. A number that a spreadsheet program rounded (`1.1E+10`) is held. The label of a held row says which number is meant and
  what is wrong with it, and never shows the value.
- **An empty posted date** in an Amazon settlement is no reason to hold the row if the settlement states its period. The line is saved without
  a day (migration 16), and the statement shows how many there are. A date that is filled and unreadable is still held.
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
  amount from Day 24. Each is `passed`, `failed` or `not_possible`. One failure makes the statement a discrepancy. No possible check
  is shown as "Cannot be checked" and never as a match.
- **Section totals** in the Noon payout summary are checked when it is read. A row that does not add up is held.

Tolerance is `0.00`. A difference is shown as a discrepancy, never absorbed.

**Limit:** a statement can balance while the profit figure is wrong. If a fee is classified as a refund, the total does
not change. So passing Family 1 allows the label "Matched to statement". It says nothing about profit.

## Analytics (`backend/app/analytics.py`)

`GET /v1/analytics?from&to&marketplace` gives the figures of the Analytics page. It has no contribution, which waits for Day 23.

| Figure | Definition |
| --- | --- |
| Gross sales | Sales as printed, before refunds and fees. On Amazon.ae without VAT, which has lines of its own |
| Net payout | The sum of all converted lines of the statements. Not a profit |
| Effective fee drag | Commission, fulfilment, storage, advertising and other fees as printed, divided by gross sales. Refunds, adjustments, reserves and separate VAT on fees are shown beside it and are not in it |
| VAT | What the reports state on sales and in fees. Lines whose VAT is unknown are counted beside it. The reports do not say what was paid to the tax authority |
| Held-row rate | Held rows divided by held and converted rows |

- Gross sales + VAT on lines of its own - everything taken out = net payout, exactly.
- A statement counts as a whole on the day it ends.
- Held rows are in no amount. Any held row, failed check or missing check keeps the figures from being "Matched to statement".
- Noon reports can describe the same money. For one account and overlapping days only the most detailed kind counts: statement detail,
  then statement report, then transactions export. The list of payouts only checks statements. The others are listed as "not added up".
- The change is against the month before for a month or its first days, and otherwise against the same number of days just before.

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

An injected error that nothing detects is a failed build. Every production bug in a figure adds a row here.

## Quarantine rules

A line is quarantined when its type is unknown, its amount, date or reference cannot be read, its currency is not AED, its
VAT does not add up, or its amounts do not give the total that the row states.

- It is in no reported figure, but it **is** in the statement balance, so the gap stays visible.
- While lines are quarantined, every figure they could affect is at best `incomplete`.
- A line leaves quarantine only through a new rule version followed by a Rebuild, or a member's recorded decision.
- Every held row has one exact reason, from the list `REASONS` in `backend/app/validation.py`. It is saved apart from the lines, with
  that reason, when the member confirms.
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
