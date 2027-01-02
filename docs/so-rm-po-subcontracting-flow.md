# Sales Order → Raw Material → Purchase Order → Subcontracting flow

## The chain

A Sales Order line for a BOM item doesn't get delivered directly — it gets
produced through a subcontractor:

```
Sales Order Item (qty, bom_no)
  → BOM explosion → raw material need (Fabric, Buttons, …)
  → raw material sourced: already in stock, or via Material Request / plain
    Purchase Order, or already sent to a subcontractor on an earlier round
  → a subcontracted Purchase Order (service item + fg_item + BOM + qty)
  → "Create SC" → Subcontracting Order + a "Send to Subcontractor" Stock
    Entry (the RM physically leaves VV Puram for the jobber)
  → Subcontracting Receipt (the jobber returns the finished good; this is
    what actually consumes the supplied RM and credits FG stock)
  → Pick List → Delivery Note / Sales Invoice
```

Warehouses: `VV Puram - IND` is the main stock warehouse everything is
scoped to; `Jobers Warehouse - IND` is where supplied RM sits while a
subcontractor is working on it.

## Price Check on the Purchase Order

`custom_price_check_html` shows, per item on the order: the buying **price
list** rate, what **this supplier** last paid, and what **other suppliers**
last paid — so the rate being entered can be judged against the alternatives
instead of taken on trust.

- **A Best Price column, not a verdict.** An earlier version judged each row
  in words ("Best available" / "cheaper elsewhere") and was removed as
  unclear. What replaced it is the number itself: the cheapest rate anyone has
  actually charged — this supplier included — with who charged it. On a tie
  this supplier wins, since there is nothing to gain by suggesting a switch at
  the same rate.
- **Suppliers are sorted cheapest first**, then truncated for display. The
  sort decides which survive the cut, so sorting by rate keeps the ones worth
  seeing rather than whichever was billed most recently; the remainder is
  summarised as "+N more supplier(s), all dearer". Each gets its own aligned
  line — laid out inline, several ran together on one wrapped line and nothing
  could be compared at a glance.
- **Reads the items ON THE FORM.** Passing the saved `purchase_order` made the
  server fetch its items from the database, so a row added since the last save
  was invisible and the table only caught up after saving. The client always
  sends the current item list.
- **Submitted Purchase Orders only.** A draft is somebody's proposal, not
  evidence of a price ever agreed; quoting one back as history would make a
  typo look like a precedent.
- **One row per supplier** — their most recent rate. A supplier-specific Item
  Price beats the generic one for the same list, matching what ERPNext itself
  applies.

**Only on a non-subcontracted PO.** A subcontracted PO's rows are the
service/raw lines of a job-work arrangement, priced by that arrangement rather
than by a market comparison, so a "who is cheaper" table there compares the
wrong thing.

**Role-gated, and default-DENY.** `can_see_po_price_check` reads
`Admin Settings > Price Check — Allowed Roles`. Unlike the Order Flow tabs,
where an empty role list means *everyone*, an empty list here means **nobody**:
what a supplier charges, and what rivals charge for the same item, is a
deliberate disclosure and must be switched on for named roles. Administrator
and `ADMIN_ROLES` always see it, so the feature cannot become
unadministrable. The gate is enforced in the endpoint, not just the form — it
returns `allowed: false` with no rows, so the data cannot be reached by
calling it directly.

Note when testing this: saving **Admin Settings commits** (its `on_update`
regenerates a derived Custom Role), so a `frappe.db.rollback()` will NOT undo
a role change made in a test.

## A non-transfer MR must not carry a Source Warehouse

`Material Request Item.from_warehouse` ("Source Warehouse") only means
anything on a **Material Transfer**. Its `depends_on` is
`eval:parent.material_request_type == "Material Transfer"` — and `depends_on`
*hides* a field, it never clears what is already stored in it. So an MR that
was a Material Transfer for even a moment, or had its type switched after
rows were added, keeps a `from_warehouse` that nobody can see on the form.

That invisible value is not harmless. `make_purchase_order` maps MR → PO
with `get_mapped_doc`, which copies same-named fields across by default, and
`from_warehouse` is absent from the explicit `field_map` precisely because
nobody expected it to be set. It lands on the Purchase Order Item, where
`buying_controller.validate_from_warehouse` throws **"Row #N: Accepted
Warehouse and Supplier Warehouse cannot be same"** the moment it equals that
row's target warehouse — leaving an MR that looks completely normal on
screen but cannot be converted to a PO at all.

Two hooks, because one is not enough:

- `clear_mr_from_warehouse_unless_transfer` — a Material Request
  **`before_validate`** hook, clearing `from_warehouse` on every row of any
  non-transfer MR, so what is stored matches what the form actually shows.
  It must be `before_validate`, not `validate`: Material Request extends
  `BuyingController` too, so the controller's own `validate_from_warehouse`
  rejects an equal-warehouse row *before* a plain `validate` hook would
  ever run, turning a cleanable value into a hard save error.
- `clear_po_from_warehouse_when_same_as_target` — a Purchase Order
  **`before_validate`** hook, dropping `from_warehouse` when it equals that
  row's own target warehouse.

The PO-side one is what actually rescues **existing** data. Cleaning the MR
only helps MRs saved from that point on, and a Material Request that is
already submitted is never re-saved — so every MR already carrying the
stale value would still refuse to become a PO. It is safe precisely because
the only case it touches is the meaningless one (a move from a warehouse to
itself) that ERPNext was about to reject anyway; a genuine source warehouse
that differs from the target is left alone.

## Neither a PO nor an MR may exceed the Sales Order line's own need

The cap applies to **both** documents, or it isn't a cap: blocking it only on
the Purchase Order side left it walkable by requesting the excess on a
Material Request and converting that to a PO, arriving with the over-order
already baked in. `guard_po_item_not_over_so_need` and
`guard_mr_item_not_over_so_need` enforce it on save; both are scoped strictly
to rows carrying a `sales_order_item` link.

`get_so_item_commitment` is the shared measure of what a line already has
against it:

    committed = every PO raised against the line
              + every MR against it not yet turned into a PO (qty - ordered_qty)

Counting an MR's full qty *and* the PO it became would count one requirement
twice. `ordered_qty` is what ERPNext moves as an MR is converted — **but only
when the PO is SUBMITTED**. A draft PO raised from an MR therefore leaves the
MR reading fully open while its own qty already counts, and the line reads
double (verified: a 10-unit line showed `committed: 20`). Draft PO rows are
netted off against the MR row they came from
(`Purchase Order Item.material_request_item`) to close that window; submitted
POs need no such treatment because `ordered_qty` has moved by then.

**Name the documents holding the qty.** A total alone reads as unexplained
when it blocks something — "ordering 8 takes the total to 18" looks wrong to
someone ordering 8 against a line of 10, until they learn a **draft** Purchase
Order for the full 10 already exists. `get_so_item_commitment` therefore
returns a `docs` list, and both the guards and the on-form note print it:

> **Item 1 without BOM** on Sales Order **SAL-ORD-2026-00121** needs 10, and
> 10 is already on:
> **PUR-ORD-2026-00110** (Draft, 10)

That points straight at what to do — usually "work on that draft instead of
starting another" — which no amount of restating the arithmetic would have
conveyed. Drafts are deliberately counted (two drafts would over-order the
moment both were submitted) and are labelled as drafts precisely because the
remedy for one differs: edit or delete it, rather than add a row.

Where nothing is left, the message says "remove this row — the line has
nothing left for a linked row" instead of "reduce this row to 0 or less",
which is not an instruction anyone can follow.

**The remedy is part of the message, spelled out as an action.** A row with no
Sales Order reference is completely unrestricted — nothing counts it as
serving the order, since all the coverage math keys off the link and never a
bare item_code match. All four surfaces (both server guards, the typing
warning and the on-form note) therefore say the same concrete thing:

> add the **same item again in a new row** and leave that row's Sales Order
> field blank — a row not tied to the order is unrestricted.

