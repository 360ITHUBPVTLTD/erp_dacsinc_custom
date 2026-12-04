# POS store scope (`pos_scope.py`)

Record-level scoping for the two POS roles, on top of their access-sheet rights
(the sheet decides *what* they may do; this decides *which records*). It works only
once the access sheet is switched on (`access_sync.is_active()`). Filling POS Store
works either way.

- **Store** = a POS Profile. A user's stores = the POS Profiles that list them under
  *Applicable for Users* (POS Profile User).
- **Scoped users**: holders of POS Admin and/or POS Store Manager, **per document
  type** (`get_scope(user, doctype)`): limited on a type unless another of their roles
  reads that type by itself. E.g. a POS Admin who also has DAC CRM sees every Customer
  (DAC CRM reads Customer), but only POS stores' Stock Entries (DAC CRM doesn't read
  those). Admins (Administrator, System Manager, Admin, Super Admin) are never scoped.

| | POS Admin | POS Store Manager |
|---|---|---|
| POS Invoice / Opening / Closing Entry | all stores | their stores (`pos_profile`) |
| POS Profile | all | their stores |
| Customer | POS customers (POS Store set) + ones they created | their stores' customers + ones they created |
| Stock Entry | touching any store's warehouse, or made by POS staff | touching their stores' warehouses, or their own |
| Material Request | **all** (not limited) | touching their stores' warehouses, or their own |
| Item | all | their stores' brands (none listed = all) |
| Sales Invoice | POS Sales Invoices only | their own (sheet: O) |

Wiring:

- `permission_query_conditions` filter the lists and `has_permission` guards opening a
  record by URL, for Customer, POS Invoice, POS Opening Entry, POS Closing Entry and
  POS Profile (hooks.py).
- The hooks return nothing for unscoped users, and Frappe's has_permission hooks
  can only deny, so they never grant anything.

**Sales Invoice.** POS Sales Invoices are:
- the POS Closing's consolidated invoices (`is_pos`, with the store in `pos_profile`).
  These are often submitted by an admin, so the owner alone can't identify them.
- any invoice created by POS staff.

POS Admin (sheet VES, no O) sees and opens only those, never the company's other
invoices (`sales_invoice_query` / `has_sales_invoice_permission`, listed after the
merchandiser SO-link hooks). POS Store Manager (sheet VESO) sees only their own. The
scope would also keep them to their stores' POS invoices if O were ever removed.

The Order Flow › Tracker › Material Requests query applies the same Material Request
condition (`order_flow_api`, from `material_request_query`). The POS roles have no
Order Flow tabs anyway; see `docs/access-worksheets.md`.

**Reports.** Query and Script reports read the whole company with their own SQL, so
they bypass these rules. The POS roles are therefore not given the ones on Material
Request, Sales Invoice or Customer, or "Requested Items To Be Transferred"
(`access_sync.POS_BLOCKED_REPORT_DOCTYPES` / `POS_BLOCKED_REPORTS`). Stock reports,
Stock Balance and POS Register stay.

A store's warehouse is its POS Profile's warehouse. "Touching" means the header or
any row: Stock Entry from/to and s/t warehouse; Material Request set/from warehouse
and the rows' warehouses.

## Material Receipt / Material Issue are Admin / Production Manager only

**Material Receipt** (stock in from nowhere) and **Material Issue** (stock out to nowhere) are "adjustment"
Stock Entry types that bypass sourcing, so making either by hand is restricted to **Admin** (Administrator /
System Manager / Super Admin / Admin) and **Production Manager**. Two layers, kept in step:

- **Hidden from the type list** for every other user — `stock_entry_types.PRIVILEGED_TYPES` + `allowed_types`
  (the Stock Entry Type dropdown, `public/js/stock_entry_type_filter.js`); the other 9 operational types stay
  visible, so no normal flow is disturbed.
- **Refused server-side** with a clear alert if one is still attempted — `pos_notify.guard_restricted_stock_entry_type`
  (Stock Entry before_validate; user, 04-12-2026, after a POS Admin had made 10 Material Receipts, inflating
  store stock with no outflow / purchase).

A backend-made entry is always allowed: the app's own flows stamp `custom_system_generated` (see the System
vs Manual section above) and the Subcontracting-extra-FG receipt inserts with `ignore_permissions` — both
exempt, so e.g. the Full Piece receipt still works for whoever runs it. Existing entries are left as they are.

## The Stock Entry Type list is trimmed per role (`stock_entry_types.ROLE_TYPES`)

Beyond the two adjustment types, the Stock Entry Type dropdown shows each role only the types it needs, so
users don't pick a type they'd never use (`allowed_types`, display only). A user is held to a role's list
only when **every** stock-entry role they hold is listed here (a broader stock role — Stock Manager / Stock
User / Executive — shows all operational types); a **Production Manager**, though limited to the
manufacturing set, still keeps Material Receipt / Issue (those are added back for a role entitled to them).

| Role(s) | Types offered |
|---|---|
| POS Admin, POS Store Manager, Store Manager, Warehouse Incharge, Warhouse Executive (sic), Inward Team | **Material Transfer** |
| Merchandiser User, Operations Manager, Junior Merchandiser | Send to Subcontractor, Material Transfer, Repack |
| Production Manager, Manufacturing Manager, Manufacturing User, Production Team, Production Assistant | Manufacture, Material Consumption for Manufacture, Material Transfer for Manufacture, Repack, Make Kit, Break Kit, Disassemble, Material Transfer (**+ Material Receipt / Issue for Production Manager**) |
| Admin / System Manager / Super Admin, and Stock Manager / Stock User / any other stock role | all operational types (Material Receipt / Issue only for Admin set) |

Display only — no permission is changed, and a document already saved with another type opens as before.

## Stock Entry: who made it — System vs Manual (`stock_entry_source.py`)

Every Stock Entry carries two read-only fields: **System Generated** (`custom_system_generated`, a filter)
and **Creation Source** (`custom_creation_source`, which command made it). The app's own backend flows
stamp them (`stock_entry_source.stamp()` before insert) — **Subcontracting extra FG**, **Embroidery Full
Piece receipt**, **Embroidery transfer (sent / received)**, **Kit (Make / Break)**, **Add Stock
(warehouse / item list)**; a Stock Entry a user makes on the form stays **Manual** (unchecked, blank). A
patch (`stock_entry_source`, in `patches.txt` + after_migrate `setup_fields`) backfills existing entries
from each flow's own signals (the extra-FG flag, the Embroidery Work Order links, the Make/Break Kit type);
anything it can't attribute is left Manual. A **system-stamped** Material Receipt is exempt from the
Admin/Production-Manager restriction below (it was made by a flow, not a user), so e.g. the Full Piece
receipt still works for the user who runs it.

## POS cashier: no "Add Stock Entry" button

The **+ Add Stock Entry** button in the Stock Entry list is hidden for a **POS cashier** (holds POS User
but not POS Store Manager / POS Admin, admins excluded) — they never create stock entries
(`public/js/stock_entry_list.js`, alongside the Merchandiser-User / Operations-Manager rule). **POS Store
Manager / POS Admin keep the button** — they make store transfers from this form.

## Stores' stock requests and transfers

