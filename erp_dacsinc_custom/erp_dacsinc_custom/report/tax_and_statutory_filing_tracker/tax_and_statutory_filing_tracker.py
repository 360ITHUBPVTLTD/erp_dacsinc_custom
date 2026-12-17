"""Tax and Statutory Filing Tracker — Indian statutory due-date tracker.

No DB query — all compliance dates are computed from fixed rules in Python.
Covers GST, TDS, PF/ESI, Professional Tax (Karnataka), Advance Tax / Income Tax, MCA.

Each row shows: what to file/pay, days until due (negative = overdue),
the exact action to take, and which portal to use. KPI tiles filter by urgency.
"""

import frappe
from frappe import _
from frappe.utils import add_months, date_diff, getdate, nowdate


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def execute(filters=None):
    filters = frappe._dict(filters or {})
    all_rows = get_data(filters)

    bucket = filters.get("bucket") or ""
    display_rows = [r for r in all_rows if _in_bucket(r, bucket)] if bucket else all_rows

    message = _get_header_html() + get_tiles_html(all_rows)
    return columns(), display_rows, message


# ---------------------------------------------------------------------------
# Columns
# ---------------------------------------------------------------------------

def columns():
    return [
        {"fieldname": "due_date",        "label": _("Due Date"),           "fieldtype": "Date", "width": 108},
        {"fieldname": "days_left",       "label": _("Days Left"),          "fieldtype": "Int",  "width": 88},
        {"fieldname": "status",          "label": _("Status"),             "fieldtype": "Data", "width": 155},
        {"fieldname": "category",        "label": _("Category"),           "fieldtype": "Data", "width": 118},
        {"fieldname": "task_name",       "label": _("What to File / Pay"), "fieldtype": "Data", "width": 240},
        {"fieldname": "period",          "label": _("For Period"),         "fieldtype": "Data", "width": 115},
        {"fieldname": "action_required", "label": _("Action Required"),    "fieldtype": "Data", "width": 265},
        {"fieldname": "portal",          "label": _("Portal / Where"),     "fieldtype": "Data", "width": 165},
    ]


# ---------------------------------------------------------------------------
# Data generation (pure Python — no DB query)
# ---------------------------------------------------------------------------

def get_data(filters):
    from_date = getdate(filters.from_date)
    to_date   = getdate(filters.to_date)
    category  = (filters.get("category") or "").strip()
    today     = getdate(nowdate())

    rows = []
    _add_gst_dates(rows, from_date, to_date)
    _add_tds_dates(rows, from_date, to_date)
    _add_pf_esi_dates(rows, from_date, to_date)
    _add_pt_dates(rows, from_date, to_date)
    _add_income_tax_dates(rows, from_date, to_date)
    _add_mca_dates(rows, from_date, to_date)

    if category:
        rows = [r for r in rows if r.category == category]

    for r in rows:
        d    = getdate(r.due_date)
        diff = date_diff(d, today)   # positive = future days, negative = past
        r.days_left = diff

        if diff < 0:
            r.status = "Overdue"
        elif diff == 0:
            r.status = "Due Today"
        elif diff <= 3:
            r.status = "Urgent"
        elif diff <= 7:
            r.status = "This Week"
        elif diff <= 30:
            r.status = "This Month"
        else:
            r.status = "Upcoming"

    rows.sort(key=lambda r: r.due_date)
    return rows


# ---------------------------------------------------------------------------
# GST dates
# ---------------------------------------------------------------------------

