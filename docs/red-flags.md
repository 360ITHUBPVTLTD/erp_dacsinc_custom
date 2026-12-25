# Red Flags page

`/app/red-flags`: one page for management with what needs attention, by module (CRM, Operations, Accounts, Bank &
Entries, Stores, Master Data). It only reads; no document is changed from it. Code: `red_flags.py` and `page/red_flags/`, used by nothing else.

- **Who:** the Page's roles (Admin). Every method checks `Page.is_permitted()`, so to let another role in, add it on the Page.
- **Red = act now, amber = watch.** A flag with nothing in it moves to "No problem found".
- **Counts** are kept for 10 minutes; *Refresh* works them out again. A list and the Excel are always live.
- **Groups** (duplicates): records that belong together are listed under each other, and the card counts the groups.
  Searching keeps the whole group.

## Changing a flag

Each flag is one entry in `FLAGS`: tab, level, title, `why` (what this means), `who` should act, `do` (what to do), columns, and
`sql` (or `rows`, a function). Write the texts in everyday words, for someone who isn't an accountant. The page
and the Excel need no change. Day limits are in `LIMITS`, the credit-limit amount in `BIG_OVERDUE`. A row's `amount` is
added up beside the flag, `person` columns get the filter, and `grp` groups rows. Every list shows who created the
document: `_cols` adds *Created by* when no column says so. Ledger flags show the entry to look at first and who entered it
(`_with_entry`). `one=True` counts the whole list as one problem.

**Linked documents:** `links="<DocType>"` counts what each record is used in (`LINKS`: orders, deliveries, invoices …; for
customers and suppliers also payments / journals and the balance). For records entered twice, `_suggest` proposes the one with
the most linked documents to keep; the others are "Not used" (nothing linked, no balance) or "Combine with …".

## Rules worth knowing

- **Entered twice / sharing a GSTIN:** one GSTIN with nearly the same name (`_alike`: punctuation and Pvt / Ltd ignored, one
  typing slip allowed, numbers must match) is red. Different names on one GSTIN are normal for branches, so amber.
- **Same customer PO:** compared over all customers' Sales Orders, because the customer itself may be entered twice.
  Sales Invoices are not compared: part billing repeats the PO number.
- **Customer invoices overdue** covers this system's invoices; opening balances (opening Journal Entries) are their own flag.
- **e-Invoice** starts from GST Settings' applicable date and is empty when e-Invoicing is off.
- **Below cost** marks lines whose cost is over 3 times the price "Check item cost": usually a wrong valuation, not a bad sale.
- **Raw material extra / short / none** follow the Jobber Tracker's rule, so the counts equal its cards (extra and short both
  include orders that are extra on one item and short on another). Values use the stock valuation rate.
- **In the books, not matched with the bank** looks only at ledgers with a statement loaded, and only up to its last date
  (`_statement_accounts`): later entries can't be matched yet. Matched = `clearance_date` is set.
- **Accounts with an unusual balance** leaves out cash, bank, receivable / payable, round off, stock adjustment and small
  differences (`WRONG_SIDE_FROM`). Advance tax can be a good reason.

## Summary figures and reports

`_money()` gives the figures on top of the Summary. *Customers owe us* and *We owe suppliers* come from
`party_group.get_parties_outstanding`, the Group Outstanding page they open, so the two agree. `REPORTS` lists every report and page (All reports tab, and under each
module's flags); only those that exist on the site and the user may open are shown. `SEE` says which report shows a flag in
full and with which filters: the values must be ones the report's own filter offers. Add a new report to `REPORTS`.
Each module has one colour in `red_flags.js` (`.rf-m-<tab>`).
- **Opening balance not tallied** lists what was entered against Temporary Opening by kind (`_opening_parts`); have − owe in its
  total line is the difference, so one of the kinds is incomplete or wrong.
- **Bank statement line loaded twice** (`_bank_lines_twice`): in each group the copy already matched is kept, else the first
  uploaded. *In the bank, not matched* still counts the extra copies, but marks them and says how many are really pending.
- **Payment entered twice** (`_payment_twice`): the rule of [payment-duplicate.md](./payment-duplicate.md), plus same party, day
  and amount. Part entries within the bank amount are left out.
- **Bank line on the wrong side**: the rule of [bank-line-check.md](./bank-line-check.md).
