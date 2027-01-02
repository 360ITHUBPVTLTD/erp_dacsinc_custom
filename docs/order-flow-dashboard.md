# Order Flow dashboard

`erp_dacsinc_custom/page/order_flow/order_flow.js` (client) +
`order_flow_api.py` (server) — one page to watch a Sales Order travel
through the business: SO → Material Request → Purchase Order → Receipt →
Subcontracting/Embroidery → Pick List → Delivery Note → Invoice.

## Tabs

- **SO Approvals** — orders awaiting a merchandiser or final approval
  decision. Sub-tabs: Merchandiser Queue (Track), **Merchandiser Unassigned
  Orders**, **Pending Final SO Approval** (renamed from the older
  "Unassigned Order(s)" / "Pending Final Approval" labels — the
  `workflow_state` *values* compared in code were left untouched, only the
  user-facing labels changed), and a view-only **Other Merchandisers'
  Orders** sub-tab for viewers who are neither the assigned merchandiser nor
  a final approver (see below).
- **Sales Tracker** — all orders, their current stage and next action.
  Sub-tabs: Sales Orders, Material Requests, **Embroidery - FP** and
  **Embroidery - Panel** (the Job Work tab's Embroidery Work Order lists,
  scoped to the viewer's own orders for a Merchandiser User — see
  `docs/so-full-piece-embroidery.md`).
- **Pick Lists** — the Pick Lists themselves (see below).
- **Purchase Flow**, **Job Work**, **Stock Tracker**, **Pending DN/SI**,
  **Finance**, **Embroidery Transfers**, **Logistics** — each a different
  lens on the same underlying documents.
- **Kits** — make kits from separate items and break them back (Repack Stock Entries;
  Production Manager only — `docs/kits.md`).

## Pick Lists tab

`get_pick_list_flow` in `order_flow_api.py`, rendered by `picklist_html`.

The only tab whose row **is** the document rather than a Sales Order — the
point is working through the Pick Lists themselves. It exists because a
draft Pick List holds no stock and delivers nothing until it is submitted,
and until then the order behind it silently reads as unfulfilled everywhere
else in this dashboard; a forgotten draft is invisible from every other tab.

The shared scope selector means:

- **Open (default)** — `Draft`, `Open`, `Partly Delivered`: exactly the set
  someone still has to act on.
- **All** — adds `Completed` and `Cancelled`, for history and lookup.

A Pick List that is fully picked but not yet delivered has status
`Completed` (ERPNext marks that on *picking*, not delivery), so it does not
appear under Open — that queue is **Pending DN/SI**'s job, and duplicating it
here would just mean two tabs claiming the same work.

The **Customer** column also names the **merchandiser** assigned to that
customer, under the customer name (same blue user line as the Sales Tracker
row). There is no merchandiser field on the Pick List — it is derived live
from the Pick List's own customer: `get_pick_list_flow` `LEFT JOIN`s
`tabCustomer`/`tabUser` on `pl.customer` and returns `merchandiser_user` /
`merchandiser_name` per row (LEFT, so a Pick List with no customer — a plain
transfer — still lists, just blank). It is also **filterable**: the shared
`#of-merchandiser` dropdown is now shown on this tab too (same
admin/final-approver visibility rule as the Sales Tracker — `merch_filter_allowed`;
a scoped Merchandiser User is already limited to their own customers' Pick
Lists and so never sees the dropdown), and `get_pick_list_flow` takes a
`merchandiser` argument narrowing to `plcust.custom_merchandiser_user`.

Each row's Action column shows the one thing it is waiting on: **Submit**
(a draft — submitting it from here calls the same
`update_and_submit_pick_list` the Sales Order widget uses, with no row edits,
so all of its validation applies identically), the qty still awaiting a
DN/SI, or — ahead of both — **held for embroidery** (see below). A draft's
Picked column reads "not yet" rather than `0`, because `picked_qty` genuinely
stays 0 until submit and a bare 0 reads like something went wrong.

The **Items** column lists what is on the Pick List — item name, code under it when different,
`× qty uom` (`picked / qty` once submitted and short) — from one batch query over the page's Pick
Lists (`rows[].items`); the first 3, then "+N more" that opens to the rest (`of_pl_items_html`).
The search box matches item names as well as codes. The Status column is held at 150px: its
embroidery note wraps under the pill instead of widening the table into a sideways scroll.

The Pick List prompts show the item name too: the Sales Order widget's "Pick Lists" modal
(`get_pick_lists_for_so` returns `item_name`), the Create DN / SI modal and its "already on a
draft" chips (`get_draft_dn_si_for_so` details carry `item_name`), the select-Pick-List(s) source
lines, and the widget's **Submit Pick List** confirm, which lists the lines (`get_pick_list_rows`)
before asking.

### Held for embroidery — a fourth Action state

A Pick List can hold qty that is out at a Full Piece embroidery jobber,
claimed from its own picked/allocated stock when that qty was sent straight
from the Sales Order (see `docs/so-full-piece-embroidery.md`). While any of
it is held, the row's `next_action` reads `held` instead of `submit` —
ahead of "awaiting DN/SI" too, since submitting would reserve stock that
physically is not here. The Action column shows the qty, "sent to jobber,
need to collect", and a link to the Embroidery Work Order
(`of_embroidery_hold_html`); the same wording and fields
(`embroidery_hold_qty` / `embroidery_ewo`) appear in the Status column here,
in the Sales Order widget's own "Pick Lists (N)" modal
(`show_so_picklists_modal`), and in `get_pick_lists_for_so`'s per-row data —
one flag, read the same way everywhere a Pick List shows up. The
`Pick List.before_submit` hook (`so_embroidery.guard_pick_list_submit`)
enforces the same rule server-side regardless of which UI surface a submit
is attempted from.

Visibility follows the same rule as every other tab —
`of_tab_picklist_roles` on **Admin Settings > Tab Visibility**, empty meaning
"everyone who can open the page".

## Sub-tab visibility

- Each sub-tab has its own role list on **Admin Settings > Sub-tab Visibility**
  (`of_sub_<tab>_<key>_roles`, keys = the page's `data-subtab` values:
  - approval: merchandiser / unassigned / other / final / rejected
  - tracker: so / mr / fp / pn
  - purchase: po / receipt / bill
  - jobwork: po / receipt / fp / pn
  - accounts: receivables / supplier / jobber)
- Empty = everyone who can see the main tab.
- `order_flow_permissions.get_allowed_subtabs()` → `allowed_subtabs` in
  `get_order_flow_permissions()`. The page starts each tab on an allowed sub-tab,
  then `watch_subtab_perms()` (a MutationObserver) hides the other buttons after
  every redraw and moves off a hidden active one.
- This is UI-level. The documents themselves stay guarded by their normal
  permissions.
- Both the tab and sub-tab lists are written by the agreed access sheet (see
  `access-worksheets.md`) whenever its Order Flow dashboard sheet is saved. Edits
  made in Admin Settings are read back into that sheet.

## Users who can't read Sales Orders

`order_flow_api._guard(tab)` requires Sales Order read only where the data is Sales
Orders.

- **SO Approvals, Sales Tracker, Pending DN/SI** (`SO_TABS`): `can_view_tab` hides
  SO Approvals and Pending DN/SI from such a user.
- **Sales Tracker:** such a user can open it only for its **Material Requests**
  sub-tab (`get_allowed_subtabs` gives just `mr`). `get_sales_tracker` then returns
  no Sales Order rows.
- **Purchase / Job Work / Stock / Finance / Logistics:** their loaders pass
  `_guard("<tab>")`, so seeing the tab is enough. The shared helpers
  (`get_document_items`, `get_warehouses`, reservation details) pass `_guard("*")`.
- **Activity stream, merchandiser / industry filters, tracker tiles:** these return
  empty instead of an error. The page reads `reads_sales_orders` from
  `get_order_flow_permissions` and skips the stream.

## View vs act (✓ / A)

- A tab or sub-tab can be seen (✓) or seen and acted from (A). The act lists are on
  **Admin Settings > Tab Actions / Sub-tab Actions**: `of_tab_<tab>_act_roles`,
  `of_sub_<tab>_<key>_act_roles`.
- `order_flow_permissions.can_act_tab(tab, sub)`:
  - admins always may;
  - the user must see the tab;
  - a sub-tab without its own list follows its tab's;
  - an empty tab list = everyone who sees it may act.

  A role on an act list also sees the tab / sub-tab.
- `get_order_flow_permissions()` returns `act`: `{tabs: {tab: bool}, subtabs:
  {tab: [sub…]}}`. The page's `can_act(tab, sub)` reads it.
- `strip_view_only_tab_actions()` runs inside `watch_subtab_perms()`'s observer,
  after every redraw. Where the user may only view, it removes:
  - row actions (`.of-action-btn` except `open_doc`);
  - Approve / Reject / New Sales Order / bulk approve, reject and checkboxes;
  - Create Subcontract PO, Submit / Revert Pick List;
  - embroidery Send / Receive / Close / Receive Finished Goods;
  - uniform Create Transfer / Receive, logistics Update;
  - header "Create …" links (`a.of-btn[href$="/new"]`);
  - the expanded SO stock widget's buttons. Its quantity inputs are disabled.

  Scope:
  - Sub-tab sections (`#of-tracker-sec-*`, `#of-pur-sec-*`, `#of-job-sec-*`,
    `#of-acc-sec-*`) follow their own sub-tab.
  - SO Approvals follows the open sub-tab.
  - Other tabs follow the tab.
  - The Stock Tracker's reservation popup drops "Recalculate Bin Qty".
- Opening, printing, filters, pagination and marking activity as seen stay.
- **A Merchandiser User follows the same ✓ / A rule.** They see only their own orders
  (Merchandiser scoping), but whether they get the action buttons on those rows is
  decided by `merch_view_only(tab, sub)` = scoped merchandiser **and** the sheet gives
  ✓ there. This covers row actions such as Create Subcontract PO, the EWO cards, and
  the expanded Item Stock & Action Plan (`strip_actions_if_view_only`). It is no
  longer a blanket "merchandisers only look".
- **Server (`guard_act`):** only on endpoints that are used just by this page:
  - `approve_sales_orders` (approval › final);
  - `update_logistics_fields` (logistics);
  - `repost_bin_qty` (stock);
  - `uniform_transfer_api.receive_embroidery_transfer` (uniform).
- **Why not the others:** the other action endpoints (approve / reject with
  comment, pick lists, DN / SI, receipts, create transfer) are also called from the
  Sales Order / Purchase Order / Item forms, where a tab rule doesn't belong. The
  documents' own permissions guard them there.

## Sales Tracker row layout

All eight columns are always visible — **Sales Order & Customer**, **Dates**,
**Current Stage**, **Action Required**, **Document Flow**, **Delivery**,
**Billing**, **Last Activity** — in one row, exactly as before (a "move
Dates/Document Flow/Delivery/Billing into the row's expand toggle" redesign
was tried and reverted per explicit feedback: this information needs to
stay in the same row, not be one click away). Clicking the row's own caret
expands the Item Stock & Action Plan widget below it (`toggle_so_details`,
anchored directly on the main row, as it always was).

The **Sales Order & Customer** cell carries, under the customer, the
customer's own PO reference (`po_no`, with `po_date` beside it when set) —
the number the customer and the merchandiser actually use to talk about the
order, so looking one up no longer means opening the Sales Order to check.
It is **searchable by the same box**: `_get_tracker_rows` matches `so.po_no`
alongside the SO name and customer, and the tracker's search placeholder says
so. Showing a reference on the row without making it findable is the half
that leaves people scrolling, so the two always ship together.

The same cell also shows the customer's **Industry** (`Customer.industry`)
right under the customer name, and — again, showing it without a way to
narrow by it would be half the feature — a dedicated **industry filter**
(`#of-tracker-industry`, Sales Tracker's SO subtab only, hidden on the
Material Requests subtab since MR rows aren't per-customer the same way).
`get_customer_industries` populates the dropdown from the *distinct
industries actually assigned to a Customer* rather than the full Industry
Type master list (which ships ~20 default entries, most never assigned to
anyone — those would only be dead choices in the dropdown).
`_get_tracker_rows` takes `industry` as a plain SQL condition on the same
`cust` join `custom_merchandiser_user` already uses, so it flows through to
every caller that shares that function — `get_sales_tracker` and
`get_summary` both narrow by it, keeping the stage tiles above the table in
agreement with the rows below.

Every Sales Order also carries an **Order Category** (`custom_order_category`,
Select: **Corporate** / **School**, mandatory with **no default** so a new order
forces the user to choose, and **editable after submit** (`allow_on_submit`) —
`so_order_category.py`, created by `setup_fields` on `after_migrate` and the
`sales_order_order_category` patch, which also backfills every pre-existing
order to Corporate so the new mandatory field never blocks an old draft or an
amend; only new orders start blank). The field replaces ERPNext's own **Order Type** (Sales / Maintenance /
Shopping Cart) on the form: that standard field is unused here and is hidden by
a Property Setter (`setup_fields`), keeping its "Sales" default so nothing that
reads `order_type` downstream breaks.

**It appears wherever this dashboard shows a Sales Order.** Each order gets a
small colour-coded chip next to its number (green Corporate, purple School —
`of_category_chip`). One shared **category filter** dropdown
(`#of-tracker-category`, static Corporate/School) is shown on every tab whose
rows *are* Sales Orders: the Sales Tracker's SO subtab plus the tabs in
`OF_CATEGORY_TABS` (**Approvals**, **Pending DN/SI**, **Pick Lists**). Those
callers each take an `order_category` argument — a plain
`so.custom_order_category` condition (threaded through `get_sales_tracker` and
`get_summary` so the tracker tiles and rows agree; a Pick List spans orders, so
there it's an `EXISTS` over the Pick List's lines, and the chip lists every
category the list covers). **Finance** and **Logistics** rows are invoices,
which can bill orders of more than one category, so they *show* the category
(derived from the invoice's Sales Orders) but have no category dropdown.

The tracker's own primary Action Required button is visually emphasized
(`td > .of-action-btn` — bigger, bolder, a subtle shadow) so it reads as
the one thing to look at on the row, without competing with the smaller
secondary action below it (see next section).

### Action Required can show more than one thing

A real order is often in more than one state at once — e.g. one batch
already delivered and unbilled while the rest is still being picked or
sourced. `_compute_stage_info` (server) computes the single most-actionable
**primary** stage exactly as before via `_compute_primary_stage_info`, then
a thin wrapper additionally attaches a `secondary_action` whenever some
delivered qty isn't billed yet AND billing isn't already what the primary
stage is about (`stage_key not in ("need_to_bill", "completed")`) —
`_resolve_secondary_billing_action` reuses the exact same "where does the
invoice come from" resolution (draft invoice already exists → submitted DN
to invoice against → raise a fresh one) as the primary `need_to_bill` stage.

Client-side, `tracker_html` renders `st.secondary_action` as an additional
button under the primary one, tagged "Also Pending" (never paired with an
"or" — the two are independent, both-need-doing items, not alternative
routes to the same outcome). The Current Stage pill also gets a small
"+ Needs Invoice" note whenever `secondary_action` is set, so the stage
column itself hints at the extra state without having to read the action
button text to notice it.

### The whole-order picture, without opening the row

The Item Stock & Action Plan widget's own "To complete this order" checklist
(see `so-rm-po-subcontracting-flow.md`) aggregates three zones per line —
needs invoicing, ready to ship, still a shortfall — but that's only visible
once the row is expanded. `_get_tracker_rows` computes the same three
totals in bulk, for every row, straight from `Sales Order Item` fields
alone (`qty`/`delivered_qty`/`picked_qty`/`billed_amt`/`rate` — no live
stock/PO lookup, since this runs for every row on the page): `needs_invoice_qty`,
`ready_to_ship_qty`, `shortfall_qty`. The primary/secondary action buttons
already surface the first two; `tracker_html` additionally shows a plain
"{qty} Still Short" note under the Action Required buttons whenever
`shortfall_qty > 0` — the one zone neither action button represents — so
the full picture is visible in the tracker row itself, with no toggle.

### DN/SI action labels are route-aware everywhere

Once an order has committed to a fulfillment route (a submitted DN locks it
to "dn", a submitted Update-Stock SI locks it to "si" — see
`guard_so_fulfillment_route_lock`), naming the action "DN / SI" as if it
were still an open choice is misleading — the choice was already made.
`_compute_stage_info`'s own labels were already route-aware; the Sales
Order widget's per-item buttons (`so_dn_si_action_label`/
`so_dn_si_status_label` in `sales_order.js`) were not, and used to say
"Waiting for DN / SI" regardless. Both now read the same `so_route_lock`
signal, so every place this action appears — the tracker's own Action
Required column, the widget's per-item Next Action cell, and the
`so_prompt_dn_or_si` dialog's own title — say "Create Delivery Note" /
"Create Sales Invoice (Update Stock)" once locked, "Create DN / SI" only
while genuinely still open.

## A refresh keeps open rows open, and waits while someone is working

Several people use the dashboard at once, and every saved document broadcasts
`order_flow_changed` to all of them. A repaint replaces the whole panel, so before this every
other user's save collapsed whatever you had open — and a row opened while a refresh was
loading closed again when the repaint landed.

- **`paint_keeping_view(data)`** (used by `refresh()`): records the open rows right before
  repainting — Item Stock & Action Plan widgets (`.of-so-details-row`), item lists
  (`.of-doc-items-row`), embroidery items, transfer receipts, stock breakdowns — plus the
  scroll, repaints, reopens each with fresh data (showing the old content until the fetch
  returns) and restores the scroll. Recording at paint time is what keeps a row opened during
  the load.
- **The widget's own raw-material rows** stay open too: `load_so_details` gives its mock frm a
  `_so_open_rows` property backed by `this.so_open_rows[so]`, so the list survives the widget
  being rebuilt (it used to live on a mock frm thrown away on every reload).
- **Other users' changes** (`order_flow_changed`, debounced 1.2 s) go through `queue_background_refresh`: if `is_busy()` — a row or prompt open, focus in
  an input, or any use of the page in the last 15 s — nothing is redrawn and the bar "N updates
  waiting — Refresh" shows; otherwise it refreshes. Every 5 s, waiting updates apply by themselves
  once the user is no longer busy. `is_relevant_change` counts only **another user's** change
  (the broadcast carries `user`; own actions refresh the screen themselves) to a document type the
  **visible table** lists (`OF_TABLE_DOCTYPES`, per sub-tab), or one belonging to a Sales Order
  shown on it. Coming back to the browser tab refreshes quietly when the user isn't busy and never
  raises the bar. Payment Entry submit / cancel broadcasts too (Finance).
- **Refresh** (first button in the toolbar, or the bar's) always reloads the latest data and keeps
  open rows open.

## Real-time updates — no manual reload

Every document type that feeds this dashboard broadcasts a realtime event
whenever it changes, so any open dashboard reflects it immediately — not
just this session's own actions, and not only when a document happens to
open in a new tab or navigate away and back.

- **Server**: `order_flow_api.broadcast_order_flow_change(doc, method=None)`
  calls `frappe.publish_realtime("order_flow_changed", {...}, after_commit=True)`
  with no `room`/`user` — that broadcasts to every connected Desk user
  (`frappe.publish_realtime`'s own documented behavior when none of
  room/user/doctype+docname is given). `after_commit=True` so a change that
  gets rolled back later in the same request never fires a false signal.
  Wrapped in a bare `try/except` — a notification side-channel must never be
  able to break the document's own save/submit/cancel.
- Wired in `hooks.py`'s `doc_events` on `on_update` (covers insert, plain
  save, AND submit — Frappe's own `run_post_save_methods` fires `on_update`
  before `on_submit` for every submit) and `on_cancel` (a separate lifecycle
  `on_update` never fires for) on: Sales Order, Material Request, Purchase
  Order, Purchase Receipt, Pick List, Delivery Note, Sales Invoice, Purchase
  Invoice, Subcontracting Order, Subcontracting Receipt, Embroidery Work
  Order, and Uniform Embroidery Transfer (`on_update` only — not a
  submittable doctype, so there is no `on_cancel` to hook).
