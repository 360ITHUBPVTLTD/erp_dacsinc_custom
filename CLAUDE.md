# erp_dacsinc_custom — working notes for Claude Code

This app customizes ERPNext for Dac's Inc's merchandising / subcontracting
business. The two areas with the most custom logic — and the most subtle,
previously-buggy edge cases — are documented in `docs/`:

- `docs/order-flow-dashboard.md` — the Order Flow desk page (`erp_dacsinc_custom/page/order_flow/`):
  every tab, the Verify Customer Details approval dialog, and the
  cross-order stock-conflict indicators.
- `docs/so-rm-po-subcontracting-flow.md` — the Sales Order → Raw Material →
  Purchase Order → Subcontracting → Receipt chain: the Item Stock & Action
  Plan widget, the three raw-material "fetch" surfaces, and the coverage
  math that ties them together.
- `docs/access-worksheets.md` — the agreed access sheet (/roles-and-permissions):
  the source of truth for roles, Role Profiles, document permissions (with
  linked-document dependencies) and Order Flow tab / sub-tab visibility; saving
  it applies them. Role Permission Manager edits to sheet roles are read back
  into it (`access_reverse.py`); resets are System Manager only.
- `docs/pos-store-scope.md` — store-wise record scoping for POS Admin / POS
  Store Manager (Customer › POS Store).
- `docs/pos-stock-transit.md` — POS Stock Requests & Transfers page (/app/pos-stock; a tab for Material Requests, one for Stock Entries): every transfer from or to a
  POS store leaves the sender at once into the Transit warehouse until the receiver accepts it; short, reject, take back.
- `docs/pos-item-view.md` — store logins (Admin Settings › POS › Limited Item View) see an item's selling side and their own
  store's stock, never cost or other stores; enforced on every answer, no role permission changed.
- `docs/quotation-sharing.md` — a Quotation shared with a DAC CRM user can be submitted by them
  (share grants Submit; the Lead's Enquiry → Pipeline update doesn't need Lead access).
- `docs/lead-quotation.md` — Quotation from a Lead of an existing customer: switched to the customer, and
  the Lead's contact / address replaced by the customer's (else "Contact Person does not belong to …").
- `docs/sales-order-sharing.md` — Sales Orders shared with their Lead Owner.
- `docs/master-data-protection.md` — Customer / Supplier / Item Price: who views,
  pick-only users (no list, no form), no export / print / report, master reports.
- `docs/draft-guard.md` — a new PO / SCO / PR / PI / SCR / MR / DN / SI is refused
  while a draft for the same source line exists.
  PO lines from a Material Request may not ask for more than it has open (save and submit).
- `docs/operations-manager.md` — Operations Manager: Merchandiser User's work for every customer (no own-customer
  limit), no accounts, merchandiser-step approval only (not final); set up per site by patch, add-only.
- `docs/merchandiser-purchase.md` — Merchandiser User sees and creates only
  subcontracted POs; Stock Entries only for their orders' jobber transfers; no invoice amounts / payment status.
- `docs/crm-admin-review-dashboard.md` — CRM Admin Review dashboard (a DB-stored HTML
  block): Draft Pipeline, Visits & Follow-ups (new vs existing), unique Lead / Contact counts.
- `docs/chart-of-accounts.md` — chart of accounts corrections (patch run on migrate: moves, Tax
  types, unused duplicates disabled) and the account rules from here (one ledger per expense, TDS
  by section, vendors as Suppliers).
- `docs/returns.md` — Credit / Debit Notes, Sales / Purchase Returns: settlement (adjust vs refund),
  Finance › Returns / Notes, tracker / logistics / receipts handling, form rules, return print formats.
- `docs/einvoice-list.md` — Sales Invoice list: e-Invoice / e-Way Bill columns and filters, Ack No / Ack Date
  copied from the e-Invoice Log, Invoice Date and Ack Date from–to boxes.
- `docs/invoice-gstin-update.md` — customer's GSTIN given after the Sales Invoice was submitted: same-state only, no
  IRN / e-Way Bill, Accounts Manager / Admin; GST details updated, taxes and ledger untouched.
