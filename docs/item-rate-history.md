# Previously Supplied Rate (`item_rate_history.py`, `public/js/item_rate_history.js`)

Under the items table of **Sales Order, Sales Invoice, Delivery Note** (customer) and **Purchase Order**
(supplier) an HTML field `custom_prev_rate_html` shows one row per item on the form:

| Column | Shows |
| --- | --- |
| Item | code (opens the Item in a new tab) and name |
| **This order / This invoice / This delivery / This PO** (amber) | the open document's own rate / UOM, and qty + amount summed over its lines for that item; a range (`₹110 – ₹120`) when the item sits on lines with different rates |
| **vs Last** | this document's rate minus the **last** rate: `▲ +₹10.00` / `+4%` or `▼ −₹20.00` / `−8%` |
| Last, 2nd last, 3rd last | rate / UOM, date and invoice / PO number |
| View all | the full history dialog (below) |

**Colours follow the side.** Customer side (selling): below last = red (selling cheaper), above = green.
Supplier side (buying): above last = red (paying more), below = green. Instead of a difference the cell says
**New** (never billed / ordered before), **= same**, **no rate yet** (rate 0), **UOM differs (Nos vs Box)** (no
comparison across UOMs), **currency differs**, **several rates on this document**, or **last invoice / PO had
several rates** (the last document carried the item on lines at different rates, as an SCO does with
Stitching Charges per finished good; "= same" when this document's rate is one of them). A line above the
table counts the items above / below / same as last / new.

The comparison follows the form as it is edited: a change to a line's rate, price list rate, discount, qty or
UOM redraws it from the history already loaded (no server call). Adding a new item or changing the party
reloads the history.

## View all — the history dialog

- **Cards** on top: this document's rate, the **Last** rate, **Lowest**, **Highest** and the qty-weighted
  **Average** (with date + invoice), each with "This PO higher / lower by ₹X (Y%)" in the same colours. When
  every line has the same rate, one card "Same rate on all N lines, from <first date>" replaces lowest /
  highest / average; with a single line only the Last card is shown. Lowest / highest / average use only the
  lines in this document's UOM (a note says so when other-UOM lines were left out).
- The line table (newest first, up to 500 lines): date, invoice / PO (link), qty + UOM, price list rate,
  discount (only when some line had one), rate, **Difference** (this document's rate minus that line's rate,
  coloured as above), amount. The Difference column is left out when this document has several rates (or none)
  for the item.
- **Rate changes** are counted between documents, never between two lines of one document: a line whose
  rate / UOM is not on the previous (older) invoice / PO at all gets an orange left edge and "▲ / ▼ changed
  from ₹X" under its rate (⇄ and every older rate when that document had several). "Only lines where the rate
  changed" hides the rest (the oldest line stays, it starts the first rate) and shows how many changes there
  were. When the last document had several rates the **Last** card shows their range instead of a difference.

## In the Sales Order approval dialogs

The same comparison, short, where an order is approved (`workflow.js` `dacs_rate_compare` →
`order_compare`; data from `item_rate_history.get_order_rate_comparison`: the order's lines + the last 3
billed rates of each item, one call):

- **Merchandiser Approve** — Verify Customer Details, both on the Sales Order form (`workflow.js`) and on
  Order Flow › SO Approvals (`order_flow.js` `show_verification_dialog`) — and **Final Approve**
  (`dacs_final_approve_dialog`) show one line under the customer notice / above the lines:
  "**Rate vs last bill:** 2 ▼ below last · 1 ▲ above last · 3 same as last · 1 new" with a **Compare rates**
  button. The line turns light red when any item is below its last bill (selling cheaper).
- **Compare rates** opens the table above (This order, vs Last, Last, 2nd, 3rd, View all, search) with the
  items that differ first: below last, above last, can't compare, same, new.
- **Final Approve** has a **Last bill** column next to Rate (its Discount column is gone; a line's discount
  shows as "less N% discount" under its Price List Rate): the last billed rate and its date, this line against
  it (`▲ +₹135.00 (+34.6%)`, coloured as above; **New** when never billed, its tooltip says so), and **All
  dates** — the history dialog above. Typing a Price List Rate redraws the line and the summary from the rates
  already loaded (Rate = Price List Rate × (1 − discount %); a line left alone keeps its saved Rate, a margin line's
  Rate isn't worked out), and the history dialog's Difference follows it.
- The dialogs open at once; the line and the column fill in when the rates arrive. Nothing is shown (no line,
  no column) for a user who may not see the customer rates (Rules, below), an order without lines, or an error — approving never
  waits on it. Bulk Final Approve (`dacs_confirm_bom_split`) doesn't show it.

`item_rate_history.js` is an `app_include_js` (hooks.py, its own `?v=` — raise it with every change), not a
`doctype_js`, so Order Flow and every form share one copy and its form handlers are registered once. (Loading it
with `frappe.require("…js?v=…")` fails: Frappe takes the file type from the text after `?`.)

## Rules

- **Source**: customer side = submitted, non-return **Sales Invoices** (the price billed); supplier side = submitted
  **Purchase Orders** (the price agreed — far more POs than Purchase Invoices, so the history is not empty), including
  subcontracted POs (SCO/…). Drafts never count. The open document itself is excluded. Wording follows the side:
  "billed to / Invoice / Never billed" vs "ordered from / Purchase Order / Never ordered".
- The last-3 view counts one entry per **invoice + rate + UOM** (an item on several lines of one bill is one
  billing, qty summed); the dialog lists every line.
- A **search box** above the table filters the rows by item code / name (every typed word must match, parts of
  words allowed: "ol gr xl"); kept while the table refreshes. The table scrolls (about 320px) under a sticky
  light-blue header.
- Uses the items **on the form** (unsaved rows too); refreshes on load, party change, item change, row removal.
- Hidden on returns.
- **Who sees it** (`_allowed`, checked by every endpoint; others get `{allowed: false}`, an empty field and nothing in
  the approval dialogs) — **Admin Settings › Sales Order › Previously Supplied Rate — Who Can See**:
  *Customer Rates — Allowed Roles* (SO, SI, DN, approval dialogs) and *Supplier Rates — Allowed Roles* (PO).
  - **Filled list:** only those roles, plus Admin / Super Admin / System Manager. Reading Sales Invoices alone is then
    not enough.
  - **Empty list:** whoever can read Sales Invoice (customer side) / Purchase Order (supplier side). Merchandiser Users
    and the Operations Manager can't read Sales Invoices ("No invoice money", `docs/merchandiser-purchase.md`), so they
    see customer rates only when their role is picked.
  - A listed role without that read gets rates only for a customer / supplier it may read or pick, and the history
    shows invoice numbers without a link. It gives no access to the invoices themselves.
- On the PO it sits below the role-gated Price Check table (`purchase_order.get_po_price_check`), which compares
  suppliers from submitted Purchase Orders; this one is the chosen supplier's own PO history for each item.

Field placement (`custom/*.json`, `insert_after`): SO after `custom_remarks`, SI after
`custom_available_quantity_html`, DN after `items`, PO after `custom_remarks`.
