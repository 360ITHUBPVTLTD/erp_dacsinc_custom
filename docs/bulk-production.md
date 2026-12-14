# Bulk Production Plan — make-to-stock production

A **Bulk Production Plan** is a standalone, submittable document for producing items **into our own stock**
(a school / bulk run). It is **not a Sales Order** — there is no customer, GST, address, Pick List, Delivery
Note or Sales Invoice anywhere, and nothing shows in any sales list or report. It runs the production side
only: Material Request → Purchase / Subcontract PO → receipt into a warehouse, with the produced goods held
as stock (optionally reserved).

Doctype: `erp_dacsinc_custom/doctype/bulk_production_plan` (+ child `Bulk Production Plan Item`).
Server: `erp_dacsinc_custom/bulk_production.py`. Spec / design history: `.scratch/bulk-production-plan/spec.md`.

## The grid

Add items + target quantities. On picking an item the form auto-fills its **default BOM** and shows its
**free stock** and **what's already on order** straight away (and again on *Refresh Stock & Availability*):

- **In Stock** = free stock in the target warehouse = actual − ERPNext-reserved.
- **On Order** = qty already coming in = ordered (POs / Subcontract POs) + indented (Material Requests).
- **Produce** (per row, with a plan-level default): **Full** = the whole Required qty; **Only Shortage** =
  `Required − In Stock − On Order`. Editable.
- **Route** follows the BOM: a **BOM item → Subcontract PO** (jobber); a **no-BOM item → buy** (MR → PO).
  (No in-house manufacture / Work Orders.)
- **Reserve** (per row, default on): hold the produced stock — see Reserve below.

## Approval

The plan is **submittable**; approval = submit. Only a user in **Admin Settings › Bulk Production Approval**
(a multi-user list) — or a System Manager / Administrator — may approve (`bulk_production.guard_approval`,
`before_submit`). Production can only be raised **after** approval. The form's **Approve Plan** button (and
`approve_bulk_production_plan`) submits it; a non-approver sees a note instead. One step — no merchandiser
stage, no GST / address check.

## Raising production + the Internal Bulk Production flag

**Create Production (Request Materials)** on an approved plan (`create_production`) raises **Material
Requests**:

- buy rows → a Purchase MR for the item;
- BOM rows → a Purchase MR for the BOM's **raw materials** (the "Request RM" step; the Subcontract PO to the
  jobber follows once the RM is in stock).

Every procurement document raised from a plan carries the **Internal Bulk Production** flag
(`custom_internal_bulk_production` + a `custom_bulk_production_plan` link) — created on **Material Request,
Purchase Order, Subcontracting Order, Purchase Receipt, Subcontracting Receipt** (`setup_fields`,
after_migrate). The flag **follows the whole chain automatically** (`propagate_flag`, on each doc's
validate): a PO inherits it from its source MR, an SCO from its PO, a receipt from its PO / SCO. It is a
**standard filter** on those lists, so the purchase & production teams can see / filter which requests are
internal bulk vs customer orders.

## Tracking + stages + completion

The plan form shows a **Production Status** panel (`get_plan_progress`): per item, how much of the Produce
Qty is now in stock (received), what's pending, and a progress bar — plus the native **Connections** to its
Material Requests / POs / Subcontracting Orders / Receipts.

Status advances automatically on each flagged receipt (`maybe_complete_plan`, on Purchase / Subcontracting
Receipt submit / cancel): **Approved → In Production** (first goods in) → **Completed** (every item's Produce
Qty received). "Received" = finished goods taken into the target warehouse on the plan's own flagged
receipts (`_plan_received`).

## Reserve / hold / release

Reserve holds produced stock so **no customer order or POS can take it**. It works by moving the stock to a
separate **Bulk Reserved** warehouse (created by `ensure_reserved_warehouse`, with the target warehouse's
inventory account) that POS and customer orders don't draw from — a genuine hold.

- **Reserve Produced Stock** (`reserve_stock`): moves each reserve row's free stock from the target
  warehouse to Bulk Reserved, up to its Produce Qty. Clamped to what is actually free and still unreserved.
- **Release All Reserved** (`release_stock`): moves it back (all, one item, or a part). Clamped to what is
  actually held. Cancelling the plan releases everything first (`release_all_on_cancel`).
- `reserved_qty` on each row tracks how much is currently held.
- **No reserve** = the produced stock simply stays in the target warehouse as **normal free stock** that any
  order / POS can use. (Reserve is the switch that stops that.)

## The dashboard

Order Flow has a **Bulk Production** tab (next to Sales Tracker): every plan with its status, items, to-produce
/ received / reserved quantities and overall progress, plus **New Bulk Production Plan**
(`get_bulk_production_plans`). The flagged MR / PO / SCO still appear in the **Purchase & Job Work** tabs and
their lists, marked with the flag.

## Deploy

Pull + **migrate** + **build** + restart. The migrate creates the doctype + the Admin Settings field;
after_migrate creates the flag fields and the Bulk Reserved warehouse (idempotent). Then add the approvers in
**Admin Settings › Bulk Production Approval**. Add-only — no existing Sales Order / sales flow changes.