Earlier wording ("add it as a separate item row with no Sales Order
reference") described the outcome rather than the steps, and left the reader
to work out that the item may simply be repeated. Keep these four in step:
a remedy stated differently in different places reads as different rules.

`so_qty_cap.js` (shared by both forms via `doctype_js`) puts the limit on the
form and nothing more. It deliberately does **not** validate as the qty is
typed: an earlier version popped a dialog on every qty change, which fired
during ordinary editing — a qty passes through over-limit values on its way to
a valid one, and reducing an existing over-limit row triggers it too, so the
warning appeared when nothing was wrong yet. Showing the ceiling up front and
letting the save be the moment of truth is quieter and just as safe, because
the server guards refuse the save either way.

The note is refreshed on `refresh`, on **`validate`** (i.e. every save
attempt), and — debounced — as rows are added, removed or re-quantified. The
`validate` refresh is what makes the note dependable at the moment it matters:
when the server guard refuses a save, the figure sitting beside that error is
the current remaining allowance, not whatever it read when the form was
opened. A debounced *note* is fine to run while someone works; the removed
dialog was not.

The note is **one line**, carrying every figure that matters:

> Item 1 without BOM — order 10 · already 10 · this one 9 · **left 0**

That is: what the order asked for, what is already raised against it
elsewhere, what this document adds, and what remains. A bare "Item: 0" was
shorter but said nothing about how it reached 0. At most two items are named,
the rest counted; which documents hold the "already" figure is on the hover,
and the save-time error states it in full regardless.

**The note must count exactly what that form's own guard counts.** On a
Purchase Order that is other **Purchase Orders only** — because a PO raised
from a Material Request *converts* that request rather than adding to it.
Counting the open MR as well double-counted the qty being converted: an MR of
10 with 9 on this PO read "already 1 · this one 9 · **left 0**" when 1 can
plainly still be added, taking the PO to 10 and the MR to nil. On a Material
Request the guard counts POs plus other unordered MRs, and the note follows,
because a second request genuinely IS extra demand. Verified against the
draft PO drawn from a 10-unit MR: 9 on the form leaves **1**, 10 leaves 0.

`get_so_item_commitments` returns the line's allowance **excluding the
document being edited** — so it is not yet the answer. Whatever this form
already puts against the same line must come off it, or a form already holding
the full allowance still advertises it as available. Summing every row that
shares the line is also what makes the multi-row case right: two rows of 3 and
2 against a 5 allowance leave **0**, not 5 each (verified). On a subcontracted
Purchase Order the row figure is `fg_item_qty`, matching the server guard.

The note always names **where the allowance went**, because "0 allowed" on its
own reads as if the order wanted nothing — which is never the reason it is 0:

> **Item 1 without BOM**: **nothing left** *(order needs 10 · 10 already on
> other documents · 11 on this form)*

Both causes are stated, so the figure can be reconciled rather than
disbelieved.

Two mechanics to keep in mind when touching this:

- **`frm.set_intro` APPENDS.** Frappe's `layout.show_message()` appends a
  block on every call and only clears when passed an empty value, so the note
  must be cleared before it is set or each refresh/validate/row-change leaves
  another stacked copy on the form (it did — three at once).
- **Every exit path clears.** No linked rows, no commitment data, or a
  submitted document must all reset the note, or a banner from an earlier
  state persists after it stops being true.

Two earlier attempts explained the rule instead ("rows linked to a Sales Order
line are capped at what that line still needs…") and left the reader to work
out what it meant for them — the number they can actually enter is the thing
worth saying. `get_so_item_commitments` fetches every linked line's remaining
allowance in one call, excluding the document being edited, so the figure is
"what you may put on THIS document". A line with nothing left says "nothing
left" rather than "max 0", and the banner turns orange. The reasoning stays on
the hover, and the full arithmetic appears in the error itself when a cap is
actually hit. It deliberately does **not** auto-correct the typed number —
silently rewriting an entry hides the problem and loses the figure the user
meant to record elsewhere. The server guards remain the enforcement.

## Adding a subcontract row by hand (Finished Good first)

On a subcontracted Purchase Order a row can be typed straight into the grid: the **Finished Good** column comes
first, and picking it fills the row's service **Item** (e.g. Stitching Charges), **Qty** and **UOM** from the
item's Subcontracting BOM, then the BOM (asked when the Finished Good has more than one active BOM).

ERPNext's own `fg_item` handler (erpnext `purchase_order.js`) set item_code, qty and uom back-to-back without
waiting. Each starts its own price fetch (`get_item_details`, `apply_price_list`); they finished out of order and
the last one wrote Rate 0 after the Price List Rate (₹250) was already in — ERPNext's rate rule then records the
gap as a **100% discount** (Discount Amount = Price List Rate). Saving stopped with "Rate cannot be zero"
(`custom_script.validate_non_zero_rate`), and a Price List Rate typed over it kept the ₹250 discount amount
(₹500 → "50%", Rate 250). Nothing gave a discount — there are no buying Pricing Rules; it was only the order in
which the fetches landed. Picking the Item first, the Add Subcontract Item dialog and rows made from an order
(`build_subcontract_item_row`, server-built) were never affected.

`public/js/purchase_order.js` switches core's handler off (`frappe.ui.form.off("Purchase Order Item", "fg_item")`
— the app's doctype script loads after core's) and its own `fg_item` handler runs the same three steps, **each
awaited** (`po_fill_service_row_from_fg`), before the BOM pick. If an ERPNext update renames
`get_subcontracting_boms_for_finished_goods` the fill is skipped (the Item is then picked by hand) rather than
breaking; after an ERPNext update re-run `.scratch/po-subcontract-row-rate/min.py` (bench root: new subcontract PO,
Finished Good then Item / Finished Good only / Item first / plain PO — every row must end Rate 250, no discount).

Accounting: a Purchase Order posts nothing to the ledger, and a zero-rate line can't be saved, so no wrong amount
reached a receipt, invoice or stock value. A line whose Price List Rate was raised to cover the discount (₹500 less
50%) has the right Rate and amount; only its Price List Rate / discount read oddly — set it back to the real price
with no discount.

## A Purchase Order can't order more than its own Sales Order line needs

`custom_script.guard_po_item_not_over_so_need` (Purchase Order `validate`)
blocks saving a PO row linked to a Sales Order line (`sales_order_item` set)
when the TOTAL ordered against that line — this row plus every other
draft-or-submitted Purchase Order Item already referencing the same
`sales_order_item` — would exceed that line's own `qty`. Over-ordering at
entry time is exactly what forces every one of the downstream defenses
this app already carries: `create_putaway_picklist`'s own allocation cap,
the Item Stock & Action Plan widget's "shortfall vs already-on-order"
reconciliation. Blocking it here is simpler than reconciling it after the
fact in every place it could resurface.

Deliberately scoped to rows that actually carry a `sales_order_item` link
— a row for the very same item added to the very same PO WITHOUT that
link (general stock, a different customer's need, anything not claiming
to serve this SO line) is entirely unrestricted, and correctly so: no
RM/coverage query anywhere in this app attributes qty to a Sales Order by
bare `item_code` match — all of them key off `sales_order`/
`sales_order_item` (see `get_item_stock_details_bulk`'s own PO/receipt
queries above, and `_EVENT_SQL`'s `is_rm_tier` in `order_flow_api.py`), so
an unlinked row was never going to be miscounted as fulfilling this SO's
need in the first place.

Verified live: a 600-qty SO-linked row against a 500-qty line is blocked;
an unlinked 600-qty row on the same PO for the same item is unaffected; a
500-qty SO-linked row (exactly the line's need) succeeds; a second,
separate SO-linked PO for even 1 more unit on top of that already-full
line is also blocked (checked against ALL existing draft/submitted POs for
that line, not just rows on the current document).

## A Purchase Receipt auto-creates a Pick List — capped to what the SO needs

`purchase_order.create_putaway_picklist` (hooked on Purchase Receipt
`on_submit`) auto-drafts a Pick List for whatever a PR just brought in
against a Sales Order — that PL's own qty must never exceed what the SO
line actually still needs, for two independent reasons discovered live:

- **A single receipt bringing in more than the SO needs** (a 600-qty PO
  with only a 500-qty SO line — over-ordered batch size, supplier MOQ,
  etc.) must allocate only the SO's genuine remaining balance to that
  Pick List; the rest stays in stock, unallocated, available for other
  orders. Tracked per this-hook-invocation via `allocated_so_far`.
- **Two SEPARATE receipts, each arriving before the other's Pick List is
  submitted** (300 landed via one PR, then another 300 via a second PR,
  both against the same 500-qty line, before either auto-created Pick
  List was submitted) — confirmed live to auto-create TWO Pick Lists
  totalling 600 for a line that only needed 500. `Sales Order Item.picked_qty`
  alone can't catch this: it only updates once a Pick List is actually
  *submitted* (`validate_picked_items`, on submit) — a still-draft Pick
  List from moments ago reads as "nothing reserved yet". Fixed by also
  querying `Pick List Item` directly for every draft-or-submitted row
  against this exact `sales_order_item`, and — since a draft row's own
  `picked_qty` is *also* still unset at this point, only its `qty` is —
  summing `CASE WHEN docstatus = 1 THEN picked_qty ELSE qty END` rather
  than `picked_qty` alone.

Both checks combine into one `already_covered` figure: whichever is
greater of `delivered_qty` and this now-accurate existing-reservation
total, capped at the line's own `qty`. Verified live: two separate 300-qty
receipts against a 500-qty line now correctly produce Pick Lists totalling
500, not 600.

## Cancelling or deleting a Sales Order cleans up its Pick Lists

Cancelling a Sales Order does nothing to Pick Lists pointing at it, ERPNext
or otherwise. Left alone, a still-draft Pick List against a cancelled order
keeps showing in the widget's **Picked (Others)** column as a live stock
conflict — "this qty is held for Customer X, Sales Order Y" — for an order
that is cancelled and will never ship.

`sales_order_on_cancel` → `_cleanup_pick_lists_for_cancelled_so`, and
`sales_order_on_trash` → `_cancel_pick_lists_before_so_delete` (both in
`custom_script.py`) apply the same rule, by Pick List docstatus:

- **Draft** — deleted outright. It never picked or reserved anything real,
  so there's nothing to un-submit and nothing worth keeping as a record.
- **Submitted** — cancelled, not deleted: it did reserve stock, so it stays
  as an audit record while releasing what it held. (On the *delete* path
  this is also a hard requirement — ERPNext's own `Pick List.on_cancel()`
  reloads the Sales Order, so a Pick List left live against a deleted order
  can never be cancelled again.)

A Pick List can legitimately span **several** Sales Orders, so "this order
is cancelled" is never on its own a reason to destroy the whole document —
that would take the other, still-live orders' picking with it. Only a Pick
List belonging entirely to the cancelled order is deleted or cancelled
outright; a mixed one has just this order's rows dropped (draft), or is
left intact and logged (submitted, where rows can't be edited).

Independently of any cleanup, the widget's own conflict query filters out
`Cancelled` orders (and `docstatus = 2`) per row, so a cancelled order can
never be reported as a live conflict even from older data the cleanup
never ran against.

## Item Stock & Action Plan (the Sales Order's own widget)

Server: `get_item_stock_details_bulk` in `custom_script.py`.
Client: `public/js/sales_order.js` (`get_rm_breakdown_html` and the FG row's
Status/Next Action cell around `so_rm_physically_in_stock`).

`generate_stock_overview_table` renders this table in two places from one
function — the Sales Order form and the Order Flow desk page (which calls it
with a `mock_frm`), so column changes land in both. Its first column is a
running **Sl No** (counted only for rows that actually render; the search
filter leaves the original numbers in place). The empty / loading / error
rows and the RM breakdown sub-row (`so-rm-row`) span the full width, so their
`colspan` tracks the column count.

### Totals on item/qty tables, and live totals on editable-qty dialogs

Most item/qty tables across the Sales Order, Purchase Order, Material Request,
Purchase Invoice, POS-stock and embroidery dialogs carry a bold **Total · N
items** footer with the quantity sum(s) for that table — display only, summed
from the rows already on screen, no change to any create/send/receive logic.

Where a column is an **editable qty input** (Send Qty, Qty to Receive, Receive
Qty, Qty to Supply …), that footer cell updates **live** as the user types. The
mechanism is one global, auto-wiring handler, `public/js/live_total.js`
(`app_include_js`): mark a footer cell `class="cc-live-total"` with
`data-sum="<selector of that table's qty inputs>"` (optional `data-dp` for
decimals). A single document-level delegated handler re-sums the enabled, > 0
inputs into that cell on input / checkbox change / dialog open — inert on any
table without a `cc-live-total` cell, and it never touches the inputs or the
submit path. Add a total to a new dialog by giving its input class a selector
and adding one such footer cell; no per-dialog wiring is needed.

For each Sales Order line this computes `fg_shortfall` — how many more units
of the finished good still need producing, after netting out delivered
qty, physical FG stock, and picks. **`fg_shortfall` is the thing that drives
everything downstream** — the raw material section only asks "is RM ready
for whatever `fg_shortfall` still needs", never for the line's full
original qty. A line that's already fully covered by stock/picks needs no
raw material at all, no matter how little of it is on the shelf.

### RM Pipeline coverage formula

```
Coverage = Stock + Pending MR + Pending PO + Outstanding at Jobber
Shortfall = max(0, Needed − Coverage)      Needed = fg_shortfall × BOM qty-per-unit
```

Status per raw material (rounded to 2dp before comparing, to avoid a
float-noise "13.999 vs 14" reading as a shortage that isn't real):

- **Not Required** — `Needed <= 0` (the FG itself needs no new production
  right now).
- **Shortage** — `Coverage < Needed`.
- **Covered** — physical Stock alone already `>= Needed`.
- **Requested** — Coverage clears it, but physical Stock alone doesn't — a
  pending MR/PO, or RM already sent to a jobber, is what's closing the gap.
  This is a deliberately honest middle state: it must never read as
  "Covered" (implying the stock is physically here) when it isn't.

### One rule: only this order's own raw material counts

Every screen answers "can this order use this raw material?" the same way,
and **no screen can override it**:

> An order may use the **raw material bought for it** (Purchase Receipt rows
> with `sales_order` and purpose Raw Material, less what its own
> subcontracting already sent) **plus free stock** (bought for no order).
> Stock bought for another order, and stock on any Pick List (draft or
> submitted), is on the shelf but **stays with that order**. If it is not
> enough, the answer is **Request RM** (a Material Request), never borrowing.

**One wording on every screen** (SO RM table, SO Subcontract PO prompt, PO fetch prompts,
SCO dialog, Material Request dialog, Order Flow hints, every error message): "bought for
this order", "free stock", "on the shelf, bought for SO-… — stays with them" and one red
status "Short N — Request RM". The words "reserved" / "not usable" read like a fault and
are no longer used for raw material (ERPNext's own "Reserved for Sales / Production" Bin
figures are a different thing and keep their names).

The shared helpers are `_rm_stock_pools` / `_rm_available_for`
(order_flow_api.py) and `check_bom_rm_for_so` / `rm_line_state` /
`rm_not_available_text` (custom_script.py). `rm_line_state` still answers
in three states (`covered` / `held` / `short`), but `held` ("on the shelf,
reserved for another order") is **blocked exactly like `short`** — it only
exists so the message can name the order the stock belongs to.

**One count, from the Sales Order to the SCO (`purchase_order.rm_sendable`).** What
"Create SCO & Material Transfer" lets a PO send — its Sales Orders' own share (their
earmarks plus unclaimed stock, `rm_line_state`), never more than is on the shelf and not
picked, at the Stock Entry's qty precision (3) — is computed once, in `rm_sendable`, from
the requirement `rm_rows_requirement` works out exactly as `_explode_rm_requirements` does
(BOM Item.stock_qty / BOM.quantity × qty, BOM by `_resolve_po_item_bom`). Every earlier
step uses it, so a row they let through is never stopped at SCO time (only stock taken by
someone else in between can change that):
- **Sales Order RM table** (`get_item_stock_details_bulk`): already shares stock across the
  order's lines in line order (`rm_alloc_used`); its statuses now compare at 3 decimals too
  (at 2, 23.996 against 24 read "In Stock — ready" and the SCO dialog then stopped it).
- **"Fetch Pending Sales Orders"** (`get_pending_so_with_material_stock`): each row is also
  checked with `rm_short_lines`, and an order's rows take its raw material in line order
  (step 3b) — so the row is offered exactly when the SO table says "In Stock".
- **Add step** (`validate_and_get_items_for_po`): the ticked rows together, after the
  finished goods already on the PO (`this_fg`). This is where two **different** orders
  drawing on the same unclaimed stock are caught: each order's own table rightly shows it
  available, but only one PO can take it.
- **PO submit** (`guard_subcontract_po_rm`, before_submit): all the PO's rows together,
  however they got there.

Before (live, Oct 2026): rows were judged one at a time at 2 decimals against each
order's share, so a PO needing Corp Blue Dacs Label 360 with 359 available (7 rows), and
Adarsh Denmark 24 against 23.85, was raised and submitted and only stopped in the SCO
dialog. Verified 7 Oct 2026 on local data with raw material cut to 70% of the need
(rolled back): SO table = prompt on 18/18 lines; all offered rows ticked together → the
Add step kept 5 and refused 2 (another order had the same unclaimed stock); the PO submit
check passed the 5.

| Where | What enforces it |
| --- | --- |
| SO RM table | status "Short N — Request RM" + **Request RM** button |
| Sales Tracker "Create Subcontract PO" / SO "Subcontract PO" prompt | `get_rm_ready_bom_items` lists only `ready_qty > 0`; `make_subcontract_purchase_orders_bulk` caps at `ready_qty` |
| PO "Fetch Pending Sales Orders" (subcontracted) | row disabled with "RM short — Request RM" (reason on hover); each row also checked with `rm_short_lines`, an order's rows in line order; `validate_and_get_items_for_po` judges the ticked rows **together**, after the finished goods already on the PO (`this_fg`), and rejects a row whose raw material the rows before it have used up |
| Subcontract PO **submit** (however its rows got there) | `purchase_order.guard_subcontract_po_rm` (before_submit): all finished-good rows together, `rm_short_lines` — refuses naming each short raw material |
| PO "Create SCO & Material Transfer" dialog | Max You Can Send = this PO's own share; `check_rm_supply_shortfall` returns `blocked`; `create_subcontracting_docs` refuses. "Available for this PO" also shows **Actual stock in warehouse** (`in_warehouse_qty`, physical, whoever it belongs to) |
| Any "Send to Subcontractor" Stock Entry (incl. ERPNext's own Transfer button, hand-made entries) | `block_subcontract_transfer_of_picked_stock` then `flag_subcontract_rm_borrowing` (before_submit) — both **block** |
| Material Request | `guard_mr_rm_not_over_so_shortfall` caps an order's RM request at its RM table "To Request" |

`allow_held` is still accepted by the old endpoints so a cached browser tab
does not crash, but it is ignored. (History: the rule used to be "warn and
confirm"; a confirm on the PO side while the SO side said "no stock" is
exactly the split the user asked to remove.)

### RM table: five numbers, four statuses

Header: "Raw material to make N of <item>" and one pill (worst row first):
"N RM to request — Subcontract PO blocked" / "RM requested — waiting" /
"All RM in stock — ready for Subcontract PO". Under it the FG card:
Ordered · Delivered · Still to Cover · Free Finished Stock · **To Make**
(`fg_pending_to_cover`, `fg_free_stock`, `fg_shortfall` from the server —
To Make = Still to Cover − Free Finished Stock). Still to Cover = Ordered − Delivered − this line's
picks (submitted **and draft**) − embroidery sent; Free Finished Stock = stock − every pick (this line's
submitted and draft picks, other rows', other orders') − earmarks − embroidery held. A pick of this line
comes off both, never only one: leaving the draft pick in "free" counted those pieces twice (SO-00148
Beige Apron: 9 in stock all on this line's draft Pick List, 1 still to cover → the RM table said "Nothing
to make", the row said Shortfall 1 / RM Short).

| Column | Means |
| --- | --- |
| Raw Material | the material, and how much one piece needs |
| Needed | for the pieces still to make (`rm_needed_for_shortfall`); hover shows the whole-order total |
| In Stock for this Order | this order's raw material (`rm_available_stock`), with "bought for this order N (`rm_own_earmark`) · free stock N (`rm_free_stock`)" under it; then — only when the line needs raw material — one short line each: "N kept for <item> / for K earlier lines of this order" (`rm_used_by_other_lines`), in grey "N on the shelf for SO-… / for K other orders — stays with them" (`rm_on_shelf_held`) and "N picked for a delivery — stays with it"; and a **Stock details** link (`so_rm_stock_popup`) with the sum step by step and the full lists — each earlier line with its qty (`rm_used_by_lines`), each other order (`rm_held_by`), each Pick List (`rm_picked_docs`). The lists used to be written out in the cell: on an order with 25 lines using the same label it took half the screen |
| Requested / On the Way | open MR (submitted + draft), PO, and material already at the jobber, each linked |
| To Request | Needed − In Stock − Requested (`rm_shortfall_total`) |
| Status & Next Step | one status + at most one button |

| Status | When | Next step |
| --- | --- | --- |
| 🟢 **In Stock** | own stock covers it | "Ready — you can create the Subcontract PO" |
| 🔵 **Requested** | an MR / PO / jobber transfer covers it | wait; a draft MR shows **Submit MR** |
| 🔴 **Short N — Request RM** | this order's own stock doesn't cover it; a grey line adds "N on the shelf was bought for SO-…; request your own so neither order runs short" when that is why | orange **Request RM (N)** |
| 🟢 **Not Needed** | finished-good stock covers the line | — (header: "No raw material needed — finished stock covers it") |

The Request RM button is always the orange `so-btn--warning` sourcing
button (it used to render as the plain grey variant in the held case and
did not look like a button). `get_rm_breakdown_html` maps the server's
finer statuses onto these four; the server statuses are unchanged.

### An RM-blocked line says so in Status, and offers the request in Next Action

For a BOM line whose raw material is short, the RM block *is* the headline:
it is the reason no Subcontract PO button can appear. `so_shortfall_actions`
therefore returns a `status_note` naming the shortage — "RM not in stock —
2 materials short" plus the first two material codes — which both the
no-pick-list branch and the draft-Pick-List branch append to the Status
cell. Previously only the no-pick-list branch showed anything (a bare "RM
Not in Stock"), so a line that happened to have a draft Pick List showed
`Awaiting Pick` and nothing at all about the block; the shortage was
visible only after expanding the RM Pipeline.

Next Action leads with **Request Raw Material**
(`so_make_rm_material_request_all` scoped to this line's `pair_key`) — the
step that actually unblocks the line — with **View Raw Materials** demoted
to the follow-up, since navigating to the pipeline is not itself an action.
On an unsubmitted Sales Order there is nothing to request against, so View
Raw Materials takes the primary slot instead. Where the caller already owns
the primary action (the draft-Pick-List branch, whose primary is "Submit
Pick List"), neither is marked primary — that branch passes
`allow_primary = false`, unchanged.

Once every material that is not on the shelf is **already requested** — its shortfall is 0 because a
Material Request / PO covers it (the RM table's "Requested", nothing To Request) — the cell shows
**"RM requested — waiting for stock · Subcontract PO when it arrives"** instead, with no Request Raw
Material button (pressing it again only told the user it was already requested). The Subcontract PO
stays blocked until the material physically arrives; no override (`so_buy_btn`).

### A second, partial Subcontract PO was wrongly blocked as "RM Not in Stock"

`so_rm_physically_in_stock` gates the "Subcontract PO" button — physical
stock only, no credit for a pending MR/PO or Outstanding-at-Jobber, per
`check_bom_raw_materials_in_stock` server-side. It used to always compare
against the row's own `rm_needed_for_shortfall`, which reflects the FULL
current fg_shortfall regardless of anything already committed toward it.
Confirmed live: a 200-unit fg_shortfall had already committed 150 of it to
an earlier Subcontract PO/SCO (physical stock reduced accordingly, the
rest sitting "Outstanding at Jobber"), leaving 50 genuinely still needed.
Physical stock exactly covered raw material for that remaining 50 — but
the check still compared it against RM needed for the full original 200,
so it read as short and blocked the second, smaller Subcontract PO the
user was actually trying to raise.

`check_bom_raw_materials_in_stock` server-side already takes the real qty
being ordered as its own parameter and gets this right (`so_row.qty -
so_row.delivered_qty`, or whatever qty the caller passes) — the bug was
purely client-side, in the indication shown before the user could even
reach the server. `so_rm_physically_in_stock(d, qty)` now takes the same
specific qty `so_buy_btn` is about to raise a PO for, and — when given —
checks each raw material's available stock against `qty * rm_qty_per_fg`
for THAT amount, not the row's static full-shortfall figure. Called
without a `qty` (the fallback), it behaves exactly as before.

### "In Process at Jobber" — a coverage source, not just "Requested"

The per-row status collapsed three different coverage sources into one
word, "Requested", the moment coverage closed without a genuine shortfall
but physical stock alone didn't cover it — a pending MR, a pending PO, AND
raw material already **sent to the subcontractor** (`rm_transferred_to_sc_total`
> 0) all read identically as "Requested — nothing has moved yet". But
material already at the jobber means job work has *physically started* on
however much went — a materially further-along state than a paper
request nothing has happened to. Confirmed live on a real order (BOM-Item
2, 400/200 Meter each of two raw materials fully sent to the jobber): both
rows now read "In Process at Jobber" instead of "Requested", and the
header pill above the table says "Sent to Jobber — In Process" instead of
"Requested — Awaiting Arrival" (`rm_in_process_exists`, alongside the
existing `rm_shortfall_exists`/`rm_pending_arrival_exists` flags).

Handles a partial mix too: if only PART of a row's coverage came from
material already at the jobber and the rest is still just a pending MR/PO,
the row still says "In Process at Jobber" (the more-advanced state wins
the label) but gets an extra note — "+ {qty} still just requested" — so
the split is visible rather than one word standing in for both.

### The RM Pipeline's "Outstanding at Jobber" reference names the PO, not just the SCO

This whole flow is managed from the Purchase Order, not the Subcontracting
Order directly — the References column's "Outstanding at Jobber" entry
used to link only the SCO (`transfer_documents`), leaving no way back to
the actual document the user works from. The same query that resolves the
SCO already joins `sco.purchase_order` (needed for the `po_fg_totals`
denominator above), so it now also returns `transfer_po_documents`
(`GROUP_CONCAT(DISTINCT sco.purchase_order)`), rendered first/primary as
"PO {name}" with the SCO named alongside as "SC {name}" for the specific
reservation. Verified live against a real transfer: resolves to the
correct originating Purchase Order for a known Subcontracting Order.

### A non-SO "extra" row on the same PO must not dilute a real SO's own share

The proportional-share query above (`this_so.so_fg_qty / po_fg_totals.total_fg_qty`)
divides one subcontracted PO/SCO's outstanding-at-jobber RM among however
many Sales Orders share it — by design, a single PO can carry service-item
rows for SEVERAL real Sales Orders against the same finished good. But its
denominator (`po_fg_totals`) originally summed `fg_item_qty` across EVERY
row for that finished good on the PO, including a row added with NO Sales
Order reference at all (extra qty for general job-work demand, not tied to
any SO) — inflating the shared pool's total demand and correspondingly
*diluting* the real SO's own credit, even though that extra demand isn't
a competing Sales Order's claim on anything. Fixed by scoping
`po_fg_totals` to `sales_order IS NOT NULL AND sales_order != ''` — the
exact same condition the numerator's own `this_so` subquery already
applies — so an unlinked row is excluded from both sides of the ratio,
matching the query's own original intent ("divide it fairly among
whichever real Sales Orders share this PO/SCO"), not accidentally
including demand nothing here is actually asking to be divided by.

### The same "extra row" produces awkward decimal transfer quantities — and rounding it down broke receiving

`purchase_order.create_subcontracting_docs` prorates a single "Qty to
Supply" total (typed as a clean integer in "Raw Material Stock Check &
Planning") across however many Stock Entry rows a raw material has — one
per Subcontracting Order Supplied Item row, which is one per PO
service-item row that consumes it. Adding an "extra" row for the same
finished good on the same PO (the same scenario as directly above) means
that single raw material now has 2+ rows to prorate across, and the exact
proportional split (e.g. 50:5) rarely divides a round number evenly —
confirmed live: typing 50 produced Stock Entry rows of 45.450 and 4.550
(true shares 45.4545... and 4.5454...). The total was always exactly
right; only the per-row split was ugly.

Rounding any row *down* below its own share is unsafe: the Subcontracting
Receipt's "Consumed Qty" for that row is computed from the BOM ratio, so a
row transferred at 45.450 against a need of 45.455 hard-blocked receipt
with "Consumed Qty 45.455 Meter must be less than or equal to Available Qty
For Consumption 45.45 Meter" (confirmed live). How the split is done now —
exact totals, no row cut below its own need unless less than Required is
sent in total — is described under "The Stock Entry carries exactly the
typed qty — decimals included" in the "Create SC" section below.

### Supplying less than Required Qty warns — it does not block

Sending less raw material than Required is allowed on purpose: the jobber
often simply gets less. What must never happen is doing it *silently* —
the dialog once showed a plain green check for Required 110 / supplying 100,
and the shortfall only surfaced at Subcontracting Receipt as "Consumed Qty
must be less than or equal to Available Qty". So a short row gets an amber
warning icon and "Sending N less than Required" note, and on "Create SCO &
Material Transfer" `check_rm_supply_shortfall` lists every short raw
material for the user to confirm. See "Every raw material's Qty to Supply is
independent" in the "Create SC" section below for the full behaviour.

### "Outstanding at Jobber" — the single most important lesson here

Raw material sent to a subcontractor stops showing up in Stock at VV Puram,
but it isn't lost — it's still committed to producing this exact order, so
it must keep counting as coverage. **The critical subtlety: that credit is
only valid until a Subcontracting Receipt actually consumes it.** Once
consumed, it has already turned into finished-good stock (which is what
drops `fg_shortfall` itself) — continuing to also credit it as RM coverage
for whatever *new* shortfall exists afterward is double-counting the same
material twice.

The correct source is **`Subcontracting Order Supplied Item`**'s own ledger
— `supplied_qty − consumed_qty − returned_qty` — never a raw sum of "Send to
Subcontractor" Stock Entry quantities ever made (that number never goes
down once something is consumed, and looks identical whether the material
is still at the jobber or long since turned into product). This exact bug
shipped once: crediting the full historical transfer as permanent coverage
made a genuinely out-of-stock raw material read as "Requested" with no
visible reason once the order needed a *second* round of production beyond
what the first Subcontracting Receipt already delivered.

The RM Pipeline table also shows, purely for context, how much of the
*same* raw material is currently outstanding at a jobber **for other Sales
Orders** — a batch purchase is a shared pool, and once part of it is
committed elsewhere (and not yet consumed there either), that's why Stock
reads lower than the full purchase would suggest.

### A line with a draft DC reads "To Be Dispatched", not "Create Delivery Note"

Once a draft Delivery Note (or Update-Stock Sales Invoice) exists for a
fully-picked line, the document is already built and the only step left is
to submit it. The widget kept offering "Create Delivery Note (5)" there,
which invites a second document for stock the first one already holds —
exactly how DN-26-00035 and DN-26-00036 both came to exist for the same
5-qty pick. The row now shows a "To Be Dispatched" note under its status
pill and a Next Action that **opens that draft** (`row_dns` / `row_sis`,
first entry with `docstatus === 0`), with "Open Pick List" still alongside.

Same wording as the tracker's Action Required and the dashboard's Delivery
column, so all three surfaces say the same thing about the same state.

### Stock bought as raw material is not available to pick for a direct sale

An item can be both **sold directly** on one Sales Order line and **consumed
as raw material** by another line's BOM — `fabric red` on
SAL-ORD-2026-00141 is exactly that: 30 Meter sold outright, and 1 Meter per
unit of `Item 2 with BOM`. Buying it for the BOM used to make the sold line
offer to pick that very material: 15.00 on hand, 10.00 already picked, so
the row showed "+5 More Available / Pick 5 more" — the 5 bought expressly so
a Subcontract PO could go out. Whichever action happened first silently won,
and the other was starved.

`_rm_stock_pools`' `earmarked` (bought as RM against an order, net of what
that order's subcontracting already consumed) is now treated as a
**reservation against the sold line**, exactly like another order's pick:

- `get_item_stock_details_bulk` returns `rm_earmarked_qty`,
  `rm_earmarked_this_so` and `rm_earmarked_by` per item, and subtracts the
  total from `truly_available_fg`. The Item Stock & Action Plan subtracts it
  from `truly_available_stock` too, so "Pick N more" and the bulk Create
  Pick List can never offer it, and shows it in the **Picked (Others)**
  column under an `RM` chip naming the orders holding it.
- `fetch_multi_order_requirements` (the Material Request fetch dialog)
  subtracts it from each row's `available`, so the demand it proposes is the
  real one. Counting it as available made this dialog *under-request* —
  netting off material the BOM was already waiting to consume, leaving the
  order short after the MR was raised.
- `get_pending_so_with_material_stock` (the Purchase Order "Fetch Pending
  Sales Orders" dialog) does the same for its Inventory Status Overview,
  with the excluded qty shown as a small `N RM` note under In Stock so the
  gap is explained rather than looking like a wrong stock figure.

All three read the **same pool**, so they cannot disagree about who owns a
unit. Confirmed live on `fabric red` / SAL-ORD-2026-00141: 15.00 on hand,
10.00 picked, 21.00 earmarked as RM across three orders (6.00 SO-00122,
10.00 SO-00133, 5.00 this order) — available for the sold line goes 5.00 →
**0**, the MR dialog's available 15 → 0 (demand 20, the true figure), the PO
dialog's In Stock 15 → 0 with "21 RM" beside it, and `Item 2 with BOM` keeps
the material it needs (still "can make 5 of 10").

Note the earmark can exceed what is physically on hand (21.00 claimed
against 15.00 here) — the same over-commitment the RM Pipeline's "Why?"
ledger spells out. `max(0, …)` is what keeps that from reading as negative
availability.

### A Subcontract PO spanning several Sales Orders now debits their earmarks too

`_rm_stock_pools`' `earmarked[so]` is `bought − consumed`: raw material
bought against an order, net of what that order's own subcontracting has
already sent to a jobber. `consumed` used to come from ONE query — a
`Send to Subcontractor` Stock Entry's `subcontracting_order`, mapped back to
a Sales Order through that SCO's own Purchase Order — and it only ever
filled in a value when the SCO's PO carried exactly ONE Sales Order.
A subcontract PO carrying SEVERAL Sales Orders' finished goods in one
document — an entirely ordinary thing to do, and how `PUR-ORD-2026-00136`
(Beige T Shirt for SO-00143/144/145, Item 2 with BOM for SO-00144/145) is
actually built — sent its raw material out **unattributed to any of them**:
none of those orders' earmarks ever went down for material that had, in
physical fact, already left the warehouse on their behalf. Every reading
built on `earmarked` — the RM Pipeline's "In Stock" / "Available", the
Subcontract PO buttons' own readiness check — stayed high long after the
shelf actually emptied for their shared job. Confirmed live on `fabric
red`: `SC-ORD-2026-00020` sent 19 units to the jobber for that PO's Item 2
with BOM lines (10 for SO-00144, 9 for SO-00145) and none of it was ever
subtracted — SO-00144's earmark kept reading a full 10 while only 6 units
of `fabric red` existed anywhere in the warehouse, for every order
combined. The widget said Covered; raising the Subcontract PO (or, further
along, transferring the raw material to the jobber) then hit ERPNext's own
real, un-fooled stock check and failed.

`_multi_so_consumption_weights` now apportions that consumption instead of
dropping it, by each spanned order's own **causal share** — how much of
this raw material ITS OWN finished-good lines on that same Purchase Order
actually call for, exploded through the same `bom_no` reference the Sales
Order Item itself carries (never re-derived from the Item's current
default BOM, which could silently disagree with what that order actually
built against — two Sales Orders selling the same finished good can be
tied to two different BOM revisions, as SO-00143's Beige T Shirt is to
`BOM-Beige T Shirt-002` where SO-00144/145's is to `-003`). On the `fabric
red` example this apportions the 19 units 10-to-SO-00144 / 9-to-SO-00145 —
not a coincidence of the numbers matching what was needed; SO-00143's own
line on that PO is Beige T Shirt only, and `-002` has no `fabric red` in it
at all, so it correctly draws zero. A spanned order whose lines on that PO
call for none of the item absorbs none of the consumption, so this can
only ever draw down a real, existing claim — never invent or move one, the
same guarantee the previous "unattributed" choice was protecting; it just
no longer has to give up on attribution altogether to keep it. Falls back
to each spanned order's own **bought** share (equal split if that is also
all zero) only when no spanned order's lines call for the item at all — a
manual addition to the PO outside every BOM it carries, the one case this
can't reason about causally.

### Picked stock is never raw material — draft Pick Lists included

An item can be both sold and consumed by a BOM (fabric red). `picked` in
`_rm_stock_pools` used to count only SUBMITTED Pick Lists, so a draft Pick
List's allocated stock looked free as raw material: a Subcontract PO
transfer sent it to the jobber, and the Pick List then refused to submit
with "stock not available" (confirmed live: STO-PICK-2026-00101, 10 fabric
red for SO-00141's sold line; `SC-ORD-2026-00021` sent 5 to the jobber and
left 1). `picked` now uses the same held-qty rule as the Item Stock widget
and `_get_global_pick_reservations` — submitted: picked − delivered;
draft: stock_qty; Completed/Cancelled hold nothing — scoped to the pool's
warehouse, with `picked_docs` naming each Pick List. `sell_committed`
subtracts draft picks too (`soi.picked_qty` only moves on submit), so a
draft's qty is never taken off twice.

Picked stock is excluded from `on_shelf` everywhere, so it is never offered
as raw material. The "Create SCO & Material Transfer" dialog's "Available
for this PO" is the PO's own share (never more than on-shelf-and-not-picked),
with "N more picked for delivery" / "N more on shelf reserved for SO-… — not
usable" under it, and `create_subcontracting_docs` refuses anything above
it, naming the Pick Lists or the owning order.

The same rule is enforced on the Stock Entry itself —
`block_subcontract_transfer_of_picked_stock` (Stock Entry `before_submit`,
ahead of `flag_subcontract_rm_borrowing`, which blocks stock reserved for
another order the same way) refuses any
"Send to Subcontractor" entry that would take more than is free of Pick
Lists in its source warehouse, naming them. So no route can do it: not this
app's dialogs, not ERPNext's own Transfer button on the Subcontracting
Order, not a Stock Entry typed by hand. There is no confirm and no
override — the only ways forward are a smaller qty or cancelling the Pick
List.

### "Covered" is only ever backed by stock that is physically here

Even with every Subcontract PO's consumption attributed, an earmark is
still arithmetic on documents (bought − sent to jobber), not a reservation
ERPNext enforces. Anything else that takes the material off the shelf — a
sale of it as a finished item, a stock reconciliation, a transfer,
wastage — lowers `physical` but no order's earmark. Several orders were
then each told the same few units were theirs: `fabric red`, 6 units on the
shelf, earmarks of 6 (SO-00122) + 10 (SO-00133) + 5 (SO-00141). All three
read "Covered"; the first to actually send material to the jobber would
take the lot, and the rest would hit ERPNext's own "insufficient stock".

`_rm_stock_pools` now fits earmarks to what is physically here and not
already picked (`_fit_earmarks_to_stock`), honouring them in
`_earmark_priority` order: open orders before Closed/Completed ones (a
finished order no longer needs what it bought), then earliest delivery
date, then name — the same priority `_rm_ready_for_sco` already gives
competing candidates. The paper figure is kept as `earmarked_on_paper`;
the RM Pipeline's In Stock hover shows the difference as "Bought for this
order but no longer on the shelf". On the example: SO-00122 is Completed, so
SO-00133 keeps all 6, SO-00141 gets 0 — 6 units offered in total, exactly
what exists — and SO-00133's Item 2 with BOM reads **Shortage 4**, with the
Subcontract PO check agreeing (a partial batch only).

**Lines of one order share it too.** Several BOM lines of the same order
can need the same material (SO-00144: Item 2 with BOM and Beige T Shirt
both use Fabric blue). Each line used to be compared against the order's
FULL usable amount, counting the same metres once per line. In
`get_item_stock_details_bulk` lines now draw in row order (`rm_alloc_used`,
the same tie-break `_rm_ready_for_sco` uses), source by source — usable
stock, material at the jobber, on PO, on MR, on draft MR — and each shows
only what the lines above it left (`rm_used_by_other_lines`, in the In
Stock hover). `rm_coverage_item_total` keeps the order-level figure for anything
that reasons about the order as a whole. `so_rm_physically_in_stock` (the
FG row's own RM check) reads the per-line figure, so it agrees.

### A raw-material MR can't be raised twice for the same shortfall

Three things let the same RM shortfall be requested again and again:

- **Draft MRs covered nothing.** RM coverage counted submitted MRs only; a
  draft was listed as a reference but the shortfall stayed, so "Request N"
  and "Raw Material MR · N" offered the same qty after every click. Draft
  MR qty now counts as coverage (`rm_draft_mr_total`); a row covered only
  by a draft (server status "MR in Draft") shows 🔵 **Requested** with
  "MR-… (Draft)" and a **Submit MR** button — never "Available".
- **The single-row "Request N" button didn't refresh the widget** after
  creating the MR, and didn't state Procurement Purpose. It now passes
  `custom_procurement_purpose: 'Raw Material'` and re-reads the widget.
- **The MR form had no cap for raw material.** The sold-line guard only
  checks rows with a Sales Order Item, and a raw-material row never has one.
  `guard_mr_rm_not_over_so_shortfall` (MR validate, after
  `set_procurement_purpose`) now refuses a Raw Material row whose Sales
  Order's RM requests would pass its actual shortfall —
  `get_so_rm_allowances`: need (Σ `rm_needed_for_shortfall` over the
  order's BOM lines that use it) − covered (usable stock, open POs, other
  MRs drafts included, material at the jobber), excluding the MR being
  saved so re-saving a draft never counts it against itself. The MR form's
  standing note (`so_qty_cap.rm_note`) shows the same numbers per row —
  "RM needed · covered · this one · left" — before the save. Same escape
  hatch as the sold-line guard: a row with the Sales Order left blank is
  unrestricted.

Only raw-material MR rows count toward RM coverage now (`_RM_MR_ROW_SQL`:
Procurement Purpose = Raw Material, or blank and not tied to a sold line of
the same item — the rule `_rm_stock_pools` uses for receipts). An item can
be both sold and consumed on one order (fabric red on SO-00144), and a
request for the sold line covers nothing the BOM needs.

### Stock out at a Full Piece embroidery jobber is not available to pick

Stock sent to Full Piece embroidery straight from a Sales Order moves no
stock, so the widget holds it back the same way as `rm_earmarked_qty`
(`embroidery_held_qty` / `embroidery_this_so_qty`). The Full Piece send
allowance is shared with the PO's own Full Piece dashboard. Both are
described in `docs/so-full-piece-embroidery.md`.

### The FG row's Status pill and RM-block indicator

`rm_shortfall_exists` (from the RM Pipeline calc above) is what should gate
the FG row's own "RM Needed" pill and its "RM not in stock — N materials
short" note (see "An RM-blocked line says so in Status" above) — **not**
whether something happens to be "Incoming"
(`total_incoming_qty`/`total_incoming_po_count`/`total_incoming_ewo_count`).
Incoming can come from something entirely unrelated to the raw material
shortfall (an Embroidery Work Order, a different batch already in transit),
so a real RM shortfall must keep showing even while something else is en
route — and conversely, once RM is genuinely ready, the "Subcontract PO"
action must be offered even if something unrelated is still "Incoming".

`so_rm_physically_in_stock` (client-side) is a **different, stricter**
check used only to gate raising a brand-new Subcontract PO
(`so_buy_btn`/`make_subcontract_purchase_order`) — physical stock only, no
credit for a pending MR/PO or Outstanding-at-Jobber. This is a deliberate
business rule (mirrored server-side by
`check_bom_raw_materials_in_stock`): a Subcontract PO cannot be raised until
the raw material is actually on the shelf, not just "on the way".

### Next Action: when a row genuinely offers more than one action

`so_build_action_html` (near `so_cmd_btn`) is what every FG row's Next Action
cell is assembled through. Most cells only ever have one real action, and
render exactly as before. But some states legitimately offer two independent
next steps for the same shortfall — e.g. "Purchase Order" (buy the shortfall
directly) alongside "Material Request" (raise a request first, order later)
for a plain trade item with no incoming stock and no open MR yet. Stacking
two `.so-btn` elements with no distinction between them read as one primary
button plus an unlabelled, easy-to-miss afterthought, with nothing showing
that the second one is an equally real, independently clickable option.

When 2+ actual `<button class="so-btn">` entries land in the same cell,
`so_build_action_html` tags whichever one carries `so-btn--primary` with a
"Recommended" label and puts it on its own line; every other button in that
run goes into **one wrapped row** (`.so-action__alts`) underneath. A cell
with only one action (the common case) is untouched — the labels only ever
appear when there is a genuine alternative to distinguish it from.

**The cell is laid out to stay short.** One button per line, each with its
own "or" above it, made this column three or four times taller than any
other in the row, leaving every other cell sitting in a band of blank space
(reported as "it is making some empty space, it's not looking good"). So:
alternatives share a row rather than stacking; "Recommended" is emitted **at
most once per cell**, because a second one lower down only raises "which of
these two is it, then?"; and the "or" divider is dropped when there is just
one alternative, which reads perfectly well sitting directly under the
recommended action. The worst real case — a draft Pick List plus a genuine
shortfall — went from ten stacked elements to six lines, with nothing
removed.

"or"/"Recommended" only ever apply **within one contiguous run** of buttons
— a `so_shortfall(...)` span, a plain `''` entry, or any other non-button
part in between ends the run. This matters because not every 2-button cell
is a real either/or choice: a line can have a submitted Pick List that
covers only PART of what's required (e.g. 100 of 500 picked-and-submitted,
400 still short) — in that case the FG row shows **both** "Create DN / SI
(100)" (ship what's already reserved, right now) *and* the shortfall's own
"Purchase Order"/"Material Request" (source the other 400), and both need
doing, so they must never read as alternatives. This exact case used to be
dropped from the Next Action cell entirely: `picked_submitted_undeliv` not
covering the *whole* remaining required qty fell through past the "fully
picked → Ready for DN / SI" branch straight into the shortfall/procurement
branch, with nothing there aware that part of the line was already sitting
reserved and shippable. Both of the shortfall-side branches (still-picking
and out-of-stock) now check `picked_submitted_undeliv > 0` themselves at
the end and prepend the ship-now button (plus a `''` break, so the two
groups' buttons are never treated as adjacent).

A shortfall is never just a number to report — it always has a specific next
step, and which one depends on what already exists: raw material missing (go
to the RM pipeline), a PO already on the way (track it, and only offer to buy
what that PO does *not* cover), an MR already raised (order against it rather
than raising a second request for the same shortfall), or nothing yet (buy it
/ request it). That decision lives in one place, `so_shortfall_actions`, and
every branch that reports a shortfall calls it.

It was extracted because the branches had diverged: the **draft Pick List**
branch pushed only the bare "Shortfall: N" note and no action at all, so a
line waiting on a Pick List submission that was *also* genuinely short
offered "Submit Pick List" as its only actionable button — the shortfall was
stated and then abandoned, with no way to raise the MR/PO for the balance.
Submitting the Pick List and sourcing the balance are independent jobs (the
line is short whether or not that draft gets submitted), so both now appear,
separated by a `''` break so they never read as an either/or. The helper's
`allow_primary` is false there, since "Submit Pick List" is already that
cell's primary action and a cell must never show two.

Every DN/SI action button in this cell carries the qty it actually acts on
(`Create Delivery Note (400)`, `Create Sales Invoice (100)`) via
`so_dn_si_action_label(route_lock, qty)` — including the "fully picked,
ready to complete the line" branch, which used to omit it. Long labels with
a qty suffix wrap at word boundaries only (`.so-action .so-btn`, base rule
not just the narrow-viewport one) rather than overflowing the column —
the Next Action column itself was also widened (`min-width:225px`) to fit
these more often without wrapping at all — and, since the compact
alternatives row shares a line, so that two of them ("Purchase Order" +
"Material Request") actually fit side by side instead of falling back to
one per line, which would have undone the compaction.

### The standard "Create" buttons are removed where this app owns the flow

Both forms strip ERPNext's own Create-menu entries for the documents this
app raises through its own validated surfaces — the stock/coverage checks,
qty caps and route locks all live in those surfaces, and core's plain
"Create > X" bypasses every one of them.

- **Sales Order** (`sales_order.js` refresh): `Delivery Note` and
  `Sales Invoice`, alongside the entries already removed there. The widget's
  own DN/SI actions (which respect the route lock and carry the right qty)
  are the supported path. `Material Request` is deliberately still listed
  as commented-out, not removed — it hasn't been asked for.
- **Purchase Order** (`purchase_order.js` refresh): `Purchase Receipt`, but
  **only when `is_subcontracted`** — a subcontracted PO is received through
  a Subcontracting Receipt ("Receive Finished Goods"), and a plain goods
  receipt against its service/FG rows bypasses the whole SCO and Stock
  Entry chain. On a normal PO the button is legitimate and stays.

### "To complete this order" — a whole-SO checklist

Each FG row's own Status/Next Action cell only ever tells you about THAT
line. `generate_stock_overview_table` also accumulates three order-wide
totals while it builds the rows — `needs_invoice_qty` (delivered-but-
unbilled, same formula as the per-row billing zone above), `ready_to_ship_qty`
(picked-and-submitted-but-undelivered), `shortfall_qty` (still needs
sourcing) — and renders them as a short chip checklist
(`#so-next-actions-banner`, above the route-lock notice) the moment the
table loads: "To complete this order: Invoice 100 delivered · Ship 400
ready · Source 200 shortfall". Nothing here re-derives the per-row logic;
it only reads the same numbers each row already computes.

### The Incoming cell spells out a partial receipt directly

The Incoming cell's own PO breakdown ("1 PO · 300 pending") and the
separate "300 Received" footnote (received qty is already counted in
Available Stock, so it's deliberately never folded into the pending
headline — see the comment above `total_rcvd_qty`) used to read as two
disconnected facts — a reader had to do `300 + 300 = 600` themselves to
realize a single PO was half-received. Whenever any of the pending POs
already has some qty received, an explicit "Partially Received (300 of
600)" line now sits directly under the PO count, using the same
`ordered_qty`/`received_qty` fields the Incoming Documents modal shows.

### Production stage of Subcontract POs, and other orders' production

For a Subcontract PO the cell and the View dialog also say where the goods are, read from its
Subcontracting Order(s) (`_production_stage_by_po` in `custom_script.py`, most advanced SCO wins):
SCO not made yet → SCO in draft → SCO made · material not sent → Part material sent to jobber →
In production (material with jobber) → In production · part received → SCO completed / closed.
The cell shows qty per stage under "N PO · X pending"; the dialog shows the stage and the SCO links.

"Other POs" (same item, for other orders or for stock) lists **both kinds on every line, with or without a
BOM**: normal POs buying the item ready-made (`item_code`, qty `qty`) and Subcontract POs making it (`fg_item`,
qty `fg_item_qty` — a Subcontract PO's line `item_code` is the service item, so matching `item_code` alone never
found them). The cell's footnote splits them: "🛒 Purchase (ready-made) qty" and "⚙ stage qty" for submitted
Subcontract POs; the View dialog marks each row Purchase (ready-made) or Subcontract + stage + SCO links. This
order's own incoming keeps `po_kind_match` (a BOM line counts only Subcontract POs). All of this is
display only — `total_incoming_qty`, the shortfall and coverage don't read it.

The same dialog lists **Other orders waiting for this item** (`_other_so_demand_by_item`, batched once per call):
every other submitted Sales Order not Closed / Completed / disabled with this item still to deliver — ordered,
delivered, on a Pick List (submitted: picked not yet delivered; draft: its qty), **still to pick** (= not delivered
− on a Pick List), delivery date, status. A tile "Other orders to pick" and one line put that demand beside what
is coming on other POs (ready-made + subcontract), for planning production. The View button also shows when only
such orders exist. Display only, like the rest of this section.

At the top of that dialog, **Production plan for this item** adds it up: *Needed* = this order still to cover
(`rm_procurement_status.fg_pending_to_cover`) + other orders still to pick; *Available / coming* = free stock
(`fg_free_stock`) + coming for this order (`total_incoming_qty`) + submitted other POs (`total_other_po_qty`,
ready-made + subcontract). Both stock figures already take picks and holds off the way "still to pick" does, so
the parts add up. The result says **Short by N — produce / buy N more** (with any open Material Request qty and
whether it would cover it) or **Covered — N left over**; draft POs are noted, not counted. Display only — the
row's shortfall and buttons keep their own figures.

### The Pick button asks how many

A row's **Pick N** / **Pick N more** (`create_pick_list_for_item`) opens a small dialog: **Qty to pick**, filled
with N (the ready qty), editable down for a part pick; 0 or more than N is refused in the dialog. The draft Pick
List is made with that qty (`create_pick_list_for_items` only ever lowers a line's qty, never raises it). The bulk
**Create Pick List** button is unchanged.

### Same item on more than one line

The same item with the same BOM (or none) can sit on several lines of one order, e.g. at two rates. The widget
used to key everything by item + BOM, so every such row showed the lines' **total** (qty, Pick Lists, DN / SI,
ready to pick), and the order summary and the bulk Pick total counted it once per row. Asking for one line's
Pick List also picked the other lines, because `create_pick_list_for_items` matched by item as well as by line.

Now each of those lines is its own row:

- **Key.** `so_stock_pair_key` sends `ITEM||BOM||<SO Item row>` for such a line (plain `ITEM||BOM` otherwise, so
  every other order is exactly as before). `get_item_stock_details_bulk` then answers for that one line: its qty,
  delivered, DN / SI rows, POs, receipts, MRs (by `sales_order_item`). A document not tied to any of the item's
  lines (no line link) counts on the **earliest** line only, so two rows never both count it. The Order Flow
  callers (`order_flow_api`) still send `ITEM||BOM` and still get the lines together.
- **Time order** (`_so_line_time_rank`): earliest line **delivery date** first, then row order.
- **Pick Lists** (`_split_picks_by_line`): a Pick List row linked to a line is that line's. An unlinked one (old
  Pick Lists) fills the lines in time order, oldest Pick List first. The other lines' picks still hold their stock
  (`picked_*_other_rows`).
- **Free stock**: the earlier lines take it first. A row shows what the earlier lines keep
  (`taken_by_earlier_lines`, "Stock kept: 5 for line 2"), and its Ready / Pick qty is what is left. The row also
  carries a "Line N · rate · due date" tag (`so_line_tag_html`).
- **Picking.** A request naming a line is for that line only (no fallback to the item). ERPNext's mapper shares
  the stock it finds in **row** order and leaves out a line it has nothing for.
  `_share_same_item_lines_in_time_order` re-shares that same total in time order, adding the missing line's row
  from its sibling. It applies to the per-row Pick, the bulk Create Pick List and the Pick Lists made on Sales
  Order submit (`_create_pick_lists_one_per_item`); `_split_and_insert_pick_lists` also inserts those lines in time
  order. Example: 10 in stock, line 1 (10, due 22-11), line 2 (5, due 15-11) → line 2 gets 5, line 1 gets 5.
  Before, line 1 took 10 and line 2 got nothing.
- **Submit Pick List** on a row submits **every** draft Pick List of that line (`so_confirm_submit_pick_list` takes
  the names comma-joined), listed with a total and the line tag. It used to submit only the first draft: a line with
  10 + 4 in draft submitted 10. The prompt's HTML sits inside `.so-modal`, where the table header colours are
  defined. Outside it the header was white on white.
- The time order is guidance, not a lock: the per-row Pick of a later line is offered only what is left after the
  earlier lines. Free-stock checks (`stock_hold.fit_pick_list_to_free`) still apply as for any Pick List.
- **Not split:** buying (Purchase Order / Material Request buttons) still works by item, as before. Lines of the
  same item with **different** BOMs stay separate rows as before, and don't share free stock in time order.

### Whom to ask about another order's Pick List

Stock held on another Sales Order's Pick List can only be freed by someone who may change that Pick List,
so every place that lists one names them (`pick_people.py`, display only — no permission is changed):

- **Created by** — the Pick List's creator.
- **Merchandiser** — the order's customer's Merchandiser User; "none assigned — any merchandiser can open
  it" when the customer has none.
- **Can reduce qty** (draft) / **Can revert & reduce qty** (submitted) and **Can delete** — worked out
  per Pick List by running Frappe's own permission check (`frappe.has_permission`) for every user who
  holds a Pick List role, so the merchandiser scope (`custom_script._so_linked_has_permission`: their
  customers, customers with no merchandiser, orders they created or are Lead Owner of, Pick Lists they
  created) and user permissions count exactly as when that person opens it:
  - draft: reduce = write, delete = delete;
  - submitted: reduce = cancel (Cancel, or Revert to Draft, which checks cancel), delete = cancel and
    delete (it is cancelled first). Warehouse roles that can edit but not cancel are left out here.

The names follow the access sheet (role permissions) and Customer › Merchandiser User; nothing is stored.
Shown in: SO › **Stock Conflicts** (Who is holding it), the Incoming dialog's **Other orders waiting for
this item** (merchandiser under the order, each open Pick List under On Pick List), the **stale Pick
Lists** prompt, and Order Flow › Stock › draft / submitted Pick List reservation details.

### "Held by a Closed Order" means the whole LINE is delivered, not just this pick

The stock widget flags Pick Lists that ERPNext still counts as holding this item's stock but whose
Sales Order **line** is already satisfied (`stale_blockers` → the **"N Held by a Closed Order"** note and
the **Fix Stale Pick Lists** button, `so_fix_stale_pick_lists` → `reconcile_pick_lists`). A Pick List
left Open after its line was delivered by another route keeps its quantity reserved and silently blocks
further picking of the item, so it is surfaced up front.

"Stale" is keyed off the **whole line** being delivered — `so_delivered >= so_line_qty` (the line's
ordered qty, read in `_get_pick_blockers`) — **not** off the single Pick List's own quantity. On a line
still partly open, an open Pick List is the genuine **remaining pick balance** (ready to ship), the same
quantity the main pick pipeline keeps as `picked_sub_undelivered` (capped at `outstanding_line_qty`).
The earlier test `so_delivered >= pick_list.qty` wrongly flagged that balance as "Held by a Closed Order"
on any partly-delivered line — most visibly when the **same item sits on several lines of one order**, so
one line's direct Delivery Note pushed `so_delivered` past another open pick's small qty. Clicking Fix
then reported "Nothing needed changing" because the picks were never actually stale. The whole-line test
keeps genuinely orphaned picks flagged (line fully or over-delivered) while a partly-delivered line's
picked quantity reads correctly as ready-to-ship.

### The shortfall action accounts for what's already on order

Every branch that shows a shortfall used to offer a fresh "Purchase Order"
button for the FULL shortfall regardless of whether a PO already existed
for it — a bare "Shortfall: 200" (or a buy button for that same 200)
implying nothing had been done, even with a PO already raised covering
some or all of it. For a plain, non-BOM item specifically, Incoming *is*
the same PO the shortfall would otherwise ask for (the "unrelated
EWO/different batch" reasoning that justifies ignoring Incoming only holds
for the RM-blocked case, which passes `0` instead of the real incoming qty
for exactly that reason).

`so_shortfall(qty, incoming_qty)` now takes the order's own incoming qty
as a second argument and renders the coverage note itself — "200 Already
on Order — Covers It" (green) or "200 Already on Order — 100 More Needed"
(orange) — directly under the shortfall figure, in every one of its three
call sites (still-picking-with-partial-stock, draft-pick-list-pending, and
no-stock-at-all). Wherever a buy button follows it, the button is capped
to `uncovered_by_incoming = max(0, shortfall − total_incoming_qty)` — the
remaining gap only, never the full shortfall again — and disappears
entirely once an existing PO already covers all of it.

### Purchase Order rows show Ordered/Received, not just Pending

The "Incoming Documents" modal's PO rows (both this SO's own incoming POs
and the "other SO's POs" section) used to show only `pending_qty` — no way
to tell "600 ordered, 0 received, 600 pending" (nothing has arrived) from
"600 ordered, 590 received, 10 pending" (basically done) without opening
the PO itself. `get_item_stock_details_bulk`'s PO queries now also select
`ordered_qty`/`received_qty` alongside `pending_qty`, rendered as a
"{received} of {ordered} received" sub-line under the Pending figure.

### The Material Requests table stops listing an MR once it is fully ordered

The same modal's "Material Requests" table is titled "Requested but not yet
on a Purchase Order" — it exists to show what is still outstanding, not
every MR ever raised for the line. `material_requests` (built in
`get_item_stock_details_bulk`) keeps every MR whose status isn't `Stopped`/
`Cancelled`, including ones long since fully ordered and received;
`pending_qty` (`qty - ordered_qty`) correctly reads 0 for those, but the row
itself never dropped out of the table. Confirmed live: MAT-MR-2026-00046 —
Requested 10, Ordered 10, Not yet ordered 0, Status "Received" — still
listed as if outstanding.

The client-side `mr_rows` builder (`show_details_modal`'s `incoming_docs`
type, `sales_order.js`) now filters to `pending_qty > 0` before rendering.
A draft MR (`draft_material_requests`) is unaffected — it has no
`ordered_qty` at all yet, so it is always outstanding by definition. The
"Requested (MR)" stat tile above the table already read
`total_mr_pending_qty` (server-computed, already 0 for a fully-ordered MR)
and needed no change — only the row list itself was stale.

### A script-added PO row's rate silently landed at 0 on any uom mismatch

`purchase_order.get_item_details_for_po` — the helper every script-added PO
row goes through (`build_rm_purchase_rows`, `build_subcontract_item_row`,
"Add Subcontract Item"), since a row added via `add_child`/`set_value`
never fires ERPNext's own `item_code` trigger — looks up the Buying Price
List's own `Item Price` via `get_item_price`, which only matches a row
whose OWN `uom` is blank or exactly equal to the `uom` being asked for. An
Item Price recorded against `stock_uom` (the ordinary case — nothing
forces a second variant per purchase UOM) silently returned nothing, and
therefore rate 0, for any row whose requested `uom` differed even slightly
from what happened to be recorded — reproduced live: `uom="Nos"` (matching
the Item Price) returned rate 500; `uom="Pcs"` (same item, same price list,
different uom) returned rate 0. Fixed by retrying the lookup against
`stock_uom` when the first attempt finds nothing, exactly mirroring core's
own `get_price_list_rate_for` fallback in `get_item_details.py`.

### The "Purchase Order"/"Material Request" buttons must override the mapped qty

`so_shortfall(qty)` shows this app's own coverage-aware shortfall (net of
delivered/picked/stock/RM-outstanding-at-jobber — see above), but clicking
"Purchase Order" or "Material Request" right next to it used to map the
**full original Sales Order line qty**, not that shortfall — e.g. a 500-qty
line already covered by a 100-unit Delivery Note, with a real shortfall of
400, opened a "Review Purchase Order" dialog pre-filled with 500.

The cause: `erpnext.selling.doctype.sales_order.sales_order.make_purchase_order`
/`make_material_request` (ERPNext core) track "how much of this line has
ever been put on a PO/MR" — a completely different axis from this app's own
shortfall, which also nets out stock, Pick Lists and Delivery Notes the
core mapper has no visibility into. A line nothing has been ordered for yet
always maps at its full original qty from the mapper's point of view, even
when most of it already shipped straight from stock.

Fixed by overriding the mapped row's `qty` (and `stock_qty`/`amount`) back
down to this app's own figure immediately after mapping, before the preview
dialog ever renders:
- `so_make_purchase_order(so_name, item_code, qty)` — now takes the
  shortfall `so_buy_btn` was already computing (previously silently
  dropped) and applies it directly, only when exactly one mapped row
  matches `item_code` (a split across warehouses/rates is ERPNext's own
  call, not something to guess at).

**Material Request now:** the row's button opens the "Finished Item MR — items bought, not made" window
(`so_make_material_request` → `so_make_fg_material_request_all`), the same as the order's own button, and no longer uses the
ERPNext mapper. A line with a BOM is not listed (its raw material is requested instead), nor a line with nothing left to
request. Required By is the line's Delivery Date (the order's top Delivery Date goes to every line when it is changed, `sales_order.js` ›
`delivery_date`; a line that needs its own date is changed after that). "Has a BOM" means the BOM on the Sales Order line, not the item's default BOM.
The button is beside **Purchase Order** in every state where a bought line is still short: out of stock, Short (Reserved),
Partial Stock and partly incoming (`so_mr_btn`). It is left out when a PO / MR already covers the rest (`so_fg_uncovered`).
Both request windows (Finished Item MR, Raw Material MR) have a tick box on every line; an unticked line is not requested.
From a row's Material Request the clicked item is first, highlighted and the only one ticked (`opts.pick` = the row's pair key);
from the order's own buttons and Request RM all lines are ticked.
A bulk / make-to-stock order keeps the mapped window (`so_make_bulk_material_request`): in Full mode it is produced whatever is
in stock, so its qty is not the shortfall. Made items and lines at 0 are taken off there too,
and the clicked line is highlighted and ticked the same way (`opts.focus_line`).

### A line can need billing AND shipping AND sourcing, all at once

A Sales Order line delivered in more than one batch is billed in more than
one batch too. The original "fully delivered → offer Create Sales Invoice"
branch only ever owned billing once the WHOLE line had shipped
(`delivered >= required`) — every other branch (still has a shortfall,
fully picked and ready, still planning) decides what to do with the
*remaining* qty only, with zero awareness of whether whatever's *already*
gone out the door has been invoiced. A line 100-of-500 delivered (say, via
an earlier Delivery Note) showed nothing at all about that 100 needing an
invoice — it just silently waited for the other 400 to ship first, the same
"only checks for FULL completion of a state, drops the partial slice
already there" mistake as the ready-to-ship case above.

Fixed the same way: computed independently of whichever branch fired for
the remaining qty, and skipped only when the line is fully delivered (that
case owns itself, with its own more precise DN-linked check already).
`unbilled_delivered_qty = delivered − (billed_amt / rate)` — the delivered
qty's worth of money not yet actually invoiced. When positive, a
`Create Sales Invoice ({qty})` button (scoped to the actual linked DN via
`so_make_sales_invoice_from_dn` when one exists, submitted) is prepended
the same way the ready-to-ship button is — independent action, own `''`
break, never read as an alternative to shipping-the-rest or
sourcing-the-shortfall.

So a genuinely three-way-split line (say: 100 delivered and unbilled, 300
picked and ready to ship, 100 still a real shortfall) now shows all three
as distinct, clearly-quantified actions in the same Next Action cell,
instead of only ever surfacing whichever ONE the branching logic happened
to land on.

## The item-fetch dialogs MERGE — they must never replace

A non-subcontracted Purchase Order has three "fetch and add items" dialogs
(pending Sales Orders, raw materials, Material Request suggestions). Each one
used to call `frm.clear_table("items")` before adding, so using a second
dialog discarded everything the first had added — which is the whole reason
someone opens two of them.

They now upsert through `po_upsert_item`: a row from the same source is
updated in place, anything else is appended.

**Row identity is the item PLUS what it is for** — `po_item_key` is
`item_code · sales_order_item · material_request_item · fg_item · warehouse`.
Matching on `item_code` alone would be actively wrong here, because this app
deliberately supports the same item on two rows: one linked to a Sales Order
line and one not, which is exactly how qty beyond the order's own need is
ordered (see the over-order cap). Verified: two SO lines of the same item, and
a linked plus an unlinked row of it, all stay separate, while re-running a
dialog updates its own row instead of duplicating it.

Two things that follow from no longer clearing:

- **Links must be on the payload before the upsert**, not set on the row
  afterwards — the MR dialog sets `material_request_item` et al., and applying
  them after the match would compare against a linkless key and append a
  duplicate on every re-fetch.
- **Blank rows have to be dropped explicitly** (`po_drop_blank_items`). A new
  form carries an empty placeholder row that `clear_table()` used to remove;
  left behind it is a row with no item that blocks the save.

The qty is **replaced** on a matching row, not added to: each dialog offers an
absolute "this is what is still outstanding" figure, so re-running one should
restate that row rather than double it.

`custom_rm_source_breakdown` is scoped the same way — re-fetching one raw
material replaces that item's own trace lines and leaves every other item's
alone, where clearing the whole table discarded the trace for rows a different
dialog had added.

## Raising a Subcontract PO for several items at once

A Subcontract PO used to be strictly one finished good at a time: the Item
Stock & Action Plan's per-row "Subcontract PO" button, calling
`make_subcontract_purchase_order(sales_order, item_code, qty)`. Two surfaces
now offer the same action for **every** item on the order whose raw material
is in stock, via one multi-select prompt:

- **Sales Tracker → Action Required → "Create Subcontract PO"**
  (`order_flow.js`, the `make_mr` action). It used to just open the Sales
  Order and leave the user to find the per-row button.
- **Item Stock & Action Plan → "Subcontract PO · N"**, alongside the
  existing "Raw Material MR · N" / "Finished Item MR · N" bulk buttons.
- **The per-row "Subcontract PO" button** in that widget's Next Action cell.
  It used to create a PO for that one line immediately; it now opens the
  same picker (`window.so_open_spo_prompt`, a fresh
  `get_so_bom_items_for_spo` fetch then the dialog). A subcontract PO nearly
  always wants every ready item on one document, one supplier, one delivery
  — and the picker is also the only place the qty can be reviewed, both of
  which the old button decided silently.

**The bulk button must survive a Pick List existing.** That header row was
once drawn by two separate functions — one for "no Pick Lists yet", one
inlined in the Pick List fetch — each firing its own async call, so whichever
landed last won. A flag was added to stop the flicker, which then caused a
worse bug: "Subcontract PO · N" only ever existed in the *first* layout, so
the moment any Pick List existed on the order the button could never appear
at all (reported as "previously it was visible, now it is not"). There is now
ONE renderer over shared state (`spo_items`, `existing_pls`); each fetch
stores its result and re-renders, so every button that applies is drawn
whichever call lands first.

Both call `order_flow_api.get_rm_ready_bom_items(sales_order)` for the item
list and open the same dialog, `window.so_show_spo_multi_prompt` in
`sales_order.js` (exposed on `window` for the dashboard to reuse, the same
way `so_show_mapped_doc_preview` already is). With nothing ready, both fall
back to their old behaviour rather than showing an empty prompt.

**The offered list comes from the server, never from a client-side stock
test.** `so_rm_physically_in_stock` checks one row at a time against current
stock, so two rows consuming the same fabric would each independently look
ready off the same quantity. `get_rm_ready_bom_items` is a thin wrapper over
`_rm_ready_for_sco` (order_flow_api.py), which allocates one working stock
map across every competing line and decrements it as each claims its share —
so the prompt offers exactly what the Sales Tracker's own "RM Ready" badge
counts, and can never offer two items that are only *individually*
satisfiable. Where two lines on one order compete, the earlier SO Item row
wins (the candidate ordering tie-breaks on `soi.idx`); the loser simply
isn't offered until more material arrives.

**A partially-covered line is offered, not blocked.** `ready` is
all-or-nothing against the full outstanding qty, and using it as the gate hid
an ordinary case: 10 units pending with material for 5 on the shelf is a
perfectly good Subcontract PO, and the other 5 stay claimable once more
material lands. `_rm_ready_for_sco` therefore also returns **`ready_qty`** —
what the material on hand actually covers right now — computed as
`min(available ÷ per-unit consumption)` across the BOM's raw materials, with
per-unit consumption aggregated per material code (a BOM may list the same
material twice). Confirmed live on SAL-ORD-2026-00141: `Item 2 with BOM`, 10
outstanding, `ready: false`, `ready_qty: 5` (Fabric blue 10.00 on hand ÷
2/unit); `Beige T Shirt`, 40 outstanding, `ready_qty: 39`.

`ready_qty` — not `ready` — is now the gate everywhere downstream:
`get_rm_ready_bom_items` returns any line with `ready_qty > 0`, the bulk
button counts those, the prompt caps each row's editable qty at it, and
`make_subcontract_purchase_orders_bulk` validates against it. **The Sales
Tracker's "RM Ready — Make SCO PO" stage counts them too** — via the
per-order `raisable_count` / `raisable_qty` that `_rm_ready_for_sco` now
returns alongside `ready_count` / `fg_qty`. Keying that stage off
`ready_count` meant an order whose material covered part of a line was
missing from the stage filter entirely while its own row sat there offering
the Subcontract PO button — the two surfaces disagreeing about the same
order. Confirmed live: SAL-ORD-2026-00141 (5 of 10 + 39 of 40) now appears
in that stage at 44 units raisable, where before it appeared in none. **A partial
draw still decrements the working stock map** (it previously only did so for
fully-ready lines) — without that, two lines competing for the same fabric
would each be offered a partial batch off the very same stock, the exact
double-promise this function exists to prevent. `ready` itself is unchanged
and still drives the Sales Tracker's "RM Ready" badge (`ready_count` /
`fg_qty`), which deliberately still means *fully* coverable.

**Quantities are editable, and capped.** Each row's `ready_qty` from
`get_rm_ready_bom_items` is a **cap** — the most that can go out right now,
already net of what is delivered, what an earlier Subcontract PO committed
(`already_qty`), and what competing lines have claimed from the same raw
material. The prompt pre-fills the cap and lets it be lowered for a partial
PO; the remainder stays claimable next time, because `_rm_ready_for_sco`
nets off the new PO's `fg_item_qty` on the following pass (verified: a line
of 200 with 50 ordered re-offers exactly 150, with `already_qty` 50).
`make_subcontract_purchase_orders_bulk` re-checks every qty server-side
against a fresh `ready_qty` cap and refuses anything above it, at or below
zero (verified live: 5 of 10 builds a draft; 10 is refused with "only 5.0 can
be subcontracted right now"; an omitted qty on a 40-unit line defaults to its
39 cap, not 40).
An *omitted* qty means "all of it"; an explicitly-sent `0` is an error, not
a silent fall-through to the cap.

Each row also carries the detail needed to choose that qty: `so_qty`,
`delivered_qty`, `already_qty`, `uom`, and an `rm` breakdown of every raw
material with `qty_per_fg`, `required` for the capped qty, and `available`
on hand — snapshotted **before** the working stock map is decremented, so
it shows what this item actually consumes rather than what is left after it
claimed its share.

**One draft PO, with the supplier deliberately left blank.**
`make_subcontract_purchase_orders_bulk(sales_order, item_codes)` builds a
single Purchase Order carrying a line per selected finished good. It
resolves each line's *service item* through the same
`_resolve_subcontract_service_and_supplier` fallback chain the single-item
path uses (Subcontracting BOM → most recent subcontracted PO for that FG →
last one used anywhere), because a subcontract row is not valid without one
— but it does **not** apply that function's supplier guess. Guessing a
supplier from "whoever did this finished good last" is defensible for one
item and misleading for several, each of which can have a different last
supplier; the user picks it on the draft. The single-item path still
auto-fills it, unchanged.

`set_missing_values()` still runs despite there being no supplier. It does
not throw, and skipping it leaves each row's `rate` as `None` rather than
`0.0` — which makes the draft unsaveable ("Rate cannot be zero for Item
…") even after a supplier is chosen. With it, ERPNext's own pricing
resolves the rate on save. Like the single-item path, this builds but never
saves.

`item_codes` is re-checked against a fresh `get_rm_ready_bom_items` inside
that call, never trusted from whenever the prompt was opened — stock (or
someone else's PO) can move in between, and re-using the same
allocation-aware source is what stops that check disagreeing with the list
the user was shown.

## The three raw-material "fetch" surfaces

All three answer some version of "does this Sales Order still need raw
material sourced", but for different purposes, and — because of the same
class of bug — all three had to independently learn the same lesson: **a
Purchase Order having been raised for a finished good is not proof nothing
more is needed; live stock is the only thing that actually is.**

| Surface | Function | Purpose |
|---|---|---|
| "Fetch Raw Materials from SO" | `get_pending_so_with_raw_materials_summary` (`purchase_order.py`) | Build a **plain** (non-subcontracted) PO to buy raw material directly |
| "Fetch Pending Sales Orders" / Subcontract Requirement Analysis | `get_pending_so_with_material_stock(is_subcontracted=1)` (`purchase_order.py`) | Build a **new subcontracted** PO for whatever finished-good qty still needs producing |
| Procurement Fulfillment Planner | `fetch_multi_order_requirements` (`custom_script.py`) | Consolidated Material Request across every pending order sharing a raw material |

Each computes its own "how much of this FG line is already resolved"
signal. The correct version of that signal is **whichever is bigger of:
physical FG stock, or this line's own already-picked total** — both of
which already reflect whatever a subcontract PO *actually* produced,
however that production happened. It is **not** "sum of `fg_item_qty` on
existing subcontracted PO rows for this SO" — that number stays the same
forever once a PO is fully subcontracted, even after some of the resulting
stock gets diverted elsewhere (sent for further processing, picked for a
different order, etc.), and silently zeroes out a genuine later shortfall.

**Capped by the save check (`custom_script.po_room_by_so_item`).** Whatever the figures
above work out, "Fetch Pending Sales Orders" never offers — and its Add step
(`validate_and_get_items_for_po`) never adds — more than saving the PO accepts:
the Sales Order line's qty minus every draft / submitted PO row linked to that line
(`sales_order_item`), whatever the PO's status, `fg_item_qty` on a subcontracted PO —
the exact count `guard_po_item_not_over_so_need` uses. Rows already on the PO being
edited count too (the form sends its saved name as `exclude_po` and its on-screen
rows as `this_doc`). A row capped this way carries `po_room_docs` (the POs holding
it); a row with no room is left out, and the Add step rejects it naming those POs.
Before this, the dialog skipped Completed / Closed POs, matched POs by order rather
than line, and credited only a subcontracted PO's un-converted remainder, so it
offered qty the save then refused with "Over the Sales Order's Own Need" (live:
SAL-ORD-2026-00192, Toscano Male Beige Trouser 30, 11 offered with PUR-ORD-2026-00119
already holding 11; local: SAL-ORD-2026-00138 behind PUR-ORD-2026-00126). A genuine
later shortfall on a fully ordered line is bought on a row not linked to the order,
as that error says.

For the subcontracted "Fetch Pending Sales Orders" surface specifically,
a linked PO's own remaining **capacity** to still absorb a new shortfall is
`poi.qty − poi.subcontracted_quantity` (ERPNext's own running tracker for
how much of a PO row has already been turned into an SCO) — a PO fully
converted into an SCO has zero capacity left to credit, whether or not that
SCO's own production later gets diverted. A **fresh** PO not yet converted
into an SCO (`subcontracted_quantity == 0`) still has its full qty as open
capacity — and correctly makes an SO drop off this list once such a PO
exists for it, since there's nothing further to fetch until that PO's own
"Create SC" step happens.

### All three surfaces read the same per-order stock as the SO RM table

- **Fetch Raw Materials from SO** (`get_pending_so_with_raw_materials_summary`):
  "To Make" per line is the widget's `fg_shortfall` built from the same
  inputs, batched (FG pools: on shelf − every undelivered pick − FG stock
  reserved as RM − FG out at an SO-direct embroidery jobber; pending − this
  line's picks − its open SO-direct embroidery). Each RM's `available_qty`
  is this order's own share after its earlier lines took theirs
  (`own_reserved_qty` + `free_qty`, shared free counted once in the
  consolidated table), with `reserved_for_others` shown but never counted.
  Inline status: **In Stock / Requested (PO/MR) / To Buy N**.
- **Subcontract Requirement Analysis** (`get_pending_so_with_material_stock`):
  `rm_state` + `rm_block_reason`; any non-covered row is disabled.
- **Procurement Planner — Consolidated BOM Components**
  (`fetch_multi_order_requirements`): per linked order, own stock
  (`so_stock_qty`, its reserved RM, then unclaimed stock handed out once),
  RM already at the jobber for that order (`so_jobber_qty`, same
  apportioning as the widget's "In Process at Jobber"), its own MR/PO →
  `net_qty`. An order with `net_qty` 0 is **not listed** (SO-147 used to be
  listed although its RM table said Covered, because the shelf total was
  netted off every order combined); a row with no orders left is dropped.
  The MR is split by `net_qty`, not the gross BOM share.

Verified by comparing each surface to `get_item_stock_details_bulk` on the
same orders (zero mismatches) — repeat that check after any change here.

### A draft Purchase Order is coverage — on all three surfaces, and it says so

A draft PO is already a commitment as far as this app's own enforcement is
concerned: `get_so_item_commitment` (`custom_script.py`) counts
`po.docstatus IN (0, 1)` when it decides whether a Sales Order line is
over-committed, and `guard_po_item_not_over_so_need` blocks the save on that
basis. Every fetch surface that ignored drafts therefore disagreed with the
guard that runs seconds later: the dialog offered a qty a draft PO already
held, and saving the PO it built was then rejected as over the line's own
need — an error about a document the dialog never mentioned.

So all three surfaces net off draft POs (`po.docstatus IN (0, 1)`), and — the
other half of the rule — **every one of them names the draft PO rather than
just showing a smaller number**. A deduction the reader can't trace is worse
than no deduction: the qty vanishes with no way to tell whether it is a firm
order or a PO somebody left unsubmitted, which is precisely the one worth
opening before buying more.

| Surface | Draft share | Where it is shown |
|---|---|---|
| Fetch Pending Sales Orders | `linked_po_draft_qty`, `other_po_draft_qty`, summary `draft_po_qty`/`draft_po_ids` | "Already on Draft PO" overview column, an "↳ of which Draft PO" line under Final, and a Draft/Submitted tag on every listed PO |
| Fetch Raw Materials from SO | `ordered_linked_draft_qty`, `incoming_general_draft_qty`, `fg_in_production_draft` | "incl. N on draft PO" under Incoming, a Draft PO badge on the per-RM status, Draft/Submitted tags in Existing Ref |
| Get Items from MR | `draft_ordered_qty`, `previous_po_history[].is_draft` | "↳ draft" line in the Stock Summary card, the PO pill's own Draft/Submitted state |

Two details that are easy to get wrong:

- **Submitted coverage is consumed before draft coverage.** The total is the
  same either way, but the order decides what gets *reported* as still only a
  draft. Draft-first would understate it, making a line look firmly covered
  when the only thing holding the qty is a PO nobody has submitted.
- **Every listed PO carries a state tag, not just the drafts.** Tagging only
  drafts leaves an untagged PO ambiguous — "submitted" and "the dialog didn't
  say" look identical.

Where a surface is opened from a saved draft PO, that PO's own rows are part
of the already-ordered total like any other draft's. "Get Items from MR"
passes the current `purchase_order` through so those rows are flagged
`is_current` and labelled **"THIS PO"** — otherwise the document the user is
looking at appears as an anonymous third party holding the qty. (The two
Sales Order fetch dialogs only appear on `frm.is_new()`, so an unsaved PO's
rows are not in the database and cannot count against themselves.)

#### The original case: "Get Items from MR"

`load_mr_suggestions` / `render_smart_po_dialog` in `purchase_order.js`,
served by `get_mr_suggestions_for_po` in `purchase_order.py`.

`Material Request Item.ordered_qty` only moves when a Purchase Order is
**submitted** — the same submit-only-counter trap as `picked_qty` and
`subcontracted_quantity` elsewhere in this app. A **draft** PO already
covering a Material Request line therefore leaves `ordered_qty` untouched,
so the line still reads as fully pending, is offered for ordering all over
again, and submitting both POs then trips ERPNext's own over-limit check
in `status_updater.py` — *"This document is over limit by Qty N for item
X. Are you making another Purchase Order against the same Material Request
Item?"* — a raw core error naming a Material Request Item the user never
sees from this dialog and can't act on.

So the true already-ordered figure is summed from the **live Purchase Order
rows themselves** (`material_request_item` matching, `docstatus < 2`, so
draft *and* submitted), which **replaces** `ordered_qty` rather than adding
to it — adding would double-count every submitted PO. Each row then carries
`already_ordered_qty`, a corrected `pending_qty`, and `fully_ordered`.

A fully-covered row is still returned and still listed, but purely for
reference: its checkbox is disabled, "select all" skips it (`:not(:disabled)`),
its qty input is replaced by an "Already Ordered" tag, and it is excluded
from the submit path. The dialog header counts the two groups separately
("N still to purchase" / "N already ordered (reference only)"). An orderable
row's qty is additionally capped to its own outstanding quantity, both by
the input's `max` and by a re-check at submit time that reports anything it
had to reduce — the over-limit error is prevented rather than explained
after the fact.

### The Inventory Status Overview must agree with the rows under it

The header strip of "Fetch Pending Sales Orders" (`item_summary`) and the row
list below it are read as one table, so any figure that appears in both has to
be the same number, computed once. Two ways it stopped being:

- **A second, shorter formula.** The overview derived its own need as
  `req − picked(submitted) − linked PO`, while each row's Final also nets off
  draft picks and any open Material Request. The header announced 26 still to
  buy above rows that between them offered 14. The row's own answer is the
  correct one — it is what the checkbox actually orders — so the server now
  stores that figure on the row (`to_buy`) and the overview totals *that*,
  and the dialog sums the rendered, rounded-up row values for display. There
  is no longer a second expression that can drift.

- **Counting picks that no longer hold anything.** The overview summed every
  Pick List Item ever raised for the item (`docstatus != 2`), so a Completed,
  fully-delivered pick kept contributing forever: 658 units read as "picked"
  beside a live need of 50, for stock that had left the warehouse months ago
  and was already absent from In Stock. Only picks still *holding* stock count
  — `picked_qty − delivered_qty`, with a Completed Pick List treated as fully
  delivered — the same rule the per-row figures already used. This summary was
  the last place still summing history.

The columns are also labelled for a reader who has not seen the code. "Draft"
and "Sub" gave no clue they were Pick List quantities at all; they are now
"Reserved on Draft Picks" and "Held for Orders (picked, not delivered)". The
strip states its own scope, because it genuinely mixes two: stock and pick
figures are company-wide for the item, while "Already on Draft PO" and "Still
to Buy" cover only the Sales Orders listed below.

### An expanded RM row must survive a re-render

`generate_stock_overview_table` re-runs on far more than an explicit refresh:
every action button that creates a document calls it back, and so do
`item_code` / `qty` / `warehouse` changes. Each render hides every
`tr.so-rm-row`, so an expanded Raw Material row collapsed the moment you used
a button inside that row — which read as "clicking a button minimises the
table". The same effect produced the "toggle needs two clicks" report: a
render landing just after a click wiped the toggle, so the next click looked
like the first one that worked.

Which rows are open is therefore tracked on the form (`frm._so_open_rows`,
maintained by the toggle handler itself) and restored after each render.
Deliberately not scraped from the DOM at render time — that loses the set
whenever two renders overlap, which is exactly when it matters. The
click-exclusion guard (`a, button, input, select, textarea, [onclick]`) is a
separate concern and still needed: it stops a control's click *also* toggling
the row under it.

### The RM table uses table-layout:fixed — content must be able to wrap

With fixed layout, anything that cannot wrap is visually cut off rather than
widening its column. Two things were losing characters: the Status pill
("Shortage") in a 7%-wide column, and the monospace calc line under Needed,
which carried an inline `white-space:nowrap` ("100.00 × 2.00/uni").

So: column widths total exactly 100% with Status given room (11%), cells
allow `word-break`/`overflow-wrap`, and only the parts that genuinely must
stay on one line (a value with its uom, the `/unit` suffix, a pill) opt out
individually. Never put `nowrap` on a whole cell in this table.

### Two bulk Material Request actions, split by how the item is obtained

The widget header carries both, and which one applies depends on whether the
line is **made** or **bought**. The labels name what is being requested, since
"Request RM" and "Request Items" side by side did not say which was which:

- **Raw Material MR · N** — for lines that are made: requests the raw
  materials of every BOM line still short (`so_collect_pending_rm`).
- **Finished Item MR · N** — for lines that are bought: no BOM, so there is no
  raw-material tier and the thing to request IS the item itself
  (`so_collect_pending_fg`).

**A coloured button's hover must restate its background, not just its
colour.** `.so-btn:hover` supplies a LIGHT background at the same specificity
as any `.so-btn--*:hover`, so a modifier that sets only `color: #fff` inherits
that light background and its label goes white-on-white — invisible exactly
when the pointer is on it. That is what happened to "Finished Item MR", and a
`brightness()` filter did not rescue it because the background it dimmed was
already the light one. The same audit turned up `.so-btn--success` (used by
"Create DN") with no definition at all.

Note the whole `.so-*` stylesheet is a JS template literal — **no backticks in
its comments**, or the literal terminates and the file will not parse.

**Keep every header button's `title` to a few words.** A native tooltip is
positioned at the pointer and is not stylable or constrained to the page, so
near the right edge — which is exactly where this right-aligned button row
lives — a long one runs off and is unreadable. No CSS fixes that; brevity
does. The detail belongs in the dialog the button opens. (Explanatory
tooltips on data cells mid-table are a different case and stay as they are.)

The header itself (`.so-card__actions`) also wraps at **every** width, not
only under 768px: with a search box plus Refresh, Pick Lists, Create Pick List
and both MR buttons, the last button was cut off at the card edge on a normal
desktop. Its bulk-action holder is a single flex *item*, so it wraps
internally too.

"Made" means **this line has a BOM** — the same test `so_buy_btn` uses to
choose between a Purchase Order and a Subcontract PO:
`(is_sub_contracted_item || is_bom_item) && bom_no`. The Item master's own
`is_sub_contracted_item` flag is **not** sufficient alone: it can be set on an
item bought outright on this line (confirmed live — "Item 1 without BOM"
carries the flag with no `bom_no`), and treating that as made skipped exactly
the rows the action exists for.

The bought-item qty is what still needs a **new** request: what is left to
plan, less stock genuinely free for this order, less everything already asked
for. That last part is easy to get wrong, because `total_incoming_qty` counts
**submitted POs/EWOs only** — a qty sitting on an open Material Request or a
draft Purchase Order is not in it. Netting only that figure off left the
button offering to request a line whose entire qty was already on an MR.

`total_paper_coverage_qty` carries the missing part: open (unordered) MR
balance plus draft PO qty. The two **overlap and must not be added** — a draft
PO raised from an MR leaves that MR's `ordered_qty` at 0, since ERPNext only
moves it on submit, so the same qty shows up as both. The draft PO's qty is
netted off against the MR row it came from, the same rule
`get_so_item_commitment` applies for the over-order cap. Verified: a line with
an open MR of 10 and a draft PO of 10 for that MR reports coverage of **10,
not 20**, and the button correctly disappears.

These requests set **`sales_order_item`**, not just `sales_order`: the line
link is what makes the request count as coverage for that line and brings it
inside `guard_mr_item_not_over_so_need`'s cap (verified: requesting the exact
need is allowed, 5 over is refused). It is set only when the widget row maps
to exactly one Sales Order line — a row groups every line sharing an item and
BOM, and attributing a grouped row to one of several lines would be a guess.

### One Material Request for every raw material still short

The per-row Material Request button covers one raw material. `Request RM · N`
in the widget header covers the whole order: `so_collect_pending_rm` walks
every BOM line and sums `rm_shortfall_total` **per raw material**, so an item
needed by two different finished goods becomes ONE request line for the
combined qty — which is also what stops it being requested twice by hand and
then over-ordered.

It uses `rm_shortfall_total` specifically, the same figure the row's own
Shortfall column and per-item button use; those must never disagree about the
qty.

The review dialog shows the full derivation rather than a bare number, so the
qty can be checked before a real document is created:

- **Needed by** — each finished good consuming it, with the qty still to
  produce, the per-unit BOM factor, and the product: `100 to produce × 2.00/unit
  = 200.00 Meter`.
- **How the qty is worked out** — Needed, less In stock / Pending MR /
  Pending PO / At jobber, giving Still short. The same subtraction the RM
  Pipeline row itself performs.

Stock and pending MR/PO are **item-level** figures and are deliberately NOT
summed across finished goods: adding them once per finished good that
consumes the same raw material would report several times the coverage that
actually exists. Only the shortfall is summed.

**Partial requests.** The Request column is an editable qty per line,
defaulted to the full shortfall and capped at it — asking for more than is
short is refused by name and figure rather than silently clamped, since it
would over-procure. A line set to 0 is left out. Whatever is not requested
simply stays short and can be requested later.

That round-trip is safe because coverage counts **submitted** Material
Requests only: verified live, a 50-of-200 request leaves the shortfall at 200
while it is a draft, and once submitted `rm_pending_mr_total` becomes 50 and
the shortfall becomes 150 — so re-running never asks for the same qty twice,
and never double-counts a draft. The dialog says this explicitly, because
"the number did not move" is otherwise the obvious wrong conclusion when the
new request is still sitting in draft.

The layout matters here: four columns including a calculation breakdown do not
fit a default dialog (the Request column and its input were cut off), so this
one is `size: 'extra-large'` with fixed column widths, and the breakdown is a
compact flex list rather than a nested `<table>` fighting the outer widths.

### A Pick List's delivered qty is its OWN, never the Sales Order line's

`Sales Order Item.delivered_qty` is the LINE's cumulative total across every
Pick List. Crediting it to each Pick List in turn (then capping at that Pick
List's size) marked them all fully delivered as soon as the line's running
total reached their size — confirmed live: shipping ONE 10-unit Pick List
took the order to 100 of 110 delivered, and a sibling 10-unit Pick List that
had shipped nothing was flipped to Completed / 100% alongside it, removing
its 10 from every "still to ship" figure on the widget.

`_calculate_pick_list_delivery_status` therefore attributes per Pick List:

- **Delivery Note route** — `Delivery Note Item.pick_list_item` names the
  exact row, so this is summed over *submitted* Delivery Notes only. Deriving
  it from live documents (rather than incrementing a counter) is what makes
  cancel work: a cancelled Delivery Note simply stops counting.
- **Sales Invoice (Update Stock) route** — Sales Invoice Item has no
  pick-list field at all, so that delivery is unattributable. The Sales Order
  total is consulted only for delivery that no Delivery Note accounts for,
  and a Pick List may absorb as much of that remainder as its own size allows.

`_resync_pick_list_row_delivered` recomputes each ROW's `delivered_qty` the
same way, so submit and cancel share one code path and repeated runs cannot
drift. Rows no Delivery Note has ever referenced are left alone — 0 is
correct there, and zeroing them would be inventing a fact.

### A derived DN/SI row is a record, not a negotiation

A Delivery Note or Sales Invoice item row that came from another document is a
RECORD of what that document committed. Editing its qty or rate desyncs it
from the Sales Order line it bills against and the Pick List that physically
reserved the stock — which is exactly what breaks the picked / delivered /
billed reconciliation the Order Flow dashboard reads.

So **qty, rate, price_list_rate, amount, item_code and warehouse are locked**
on any row carrying a link:

- Delivery Note Item — `so_detail`, `against_sales_order`, `pick_list_item`,
  `against_pick_list`, `dn_detail`.
- Sales Invoice Item — `so_detail`, `sales_order`, `dn_detail`,
  `delivery_note`. (It has no pick-list field at all; a stock-updating invoice
  gets its qty from the Pick List selection step that builds it.)

The quantity decision belongs **upstream**: at the Pick List, or in the
"select Pick List(s)" step. Previously qty was only locked when
`pick_list_item` was set, which left a Delivery Note mapped straight off a
Sales Order fully editable — the one route that bypasses the Pick List was
also the one route with no protection. Verified: tampering with qty and rate
on an SO-linked row with no Pick List link is now reverted on save.

Two things that must stay true:

- **The server is the guarantee, not the grey-out.** A client read-only is
  bypassable via the API or with scripts disabled, so
  `guard_dn_items_locked_to_pick_list` / `guard_si_items_locked_to_pick_list`
  revert these fields to their pre-save values, and `_DN_LINK_FIELDS` /
  `_SI_LINK_FIELDS` must be kept in step with the JS lists.
- **One condition, one field list, per file.** The four client surfaces
  (inline cell edit, row refresh, the form-level pass, the expanded-row
  render) all apply the same rule; when they were written out separately,
  `amount` ended up locked in some and editable in others.
- **The primary client mechanism is `read_only_depends_on`**, set once in
  `setup` as `eval: doc.<link> || …`. Frappe's own `GridRow` evaluates it per
  row (`DEPENDENCY_PROPERTIES` in `grid_row.js` maps it to `read_only`), so it
  does not depend on our handlers firing at the right moment — a row cannot
  come back editable because a refresh happened in an unanticipated order. The
  imperative `toggle_enable` passes and the `edit_cell` block remain as belt
  and braces.

These files are loaded via `doctype_js`, which carries no cache-busting
version, so a **hard refresh** is required after changing them — an apparently
"still editable" grid is usually a stale cached script, not a failed lock.
The server guard is the real test, and it holds regardless.

Only rows that existed on a PRIOR save are protected — a freshly mapped row
being saved for the first time IS the value being established.

### A Delivery Note ships ONE Pick List — pick one that still owes qty

`create_delivery_note` maps from a single Pick List, so the Pick List handed
to it must still have undelivered qty (`picked_qty - delivered_qty > 0`).
Selecting merely the first *submitted* one handed the mapper a fully
delivered Pick List as soon as an earlier batch had shipped: every row mapped
at qty 0 and ERPNext threw "Quantity for Item ... cannot be zero". Confirmed
live — an order with Pick Lists of 90 (fully delivered), 10 and 10 offered
"Create Delivery Note (20)" and failed outright, because the button's qty is
summed across ALL pick lists while the document is built from one.

Those two numbers are genuinely different whenever more than one Pick List
holds stock, so the source is chosen explicitly rather than guessed.

### One shared "select your source documents" step

`so_pick_source_docs` backs every create-from-source action on the widget, so
choosing Pick Lists for a Delivery Note and choosing Delivery Notes for a
Sales Invoice look and behave identically instead of each action inventing
its own. It lists the candidate documents with their own date, status and
(where it applies) pending qty, each linked, and hands back the selection.

Everywhere it appears it is **multi-select with everything ticked**: the
common case (ship/invoice all of it) is one click, and leaving something for
later is an explicit untick rather than a separate flow. A **Select all /
Clear** pair and a live "N of M selected · X pending" readout sit above the
list, because with several candidates each carrying a qty, the sum of the
ticked ones is the number that actually matters.

It renders as the same bordered, blue-headed `.doc-preview-table` every other
dialog here uses, with **native checkboxes**. A custom-styled card/checkbox
version was built and reverted: it displayed as unchecked while the counter
correctly read "5 of 5 selected", and a control whose appearance can disagree
with its own state is worse than the plain one.

Each row shows what the decision actually needs: the document id (linked),
its date and status, and its **item lines — item, qty, and for a Delivery
Note which Pick List each line came from**. No amount: choosing which
documents to build from is decided on contents, not money (the total stays on
the mapped-doc preview, where it summarises the document under review). A
"Pending" column appears only where the documents carry one (Pick Lists),
rather than an empty column under a header.

Reading those item lines requires `frappe.client.get_list` with `parent`,
**not** `frappe.db.get_list`: the latter routes to
`frappe.desk.reportview.get_list`, whose `DatabaseQuery.execute()` takes no
`parent` argument and raises `TypeError` on one — and `parent` is exactly
what a child-table read needs to resolve permissions against the parent
doctype.

- **Delivery Note ← Pick List(s)** — only Pick Lists with undelivered qty are
  offered, each showing its own pending figure. This goes through
  `create_dn_or_si_from_pick_lists`, NOT ERPNext's `create_delivery_note`:
  the latter maps a single Pick List, so it cannot produce the combined
  document (verified: two Pick Lists in, one Delivery Note of 20 out).
- **Sales Invoice ← Delivery Note(s)** — one invoice can legitimately cover
  several Delivery Notes. The row-level action works on Delivery Note *item*
  rows, so it offers the parent Delivery Notes and maps the selection back to
  their rows. Only Delivery Notes with qty **still to invoice** are offered,
  each showing that remaining figure.

  A fully-invoiced Delivery Note must never be included: ERPNext's own
  `make_sales_invoice` throws "All these items have already been
  Invoiced/Returned" as soon as the document it is mapping yields no items, so
  one billed document fails the WHOLE call and takes every genuinely unbilled
  one selected alongside it down with it (confirmed live, and it happened
  whichever order they were passed in). `_billable_delivery_notes` is the
  single filter both dashboard billing paths use — the primary `need_to_bill`
  stage and the secondary billing action — so they cannot drift apart.

  Partial billing is handled by qty, not all-or-nothing: `billed_amt` is an
  AMOUNT, so `get_item_stock_details_bulk` converts it back to a qty against
  the row's own `amount` to get `unbilled_qty`. When every Delivery Note is
  fully invoiced the action says so plainly instead of letting the mapper
  throw.

Anything left unticked is **deferred, not done**, and is always reported as
still outstanding — named, so it can be acted on: the bulk modal shows the
left-out Pick Lists in a warning block before the document is created, and
the row-level route raises an alert naming them after the redirect. Silently
dropping them was the failure mode this replaced.

The per-doctype date/total resolution (`so_fill_source_meta`) is shared with
the mapped-doc preview — a Pick List has no `grand_total` and no
`posting_date`, and asking for either fails the whole query.

### An open Material Request is coverage — the PO fetch must net it off

`get_pending_so_with_material_stock` (the PO form's "Procurement Requirement
Analysis") deducts picks and this order's own linked Purchase Orders from
what it offers to buy. It must also deduct qty already sitting on a
**submitted, not-yet-ordered Material Request** (`qty - ordered_qty`).

Without that it offered the full remainder for direct purchase even when an
MR for it was already open — confirmed live: an order 20 short, with 10 on a
PO and 10 open on a Material Request, still offered 10 to buy. Taking it
would have ordered that same 10 a second time and left the MR's 10 stranded
open forever. The correct move for MR-covered qty is **Get Items from MR**,
not another direct PO.

`mr_open_qty` / `mr_open_details` carry it through, the client subtracts it
in the same `to_buy` expression (server and client must agree, or a row's
checkbox and its Final disagree), and the row shows an "On MR" line naming
the requests so the number can be traced. Only submitted MRs count — a draft
one commits nothing. A row fully covered this way drops out of the dialog
entirely, like any other row with nothing left to do.

### These fetch dialogs list work to do, not a coverage report

Both planners — the MR form's "Get Item From SO"
(`fetch_multi_order_requirements`) and the PO form's analysis above — list
only lines that still need action. A line whose need is already met by
stock, picks, an open MR or a PO is dropped, not shown with a Net Need of 0.

That is deliberate: a zero row is noise in a queue whose whole purpose is
"what do I raise now". Where the outstanding qty actually went is answered by
the Sales Order's own Item Stock & Action Plan, which exists to show
coverage. The Current Analysis column still breaks down every row it does
show (Total Ordered, Delivered, Picked, In Stock, Pending MR, Pending PO,
= Still Needed), so a surviving row's number is always traceable.

### Job-work panels: one shared item-wise Sent/Received rendering

The Panel and Full Piece job-work dashboards all answer the same question —
how much of each item went to the jobber and how much has actually come back
— and each used to phrase it differently: one showed only the sent qty,
another only a balance, another only the received qty once complete. The
same situation read three different ways depending on which panel you opened,
and none of them showed sent *and* received together.

`ewo_items_progress_html` (`purchase_order.py`) is the single rendering they
all use now: per item, **Sent N · Received M · state**, where state is
Complete (nothing outstanding), `Bal K` (partially back) or Awaiting
(nothing back yet), colour-matched. It reads Embroidery Work Order Item's
own `ordered_qty` / `received_qty`.

### The PO's linked-documents table (render_linked_docs_html)

The tabbed table under a Purchase Order (Embroidery / Orders (SCO) / Stock
Entries / Receipts / Purchase Receipt / Invoices) is `table-layout: fixed`,
which makes three things load-bearing:

- **Never `overflow: hidden` + `text-overflow: ellipsis` on its `td`.** Under
  fixed layout that CLIPS the cell instead of wrapping it — Stage text like
  "Returned to Jobber (Closed)" and the Items list were cut off rather than
  wrapped, which is what "not showing fully" meant. Cells wrap
  (`overflow-wrap: break-word`) and the widths below give them room.
- **Fix every column EXCEPT Items**, and let Items absorb the remainder. Only
  ID and Items had widths before, so a five-column tab left the other three
  fighting over what was left; fixing Items as well left 13–38% unallocated
  depending on the tab, and an unlisted column (Due Date) fell back to `auto`.
- **`min-width` on the table**, with `overflow-x` on `.sc-content`, so a
  narrow viewport scrolls rather than crushing five columns.

The per-item qty ("Ord:20, Rec:20") sits beside the item name. It was
`justify-content: space-between`, which flung it to the far edge of a wide
Items cell and left a gap that read as broken layout.

### The mapped-document preview names its source documents

`so_show_mapped_doc_preview` (`sales_order.js`) previews any mapped document
before it's created. Its last column used to be Warehouse, which answers
nothing useful at that moment — "which Delivery Note am I invoicing?" is the
real question when a Sales Invoice is raised from one or more DNs, and a bare
item list can't answer it.

That column is now the **source document** each mapped line came from,
rendered as a link with the source's own date and status beneath it, plus a
Customer column whenever the rows carry a Sales Order that isn't already the
source. The mapped doc only carries the source *names*, so the rest is
fetched after the dialog is already open and filled into the cell it belongs
to — deliberately in the table itself rather than a summary block above it,
which just repeated what the column already said.

Two things this got wrong and must stay right:

- **Precedence.** A Purchase Order mapped from a Material Request carries
  BOTH `material_request` and `sales_order` on every row. The source is the
  MR, so `material_request` is checked first (then `delivery_note`,
  `purchase_receipt`, `sales_order`) — otherwise "Review Purchase Order —
  from Material Request" linked to the Sales Order and never named the MR.
- **Per-doctype fields.** Frappe's client-side `get_list` rejects the whole
  query with "Field not permitted in query" for a field the doctype doesn't
  have. A Material Request is dated `transaction_date`, not `posting_date`,
  and has no `grand_total`/`currency` at all — asking for those broke this
  dialog outright. The date field and whether a total exists are therefore
  resolved per doctype, not assumed.

A note under the table states what the document is doing relative to what
was already raised — for an MR source, that the request already exists and
this order covers the balance still to order against it — rather than
leaving that to be inferred from an item table and a document id.

### Accounting of a job-work receipt

The stitching cost goes into the finished goods' stock value on the Subcontracting Receipt and waits
in **Job Work Received But Not Billed** (a liability) until the jobber's Purchase Invoice clears it —
see `docs/chart-of-accounts.md` › Rules. The service Purchase Receipt itself posts nothing, and its
service line carries no warehouse (`job_work.clear_service_line_warehouse`), so ERPNext's "No
accounting entries for the following warehouses" message no longer appears.

**GST ITC-04:** every Subcontracting Receipt names the challans its goods went out on — the "Send
to Subcontractor" Stock Entries — in India Compliance's *Original Document References* table.
`job_work.fill_itc04_references` (before_validate) fills it with India Compliance's own suggestion
(`get_relevant_references`, what its "Fetch Original Document Reference" button does), so its
warning "Please Select Original Document Reference for ITC-04 Reporting" no longer appears;
`patches/itc04_subcontracting_receipt_references.py` filled the receipts submitted before.

### "Add Subcontract Item" (manual entry)

A small dialog (`show_add_subcontract_item_dialog` in `purchase_order.js`,
server-built by `build_subcontract_item_row`) for manually adding one
subcontracted row: Service Item → Finished Good → BOM → Qty, each a real
searchable Link field. The row it adds replaces the empty row a new PO starts with
(`po_drop_blank_items`, as the other add-item dialogs do) — before, that blank row stayed on top and
had to be deleted by hand before saving.

Core ERPNext's own `fg_item` trigger (`erpnext/buying/.../purchase_order.js`)
only auto-fills anything when a **Subcontracting BOM** record exists for
that finished good — and even then it silently picks one Subcontracting BOM
record for a finished good without ever asking, confirmed live: submitting
a second BOM version for an item that already had one auto-registers a
second Subcontracting BOM row, and core's lookup just returns the first one
it finds. So this app always checks the Finished Good's own Item BOMs
directly and asks when there's more than one, rather than trusting core to
have resolved that unambiguously. `fg_item_qty` and `qty` are kept 1:1 (this
company's own convention, confirmed against every real row on file —
Stitching Charges, Order Charges — never a non-1 conversion factor).

The Finished Good field is filtered the same way core's own grid-level
`fg_item` query is: `is_stock_item=1, is_sub_contracted_item=1,
default_bom != ""` — an item with no BOM at all just leads to an unusable
BOM field one step later.
It searches with ERPNext's `item_query` (`po_fg_item_query`, also set on the grid's
Finished Good column) — every word, any order; see `docs/list-search.md`.

Service Item comes filled in (`default_subcontract_service_item`): the one most active
Subcontracting BOMs use (Stitching Charges); choosing a Finished Good switches it to that
item's own Subcontracting BOM service item. Disabled or stock items are never filled in
(Order Charges is disabled, so its one Finished Good gets Stitching Charges). It can be changed.

### "Create SC" — Raw Material Stock Check & Planning

`show_stock_check_dialog` in `purchase_order.js`, submitting via
`create_subcontracting_docs` in `purchase_order.py`.

Two independent ceilings on how much RM can actually be sent to the
jobber, and the dialog's "Max You Can Send" column is whichever is
**lower**:

1. **Physical stock** (`Available Qty`).
2. **Stock Settings' Over Transfer Allowance** — `Required Qty × (1 +
   allowance% / 100)`. This is a real ERPNext-enforced ceiling on the
   Material Transfer submission itself, independent of physical stock —
   sending more than this % over the SCO's required qty gets rejected at
   submit time regardless of how much stock is on hand. The field is
   `Stock Settings.mr_qty_allowance` (labelled "Over Transfer Allowance" in
   the UI — the fieldname itself is a historical mismatch). Read via the
   whitelisted `get_over_transfer_allowance()` wrapper, **not** a direct
   client-side `frappe.db.get_single_value('Stock Settings', ...)` call —
   that enforces read permission on the Stock Settings doctype itself,
   which a Purchase/Manufacturing Manager (the actual users of this dialog)
   does not have.

`create_subcontracting_docs` also clamps the real Stock Entry transfer qty
to whatever's *actually* in Bin at submit time (not the 2dp-rounded display
figure) — MariaDB float noise on `Bin.actual_qty` (e.g. `13.999999999994`)
otherwise makes ERPNext's own stock-sufficiency check reject a request for
exactly the displayed "14".

This dialog's own Required Qty is this app's own BOM explosion
(`_explode_rm_requirements`), not ERPNext's — it's a preview/estimate of what
the later Subcontracting Receipt will actually want to consume (computed
there from `bom_item.qty_consumed_per_unit * row.qty * row.conversion_factor`),
not a byte-identical recomputation. Worth knowing if the two ever need
reconciling, but not a new risk introduced by anything below.

#### Which BOM gets exploded, and normalizing its own reference quantity

A Finished Good can have more than one active BOM. The one a subcontracted
Purchase Order Item row is produced against is resolved by
`_resolve_po_item_bom`, in this order: the linked **Sales Order Item's own
`bom_no`** (via `sales_order_item`), then the row's own `bom`, and the
Finished Good's `default_bom` only for a row with neither (e.g. a manual
"Add Subcontract Item" row with no Sales Order behind it).

Reading the Sales Order directly is not optional: **ERPNext core wipes
`Purchase Order Item.bom` on every save** in the new subcontracting flow
(`BuyingController.validate_for_subcontracting`, the `else` branch sets
`item.bom = None` whenever `is_old_subcontracting_flow` is off). So any BOM
stamped onto the PO row — by `validate_and_get_items_for_po`, or by the
grid's own `fg_item` BOM picker — never survives to the saved PO; confirmed
on PUR-ORD-2026-00135, all three Finished Good rows saved with `bom` null.
The Sales Order Item's `bom_no` is the only durable record of the chosen BOM.
A limitation that follows: a row with **no** Sales Order behind it (manual
"Add Subcontract Item") loses its hand-picked BOM on save and falls back to
the Finished Good's `default_bom`.

Both places that turn this into raw material use it:

- **The dialog's Required Qty** — `_explode_rm_requirements`.
- **The Subcontracting Order itself** — `create_subcontracting_docs` sets
  each SCO item's `bom` from `_resolve_po_item_bom` before `insert()`. This
  is essential, not cosmetic: ERPNext's own mapper
  (`SubcontractingOrder.populate_items_table`) picks the SCO item's BOM by
  itself — the Finished Good's active *Subcontracting BOM* record, else its
  `default_bom` — and never looks at the PO row or the Sales Order. Left
  alone, the dialog could show the right figures while the SCO's
  `supplied_items`, the Material Transfer built from them
  (`make_rm_stock_entry`), and the later Subcontracting Receipt's
  consumption all used a different BOM. Setting `item.bom` before insert is
  enough: `validate()` re-explodes `supplied_items` from it.

The dialog shows where every figure comes from, since a subcontract PO can
carry several Finished Good rows (different Sales Orders, different BOMs)
while the table itself has one combined row per raw material (that total is
what gets transferred). `_explode_rm_requirements` records a display-only
`sources` list per raw material (Sales Order, Finished Good, this round's
qty, BOM, per-piece qty, contribution), returned by
`get_required_raw_materials_for_po`. The client renders it twice: a
"Finished Goods in this Subcontracting Order" table above the main one
(Sales Order · Finished Good · qty · BOM used · raw material for 1 piece),
and under each raw material, one line per contributing row
(`2.5 Nos per piece × 40 = 100 Nos`). None of it feeds any calculation or
validation.

A search box above both tables matches raw material code/name, Sales Order,
customer name, Finished Good code/name and BOM (every word typed must match
somewhere on the row; a raw-material row matches via any of its `sources`).
It only shows/hides rows in place — hidden rows are still validated and still
included in the Material Transfer, so filtering can never silently drop a raw
material from what gets sent.

Confirmed live on PUR-ORD-2026-00131 (Beige T Shirt × 40; SO chose BOM-002 =
2.5 fabric + 7 buttons, default BOM-001 = 1.5 + 6): before, 60 fabric / 240
buttons (BOM-001); after, 100 / 280 in both the dialog and a dry-run of the
SCO's supplied items.

`get_pending_so_with_material_stock` used to trust the CLIENT's payload for
this (`entry.get("bom_no") or entry.get("bom")`) even though it had already
read the authoritative `so_item.bom_no` from the database a few lines above,
for an unrelated purpose. A stale dialog, or any caller that didn't send
`bom_no`, silently produced a row with `bom` empty — which
`_explode_rm_requirements` then fell back to `default_bom` for, with no
error and no visible sign that the "wrong" BOM (for a Finished Good that has
more than one) was used. `bom_name` now reads `so_item.bom_no` first, the
client payload only as a fallback for a caller with no Sales Order Item to
read from at all (e.g. "Add Subcontract Item", the manual dialog, where the
user picks the BOM directly — that path was never Sales-Order-linked and
still isn't).

Separately, `BOM Item.qty`/`stock_qty` are the quantities needed for the
BOM's own reference batch size (`BOM.quantity` — usually 1, but not always),
not automatically "per 1 finished good." `_explode_rm_requirements` used to
multiply raw `bom_item.qty` (the row's own, possibly non-stock, UOM)
straight by the Finished Good qty with no division by `BOM.quantity` —
correct only for a BOM whose Quantity happens to be 1. It now uses
`bom_item.stock_qty / bom.quantity`, the same normalization
`get_pending_so_with_raw_materials_summary` already applied to this same BOM
data (see its own `stock_qty_per_unit` above). `check_bom_raw_materials_in_stock`
in `custom_script.py` — the single, shared "is RM physically in stock" gate
reused by every BOM-row guard across this app (the SO-fetch dialogs, Order
Flow's Subcontract PO action, its Sales Tracker shortage indicator) — had
the identical gap and got the identical fix (`qty_per_fg` now divided by
`bom_doc.quantity`), so a stock-sufficiency check and this dialog's own
Required Qty can no longer disagree over a BOM whose reference quantity
isn't 1.

Each row's `qty_to_supply` must be persisted onto its own data object the
first time `rebuild_table` renders it (defaulting to `required_qty`), not
just resolved into a local variable used for that render's HTML. The
"Create SCO & Material Transfer" button's enabled/disabled state is
recomputed on every keystroke by scanning **every** row's `qty_to_supply` in
`updated_materials` (`update_row_ui`'s `any_error` check) — a row nobody has
typed into yet would otherwise still read as `undefined` there (even though
its input visibly shows the correct default), which the exceeds-check treats
as supplying 0 — always short of Required Qty. That silently kept the button
disabled forever after touching just one row, even once every row's own
displayed value was valid.

`updated_materials` (the dialog's one working copy, built once from the
server response) is what every part of the dialog reads and writes,
including the FINAL submit-time re-validation in `primary_action` — that
validation used to read the original, never-mutated `materials` parameter
instead, so it could reject a qty the table itself was already showing as
valid the moment anything (see below) changed a row's `required_qty` after
the initial render.

#### Every raw material's "Qty to Supply" is independent — supplying less than Required Qty warns, never blocks or links rows together

The Subcontracting Order this dialog creates is **always** raised for the PO
row's full remaining Finished Good qty (`_remaining_fg_qty`) — nothing here
ever reduces it. Each raw material's own "Qty to Supply" is completely
independent of every other raw material, including other ones feeding the
SAME Finished Good, and independent of the SCO's own qty. This was a
deliberate reversal of an earlier version of this feature that tried to
infer and auto-shrink a shared "batch size" from one edited raw material —
in practice, sending different amounts of different raw materials for the
same Finished Good (because they don't all happen to be on hand at once) is
a normal, wanted workflow, not something to couple together or guess at.

Supplying less than Required Qty for a raw material is a real, legitimate
choice — often the jobber simply gets less, with no follow-up transfer
planned, so neither the row note nor the confirm dialog tells the user to
send "the rest" later. It shows a warning icon/note on the row (`fa-
exclamation-triangle`, "Sending N less than Required") but never disables
"Create SCO & Material Transfer" and never touches any other row. Only
exceeding **Max You Can Send** (physical stock, or Stock Settings' Over
Transfer Allowance) is still a hard block — that's a real ERPNext-enforced
ceiling, unrelated to Required Qty.

On submit, `check_rm_supply_shortfall` (whitelisted, called before
`create_subcontracting_docs`) re-derives Required Qty per raw material from
`get_required_raw_materials_for_po` and compares it against what's actually
being supplied. If anything is short, the client shows a `frappe.confirm`
listing exactly which raw materials and by how much, so under-supplying is
always a knowing choice, never a silent one — mirroring "Receive Goods for
SCO"'s own `check_over_collection_limit` confirm-don't-block pattern for its
over-collection case. `create_subcontracting_docs` itself no longer performs
any Required-Qty validation or SCO-item-qty adjustment at all — it just
raises the SCO at full qty and applies whatever "Qty to Supply" figures were
confirmed to the Material Transfer.

#### The Stock Entry carries exactly the typed qty — decimals included

BOMs here are often fractional per piece (0.8, 0.6, 2.5 …), so every qty in
this flow uses the Stock Entry's own qty precision
(`frappe.get_precision("Stock Entry Detail", "qty")` = System Settings
`float_precision`, 3 on this site) — the dialog (`QTY_PREC`, from
`frappe.boot.sysdefaults.float_precision`), `get_required_raw_materials_for_po`,
`check_rm_supply_shortfall` and `create_subcontracting_docs` alike. 2dp was
used before, which rounded e.g. 0.125/piece × 3 = 0.375 to 0.38, so the
dialog no longer matched the SCO.

When one raw material has several Stock Entry rows (one per SCO line
consuming it — e.g. the same raw material for two Finished Good rows from
different Sales Orders), `_allocate_qty_across_rows` splits the one typed
figure so the rows sum to **exactly** that figure:

- It works in integer thousandths, never floats. The previous approach
  (prorate with floats, then `ceil` each row to 2dp) turned a typed 0.8 into
  0.81 even on a single row, because 0.8 × 100 in float is
  80.00000000000001 — about 1 in 8 simple decimal values came out a
  hundredth high.
- Each row keeps its own BOM-derived qty (what ERPNext computed for that
  SCO line), and only the difference between the typed total and their sum
  is spread across rows, in proportion to their size, largest remainder
  first. So sending exactly Required leaves every row exactly as ERPNext
  computed it, and sending more never cuts a row below what its own
  Subcontracting Receipt will consume (the "Consumed Qty must be <=
  Available Qty" failure the old ceiling-rounding existed to prevent).
  Only when the user deliberately sends less than Required in total can a
  row end up below its own need — which is exactly what they chose.

Verified on 20,000 random cases (rows always sum to the typed total at 3dp,
never negative, never changed when the typed total equals Required, never
below a row's own need when sending at least Required), and end to end on
PUR-ORD-2026-00135 (typed 239.7 / 640.45 / 140.8 / 9.6 → Stock Entry
totals exactly 239.7 / 640.45 / 140.8 / 9.6 across 7 rows).

"Max You Can Send" floors the Over Transfer Allowance cap to that precision
rather than rounding it, so it never offers a thousandth more than ERPNext's
own over-transfer check allows. The +/− buttons step by 1 but round the
result to the same precision, so 10.4 + 1 shows 11.4, not
11.400000000000002; any decimal can be typed directly.

### "Receive Goods for SCO" — over-collection produces ONE Purchase Receipt, not two

`show_receive_items_dialog` in `purchase_order.js`, validated by
`check_over_collection_limit` and submitted via `create_receipt_documents`
in `purchase_order.py`.

One SCO can carry the same Finished Good several times (different Sales
Orders, different BOMs), so each dialog row shows the Finished Good (name,
code, and the SCO line's own BOM) and a "Sales Order / Customer" column —
`get_pending_sco_items` resolves the Sales Order through the SCO item's
`purchase_order_item` → Purchase Order Item `sales_order`, and the customer
name from that Sales Order. Display only.

#### PO timeline records every send and receive, with less / more

Both actions leave a table comment on the Purchase Order so short or excess
quantities are on record, not just visible for the moment in a dialog:

- **Sending raw material** (`create_subcontracting_docs` →
  `_comment_rm_sent`): per raw material, Required (the SCO's own supplied
  items — each line's own BOM) vs Sent (the Material Transfer's rows),
  titled with the SCO and Stock Entry names.
- **Receiving finished goods** (`create_receipt_documents` →
  `_comment_fg_received`): per SCO line, Finished Good, Sales Order
  (customer), BOM, Pending vs Received, titled with the SCO and the
  SCR / Purchase Receipt / extra Stock Entry created. Pending is captured
  before any document is created, since submitting the SCR changes each
  line's `received_qty`.

The Difference column reads "N less", "N more" or "as expected"
(`_qty_diff_html`, at 3 decimals).

#### Consumed raw material is rebuilt per SCO line when a Finished Good repeats

ERPNext core has a pooling bug in the Subcontracting Receipt under Buying
Settings "Backflush Raw Materials of Subcontract Based On" = "Material
Transferred for Subcontract" (this site's setting — keep it; "BOM" makes
every short supply fail at receipt). `SubcontractingController` pools
transferred material per **(raw material, Finished Good, SCO)** —
`get_available_materials` — but divides by the qty to receive per
**(Finished Good, SCO, BOM)** — `__get_pending_qty_to_receive`. When one SCO
has the same Finished Good on several lines under different BOMs (the normal
case now that each line uses its own Sales Order's BOM), the first line is
charged the entire pool and the rest get nothing. Confirmed on
SC-ORD-2026-00020 (Beige T Shirt × 3 lines, BOM-002/003/003): line 1
"consumed" all 991 Buttons sent for the three lines against 280 sent for it,
and submit failed with "Row 1: Consumed Qty 991.0 Nos must be less than or
equal to Available Qty For Consumption 280.0 Nos".

`create_receipt_documents` calls `_fix_scr_consumption_per_sco_row(scr)`
between the SCR's first save and its submit. For every receipt line whose
Finished Good appears on more than one line of its SCO, it discards ERPNext's
consumed rows and rebuilds them from that line's own SCO supplied items:
consumed = (`total_supplied_qty` − `consumed_qty`) for that SCO line, times
(qty received now ÷ that line's pending qty), or all of it when the line is
fully received. Rates come from ERPNext's own `set_rate_for_supplied_items`,
so valuation is unchanged in method. The rebuilt rows survive submit's
re-validation because ERPNext only regenerates supplied items for receipt
lines whose item/qty changed since the last save. Lines of a Finished Good
that appears once on its SCO are left exactly as ERPNext computed them.
Verified by dry run (rolled back): full receipt — every line consumes
exactly what was sent for it, including a short-supplied 95.617 against 100
required; partial receipt of 20/40 — half of that line's material, with
rates and the Finished Good's rm cost per qty set.

This is a workaround in this app, not an edit to ERPNext; it also only
covers receipts made through "Receive Finished Goods". A Subcontracting
Receipt made directly from ERPNext's own SCO form for such an order will
still hit the core bug.

A jobber can return more finished goods than the SCO ordered, up to Admin
Settings' `allow_over_collecting_of_fg` % (rounded up). For each requested
qty, the backend splits it into a **normal** portion (within the SCO
line's own pending/ordered qty) and an **extra** portion (the
over-collected balance):

- Normal portion → Subcontracting Receipt → Purchase Receipt, via
  `make_purchase_receipt` from `erpnext.subcontracting...subcontracting_receipt`
  (aliased `make_purchase_receipt_from_scr`).
- Extra portion → a "Material Receipt" Stock Entry (this is what actually
  puts the extra physical FG into stock — an SCR can't be submitted for qty
  above what the SCO ordered) **and** a service-item charge for paying the
  jobber for the extra pieces.

That service-item charge is appended onto the **same** Purchase Receipt
object as the normal portion (before it's saved/submitted) rather than
built as a second document — a receipt that mixes normal and extra qty
must produce exactly one PR. A fresh PR is only created from scratch when
a batch is *purely* extra (no normal SCR portion at all in that submission).

The extra qty is flagged three ways on that single PR, so it's never just
a number that blends into the rest of the document:

- `custom_extra_fg_collect_from_jobbers` / `custom_reference_id` (existing
  custom fields, also used on the Stock Entry side) are set on the PR
  whenever it carries *any* extra rows — even when most of the document is
  normal SCR-derived rows. This is what `get_linked_subcontracting_docs`'s
  "Extra" badge (in the PO's linked-documents dashboard,
  `render_linked_docs_html`) keys off.
- Each extra row's own `description` is prefixed `⚠ EXTRA (over-collected
  beyond SCO qty) — {item}: {qty}`, visible directly in the PR's item
  table/print-out.
- A `Comment` is added to the submitted PR listing exactly which items and
  quantities were over-collected.

The returned `has_extra` flag (not a document name) tells the client-side
success message in `create_receipts_now` whether to note "includes extra
over-collected qty" next to the single PR link — there is no separate
"extra PR" name to report any more.

## Rounding conventions

- **Purchase/production suggestions round UP** (`qty_round_up` /
  `qty_round_indicator` in `purchase_order.js`) — you cannot buy or produce
  a fractional unit, so a computed shortfall of `6.001` should suggest `7`,
  with a visible "rounded up from 6.001" indicator, never a bare `6.001`.
- **Stock/coverage comparisons round to 2dp at the source**, not just at
  display time — `Bin.actual_qty` and similar accumulate float residue
  across many stock-ledger transactions (e.g. `83.999999999999994` for a
  physical 84), and comparing that raw figure against a clean required
  qty produces a phantom fractional shortage. Round once, where the number
  is first read, so every downstream comparison agrees with what's
  displayed.

## Purchase Invoice: "Get Items from PR" (`purchase_invoice.js`, `purchase_order.py`)

The dialog lists receipt lines still to bill for the supplier (`get_pending_pr_items`). On
**Update Invoice Lines** the chosen lines and quantities go to `map_pr_items_for_invoice`, which
builds them with ERPNext's own `make_purchase_invoice` (Purchase Receipt → Purchase Invoice), so
UOM, conversion factor, rate, discount, warehouse, PO link and accounts are the receipt's. The
dialog used to set `item_code` on a blank row and then the fields one by one; ERPNext's item fetch
then overwrote the UOM with the item's purchase / stock UOM and saving failed with "UOM must be
equal to 'Meter'". A quantity above what the line still has to bill (after earlier invoices and
returns) is refused. Rows are referenced by index (`dialog._pr_rows`), not JSON in an HTML
attribute, so item names with an apostrophe work.

**Subcontract (job work) receipts.** A subcontract PO's receipt is a Purchase Receipt made from its
Subcontracting Receipt (`is_subcontracted = 1`). The dialog's "Show Subcontracted (Job Work)
Receipts" box decides which kind is listed (one invoice can't mix them; the server refuses it). It
opens on the jobber flag / the invoice's own Is Subcontracted, and otherwise on whichever kind the
supplier actually has waiting (`pending_pr_line_counts`; both counts are shown under the box) —
jobbers without the flag used to see an empty list. The invoice header (Is Subcontracted, Supplier
Warehouse) comes from the same mapping (`map_pr_items_for_invoice` returns `header`), so it is the
receipt's warehouse ("Jobers Warehouse - IND" here), not a hard-coded name set on the lines.

## A subcontracted Purchase Order must be on a jobber (`guard_subcontract_po_jobber`)

`Supplier › Is Jobber` (`custom_is_jobber`) marks job-work suppliers. Once Is Subcontracted is ticked
the PO's supplier list shows only jobbers (`apply_supplier_filter`), but choosing the supplier first
and ticking the box afterwards — or creating the PO from code — got around it. Now the form says
"Not a Jobber" as soon as the two don't match (`po_check_jobber`), and the server refuses to save or
submit (Purchase Order `validate`). An already submitted PO is left alone (Update Items keeps
working). Such POs, raised before this check, still bill correctly: the Purchase Invoice "Get Items
from PR" dialog opens on the subcontract receipts the supplier has waiting, whatever the flag.

## Purchase Order lines over their Material Request (`check_po_against_mr`)

ERPNext checks a Purchase Order against its Material Request lines only at submit: all submitted POs'
`stock_qty` for an MR line may not exceed the line's `stock_qty` plus the over-receipt allowance
(Item › Over Delivery/Receipt Allowance, else Stock Settings) — "Limit Crossed … over limit by Stock
Qty …". It bites a draft made while the MR line was open, after another PO ordered it (e.g. a 1.68 m
line, 40 % allowance, 1.68 already ordered → 0.672 left, the draft is 1.008 over).

`purchase_order.check_po_against_mr` runs the same arithmetic for the open form (other submitted POs
+ this PO's lines in grid order) and returns the lines to correct with the quantity each may keep.
`purchase_order.js` runs it on refresh, after save and when a qty changes; over lines turn red and a
note above the items lists them with **Correct quantities** (sets each to what is left, removes a
line with nothing left). `before_submit` stops with the same list. The Order Flow Submit window
(`dashboard_submit.get_submit_preview` → `mr_over`) shows them too and won't submit.

## Job work is received from the Sub PO only

Finished goods of a subcontract PO are received with the PO's **Receive Finished Goods** (the Sub PO
row on Job Work has the same), which makes the Subcontracting Receipt and its Purchase Receipt
together. So the other ways in are not offered: the Subcontracting Order form hides **Create ›
Subcontracting Receipt** (`public/js/subcontracting_order.js`, with a note linking back to the PO), and
the Job Work › Sub Receipts table shows "Receive from the Sub PO: Receive Finished Goods" instead of a
Create Subcontracting Receipt button. The standard receipt buttons on the subcontract PO itself were
already removed. The Order Flow **Embroidery - Full Piece** list doesn't offer it either — a Full Piece
row has only **Receive from Jobber** (the embroidery return); the same shortcut still appears on an
**Embroidery - Panel** row once its panel job is closed (`load_ewo_receive_actions`, panel rows only).
