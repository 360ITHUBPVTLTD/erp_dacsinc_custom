# Embroidery and Jobber emails: when they go, and the weekly ones

Four emails, sent by fixed `cron` entries in `hooks.py`. What the daily ones contain:
`docs/embroidery-pending-report.md`, `docs/jobber-report.md`.

| Email | When | Settings fields | Code |
|---|---|---|---|
| Daily Embroidery Pending | every day 8:00 PM | `ewo_report_*` | `embroidery_report.send_daily` |
| Daily Jobber Report | every day 8:00 PM | `jobber_report_*` | `jobber_report.send_daily` |
| Weekly Embroidery Report | Saturday 8:00 AM | `ewo_weekly_*` | `weekly_report.send_embroidery` |
| Weekly Jobber Report | Saturday 8:00 AM | `jobber_weekly_*` | `weekly_report.send_jobber` |

- **Admin Settings › General** has the on/off tick, Send To and Send Now of each. The time isn't a setting: change it in
  `hooks.py` (then migrate) and in the texts that name it (the emails' last line, the Admin Settings descriptions).
- The daily ones share the `0 20 * * *` entry with the CRM daily report: a second entry with the same time would replace it.
- Each run is in Scheduled Job Log. A failed email is in Error Log and isn't retried; use Send Now.

## Weekly emails

- They cover the **7 full days before the send day** (sent Saturday morning: Saturday to Friday). What is pending is as it is
  when the email goes. Empty *Send To* = the daily email's.
- **This week** = new SCO POs / jobs and their pieces, and pieces received back. **Total qty, Received, Pending** = everything
  open now, whenever it was raised, from the daily emails' own `build()`, so they equal the daily email and the tracker.
- Jobber: per stitching jobber and day by day; received = Subcontracting Receipts by posting date (returns not counted).
- Embroidery: per Work Order Type, per embroidery jobber, day by day.
- **Pieces received back in embroidery:** Direct embroidery has dated receipt rows. Panel and Full Piece only add to a
  running total, so the week's quantity is read from the work order's change history (`track_changes` on Embroidery Work
  Order; `custom_script.process_job_work_action` writes its Version itself because it uses `set_value`). A new receive
  path must save the document or write that Version too. Jobs received before the history was kept are shown as a count
  under the table and listed in the Excel without a quantity.