- `docs/print-formats.md` — Sales Invoice copies (Multi Copy Master over Format 4, why its header is
  rewritten), Credit / Debit Note and Payment Receipt formats; all shipped as app print formats.
- `docs/invoice-fetch.md` — "Fetch Pending to Bill" on a Sales Invoice opened directly: the
  customer's delivered, not-yet-billed Delivery Note lines (credit notes not netted off).
- `docs/bulk-payment.md` — the one Receive / Pay prompt (Finance › New, invoice rows, SI / PI forms): one
  invoice, many of one party, many parties (a Bulk Payment, one Payment Entry each) or an advance;
  deductions, cancel / delete / amend rules, receipt.
- `docs/charges.md` — freight / packing / insurance as item lines at the goods' GST rate: the charge items
  (patch), "Add charges" on sales and purchase drafts, why not tax-template rows.
- `docs/item-rate-history.md` — Previously Supplied Rate under the items of SO / SI / DN / PO: last 3 billed
  rates per item for the customer / supplier, full date-wise history on click; "Rate vs last bill" + Compare rates
  in the SO approval dialogs, Last bill column in Final Approve; who sees it: role lists in
  Admin Settings › Sales Order (empty = Sales Invoice / Purchase Order readers).
- `docs/export-letter-head.md` — the letter head (Admin Settings › Letter Head on Exports) on every report / list /
  dashboard export: Excel (Frappe's export endpoints overridden, app workbooks), report Print / PDF, statement
  PDFs; CSV and document prints untouched.
- `docs/rate-read-only.md` — item Rate is read-only on Quotation / SO / SI / PO / PI; users change
  the Price List Rate and the discount.
- `docs/overall-discount.md` — overall (Additional) discount on Quotation / SO / DN / SI /
  POS Invoice skips items ticked "Exclude from Overall Discount" (freight, packing); re-run
  its tests after every ERPNext update.
- `docs/item-taxes.md` — an item's Taxes table is rebuilt from its GST fields: 5% / 18% slab per
  In-State / Out-State, then Exempted rows (a line sold without GST picks "Exempted - IND"), and why
  the order and price ranges are set the way they are; Tax Category is always In-State / Out-State
  from the place of supply (`tax_category.py`), or a line loses its slab row.
- `docs/naming-series.md` — document numbers PREFIX/26-27/00001 (GST 16 characters, amended -1 included): the short
  financial year `.FYS.`, the series picked automatically (returns, payment type, POS store), where the options live.
- `docs/list-search.md` — search by parts of words everywhere ("mo ra" → "Mohan Madhan Raj": Link fields, list
  filter boxes, party searches), filter boxes on the important lists (patch), the Customer / Supplier lists' "Search
  everything" box (ID, name, mobile, GSTIN, group, address, contacts), Customer / Supplier search fields.
- `docs/item-barcode.md` — Item › Barcode field and the Barcodes table kept in step before ERPNext's barcode check:
  CODE-39 only for valid values, rows removed when the barcode is cleared, old duplicates don't block saves.
- `docs/workspace-shortcuts.md` — workspace shortcuts without a count filter aren't counted (Frappe counted
  them, and single DocTypes like GST Settings have no table → TableMissingError popup).
- `docs/item-stock-ledger.md` — Item Stock Ledger page (Admin, Production Manager): one item's every movement from the
  first, with jobber / SCO / PO / Sales Order, and what each jobber still has per Subcontracting Order.
- `docs/user-list-access.md` — only Admin / HR Manager / System Manager see every user; others see their own
  record in the User list, can't open other users, and still pick any user in Link fields.
- `docs/employee-salary-fields.md` — salary and bank fields of an Employee only for HR Manager and Admin: field level 1, and the
  gaps of Frappe's field level closed for them.
- `docs/kits.md` — Order Flow › Kits: Make Kit / Break Kit as one submitted Repack Stock Entry (parts by hand, free
  stock only), the Break Kit value split, Production Manager only (Admin Settings + access sheet row).