def _add_gst_dates(rows, from_date, to_date):
    cur = getdate(f"{from_date.year}-{from_date.month:02d}-01")
    while cur <= to_date:
        period = cur.strftime("%b %Y")
        nm = add_months(cur, 1)

        gstr1_due = getdate(f"{nm.year}-{nm.month:02d}-11")
        if from_date <= gstr1_due <= to_date:
            rows.append(frappe._dict(
                due_date=gstr1_due, category="GST",
                task_name=f"GSTR-1 — {period}",
                period=period,
                action_required="Export B2B/B2CS/CDNR data from ERP → Log in to GST Portal → File GSTR-1 by 11th",
                portal="GST Portal",
            ))

        gstr3b_due = getdate(f"{nm.year}-{nm.month:02d}-20")
        if from_date <= gstr3b_due <= to_date:
            rows.append(frappe._dict(
                due_date=gstr3b_due, category="GST",
                task_name=f"GSTR-3B — {period}",
                period=period,
                action_required="Compute ITC and tax liability from ERP → Pay GST via challan → File GSTR-3B by 20th",
                portal="GST Portal",
            ))

        cur = add_months(cur, 1)

    annual = [
        (
            getdate("2026-12-31"),
            "GSTR-9 — FY 2025-26",
            "FY 2025-26",
            "Reconcile all GSTR-1/3B monthly returns for FY 2025-26 → File annual return GSTR-9 on GST Portal",
        ),
        (
            getdate("2026-12-31"),
            "GSTR-9C — FY 2025-26",
            "FY 2025-26",
            "Get CA-certified reconciliation statement → Upload and file GSTR-9C on GST Portal",
        ),
    ]
    for due, task, period, action in annual:
        if from_date <= due <= to_date:
            rows.append(frappe._dict(
                due_date=due, category="GST", task_name=task,
                period=period, action_required=action, portal="GST Portal",
            ))


# ---------------------------------------------------------------------------
# TDS dates
# ---------------------------------------------------------------------------

def _add_tds_dates(rows, from_date, to_date):
    cur = getdate(f"{from_date.year}-{from_date.month:02d}-01")
    while cur <= to_date:
        period = cur.strftime("%b %Y")
        nm = add_months(cur, 1)

        if cur.month == 3:
            due = getdate(f"{nm.year}-04-30")
        else:
            due = getdate(f"{nm.year}-{nm.month:02d}-07")

        if from_date <= due <= to_date:
            rows.append(frappe._dict(
                due_date=due, category="TDS",
                task_name=f"TDS Deposit — {period}",
                period=period,
                action_required="Total TDS deducted this month (salary + vendor payments) → Pay via Challan 281 on Income Tax e-Pay portal",
                portal="Income Tax e-Pay",
            ))

        cur = add_months(cur, 1)

    quarterly = [
        (getdate("2025-07-31"), "Q1 FY 2025-26 (Apr–Jun)"),
        (getdate("2025-10-31"), "Q2 FY 2025-26 (Jul–Sep)"),
        (getdate("2026-01-31"), "Q3 FY 2025-26 (Oct–Dec)"),
        (getdate("2026-05-31"), "Q4 FY 2025-26 (Jan–Mar)"),
        (getdate("2026-07-31"), "Q1 FY 2026-27 (Apr–Jun)"),
        (getdate("2026-10-31"), "Q2 FY 2026-27 (Jul–Sep)"),
        (getdate("2027-01-31"), "Q3 FY 2026-27 (Oct–Dec)"),
        (getdate("2027-05-31"), "Q4 FY 2026-27 (Jan–Mar)"),
    ]
    for due, period in quarterly:
        if from_date <= due <= to_date:
            rows.append(frappe._dict(
                due_date=due, category="TDS",
                task_name=f"TDS/TCS Return — {period}",
                period=period,
                action_required="Compile Form 24Q (salary) / 26Q (vendor) deductee data → Generate FVU file → File on TRACES portal",
                portal="TRACES Portal",
            ))


# ---------------------------------------------------------------------------
# PF / ESI dates
# ---------------------------------------------------------------------------

def _add_pf_esi_dates(rows, from_date, to_date):
    cur = getdate(f"{from_date.year}-{from_date.month:02d}-01")
    while cur <= to_date:
        period = cur.strftime("%b %Y")
        nm = add_months(cur, 1)
        due = getdate(f"{nm.year}-{nm.month:02d}-15")
        if from_date <= due <= to_date:
            rows.append(frappe._dict(
                due_date=due, category="PF / ESI",
                task_name=f"PF/EPF Deposit — {period}",
                period=period,
                action_required="Generate ECR file from payroll → Upload on EPFO Employer Portal → Pay monthly PF contribution by 15th",
                portal="EPFO Employer Portal",
            ))
            rows.append(frappe._dict(
                due_date=due, category="PF / ESI",
                task_name=f"ESI Deposit — {period}",
                period=period,
                action_required="Compute employee + employer ESI share from payroll → Pay via ESIC Employer Portal by 15th",
                portal="ESIC Portal",
            ))
        cur = add_months(cur, 1)