- **Client**: `order_flow.js`'s constructor listens with
  `frappe.realtime.on('order_flow_changed', ...)` and calls `this.refresh(true)`
  — debounced (1.2s), not throttled, since one user action can cascade into
  several of these documents changing in quick succession (e.g. creating a
  DN from a Pick List touches both) and those should coalesce into a single
  refresh rather than one per document.
- This sits alongside the pre-existing window-focus listener and
  `on_page_show` (see "The embedded Item Stock & Action Plan row always
  re-fetches on expand" below) — those still matter for a browser tab that
  was asleep/backgrounded when the realtime event arrived and missed the
  socket message, or a session whose socket briefly dropped.

Every list-returning endpoint (`get_pending_approvals`, `get_sales_tracker`,
`get_billing_flow`, `get_accounts_flow`) attaches each row's customer via
`of_customer_display(customer_name, contact_person_name)` — the primary
contact's first name shown in small text in parentheses next to the
customer name, e.g. `360ithub (Apeksha ji)`. Bulk-fetched server-side by
`_get_primary_contact_names_map` (with the same Dynamic-Link fallback
`verify_customer_details` itself uses), not one lookup per row.


### The Sales Order form refreshes itself too

`broadcast_order_flow_change` now sends `{doctype, name, sales_orders,
item_codes}` (`_broadcast_scope`: the SO lines / `against_sales_order` /
`saels_order_id` the document carries, the Sales Orders behind its Purchase
Order or Subcontracting Order, and every item / FG / RM code on it). Stock
Entry on_submit / on_cancel broadcasts as well (RM sent to a jobber, a
receipt, a transfer). An open **Sales Order form** listens
(`so_listen_realtime`, end of public/js/sales_order.js) and re-renders its
Item Stock & Action Plan when the change names this order or any of its
items or their raw materials — debounced 1.2 s, and deferred until an open
popup closes so the table never changes under a dialog. The Order Flow page
keeps refreshing on every event (re-expanding open rows, see above).

## Sales Tracker: Current Stage / Action Required

`_compute_stage_info(order)` in `order_flow_api.py` is the single source of
the "Current Stage" pill and "Action Required" button shown per row on the
Sales Tracker (and reused by `get_summary`'s stage tiles). It runs down a
fixed priority chain — completed → currently pickable/deliverable →
receipt in transit → embroidery → job work → PO raised → MR raised → not
yet started — and returns as soon as one condition matches, so only the
single most-actionable stage is ever shown, never a stale one.

**A partially-delivered order must never look identical to a fresh one.**
Two different bugs of that shape have hit this function, both from the same
root cause: something that was true in the past (a Pick List was submitted,
a PO was raised) getting treated as still true now, even after some of the
order already shipped.

- *Ready-for-delivery gate.* `Sales Order Item.picked_qty` is a cumulative
  counter — Frappe never decrements it once a Delivery Note ships those
  units. So `picked_qty + delivered_qty` double-counts the same physical
  units (e.g. `picked_qty=300, delivered_qty=300` for one batch of 300 read
  as "600 covered" out of a 500 qty order, i.e. "fully picked", when in
  fact nothing is currently sitting picked-and-undelivered). The fix:
  `undelivered_picked_qty` = Σ (picked − delivered) over the lines of the order's
  **Open / Partly Delivered Pick Lists** — the same lists Create Delivery Note works
  from — and the `ready_to_deliver` stage (whether the "Ready for Delivery" or
  "Partially Ready for Delivery" variant) is only returned when that's actually
  positive (its target is the first such Pick List). Not the order's own
  `picked_qty − delivered_qty`: a Sales Return lowers `delivered_qty` but never
  `picked_qty`, so returned goods read as picked-and-waiting —
  SAL-ORD-2026-00209 (two returns, all Pick Lists Completed) showed "Partially
  Ready for Delivery" and its button said "No submitted Pick List found"; it now
  shows "Stock Arrived — Create Pick List — Partial Delivery". Otherwise the function falls
  through to whatever the real current blocker is — an open PO, an open
  MR, or a brand-new shortfall needing one raised — exactly the surface
  the Sales Order's own Item Stock & Action Plan widget already shows.
- *Fallback labeling.* If nothing further is currently tracked (no open
  PO/MR/receipt/pick list survives the chain above), the function used to
  always fall all the way through to "Newly Created" — correct for an
  order that hasn't started, but actively misleading for one that's
  already partially shipped and now needs a fresh MR/PO for the remainder.
  `is_partially_delivered` (`per_delivered > 0` and not completed) is
  computed once near the top of the function and used to: (a) return a
  dedicated `partially_delivered` / `partial_rm_shortage` stage instead of
  `newly_created` at the very end, and (b) append an "— Partial Delivery"
  suffix to the mid-chain stage labels (Stock Arrived, Receiving Stock,
  Embroidery, In Job Work, PO Raised, MR Raised) so those stages are never
  ambiguous about whether they're covering a fresh order or the remaining
  balance of one already in progress.

### Under Action Required: what the order is waiting for

`_attach_tracker_insights` (server, one query per kind for the whole page) and
`of_insights_html` (page) add a compact block under each Sales Tracker row's action:

- **Waiting to receive**, one line per document (top 3, then "+n more"), each with
  the document link, qty back of total, due date, and "+Nd" in red when overdue. No
  supplier or jobber name is sent or shown:
  - Subcontract POs with finished goods still at the jobber. The line is the
    **PO**, never the Subcontracting Order: qty back / due come from the PO's
    SCOs, or from the PO itself while no SCO exists (flagged "no SCO");
  - plain Purchase Orders not yet received.
- **Will miss due date** (red): the latest of those due dates is after the order's
  delivery date, while the order isn't fully delivered.
- **Embroidery:** Embroidery Work Orders with goods still out (raised from the order
  or from its PO): "out · Nd" (red after 7 days), no jobber name.
- **Last mile:** ready to ship (picked), draft Delivery Notes / Sales Invoices left
  open, delivered but not invoiced.
- **No activity for N days** (grey) after `STALE_AFTER_DAYS` (7) days without an
  event, unless the order is Completed or Closed.

Each line is one row (no wrapping, cut with "…"). Only documents the user may open
are listed. A Merchandiser, for example, sees no
plain purchase PO here, the same as in the list. Dates are short (DD-MMM) to keep the
block compact.

### "Completed" only for completed orders

A row whose stage has no main action (`action_type` none) shows:

- "✓ Completed" only when `stage_key` is `completed`;
- nothing when its raw material is ready (`rm_ready_stage` / `rm_ready_for_sco`): the
  Create Subcontract PO button below is the action;
- otherwise its stage name in grey.

An all-BOM order at "RM Ready — Make Subcontract PO" has no main action on purpose,
and used to read "Completed" above its Create Subcontract PO button.

### Labels say what to do next, in short words

When nothing is raised yet for what is left, the stage names the blocker
(stage keys unchanged — `newly_created` / `partially_delivered` /
`partial_rm_shortage`):

| Situation | Current Stage | Action Required |
| --- | --- | --- |
| a BOM line's raw material is short for this order (reserved-for-other-order stock does not count) | **Waiting for Raw Material** | **Request RM**, or **Request (2)** when the order also has trade items |
| this order's own RM is in stock for a BOM line | **RM Ready — Make Subcontract PO** | the **Create Subcontract PO (qty)** button; plus **Raise MR** if trade items are also on the order |
| plain trade items only | **New Order — Nothing Raised Yet** | **Raise MR** |
| Pick List submitted, draft DN saved | **To Be Dispatched (Draft)** | **Submit DN to Dispatch** |
| DN submitted, not invoiced | **Dispatched — Create Invoice** | Create Sales Invoice |
| Sales Invoice saved as draft | **Delivered (Draft) — Submit Invoice** | **Submit Invoice** (secondary: "Submit Invoice (Draft)") |
| Sales Invoice submitted for everything | **Completed** | — |
| receipt of the SOLD item arrived | **Stock Arrived — Create Pick List** | Create Pick List |

The "RM Ready — Make Subcontract PO" note under the pill is hidden when the
stage itself already says it (`rm_ready_stage`). "N Still Short" is now
"**N Pending — Not Picked Yet**": it is ordered qty not yet picked or
dispatched, not a confirmed shortage.

### "Needs Invoice" is judged on quantity, never on the two percentages

`per_delivered` is by qty and `per_billed` is by amount, so comparing them
is wrong whenever lines have different values: SAL-ORD-2026-00147 had one
line (Item 2 × 30) delivered on DN-26-00036 and fully invoiced on
SINV-26-00033 — 29% delivered by qty, 19% billed by amount — and the row
still showed "+ Needs Invoice", "Create Sales Invoice (Delivered Qty)" and
"Dispatched 29% · Invoiced 19%". Every billing decision (`_needs_invoice`:
the secondary action, the `need_to_bill` stage, Completed) and the Delivery
chip now use `needs_invoice_qty` = Σ(delivered_qty − billed_amt / rate) per
line. "N Pending — Not Picked Yet" also subtracts draft Pick List qty
(`soi.picked_qty` only moves on submit).

### One fulfillment route: Pick List → Delivery Note → Sales Invoice

A Sales Invoice with Update Stock is not used for Sales Orders:
`guard_so_fulfillment_route_lock` (SI before_submit) refuses one that
carries a `sales_order`, the widget's "locked to DN / SI" banner is
commented out, and the tracker's invoice action on an order with submitted
Pick Lists opens **Create Delivery Note** instead of an Update Stock invoice.
The old two-route code is kept commented. (No order uses Direct Bill /
`skip_delivery_note`, and no Update Stock invoice exists against an SO.)
Last Activity words follow the same flow: DN submit = "Dispatched",
SI submit = "Invoiced — Delivered".

### The Request prompt (`action_type: "request"`)

"Request RM" / "Request (2)" / "Raise MR" (and the legacy `make_mr`) open
`of_show_request_prompt` — it no longer opens the Subcontract PO picker.
`get_so_request_options` reads the Sales Order's own
`get_item_stock_details_bulk` and returns two lists: **rm** (each raw
material's "To Request", combined across the BOM lines that need it) and
**fg** (trade lines' To Make/Buy less anything already on PO/MR). Step 1 asks
**Raw Material (RM) · n** or **Trade Items (MR) · n** (skipped when only one
has records); step 2 lists exactly those records, ticked, qty editable up to
what is short, and creates one draft Material Request (RM rows carry
purpose Raw Material). Nothing to request → a plain "Nothing to request".

### Search in item lists (`public/js/item_search.js`)

Every window that lists items (an Item / Raw Material / Finished Good column, from 2 lines) gets a "Search item code or
name" box above the list. It is loaded on every page and finds the tables itself: a new window needs nothing. From 6 lines the same box is
on the item lists of a page (`AREAS`): the items of an opened PO / MR / Receipt / Invoice / Embroidery row, a BOM item's raw
materials (here and on the Sales Order form), and the opened rows of the Embroidery and Jobber Trackers.

- It only hides lines on the screen. Ticks, quantities and what is created stay as they are; "Showing 3 of 40. Hidden items
  stay as they are." says so. While searching, the tick box in the table head ticks only the lines on the screen.
- A window with its own search box is left alone. Rows joined by a merged cell count as one line.
- Frappe's editable table in a window (Make / Break Kit, Create Embroidery Transfer, Receive from Embroidery, POS request
  Review / Send to store): the box from 2 to 19 lines; from 20 Frappe shows its own search row. A line without an item yet is
  not hidden.
- **Items table of a form** (Sales Order, Material Request, Purchase Order, Delivery Note, Sales Invoice; `form_search`): the
  same box from 6 lines. The table is given the matching lines only, across its pages; the document keeps every line and is not
  marked unsaved. Adding a line ends the search; while searching, lines can't be dragged and Delete All is hidden.
- **Search box of a tab:** Sales Tracker, Pending DN / SI, Finance (sales and purchase invoices) and Logistics also find a
  document by its items (`_search_or_item`): every word on the document's own fields, or every word on one item line.
- Lists that are not a table: give the `<ul>` the class `dacs-item-list`.

`stage_key` values are used for filtering (stage tiles, `stage_filter`) and
must stay stable; `stage_label` is free text rendered as-is and safe to
reword without touching any client-side logic.

## ERPNext Close / Hold: Closed = Completed, On Hold = a label

The standard **Close** and **Hold** on Sales Order / Purchase Order (Close on Purchase Receipt, Hold Invoice on
Purchase Invoice) are used as they are — no extra counts or filters were built for them.

- **Closed counts as Completed everywhere.** A Closed Sales Order gets the `completed` stage labelled **Closed**
  (lock icon, no action, no secondary billing action, RM-ready / ready-to-ship indicators cleared), so every filter,
  count and the Pending DN/SI "All" scope treat it as done; the "Open" scope SQL already leaves Closed out. PO table
  filters Not / Partly received / billed leave a Closed PO out; the receipt filter "Completed" includes Closed.
- **On Hold is shown, not acted on.** A held Sales Order gets stage `on_hold` (amber **On Hold**, no action, no
  secondary action, indicators cleared) and is not counted as an open order or in any stage count; it stays in the
  lists (ERPNext refuses to deliver / bill a held order anyway). `of_doc_status` paints "On Hold" amber on every
  document table (PO, receipts, SCO…).
- **Held Purchase Invoice** (`on_hold`): Finance › Supplier / Jobber Payables shows an amber **On Hold** (until the
  release date) under its status and no **Pay** button; it still counts in what is owed.
- **Reports:** Order Fulfilment shows stage / on-time **On Hold** (not Overdue, not in the on-time %), Closed as
  before; PO & Vendor Performance shows **⏸ On Hold** instead of Overdue; Inward Register has a **Closed** status
  and its **Completed** filter includes Closed receipts.

## Who can edit a draft Sales Order in each workflow state

The Sales Order Workflow (`order_flow_api.setup_sales_order_workflow`) makes a draft read-only for everyone except
the state's "Only Allow Edit For" roles — Write permission on Sales Order is not enough. A state has one role per
row, but Frappe's form reads every row of a state (`frappe.workflow.get_document_state_roles`), so a second row for
the same state adds a role:

| State | Edit |
|---|---|
| Draft, Rejected | All |
| Pending Merchandiser Approval | Merchandiser User, **Admin**, **Sales Order Final Approver**, Operations Manager (docs/operations-manager.md) |
| Pending Final Approval | **Admin**, **Sales Order Final Approver** |
| Approved (submitted) | System Manager |

Sales Order Final Approver is the role kept on exactly the users of Admin Settings › Sales Order Final Approval
(`order_flow_permissions.sync_sales_order_final_approver_role`). The rows are added by
`patches/so_final_approval_edit_admin.py` (Pending Final Approval: System Manager → Admin; every System Manager user
also holds Admin) and `patches/so_pending_states_edit_rows.py` (the extra rows, after the existing ones). Neither
rebuilds the workflow, so a site's own transitions stay; approving is unchanged. Editing still needs Write on Sales
Order from a real role.

**A browser keeps the old rule** until its cache is cleared: the form's workflow comes with the Sales Order DocType,
which the browser keeps until the DocType itself changes. After such a change each user clicks their picture ›
**Reload** (or reloads twice within 5 seconds).

## Final Approve: one dialog (items & prices, BOM check, customer details)

Final approval of **one** order is one dialog, the same on the **Sales Order form** (workflow Approve at Pending Final
Approval, `WorkflowOverride.show_actions`) and on the **Order Flow page** (SO Approvals › Final Approve,
`handle_final_approval`): `dacs_final_approve_dialog` in `public/js/workflow.js` (loaded on every desk page;
`hooks.py` › `app_include_js` version bumped when it changes). It shows:

- the order's lines — item, qty, **Price List Rate (editable**; a discount shows under it as "less N% discount"),
  Rate, **Last bill**, Amount, **BOM → Subcontract PO** or **Normal item** — with Net / Grand Total. Above them
  "**Rate vs last bill:** N ▼ below last · N ▲ above last …" with **Compare rates**; the Last bill column is the last
  billed rate to this customer, its date, this line against it and **All dates** (the item's history) — both follow
  the Price List Rates typed here, and both are left out for a user who may not see the customer rates
  (Admin Settings › Sales Order role list; docs/item-rate-history.md › "In the Sales Order approval dialogs");
- the tick "I have checked which rows have a BOM (Subcontract PO) and which are normal items" (required);
- the customer's details (`wf_customer_verify_fields`, the same fields as Verify Customer Details below) and the skip
  comment.

**Update & Final Approve** (or **Skip & Approve** with a comment) runs, in this order: changed prices saved
(`so_price_edit.save_price_lines`), then the same calls as before — `save_and_approve_sales_order` (customer
details) or `approve_sales_order_with_comment`. A step that is refused stops the rest and shows its message; prices
already saved stay saved (the dialog closes and the screen reloads the order).

**Prices.** Only the Price List Rate can be changed — the rule everywhere: Rate stays read-only, the price is changed
through the Price List Rate (docs/rate-read-only.md); each line keeps its own discount and margin. A changed line's
Rate is cleared and ERPNext's own calculation on save sets it from the Price List Rate, the discount % and any margin,
then the taxes, the bill discount and the totals — the same result as the form (checked line and totals). A line
discounted by an amount keeps that amount (Rate = Price List Rate − discount amount). Only an admin or a user in Admin
Settings › Sales Order Final Approval, only on a draft in Pending Merchandiser / Final Approval, and only if the order
was not changed since the dialog opened (`modified`). A comment on the order records how many lines changed and who
changed them.

**Totals while typing.** The items table ends in a **Total · N** row (qty, amount). As a Price List Rate is typed, the
line's Rate / Amount, the Amount total and the **Net Total / Grand Total** under the table change at once — first an
estimate scaled from the line amounts, then ERPNext's own figures from `so_price_edit.preview_price_totals` (250 ms
after the last key): the same calculation and GST slab as the save below, on the order in memory — nothing is saved.

**GST slab** (docs/item-taxes.md: e.g. 5% below ₹2,501, 18% from it): as the form does when a price changes
(erpnext `transaction.js`, the rate trigger → `get_item_tax_template`), the save first works the new net rate out
without the save's template check (`so_price_edit._recalc_rates`, a `calculate_taxes_and_totals` subclass whose
`validate_item_tax_template` does nothing), sets each changed line's template from that net rate with ERPNext's
`get_item_tax_template` (`_set_tax_templates`), then saves — so no "Item Tax template updated" alert, like a save on the form. Checked
In-State (CGST + SGST) and Out-State (IGST): ₹400 → ₹3,000 / ₹2,600 → 18%, taxes and totals identical to ERPNext's
own save. With a **bill discount on Grand Total** near the slab ERPNext's save checks the slab before and after the
discount and shows that alert itself — on the form too; the line still ends on the right template and GST.

Bulk Final Approve (BOM check below, then approve) and Reject are separate and show no rate comparison; the
merchandiser approval (Verify Customer Details, below) has the "Rate vs last bill" line but no lines table.

## Final approval: BOM rows vs normal rows

Before a Sales Order's **final** approval, `dacs_confirm_bom_split` (public/js/workflow.js,
loaded on every desk page) shows every row split into two groups:

- **Has a BOM** (`bom_no`): goes to a Subcontract PO;
- **No BOM:** a normal item.

"Final Approve" stays disabled until the approver ticks "I have checked which rows
have a BOM…". After final approval a row can't change group, so a wrong row is
corrected on the order first.

- As its own dialog it runs on **Bulk Final Approve** (all selected orders in one dialog). The final approval of
  one order (form or Order Flow page) has the same check inside the one-step Final Approve dialog above.
- Data comes from `order_flow_api.get_bom_split`, which returns only orders the user
  may read.

## Verify Customer Details (the approval dialog)

`show_verification_dialog` in `order_flow.js`, and a **near-identical
duplicate** in `public/js/workflow.js` (triggered from the Sales Order
form's own workflow-action buttons via the `WorkflowOverride` class; its fields are
`wf_customer_verify_fields`, also used by the one-step Final Approve dialog) — both
call the same server methods and must be kept in sync when either changes. Final
approval of one order uses the one-step Final Approve dialog instead (above).

Backed by `verify_customer_details(sales_order)` in `order_flow_api.py`.

**GST number and billing address.** An order takes its GSTIN and GST Category from the billing address, not from the customer.
All three windows ask `check_billing_gst` first (`wf_check_billing_gst` in `workflow.js`, before anything is saved) when the
customer has a GSTIN and the address does not give one (`_billing_gst_check`):

| Billing address | What happens |
|---|---|
| none, order's Place of Supply in the GSTIN's state | the order takes GSTIN and category from the customer; an alert reminds of the address |
| none, another state | stopped: the address must be chosen (it decides CGST + SGST or IGST) |
| this customer's own, same state, no GSTIN | the customer's GSTIN is put in the address (with a comment on it), and the order takes it |
| another state's or shared, no GSTIN | asks; Yes approves the order as Unregistered |

Approving with a comment (Skip & Approve) does not check this.

- Under the notice, both copies show "**Rate vs last bill:** … **Compare rates**" (`dacs_rate_compare`, filled
  after the dialog opens; nothing for a user who may not see the customer rates — Merchandiser Users and the
  Operations Manager only when picked in Admin Settings › Sales Order › Customer Rates — Allowed Roles). docs/item-rate-history.md › "In the Sales Order approval dialogs".

- **Billing/Shipping Address** are real `Address` Link fields (not flat
  Data fields), scoped to this Sales Order only — picking or creating an
  address here writes to `so.customer_address` /
  `so.shipping_address_name`, **never** to the Customer's own
  `customer_primary_address`. (Earlier behavior *did* write to the
  Customer master, so picking an address for one order silently changed
  the default for every other order against the same customer — this was
  deliberately narrowed.)
- Each address field has a **live preview** underneath it — a read-only
  "Small Text" field (matching how Sales Order's own form shows
  `address_display`, so it renders inside the same boxed
  `like-disabled-input` control), refreshed via
  `frappe.contacts.doctype.address.address.get_address_display` on
  `onchange`.
- **"Create a New Address"** from either field auto-fills and locks
  **Link Document Type / Link Name** to this Customer. There is no
  first-class Frappe hook for this from a plain `frappe.ui.Dialog` (the
  standard mechanism, `frappe.dynamic_link` + `cur_frm`, only works from an
  actual document Form) — instead, `of_enable_new_address_customer_prefill`
  /`wf_enable_new_address_customer_prefill` temporarily patch
  `frappe.ui.form.make_quick_entry` for exactly the lifetime of this one
  dialog (restored on `dialog.onhide`), intercepting only an `Address`
  quick-entry.
- The notice banner shows the customer as a clickable link to the Customer
  record, `CustomerName (ID)`, with the primary contact's name in `()` —
  same `of_customer_display` concept as the list tabs.
- "Bypass" was renamed to "Skip" everywhere in this dialog (field label,
  button label, placeholder text) per an explicit request that the word
  read badly to merchandisers; the internal fieldname `bypass_comment` was
  also renamed to `skip_comment`.
- There is **no "Approval Settings > Skip Delivery Note (Direct Billing)"
  checkbox**. Approval is a customer-verification step; how the order
  eventually ships or bills is not decided here. The `skip_delivery_note`
  field still exists on the Sales Order (hidden on the form by property
  setter) and everything downstream still honours it — the "Direct Bill"
  chip on the tracker row, and the Sales Invoice's own delivery-note check
  in `custom_script.py`. Both copies of the dialog also stop **sending**
  the argument, which matters: `save_and_approve_sales_order` /
  `approve_sales_order_with_comment` only write the field
  `if skip_delivery_note is not None`, so an order that already carries the
  flag keeps it through approval instead of being silently reset by a
  checkbox that is no longer on screen.

## Cross-order stock conflicts ("Picked (Others)")

When one order's available stock (or a raw material's) gets claimed by a
*different* order's Pick List, that's surfaced directly — `picked_for_others_qty`
/ `draft_qty_for_others` / `conflict_details` in `get_item_stock_details_bulk`,
rendered as the "Picked (Others)" column on the Item Stock & Action Plan
widget with a "View" button naming the specific conflicting order and
customer. This already works for any item, generically — it isn't specific
to subcontracted finished goods.

