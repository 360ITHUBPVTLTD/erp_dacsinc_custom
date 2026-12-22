# Daily Jobber Report Email and Jobber Tracker

One email a day to the Admin about stitching jobbers' open SCO POs: what is pending per jobber, the next step, and
whether the raw material sent matches what each order needs. The Jobber Tracker page (`/app/jobber-tracker`) shows the
same thing live. Code: `jobber_report.py`, page `erp_dacsinc_custom/page/jobber_tracker/`.

## Sending

- **Admin Settings › General › Daily Jobber Report Email:** tick *Send Daily Jobber Report Email* and fill *Send To*
  (commas or one per line; invalid IDs are skipped). *Send Now* opens a preview (To, Subject, the email) and sends from
  the preview only (save first). Admin / System Manager only (`_check_admin`).
- **Schedule:** `hooks.py` cron `0 18 * * *` (6 PM, with the embroidery email) → `send_daily`, which does nothing when
  the tick is off. Errors go to Error Log ("Jobber Report").
- Excel attachment "Jobber Report dd-mm-yyyy.xlsx": Jobber summary, Pending (all details, one row per item line),
  Raw material check (one row per raw material of every open order), Today, No Subcontracting Order.

## Only the SCO PO number

Users know an order by its **SCO PO** (the subcontracted Purchase Order, `SCO/26-27/…`). The Subcontracting Order
(`JO/…`), Subcontracting Receipt (`JR/…`) and Stock Entry (`STE/…`) behind it are never shown, in the email, the page
payload (`get_tracker`) or the Excel; every link opens the Purchase Order. Under the SCO PO number the Sales Order and
customer are shown (plain text, not a link) when the PO's lines are linked to a Sales Order (`_so_links`); POs raised
without a Sales Order show only the number and date.

## What is counted

- **Open SCO PO** = a submitted Subcontracting Order not Completed / Closed / Cancelled, whose PO is not Closed /
  Completed / Cancelled, with something still pending. Pending = Subcontracting Order Item `qty − received_qty`.
- **Next step** (exactly one per SCO PO): *Receive stitched pieces* (nothing received back yet) or *Receive the rest*
  (some pieces back). Sending raw material is not a "next step"; it is shown by the raw-material flag below.
- **Over 15 days** (`LATE_DAYS`): raised more than 15 days before today (SCO PO date) and not fully received back.
- **Raw material flag** (exactly one per SCO PO), from Subcontracting Order Supplied Items grouped by raw material:
  needed = `required_qty`, sent = `supplied_qty − returned_qty`. Any difference over `RM_TOL` (0.01) counts:
  ▼ *sent less*, ▲ *sent extra*, ▼▲ *less on some, extra on others*, ○ *no raw material sent* (nothing sent at all),
  ✓ *as needed*. The email row lists the items sent less / extra with "sent X of Y (Z less/extra)"; the Excel and the
  page's row details list every raw material.
- **Today** is grouped **per SCO PO**, so each card equals its list: received back (Subcontracting Receipts posted
  today), new SCO POs (Subcontracting Orders created today), raw material sent (Send to Subcontractor stock entries
  posted today).
- **No Subcontracting Order yet:** submitted subcontracted POs with no submitted Subcontracting Order (stitching
  cannot start).

## Email layout

Header (date, open count, pending pcs) and an **Open Jobber Tracker →** button; cards: SCO POs open + the two next
steps; the five raw-material flag cards; then 1 Today, 2 Jobber-wise summary (with ▼ / ▲ / ▼▲ counts and Over 15
days), 3 each jobber's pending SCO POs (every one, oldest first, red = over 15 days), and the No Subcontracting Order
list.

## Jobber Tracker page

- Roles: Admin and Production Manager (the Page's roles; `get_tracker` / `tracker_excel` check
  `Page.is_permitted()`).
- **Open SCO POs / Completed / All** (buttons) and one **SCO PO date** range field: Open is the email's `build()` (same
  numbers); Completed adds the finished SCO POs (`_sco_rows(completed=True)`: Subcontracting Order Completed / Closed
  or the PO Completed / Closed; next step shows ✓ Completed) so the raw-material flags can be tracked over all orders.
  **Raw material by jobber** (toggle under the raw-material cards) counts each jobber's SCO POs per flag; a number opens
  that jobber's SCO POs with that flag.
- Each row shows the SCO PO, its date, the jobber, and the Sales Order and customer when linked.
- `get_tracker` uses the same `build()` as the email, so every card in the Open view equals the email. Cards (next step, raw-material
  flags, today, no Subcontracting Order) filter the list and each card's number equals the rows it shows. Filters:
  search (SCO PO, Sales Order, customer, item), jobber, next step, raw material.
- Rows are grouped by jobber (most pending first); clicking a row shows its items to come back and every raw material
  (needed, sent net, difference). *Open* and the number open the Purchase Order. *Download Excel* returns the
  email's attachment (open SCO POs only, whatever the page shows). List headers stay fixed while a list scrolls.
- The page script shares the global scope with the Embroidery Tracker, so its names are prefixed `JT_` / `jt-`.