- **Warehouses** (`public/js/pos_stock.js`, `get_my_pos_defaults`; enforced on save by
  `pos_scope.enforce_mr_warehouses` / `enforce_se_warehouses`, before_validate):
  - **POS Store Manager** (not POS Admin, not an admin), Material Request: source
    `set_from_warehouse` = Admin Settings › POS Stock Requests › Source Warehouse (VV Puram
    - IND); target `set_warehouse` = their store's warehouse. This holds on the header
    and on every row, always as a Material Transfer, and is locked. A store manager
    listed on several POS Profiles picks among their own stores' warehouses.
  - **POS Store Manager**, their own Stock Entry transfer: source = their store, locked
    (header and rows). The **target** is theirs to choose, only among the other POS
    stores' warehouses and VV Puram. Their own store, or any other warehouse, is
    refused. A new transfer starts with the target empty.
  - These are set every time, not only when empty: ERPNext pre-fills new documents with
    Stock Settings › Default Warehouse (VV Puram), which used to leave a store's request
    pointing at VV Puram.
  - Not rewritten: transfers made by someone else, i.e. HO's transfer for a POS request
    or another store's transfer to them, which the receiving store saves or submits as
    they are.
  - **POS Admin**: the store and VV Puram are filled in on a new document only; nothing
    is locked.
- **Transfers into a store are accepted by that store** (`pos_request.guard_transfer_submit`,
  Stock Entry before_submit). This covers any Material Transfer whose target is a POS store
  warehouse: store to store, HO's transfer for a POS request, or HO sending stock without
  one.
  - It stays a draft (**In Transit**) until a POS Store Manager of the receiving store, who
    didn't make it, checks what arrived (lowering a qty if less came) and submits it.
  - **POS Admin and Warehouse Incharge** may accept any transfer, their own included
    (`pos_request.ACCEPT_ANY_ROLES` / `accepts_any`). The rule is keyed on those roles, so
    Administrator, who holds every role, counts too.
  - The sender, other HO roles, and admins without one of those roles are refused, on the server.
  - **One store per transfer**: a transfer to two stores is refused, so each store accepts
    its own.
  - Saving one emails the receiving store's POS Store Managers, not the sender
    (`mail_store_on_transfer` → `_mail_incoming`). A transfer for a POS request instead
    emails that request's creator.
  - The board's **Store Transfers** tile lists drafts waiting for a store, those not made
    for a request: incoming (with **Check & accept**) and sent for a store, all of them
    for POS Admin / HO. Each shows age, with the same "Waiting N days" flag.
  - **+ New Transfer** (a new Material Transfer Stock Entry) shows for a store user and for
    POS Admin / Warehouse Incharge, who send stock to a store without a request; the store
    still accepts it. **+ New Request** is a store user's only: a request made by HO gets no
    POS Request Status, so it would never show on the board.
  - The board's **Returns to HO** tile lists a store's draft transfers back into the supply
    warehouse (VV Puram - IND, `pos_notify.needs_warehouse_approval`) — Store Transfers
    leaves them out, since they go to no store (`_store_returns`). POS Admin / HO see all
    (store picker = the sending store); a store sees what it sent, without Approve.
    **Approve** (Warehouse Incharge / Executive / POS Admin) submits it (`approve_return`;
    `guard_pos_approval` records Approved By). The form's own Approve still works.
  - The Stock Entry form says whose turn it is ("Sent to <store>…", "In transit to
    <store>…", or "Transfer from <store> to your store — check, then Submit"), and hides
    Submit from everyone who can't accept it (`get_transfer_state`).
  - `pos_scope.guard_pos_transfer_submit` (a store manager submits only into their own
    store) still runs too.
- On Material Request, POS Admin / POS Store Manager don't get **"Get Item From SO"**
  (the MR planner button) or ERPNext's **Create** menu (Pick List, Material Transfer,
  Purchase Order, …). Stores request stock for the store; the warehouse does the
  rest. Admins still see both (`public/js/material_request.js`).
- **Material Request › "Stock at the selected warehouses"** (HTML field
  `custom_stock_panel`, exported in `custom/material_request.json`): per item row, the
  actual stock at its target and source warehouse, and "Available" or "Short by N"
  against the requested qty (`get_stock_for_rows`, from Bin).

## Store requests: HO approval, transfer, store receipt (`pos_request.py`)

A Material Request raised by a **POS Store Manager** (Created by POS User ticked, the
creator a POS Store Manager, admins excluded) gets a **POS Request Status**
(`custom_pos_request_status`) and follows the steps below. Every other Material Request
has no status and is unaffected, including a POS Admin's own requests.

| Status | Who acts | What happens | Mail |
|---|---|---|---|
| Draft | Store | **Send for HO Approval**: its creator, a manager of that store, or POS Admin; the store can't submit | to *POS Material Request — Send To (HO)*: items, free at VV Puram, at store |
| Pending HO Approval | HO | **Review & approve**: may change qty (0 drops the item; recorded as a comment), or **Reject** with a reason. The store can't edit it meanwhile. | — |
| Rejected | Store | Edits it and sends again | to the store (the creator), with the reason |
| Approved | HO | Approving **submits** the request (Approved By / On). **Send to store** makes a **draft** Stock Entry VV Puram → the store. ERPNext's own Create › Material Transfer counts the same. | approve: to the store |
| In Transit | Store (or POS Admin) | A draft transfer exists. The store's POS user opens it (**Check & receive**), lowers a qty if less arrived, and **submits** it. | HO's transfer (after_insert): to the store |
| Partly Received / Received | HO / — | Partly Received = some submitted, more still to send (HO sends again). | — |

- **HO** = Admin Settings › POS › **Approver Roles** (default POS Admin, Production
  Manager, Warehouse Incharge; set by patch `setup_pos_requests` only when empty).
  - The same patch marks POS Store Manager requests still in draft as Draft. Requests
    submitted before this flow keep no status and stay out of the board.
  - Admins always count as HO.
  - Every action is checked on the server (`send_for_approval`, `approve`, `reject`,
    `dispatch`). before_submit refuses a POS request that isn't Pending, or a submitter
    who isn't HO (`guard_submit`).
  - HO may hold only View on Material Request: approve / reject run with
    ignore_permissions after the role check.
- **The store accepts the transfer**, under the same rule as every transfer into a store
  (see *Transfers into a store are accepted by that store* above):
  - a POS Store Manager of that store who didn't make it, or POS Admin / Warehouse Incharge;
  - other HO roles and admins without one of those roles are refused, so ERPNext's Submit
    can't get around it either;
  - the rows can't take the request past its qty.
- **Items with a BOM can be requested.** The Material Request rule "has a BOM … not requested via
  Material Request" (`custom_script.validate_material_request_no_bom_items`) is skipped for a
  POS request (Created by POS User) that is against no Sales Order. It moves finished stock
  from VV Puram to a store, so nothing is bought or produced. Every other Material Request
  keeps the rule, including a POS one with a Sales Order link.