`public/js/pick_list.js` adds the other half of this: reducing a Pick List
row's **Picked Qty** below what it was allocated shows a toast naming
exactly how much is being left for other Sales Orders to claim from the
same warehouse — purely informational, never blocks the edit.

## The embedded Item Stock & Action Plan row always re-fetches on expand

Each Sales Tracker row can be expanded (`toggle_so_details`) to show that
order's own "Item Stock & Action Plan" widget (the same one the Sales Order
form itself renders — see `so-rm-po-subcontracting-flow.md`) inline, without
navigating away. `toggle_so_details` used to reuse whatever was already
sitting in that row's container once it had been loaded once, only
re-fetching the first time a row was expanded — so raising a Purchase
Order/Material Request/Pick List from one of the widget's own Next Action
buttons (which opens or navigates to a separate document, outside this
page's own refresh cycle entirely) left the row showing a stale snapshot
if the user simply collapsed and re-expanded it afterward, with no true
full-page reload in between. `toggle_so_details` now always calls
`load_so_details` on expand — dropping the Sales Order from
`frappe.model`'s client-side cache first (`remove_from_locals`) so
`frappe.model.with_doc` is forced into a real `getdoc` call, not whatever
was already cached from before. `generate_stock_overview_table` itself
already re-fetches its own stock/procurement data fresh on every call, so
this was the one missing piece.

Separately, `paint()` fully replaces each tab's panel HTML on every
`refresh()` — so any row expanded before a refresh (the window-focus
listener in the constructor, or `on_page_show` on returning to this page
from elsewhere) collapses and is torn down, and next gets rebuilt from
scratch on its next expand. Only the same-row collapse/re-expand case
above was ever actually stale.

## An explicit tab role never gets silently overridden by doctype access

`can_view_tab(tab, user)` in `order_flow_permissions.py` had a second gate
beyond the tab's own role list: `TAB_DOCTYPES` (e.g. `"billing": ["Sales
Invoice"]`), which required the user to also have doctype-level read access
to at least one of those doctypes — checked *before* the role list, so it
could return `False` even for a role explicitly named in
`of_tab_billing_roles`. Confirmed live: adding `Merchandiser User` to
`of_tab_billing_roles` still hid the tab, because that role has no Custom
DocPerm grant on Sales Invoice at all (correct, per the business's own
permission matrix — a Merchandiser doesn't touch Sales Invoice directly).
The admin had no way to know the field they'd just set wasn't actually
deciding anything.

Fixed: an explicit, non-empty role list is now authoritative on its own —
`TAB_DOCTYPES` only applies to the *unconfigured* fallback (a tab with no
role list configured falls back to "everyone who can read the underlying
doctype", not literally everyone, same as before). Naming a role in Admin
Settings is a deliberate decision and must not be second-guessed by a
separate, invisible permission check.

The same investigation found two more places with the identical root cause
— an automated "sync" silently overwriting a deliberate admin choice — both
reachable from the "Sync DAC Matrix" action on the Roles & Permissions page
(`sync_dac_matrix_and_users` in `roles_and_permissions_api.py`):
`order_flow_permissions.sync_admin_settings_tab_roles()` used to `.set(field,
[])` and fully rebuild each `of_tab_*_roles` list from doctype access alone
(so a role like Merchandiser User on `of_tab_billing_roles` would vanish
again the next time anyone clicked that button), and
`dac_permission_matrix.sync_workspace_roles()` did the same
`doc.set("roles", [...])` full replace on dashboard Workspaces. Both are now
additive merges, and the user-Role-Profile step of `sync_dac_matrix_and_users`
now calls `apply_dac_matrix_assignments()` (the same additive path the "DAC
Matrix" dialog itself uses) instead of its own separate
`update_user_role_profiles(user, [proposed])`, which was a hard replace that
could silently drop a second Role Profile someone else had added for another
responsibility.

## POS documents: hidden unless "Show POS documents" is ticked

POS sales and store stock requests belong to the POS screens, not to the order dashboard.
So, for everyone, by default:
- Finance › Receivables leaves out POS Sales Invoices (`si.is_pos = 1`);
- Logistics leaves out POS Sales Invoices;
- Sales Tracker › Material Requests leaves out stores' stock requests
  (`mr.custom_is_pos_request = 1`).

The toolbar switch **"Show POS documents"** brings them back. Any dashboard user sees it,
but only on those three views (Finance › Receivables, Logistics, Sales Tracker › Material
Requests), where it changes something (`update_show_pos_visibility`). The choice is kept per user (user default `of_show_pos`,
`order_flow_permissions.set_show_pos_docs`, returned as `show_pos_docs` by
`get_order_flow_permissions`). `order_flow_api._hide_pos(clause)` adds a condition only
while the switch is off. Other tabs are built from Sales Orders, Purchase Orders or Bins,
so POS documents never appear there.

## Merchandiser: own orders, or with their customers' orders

**Picking a customer on a Sales Order (MOM 8 Oct 2026):** in the Customer field of a new or
draft Sales Order a scoped merchandiser can pick **any enabled customer**, including another
merchandiser's — the field's search, filling the customer's details (`get_party_details`)
and saving the draft are let through (`custom_script.picking_customer_for_sales_order`,
used by `get_customer_permission_query_conditions` and `has_customer_permission`). The
Customer list, opening another merchandiser's customer, and the dashboards stay limited
(below). Once the order is saved they can open that customer, because it is now a
customer of an order they raised.

On the Order Flow dashboard, a scoped Merchandiser User sees, on every tab:
- the Sales Orders **they created** (`so.owner`) or **approved as merchandiser** (the
  workflow's "Pending Final Approval" comment is theirs — an unassigned customer's order
  they approved used to vanish from their view the moment it moved on), and the documents
  of those orders;
- **with "Show my customers' orders" ticked — the default** (filter bar, next to the
  search box; shown only to them), also the orders of customers assigned to them
  (Customer › Merchandiser User), whoever created them. Unticking narrows back to the
  orders above.

Details:
- One condition, `order_flow_api._merch_scope_so()`, is used by Approvals, Tracker,
  Pick Lists, Purchase Flow, Job Work, Finance, Billing, Material Requests and
  Embroidery. Logistics uses the same rule on the invoice (its own or its order's
  creator).
- The choice is kept per user (user default `of_show_my_customers_v2`, on unless it is
  "0"; `order_flow_permissions.set_show_my_customers`), so every tab and every reload
  follows it. A new key because the old `of_show_my_customers` was off by default, and
  its stored "0"s would have kept users off without them choosing it.
- **Exception, Approvals › Merchandiser Unassigned Orders:** every order of a customer
  with no merchandiser yet, while it can still be approved and claimed (Draft /
  Pending Merchandiser Approval). It shows whoever created it and whatever the switch
  says, so any merchandiser can approve it and claim the customer.
  `get_pending_approvals` adds it to `_merch_scope_so`. Others' unassigned orders at
  Rejected or Pending Final Approval don't come along.
- Elsewhere, orders of unassigned customers (not created by them), or where they are
  only the Lead Owner, don't appear on the dashboard.
- **Other Merchandisers' Orders** (Approvals): orders they created for a customer that
  belongs to another merchandiser, waiting on that merchandiser. View only.
- **4. Waiting for Final Approval** (Approvals, for a viewer who can't final-approve):
  their orders the merchandiser has approved, now at Pending Final Approval, to follow
  until the final approver acts. View only.
  - Final approvers keep "4. Pending Final SO Approval" with Approve / Reject / Bulk
    instead. Rejected is "5." for everyone.
  - The sub-tab goes with "Pending Approval" in the tab sheet (`of_subtab_ok`); it has
    no column of its own. Their right to open orders elsewhere (Sales Order list,
  links) is unchanged; the permission rule above still applies there.

## Merchandiser User on Pick List, Purchase Order, Subcontracting Order

The sheet gives them:

- **Pick List:** V E S (view, edit, submit);
- **Purchase Order and Subcontracting Order:** V only, with no create, edit or
  submit. For Purchase Order, only **subcontracted** POs (`is_subcontracted = 1`):
  the ones behind their orders' Subcontracting Orders. Plain purchase POs stay
  hidden even when linked to their order.

The permission hooks limit these to the documents of the Sales Orders they may see:

- their customers' orders, **orders whose customer has no merchandiser assigned**
  (`custom_merchandiser_user` empty), orders they raised, and orders they are Lead
  Owner of. Only another merchandiser's customers' orders are hidden. The same rule
  is used by the Sales Order list and open check, and the Sales Order-linked
  documents (`_visible_sales_order_clause`). The Order Flow dashboard is narrower
  (see "Merchandiser: own orders, or with their customers' orders" below);
- plus documents they created themselves.

How each document reaches its order:

- **Pick List** and **Purchase Order:** their rows' `sales_order`
  (`custom_script._so_linked_query_conditions` / `_so_linked_has_permission`).
  `_so_linked_has_permission` reads the right child table: `locations` on a Pick
  List. Reading `items` there found no order, which refused every Pick List a
  merchandiser hadn't created.
- **Subcontracting Order:** through its `purchase_order`'s rows
  (`get_subcontracting_order_permission_query_conditions` /
  `has_subcontracting_order_permission`).
- **Stock Entry** (sheet: VES, so they send raw material to the jobber from their SCOs):
  only the jobber transfers of their orders, i.e. entries
  whose `subcontracting_order` (via its Purchase Order) or `purchase_order` belongs
  to a Sales Order they may see, plus entries they made themselves
  (`get_stock_entry_merchandiser_conditions` /
  `has_stock_entry_merchandiser_permission`, alongside the POS store scope hooks).
  Every other Stock Entry stays hidden.

## Merchandiser scoping now covers every tab that can show it

`is_scoped_to_own_customers(tab)` (order_flow_permissions.py) used to only be
called from Tracker. It's now called from Purchase, Job Work, Accounts, and
Billing too (Approval has its own separate, deliberately different
mechanism — see below), so a Merchandiser User sees only the Purchase
Orders/Material Requests/Receipts/Embroidery Work Orders/Invoices tied to
their own Sales Orders, the same way Tracker already scoped Sales Orders
themselves.

**Who is scoped: anyone holding Merchandiser User, except admins.** (Operations Manager is a separate role and sees every customer's orders —
`docs/operations-manager.md`.)

**Merchandiser filter** (`merch_filter_allowed` in order_flow.js): final approvers and admins (System
Manager / Super Admin / Admin) on SO Approvals and Sales Tracker; every other user on Sales Tracker only,
except a scoped Merchandiser User (`perms.scoped_merchandiser`) — their list holds only their own
customers' orders, so picking another merchandiser would just empty it. Not on SO Approvals for the rest:
its sub-tabs already split orders by merchandiser. The filter only narrows; the server applies each
user's own limits first, so it never shows an order the user couldn't see without it. This was
once narrower — any OTHER role that also granted the tab (or, for the Desk
hooks, read on the doctype) switched scoping off, on the reasoning that a
combined operational role needs company-wide visibility. In practice that
exemption cancelled the scoping for every real merchandiser, because the
roles one must hold to do the job at all grant those doctypes too: `Sales
User`, `DAC CRM`, and even the peer role `Junior Merchandiser` all appear in
`get_doctype_roles("Sales Order", "read")`. Confirmed live before the change:
the site's one fully-set-up merchandiser saw **all 28** Sales Orders, while
the four with no extra role saw none. A genuine operational user who must
see everything is given an admin role (`ADMIN_ROLES`), which is still exempt.

**What "their own" means: the customer is theirs, OR they raised it.**
Both halves are applied everywhere — `(cust.custom_merchandiser_user = me OR
so.owner = me)` in the dashboard queries, and the same pair in
`get_sales_order_permission_query_conditions` /
`has_sales_order_permission`. The owner half is what makes the combined-role
exemption unnecessary: the bug it originally existed to dodge was a
merchandiser being denied a Sales Order **they had just created** for a
customer assigned to someone else. `get_customer_permission_query_conditions`
matches it (their customers, plus any customer they have raised an order
for), so the Customer link on their own order stays readable. The Logistics
tab's row is a Sales Invoice with no Sales Order in the query, so it uses
`si.owner` for that half.

Verified live after the change: the combined-role merchandiser goes from 28
of 28 Sales Orders to **12** (9 through assigned customers, 5 self-created,
2 overlapping) with **none of their own orders hidden**; Administrator still
sees all 28; every tab query runs under scoping.

**How the SQL scoping actually works, since most of these are aggregated,
not one-row-per-Sales-Order queries.** Purchase/Job Work/the Purchase-Invoice
half of Accounts are `GROUP BY <document>` queries joining an item table up
through Sales Order to Customer (a single PO can carry lines for several
Sales Orders/customers, rolled up via `GROUP_CONCAT`). Adding
`cust.custom_merchandiser_user = %(merch_scope)s` to the WHERE clause does
double duty on these: a document with **no** line belonging to one of the
merchandiser's customers disappears entirely (every joined row gets filtered
before `GROUP BY` can produce one), and a document that **does** have some
matching lines still shows, but its `GROUP_CONCAT`/`SUM` columns roll up only
the matching lines — the merchandiser sees their own portion of a
company-wide PO, not the whole thing. The Sales Invoice half of Accounts
needed no such nuance — a Sales Invoice belongs to exactly one Customer
(`si.customer`), so the same condition is an unambiguous per-row filter
there. Every query that reuses one of these condition lists for a separate
aggregate (`pending_mrs`, both `po_agg`s, `active_ewos`,
`_purchase_invoice_agg`) needed its own `LEFT JOIN tabCustomer cust` added
too — several of them didn't have one before, since nothing had ever
filtered on `cust` there.

**Billing's own scoping decision, not Tracker's.** `get_billing_flow` reuses
Tracker's `_get_tracker_rows` query wholesale, which used to hard-code
`is_scoped_to_own_customers("tracker")` regardless of which tab actually
called it — so a merchandiser's Billing-tab visibility was silently decided
by `of_tab_tracker_roles`, not `of_tab_billing_roles`. `_get_tracker_rows`
now takes a `tab` parameter (defaulting to `"tracker"`) and
`get_billing_flow` passes `tab="billing"`, so each tab's own role
configuration governs its own scoping — they can legitimately disagree (a
user with Merchandiser User + Accounts Executive might be broadly visible on
Billing but scoped on Tracker, if Accounts Executive is only configured on
`of_tab_billing_roles`).

**The "All" role defeated scoping wherever it appeared.** `is_scoped_to_own_
customers` narrows a merchandiser only if none of their OTHER roles are also
configured on that tab — but `sync_admin_settings_tab_roles()` (see above)
can pull the universal `All` role into a tab's list as a byproduct of "roles
with read access to the underlying doctype," not as a deliberate "open this
to literally everyone" choice. Since every user holds `All`, it always
satisfied that "other role" check, silently un-scoping every merchandiser on
any tab where it showed up — confirmed live on `of_tab_accounts_roles`.
`All` is now excluded from that check.

**Not scoped, and can't meaningfully be:** Stock Tracker (`get_stock_
tracker`) is a company-wide, per-Item availability report with no Sales
Order or Customer in its query at all — "my customers' items" isn't a
coherent question to ask of it. Embroidery Transfers
(`get_embroidery_transfers`, `uniform_transfer_api.py`) queries `Uniform
Embroidery Transfer` directly, a doctype with no `sales_order` or `customer`
field whatsoever — a warehouse-to-warehouse stock move, structurally
decoupled from any order. Approval (`get_pending_approvals`) keeps its own
existing, intentionally different rule (`is_merchandiser_user()`, not
`is_scoped_to_own_customers` — also matches customers with **no**
merchandiser assigned yet, not just the viewer's own, so a merchandiser can
still claim and approve a brand-new customer's first order) — left as-is,
not unified into the others.

## SO Approvals: a fourth sub-tab for viewers who are neither the merchandiser nor a final approver

`approval_html` (client) buckets each row it gets back from `get_pending_
approvals` into a sub-tab purely client-side — the server has already
decided *which rows* a viewer may see; this bucketing only decides *which
sub-tab* each visible row lands in. Three kinds of viewer exist:

- A plain Merchandiser User — scoped server-side to the orders they created or
  approved, plus their customers' with "Show my customers' orders" on (the default;
  `get_pending_approvals` uses
  `_merch_scope_so`), and client-side to
  `o.custom_merchandiser_user === current_user` in the **Pending Approval**
  bucket.
- A final approver/admin (`this.perms.is_final_approver`) — sees every
  merchandiser-assigned order via "Merchandiser Queue (Track)" (same
  sub-tab, different label).
- Everyone else who can see this tab at all (`of_tab_approval_roles`) but is
  neither of the above — an operational role like Operation Team (Operation
  Manager Corporate, Store Operation Manager, Sales Manager, Accounts
  Manager/User). The server sends them every order unscoped; they land in a
  fourth bucket/sub-tab, **"Other Merchandisers' Orders"**, listing every
  merchandiser-assigned order not already covered by Pending Approval or
  Unassigned. It is deliberately **view-only** — the Actions column reads
  "View only — not your queue" instead of Approve/Reject buttons, since this
  cohort isn't the merchandiser and can't final-approve either.

**Client and server decide the bucket from the exact same call** —
`is_scoped_to_own_customers("approval")`, the one used everywhere else in
this file (see "Merchandiser scoping now covers every tab that can show it"
above). `get_order_flow_permissions()` exposes it to the client as
`approval_scoped_to_own_customers`, mirroring how
`tracker_scoped_to_own_customers` already works for Tracker, so the
button-hiding can never disagree with the rows the server actually returns.
Holding Merchandiser User is what scopes a viewer; admins are exempt. The
"Other Merchandisers' Orders" bucket therefore belongs to a viewer who is
neither scoped nor a final approver — an operational role with no
merchandiser scoping of its own.

Each row in the "Other Merchandisers' Orders" sub-tab also shows **"Created
by: `<name>`"** under the existing "Merchandiser: `<name>`" line — the point
of this sub-tab being visible at all is situational awareness ("who's this
customer's merchandiser, and who actually raised this particular order"),
and those two can differ (an admin creating an order on a merchandiser's
behalf, for example). `get_pending_approvals` joins `tabUser` on `so.owner`
to resolve that name (`creator_name`), the same way it already did for the
merchandiser.

**The same scoping applies outside this page, in Desk.**
`custom_script.py`'s `has_sales_order_permission` / `get_sales_order_
permission_query_conditions` / `has_customer_permission` / `get_customer_
permission_query_conditions` — the Frappe `has_permission` and
`permission_query_conditions` hooks for Sales Order and Customer, wired in
`hooks.py` — gate those doctypes for a merchandiser *anywhere* in Desk, not
just on this page. They share the rule through
`is_scoped_merchandiser_for_doctype(doctype, user)` in `order_flow_api.py`,
the Desk-side counterpart of `is_scoped_to_own_customers`, and apply the
same two halves: the customer is theirs, **or** they own the document.

That owner half is load-bearing, not a nicety: without it a merchandiser who
raised a Sales Order for a customer assigned to someone else was denied the
order **they had just created**. The Customer hook carries the matching
exception (their customers, plus any customer they have raised an order
for), so the customer link on their own order stays readable. (Both Customer
hooks are currently commented out in `hooks.py` — the scoping there is
written and ready, but not switched on.)

**Both hooks are required per doctype, and `has_permission` must mirror the
query exactly.** `permission_query_conditions` filters the list;
`has_permission` decides whether a document opens by URL. They drifted:
`has_sales_order_permission` only rejected when the customer had a
*different* merchandiser, so a customer with **none assigned** fell through
to "allowed". Confirmed live: all 16 Sales Orders correctly hidden from a
merchandiser's list were openable by pasting the link, every one of them for
that reason. It now returns exactly the query's two halves.

**Scoping a Sales Order alone leaks everything hanging off it.** A
merchandiser could not see another merchandiser's order but could open its
Pick List, Purchase Order, Material Request, Delivery Note, Invoice or
Receipt — by URL, or straight from those doctypes' own list views, which
carried no condition at all. `SO_LINKED_DOCTYPES` in `custom_script.py` maps
each of those to the child table and field naming its Sales Order, and
`_so_linked_query_conditions` / `_so_linked_has_permission` apply one rule
across all of them: **the document is visible when it is tied to an order
the user may see, or when they raised it themselves.** The linked-order test
is the same predicate as the Sales Order hook, so a document can never be
visible through an order the viewer cannot open. A document with no Sales
Order line at all (general stock procurement) is deliberately invisible to a
scoped merchandiser — it is not their work — while the owner half keeps them
able to open whatever they create.

The Pick Lists tab needed the same treatment in the dashboard
(`get_pick_list_flow`): its row IS the Pick List, not a Sales Order, so it
scopes through `Pick List Item.sales_order` plus `pl.owner`.

Verified live for the site's one scoped merchandiser — list counts, and zero
hidden records openable by URL on any of them:

| Doctype | Sees | Hidden | Hidden but URL-openable |
| --- | --- | --- | --- |
| Sales Order | 12 of 28 | 16 | **0** (was 16) |
| Pick List | 16 of 46 | 30 | 0 |
| Purchase Order | 11 of 31 | 20 | 0 |
| Material Request | 8 of 17 | 9 | 0 |
| Delivery Note | 1 of 12 | 11 | 0 |
| Sales Invoice | 0 of 10 | 10 | 0 |
| Purchase Receipt | 9 of 36 | 27 | 0 |

Administrator still sees all of each. Every dashboard tab runs under scoping
(Pick Lists tab 21 → 15), and creating a new Pick List / PO / MR / DN is
still permitted, since a new document's owner is the user raising it.

**A Sales Order's own creator may approve it at the merchandiser stage,
even for a customer whose merchandiser is someone else** — confirmed as a
deliberate business decision, for a user who places an order on a
merchandiser's behalf (e.g. an operational role, not the merchandiser
themselves). Fixing the two permission hooks above was necessary but not
sufficient: Frappe's own workflow engine independently refuses ANY
transition where the acting user is also the document's owner
(`has_approval_access` in `frappe/model/workflow.py`, "Self approval is not
allowed") unless that specific Workflow Transition row has
`allow_self_approval` set — regardless of role. `setup_sales_order_workflow`
now sets it on both the "Draft → Pending Merchandiser Approval" transition
(`approve_sales_orders` auto-submits a Draft through this transition, as
the same acting user, immediately before applying "Approve" — so without it
here too, a creator's approval attempt fails one step earlier than expected)
and the "Pending Merchandiser Approval → Pending Final Approval" ("Approve")
transitions. Deliberately **not** set on the separate "Pending Final
Approval → Approved" transitions — final approval still requires someone
other than the order's creator. Applied to an existing site via the
`allow_so_creator_self_approval` patch (`setup_sales_order_workflow(force=
True)` rebuilds the live Workflow document from these definitions).

Client-side, `approval_html`'s "Other Merchandisers' Orders" sub-tab shows
Approve/Reject buttons instead of "View only" for exactly the rows where
`o.owner === current_user` and the order hasn't already reached Pending
Final Approval (past the merchandiser stage this tab's Approve action
handles) — every other row in that sub-tab stays view-only.

## SO Approvals: a dedicated Rejected sub-tab, split by which stage rejected it

`get_pending_approvals` already included `workflow_state = 'Rejected'` in
its base query — those orders just had nowhere of their own to land.
`approval_html`'s client-side bucketing now checks `workflow_state ===
'Rejected'` FIRST, ahead of the Pending Final / Unassigned / Pending
Approval / Other Merchandisers' checks, so a rejected order always lands in
its own **Rejected Orders** sub-tab instead of being scattered across
whichever of the other four buckets its merchandiser-assignment would
otherwise have put it in.

- **Only appears when there's a reason to click it** — a rejected order
  actually exists right now, or the viewer already has the tab selected
  (`rejected_approvals.length > 0 || sub === 'rejected'`) — the same
  defensive pattern as the Draft/Submitted filter pills elsewhere on this
  dashboard, so the tab doesn't sit there permanently empty.
- **Numbered to fill the gap** left when "Pending Final SO Approval" isn't
  shown at all (a plain viewer never sees tab "4"): a non-final-approver
  sees an unbroken 1/2/3/4(Rejected); a final approver sees
  1/2/3/4/5(Rejected) instead of the Rejected tab jumping straight to "5"
  with nothing filling "4".

**A rejection is further tagged by WHICH stage rejected it** —
`rejected_stage`, `"merchandiser"` or `"final"` — since a Sales Order can be
rejected either at "Pending Merchandiser Approval" (or, rarely, straight
from "Draft") or at "Pending Final Approval", and both dead-end at the same
`workflow_state = 'Rejected'` with nothing else distinguishing them.

- `reject_sales_orders` now captures `state_before` right before applying
  the reject transition and writes a stage-specific comment label —
  `"Rejected at Final Approval"` when `state_before ==
  'Pending Final Approval'`, plain `"Rejected"` otherwise —
  `add_custom_workflow_comment`'s only record of which stage acted.
  `get_pending_approvals` derives `rejected_stage` per row straight from
  that same comment text (already fetched for the "Reason: …" line) rather
  than adding a new column: `"final"` when it contains `"Final Approval"`,
  `"merchandiser"` otherwise. A comment written before this distinction
  existed reads as plain `"Rejected by …"` and defaults to `"merchandiser"`
  — the correct guess for every rejection recorded before this shipped,
  since final-stage rejection is the less common path.
- Client-side, the Rejected Orders card header gets its own **All / By
  Merchandiser / At Final Approval** filter pills
  (`of_rejection_stage_pills`, same compact inline-in-header style as
  `of_docstatus_pills`, keyed on `rejected_stage` rather than docstatus so
  it's a separate function, not shoehorned into that one) — narrows
  `active_orders` client-side (`this.approval_rejected_stage_filter`, no
  extra sub-list of its own), plus a small colored chip under each row's
  status pill so the same distinction reads at a glance without opening the
  filter.
- **Fixed a real visibility bug found while building this**: a final
  approver's own server-side scoping clause only ever granted them extra
  visibility into `workflow_state = 'Pending Final Approval'` orders — not
  `'Rejected'` ones. The moment a final approver rejected an order (moving
  it Pending Final Approval → Rejected) for a customer that wasn't also
  their own, it vanished from their queue entirely — exactly the "final
  approval is rejected, not showing" report that surfaced this. Fixed by
  widening that clause to `workflow_state IN ('Pending Final Approval',
  'Rejected')`, the same "sees every merchandiser, company-wide" breadth a
  final approver already has for Pending Final Approval — a final approver
  now keeps seeing everything they (or anyone else) rejected, the same way
  they already track the whole company's final-approval queue.
- **No new server-side scoping needed for the sub-tab split itself** —
  every non-final-approver viewer already only receives the Rejected
  orders relevant to them (their own, or an unassigned customer's) via
  `get_pending_approvals`'s existing query; the stage split is purely a
  client-side reclassification of rows already present in the response.
- **Also fixed a latent bug surfaced while building this**: the Actions
  column's default branch always rendered both Approve and Reject buttons.
  For a row whose `workflow_state` is already `Rejected`, clicking Reject
  used to throw `frappe.throw("No valid transition found to reject Sales
  Order …")` — `setup_sales_order_workflow`'s only transition defined FROM
  `Rejected` goes to `Pending Merchandiser Approval` ("Submit for
  Merchandiser Approval"); there never was a `Rejected → Rejected`
  transition to fire. This bug already existed today (a rejected order
  assigned to you showed this same broken Reject button inside "Pending
  Approval"), but consolidating every rejected order into one tab makes it
  far more likely to be hit, so it's fixed as part of this change: the
  Reject button is hidden whenever `o.workflow_state === 'Rejected'`,
  leaving only Approve, with a tooltip clarifying it resubmits the order
  for merchandiser approval (`approve_sales_orders` already handles a
  `Rejected` `state_before` by applying "Submit for Merchandiser Approval"
  and then the resulting Approve transition, in one click).

## Action Required labels carry no document id

`Submit Pick List (STO-PICK-2026-00102)` wrapped to three lines in a column
that already has to fit a button — and the id was never the point of the
label, it was context. Every stage action that embedded one (`Submit Pick
List`, `Submit Receipt`, `Open Draft Invoice`, `Track PO`, `Track Job Work`,
`Track Embroidery`, `Order from MR`) now returns the plain verb as
`action_label` and the full sentence — id included — as a new
`action_hint`, which the client renders as the button's `title`. Nothing is
lost: the button already carries `target_doc`, so clicking still opens that
exact document, and hovering still names it. Labels that carry a **quantity**
rather than an id (`Create Pick List — 40 Still on Order`) keep it; a number
is short and changes what you'd decide.

## The Delivery column: Not Dispatched → To Be Dispatched → Dispatched → Delivered

One flow, one word per step (Sales Order → Delivery Note → Sales Invoice),
`of_status_chip`'s `delivered` context, which now also receives `per_billed`:

| State | Chip |
| --- | --- |
| nothing on a DN yet | Not Dispatched (Picking while a draft Pick List exists; Ready to Dispatch once picked) |
| DN saved, not submitted | **To Be Dispatched (Draft)** — links the draft DN |
| DN submitted | **✓ Dispatched** / **Dispatched 40%** |
| Sales Invoice for it saved as draft | **Delivered (Draft)** — links the draft invoice (the thing to submit) |
| Sales Invoice submitted (all dispatched qty invoiced) | **✓ Delivered** / **Delivered 40%** |

Procurement words (PO placed, Stock in, Job Work) no longer appear in this
column — they belong to Current Stage. Action Required agrees: a draft DN
gives "To Be Dispatched (Draft)" → **Submit DN to Dispatch**, opening
that DN instead of starting another one (confirmed live on
SAL-ORD-2026-00124, drafts DN-26-00035 / DN-26-00036).

**The percentage never rounds up to 100** (`of_pct_label`): 99.7 % shows as
**99.7 %**, not "100 %", so a nearly-complete order (e.g. 997 of 1000 delivered,
3 still to pick) is never mistaken for finished — the Delivery / Billing chips
disagreeing with the item plan's "3 Pending" was exactly this rounding. Only a
value that *would* round to 100 while still below it keeps one decimal; a whole
number stays whole.

**Delivery shows the ACTUAL forward figure; a return is separate.** ERPNext nets
a **Sales Return** back out of `per_delivered`, so an order that was fully
delivered and then had goods come back read as only partly delivered (and the
tracker wrongly re-prompted "Pick / Make Subcontract PO" for the returned qty —
e.g. SO 00213: 2 of 151 returned showed as "RM Ready — make 2"; SO 00410: all 11
returned showed "Pick 10 / 1"). The stage now works off **gross delivered =
`per_delivered` + `per_returned`** (`_compute_primary_stage_info`, `per_delivered_gross`):
an order whose shipped qty (kept + returned) covers the order is **Completed** —
labelled **"Delivered & Returned"** when returns drove it — and never prompts a
pick/deliver for the returned qty; a *partial* return only leaves the genuinely
never-shipped qty outstanding. The **Delivery column uses the gross figure** (so
SO 00213 reads **Delivered 100 %**, not 98.7 %), with a separate **"↩ N returned"**
marker beneath it and the Sales Return / Credit Note chips in Document Flow —
`per_billed` already excludes the Credit Note (a Credit Note is its own `is_return`
invoice), so Billing needs nothing. Orders with **no return are untouched** (a
tolerance that only forgives rounding when a return exists keeps a genuine 99.x %
order partial). `returned_qty` comes from submitted `is_return` Delivery Notes.
A **completed order (incl. Delivered & Returned) also drops its RM-ready action**
(`rm_ready_for_sco` cleared after the stage is computed), so the returned qty a
Sales Return pulled out of `delivered_qty` never re-surfaces as a secondary
"Make Subcontract PO (N)" in Action Required — Action Required reads only
"Completed".

## "Submit Pick List" opens the review table, not the Pick List form

The tracker's own `submit_pick_list` action (was `open_doc`) opens the same
review-and-submit table the Sales Order widget's "Pick Lists" button uses —
every draft pick on that order, each qty editable before it commits stock,
one Submit per Pick List. Redirecting to the Pick List form instead made the
single action the row is waiting on a navigation away from the queue, and
lost the short-pick edit that `update_and_submit_pick_list` exists to
support.

`show_so_picklists_modal` is exported on `window` for this (the dashboard
`frappe.require()`s `sales_order.js`, same as it already does for
`show_bulk_dn_si_modal`). The handler builds a mock frm off-screen first via
`load_so_details` — both that modal and the refresh it runs after a
successful submit read `cur_frm`, exactly as the widget's own buttons do
inside this page.

## A second DN can't duplicate what a draft DN already holds

`create_dn_or_si_from_pick_lists` netted off `Pick List Item.delivered_qty`,
which only moves on **submit** — so nothing in the mapping knew about a draft
built from the very same pick. Clicking the action twice produced two
identical drafts: confirmed live, DN-26-00035 and DN-26-00036 on
SAL-ORD-2026-00124, both 5 Nos of `Item 1 without BOM`, same `so_detail`,
same `pick_list_item`. Submitting both would have delivered 10 against a
5-qty pick.

The mapping now subtracts what draft documents already hold, before building
anything:

- **Delivery Note Item carries `pick_list_item`**, so DN drafts net per pick
  line. **Sales Invoice Item has no such field** (see the DN/SI row-lock
  note above) so Update-Stock SI drafts net by `so_detail`, which this
  function always sets on that route.
- Partly covered → only the remainder is mapped (verified: a draft holding
  13 of a 33 pick leaves exactly 20 on the next call).
- Fully covered → it refuses, naming the item, the qty and the documents:
  *"Every picked item is already on a draft Delivery Note for this order —
  creating another would deliver the same stock twice."*
- Nothing covered → unchanged.

**The duplicate is shown in the PROMPT, not as an error after the click.**
A server exception is the wrong place to learn this — by then the user has
already decided. `get_draft_dn_si_for_so` returns `draft_details` (the items
and quantities on each existing draft, not just its id, because an id alone
cannot answer "is what I am about to create the same as what I already
have?"), and `show_bulk_dn_si_modal` uses it three ways:

- each existing draft listed **with its contents** in the warning box;
- a red *"10 already on DN-26-00035, DN-26-00036"* flag on the affected row
  of the preview table itself;
- when **every** row is already covered for at least its full qty, a
  "This would be a duplicate Delivery Note" banner, and the primary button
  becomes **"Open DN-26-00035"** instead of Create — there is nothing left to
  create, so offering it would only lead to the server's refusal.

A partially-covered or mixed selection still offers Create (there is real
work in it) with the overlapping row flagged; the server nets the overlap off
when building. Verified across five cases: pure duplicate → Open; same item
but larger qty → Create; different item → Create; one duplicate row plus one
new → Create with the duplicate flagged; no drafts → unchanged.

The prompt and the server guard read the same query, so they cannot
disagree about what counts as a duplicate.

## Sales Tracker hides what Pending DN/SI hides

`need_to_bill` and `ready_to_deliver` are the two stages Pending DN/SI (the
"billing" tab, gated by Admin Settings' `of_tab_billing_roles`) exists to
show. Sales Tracker's `get_summary` (stage tiles) and `get_sales_tracker`
(the row list) both compute the very same stages via the shared
`_compute_stage_info`/`_get_tracker_rows` — so without an explicit check, a
user excluded from `of_tab_billing_roles` but included in
`of_tab_tracker_roles` could see every "still needs a DN/SI" order and
count through Sales Tracker, making the billing tab's own restriction
pointless. Both endpoints now call `can_view_tab("billing")` and, when
`False`: `get_summary` returns `need_to_bill`/`ready_to_deliver` as `None`
(not `0` — the client tells "nothing pending" apart from "hidden from you"
and renders a lock icon on those two tiles instead of a count) and
`get_sales_tracker` drops those orders' rows entirely, from every scope and
`stage_filter`. Every other stage tile/row is unaffected.

**Exception: a Merchandiser User** (`is_scoped_to_own_customers("tracker")`). Their
tracker holds only their own orders (see Merchandiser scoping), so they see those
orders at every stage, Ready for Delivery and Need to Bill included, counters too.
They still don't get the Pending DN/SI tab, which lists everyone's orders.

## Pending DN/SI includes orders whose billing is a *secondary* action

An order can need billing without billing being its **primary** stage: part
of it shipped on a Delivery Note while the rest is still being picked or
sourced, so its primary stage is `partially_delivered` and the unbilled
delivered qty rides along as `secondary_action` instead (see
`_compute_stage_info`).

`get_billing_flow` used to filter on the primary `stage_key` alone, which
dropped exactly that order from this queue — confirmed live: an 81.8%
delivered, 0% billed order with a submitted Delivery Note sitting ready to
invoice appeared nowhere on the tab. The filter now also admits any row
carrying a `secondary_action`: if `_compute_stage_info` decided there is a
billing action to take, this tab is where it belongs, whichever slot that
action ended up in.

## "RM tier" means raw material, not "missing a link"

`is_rm_tier` in `_EVENT_SQL` marks a document raised for a BOM **raw
material** rather than for the item the Sales Order sells. It drives the
separate "RM:" pipeline indicator and is deliberately kept out of stage
computation.

A missing `sales_order_item` link alone does NOT make something raw
material. ERPNext's own Material Request → Purchase Order mapping carries
`sales_order` through but not `sales_order_item`, so a PO for the order's
own sold item arrives with that link empty — confirmed live: a PO for "Item
1 without BOM" (an item with no BOM at all, so it can have no raw-material
tier) was reported on the tracker as "RM: 1 PO", and its real progress went
missing from the normal document flow.

The test is therefore whether the line is for an item this Sales Order
itself sells (for a subcontracted PO, matched on `fg_item` too). Only a line
that is neither linked to an SO line nor for a sold item is raw material —
**unless the row says so**: `custom_procurement_purpose = "Raw Material"`
(set by Request RM and carried MR → PO → PR) always makes it RM tier. An
order that sells Fabric blue as a plain line AND uses it as BOM raw
material (SAL-ORD-2026-00147) otherwise read its RM receipt as "Stock
Arrived (PL Needed) → Create Pick List".

## Submitting a Pick List asks what was picked

Submitting sets each line's `picked_qty` and reserves that stock, so the Pick
Lists tab's old bare "Submit Pick List X?" confirm silently committed the full
allocated qty even when less was physically picked.

`prompt_submit_pick_list` now lists the lines — item, warehouse, allocated qty
— with an editable **Picking now** figure per line, defaulted to the allocated
qty and capped at it. Lines are fetched by `get_pick_list_rows`, which returns
each child row's own `pick_list_item` name, and submitted through the same
`custom_script.update_and_submit_pick_list` the Sales Order widget uses.

Quantities can only be **reduced**. The input's cap is a convenience, not the
guard: `update_and_submit_pick_list` refuses an increase server-side and names
the item and its ceiling, so the rule holds however the call is made. A
submit with every line at 0 is refused too — that is a cancel, not a pick.

### A short pick sets picked_qty — it must NOT shrink the allocation

`Pick List Item` holds both figures: `qty`/`stock_qty` is what was allocated,
`picked_qty` ("Picked Qty (in Stock UOM)") is what was physically picked.
Picking 80 of an 88 line must record **88 allocated, 80 picked**, leaving the
8 short visible on the document itself.

`update_and_submit_pick_list` briefly did the opposite — it overwrote `qty`
down to 80, which destroyed the fact that 88 was ever asked for and made the
app auto-raise a second Pick List for the "missing" 8. `qty_means` now
separates the two actions explicitly:

- `"picked"` (default, used by every submit path) — sets `picked_qty`, leaves
  the allocation alone. Converted by `conversion_factor`, since `picked_qty`
  is in stock UOM.
- `"allocated"` — replaces `qty`/`stock_qty`, for correcting a draft that was
  built for the wrong quantity in the first place.

`scan_mode` must stay off. ERPNext's `validate_picked_items` fills `picked_qty`
from `stock_qty` **only when it is still 0**, so an explicitly-set short pick
survives submit untouched — whereas `scan_mode = 1` makes it *throw* on any
pick short of `stock_qty`, which is the opposite of what a short pick needs.

Delivery is then measured against what was **picked**, not allocated (see
`_calculate_pick_list_delivery_status`): an 88/80 line can only ever deliver
80, so keeping 88 as the denominator capped it at 90.9% and left the Pick List
permanently "Partly Delivered" with 8 forever "awaiting DN/SI".

Verified end to end: 5 picked against an 8-allocated line submits with
`qty = 8, picked_qty = 5`, the Sales Order line's `picked_qty` moves by 5, a
Delivery Note maps exactly 5, and the Pick List reaches 100% / Completed.
Asking for more than was allocated is refused by item name.

## Some events are keyed by the Purchase Order, not by their own doctype

`_EVENT_SQL` selects the **Purchase Order** as `name` for the job-work and
embroidery events (`ewo.purchase_order`, and the PO behind the Subcontracting
Order) — deliberately, because the PO is what this business manages the job
from. The doc-flow chips already relabel those as Purchase Order, and so does
the "Track Embroidery" action.

Last Activity did not: it linked `last_event_doc` (a PO name) using
`last_event` (the milestone's display doctype), producing
`/app/embroidery-work-order/PUR-ORD-2026-00109` — a dead link to a doctype
that never had that name. The Job Work variant was worse:
`/app/job-work-(subcontract)/…` is not even a real route.

`_EVENT_LINK_DOCTYPE` now records, for exactly those events, the doctype the
name actually belongs to, and the row carries `last_event_doc_doctype` for the
client to route by. The milestone WORDING is unchanged — "Embroidery work
started" is still the right thing to say; only the link target moves. Any new
event whose `name` is not a document of its own doctype must be added there.

## An undefined CSS variable fails silently — and invisibly

`--of-pink` was referenced by `.of-stage-btn--emb.is-active` and
`.of-tile--emb` but never defined in the `.of-page` palette. An undefined
custom property with no fallback makes the whole declaration invalid at
computed-value time, so `background: var(--of-pink)` resolved to transparent
rather than to the blue it was overriding — while the base `.is-active` rule's
`color: #fff` still applied. The Embroidery chip therefore rendered as a
completely blank pill (white label on the white card) whenever it was the
selected filter; only its literal `#c91a7d` border showed. `--of-yellow` had
the same defect on an icon colour.

Both are defined now, and the palette is worth checking whenever a colour is
added: every `var(--of-*)` in `order_flow.css` **and** in `order_flow.js`'s
inline styles must resolve against the `.of-page` block, since nothing warns
when one doesn't.

## Printing an Embroidery Work Order

Both Job Work embroidery sub-tabs (Full Piece and Panel) carry a print button
in their Action cell, beside whatever the row's own action is — a work order
can be printed at any stage, so printing never replaces Receive / Close /
Track. Both tables share one row builder, so the button is added once.

`of_print_ewo` uses the **same** doctype, print format, letterhead and
language arguments as the Purchase Order form's own linked-documents table
(`render_linked_docs_html`), so a work order prints identically wherever it is
printed from. That is duplication of a kind — if the print format is ever
renamed, both call sites must change together.

The handler calls `stopPropagation`: these rows are click-to-expand, and
without it printing would also toggle the row open. (The row's own click guard
already excludes `button`, so this is belt and braces.)

## "RM Ready — Make Subcontract PO": a card that is not a stage

Most filter cards map to a `stage_key`, and a stage is **exclusive** — a row
has exactly one. "raw material has arrived, so a Subcontracting PO can be
raised now" is not exclusive: an order can be sitting at any stage while that
is true (verified: the one order this fired on was at `in_embroidery`). So it
is a per-row boolean, `rm_ready_for_sco`, listed in `OF_FLAG_STAGES` on the
client and `_FLAG_FILTERS` on the server; `get_sales_tracker` matches those
against the row flag instead of `stage_key`, which would always return
nothing.

`_rm_ready_for_sco` computes it for every order on the page at once:

- Candidate lines are BOM lines on open orders with qty still undelivered,
  minus finished-good qty **already on a Subcontracting PO** (that part needs
  no new PO, and its raw material may already be at the jobber).
- "In stock" means the same thing as everywhere else in this app: this
  order's own raw material physically at VV Puram now (its reserved stock
  plus unclaimed stock — never another order's). A pending MR or PO does
  not count.

**Stock is allocated, not just compared.** `check_bom_raw_materials_in_stock`
documents that each call is an independent snapshot, so calling it once per
candidate would hand the same fabric to every order needing it and report "5
ready" off stock covering 2 — the same double-counting bug class this app has
hit repeatedly. Instead one working stock map is decremented as each candidate
claims it, so the count only ever promises stock that exists. Candidates are
taken earliest-delivery-first, then by name, so the result is stable between
loads rather than shuffling with row order.

The row also carries `rm_ready_fg_qty` / `rm_ready_items` and shows an inline
"RM Ready — Make SCO PO (qty)" note under its stage pill, so a filtered list
explains itself rather than looking arbitrary.

## The dashboard reuses the Sales Order widget's preview and picker

`sales_order.js` is already `frappe.require()`d on this page (that is how
`show_bulk_dn_si_modal` is reused), so create-from actions here use its
`so_show_mapped_doc_preview` and `so_pick_source_docs` rather than a second,
thinner implementation. The dashboard's own preview listed item/qty/warehouse
only; the shared one names the SOURCE document each line came from with its
date and status, the customer, and what the document is doing relative to
what was already raised.

**Before the preview:** `draft_guard.find_existing_drafts` runs the same check as
saving (`docs/draft-guard.md`). If a draft for the same source lines exists, the
"Draft already exists" dialog opens instead, with **Open Draft** when there is one.

**Choosing lines:** with more than one mapped line, the preview has a tick box per
line. Lines are grouped by Sales Order, with one box per order (customer, due date,
"overdue" in red, line count and qty), and a select-all box in the header.
- A bar shows what's selected (lines, orders, qty per UOM). The note and the
  button follow it: "Create Purchase Order (3 lines)", disabled when nothing is
  ticked.
- Unticked lines are dropped from the mapped draft before it opens.
- `focus_so` (Order Flow "Order from MR" passes the row's order; the Sales Order
  form passes itself): that order's lines start ticked and its group is listed
  first, tagged "this order". The others start unticked. Without `focus_so`,
  everything starts ticked.

`make_invoice_from_dn` carries a comma-joined list of Delivery Notes, so it
opens the picker (all ticked) when there is more than one — anything unticked
stays unbilled. Every other action here maps from a single source and needs
no such step. Both delegations are guarded by a `typeof` check so a load
failure degrades to the plain table instead of leaving the button dead.

## On Pending DN/SI, the billing action leads

Being *in* this queue isn't enough — the Action column has to offer the
action this queue is about. A partly-delivered order's primary action is
about the rest of the order (raise an MR, await stock) while its billing
need is the `secondary_action`, so rendering the primary action alone put
"Raise MR from SO" in the Action column while the invoice the tab exists for
had no button at all.

`billing_html` therefore leads with the billing action wherever one exists,
and shows the primary stage's action beneath it as "Also pending" — it is
real work, just not what this queue is for. The Stage cell keeps showing the
order's true stage ("Partially Delivered — Awaiting More Stock") plus a
"Needs Invoice" note, so the stage is never misrepresented to make the
action fit.

## A Pick List can be delivered by either route

`Pick List Item.delivered_qty` is only written by the **Delivery Note**
route. A **Sales Invoice with Update Stock** delivers the same Pick List
without touching its child rows at all — it updates the parent's
`per_delivered` / `delivery_status`, which
`_reconcile_pick_lists_for_sales_orders` keeps current for both routes.

So any "how much of this Pick List is still undelivered" figure must read
the parent, not just sum the rows. `get_pick_list_flow` takes whichever of
the two shows MORE delivery. Confirmed live: three Pick Lists on a
Completed, 100%-delivered, 100%-billed order (delivered through one Update
Stock invoice) each had `delivered_qty = 0` on every row and were reported
as "awaiting DN / SI" for their full picked qty.

## The items toggle shows ordered vs received, per item

`get_document_items` returns `ordered_qty` / `received_qty` / `pending_qty`
per line, so the row-level toggle answers "how much was ordered and how much
has actually come back" instead of just listing quantities.

What that means differs per doctype, so `_doc_item_progress` resolves it
rather than assuming one shared field name — and `progress_label` names what
the figure actually is, so the column never claims "Received" over something
else:

- **Purchase Order / Purchase Invoice** — `qty` vs `received_qty`. On a
  subcontracted PO the Finished Good row compares `fg_item_qty` against the
  same row's `received_qty`, so "sent X, get back Y" reads per line.
- **Material Request** — the only one with both natively: `qty` requested,
  `ordered_qty` turned into a PO (shown as its own **On PO** column), and
  `received_qty` arrived.
- **Purchase Receipt / Subcontracting Receipt** — the row *is* the arrival,
  so `qty` is the received figure and there is no Pending column at all
  rather than a made-up zero.
- **Sales Invoice** — `qty` vs `delivered_qty`, labelled "Delivered".

## Pending DN/SI's "All" scope also shows Completed orders

`get_billing_flow` lists orders in the Sales Tracker's own `ready_to_deliver`
and `need_to_bill` stages — deliberately never `completed`, since this tab's
whole point is "still pending". But choosing "All" in the shared `#of-scope`
selector already tells `_get_tracker_rows` to stop excluding Completed
orders at the SQL level; this tab's own stage_key filter silently threw
them right back out regardless, so "All" here never actually showed
everything the selector's own label promised. Now: `scope == "all"` widens
the allowed stage_keys to also include `completed`, so choosing "All" means
every order that ever passed through this queue, not just the ones still
in it. Verified live against real data: `scope="open"` correctly finds
none currently completed-and-matching; `scope="all"` correctly surfaces one.

## Delivery Note / Sales Invoice rows are locked to their Pick List

A Delivery Note Item's `pick_list_item` (or, for an Update Stock Sales
Invoice, `so_detail` — Sales Invoice Item has no `pick_list_item` field, but
in this company's flow the only way to reach an Update Stock invoice
against a Sales Order is `create_dn_or_si_from_pick_lists`, which always
sets `so_detail`) means a submitted Pick List already physically reserved
that exact item/qty/warehouse. Editing `qty`/`item_code`/`warehouse` on
that row afterward — before the DN/SI is itself submitted — desyncs it from
what's actually reserved without the Pick List, or anything computed from
it (picked_qty vs delivered_qty, every "ready to ship" vs "still short"
distinction this whole document describes), ever finding out.

- **Client** (`public/js/delivery_note.js` / `sales_invoice.js`): the same
  pattern already used to lock `rate`/`price_list_rate` to a linked Sales
  Order line — `grid.edit_cell` override, `on_row_refresh`, and
  `form_render`'s per-row `read_only` toggle — extended to also lock
  `qty`/`item_code`/`warehouse` when the row is Pick-List-linked.
- **Server** (`custom_script.guard_dn_items_locked_to_pick_list` /
  `guard_si_items_locked_to_pick_list`, on `validate`): backs the client
  lock with a real guarantee, the same reasoning as
  `lock_item_rate_to_sales_order` (a client-side read-only can be bypassed
  via the API). Compares each locked row against `doc.get_doc_before_save()`
  — the row's own state as of the last save — and reverts
  qty/item_code/warehouse if any changed, with an explanatory `msgprint`.
  Only applies to a row that already existed on a prior save; a freshly
  mapped row being saved for the first time has nothing to protect yet.

`amount` is locked client-side alongside `rate`/`price_list_rate` (i.e. on
`so_detail` — any row against a Sales Order, not only a Pick-List-linked
one) rather than alongside qty/item_code/warehouse: it's purely `qty *
rate`, so a plain SO-mapped row with no Pick List still needs `qty`
editable to choose how much to deliver, and `amount` recalculates from
that automatically — it just can't be typed into directly to silently
back-derive a different rate. No new server-side guard was needed for
it: ERPNext's own `calculate_taxes_and_totals` unconditionally recomputes
`item.amount = item.rate * item.qty` on every save regardless of what a
client sent, and the existing rate lock already guarantees `rate` itself
can't drift — so `amount` was already fully protected server-side once
`rate` was.

## Sales Order / Delivery Note / Sales Invoice: menus trimmed to the flow

`dacs_hide_create_buttons(frm, labels)` (defined in `sales_order.js`, and in `delivery_note.js` /
`sales_invoice.js` when missing) removes standard "Create" buttons, repeating for 2.5 s because
ERPNext adds some after its own async calls (a single pass at 500 ms left them all showing).

- **Sales Order** keeps our "Create Purchase Order" and **Payment** (advance against the order);
  hides Pick List, Delivery Note, Sales Invoice, Material Request and Request for Raw Materials
  (made from the widget and the dashboard — their Request / Raise MR asks only for what is short,
  while Create › Material Request copied every line), Work Order, Purchase Order (standard),
  Project, Payment Request, Maintenance Visit / Schedule.
- **Delivery Note** keeps Sales Invoice, Sales Return, Credit Note; hides Shipment, Installation
  Note, Delivery Trip, Packing Slip, Quality Inspection(s).
- **Sales Invoice** keeps Payment and Return / Credit Note; hides Payment Request, Invoice
  Discounting, Maintenance Schedule, Delivery Note, Dunning, Quality Inspection(s). Its "Get Items
  From" menu (Sales Order, Quotation, Delivery Note, Timesheet) is removed too
  (`si_remove_get_items_buttons`), as Purchase Invoice's is (`clean_up_get_items_buttons`).

## Print buttons on Purchase Flow / Job Work PO rows

Both tabs' PO rows carry a Print button (`fa-print`) next to Open PO,
following the exact same `is_subcontracted` split as the Purchase Order
form's own toolbar button (`public/js/purchase_order.js`'s refresh handler
— "Print SCO" vs "Print PO"):

- **Purchase Flow** (`get_purchase_flow` filters to
  `is_subcontracted = 0` — every row here is a plain PO): the button always
  prints the Purchase Order itself, format "Purchase Order Print Format"
  (`of_print_po`). Shown on the PO sub-tab.
- **Job Work** (`get_jobwork_flow` filters to `is_subcontracted = 1` —
  every row here is subcontracted): a subcontracted PO has no print of its
  own — its Subcontracting Order carries the real quantities/rates — so the
  button prints THAT instead, format "Subcontracting Order Print Format 3"
  (`of_print_sco`), and only once one exists. `sco_name` (the PO's
  submitted Subcontracting Order, if any — the same `docstatus = 1` match
  `purchase_order.get_sco_status_for_po` uses) is a scalar subquery on
  `get_jobwork_flow`'s own `purchase_orders` query; when it's null (SCO not
  yet raised) the button is simply omitted, the same as the form only
  offering "Create Subcontracting Docs" until one exists.

Both helpers build the same `frappe.utils.print_format.download_pdf` URL
(doctype, name, format, `no_letterhead=1`, letterhead, `_lang=en`) the form
buttons use, so a PO or SCO prints identically from either place.

**SCO missing (Job Work › Sub POs).** A submitted subcontract PO that is not Closed / Completed and has
no submitted Subcontracting Order is highlighted (`of_sco_missing`): a light red row with a red left edge,
"No SCO yet" under its status and a small **Create SCO** button next to Open PO: the PO form's own "Create Subcontracting Docs" opened right
on the dashboard (same raw-material check `get_required_raw_materials_for_po` and dialog
`show_stock_check_dialog`, with a mock frm — it reads only `frm.doc.name`), then the list refreshes. With only a draft SCO (`sco_draft`) the row is amber, "SCO in draft"
and **Submit SCO** (opens the draft). Without a submitted SCO no raw material can be sent and nothing
received. The "Subcontracting order: Not made" filter lists the same POs.

## Purchase Flow / Job Work: which receipts are "open"

A receipt is **open while it is not fully billed** (status not Completed / Closed / Cancelled), whatever its
Sales Order's status — the customer side can be delivered and billed while the supplier's or jobber's bill
is still pending (e.g. PR-26-00081 on a Completed SO). Both tabs' Receipts lists use this. In Purchase
Flow's Receipts list, **returns** (goods sent back to the supplier) are kept apart: they are not in the
normal list and show only under **Billing › ↩ Returns (goods sent back)**; the Receipts card shows how
many there are ("↩ 1 return — Billing › Returns").

## Purchase Flow tab: To Bill — bills are made from the Purchase Receipt

**To Bill** lists submitted **Purchase Receipts** with something still to bill (`get_purchase_flow` ›
`bill_orders`: not a return, `per_billed` < 100, not fully returned / Return Issued, not subcontracted,
received in the date range; search below; the Supplier filter). Oldest first. Each row: receipt (date, creator), supplier with **their bill no / date**
(`custom_supplier_invoice_no` / `_date` from the receipt) and challan, the POs, Sales Order, LR (from the
receipt), qty received with **↩ returned** qty, **To bill** — Σ (qty − returned) × rate − billed, before
tax — with % billed when part billed, status, and **Create Invoice** (or **Open Draft** when a draft bill
already has the receipt's lines).

Create Invoice maps with `purchase_order.make_purchase_invoice_custom` — ERPNext's
`purchase_receipt.make_purchase_invoice` (the lines carry `purchase_receipt` / `pr_detail`; returned qty
is left out) plus the supplier's bill no / date from the receipt — through the same review preview as
other mapped documents. **Why from the receipt, not the PO:** the receipt booked Dr Stock / Cr *Stock
Received But Not Billed*; a bill linked to the receipt clears that ledger (Dr Stock Received But Not
Billed, Dr Input GST / Cr Creditors) and turns the receipt Completed. Goods sent back before billing go
on a Purchase Return against the receipt (`docs/returns.md`) and are simply not billed; after billing,
a Debit Note. A supplier without a GSTIN cannot be charged GST (India Compliance refuses the bill) —
fix the Supplier master first.

**Direct bills — Service items only** (`purchase_bill.guard_direct_goods`, Purchase Invoice validate): a line
of an item outside the item group **Service** (and its sub-groups) must come from a Purchase Receipt; a
goods line typed onto a bill, or billed from the PO without a receipt, is refused with the rows named.
Service items (freight / packing / insurance charges, job work, other services) may be billed directly,
alone or added to a bill made from a receipt. Returns (Debit Notes) and opening invoices are not checked;
the bill's item picker offers only Service items (`public/js/purchase_invoice.js`). PINV-26-00009 (goods
billed without a receipt before this rule) was left as it is.

## Purchase Flow / Job Work: the search box (`_purchase_search`)

Every typed word must match the document no., the supplier, or the **same item line** (code or name):

| List | Also matches |
|---|---|
| Purchase Orders, Sub POs | item, Sales Order, order confirmation no (Purchase Flow: LR number). A subcontract PO's own item is the stitching charge, so its **finished good** (`fg_item`, code and name) is matched too |
| Receipts, Sub Receipts, To Bill | item, **supplier invoice no and date** (typed as shown, dd-mm-yyyy); To Bill: PO, Sales Order |

The document is picked in a subquery, so a row found by one of its items still shows the whole document's
quantities. **Purchase Flow › Receipts** has a **Supplier Invoice** column: `custom_supplier_invoice_no` / `_date`
of the Purchase Receipt; a Subcontracting Receipt's row shows those of the Purchase Receipt made with it.

## Purchase Flow tab: LR Number column

The PO sub-tab (`get_purchase_flow` / `purchase_html`) shows an
**LR Number** column (with its date underneath, `of_po_lr_html`) reading
`custom_lr_number` / `custom_lr_date` directly off the Purchase Order —
this is the receiving side's own LR (Lorry Receipt) pair of fields, a
separate customization from the Logistics tab's own `custom_lr_number` on
**Sales Invoice** (the dispatch side, see below); the two never share a
value or a column. The search box matches it too.
The Job Work tab's own Sub POs list does not carry this column — it is a
different query (`get_jobwork_flow`) that never selected the field.


**Order confirmation.** Purchase Flow and Job Work PO rows show the supplier's Order Confirmation
No / Date under the PO name when filled (`of_order_confirmation_html`), and the search box matches
the confirmation number on both tabs.

## Compact layout (Finance first): fewer rows above the table

- **Live Order Activity** is a bell in the toolbar (`#of-bell-btn`, unseen count of the active tab);
  the stream opens as a side panel (`.of-stream-open .of-stream-card`) with Unseen only / For me /
  Mark all seen, and closes on ✕ or a click outside. It no longer takes a full-width row (all tabs).
- **Finance:** the three sub-tabs are summary cards (`of_kcard`: amount open, settled progress bar,
  document count). They replace the six tiles, the plain sub-tab bar and the settlement bar.
- **Purchase Flow, Job Work, Sales Tracker:** the sub-tabs are summary cards too (`of_tabcard`: count,
  a short line — waiting for receipt / ordered amount / qty to receive — and Draft · Submitted from
  the list's docstatus counts). Purchase Flow / Job Work drop their tiles row; Sales Tracker keeps
  its stage filter (it filters the Sales Orders table). The cards keep `of-subtab` / `of-acc-subtab` +
  `data-subtab`, so switching and per-user sub-tab hiding are unchanged (no `!important` on their
  display, so the inline `display:none` of a hidden sub-tab still wins).
- On those four tabs the toolbar's counts text is hidden (the cards carry it).
- **Every table:** its title row and filter strip are wrapped together (`.of-card__sticky`, done in
  `mount_table_filters`) and stay pinned under the navbar while the table scrolls (not below 700 px
  screen height). Single-table tabs (Approvals, Pick Lists, Stock, Pending DN/SI, Transfers,
  Logistics) keep their summary tiles.

## Finance tab: Supplier vs Jobber Payables

A Purchase Invoice is in **Jobber Payables** when its supplier is a jobber (`custom_is_jobber`) **or**
the invoice is subcontracted (`pi.is_subcontracted`); every other one is in **Supplier Payables**
(`_is_jobwork` in `get_accounts_flow`; the Pay prompt's act check uses the same split). The second
rule keeps a job-work bill out of Supplier Payables when the supplier's Is Jobber was never ticked.
New subcontracted POs can no longer be raised on a non-jobber (`guard_subcontract_po_jobber`).

## Finance tab: party reference on each invoice row

Each invoice row shows the other party's own reference under the invoice number: a Sales Invoice
carries the **customer's PO** (`si.po_no`, with `si.po_date` beside it when set, as "Cust PO: …"), a
Purchase / Jobber Invoice the **supplier's own invoice number** (`pi.bill_no` / `pi.bill_date`, as
"Supp. Inv: …"). Both are matched by the accounts search box — `get_accounts_flow` ORs `si.po_no`
(Receivables) and `pi.bill_no` (Supplier / Jobber Payables) into the per-word search alongside the
invoice number, party and Sales Order.

## Finance tab: draft invoices listed, totals submitted-only

Receivables / Supplier Payables / Jobber Payables list draft and submitted invoices (`docstatus < 2`)
with All / Draft / Submitted pills. The tiles, the settlement bar and `metrics` add
`docstatus = 1`: a draft is not owed yet. Draft rows show the Draft pill and no Receive / Pay button.

## Finance tab: totals use the rounded total

Total / Received / Outstanding on Finance (rows and the tiles) use the invoice's **rounded
total** when rounding is on (`IF(rounded_total = 0, grand_total, rounded_total)`), because that
is what the customer pays and what `outstanding_amount` counts down from. Using the grand
total showed ₹52,783.50 billed and ₹9,999.50 received for a ₹10,000 payment on a ₹52,784
invoice: the 50 paise round-off appeared as money received / missing.

## Finance tab: Returns / Notes and the New bar

A fourth sub-tab, **Returns / Notes**, lists Credit Notes and Debit Notes with their effect and
next step (Adjust / Refund / Receive refund / Submit); the three invoice lists leave returns out and
show a "↩ note" chip on the invoice instead. The **New** bar above the cards starts Payment Entries
(Receive / Pay / Internal Transfer), Journal Entry, direct Credit / Debit Notes, Payment
Reconciliation and Bank Reconciliation. Full rules: `docs/returns.md`. Its visibility comes from
Admin Settings `of_sub_accounts_notes_roles` / `_act_roles` (the access sheet row "Finance ›
Returns / Notes"; seeded from Receivables by `patches/finance_notes_subtab_roles.py`).
Inside it, **All · Credit Notes — customers · Debit Notes — suppliers** buttons (`of_notes_kind_bar`;
they set the table's `kind` filter, counts over both kinds) — the Credit / Debit sub-tabs, each with its
own **New Credit / Debit Note** (direct) button and only its own waiting returns.
Each note also shows whether its goods are back (Goods chip, **Sales / Purchase Return** button),
and a red strip above the table lists Sales / Purchase Returns still waiting for their Credit / Debit
Note — `return_goods.py`, see `docs/returns.md` › Goods and money kept together.
Every Finance row (the three invoice lists and Returns / Notes) has a 🖨 **Print** button that asks
which copy (Original … Quadruplicate, All 4) — `print_prompt.dacs_print_copies`, the same choice and
formats as the form's "Print Sales Invoice"; a return prints as its Credit / Debit Note.
The New bar's direct Credit / Debit Note links (`/app/sales-invoice/new?is_return=1`) open the form
with Is Return ticked — `print_prompt.js` reads the parameter on page load (Is Return is a no-copy
field, so Frappe's own route options skip it).

## Finance tab: remarks and what settled each invoice

Each invoice row shows the invoice's **Remarks** under the party (ERPNext's automatic "No Remarks" /
"Against Supplier Invoice …" left out); a Returns / Notes row shows its reason the same way. Under
**Received / Paid** only a link "N payments" shows (the row stays one line high); it opens a window
(`of_payments_dialog`) listing what settled the invoice (`order_flow_api._attach_payments`): every Payment
Entry against it (date · mode · cheque / ref. no. · the amount set off on *this* invoice; "1 of N invoices"
when one entry settled several; drafts marked) with a 🖨 that prints the receipt / voucher
(**Payment Receipt DAC**, `docs/print-formats.md`), and every Journal Entry that set a credit note or
advance off against it (Payment Reconciliation — "Adjusted (Credit Note)"). Cancelled entries never show.

## Finance tab: Accounts Guide

Beside the three summary cards, an **Accounts Guide** tile opens `/accounts-guide`
(`www/accounts-guide.html`, signed-in staff only), written for the end users. **Learn first:**
(1) Debit and credit with one rule — debit = where the money / goods go, credit = where they come
from — an examples table, account-page pictures, what debit / credit do to each kind of account,
the golden rules folded for accountants, a short practice; (2) Types of entries in ERPNext — one
card per document (Sales / Purchase Invoice, Payment Entry Receive / Pay / Internal Transfer,
Credit / Debit Note, Journal Entry, Delivery Note, Purchase Receipt) with when to use it, an
example and its debit / credit, plus Draft / Submit / Cancel, View › Accounting Ledger, Paid From /
Paid To. **How to:** task cards with numbered steps and the lines ERPNext writes — including one cheque
for many customers / invoices (one Payment Entry per customer with the same Cheque/Reference No,
matched together to the one bank line in the Bank Reconciliation Tool; or one Bank Entry Journal
Entry with Reference Type / Name per invoice row; or unallocated then Payment Reconciliation) and
a bounced cheque (cancel every entry with that cheque number; bank charges by Journal Entry). Returns follow the ERPNext pattern: goods by Sales Return (from the
Delivery Note) / Purchase Return (from the Purchase Receipt), money by Credit Note / Debit Note —
with its own group: Returns — start here (which document for what), Credit / Debit Note steps
(negative qty, Remarks = reason, printing), **after the return** (unpaid / partly / fully paid
cases; the ERPNext v15 rule that a return larger than what the invoice still owes becomes a credit on
the note — Update Outstanding for Self; Adjust via Payment Reconciliation vs Refund, with their
ledgers; supplier side), notes without goods (direct, service item) and return mistakes to avoid.
Supplier TDS is described the ERPNext way (Tax Withholding Category on the supplier, deducted on
the Purchase Invoice); the Pay prompt's TDS is only for TDS not on the bill. Button names were
checked against ERPNext v15: View › Accounting Ledger on invoices / Delivery Note / Purchase
Receipt, a Ledger button on Payment Entry / Journal Entry; Bank Reconciliation needs the statement
imported first (Bank Statement Import). **Help:** our
accounts in plain words, "Stuck? Do this", a checklist and a glossary — with a search box. Keep its ledger names and examples in step with
the chart of accounts and with how Receive / Pay works.

## Finance tab: Receive / Pay (the payment prompt)

One prompt for every payment against invoices / bills — `public/js/bulk_payment.js`
(`dacs_payment_dialog`, `dacs_pay_invoice`), server `doctype/bulk_payment/bulk_payment.py › make_payment`;
full description in `docs/bulk-payment.md`. Opened from:

- **New › Receive / Pay** (top of Finance; needs Payment Entry create) — empty: pick the parties;
- an invoice / bill row's **Receive** / **Pay** (outstanding > 0, `can_pay`) — starts with that party and
  that invoice at its outstanding; more invoices of the party, or other parties, can be added;
- the Sales / Purchase Invoice form's **Receive Payment** / **Make Payment** (replaces ERPNext's
  Create › Payment, removed there) — the same, `from_form=1`.

From Order Flow the server also checks the Finance tab and the sub-tab of each party
(`guard_act("accounts", receivables|supplier|jobber)`); from the form, Payment Entry create + submit
(as Create › Payment). One party → one Payment Entry (several invoices, any extra = advance, no
invoice = advance); several parties → a Bulk Payment (one Payment Entry each).

**New › Journal Entry** (and **Journal Entry (guided)** on the Journal Entry list, `public/js/journal_entry_list.js`)
opens a prompt (`public/js/journal_prompt.js`, server `journal_prompt.py`) instead of the full form, in three columns: **1 What kind of entry?** — grouped patterns, each showing its
"Dr … · Cr …", and a find box over the list (words matched in the name, group and ledgers):
Bank & cash (bank charges, OD interest, card swipe charges, interest received, fixed deposit made / closed, cash
deposited / withdrawn, bank-to-bank), Expenses & salary (expense paid in cash / from bank, expense bill on credit
without GST, salary due, bonus due, salary paid, salary advance recovered, depreciation), Provisions & prepaid
(expense due not paid → Expenses Payable, then paid; paid in advance → Prepaid Expenses, then the period's share),
Partners & capital (capital brought in, drawings, drawings moved to capital, interest on capital, partner's
remuneration — the partner's capital ledger is chosen), Fixed assets (bought from bank / on credit, sold or
scrapped: bank + accumulated depreciation against the asset's cost, the rest to Gain/Loss on Asset Disposal — an
asset on a GST bill is a Purchase Invoice of the asset item, which also makes the Asset record), Taxes (TDS paid,
GST paid, GST set-off of input against output — books only, PF / ESIC, profession tax, income / advance tax, TDS cut
by a customer, TDS cut on a supplier's bill), Customers & suppliers (write off a small balance, bad debt written off,
set-off when a customer is also a supplier, security deposit given / received back), Credit &
debit notes (entry type Credit Note / Debit Note, so they take the client's JCN / JDN note numbers —
docs/naming-series.md): credit note to a customer (Dr Trade Discount A/c · Cr Debtors), debit note to a
customer (Dr Debtors · Cr Rate Difference), debit note to a supplier (Dr Creditors · Cr Discount Received),
supplier charges more (Dr the expense ledger · Cr Creditors) — **without GST**, shown on the lines: GSTR-1 /
3B come from invoices and their returns, so a note that changes GST is made from the invoice (docs/returns.md);
the note is then adjusted against the invoice from the party's Account Summary. Loans & advances (staff
advance given / returned, loan received / repaid, interest on a loan due, EMI — principal + interest), Other.
Ledgers come from the company by name (`journal_prompt.get_setup`; one not found is chosen on the line) and lines
to choose are filtered (expense, income, bank, TDS, liability, asset, fixed asset, partner capital, deposits). A
pattern with several amounts (GST paid / set-off, asset sold, EMI) is typed per line. A Bank Entry asks for the
cheque / UTR number and date (ERPNext requires them). An entry with a GST ledger gets the company's GSTIN
(`_set_company_gstin`, when the company has one — India Compliance refuses it without). **2 Debit and credit lines** — a legend (Dr: money / asset comes in, expense booked,
we owe less; Cr: money / asset goes out, income earned, we owe more), then per line account, party (only
Debtors / Creditors; the type follows the account), Debit (blue) or Credit (amber) — a line is one or the
other — and what it does in words from the account's root / account type ("money goes out of YES BANK",
"expense booked", "we owe the supplier less"…). **3 Details** — Amount (fills both sides of a two-line
entry; GST paid is typed per line), entry type, date, cheque / UTR (bank / contra only), remark (follows
the pattern unless the user wrote one). **4 Balance check** — Total Debit, Total Credit, Difference,
"Balance on the last line". It opens on *Other — I'll fill the lines* (two empty lines). Review lists the lines with their effect; **Submit** (Journal Entry submit
permission) or **Save as Draft**. ERPNext's own Journal Entry checks apply; the full form is linked.

**Payment Entry form layout** (for entries opened by hand from Accounting › Payment Entry, several
invoices): `custom/payment_entry.json` reorders it with the `field_order` Property Setter Customize Form
writes, plus three section labels — Type of Payment (Payment Type, **Mode of Payment** | Posting Date;
Series and Company — one company — sit in the folded More Information) → Payment From / To (Party, Party Name, **Party Balance** | bank accounts, contact) →
Amount → **Cheque / Reference** (No + Date, moved up from the bottom) → **Invoices / Orders Settled**
(Get Outstanding Invoices, references) → **Allocation** → Deductions or Loss → then, folded: Accounts
(filled from the mode), Taxes, GST Details, Accounting Dimensions, More Information. No field, rule or
ERPNext logic changed — order and labels only. A saved entry has a **Print Voucher** button (`public/js/payment_entry.js`) opening Payment Receipt DAC — Receipt /
Payment / Contra Voucher by payment type
(`dacs_print_url`), the same PDF as the 🖨 under an invoice's payments.

**Deduction accounts** (bank charges, TDS, write-off — `docs/bulk-payment.md`): Bank Charges - IND
(Card Swipe Bank Charges for a card mode), Write Off = the company's write-off account; TDS on Receive
= TDS Receivable, on Pay = the supplier's Tax Withholding Category account, else TDS on Contract for a
jobber, else TDS Payable (`dashboard_payment._supplier_tds_account`). Only expense ledgers (bank
charges, write-off) and TDS ledgers are accepted (`_deduction_account_ok`).

**Modes offered** (`payment_modes.py`): only Modes of Payment ticked **Show in Payment Entry**
(`custom_show_in_payment_entry`, created after migrate; the first time, the enabled modes no POS
Profile uses are ticked). The prompt lists only those, the Payment Entry form's Mode of Payment
link is filtered to them (`public/js/payment_entry.js`), and the server refuses any other — so POS
counter / store modes stay out of Payment Entries.

The refund prompt on returns (`public/js/payment_prompt.js › of_refund_prompt`,
`dashboard_payment.record_refund`) is separate — see `docs/returns.md`.

**`flt` note.** `public/js/sales_order.js` used to define a top-level `function flt` (plain
`parseFloat`). Loaded as a script on the Sales Order form and on this page, it replaced
Frappe's global `flt`, so every number field read "42,784.00" as 42. It was removed; the file
uses Frappe's `flt` (same arguments).

## Finance tab: e-Invoice / e-Way Bill on Receivables

Receivables has an **e-Invoice / e-Way Bill** column (`of_gst_docs_html`; data from
`order_flow_api._attach_si_gst_docs`, display only). From India Compliance's fields on the invoice
(`einvoice_status`, `irn`, `ewaybill`, `e_waybill_status`) and its logs:
- **e-Invoice:** ✓ when Generated / Manually Generated, with the **Ack number and Ack date** from the
  e-Invoice Log (`eil.name = si.irn`); otherwise *not generated* (Pending / Auto-Retry / Failed),
  *cancelled*, or *not applicable*.
- **e-Way Bill:** ✓ with its number, date and **valid upto** from the e-Waybill Log
  (`ewl.name = si.ewaybill`); otherwise *not generated* / *cancelled* / *not applicable*.
- A draft invoice shows "Draft".

Two table filters, **e-Invoice** and **e-Way Bill** (Generated · Not generated (pending) · Cancelled
· Not applicable; `_EINV_CHOICES` / `_EWB_CHOICES`). Each option switches to All orders, because an
invoice that is paid is still in or out of the e-Invoice list. The date range is the page's own date
filter (Last N days / **Custom range…**, on the invoice's posting date). On a site without India
Compliance's fields the column shows "—" and the filters do nothing (`_gst_fields_ready`).

## Finance tab: invoice status and delivery / receipt

Each row's **Status** is the invoice's own ERPNext status (`si.status` / `pi.status`):
Unpaid, Partly Paid, Overdue, Paid, Return, Credit Note / Debit Note Issued.
`of_invoice_status_html` colours it (`OF_INVOICE_STATUS_PILL`). Before, the tab only showed
Paid or "Unpaid / Due", from the outstanding amount.

A second line under the status says whether the goods were moved (`goods_status`, filled by
`order_flow_api._attach_si_delivery_status` / `_attach_pi_receipt_status` for the page's rows):
- **Receivables:** Delivered / Partly Delivered / Not Delivered. A line counts as delivered when
  the invoice moved stock (Update Stock), was billed from a Delivery Note (`dn_detail`), or up to
  what was delivered against it or its Sales Order line (`delivered_qty`). Only stock items count.
- **Supplier / Jobber Payables:** Received / Partly Received / Not Received. A line counts as
  received when the invoice moved stock or was made from a Purchase Receipt (`pr_detail`);
  otherwise by its Purchase Order's `per_received`, which a Subcontracting Receipt also updates
  through the receipt it makes.
- No second line on returns, or on invoices with only non-stock / service lines (e.g.
  "Stitching Charges").

## Logistics tab

Lists every **submitted** Sales Invoice still missing delivery paperwork, so
nothing sits un-followed-up after it leaves billing. `get_logistics_flow` /
`update_logistics_fields` (`order_flow_api.py`) serve it; `logistics_tab.py`
describes the fields.

**Three things per invoice**, all editable after submit:

| Column | Field | Owner |
| --- | --- | --- |
| Transporter | `transporter` (Link Supplier, **only suppliers with Is Transporter ticked** — the dialog's query and `update_logistics_fields` both enforce it, as India Compliance does on the form; fetches `transporter_name`, `gst_transporter_id`) | India Compliance field |
| LR No | `lr_no` (labelled "LR No"; India Compliance's "Transport Receipt No") | India Compliance field |
| Signed Copy | `custom_signed_copy` (Attach) | this app (`create_logistics_fields`) |

India Compliance owns `transporter` / `lr_no`, so this app never edits their
Custom Field records: "editable after submit" (also on `transporter_name` /
`gst_transporter_id`, which change with the Transporter), the "LR No" label,
the form layout and **no default on Transport Receipt Date** (`lr_date` — India Compliance
defaults it to today; it is typed by hand) are **Property Setters** (incl. the `field_order` one
Customize Form writes), exported with the app in `custom/sales_invoice.json` (`sync_on_migrate`).

Form layout (2026-10-23): India Compliance's **Transporter Info** section is moved from More Info to
the Details tab, right above Accounting Dimensions (collapsible; opens by itself when filled), in three
columns — *Transporter*: Transporter, Transporter Name, GST Transporter ID, LR No, Transport Receipt
Date, Distance · *Vehicle*: Mode of Transport, GST Vehicle Type, Vehicle No, Driver, Driver Name ·
*Packing & proof*: No of Boxes / Bundles, Number of Cartons, Signed Copy, Proof of Delivery (the
column break is the app's `custom_column_break_4msba`, which used to make a fourth column in the top
section). The old custom **LR Number** (`custom_lr_number`) was removed on 2026-09-25 and is no longer
in `fixtures` or `create_logistics_fields`. (The Purchase Order's own `custom_lr_number` is a
different field and stays.)

- **What puts an invoice on the list** (Open): `docstatus = 1` AND both
  **LR No** and **Signed Copy** blank. No date filter by default — a
  documentation backlog, not an activity feed; `days` narrows it if given.
- **What takes it off**: an LR No **or** a Signed Copy. Transporter alone
  does not.
- **All orders** shows pending and updated together, with a Status column
  (Pending / Updated). Search also matches LR No and transporter name.
- **Editing**: one **Update** button per row opens a dialog with
  Transporter, LR No and Signed Copy (pre-filled), saved together by
  `update_logistics_fields(sales_invoice, transporter, lr_no, signed_copy)`
  — a normal update-after-submit save. Only a value actually passed is
  touched (None = leave it), so clearing one back to blank still works.
- **Visibility**: `of_tab_logistics_roles` on Admin Settings, and
  merchandiser-scoped like Finance (`is_scoped_to_own_customers("logistics")`).

## Order Status — where every item of a Sales Order is right now

A multi-item order can be at several places at once. **Order Status** (the small
signpost icon right after the order number on the Sales Tracker and Pending
DN/SI tabs — no extra line in the row — and a
button in the Sales Order's Item Stock & Action Plan header) opens
`so_show_order_status` → `get_so_overall_status`: each line's qty split
across the steps, left (behind) to right (done):

Not Started → Requested (MR / draft PO) → On PO / Being Made → In Stock (not
picked) → At Embroidery → Picking (Draft PL) → Picked → To Be Dispatched
(Draft) → Dispatched → Delivered

A line's steps always sum to its ordered qty: delivered/dispatched come from
the SO line (invoiced = billed_amt / rate), the rest of the line is handed
out in that order from the widget's own figures (draft DN, undelivered
submitted picks, SO-direct embroidery, draft picks — minus what a draft Pick
List has out at embroidery, which counts once as At Embroidery — free
finished stock, incoming PO/SCO/EWO, MR/draft-PO coverage), and whatever is
left is Not Started, with the next step named. For a BOM line it follows the Item Stock & Action
Plan's rule (`so_buy_btn`), checked for the Not Started qty: every raw material on the shelf → "raw
material ready — create Subcontract PO"; what is missing is all on an MR / PO already (nothing left To
Request) → "raw material requested — waiting for stock, then Subcontract PO"; else "raw material short —
Request RM". A line without a BOM says "nothing raised yet — Raise MR / PO".
The header shows the whole order's bar, % delivered, % dispatched and items
complete. Purchase Orders / receipts already have their per-item ordered vs
received panel (see "The items toggle shows ordered vs received").

### Embroidery lists: "Open" means the work is not finished

An EWO's own `status` stays "Open" forever (and `per_received` stays 0), so
Open used to list finished embroidery. `_EWO_OPEN_SQL` reads it from the work:
a Full Piece job is finished once every piece is received back, a Panel job
once its stage is "Returned to Jobber (Closed)". It drives the Embroidery -
FP / Panel lists' Open filter (Sales Tracker and Job Work), the Job Work
active count, and the tracker's Embroidery / In Job Work stage (a finished
trip no longer keeps an order "In Job Work"). An EWO whose Purchase Order was
deleted still shows under Open while its goods are out.

## The page filters work on every tab (Open / All, Last N days, search)

**Search is per tab.** Each tab keeps its own search text (`this.searches[tab]`): a search typed on
Sales Tracker does not narrow Purchase or Finance; switching back puts that tab's text back into the box
(`switch_tab`). Sub-tabs of one tab share it. Open / All and Last N days stay page-wide.

**Custom range.** The days dropdown's "Custom range…" shows one "between" picker (Frappe
DateRange, `mount_date_range`: pick the first day, then the last) that fills two hidden From / To
inputs; the page then
sends `days="YYYY-MM-DD~YYYY-MM-DD"` instead of a number, so no endpoint signature changed.
`order_flow_api._date_range(days)` reads either form, and every date condition is
`col >= %(from_date)s AND col < %(to_next)s` (`_to_next` = the day after "To", far future for
"Last N days" — works for date and datetime columns alike). Embroidery Transfers never applied
"Last N days" and still doesn't; it applies a custom range (by date sent).

**Table filters.** Every table's own filters sit in a full-width strip right under its title row
(the title keeps the All / Draft / Submitted pills and the Create button). `OF_TABLE_FILTERS` →
`table_filters_html` renders captioned boxes (a select's 5th entry names what the empty value means when a filter is on by default, e.g. Pending DN/SI's "Waiting for invoice: Yes") ("Received │ All ▾", "Supplier │ Any") so a filter's
name is never read as a chosen value; `mount_table_filters` moves the strip under the title and
mounts the Link boxes. The boxes stretch to fill the row (flex), and "Clear filters" sits at its end.
Customer / Supplier / Jobber / Transporter / Warehouse are **search boxes over the parties actually
in that table** (`of_tf_combo_*`: type part of a name or code, pick from the popup, arrow keys /
Enter / Esc; an emptied box clears the filter; the popup is fixed on `<body>` and re-placed under
its box on every scroll / resize, hiding once the box scrolls out of view — `of_tf_combo_place`): each list returns `filter_options` (`_filter_options` — the distinct
values under all the table's other filters, its own choice for that field left out, so the list
stays complete after picking one); the page collects them (`collect_filter_options`) and renders a
select with "All (n)". Pending DN/SI offers the customers of the orders in its queue. A table that
returns no options falls back to a Link box.
"Not received / Not billed / Not ordered" include drafts — nothing is received against a draft
either; the Draft / Submitted pills narrow it. The
whole-tab controls — Search, Open / All / Created by me, Last N days / Custom range, "Show my
customers' orders" and, on Sales Tracker › Sales Orders, the stage chips — sit **in the visible
table's filter bar**, right above it and sticky with it (`place_shared_controls`). It is UI only:
the same elements are moved (ids and delegated handlers unchanged) and still narrow the whole tab;
`paint` parks them in the toolbar dock (`#of-shared-dock`) before `panel.html` and places them
again after it, keeping the search box's focus and caret; a tab with no filter bar keeps them in
the toolbar (`.of-shared-in-toolbar`) — while a tab is still loading they stay hidden, so they don't
flash in the toolbar and jump into the bar on a reload; the stage chips likewise stay hidden
while parked outside the Sales Orders card (`.of-page > .of-stage-bar`). The stage chips sit under the Sales Orders
title, above its filter bar, and wrap onto a second line when needed — nothing to scroll; stages
with no orders fold behind "+N more" (`update_stage_more`).

**Every tab opens on "Open orders"** — completed and closed documents are not listed, and not read, unless asked for:
- *All orders* holds only for the tab it was chosen on, and is never remembered; nor are *Everything* (all dates), the
  Completed stage or a filter that looks for finished documents (`filter_finds_closed`: Paid, Fully received…). Such a
  filter switches the tab to All while it is on (`follow_filters`), a mail link while its tab is open (`link_tab`).
- Sales Tracker hides an order whose **stage** is Completed although ERPNext still says To Deliver (*Delivered & Returned*).
- The **Completed** card / chip shows with All orders only: `get_summary` returns `completed: None` under Open instead of
  reading every finished order to count it.

**What the page asks for, and how often** (time grows with the number of *open* orders, not with the history):
- **No question per order.** `_get_tracker_rows` reads what the stages need of all its orders in one query each
  (`_load_order_facts`), plus the raw-material pools `_rm_ready_for_sco` already read; `_compute_stage_info` finds them in
  `frappe.local._of_facts` / `_of_rm_pools` through `_fact`, which otherwise asks for the one order. They are set only
  while a list computes its stages; saving or creating a document always reads afresh. **A new check inside
  `_compute_stage_info` that queries per order belongs in `_load_order_facts`.**
- `check_bom_raw_materials_in_stock` reads a BOM through `_bom_rm_lines`, for one BOM or many (`prime_bom_cache`). The
  Bulk Production list reads the stock of all its items at once (`bulk_order._stock_of`).
- **Stage counts come with the list** (`summary` in `get_sales_tracker`, `_count_stages`): the page calls `get_summary`
  only when they didn't (the Completed stage).
- **Activity stream:** while it is closed only the fields the badges are counted by are sent (`counts_only`,
  `_ACTIVITY_COUNT_FIELDS`: add to it a field `filter_tab_rows` starts using); the bell loads the whole rows. Changing tab
  doesn't ask again for a minute; Refresh and any filter change do.

**Filters are remembered across reloads** (per user, in this browser — `localStorage`
`dac_order_flow_filters:<user>`): tab (as before), sub-tabs, each tab's search, Last N days /
custom range, stage, Draft / Submitted pills, every table filter and the mirrored toolbar
filters. `refresh` saves on every change (sub-tab clicks too); `load_view_prefs` restores them
before the first paint and `apply_view_prefs_to_controls` puts them back into the controls (the
Merchandiser / Industry / Warehouse lists re-apply theirs when their options load). A remembered
value that no longer exists just matches nothing; Clear filters / All reset as usual. The toolbar itself
holds only Refresh · bell · Create and shares one line with the tabs (`.of-topbar`). On a desktop
the sticky strip is compact (title row without its subtitle, stage chips in one compact row,
28px filter boxes on one line) so the table gets the screen. Values live per table in `this.table_filters["<tab>.<table>"]` and go
to the server as `of_tf` JSON; each query reads its own table's with `_tf(list_key)` through
`_add_party_filter` (Customer / Supplier / Jobber / Transporter), `_add_choice_filter` (fixed options),
`_add_value_filter` (warehouse, stage) and `_add_status_filter`. So the PO table's Supplier never
filters Receipts or To Bill. One dropdown per question:

| Table | Filters |
|---|---|
| SO Approvals | Approval stage · Merchandiser · Customer |
| Sales Tracker › Sales Orders | Merchandiser · Industry · Dispatch (Not / Partly / Fully) · Customer |
| Sales Tracker › Material Requests | Ordered · Received (Not / Partly / Fully) · Type · Customer · POS |
| Embroidery FP / Panel (Tracker, Job Work) | Received · Stage · Jobber (· Customer on the Tracker) |
| Pick Lists | Status · Customer · Item (Pick Lists with a line for it; no Warehouse — all picking is from VV Puram) |
| Purchase Flow › POs | Received · Billed · Overdue · Supplier · Customer (of the Sales Order) |
| Purchase Flow › Receipts / Job Work › Sub Receipts | Billing (To bill / Billed / Returns) · Supplier / Jobber |
| Purchase Flow › To Bill | Supplier |
| Job Work › Sub POs | Received · Billed · Overdue · Subcontracting order (Made / Not made) · Jobber |
| Stock Tracker | Warehouse · Stock (In / No stock) |
| Pending DN/SI | **Waiting for invoice** (on by default: only orders with delivered qty not yet invoiced, fully or partly — billing as the primary stage or the secondary action; "All orders" = the whole queue) · Stage (Ready for DN / Needs invoice) · Customer |
| Finance › Receivables | Payment · Delivery (`_SI_DONE_SQL`) · e-Invoice · e-Way Bill · Customer · POS |
| Finance › Supplier / Jobber Payables | Payment · Receipt (`_PI_DONE_SQL`) · Supplier / Jobber |
| Embroidery Transfers | Status |
| Logistics | LR No. (Missing / Filled) · Signed copy (Missing / Uploaded) · Customer · Transporter · POS |

The older toolbar controls (Merchandiser, Approval stage, Industry, Warehouse, Transfer status, Show
POS) stay in the DOM as hidden state holders (`.of-moved`); the header shows a mirrored select
(`.of-tf-mirror`) / POS switch that sets them, so their existing server arguments are unchanged.
An option that finds what "Open orders" hides (Fully billed, Paid, Completed…) switches the scope to
All orders, and back when it is cleared. **Clear** resets one table. The activity stream ignores table filters.

The search boxes list **names only**, never ids. Records sharing a name (five suppliers called
"DAC") are one entry (`of_tf_merged`) whose value is their ids joined by `||`
(`TF_MULTI_SEP`); the server matches any of them (`_tf_condition`: `IN (…)` for a column, the
`{p}` condition OR-ed per id). The popup is kept inside the screen and long names wrap. A redraw
that replaces a focused box makes the browser "blur" the removed, empty box — `of_tf_combo_close`
ignores a box no longer in the page (as does the Link fallback), or that blur cleared the filter
just picked.

**Applying a filter.** `refresh` asks for the table's rows first and paints them; Sales Tracker's
stage counts (`get_summary`, as heavy as the rows) and the activity stream are asked for only
after that, so the requests don't compete and the table shows in about the server's own time.
While the rows load the table dims (`.of-is-loading`, a spinner by its title). Only the latest
request paints (`_req_seq` / `_summary_seq`): an older, slower answer to a filter changed again
since is cached but never painted over the newer one.

**Column headings stay in view on every screen size.** Each main table (`.of-card > .of-scroll`)
scrolls inside a box with its `<thead>` sticky; `fit_tables` sets the box height (`--of-box-h`) to
the screen below the navbar and the table's sticky title / filter strip (re-measured by a
ResizeObserver whenever that strip changes height), minus its pagination bar
and whatever the page has below the card (otherwise the page scrolls that much further and the
heading slides under the strip). Re-measured after every redraw, tab / sub-tab switch and resize.

**Phone (≤ 768px):** tabs on their own line, Refresh · bell · Create under them; search, Open /
Last N days and the table filters are in the table's **Filters** fold (the stage chips stay
visible, one swipeable line); summary cards are one swipeable row; a table's filter strip folds behind a
**Filters (n)** button in its title row (`add_filter_toggles`, open state kept per table); the
title strip is not sticky (the table's own heading is); tables take natural column widths (min
680px) and scroll sideways.

Every tab endpoint receives the page's `days`, `scope`, `search` (and
merchandiser on Approvals / Tracker). Frappe silently drops an argument a
whitelisted function doesn't declare, so a missing parameter means the
control on screen does nothing — which is how "Last 120 days" did nothing on
Pick Lists and SO Approvals. Rules now:

- **Pick Lists**: Open = Draft / Open / Partly Delivered; **All = every live
  Pick List, never a cancelled one** (a Revert to Draft leaves the cancelled
  original behind); Last N days = created in the window.
- **SO Approvals**: Last N days = order date in the window. "Open / All" is
  hidden on this tab (it lists what is pending approval), as it is on Stock
  Tracker (a live report, neither control applies).
- **Sales Tracker** stage cards (`get_summary`) receive the merchandiser too,
  so a card's count always equals what clicking it lists.

Verified by calling every tab with each scope × {7, 30, 120, 3650} days and a
search for a real document: Open ⊆ All, shorter window ⊆ longer, no closed or
cancelled row under Open, no cancelled row under All, search finds the
document, Draft/Submitted pills return only that docstatus, stage-card count
= filtered rows. Repeat that sweep after changing any tab's query.

## Submitting a draft from its row (`dashboard_submit.py`)

Draft rows of Material Request, Purchase Order, Purchase / Subcontracting Receipt, Embroidery Work
Order, Sales Invoice and Purchase Invoice get a **Submit** button (`add_submit_buttons`, run on every
redraw). Rows carry `data-docstatus` (and, for receipts and embroidery rows, `data-submit-doctype` /
`data-submit-name` — the receipt's own doctype, not the linked Purchase Receipt the row opens). The
button shows only when the user may submit that doctype (`frappe.model.can_submit`) and act on the
tab / sub-tab (`can_act`, the same rule `strip_view_only_tab_actions` applies — otherwise the two
would keep undoing each other). The prompt (`of_submit_draft_prompt`) shows the document, party,
date, total and every line, warns that submitting is final, and submits only after the tick. The
server (`submit_from_dashboard`) re-checks the doctype, act rights, submit permission and that it is
still a draft, then calls `doc.submit()`, so every server-side rule of a form submit applies. Sales
Invoice / Purchase Order / Embroidery Work Order then get the usual "Print it now?" prompt.

Not offered for Sales Orders (approval workflow) or Pick Lists ("Submit Pick List" review).

## Draft / Submitted filter pills

Several sub-lists mix Draft (`docstatus = 0`) and Submitted (`docstatus =
1`) documents together with no way to see just one or the other: Purchase
Flow's POs and Receipts, Job Work's Sub POs / Sub Receipts / both
Embroidery Work Order sub-tabs, Sales Tracker's Material Requests
sub-tab, and Finance's Receivables / Supplier Payables / Jobber Payables. Each of those now has an **All / Draft / Submitted** filter-pill
row (`of_docstatus_pills`) directly above its table.

- **Counts, not guesses**: each pill's number comes from
  `_docstatus_pill_counts` (order_flow_api.py), which re-runs the exact
  FROM/JOIN/WHERE the sub-list's own paginated query already uses — minus
  its own docstatus condition — grouped by `docstatus`. A pill's count can
  therefore never disagree with what clicking it actually returns. For a
  UNIONed sub-list (Receipts = Purchase Receipt + Subcontracting Receipt),
  it counts each document once across both doctypes, not once per doctype.
- **The Draft pill only appears when there's a reason to click it** — a
  draft actually exists right now, or the viewer already has Draft
  selected (so "All" stays one click away even if the last draft was just
  submitted while the tab was open). This was the specific ask driving the
  feature: don't show a permanently-empty choice.
- **Selection lives in `this.docstatus_filter[tab][sublist]`** (`''` /
  `'draft'` / `'submitted'`), sent to the server as a `<sublist>_docstatus`
  arg (`po_docstatus`, `receipt_docstatus`, `ewo_fp_docstatus`,
  `ewo_pn_docstatus`, `mr_docstatus`, and on Finance `sales_docstatus`, `supplier_docstatus`,
  `jobber_docstatus`) via `build_docstatus_args` and folded
  into the refresh cache key so switching pills is treated as a distinct
  fetch. `_with_docstatus` turns a selection into the extra SQL condition;
  `''`/anything else leaves the query exactly as it was before this filter
  existed (both docstatuses mixed together).
- **Deliberately not applied everywhere**: Purchase Flow's "To Bill"
  sub-tab lists only submitted Purchase Receipts, so no pill there. The Pick
  Lists tab was considered and explicitly left out for now.

## Print right after creating (`public/js/print_prompt.js`)

Loaded on every desk page (`app_include_js`). The user is asked "… is created. Do you want to
print it now?" when the paper has to go with the goods or the bill:
- a **Sales Invoice** or an ordinary **Purchase Order** is submitted (a **subcontracted** PO is
  not — what goes to the jobber is its Subcontracting Order);
- a **Subcontracting Order** is created by the PO's send-raw-material dialog
  (`create_subcontracting_docs`, which inserts and submits it) or submitted from its own form —
  printed in "Subcontracting Order Print Format 3", DAC Letter Header, as Order Flow's `of_print_sco`;
- an **Uniform Embroidery Transfer** is first saved;
- an **Embroidery Work Order** is created from the PO's Full Piece dashboard, the Sales Order's Send
  to Embroidery or the Embroidery Transfers tab;
- a **Panel** Embroidery Work Order reaches **Step 2 — Sent to Panel Jobber** or **Step 4 — Returned
  to Jobber (Closed)** (the PO's panel dialog and Order Flow › Job Work › Embroidery - Panel), when
  the panels leave us — not at Step 1 (Initialize Batch), when they have only come in.

Yes opens the same PDF as the Print buttons (`dacs_print_url`: work orders in "Embroidery Work Order
Print Format" (it shows the panel jobber), POs in "Purchase Order Print Format", others in their
default format). The Embroidery work order tables (Full Piece / Panel) have a
**Notes** column showing the full notes (`of_ewo_notes_html`: one line per entry, the date of
each "• <date time>: Status changed…" entry in bold; the box scrolls past ~7 lines), and Embroidery Transfers rows have a
Print button.


## Embroidery Transfers: Embroidery Work Orders of work type Stock Transfer

An embroidery transfer is an **Embroidery Work Order** with **Work Type = Stock Transfer** (user,
03-11-2026: one doctype, one number series EM/26-27/00001 — financial year, see naming-series.md — and one track for the client). Full Piece and Panel work
orders are unchanged: every field, check and function below applies to Stock Transfer only
(`EmbroideryWorkOrder.is_stock_transfer`), and the Full Piece / Panel lists and counts
(`order_flow_api._ewo_lists`' base condition), stock_hold and `held_at_jobber_by_item` (Full Piece + Sales Order only)
never see a transfer. Unlike Full Piece / Panel (tracking only), a transfer **moves stock**.

- **Fields (Stock Transfer only):** the jobber is the **Full Piece Jobber** (so the work order print shows
  it); the lines are the Items table — Item = the plain item sent, **Same Item**, **Comes Back As**, UOM,
  qty sent (Ordered Qty) / received / pending; the **Stock Transfer** section — From / WIP (at the jobber) /
  To (last) warehouse, Stock Entry sent / last received, Date Received, Total Qty Sent / Received; the
  **Receipts** table (*Embroidery Work Order Receipt*: date, item, qty, warehouse, Repack Stock Entry).
  The controller keeps pending, totals, % received and the status (Open → Partially Received →
  Completed, with Completed On) on save and on every receive (`before_update_after_submit` — a received
  transfer is a submitted work order being updated). The tab still shows Sent / Partially Received /
  Received / Cancelled (`uniform_transfer_api.TAB_STATUS`).
- **Create Transfer** (`create_embroidery_transfers`): a lines table with each line's free stock and
  a summary (on hand, held for Sales Orders with the holding orders, free, sending). One Stock Entry
  moves every line to the jobber's WIP warehouse and **one** submitted work order holds them all. Only
  free stock may go: `_free_stock` = on hand − what stock_hold allocates to Sales Orders (Pick Lists,
  embroidery at the jobber, raw-material earmarks; held only in the hold warehouse). No override here.
  The **Embroidery Jobber** is required: only suppliers ticked Is Jobber (and not disabled) are listed,
  and the server refuses any other. A Stock Transfer typed in the work order form is refused — it would
  move no stock; it is made only here (`flags.from_transfer_api`).
- **Its Stock Entries explain themselves.** The sending Material Transfer's Remarks read "Embroidery Transfer
  EM/… — sent to <jobber>. Notes: …", each receipt's Repack "… — received back from <jobber>. Notes: …"
  (`uniform_transfer_api._remarks`; the work order is inserted as a draft first so the entry has its number before
  it is submitted). The Stock Entry form shows the same at the top — transfer link, jobber, status, notes — read
  from the transfer (`transfer_of_stock_entry`, `public/js/stock_entry_embroidery.js`), so entries made before the
  Remarks were filled show it too; the Item Stock Ledger page labels them Sent for / Back from embroidery
  (docs/item-stock-ledger.md).
- **Print** (the row's print button, and "print now?" after sending): **Embroidery Work Order Print
  Format**, as every work order — Issued To the jobber with their address, Work Type Stock Transfer, the
  qty sent per **Item Type** of the plain items, total, notes as remarks, signatures.
- **Receive** (`receive_embroidery_transfer(transfer_id, lines)`): every pending line with "Received
  now" and **its own warehouse** (a "same warehouse on every line" shortcut fills them). Each received
  line gets its own Repack Stock Entry (plain item out of WIP, embroidered item into that line's
  warehouse) so each item's valuation is its own, and its own row in Receipts (with the item and the
  line it belongs to). Lines can come back in parts, any number of times.
- **The tab** lists one row per transfer with its lines ("plain → embroidered × qty (n back)") and the
  jobber over the route; the search box also finds a jobber's name; expanding a row shows the Items with
  sent / received / pending and the receipt history. Its activity feed shows the transfer events (an
  Embroidery Work Order event with no Sales Order, status "Stock Transfer …"); Job Work's feed leaves them out.
- **Cancelling a transfer undoes its stock** (`EmbroideryWorkOrder.on_cancel`): its receipt Repack
  entries (newest first) and then the sending Material Transfer are cancelled (a draft entry is
  deleted) — on cancel, not before, since the submitted work order's links block their cancel. If an
  entry can't be cancelled (e.g. the embroidered items were already used) the cancel is refused and
  nothing changes. Staff cancel a transfer by the standard form **Cancel** (whoever has the Cancel
  permission on Embroidery Work Order) and then make a fresh one by hand. (An in-dashboard Cancel button
  plus a "create a duplicate of a cancelled transfer" were built and then **shelved** — re-creating a
  transfer with the same quantity didn't serve the real reason for cancelling, a wrong qty; the
  `uniform_transfer_api.cancel_embroidery_transfer` / `duplicate_embroidery_transfer` / `guard_transfer_cancel`
  functions are kept, UNWIRED, to revive later.)
- **The quantities are frozen on the form** (`uniform_transfer_api.setup_transfer_form`, after_migrate):
  Ordered / Received / Pending Qty (and Source Pick Lists) are **read-only** on the Embroidery Work Order
  form — they are set by Create Transfer and Receive (server-side), never hand-typed, so a stray edit on
  the submitted / received form can't corrupt the receive maths. (Read-only Property Setters, not an
  allow_on_submit change — the Receive flow still saves `received_qty` server-side.)
- The old **Uniform Embroidery Transfer** doctype (numbered 1, 2 …) is no longer used by the tab; its
  records stay as they were.

## Stock Tracker: VV Puram first; held, free and ordered spelled out

Counts are for **VV Puram - IND** only (`OF_MAIN_WAREHOUSE`, the store orders are picked from). The
Warehouse box is **locked to VV Puram and read-only** (user, 04-12-2026): the Stock Tracker is a
single-warehouse view, so it never switches warehouse or shows "All". Stock in the other warehouses is
reached by **opening an item** (its "Other warehouses" detail), not from the toolbar. `stock_warehouse_filter`
is pinned to `OF_MAIN_WAREHOUSE` (the select is disabled, a stale saved choice is ignored on load), so
`get_stock_tracker` is always called for VV Puram. Per item: **On hand · Held for orders** (with a
one-line breakdown) **· Free now · Ordered, not picked · Free after open orders · Other warehouses**
(stock elsewhere, not counted). Opening an item shows the held breakdown by kind (each number opens its
documents) and the stock in the other warehouses.


`get_stock_tracker` returns per item and per warehouse (and the page shows, with a legend and a
click-through to the documents behind each number — `get_stock_reservation_details`):

| Column | Meaning |
|---|---|
| On hand | `Bin.actual_qty` |
| Draft Pick List | stock_qty of draft Pick Lists (not Completed / Cancelled) |
| Picked (submitted) | picked − delivered on submitted Pick Lists |
| At embroidery | goods at the embroidery jobber from a Sales Order's own stock (stock_hold, hold warehouse only) |
| Bought for an order | raw material earmarked for a Sales Order (stock_hold, hold warehouse only) |
| **Free now** | On hand − the four held columns (never below 0; "held N more than on hand" when over-held) |
| Ordered, not picked | submitted Sales Orders still to deliver (`Bin.reserved_qty`) − what Pick Lists cover. **Draft Sales Orders are never counted** (ERPNext books stock only on submit) |
| Free after open orders | Free now − Ordered, not picked; negative shows as "short N" |

The held columns are the same holds the Stock Hold guard and the embroidery transfer's free-stock
check use, so "free" means the same everywhere. Expanding an item shows these columns per warehouse.

## The stage on the Sales Order list (and form)

The Sales Tracker's stage is stored on each Sales Order (`so_stage.py`) so the plain Sales Order
list can show and filter by it:

- **Fields** (read-only, no copy): **Order Stage** (Select — the Stage bar's names: Draft (Awaiting
  Approval), Rejected, Nothing Raised Yet, MR Raised, Awaiting Stock (PO), In Job Work, Embroidery,
  Receiving (Draft PR), Stock Arrived, Draft Pick List, Ready to Dispatch, Dispatched — Invoice
  Pending, Completed, Closed, Cancelled), **Stage Detail** (the tracker's full label, e.g. "Stock
  Arrived — Create Pick List — Partial Delivery"; a draft's approval state; "Rejected by X: reason"),
  **Also Needs Invoice**, **RM Ready for Subcontract PO**. Added by patch `so_order_stage`, which also
  fills every order.
- **Same rules, not a copy:** `refresh(names)` runs `_get_tracker_rows(names=…)` (those orders, any
  date, no tab filter or user scoping) and maps `stage_key` to the option (`STAGES`).
  `partially_delivered` / `partial_rm_shortage` / RM-ready read "Nothing Raised Yet", as on the Stage
  bar. Closed status → Closed; a rejected draft → Rejected.
- **Kept current:** `broadcast_order_flow_change` enqueues `refresh` for the orders it names (after
  commit: a DN's on_update runs before per_delivered moves); Sales Order `on_change` covers Close /
  Re-open / Hold (status by db_set, no on_update); hourly `refresh_open` catches stock arriving for an
  item, which changes orders the receipt doesn't name. Stored with `db.set_value` (no modified, no
  hooks) plus `list_update`, so an open list redraws. Overdue is not stored (it changes with the
  date): filter Delivery Date.
- **List** (`sales_order_list.js`): a coloured Order Stage column (Stage Detail on hover; "+ Needs
  Invoice"; a rejected order shows who and why), and a Stage bar with counts above the list —
  `get_group_by_count` under the list's other filters; a click filters, a second click clears.
- **Rejected:** Status says Rejected instead of Draft in the list and form header (`get_indicator`
  with `has_indicator_for_draft`). `so_stage.rejection` reads who / when from the workflow's
  "Rejected" comment and the approval step and reason from `reject_sales_orders`' note written with
  it (a Reject without a reason → "not given"). The SO Approvals › Rejected Orders rows show the same
  (`get_pending_approvals` attaches `rejection`): "Reason: …" and "by X · date", to **everyone who
  sees the row**. It used to be only System Manager, the order's creator and its merchandiser, so an
  Admin / Super Admin / final approver without System Manager (Anuj) saw no reason.
- **Who passed it on (SO Approvals rows):** under the Approval Stage pill, one compact block
  (`of_approval_trail_html`): "Approved by X" + time once past the merchandiser, "Sent by Y" + time —
  merged into "Sent & approved by X" when the same person did both within 10 minutes — a small
  "Details missing" tag when `verify_customer_details` was skipped, and the note only when it has at
  least two letters / digits (the skip box forces some text, so "." / "," / "n" are common). A final
  approver sees who approved before them. `so_stage.approval_trails`
  (one query for the page, via `get_pending_approvals`' `approval_trail`) reads the workflow's own
  comments (content = the state moved to, owner = who): the latest move to Pending Merchandiser
  Approval, and the latest move to Pending Final Approval after it; the "Merchandiser Approved…"
  note is matched to that move within 2 minutes, before or after (verify_customer_details writes it
  just before the move).
- **Form:** `get_so_approvers` returns `stage` (`so_stage.for_form`, recomputed on open), and the
  headline shows the Order Stage (submitted orders) or a red "Rejected at … by … on … — Reason"
  (`so_stage_alert_html` in `sales_order.js`).

## Performance — why the tracker stays fast as data grows

`get_sales_tracker`, `get_summary` and `get_billing_flow` all run `_get_tracker_rows`, which computes
each order's stage (`_compute_stage_info`) for *every* matching order, and the stage of a not-yet-sourced
order asks "could its BOMs be made from stock now?". Two things keep that from becoming a per-order query
storm, and **must not be undone**:

- **BOMs are read in bulk, never `frappe.get_doc("BOM", …)`.** `_rm_ready_for_sco` reads every BOM it
  needs from `tabBOM Item` in one query; `check_bom_raw_materials_in_stock` reads `tabBOM Item` +
  `tabBOM.quantity` for the one BOM it's asked about. `get_doc` hydrates every child table of the BOM
  (items, operations, scrap, exploded items) — with thousands of BOMs that was the single biggest cost
  (~3k queries per tracker load). The columns read are the only ones used, so this is value-identical.
- **One request-level BOM cache (`_request_bom_cache` in `custom_script.py`).** `check_bom_raw_materials_in_stock`
  shares one BOM-explosion + stock snapshot across every call in a page load (the tracker checks many
  orders against the same BOMs), instead of a fresh cache per Sales Order. A snapshot against current
  `tabBin` is the existing contract, so sharing it changes no result — the DB doesn't move mid-request.
- **Indexes on the hot join/filter columns** (`patches/order_flow_perf_indexes.py`, add-only): `tabPick
  List Item.sales_order` / `.sales_order_item`, `tabCustomer.custom_merchandiser_user` / `.industry`,
  `tabSubcontracting Order.purchase_order`, `tabEmbroidery Work Order.saels_order_id` / `.purchase_order`,
  `tabMaterial Request Item.sales_order`. None were indexed; each was a full scan that slows with every
  new row and competes with other users' scans — exactly the "slower with more data / more users" case.

Together these cut the three heavy calls from ~5–6 s to ~1.4 s each on the current dataset, and the
indexes matter most under the growth and concurrency that a single warm timing doesn't show. The two
heavy calls on a tracker refresh (`get_sales_tracker` + `get_summary`) are deliberately **not** merged
or cross-request cached — that would risk showing stale counts — so keeping each call cheap is the lever.

## Export to Excel (every table, all matching rows)

Every data table on the dashboard — every tab and every sub-tab — carries an **Export** button at
the right end of its card head, placed by `inject_export_buttons()`. The button is role-gated:
it only appears when `get_order_flow_permissions().can_export` is true, which is
`order_flow_permissions.can_export()` — Admin Settings › **Dashboard Export to Excel — Allowed
Roles** (`of_export_roles`). That field empty means **Admins only** (a deliberately conservative
default for a button that pulls a whole table to a file); Administrator and Admin always have it.

The export is **what the table shows, in full** — not just the visible page:

- Pressing Export re-fetches the active tab with the list's `page_size` blown open (100000), so
  every matching row paints. All tabs return the complete set this way (`_paged_query` has no cap);
  the Sales Tracker is bounded by its existing, surfaced `_TRACKER_ROW_CEILING` (5000), the same cap
  the on-screen view already respects.
- It then scrapes the freshly painted, fully-filtered table (`of_scrape_table`) rather than running a
  parallel server-side exporter, so the file can never drift from the eleven tabs' displays. Scraping
  routes through the one paint chokepoint (`paint_keeping_view`), which re-applies the client-only
  "Only Bulk" filter; server-side filters (days / scope / search / category / docstatus / the
  per-table selects / party) ride along in the re-fetch; the Bulk Production in-card search / Status /
  stage / category filters are re-applied before the scrape. Rows hidden by a filter and the **Action** column are dropped, so the
  file matches the filtered view — but every matching *row* is included (the page size is blown open
  first), not just the visible page.
- **Cells export in full, not truncated to the on-screen "+N more".** A collapsed link column keeps
  its overflow in a hidden `.of-links-extra` div, which `of_cell_text` still reads (via `textContent`,
  which ignores `display:none`), so the whole list lands in the file; only the "+N more" / "Show less"
  toggle labels (`.of-links-toggle`, `.of-stage-more`) are stripped as control chrome. Separate
  expansion **rows** (item-breakdown sub-tables behind a row's expander) stay out of the export — they
  are a nested structure, not the row's own columns, and flattening them would garble the sheet.
- The rows are POSTed to `order_flow_api.export_table_to_excel`, which **re-checks `can_export()`**
  (so a forged client that never saw the button still can't export), builds the `.xlsx` with
  `make_xlsx` — the letter head on top, the table's name as title, the header row bold, columns fitted
  (`export_letter_head.xlsx_letter_head`, docs/export-letter-head.md) — and returns it base64 for a
  browser download. The table then snaps back to its normal page.

Values export as the displayed text (₹-formatted, "Sent X · Received Y", etc.), faithful to the
display but with each cell's full list rather than its collapsed form. The button is injected
post-paint and touches no `of_card` call site, so no table's own rendering is disturbed.
