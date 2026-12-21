# Daily Embroidery Pending Email

One email a day to the Admin about Embroidery Work Orders: what was sent today, what came back or moved today, and
every job still pending, with the next step for each. Code: `embroidery_report.py`.

## Sending

- **Admin Settings › General › Daily Embroidery Pending Email:** tick *Send Daily Embroidery Pending Email* and fill
  *Send To* (email IDs, commas or one per line; invalid IDs are skipped). *Send Now* sends today's email to the saved
  list (save first).
- **Schedule:** `hooks.py` cron `0 20 * * *` (8 PM, with the daily CRM report) → `send_daily`, which does nothing when
  the tick is off. Errors go to Error Log ("Embroidery Pending Report"); the email is sent even when nothing is pending.
- **Embroidery Work Order list › Send Pending Email:** test button for Admin / Super Admin / System Manager (checked
  again on the server). Its box is filled from Send To (or the user's own email) and can be changed.
- Excel attachment "Embroidery Pending dd-mm-yyyy.xlsx": Summary, Pending (item-wise), Created today, Moved today,
  Pending by jobber.

## What is counted

Submitted Embroidery Work Orders. An EWO's own `status` stays Open for its whole life, so pending follows
`order_flow_api._EWO_OPEN_SQL`: a **Panel** job is pending until its stage is "Returned to Jobber (Closed)"; any other
job while a line has ordered > received. Quantities are today's (a past date shows today's received qty).

| Type in the email | Work order | Ref No. shown |
|---|---|---|
| Panel (SCO) | Panel Job Work | SCO PO (`purchase_order`) |
| Full Piece (SCO) | Full Piece with an SCO, or a subcontracted PO | SCO PO |
| Full Piece (Purchase Order) | Full Piece with a normal PO, no SCO | PO |
| Full Piece (Sales Order) | Full Piece with neither (Send to Embroidery from the SO) | SO (`saels_order_id`) |
| Direct Embroidery | Work type Stock Transfer | the Embroidery Work Order |

- **Embroidery Jobber** = the EWO's Panel Jobber (Panel) or Full Piece Jobber (Full Piece / Direct); "Not assigned yet"
  when empty. **Stitching Jobber** = the SCO's supplier (else the SCO PO's), only for the two SCO types; "—" otherwise.
- **Customer** = the Sales Order's customer (the EWO's own, else the PO lines'); when there is none the Notes the user
  typed are shown (system "• dd-mm-yyyy …" lines left out). **Sent by** = the EWO owner's full name.

## Steps and Late

- **Panel**, as the PO's panel dialog: 1 Panels in from stitcher (Received from Jobber (Internal)) → 2 At embroidery
  jobber (Sent to Panel Jobber) → 3 Back from embroidery (Received from Panel Jobber) → 4 Returned to stitcher.
- **Full Piece / Direct:** 1 At embroidery jobber (or "x of y back") → 2 Back.
- Each row shows "Step n/N · where it is" and "→ next step". The next step is **red, "our move"**, when the goods are
  with us (Panel steps 0, 1, 3); amber when waiting on the jobber. The top box counts the "our move" jobs.
- **Since** = days from the EWO date (when it was sent). **Late** = more than 7 days (`OLD_DAYS`) and not finished;
  late rows are red.

## Today

- **Sent today:** EWOs created (submitted) today.
- **Came back / updated today:** Direct — each Receipts row dated today (qty, item → item, warehouse); Panel / Full
  Piece — each dated line in Notes ("• dd-mm-yyyy hh:mm AM: …") of today, in plain words ("Step 2 of 4: At embroidery
  jobber", "All pieces received back from embroidery jobber").
