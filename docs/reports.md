# Script Reports — filters and the finance reports

The app's Script Reports live in `erp_dacsinc_custom/erp_dacsinc_custom/report/<name>/`.
Frappe loads a report's `.py` from `scrub(report_name)`. A folder whose name doesn't match a
Report record (`statutory_compliance_calendar/`, `purchase_and_vendor_performance/`) is a stale
copy that never runs, so don't edit it.

## Select filters: a blank option means "All"

Every Select filter whose first option is blank shows that option as **`<Filter>: All`**
(for example `Doc Type: All`, `Status: All`, `Closing Status: All`):

```js
options: [{ value: "", label: __("Status: All") }, "Open", "Closed"]
```

The value stays `""`, so saved filters, Auto Email Reports and the Python side don't change.
Only the text changes. A plain `""` option rendered as an empty box with no placeholder,
because Frappe shows a Select's placeholder only when the selected option has no text.
Users couldn't tell whether an empty box meant "everything" or "nothing picked yet".

Rule for new reports: **blank must really mean All in the Python.** Never fall back to one
of the values (`filters.get("x") or "Invoice"`). If the report needs a default, set
`default:` in the JS filter and leave blank as All.

## Total row on every report

Every app report has **Add Total Row** on (Report JSON `add_total_row: 1`; migrate syncs it). Two exceptions:
Tax and Statutory Filing Tracker has no amounts, and Closing Stock Summary is a tree that writes its own
subtotals and Grand Total (docs/closing-stock-summary.md). The total is the sum of the rows that are
shown, so it follows the filters and the column filter boxes. Debit / credit notes are negative and net off.

A column where a sum means nothing carries **`disable_total: 1`** in its column definition, and its total
cell stays blank:
- rates and percentages: GST Rate %, Rate %, Rejection %, % Delivered, % Billed;
- days: Overdue (Days), Delay (Days), Days Late / Early, Lead Age;
- cash balances that roll from one shift to the next: Store Cash Book's Left at previous closing, Opening
  cash, Expected cash, Counted cash and Left in drawer; Store Daily Ops' Expected Cash, Cash Counted and Cash in
  Drawer;
- counts of different customers (Store Daily Ops › Customers), and hidden flag columns.

Rules for a new report:
- Set `add_total_row` and mark such columns `disable_total: 1`.
- A text (Data) column that holds numbers needs `disable_total` too. The datatable adds up any number it
  finds in a column the total hook skips; Days Late / Early showed 4929.
- The report's formatter starts with:
  ```js
  if (column.disable_total && value === "") return "";
  if (data && data.is_total_row) return default_formatter(value, row, column, data);
  ```
  The total row reaches the formatter in three ways:
  - on screen, with no row data;
  - on Print, with `data.is_total_row` for text cells;
  - on Print, with **row 1's data** for Currency / Float cells.

  A blank Currency / Int / Percent would otherwise print "₹ 0.00" / "0" / "0%". An amount column's branch
  must format the cell's own `value`, never `data.<field>`, or Print shows row 1's amount as the total. That
  happened to PO Value and Rejected Qty.
- In Excel, Frappe's own total row adds up every number column. The export override blanks the
  `disable_total` cells (`_install_total_row_hook`, docs/export-letter-head.md), so the file matches the
  screen.

## Finance Billing and Collections

Side **Sales** (Sales Invoices) or **Purchase** (Purchase Invoices).

- **Doc Type**: `Invoice` (default), `Credit Note` / `Debit Note` (returns only), or
  **All** (invoices and their credit / debit notes together, returns negative).
  - In the All view the first column is "Invoice / CN No" ("Bill / DN No" for Purchase).
  - Both link columns show in the All view: Credit Notes (against an invoice) and Original
    Invoice (on a note).
  - The Invoice Type filter also offers `CN · Regular` / `CN · POS`.
  - The tiles count the notes too.
