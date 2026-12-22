# Daily Embroidery Pending Email and Embroidery Tracker

One email a day (6 PM) to the Admin about Embroidery Work Orders, and the **Embroidery Tracker** page
(`/app/embroidery-tracker`) showing the same thing live. Both read `embroidery_report.build()`, so their counts are
always equal. Code: `embroidery_report.py`, `page/embroidery_tracker/`.

## Sending

- **Admin Settings › General › Daily Embroidery Pending Email:** tick *Send Daily Embroidery Pending Email* and fill
  *Send To* (email IDs, commas or one per line; invalid IDs are skipped). *Send Now* (save first) opens a **preview**
  — To, Subject, the email itself in an iframe — and sends only from the preview's *Send* button.
- **Schedule:** `hooks.py` cron `0 18 * * *` (6 PM, its own slot) → `send_daily`, which does nothing when the tick is
  off. Errors go to Error Log ("Embroidery Pending Report"); the email is sent even when nothing is pending.
- **Embroidery Work Order list › Send Pending Email:** test button for Admin / Super Admin / System Manager (checked
  again on the server). Its box is filled from Send To (or the user's own email) and can be changed.
- The email shows pending as of sending and **today's** activity (`_mail_data`). `build(report_date, activity_date)`
  keeps the two apart, so another day's activity can be shown against today's pending.

## What is counted

1 job = 1 submitted Embroidery Work Order (WO). A WO's own `status` stays Open for its whole life, so pending follows
`order_flow_api._EWO_OPEN_SQL`: a **Panel** job is pending until its stage is "Returned to Jobber (Closed)"; any other
job while a line has ordered > received. The email, the tracker and the Order Flow dashboard list the same jobs.

| Type | Work order | Came from | Ref No. shown |
|---|---|---|---|
| Panel (SCO) | Panel Job Work | SCO PO | SCO PO (`purchase_order`) |
| Full Piece (SCO) | Full Piece with an SCO, or a subcontracted PO | SCO PO | SCO PO |
| Full Piece (Purchase Order) | Full Piece with a normal PO, no SCO | Purchase Order | PO |
| Full Piece (Sales Order) | Full Piece with neither (Send to Embroidery from the SO) | Sales Order | SO (`saels_order_id`) |
| Direct Embroidery | Work type Stock Transfer | Direct | the Embroidery Work Order |

- **Embroidery jobber** = Panel Jobber (Panel) or Full Piece Jobber; "Not assigned yet" when empty. **Stitching
  jobber** = the SCO's supplier (else the SCO PO's), SCO types only.
- **Customer** = the Sales Order's customer; when there is none, the Notes the user typed. **Sent by** = owner's name.

## Where the goods are (whose move)

Every open job is on exactly one side, so *Jobs open = We must send + Waiting for embroidery jobber*:

| Stage (`STAGE_STORY`) | Where the goods are | Next | Side |
|---|---|---|---|
| not_started | Panels still with the stitching jobber | Bring panels in | us |
| to_send | Panels with us, in from the stitcher | Send to embroidery jobber | us |
| at_jobber | At embroidery jobber, nothing back yet | Receive back | jobber |
| part | At embroidery jobber, part received back | Receive the rest | jobber |
| to_return | Panels with us, back from embroidery | Send back to the stitching jobber | us |

**Since** = days from the WO date (when it was sent); **Late** = more than 7 days (`OLD_DAYS`) and not finished.

## The email

Header ("Embroidery — day, date — N jobs open", what 1 job means) → **Open Embroidery Tracker** button → main cards
(Jobs open / We must send / Waiting for embroidery jobber) → **1 Today** (cards: Sent / All received / Part received /
Other updates, then each event with a label) → **2 We must send** (grouped by stage, with "Send to") → **3 Waiting for
embroidery jobber** (one block per jobber, most pieces first; Sent / Back / Still there / Since). Each heading's count
equals the lines under it. Excel attachment: Summary (cards + type + came-from × stage breakup), Pending (all
details, item-wise), Sent today, Received - updated today, Pending by jobber.

**Links:** SCO PO / PO / SO numbers open their document. A **Direct** job's number opens the Order Flow dashboard's
Embroidery Transfers tab searched for it (`/app/order-flow?tab=uniform&search=EM/…`) — direct embroidery is worked
from the dashboard, not the WO form.

## What happened today

- **Sent:** WOs created today. In a list where one Ref No. repeats, the Embroidery No. is shown under it.
- **Direct:** each Receipts row dated today → *All received* / *Part received*.
- **Panel / Full Piece:** each dated Notes line of today ("• dd-mm-yyyy hh:mm AM: …") in plain words — "Partial
  Receipt logged" → *Part received*, "Full Receipt Complete" → *All received*, a stage change → *Updated*.
- Full Piece receiving writes **no** dated line, so a non-direct WO changed today with something back is listed with
  its running total ("Now 5 of 10 pcs back · 5 still with embroidery jobber"). The email cannot say how many came
  back on a given day for these.

## Embroidery Tracker page

`/app/embroidery-tracker`, roles **Admin** and **Production Manager** (Page roles; `get_tracker` / `tracker_excel`
check `Page.is_permitted`).

- **Open Jobs / Completed / All** and one **Embroidery date** range field (WO date) → `get_tracker(scope, from_date,
  to_date)` → `build(scope=…)`. Open without dates = the email's numbers; the email always uses `scope="open"`.
  Completed = WOs no longer pending (Panel "Returned to Jobber (Closed)", others fully received); never Late. TODAY
  cards ignore the range. List headers stay fixed while a list scrolls.
- Cards — NOW: Jobs open, We must send, Waiting for embroidery jobber, Late; TODAY: Sent, All received, Part
  received, Other updates. **Clicking a card shows exactly that many jobs** below ("Showing: … — N jobs", Clear).
- Filters: search (Ref No., Embroidery No., customer, item, notes, jobbers), embroidery jobber, came from, stage —
  "n of N jobs (filters on)".
- Same sections as the email. A row opens its details (WO / SCO PO / SCO / SO links, both jobbers, warehouse, Stock
  Entry, sent by, notes, item lines: sent / comes back as / back / still at jobber).
- **Action** button (Receive / Receive the rest / Return to stitcher / Send to embroidery / Open panel steps) opens
  the Order Flow dashboard on that job, where the step is done: Direct → `tab=uniform`, Full Piece →
  `tab=jobwork&sub=fp`, Panel → `tab=jobwork&sub=pn`, each with `search=<WO>`.
- Download Excel = the email's attachment (open jobs only, whatever the page shows).

## Order Flow links (`apply_link_args`)

`/app/order-flow?tab=<tab>&search=<text>[&sub=<sub-tab>]` opens that tab with the search box filled, All orders,
date window Everything and (Embroidery Transfers) status All, so the job shows however old or finished it is.
`sub` sets the tab's sub-tab before it loads (the sub-tab buttons are drawn with the data).