# ---------------------------------------------------------------------------
# Professional Tax (Karnataka)
# ---------------------------------------------------------------------------

def _add_pt_dates(rows, from_date, to_date):
    cur = getdate(f"{from_date.year}-{from_date.month:02d}-01")
    while cur <= to_date:
        period = cur.strftime("%b %Y")
        nm = add_months(cur, 1)
        due = getdate(f"{nm.year}-{nm.month:02d}-20")
        if from_date <= due <= to_date:
            rows.append(frappe._dict(
                due_date=due, category="Professional Tax",
                task_name=f"PT Payment — {period}",
                period=period,
                action_required="Compute PT per Karnataka slab (Rs 200/month for salary > Rs 15,000) → Pay via Karnataka e-District / Commercial Taxes Portal by 20th",
                portal="Karnataka e-Tax",
            ))
        cur = add_months(cur, 1)


# ---------------------------------------------------------------------------
# Income Tax dates
# ---------------------------------------------------------------------------

def _add_income_tax_dates(rows, from_date, to_date):
    fixed = [
        (
            getdate("2026-06-15"),
            "Advance Tax — 1st Instalment",
            "FY 2026-27",
            "Estimate P&L for FY 2026-27 → Pay 15% of estimated tax liability via Challan 280 on IT Portal",
            "Income Tax Portal",
        ),
        (
            getdate("2026-09-15"),
            "Advance Tax — 2nd Instalment",
            "FY 2026-27",
            "Revise liability estimate → Cumulative payment must reach 45% of total by this date (Challan 280)",
            "Income Tax Portal",
        ),
        (
            getdate("2026-12-15"),
            "Advance Tax — 3rd Instalment",
            "FY 2026-27",
            "Revise liability estimate → Cumulative payment must reach 75% of total by this date (Challan 280)",
            "Income Tax Portal",
        ),
        (
            getdate("2027-03-15"),
            "Advance Tax — 4th Instalment",
            "FY 2026-27",
            "Pay balance advance tax to reach 100% of estimated liability → Pay via Challan 280 by 15 March",
            "Income Tax Portal",
        ),
        (
            getdate("2026-07-31"),
            "Income Tax Return (Non-Audit)",
            "FY 2025-26",
            "Compile P&L and Balance Sheet for FY 2025-26 → File ITR (ITR-6 for companies) on Income Tax Portal",
            "Income Tax Portal",
        ),
        (
            getdate("2026-09-30"),
            "Tax Audit Report (Form 3CD)",
            "FY 2025-26",
            "Provide finalised books of accounts to CA → Obtain digitally signed Form 3CD → Upload on IT Portal",
            "Income Tax Portal",
        ),
        (
            getdate("2026-10-31"),
            "Income Tax Return (Audit Cases)",
            "FY 2025-26",
            "After CA tax audit is complete → File ITR with Form 3CD attached on Income Tax Portal",
            "Income Tax Portal",
        ),
    ]
    for due, task, period, action, portal in fixed:
        if from_date <= due <= to_date:
            rows.append(frappe._dict(
                due_date=due, category="Income Tax",
                task_name=task, period=period,
                action_required=action, portal=portal,
            ))


# ---------------------------------------------------------------------------
# MCA dates
# ---------------------------------------------------------------------------

def _add_mca_dates(rows, from_date, to_date):
    fixed = [
        (
            getdate("2026-09-30"),
            "AGM — Annual General Meeting",
            "FY 2025-26",
            "Conduct AGM within 6 months of FY end → Approve audited accounts → Prepare signed minutes (needed for MCA filing)",
            "Internal / MCA21",
        ),
        (
            getdate("2026-10-30"),
            "MGT-7 / AOC-4 — Annual Return & Accounts",
            "FY 2025-26",
            "File annual return (MGT-7) and financial statements (AOC-4) within 60 days of AGM on MCA21 Portal",
            "MCA21 Portal",
        ),
        (
            getdate("2027-04-30"),
            "DIR-3 KYC — Director KYC",
            "FY 2026-27",
            "All directors with DIN must submit updated identity and address proof → File DIR-3 KYC on MCA21 Portal",
            "MCA21 Portal",
        ),
    ]
    for due, task, period, action, portal in fixed:
        if from_date <= due <= to_date:
            rows.append(frappe._dict(
                due_date=due, category="MCA",
                task_name=task, period=period,
                action_required=action, portal=portal,
            ))