- **POS Admin and Warehouse Incharge have every Material Request action** (sheet VNESCD:
  New, Edit, Submit, Stop / Close, Cancel, Amend, Delete) on **every** Material Request, not
  only store requests (user, 19-11-2026; patch `pos_admin_wh_incharge_mr_full`, add-only).
  Still unchanged for POS Admin: a Material Request they make is a Material Transfer, ticked
  Created by POS User, and the form shows no Create menu / Get Item From SO (POS staff rules
  below). Purchase shortfall still needs Create on Purchase Order, which neither role has.
  A user whose Material Request access is View only, through an approver role, sees
  only POS store requests (`pos_request.material_request_query` /
  `has_material_request_permission`).
- **Send to store** sends only **free** VV Puram stock: on hand, less what stock_hold.py
  gives to Sales Orders, less what HO's draft transfers for POS requests already take from
  it (`_in_draft_transfers`). The same stock can't be sent to two stores. stock_hold
  checks it again when the store submits.
- **Waiting too long**: the board shows when each In Transit request was sent to the store.
  One waiting over `LATE_DAYS` (2) gets an orange edge and a "Waiting N days" badge, and
  the In Transit tile counts them. This is display only; nothing is blocked. The dialog
  proposes min(left to send, free); left to send = requested − submitted − already in
  drafts. The server refuses more.
- **Purchase shortfall** (HO with Purchase Order create, e.g. Production Manager): opens
  a new Purchase Order **into VV Puram** for left-to-send − free. Its items are fetched
  as if picked, and *Purchase Order › POS Request* (`custom_pos_material_request`) links
  it back. Once it is received, HO sends as usual.
- **Status after approval** is computed from the Stock Entries made against the request
  (`update_from_stock_entry`):
  - It runs on draft save, delete, submit and cancel. Submitted rows count as received,
    draft rows as on the way.
  - Deleting a draft or cancelling a transfer moves the status back.
  - A cancelled request is Cancelled.
  - The status field can't be changed from the form (`guard_edit`).
- **Stock Requests board**: the Custom HTML Block *POS Requests Board* on the **POS**,
  **POS Admin** and **POS HO** (Production Manager, Warehouse Incharge) workspaces.
  - The block only calls `erp_pos_requests.mount()`. The code is
    `public/js/pos_requests_board.js`, loaded on every desk page through hooks
    `app_include_js` (bump its `?v=` when it changes; `frappe.require` can't take a
    `?v=`). `setup` (after_migrate) creates the block or puts it back.
  - Tiles with counts: Pending Approval · Draft & Rejected · To Send · In Transit · Store
    Transfers · Received.
  - **Received** shows the last 30 days (`RECEIVED_DAYS`): received requests **and**
    accepted store transfers ("Store transfer · accepted by <name>"), newest first. The
    sender sees them too.
  - Under them, the requests of the chosen tile, each with its next action. A row shows
    its open transfer.
  - It reads through the user's own permissions (`get_board`): a store sees its store,
    and POS Admin / HO see every store with a store picker.
  - It refreshes when a Material Request / Stock Entry changes.
  - The Material Request form shows the same status line and buttons.
  - The Stock Entry form says whose turn it is ("In transit to <store>…") and hides
    Submit from everyone but that store (`get_transfer_state`).
- Test: `.scratch/order-flow-strict-rules/pos_request_test.py` (rolled back, data checksum).

## Items by the stores' brands

POS Profile › Brands (`custom_brands`) also decides which Items a POS Store Manager sees
anywhere: the Item list and every item picker, since ERPNext's `item_query` includes
permission query conditions (`item_query` / `has_item_permission`).

- **Store Manager:** their stores' brands. A store of theirs with no brands sells
  everything, so there's no limit. This matches the Point of Sale screen
  (`pos_brand_filter.py`).
- **POS Admin:** every item, with no brand limit (the user's decision, 31-10-2026: items whose brand no
  store listed were hidden from them, e.g. after the final item list brought new brands). Their stock
  reports are still cut to the stores' warehouses; the Point of Sale screen still shows the
  chosen store's brands.
- The per-document-type rule applies: a POS user whose other role reads Items
  (e.g. DAC CRM) sees all Items.
- **Barcode scan in forms** (`erpnext.stock.utils.scan_barcode`, overridden by
  `pos_scope.scan_barcode`): a barcode, serial or batch of an item outside their brands
  finds nothing, the same as typing it in the item field.
- **Reports** (`pos_report_scope.py`). Query / script reports read the whole company
  with their own SQL. So every report a POS login runs (on screen, exported, or as a
  prepared report in the background) is cut. The hooks before_request and before_job
  wrap `frappe.desk.query_report.generate_report_result`, which both paths call.
  - Before it runs, the Warehouse filter is set to their store when they have one
    store, or replaced when it names a warehouse outside theirs. Reports that add stock
    up across warehouses (Stock Ageing) or show warehouses as columns then count only
    that store. If a report rejects that filter, it is retried as a list, then with the
    user's own filters.
  - After it runs, any row whose Item column (Link → Item) is another brand, or whose
    Warehouse column (Link → Warehouse) is outside their warehouses, is removed. Charts
    and summary cards go when rows were removed.
  - Warehouses: Store Manager, their stores' warehouses. POS Admin, every store's
    warehouse plus the supply warehouse (Admin Settings › POS Stock Requests).
  - **Which reports run at all** (`check_pos_report`, before running): for a POS login
    (`pos_scope.is_pos_staff`), stock and selling reports and POS Register only.
    - Finance, GST, HR, projects, manufacturing and CRM reports are refused ("not
      available for POS logins"), and so are stock valuation / accounting checks (COGS
      By Item Group, Stock and Account Value Comparison, …).
  - **POS Profile column:** for a POS Store Manager, the POS Profile filter is set to
    their store and other stores' rows are removed. POS Register shows only their store;
    POS Admin sees all stores. But POS Register is built on POS Invoice, which store
    managers hold only for their own records (O on the access sheet), and Frappe refuses
    to run a report on own-record rights, so today only POS Admin can run it.
  - Reports without Item / Warehouse columns are untouched; non-POS users never.
  - Checked as JP Nagar's store manager: Stock Balance, Stock Ledger, Stock Projected
    Qty, Stock Ageing, Warehouse-wise Item Balance Age and Value and Item Shortage
    show only JP Nagar brands and the JP Nagar store. Stock Ageing qty equals the store's
    stock on 400 / 400 items checked.

## Customer › POS Store (`custom_pos_store`)

Exported in `custom/customer.json`. It is filled automatically:

- **New customer** created by a scoped POS user → that user's first store
  (Customer `before_insert`).
- **First POS Invoice** of a customer with no store → that invoice's store
  (POS Invoice `on_update`).
- **Back-fill** (`backfill()`, once, patch `setup_pos_store_scope`):
  - each store's default (walk-in) customer;
  - customers on existing POS Invoices;
  - customers created by scoped POS users.

  Admin-created customers are excluded: Administrator and Admin users are listed on
  some stores but are not POS staff. Without that rule, a first back-fill once gave
  2,538 imported customers to one store.

A customer's store can be changed by hand on the Customer form, but only by the roles
in Admin Settings › Customer (Admin to begin with), System Manager and Administrator.

- The same applies to Industry and Merchandiser User (`custom_customer.
  guard_protected_customer_fields`), and to the list's bulk Assign Merchandiser.
- For everyone else the three fields are read-only on an existing customer, and the
  server refuses a change.
