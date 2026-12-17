# Bulk / make-to-stock production (Bulk Orders)

A **bulk order** is a school / bulk run produced **into our own stock**. It **is a Sales Order** —
flagged `custom_is_bulk_order` and placed against a **Bulk Production customer** — so it gets the full
**Item Stock & Action Plan** widget (production actions, RM table, incoming / stock) for free. Its sales side
(Pick List / Delivery Note / Sales Invoice) is blocked: it only ever produces into stock, and the produced
goods are then moved with **Transfer Stock**.

Server: `erp_dacsinc_custom/bulk_order.py`. Form flag: `public/js/bulk_flag_form.js`. Dashboard: Order Flow ›
**Bulk Production** tab (`order_flow.js`). Design history: `.scratch/bulk-production-plan/spec.md`.

Everything is gated on the bulk flag — an ordinary Sales Order behaves exactly as before.

## Fields (created on every migrate)

- **Customer › Bulk Production Customer** (`custom_is_bulk_production`, Check, after Customer Type). Only
  Admin (Administrator / System Manager / Super Admin / Admin) or Production Manager may tick it
  (`guard_bulk_customer_flag`, Customer validate). There can be several such customers. The internal
  **"Bulk Production (Stock)"** customer is created on first use (`ensure_bulk_customer`, from
  `get_bulk_meta` / `create_bulk_so`), never at migrate.
- **Sales Order › Bulk / Make-to-Stock Order** (`custom_is_bulk_order`, read-only) — mirrored from the
  customer's flag on every save (`set_bulk_flag`, before_validate). 0 for every ordinary order.
- **Sales Order › Bulk Produce Mode** (`custom_bulk_produce_mode`, hidden): **Full** = produce the whole
  qty; **Only Shortfall** = produce only what is short of current stock. Set by `set_produce_mode`; the UI
  locks the toggle once production has started.

These are made by `bulk_order.setup` in **`after_migrate`**, not shipped as JSON. The Order Flow page reads
`custom_is_bulk_order` on every load (`all_bulk_so_names`, and `_NOT_BULK_SO` in the tab queries), so a site
without the field can't open the dashboard at all ("Unknown column … custom_is_bulk_order").

## Approval — one step, "Bulk Approve"

Bulk orders skip the merchandiser / final-approval route. The Sales Order Workflow carries a
**Draft → Approved "Bulk Approve"** transition (condition `doc.custom_is_bulk_order == 1`, self-approval
allowed), one row each for System Manager, Super Admin and the **Bulk Order Approver** bridge role. The
normal **Draft → Submit for Merchandiser Approval** row carries `doc.custom_is_bulk_order != 1`, so a bulk
order can't take the sales route; ordinary orders (0 / NULL) still match it.

**Bulk Order Approver** is kept assigned to exactly the users in **Admin Settings › Bulk Production
Approval** (`sync_approver_role`, on Admin Settings update and on migrate — users on a Role Profile are
skipped, as with the Sales Order Final Approver sync). `approve_bulk_so` applies the transition.

`ensure_bulk_workflow` **adds** these rows only when missing. It never rebuilds the workflow:
`setup_sales_order_workflow(force=True)` empties and re-creates every state / transition, which would wipe
rows added once by patches (e.g. the Approved-state edit roles from `sales_team_approved_state_edit` /
`sales_team_approved_all_edit`). Don't call the forced rebuild from setup / migrate code.

## No sales documents

`guard_no_sales_docs_for_bulk` (validate on **Pick List, Delivery Note, Sales Invoice**) refuses any line
raised against a bulk order — the server backstop for the buttons the form already hides. Bulk orders are
also kept out of the Sales Tracker and the approval queues (`_NOT_BULK_SO` in `order_flow_api.py`).

## Producing

From the order's Item Plan (or the Bulk Production list):

- **BOM items** are produced via Subcontract PO; the toolbar's **Raw Material MR · N** — `make_all_rm_mr` —
  raises one Material Request for the short RM of every BOM item, aggregated per raw material (per item:
  **Request Raw Material**).
- **Non-BOM items** are bought: `make_item_mr` raises an MR for the remaining produce qty.
- `get_bulk_order_plan` is the one data source for both the order form's widget and the dashboard;
  `get_item_rm` / `get_item_stock` / `get_item_availability` feed the row expanders and the create prompt.

Every document that belongs to a bulk order (MR, PO, PR, PI, SCO, DN, SI and the SO itself) shows a
**BULK PRODUCTION** indicator and banner (`bulk_flag_form.js` → `doc_is_bulk`). Each document is traced
back to its Sales Order through fields ERPNext really has. MR, PO, PR and SI lines carry `sales_order`; DN lines
carry `against_sales_order`. Purchase Invoice lines have no `sales_order`, so a PI goes through its lines'
Purchase Order / Purchase Receipt. An SCO goes through its `purchase_order`, and a Subcontracting Receipt goes
through its lines' Purchase Order / SCO.

## Completion and transfer

- **Auto-close**: on every Purchase / Subcontracting Receipt submit, `maybe_autoclose` closes each open bulk
  order that is now fully produced; on receipt cancel, `reopen_on_cancel` re-opens one that no longer is.
  Ordinary receipts match no bulk order and touch nothing.
- **Transfer Stock** (`transfer_stock`): a Material Transfer moving produced stock out of the order's
  warehouse (default VV Puram - IND), each line clamped to the order's remaining required qty and to the free
  stock on hand. `get_transfers` / `get_transfer_status` show the history.

## The dashboard

Order Flow › **Bulk Production** tab (`get_bulk_orders`): every flagged Sales Order with its stage, produced
qty and item summary; **New Bulk Production Order** (`create_bulk_so`, items + optional BOM, produce-into warehouse,
Bulk Production customer). Rows in the Purchase / Job Work tabs that belong to a bulk order are flagged
using `all_bulk_so_names`.

## Deploy

Pull + **migrate** + **build** + restart. Migrate runs `bulk_order.setup` (fields, approver role, Bulk
Approve rows, approver sync) — idempotent and add-only. Then add the approvers in **Admin Settings › Bulk
Production Approval**, and tick **Bulk Production Customer** on the customers to produce for (or let the
internal one be created on first use). The old standalone *Bulk Production Plan* doctype is gone
(`patches/remove_bulk_production_plan.py`).
