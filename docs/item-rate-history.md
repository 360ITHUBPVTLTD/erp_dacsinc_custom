# Previously Supplied Rate (`item_rate_history.py`, `public/js/item_rate_history.js`)

Under the items table of **Sales Order, Sales Invoice, Delivery Note** (customer) and **Purchase Order**
(supplier) an HTML field `custom_prev_rate_html` shows, for every item on the form, the **last 3 rates
for that party**: rate / UOM, date and invoice / PO number. The item code opens the Item (new tab); the **View all** button opens a dialog
with the full date-wise history: date, invoice (link), qty + UOM, price list rate, discount, rate, amount
(newest first, up to 500 lines).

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
- Hidden on returns. Shown only to users who can read Sales Invoice (customer side) / Purchase Order
  (supplier side); others get an empty field.
- On the PO it sits below the role-gated Price Check table (`purchase_order.get_po_price_check`), which compares
  suppliers from submitted Purchase Orders; this one is the chosen supplier's own PO history for each item.

Field placement (`custom/*.json`, `insert_after`): SO after `custom_remarks`, SI after
`custom_available_quantity_html`, DN after `items`, PO after `custom_remarks`.