- The automatic fills above write directly to the database and aren't affected.

## Point of Sale screen (`public/js/pos_page_extend.js`, `pos_walkin.py`)

**MRP (incl. tax)** on each item: the store MRP = the POS Price (the tax-exclusive `price_list_rate`)
plus the item's GST. The GST % is read from the item's Tax Rate template name (`custom_tax_rate`, e.g.
"GST 18% - IND" → 18). `pos_brand_filter.get_items` adds `mrp_incl_tax` to each item; `pos_page_extend.js`
wraps `ItemSelector.get_item_html` / `render_item_list_column_header` to show it in **both** POS views —
a **column** between Price and UOM in the **list** view (POS Profile › Hide Images on), and a small
**"MRP …" line under the rate** in the **card** view (Hide Images off). Core is not touched. Example:
POS Price 211.02 at 18% → MRP 249.00 (matches the "@249" in the item name).

**Item search** (`pos_brand_filter.get_conditions` / `_ranked_codes`, `Sel.filter_items`):
- **Every typed word must match**, in any order and anywhere: item code, name, description,
  brand, item group, any barcode, and any field added in POS Settings › **POS Search Fields**
  (add fields there; no code change). So "svp soc", "soc svp" and "svp xxl" all find
  SVP BLUE SOCKS. ERPNext searched the whole text as one phrase in code and name only.
- **It searches all the store's items** (its brands / item groups), not just the first 500 the
  screen loads. Matches among the loaded items show at once; the server then adds the rest.
- **Best first**:
  1. code or name equal to the text
  2. code starting with it
  3. name starting with it
  4. a word of the name starting with it
  5. anywhere in code / name
  6. brand / group / description / barcode only

  Alphabetical within each.
- **Up to 60 server results** (`SEARCH_LIMIT`; each costs a price and stock lookup, about
  0.1–0.6 s). Typing more narrows it.
- **An exact barcode** (a scan) shows just that item, so auto-add still works. Serial and
  batch numbers still go through ERPNext's own exact lookup.

**Opening dialog: Back.** The first-opening dialog can't be dismissed (a shift is needed to
sell), so it has a **Back** button. It also closes itself when you leave the POS page.

Added through `page_js` on `point-of-sale`. ERPNext's files are untouched. The script
patches the Point of Sale classes once `point-of-sale.bundle.js` has loaded, before the
screen is built.

- **Walk-in customer** card under the customer, above the Item Cart:
  - Name and Mobile No, stored on the POS Invoice as `custom_walkin_name` /
    `custom_walkin_mobile` (exported in `custom/pos_invoice.json`). The mobile is kept
    as digits.
  - Stores bill on their fixed customer, and these say who bought, so a bill can be
    found for a return without creating a customer.
  - Read-only once the bill is submitted.
- **Order summary:** full item names, wrapping instead of being cut with "…".
- **Search:** Recent Orders (`get_past_order_list` override) matches invoice ID,
  customer, walk-in name and walk-in mobile, and shows "name · mobile" for walk-in bills.
  The POS Invoice list has both fields as standard filters, in the search fields and in
  global search. The mobile is also a list column.
- **Barcode search:** the item search also matches Item › Barcodes.
  - `pos_brand_filter.get_items` attaches each loaded item's barcodes as `barcodes`.
    It's used only for searching; the core `barcode` value, which goes onto the cart
    row, is left alone.
  - When nothing matches the typed text, the server also returns items whose barcode
    contains it. Core matches only an exact barcode.
  - On screen, an exact barcode (e.g. a scan) shows just that item, so auto-add still
    works; a partial barcode also finds the item.
- **Walk-in card** uses the same card style as the customer and cart cards (shadow,
  radius, spacing).
- **Loading indicator:** "Loading items…" with a spinner while the item list loads or
  searches (around `ItemSelector.get_items`). "No items found" when empty.
- **Layout** (CSS in `dacs_style()`). The aim is **at least 5 cart items** on every
  screen, with checkout totals and Complete Order reachable.
  - The screen fits the window: `--dacs-pos-h`, set on load and on resize. Inside the
    cart column, the item list takes the space left after the customer, walk-in and
    totals cards, and scrolls.
  - Laptops (height ≤ 820px): compact rows, no item descriptions, totals in two
    columns, a smaller number pad.
  - Tablets and phones (width ≤ 991px): one column; the page scrolls. The cart keeps
    room for 5+ rows. The doubled `.point-of-sale-app.point-of-sale-app` selector
    overrides ERPNext's `grid-column: span … !important`.
  - Item edit mode (a cart item clicked): ERPNext swaps the totals for its number pad
    through inline `display` styles. Our layout rules match only those states
    (`:not([style*="none"])` for the totals, `[style*="flex"]` for the pad) so they
    never override the swap. On laptops the pad is compact, and Grand Total and
    Checkout share one row under it. Item Details scrolls inside its card.
  - Payment modes are a wrapping grid at every size, never a sideways-scrolling row.
    - Every mode is visible, and its amount stays inside its card.
    - The selected mode takes a full row for its amount box and cash shortcuts.
    - On phones it becomes one mode per row.
  - The checkout number pad is a fixed keypad at the right (up to 340px wide, 44px
    keys, 36px on laptops).
  - Tablets (≤ 991px): item cards are smaller, 3–4 per row. Phones: "All Items" on
    its own row, search and item group below it; the page title is never cut.
- **Checkout totals:** ERPNext showed the amount still owed under "Change Amount"
  (paid ₹1 of ₹199 read "Change Amount ₹198"). The third box now reads:
  - **Balance to Pay** (orange) while underpaid;
  - **Change to Return** (green) when paid more;
  - **Change Amount ₹0** when exact.

  This is `Payment.update_totals_section`, patched in `pos_page_extend.js`.
  - The order summary's cards never shrink, so they don't overlap Edit / Delete Order.
    The summary scrolls as a whole.
  - "Additional Information" at checkout shows only when the POS Profile adds fields
    to it.
  - Tested headless at 1300×650, 1300×690, 1366×768, 1920×1080, 1024×768, 768×1024 and 390×844.

## Open the POS (`Controller.create_opening_voucher`, `pos_cash.py`)

The "Create POS Opening Entry" dialog is our own (`pos_page_extend.js`), with ERPNext's
fields and submit (`pos_cash.create_opening` makes and submits the entry the same way):
- The POS Profile is filled in when the user is listed (POS Profile › Applicable for
  Users) on exactly one enabled profile of the company (`pos_scope.my_pos_profiles`).
- Only cash rows are entered ("Cash in the drawer now"). Card / UPI and other non-cash
  modes are sent at 0. No rows can be added, uploaded or removed.
- The cash row starts from what the store's last closing left in the drawer; the box
  above it shows that closing (number, time, cashier, counted − handed over). The
  first shift of a store has nothing to carry.
- A cash amount that differs asks for "Reason the cash differs".

See "Cash in the drawer" for the rules behind it.

**One shared shift per store** (`pos_cash.check_opening_entry`, `create_opening`; `pos_closing.py`):
- A store has one cash drawer, so one open shift, shared by everyone who works there. Anyone
  may open it (a store user, POS Admin, an admin), and anyone may close it.