- **Columns** besides party, amount, outstanding and payment status:
  - Taxable Value (net total). Sales: GST (total taxes).
  - Purchase: the bill's tax rows split by ledger (`_purchase_tax_split`), so taxable value + GST Total
    + Other Charges − TDS deducted = the bill amount on every row:
    - **CGST / SGST / IGST**, and **GST Total** (with cess), from the GST Settings accounts.
    - **TDS**: a row on a TDS ledger, found the same way as the TDS Register (liability named "…TDS…",
      or a Tax Withholding Category account). It shows the amount cut. A TDS row set to **Add** raises
      what we owe the supplier instead of lowering it, so it is shown red with "⚠ Added", and a
      **TDS Added ⚠** tile counts those bills. They need correcting on the bill (Deduct).
    - **Other Charges**: any other tax row (a Deduct row is negative). Valuation-only rows are left out;
      they never reach the bill total.
    - Tiles: **GST** and **TDS Deducted** (bills only, not debit notes).
  - Due Date, and **Overdue (Days)**. Overdue is filled only on an invoice that still has
    something outstanding past its due date. It is blank on returns and paid invoices, and
    shown in red.
  - Place of Supply and GST Category.
  - Sales only: Order Category (from the linked Sales Orders, when that field exists);
    e-Invoice status (`Generated` whenever an IRN exists, coloured), and e-Way Bill.
  - Purchase: e-Way Bill.
- **Purchase: jobbers and job work.**
  - **Subcontract** filter: `Subcontracted` (job work), `Not Subcontracted`, or blank = all bills.
    A bill is job work when any of these is true:
    - it is ticked Is Subcontracted;
    - a line comes from a subcontracted Purchase Order (SCO);
    - a line comes from a subcontracted Purchase Receipt. Receipt lines added by hand have no PO link, so
      the receipt itself is checked.

    A debit note counts as job work when the bill it returns is job work.
  - **Jobbers only**: every bill of a supplier ticked Is Jobber. That includes goods bought from a jobber,
    not only job work.
  - The **Jobber** column shows `Job work`, `Purchase` (another bill of a jobber), or blank.
  - With either filter, the tiles and the Total row become the jobber outstanding.
- **Items column.** `N items ↗` (both sides) opens the invoice's lines with qty, rate and amount (`get_bill_items`;
  read permission on that invoice needed). Items picked in the Items filter come first, highlighted. When the lines don't add
  up to the Net Total (overall discount, or tax included in the rate), the difference has its own row. On Purchase:
  - Job work lines are grouped by SCO. Each line shows the **FG Item** and **FG Qty** beside the service item.
    The FG comes from the SCO line (`po_detail`), else through the receipt line to its SCO line, else from the
    Subcontracting Receipt line.
  - FG Qty is the billed share: line qty × FG qty ÷ service qty of that order line.
  - Lines with no link (added by hand on the receipt) are listed under "No SCO link" without an FG.
  - Each SCO and the bill end with a Total row. The amount total equals the bill's Net Total.
- **Items** filter (both sides, several items): the invoices with a line of any picked item (`_item_lines`).
  - The search is the Item field's own (`item_query`, docs/list-search.md): every word matches, in any order.
    Disabled items are not offered, as on documents.
  - The multiselect control filters the server's answer again in the browser, by the typed text as **one
    piece**, which hides "shirt 36 terrier night". So the typed text is added to each option's description
    in an HTML comment. Any multiselect that searches by words needs this.
  - **Item Qty** and **Item Amount** columns and a **Picked Items** tile show only the picked items (amount
    after discount, without tax). Every other amount is still the whole invoice.
  - A job-work bill lists the service item, so it is also found by its finished good, with the FG quantity.
- **Mode of Payment.**
  - POS invoices: from the invoice's own payments table, read in one batch query and summed
    per mode.
  - Other invoices: from the Payment Entries against them.
  - The payments table is **not** joined into the main query. A join repeats every item row
    once per payment row, so the amounts were multiplied (a ₹6,019 POS bill showed ₹48,152).

## Expense Claim Summary

- Cancelled claims are left out.
- The **Employee** filter is applied in the claim query. Item rows are read only for those
  claims.
- **Status** comes from the claim's own state, in this order. The Status filter matches the
  computed value.
  1. **Rejected**: status or approval status is Rejected.
  2. **Pending Approval**: a draft, or approval status not Approved.
  3. **Fully Paid**: status Paid.
  4. **Approved (Unpaid)**: sanctioned > 0 and nothing reimbursed.
  5. **Partially Paid**: some of the sanctioned amount reimbursed.
  6. **Approved**: anything else that is approved, for example sanctioned 0.
