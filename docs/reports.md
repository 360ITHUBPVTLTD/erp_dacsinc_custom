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
  - Taxable Value (net total) and GST (total taxes).
  - Due Date, and **Overdue (Days)**. Overdue is filled only on an invoice that still has
    something outstanding past its due date. It is blank on returns and paid invoices, and
    shown in red.
  - Place of Supply and GST Category.
  - Sales only: Order Category (from the linked Sales Orders, when that field exists);
    e-Invoice status (`Generated` whenever an IRN exists, coloured), and e-Way Bill.
  - Purchase: e-Way Bill.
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