- **Opening the POS continues the store's open shift, whoever opened it**, so there is no
  "Shift already open" error:
  - ERPNext's `check_opening_entry` (hooks `override_whitelisted_methods`) returns your own
    open shift, or else, for a user on one store, that store's open shift.
  - A user on several stores picks the store in the opening dialog. A store that already
    has an open shift is continued there (`create_opening` returns it), never duplicated.
  - Picking a store that already has an open shift turns the dialog into **Continue shift**
    (`opening_defaults` returns `open_shift`). It shows "… already has an open shift (…, opened
    by … on …)". The cash table and reason are hidden, and no amounts are sent. The shift
    keeps the opening cash it was opened with, so nothing can mismatch.
  - The dialog's store list is ERPNext's: the stores the user is listed on (POS Profile ›
    Applicable for Users), **admins included**. That list is how you choose which stores an
    admin may open (user's choice, 2026-10-21).
    Opening or continuing a store's shift needs that listing on the server too
    (`_check_profile`).
  - **Switch Store** (POS menu ⋯, only for users listed on more than one store) moves to
    another of their stores without closing the current shift.
    - It opens the same dialog, titled "Switch Store" and cancellable. A store with an open
      shift shows Continue shift; otherwise its shift is opened with the cash in the drawer.
    - The page then reloads into the chosen shift (`pos_cash.get_shift`, via sessionStorage
      `dacs_pos_switch_to`).
    - A bill in progress asks first. The shift left behind stays open for its store.
    - The menu item is added in ERPNext's `prepare_menu`, which clears the menu when the
      screen is built.
  - The POS screen says "Continuing <store>'s shift, opened by <name> on <date>"
    (`pos_page_extend.js`).
- A second open shift for a store is still refused if someone creates one directly
  (`opening_validate`).
- **Closing counts every bill of the store made during the shift, by any user**:
  - `pos_closing.shift_invoices` is used by the POS's Close and by the closing form, which
    goes through ERPNext's `get_pos_invoices`, replaced by `pos_closing.get_pos_invoices`.
  - ERPNext's closing check "POS Invoice isn't created by user" is dropped by
    `StorePOSClosingEntry` (hooks `override_doctype_class`). Its other checks are unchanged.
- No automatic closing: a shift stays open until someone closes it (user's choice,
  2026-10-14).
- Access sheet: POS Store Manager has **VNES** (not "only own") on POS Opening Entry, POS
  Closing Entry and POS Invoice.
  - They see, continue and close their store's shift, and their store's bills from any
    cashier. Closing marks every bill consolidated, which needs write on them.
  - Store scoping still limits all three to their own stores (by POS Profile).

## Cash in the drawer (`pos_cash.py`)

One rule from shift to shift, enforced on the documents (validate / before_submit), so
it holds however an entry is made. Cash = a Mode of Payment of type Cash.

- **One open shift per store** (POS Profile) at a time (`opening_validate`): a store has
  one drawer, so its cash is counted once and the next shift carries the right amount.
  ERPNext itself only limits one open shift per cashier. (Before this, Administrator test
  shifts overlapped the JP Nagar login's; VV Puram's store login still has a shift open
  since 2 March 2026.)
- **Opening** (`opening_validate`): only cash has an opening amount; card / UPI must be 0.
  `custom_previous_closing` / `custom_carried_forward` record the store's last submitted
  closing (ending before the shift opened) and its cash left in the drawer. A cash
  opening that differs needs `custom_opening_change_reason`. No previous closing → no rule.
- **Closing** (`make_closing_entry` + `closing_validate` / `closing_before_submit`):
  - Every Closing Amount starts at its expected amount (as ERPNext did); the cashier
    changes it only where the cash counted / card machine / UPI app differs.
  - "Cash expected in the drawer" spells out its sum under it: opening cash + cash received
    in the shift (sales − refunds − change) = expected. The table's cash row already includes
    the opening; card / UPI show only their sales (they open at 0).
  - **Form layout** (`pos_cash.apply_closing_layout`, Property Setters exported with the
    custom fields to `custom/pos_closing_entry.json`, synced on migrate): what the cashier
    fills in comes first — "Close the cash drawer" (notes on what to do, steps 1–4), then
    "Payment modes" (card / UPI note) — then "Shift (filled in automatically)", Totals and
    "Bills in this shift" (collapsed). The opening entry's fields are exported to
    `custom/pos_opening_entry.json`. `create_fields` (after_migrate) defines the same fields.
  - The cash fields sit above the payment table in three columns ("Close the cash drawer"):
    - **Column 1 — count:** Cash expected (read only) · **1. Cash counted in the drawer** (typed here,
      copied into the cash row's Closing Amount; either can be typed, read only when a store has
      several cash modes) · **Short (−) / extra (+)** (the total gap).
    - **Column 2 — if short, explain it:** **Spent on expenses** (`custom_cash_expense`, the part of the
      short that was an expense) · **What was the expense for** (`custom_cash_expense_note`, required when
      the expense > 0) · **Cash missing** (`custom_cash_shortage`, read-only = short − expense) · **Why is
      the cash missing?** (`custom_difference_reason`).
    - **Column 3 — hand over & result:** **3. Cash taken out now** (to the office / bank) · Cash left in
      drawer · Cash movement Journal Entry.
  - A cash **expense spent during the shift is already out of the counted cash**, so it shows as a
    short — step "spent on expenses" is *how much of that short was an expense*, not an extra deduction.
    So **cash left = counted − taken out** (the short is not subtracted again).
  - **The reason (`custom_difference_reason`) is asked only when it's needed** (`pos_closing_entry.js`
    sets it visible / required, and `closing_before_submit` enforces it): when there is genuine **cash
    missing** (short − expense > 0), **extra cash**, or a **card / UPI amount differs**. A cash short that
    was *wholly* an expense needs no reason — the expense note explains it.
  - `custom_expected_cash`, `custom_cash_counted`, `custom_cash_short_extra`, `custom_cash_handed_over`
    (taken out, 0 … counted), `custom_cash_expense` (0 … short), `custom_cash_shortage` and
    `custom_cash_left_in_drawer` (counted − taken out) are recomputed on the server. The expense note
    becomes the remark on the expense line of the Journal Entry and shows in the closing email.
  - The form says what to do at the top (amounts are pre-filled / give the reason), and
    the totals follow as the cashier types (`pos_closing_entry.js`; the cash modes come
    from `pos_cash.which_are_cash`, since store logins can't list Mode of Payment).
- Closings made before these fields count their cash rows, with nothing handed over.
- The fields are created by `pos_cash.create_fields` (after_migrate).

### Cash movement posted to the ledgers (`pos_cash.post_cash_journal`, patch `pos_closing_cash_accounting`)

When a closing is submitted, everything the expected cash did other than staying in the drawer is
posted out of the store's cash ledger, so that ledger ends at the cash left in the drawer. The
expected cash splits into: **taken out** to HO, the **expense** part of a shortfall, a genuine
**cash shortage** (or **surplus**), and what **stays** in the drawer (`pos_cash.cash_breakdown`).

- Each store's cash sales land in its own cash ledger — the account on its cash Mode of
  Payment (`Cash - VV Puram - IND`, `Cash - Varthur - IND`, …). `Cash - HO - IND` is the company
  Default Cash Account.
- **POS Profile › Cash Expense Account** (`custom_pos_expense_account`): where the expense part of
  a shortfall is posted. **POS Profile › Cash Short / Over Account** (`custom_pos_cash_difference_account`):
  where a genuine shortage / surplus is posted. The cashier picks neither. The patch creates, under
  Indirect Expenses, a **per-store `<store> Petty Expenses`** ledger (petty cash spent at that store's
  counter) and one company **`Cash Short / Over`** ledger, and defaults every store's two fields to
  them where blank. The petty
  expense must NOT use the per-store `<store> POS Expense` ledgers: those are the stores' **Cost of
  Goods Sold** accounts (the POS sale posts item cost there), so petty expenses would mix with COGS.
- **On submit** (`post_cash_journal`, on_submit before the closing email), when anything left the
  expected cash, one Journal Entry (Cash Entry) is posted and linked on the closing
  (`custom_cash_journal_entry`, cost center = the POS Profile's, posting date = the closing's):
  - **Dr Cash - HO - IND** — the cash taken out to the office / bank;
  - **Dr** the store's Cash Expense Account — the expense part of the shortfall;
  - **Dr** the Cash Short / Over account — a genuine shortage (or **Cr** it for a surplus);
  - **Cr Cash - `<store>`** — the net, so the ledger ends at counted − taken out.
  Example: expected 7,885, counted 7,500 (short 385, all tea), taken out 5,000 → Dr Cash-HO 5,000,
  Dr POS Expense 385, Cr Cash-store 5,385; ledger 7,885 → 2,500 = the drawer.
- **Clear notes on every system entry**: the JE's narration says it was created automatically by
  the system from which closing, when, and why (the full split); a **system comment** repeats it on
  the JE, and a comment is added on the closing too. The JE title is `POS Closing <name> — <store>`.
- **Nothing left the expected cash** (0 taken out, counted = expected) → no Journal Entry; a
  stale-shift auto-close (`flags.dacs_auto_closed`) posts nothing.
- **Cancel** the closing → the Journal Entry is cancelled (`reverse_cash_journal`, on_cancel).
  **Amend** → the link is `no_copy`, so the amended closing posts a fresh Journal Entry; a live
  linked entry is never posted twice (`post_cash_journal` re-posts only when the link is empty
  or points to a cancelled entry).
- **Validation** (`closing_validate`): taken out ≤ counted; the expense ≤ the shortfall; the
  expense account (when there's an expense) and the Cash Short / Over account (when there's a
  genuine shortage / surplus) must be enabled ledgers of the company. If a posting can't be made
  (the store has not exactly one cash account), the submit is refused (the closing stays a draft),
  so a closing never submits without its accounting.
- The closing report email (`pos_notify.closing_mail_html`; email-safe tables and inline
  styles, 640 px, fits a phone): a dark header with store, shift times, cashier and **net
  collected**; then the parts below; "How it was paid" tiles (cash net of change, card,
  UPI, share of takings); bills / returns / items / discounts; shift details and totals in
  two columns; taxes; top 15 items (ranked); the bills (first 60); a button to the closing
  entry. Payment modes are shown without the store suffix ("Card Payment", not "Card
  Payment - JP Nagar"). The cash parts (`cash_statement` / `_cash_html`):
  - a status line: green "All amounts match", or red "Check:" listing cash short /
    extra (with the reason), an opening that differed from the last closing (with the
    reason) and any card / UPI difference;
  - **Cash drawer**, a statement that adds up: opening cash (left at the last closing
    <name>, or "no earlier closing") + cash sales − cash refunds − change given back
    = cash expected; cash counted; short / extra (reason); − cash taken out; − cash
    expenses (each head and amount); = cash left for the next shift;
  - **Card / UPI**: expected (sales) vs as per machine / app, and the difference.
  It replaces the old per-mode Payments table. The Excel summary carries the same lines.
  "Net collected" is the bills' rounded totals (what was paid), so it matches the cash.
- Checked 2 Oct 2026 against every POS bill (payments − change = bill total, all 44) and
  every shift since 1 Sep (expected per mode = an independent recount, all 13). One old
  closing, POS-CLO-2026-00020 (25 Aug, made by the earlier ERPNext closing load), stored
  ₹246 expected for a ₹236 cash bill.

**One-time clean-up** (patch `close_stale_pos_shifts` → `pos_cash.close_stale_shifts`, the
user's choice on 2 Oct 2026):
- Submitted POS bills dated before 1 Sep 2026 (`TEST_BILLS_BEFORE`) that never reached the
  accounts are cancelled, with a comment: setup-time tests (on the live copy: JP00012,
  VV00023, ACC-PSINV-2026-00001…00004, ₹878 together).
- Every shift still open from before the migrate day is closed: a closing entry with closing
  = expected (a comment says the cash was not counted), no closing email
  (`flags.dacs_auto_closed`). A September-or-later bill in it is posted as usual. On the live
  copy: Counter 10 (since 28 Feb), VV Puram (since 2 Mar), Rajajinagar (since 26 Sep).
- Shifts opened that day (in use) are left alone. Each step runs on its own (savepoint): a
  failure is logged (Error Log "POS clean-up: …") and the rest go on.
- Bills no shift will ever close (made without an open shift of that cashier and store)
  are only listed in the patch output.
- `close_stale_shifts(dry_run=True)` shows what it would do.

**Store Cash Book** (report, `report/store_cash_book`): one line per shift (POS Opening
Entry) in the date range: left at the previous closing, opening cash, opening differs
by (and why), cash sales net of change, card, UPI, other modes, expected and counted
cash, short / extra (and why), handed over, cash expenses, left in drawer, the opening /
closing entries. Mismatches are red; a shift not yet closed shows "Open".
- Based on POS Profile (`ref_doctype`): store managers hold POS Opening / Closing Entry
  only for their own records, which Frappe doesn't accept for running a report, but
  they view their POS Profile. Who may run it follows the access sheet's View on POS
  Profile (plus POS Admin, POS Store Manager, System Manager on the report).
- POS logins: allowed in `pos_report_scope` (POS_REPORTS_ALLOWED); a store manager's
  Store filter is set to their store and other stores' lines are cut.

## Close the POS (`pos_closing.py`, `public/js/pos_closing_entry.js`)

"Close the POS" (`Controller.close_pos`, patched in `pos_page_extend.js`) calls
`pos_closing.make_closing_entry(pos_opening_entry)`.
- It builds the whole entry on the server in one call: the opening entry's period,
  profile, user and company; the session's POS Invoices (ERPNext's `get_pos_invoices`);
  grand / net total and qty; taxes per account and rate; and payments.
- Payments: opening amount, plus each bill's payments, minus change given back on the
  change account. Cash closing amounts start at 0 and card / UPI at the expected amount
  (see "Cash in the drawer").
- The form opens already filled (about 0.5 s). Save takes about 1 s; ERPNext's
  before_save reads the bills once more.

Before: ERPNext opened an empty entry and loaded it in the browser. Two loads could run
at once (ERPNext's own opening-entry trigger, plus a fill-in), and each cleared the
tables first, so the entry came out empty or half-filled after a long wait. Without
any load, Save failed with "payment_reconciliation is not iterable".

`pos_closing_entry.js` makes sure the tables exist. A new entry that still opens empty
with its opening entry set (made some other way) is filled once from the same server
call after 1.5 s, and only when nothing else has filled it. It never fires the
opening-entry trigger again.

Submitting it as the store user also needs India Compliance's GST Return Log create
right; see `docs/access-worksheets.md` (SUBMIT_WRITES).

**"Not Saved" on a draft closing:** ERPNext's form sets Period End Date to "now" every time it opens a draft, so a
saved draft — e.g. one whose closing Failed and went back to draft — always read "Not Saved" and showed only Save. Its
bills were taken up to the saved end time and are not fetched again, so `public/js/pos_closing_entry.js` (`setup`) keeps
a saved draft's Period End Date; a new closing still gets "now". The form opens clean and offers Submit.

### Exchanges at closing (`pos_merge.py`)

Closing turns the shift's bills into one Sales Invoice and its returns into credit notes (POS Invoice Merge Log).
ERPNext books the Sales Invoice first, so an **exchange** — a customer brings back a piece bought earlier and takes the
same item — failed whenever the store had none of it before: the sale needs the piece that only the return brings in
("1 units of … needed in … Store"; the closing then stays a draft, status Failed). The POS screen allowed the sale (it
counts the shift's returns). `StorePOSInvoiceMergeLog` (override_doctype_class) books the **independent returns** first —
a return on its own, or against an already-closed bill — **at the time of the earliest of those return bills** (when the
goods really came back), then the sales, then the returns of the shift's own bills, exactly as ERPNext (against that
day's invoice). ERPNext dates the shift's Sales Invoice at its last sale bill's time but credit notes at the closing
time, and the sale's stock check counts only entries strictly before its own time — so a credit note "just before the
closing" was still after the sales (live, 03-11-2026, sale 18:36 vs closing 18:41). The credit note is also kept a
second before the shift's Sales Invoice and after any invoice it returns against. ERPNext closes one customer at a time
(a merge log each, in the order the customers first appear); `StorePOSClosingEntry.on_submit` hands the bills over
return bills first, so a customer who brought a piece back is closed before another customer who bought it. The
closing's bill rows now carry Is Return / Return Against, as ERPNext's own closing fills them. Seen on live 03-11-2026: Varthur, POS-CLO-2026-00009. A shift with no such return
runs ERPNext's own code unchanged. **Cancelling a closing** cancels every invoice / credit note its bills were merged into, newest first —
ERPNext cancels only the invoice and the last credit note it noted, which left any other credit note submitted.

Tested 03-11-2026 (rolled back, real POS Closing Entries with live's times — 12:54 sale, 12:55 return, 18:36 sale): live's
exchange; return by one customer and sale to another (either first in the day); normal shift; cancels. Earlier: normal shift (ERPNext's path) and its cancel; exchange of an item at 0 stock with a
return of the shift's own bill (3 invoices) and its cancel; return against an earlier closed bill; a shift with only a
return; the exchange through a real POS Closing Entry submit and cancel. **After an ERPNext update**, compare
`POSInvoiceMergeLog.on_submit` / `on_cancel` / `cancel_linked_invoices` with `pos_merge.py` (it repeats on_submit's
steps for exchange shifts) and re-run those cases.

A return on its own (made directly, without the original bill — allowed: stores do it) is valued like any return
when the item has stock history in that store. When it has none (e.g. its opening stock was never loaded there —
DIVINE WHITE SHIRT 26 at Varthur, 03-11-2026), ERPNext would stop the closing ("Valuation Rate for the Item … is
required") even with a valuation rate on the Item: for such returns it skips its own fallbacks. `merge_pos_invoice_into`
sets the credit note line's incoming rate from the item's latest valuation in another warehouse of the company, else
ERPNext's fallbacks (Item valuation rate, standard rate, buying Item Price). Only an item with none of these still stops
the closing — give it a valuation rate on the Item. Tested 03-11-2026 (rolled back, through real POS Closing Entries):
Item-rate only (330), other-warehouse only (275), none (ERPNext's error), plus a normal shift and the cancel.

## Email Receipt (`pos_receipt_email.py`)

POS Profile › **Receipt Email** (exported in `custom/pos_profile.json`):
- **Store Name** (`custom_store_name`): how the store is named to customers (e.g.
  "Dac's Inc – JP Nagar Showroom"). Used for `{store}`, under the company name at
  the top of the email, in the footer and in the subject ("Your receipt … from
  …"). Empty = the POS Profile name.
- **POS Invoice › Store Name** (`custom_store_name`, read-only, a list filter,
  exported in `custom/pos_invoice.json`): fetched from POS Profile › Store Name when
  the bill is saved.
  - Bills without one are filled from their profile on every migrate
    (`fill_store_names`, after_migrate) and when the POS Profile is saved
    (on_update, that store only).
  - A bill that already has a name keeps it, so it says where it was sold even if
    the profile is renamed later.
  - The receipt email uses the bill's Store Name first.
- **Receipt Email Account** (`custom_receipt_email_account`): receipts from this
  store are sent from this account only.
- **Receipt Email Message** (`custom_receipt_email_message`): the default text in
  the Email Receipt box. `{customer}` (the bill's walk-in name, else "Customer"),
  `{invoice}`, `{amount}` and `{store}` are filled in.

On the order summary's **Email Receipt** (`PastOrderSummary` patched in
`pos_page_extend.js`):
- The message starts with the profile's text; staff may change it. The email
  address starts with the customer's, else the last one this receipt went to.
- With no account set, the box shows a warning, and **Send is refused** with "No
  email account is set for store …". A disabled account, or one with outgoing mail
  off, is refused too. The site's default account is never used.
- The customer gets the receipt email (`receipt_html`, inline styles, light design,
  600px wide at most):
  - a white card with a teal top line, the company logo (Company › Company Logo)
    or name, and the store under it (without repeating the company when Store Name
    starts with it);
  - "Thank you for your purchase!";
  - "Dear {walk-in name}," (or "Dear Customer," when the bill has none; the
    store's fixed billing customer is never used);
  - the message;
  - Bill No / Date / Amount;
  - the items with qty and amount, net total, taxes, discount and total;
  - a note that the PDF is attached, and a sign-off ("Team …");
  - the store (and its address) in the footer.
- The invoice PDF in the profile's print format (default POS Invoice Version 2) is
  attached. It is made with `get_print(as_pdf=True)`, as Print Settings may send
  prints as HTML.
- The click only queues the mail. A background job (`send_queued`, queue "short")
  sends it straight away from the account's address; Email Queue keeps the status
  and any error. The box closes as soon as the receipt is accepted, and Send is
  disabled while it waits, so one click sends once. Sending inside the click took
  seconds over SMTP, and a hang left the box open.
- **POS Invoice › Receipt Emailed To** (`custom_receipt_emailed_to`, allowed on
  submit, read-only, exported in `custom/pos_invoice.json`) gets
  "address — dd-mm-yyyy hh:mm", one line per send, latest first. A comment on the
  invoice says who it went to and from which account.

## Print formats (POS Profile › Print Format)

Three formats, one per paper; each counter's POS Profile picks the one for its printer (the emailed PDF
uses the same). A4 and A5 are **POS Invoice Version 2's template** — same header (the store's own address
and GSTIN from the Address linked to the bill's warehouse, Landline), walk-in line, columns, totals and terms
— set to the paper size, with blank item rows down to the page bottom (docs/print-formats.md › Blank rows).
They are built from Version 2's html, so a change to the receipt's layout is made there and carried over.

| Format | Paper | Fill |
|---|---|---|
| **POS Invoice A4** | A4 | short bills fill the page (up to about 22 item lines); a longer bill continues on the next sheet |
| **POS Invoice A5** | A5 (half A4) | bills up to about 10 item lines fill the half page; longer ones continue on a second sheet |
| **POS Invoice Version 2** | thermal roll / receipt | no blank rows (a roll has no page bottom) |
| **POS Invoice Thermal** | 80mm thermal (receipt) printer, 72mm print width | none — Version 2's bill laid out one under another for the narrow roll (below) |

Each item line prints its prices with GST added and its GST %, so the bill has no separate HSN / tax breakup
table under the items: **S.No · Item · HSN · Qty · Rate incl. GST · GST % · Amount incl. GST** (MRP and Disc,
when printed, also with GST). GST % is the line's CGST + SGST + IGST (+ cess) rate.

- MRP / Disc / Rate = the ERPNext value × (1 + GST %): a ₹199 MRP item at 18%, stored as 168.64, prints 199.00.
- Amount = the line amount plus the GST actually charged on it (`cgst_amount` + `sgst_amount` + … over
  `taxable_value`), so the amounts add up to the bill total to the paisa. 3 × 199.00 prints 596.98 when that is
  what was charged; the Round Off line takes it to 597.00. A line with a bill discount on it uses the GST rate
  instead (its taxable value is after the discount).

The totals box shows only amounts with GST — no Gross Total / Taxable / Total Tax, which read as a different
bill next to the GST-inclusive lines:

| Row | When | Value |
|---|---|---|
| Total | bill discount | grand total + discount (discount on Grand Total), else the sum of the item amounts |
| Bill Disc (−) | bill discount | the discount, with GST |
| Round Off | rounding on the bill | `rounding_adjustment` |
| **TOTAL** | always | `rounded_total` (else `grand_total`) — what the customer pays, same as "Pay" |

Item figures print without the ₹ sign so the columns fit A5; the totals keep it.

MRP (Price List Rate) and Disc (Discount Amount) print only on a bill with a discount (all formats). Paper size and
margins are in each format (`page-size` for the PDF, `@page` for the browser's print from the POS screen). The
fill is measured for the PDF; a browser's own print margins can differ, so print one bill from the POS screen
when a counter switches format.

**POS Invoice Thermal** (for a store printing on a thermal terminal printer) is Version 2's content rearranged for
72mm: header centred (store address, GSTIN, PAN, MSME, landline), Inv / Dt on two lines, walk-in line, then each
item as its own block — S.No and name, then HSN · GST % / Qty / Rate / Amount (with GST), an MRP / Disc line
(with GST) only on a discounted line, a dashed line across under each item — then Qty / Pay, the same totals rows
one under another, terms, Thank You.
Black only (thermal printers print no grey). The browser print has no page margin (`@page { margin: 0 }`), so the
printer's own roll width decides the paper; the PDF is an 80mm × 297mm page. Item separators are drawn on a `div`:
wkhtmltopdf drew a dashed table-cell border solid in places. A store uses it by choosing it in its POS Profile ›
Print Format.

### Printing: the bill's own POS Profile decides the format

Where each print takes its format:

| Printed from | Format |
|---|---|
| POS screen (Print Receipt, Ctrl+P, print on complete, Recent Orders) | ERPNext: the open POS Profile's print format (`frm.pos_print_format`) |
| Email receipt | the bill's POS Profile (`pos_receipt_email.py`), Version 2 when none |
| POS Invoice form › Print / Ctrl+P, a print link (`/app/print/POS Invoice/…`) | **the bill's own POS Profile** (`public/js/pos_print_format.js`, `pos_print.get_pos_print_format`) |
| POS Invoice list › several selected › Print | one format for all (Frappe's bulk print); defaults to the POS Invoice default, Version 2 |

The print view hook (`page_js` for the `print` page) replaces `PrintView.set_default_print_format` for POS
Invoices only. Frappe kept whichever format was picked last as long as it was valid for the doctype, so a
Rajajinagar bill opened right after a VV Puram one printed in VV Puram's format. Otherwise it fell back to the POS
Invoice default (Version 2) for every store. The user can still pick another format in the selector. A profile
with no print format, or a disabled one, keeps Frappe's behaviour.

## POS paperwork: POS flags, transfer approval, closing report (`pos_notify.py`)

**Created by POS User** (read-only check, exported in `custom/material_request.json` /
`custom/stock_entry.json`, also a list filter): Material Request
`custom_is_pos_request`, Stock Entry `custom_is_pos_transfer`.
- It's set on insert when a POS Admin or POS Store Manager creates the document
  (admins excluded).
- Patch `backfill_pos_user_flags` ticks the ones POS users made earlier.
- Rules build on this flag; every other Material Request / Stock Entry is left
  exactly as it is.

Recipients are set in **Admin Settings › POS Emails** (comma-separated, invalid
addresses skipped; empty = no mail). A mail also needs a default outgoing Email
Account on the site.

- **Material Request:** a POS Store Manager's request goes through HO approval, and
  its mails go out on the way. See *Store requests: HO approval, dispatch, receipt* below.
  A POS Admin's MR is flagged but takes no approval path and sends no mail.
- **Stock Entry** (Created by POS User) and **Approved By** (`custom_approved_by`):
  - A POS transfer whose **rows** send stock back **into** the supply warehouse
    (Admin Settings › Source Warehouse, VV Puram - IND), i.e. a store returning stock,
    needs warehouse approval. Stock coming out of VV Puram into a store is accepted by
    that store instead.
    Only Warehouse Incharge / Warehouse Executive / POS Admin (or an admin) may submit
    it, and the submitter is recorded in Approved By (`guard_pos_approval`,
    `before_submit`).
  - Rows are checked, not the header: ERPNext fills the header target from Stock
    Settings even for store → store.
  - The form shows "Waiting for warehouse approval". Approvers get an **Approve**
    button (= submit); for others Submit is hidden (`public/js/pos_stock.js`).
  - Transfers into a store follow the receiving-store rule (above).
  - No Frappe Workflow is used, so subcontracting / embroidery / other Stock Entries
    are unaffected.
- **POS Closing Entry** submitted → a report to *POS Closing Report — Send To*:
  - Summary tiles: sales, returns, net collected, invoices, qty, discounts.
  - Store, cashier, opening and closing entry, net / taxes / discounts.
  - Cash drawer statement and card / UPI check (see "Cash in the drawer" above).
  - Taxes, top 15 items, and the invoice list (first 60, with walk-in name / mobile).
  - Attached Excel: **Summary / Invoices / Items / Payments**. It's built in memory
    (openpyxl) and attached as content, so **no File record is created**; the only
    copy is inside the Email Queue message, which Frappe's outbox clean-up removes.
- Mails are sent from a background job after the submit commits (`queue="short"`).