- `docs/stock-hold.md` — stock held for Sales Orders (Pick Lists, jobber, earmarks)
  can't be delivered, moved, reconciled or cancelled away by anything else.
- `docs/tds-report.md` — TDS Register: every TDS deducted (bill Deduct rows, Pay-prompt TDS, Journal Entries) and
  deposited, read from the TDS ledgers' GL; section per ledger, PAN / No PAN, by ledger / month (due 7th) / supplier.
- `docs/gstr3b-purchase.md` — GSTR-3B Purchase Detail page (and View / Export Excel on the GSTR 3B Report form): the
  whole GSTR-3B form (India Compliance's get_data in memory), purchases by supplier category × GST rate, debit notes,
  every invoice / item, Check Before Filing, Not in GSTR-3B; each row ties out to the form.
- `docs/embroidery-pending-report.md` — Daily Embroidery Pending email (preview before send) and the Embroidery
  Tracker page (same counts, clickable cards, action → Order Flow link): with us vs at jobber, Late > 7 days.
- `docs/report-emails.md` — when the embroidery / jobber emails go (daily 8 PM, weekly Saturday 8 AM, `hooks.py`) and the two
  weekly emails: the 7 days up to Friday, received quantities from the work order's change history.
- `docs/jobber-report.md` — Daily Jobber Report email (preview before send) and the Jobber Tracker page: open /
  completed SCO POs per stitching jobber, raw material sent less / extra; only the SCO PO number is ever shown.
- `docs/grn-po-required.md` — a GRN (Purchase Receipt) can't be saved with a stock item that has no Purchase Order;
  returns, charge / service lines and job-work GRNs pass; why not ERPNext's po_required setting.
- `docs/reports.md` — Script Reports: a blank Select option is labelled `<Filter>: All` and must mean All in the
  Python; Finance Billing and Collections (Doc Type All, GST / due / place-of-supply columns, POS payment modes
  without the row-multiplying join); Expense Claim Summary statuses and filters.
- `docs/debtors-creditors-outstanding.md` — Debtors and Creditors Outstanding report: each party's pending balance on the To date,
  Dr or Cr column (the client's old Sundry Creditors list), from the ledger; accounts roles only (checked in code too).
- `docs/closing-stock-summary.md` — Closing Stock Summary report: closing qty and cost value, warehouse › group › item (the old
  MAXX layout), From / To dates, PDF / Excel; figures from Stock Balance (never `tabBin.stock_value`), accounts roles only (checked in code too).
- `docs/red-flags.md` — Red Flags page (Admin): what management should look at, by module; one `FLAGS` entry per flag in
  `red_flags.py`, read-only, used by nothing else.

- `www/project-guide.html` (`/project-guide`, signed-in staff) — the one-page project
  guide for newcomers: overview, business flow, roles & where access is controlled, BRD,
  FRD, task tracker (delivered / MOM / Phase 2 / decisions — the `TASKS`, `BRD`, `FRD`
  arrays in its script), developer guide, deploy, glossary. When a task is finished or a
  new one agreed, update its row there. Its PDF
  (`public/docs/project-guide.pdf`) is rebuilt by `scripts/make_worksheet_pdfs.sh`.

## Rule: keep the docs current

**Whenever you change how any of these flows actually behaves** — a
coverage formula, a status calculation, a button's condition, a dialog's
fields, a new edge case fixed — **update the matching file in `docs/` in the
same piece of work**, not as a follow-up — and, when a flow, a role or a business rule
changes, the matching tab of `www/project-guide.html` too (then rebuild its PDF and bump
its `?v=`). These docs exist specifically so
the next person (human or Claude) doesn't have to re-derive the reasoning
from scratch or repeat a mistake that was already fixed once. Add a new file
under `docs/` rather than a long inline comment if a change introduces a
genuinely new concept (e.g. a new coverage source, a new dashboard tab).

Do not let `docs/` drift into a changelog — it describes how the system
works *now*, not a history of how it got here. When a doc's reasoning is
superseded, rewrite that section; don't append a correction on top of it.