# ---------------------------------------------------------------------------
# Bucket filter helper
# ---------------------------------------------------------------------------

def _in_bucket(r, bucket):
    d = r.days_left
    return {
        "Overdue":        d < 0,
        "Due This Week":  0 <= d <= 7,
        "Due This Month": 0 <= d <= 30,
        "Upcoming":       d > 30,
    }.get(bucket, True)


# ---------------------------------------------------------------------------
# Header and KPI tiles
# ---------------------------------------------------------------------------

def _get_header_html():
    return (
        '<div style="background:#f0f9ff;border:1px solid #bae6fd;border-radius:8px;'
        'padding:10px 16px;margin:0 0 10px;display:flex;align-items:flex-start;gap:10px;">'
        '<div style="font-size:18px;line-height:1.3;">&#128203;</div>'
        '<div>'
        '<div style="font-weight:700;color:#0369a1;font-size:13px;margin-bottom:3px;">'
        'Tax &amp; Statutory Filing Tracker</div>'
        '<div style="color:#0c4a6e;font-size:12px;line-height:1.5;">'
        "Shows all statutory filings and payments due for Dac's Inc — GST returns, TDS deposits, "
        'PF/ESI contributions, Professional Tax, Income Tax, and MCA filings. '
        'Each row tells you <strong>what to file, by when, and exactly where to do it</strong>. '
        'Days Left shows how many days remain (negative = overdue). Click a tile to filter by urgency.'
        '</div>'
        '</div>'
        '</div>'
    )


def get_tiles_html(all_rows):
    overdue    = [r for r in all_rows if r.status == "Overdue"]
    this_week  = [r for r in all_rows if r.status in ("Due Today", "Urgent", "This Week")]
    this_month = [r for r in all_rows if r.status == "This Month"]
    upcoming   = [r for r in all_rows if r.status == "Upcoming"]

    cards = [
        ("File Now",        len(overdue),     "overdue — act immediately",  "#b91c1c", "#fef2f2", "Overdue"),
        ("Due This Week",   len(this_week),   "within 7 days",             "#b45309", "#fffbeb", "Due This Week"),
        ("This Month",      len(this_month),  "8 – 30 days away",          "#0e7490", "#ecfeff", "Due This Month"),
        ("Upcoming",        len(upcoming),    "beyond this month",         "#15803d", "#f0fdf4", "Upcoming"),
        ("Total in Period", len(all_rows),    "filings and payments",      "#374151", "#f9fafb", ""),
    ]

    tile_style = (
        "flex:1 1 118px;max-width:190px;padding:14px 13px 12px;border-radius:10px;"
        "cursor:pointer;position:relative;overflow:hidden;"
        "box-shadow:0 2px 6px rgba(0,0,0,.07),0 5px 16px rgba(0,0,0,.08);"
    )

    html = ['<div style="display:flex;gap:10px;flex-wrap:wrap;margin:10px 0 14px;padding:2px;">']
    for label, main_val, sub_val, color, bg, bucket in cards:
        bkt = frappe.utils.escape_html(str(bucket))
        lbl = frappe.utils.escape_html(str(label))
        html.append(
            f'<div class="scc-tile" data-bucket="{bkt}" title="Click to filter: {lbl}" '
            f'style="{tile_style}background:{bg};">'
            f'<div style="position:absolute;top:0;left:0;right:0;height:4px;'
            f'background:{color};border-radius:10px 10px 0 0;"></div>'
            f'<div style="font-size:22px;font-weight:800;color:{color};line-height:1.1;">{main_val}</div>'
            f'<div style="font-size:11px;font-weight:600;color:{color};opacity:.70;margin:3px 0 6px;">'
            f'{sub_val}</div>'
            f'<div style="font-size:10px;font-weight:700;color:#6b7280;letter-spacing:.4px;'
            f'text-transform:uppercase;">{label}</div>'
            f'</div>'
        )
    html.append("</div>")
    return "".join(html)
