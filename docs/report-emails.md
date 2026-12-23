# Embroidery and Jobber emails: when they go, and the weekly ones

Four emails, set up in **Admin Settings › General**. What the daily ones contain: `docs/embroidery-pending-report.md`,
`docs/jobber-report.md`. This page covers the schedule and the weekly emails.

| Email | Settings fields | Default time | Code |
|---|---|---|---|
| Daily Embroidery Pending | `ewo_report_*` | 6:00 PM | `embroidery_report.py` |
| Daily Jobber Report | `jobber_report_*` | 6:00 PM | `jobber_report.py` |
| Weekly Embroidery Report | `ewo_weekly_*` | Saturday 6:30 PM | `weekly_report.py` |
| Weekly Jobber Report | `jobber_weekly_*` | Saturday 6:30 PM | `weekly_report.py` |

## Schedule (`report_schedule.py`)

- `run_due` runs on Frappe's `all` event (every few minutes) and queues each ticked email whose time has come. The time
  is read each run, so a change in Admin Settings needs no migrate or restart. An empty time / day = the default.
- Each email goes **once per day it is due** (`report_sent_<key>` in the global defaults, marked before sending: a
  failed email goes to Error Log and isn't retried).
- **2 hours' catch-up** (`CATCH_UP`): a time that passed while the server was down is still sent within 2 hours. Later it
  waits for its next turn, so ticking a report at night, or moving its time earlier, doesn't send at once.
- `run_due` is the only hooks entry; don't add these emails to `cron` as well, or they go twice.

## Weekly emails

- They cover the **7 days ending on the send day** (Saturday: Sunday to Saturday). Empty *Send To* = the daily email's.
- **This week** = new SCO POs / jobs and their pieces, and pieces received back. **Total qty, Received, Pending** = everything
  open now, whenever it was raised, from the daily emails' own `build()`, so they equal the daily email and the tracker.
- Jobber: per stitching jobber and day by day; received = Subcontracting Receipts by posting date (returns not counted).
- Embroidery: per Work Order Type, per embroidery jobber, day by day.
- **Pieces received back in embroidery:** Direct embroidery has dated receipt rows. Panel and Full Piece only add to a
  running total, so the week's quantity is read from the work order's change history (`track_changes` on Embroidery Work
  Order; `custom_script.process_job_work_action` writes its Version itself because it uses `set_value`). A new receive
  path must save the document or write that Version too. Jobs received before the history was kept are shown as a count
  under the table and listed in the Excel without a quantity.
