"""Order Fulfilment & On-Time Delivery — consolidated Script Report.

Replaces the per-role Excel "On Time Delivery %" sheets. Everything is derived from live
Sales Orders and their submitted Delivery Notes.

On-time rule: on-time is judged once an order is FULLY delivered — On time when the last
dispatch is on/before the committed delivery date, else Delayed. An order past its
committed date and not yet fully delivered is Overdue.

Bulk-production Sales Orders (custom_is_bulk_order) hidden by default.
Custom-field safety: has_column() checks before SQL references.
"""

import json
import frappe
from frappe.utils import getdate, nowdate, flt, date_diff, cint


@frappe.whitelist()
@frappe.validate_and_sanitize_search_inputs
def merchandiser_query(doctype, txt, searchfield, start, page_len, filters):
    """Link-field query: only users set as custom_merchandiser_user on a Customer."""
    if not frappe.db.has_column("Customer", "custom_merchandiser_user"):
        return []
    like = "%" + (txt or "") + "%"
    return frappe.db.sql(
        """
        SELECT u.name, u.full_name
        FROM `tabUser` u
        WHERE u.name IN (
            SELECT DISTINCT c.custom_merchandiser_user
            FROM `tabCustomer` c
            WHERE IFNULL(c.custom_merchandiser_user, '') != ''
        )
        AND (u.name LIKE %(txt)s OR IFNULL(u.full_name, '') LIKE %(txt)s)
        ORDER BY u.full_name
        LIMIT %(start)s, %(page_len)s
        """,
        {"txt": like, "start": int(start or 0), "page_len": int(page_len or 20)},
    )


def _parse_multiselect(val):
    """Normalise a MultiSelectList value to a plain Python list."""
    if not val:
        return []
    if isinstance(val, list):
        return [v for v in val if v]
    try:
        parsed = json.loads(val)
        if isinstance(parsed, list):
            return [v for v in parsed if v]
    except Exception:
        pass
    return [v.strip() for v in str(val).split(",") if v.strip()]


def execute(filters=None):
    filters = frappe._dict(filters or {})

    # Unpack DateRange → from_date / to_date (blank = all time)
    dr = filters.get("date_range") or []
    if isinstance(dr, str):
        try:
            dr = json.loads(dr)
        except Exception:
            dr = []
    if dr and len(dr) >= 2:
        filters["from_date"] = dr[0] or None
        filters["to_date"]   = dr[1] or None
    else:
        filters.setdefault("from_date", None)
        filters.setdefault("to_date", None)

    # Unpack Committed Delivery Date Range
    cdr = filters.get("committed_date_range") or []
    if isinstance(cdr, str):
        try:
            cdr = json.loads(cdr)
        except Exception:
            cdr = []
    if cdr and len(cdr) >= 2:
        filters["from_committed"] = cdr[0] or None
        filters["to_committed"]   = cdr[1] or None
    else:
        filters.setdefault("from_committed", None)
        filters.setdefault("to_committed",   None)

    columns  = get_columns()
    all_rows = get_data(filters)
    summary_html = get_summary_cards(all_rows) + get_merchandiser_breakdown(all_rows)

    # Post-query MultiSelectList filters for computed fields
    rows = all_rows
    for fkey, field in [
        ("on_time_filter",  "on_time"),
        ("stage_filter",    "stage"),
        ("billing_status",  "billing_status"),
        ("dispatch_status", "dispatch_status"),
    ]:
        vals = _parse_multiselect(filters.get(fkey))
        if vals:
            rows = [r for r in rows if (getattr(r, field, "") or "") in vals]

    return columns, rows, summary_html


def get_columns():
    return [
        {"label": "Order No",           "fieldname": "sales_order",      "fieldtype": "Link",     "options": "Sales Order", "width": 148},
        {"label": "Order Date",         "fieldname": "transaction_date", "fieldtype": "Date",     "width": 90},
        {"label": "Customer",           "fieldname": "customer_name",    "fieldtype": "Data",     "width": 175},
        {"label": "Merchandiser",       "fieldname": "merchandiser",     "fieldtype": "Data",     "width": 128},
        {"label": "Category",           "fieldname": "order_category",   "fieldtype": "Data",     "width": 85},
        {"label": "Committed Delivery", "fieldname": "committed_date",   "fieldtype": "Date",     "width": 112},
        {"label": "Last Dispatch",      "fieldname": "actual_dispatch",  "fieldtype": "Date",     "width": 100},
        {"label": "Days Late / Early",  "fieldname": "delay_days",       "fieldtype": "Data",     "width": 100,
         "disable_total": 1},
        {"label": "On-Time",            "fieldname": "on_time",          "fieldtype": "Data",     "width": 95},
        {"label": "Fulfilment Stage",   "fieldname": "stage",            "fieldtype": "Data",     "width": 150},
        {"label": "Dispatch Status",    "fieldname": "dispatch_status",  "fieldtype": "Data",     "width": 125},
        {"label": "Billing Status",     "fieldname": "billing_status",   "fieldtype": "Data",     "width": 115},
        {"label": "% Delivered",        "fieldname": "per_delivered",    "fieldtype": "Percent",  "width": 78, "disable_total": 1},
        {"label": "% Billed",           "fieldname": "per_billed",       "fieldtype": "Percent",  "width": 70, "disable_total": 1},
        {"label": "Pending Qty",        "fieldname": "pending_qty",      "fieldtype": "Float",    "width": 82},
        {"label": "Qty Planned",        "fieldname": "qty_planned",      "fieldtype": "Float",    "width": 82},
        {"label": "Qty Delivered",      "fieldname": "qty_delivered",    "fieldtype": "Float",    "width": 88},
        {"label": "Order Value",        "fieldname": "grand_total",      "fieldtype": "Currency", "width": 115},
        {"label": "Sales Person",       "fieldname": "sales_persons",    "fieldtype": "Data",     "width": 165},
        # Hidden pass-throughs for JS formatter
        {"label": "Customer ID",        "fieldname": "customer",         "fieldtype": "Data",     "hidden": 1},
        {"label": "Is Bulk Order",      "fieldname": "is_bulk_order",    "fieldtype": "Int",      "hidden": 1, "disable_total": 1},
    ]


def get_data(filters):
    _has_bulk  = frappe.db.has_column("Sales Order", "custom_is_bulk_order")
    _has_cat   = frappe.db.has_column("Sales Order", "custom_order_category")
    _has_merch = frappe.db.has_column("Customer",    "custom_merchandiser_user")

    cat_col    = "so.custom_order_category AS order_category"        if _has_cat   else "NULL AS order_category"
    bulk_col   = "IFNULL(so.custom_is_bulk_order, 0) AS is_bulk_order" if _has_bulk else "0 AS is_bulk_order"
    merch_col  = "cust.custom_merchandiser_user AS merchandiser_user" if _has_merch else "NULL AS merchandiser_user"
    merch_join = "LEFT JOIN `tabCustomer` cust ON cust.name = so.customer" if _has_merch else ""
    merch_grp  = ", cust.custom_merchandiser_user" if _has_merch else ""

    conditions = ["so.docstatus = 1"]
    params = {}

    if filters.get("from_date"):
        conditions.append("so.transaction_date >= %(from_date)s")
        params["from_date"] = filters.from_date
    if filters.get("to_date"):
        conditions.append("so.transaction_date <= %(to_date)s")
        params["to_date"] = filters.to_date
    if filters.get("from_committed"):
        conditions.append("so.delivery_date >= %(from_committed)s")
        params["from_committed"] = filters.from_committed
    if filters.get("to_committed"):
        conditions.append("so.delivery_date <= %(to_committed)s")
        params["to_committed"] = filters.to_committed

    # Order Category — MultiSelectList → IN clause
    oc_list = _parse_multiselect(filters.get("order_category"))
    if oc_list and _has_cat:
        conditions.append("so.custom_order_category IN %(oc_list)s")
        params["oc_list"] = tuple(oc_list)

    if filters.get("sales_order"):
        conditions.append("so.name = %(sales_order)s")
        params["sales_order"] = filters.sales_order

    if filters.get("customer"):
        conditions.append("so.customer = %(cust)s")
        params["cust"] = filters.customer

    if filters.get("merchandiser") and _has_merch:
        conditions.append("cust.custom_merchandiser_user = %(merch)s")
        params["merch"] = filters.merchandiser

    if filters.get("sales_person"):
        conditions.append(
            "EXISTS (SELECT 1 FROM `tabSales Team` st"
            " WHERE st.parent = so.name AND st.parenttype = 'Sales Order'"
            " AND st.sales_person = %(sales_person)s)"
        )
        params["sales_person"] = filters.sales_person

    if filters.get("item_code"):
        conditions.append(
            "so.name IN (SELECT soi.parent FROM `tabSales Order Item` soi"
            " WHERE soi.item_code = %(item_code)s)"
        )
        params["item_code"] = filters.item_code

    if not cint(filters.get("show_bulk_orders")) and _has_bulk:
        conditions.append("IFNULL(so.custom_is_bulk_order, 0) = 0")

    where = " AND ".join(conditions)

    rows = frappe.db.sql(
        f"""
        SELECT
            so.name AS sales_order, so.transaction_date,
            so.customer, so.customer_name,
            {cat_col},
            so.delivery_date AS committed_date,
            so.per_delivered, so.per_billed,
            so.total_qty AS qty_planned,
            so.grand_total, so.status,
            {merch_col},
            {bulk_col},
            MAX(CASE WHEN dn.docstatus = 1 THEN dn.posting_date END) AS actual_dispatch,
            (SELECT GROUP_CONCAT(st.sales_person ORDER BY st.idx SEPARATOR ', ')
             FROM `tabSales Team` st
             WHERE st.parent = so.name AND st.parenttype = 'Sales Order') AS sales_persons
        FROM `tabSales Order` so
        {merch_join}
        LEFT JOIN `tabDelivery Note Item` dni ON dni.against_sales_order = so.name
        LEFT JOIN `tabDelivery Note` dn ON dn.name = dni.parent
        WHERE {where}
        GROUP BY so.name{merch_grp}
        ORDER BY so.transaction_date DESC, so.name DESC
        """,
        params,
        as_dict=True,
    )

    ids = {r.merchandiser_user for r in rows if r.merchandiser_user}
    names = {}
    if ids:
        for u, fn in frappe.db.sql(
            "SELECT name, full_name FROM `tabUser` WHERE name IN %(ids)s",
            {"ids": tuple(ids)},
        ):
            names[u] = fn or u

    today = getdate(nowdate())
    for r in rows:
        r.merchandiser  = names.get(r.merchandiser_user, r.merchandiser_user) or "— Unassigned —"
        pd = flt(r.per_delivered)
        pb = flt(r.per_billed)
        r.qty_delivered = round(flt(r.qty_planned) * pd / 100.0, 2)
        r.pending_qty   = round(flt(r.qty_planned) - r.qty_delivered, 2)
        committed = getdate(r.committed_date) if r.committed_date else None
        dispatch  = getdate(r.actual_dispatch) if r.actual_dispatch else None

        # Fulfilment stage
        if r.status == "Closed":
            # Show "Closed" prefix so user knows the SO was manually closed
            if pd >= 100:
                r.stage = "Closed (Delivered)"
            elif pd > 0:
                r.stage = "Closed (Partial Dispatch)"
            else:
                r.stage = "Closed (No Dispatch)"
        elif r.status == "On Hold":
            r.stage = "On Hold"
        elif r.status == "Completed" or (pd >= 100 and pb >= 100):
            r.stage = "Delivered & Billed"
        elif pd >= 100:
            r.stage = "Delivered (to bill)"
        elif pd > 0:
            r.stage = "Partially Dispatched"
        else:
            r.stage = "In Production / Pending"

        # Dispatch status
        if pd >= 100 or r.status == "Completed":
            r.dispatch_status = "Fully Dispatched"
        elif pd > 0:
            r.dispatch_status = "Partially Dispatched"
        else:
            r.dispatch_status = "Not Dispatched"

        # Billing status — Closed does not force "Fully Billed"; use actual per_billed
        if pb >= 100 or r.status == "Completed":
            r.billing_status = "Fully Billed"
        elif pb > 0:
            r.billing_status = "Partially Billed"
        else:
            r.billing_status = "Not Billed"

        # On-time classification
        is_delivered = pd >= 100 or r.status == "Completed"
        if r.status == "Closed" and not is_delivered:
            r.delay_days = None
            r.on_time = "Closed"
        elif r.status == "On Hold" and not is_delivered:
            r.delay_days = None
            r.on_time = "On Hold"
        elif is_delivered:
            if committed and dispatch:
                diff = date_diff(dispatch, committed)
                r.delay_days = diff
                r.on_time = "On time" if diff <= 0 else "Delayed"
            else:
                r.delay_days = 0
                r.on_time = "On time"
        elif committed and committed < today:
            r.delay_days = date_diff(today, committed)
            r.on_time = "Overdue"
        else:
            r.delay_days = None
            r.on_time = "In progress"

    return rows


def _otd_pct(rows):
    # Denominator = all orders that have reached/passed their committed date:
    # fully shipped on-time, shipped late, OR not shipped at all but overdue.
    # Excluding overdue orders from the denominator would make 100% possible even
    # when orders are sitting unshipped past their due date.
    due     = [r for r in rows if r.on_time in ("On time", "Delayed", "Overdue")]
    on_time = [r for r in due   if r.on_time == "On time"]
    return (len(on_time) / len(due) * 100) if due else 0.0


def _otd_color(pct):
    return "#16a34a" if pct >= 95 else ("#f59e0b" if pct >= 85 else "#dc2626")


def get_summary_cards(data):
    total     = len(data)
    # "due" = every order that has reached/passed its committed date (on-time, delayed, or overdue)
    due       = [r for r in data if r.on_time in ("On time", "Delayed", "Overdue")]
    on_time   = [r for r in due  if r.on_time == "On time"]
    # All 5 stage buckets are mutually exclusive — every order lands in exactly one.
    #
    #   on_time == "On time"   → fully dispatched on or before committed date
    #   on_time == "Delayed"   → fully dispatched AFTER committed date
    #   on_time == "Overdue"   → past committed date, NOT yet fully dispatched
    #   stage "Partially …"    → some dispatch, committed date still in future
    #   stage "In Production…" → no dispatch yet, committed date still in future
    #
    # Tiles 3-7 add up to Total (Closed orders appear only in Total).
    overdue      = [r for r in data if r.on_time == "Overdue"]
    on_time_delv = [r for r in data if r.on_time == "On time"]    # fully delivered on time
    delayed      = [r for r in data if r.on_time == "Delayed"]    # fully delivered but late
    partial      = [r for r in data if r.stage == "Partially Dispatched" and r.on_time != "Overdue"]
    in_prod      = [r for r in data if str(r.stage).startswith("In Production") and r.on_time != "Overdue"]

    otd = _otd_pct(data)
    if not due:
        otd_display        = "—"
        otd_color          = "#9ca3af"
        overdue_pct_display = "—"
        overdue_pct_color  = "#9ca3af"
    else:
        otd_display        = f"{otd:.1f}%"
        otd_color          = _otd_color(otd)
        overdue_pct        = len(overdue) / len(due) * 100
        overdue_pct_display = f"{overdue_pct:.1f}%"
        overdue_pct_color  = "#dc2626" if overdue_pct > 10 else ("#f59e0b" if overdue_pct > 0 else "#16a34a")

    cards = [
        ("Total Orders",             total,               "#1F4E78"),
        (f"On-Time Delivery %<br><small style='font-weight:400;font-size:10px;'>"
         f"On-time {len(on_time_delv)} &middot; Delayed {len(delayed)} &middot; "
         f"Overdue {len(overdue)} &middot; target &ge;&nbsp;95%</small>",
                                     otd_display,         otd_color),
        (f"Overdue %<br><small style='font-weight:400;font-size:10px;'>"
         f"Overdue {len(overdue)} &middot; Due {len(due)}</small>",
                                     overdue_pct_display, overdue_pct_color),
        ("Delivered (on time)",      len(on_time_delv),   "#16a34a"),
        ("Delayed (shipped late)",   len(delayed),        "#f59e0b"),
        ("Partially Dispatched",     len(partial),        "#0891b2"),
        ("In Production / Pending",  len(in_prod),        "#6366f1"),
        ("Overdue",                  len(overdue),        "#dc2626"),
    ]

    tile_style = (
        "flex:1;min-width:130px;padding:14px;border-radius:8px;background:#fff;"
        "border:1px solid #e5e7eb;box-shadow:0 1px 3px rgba(0,0,0,.08);"
    )

    html = ['<div style="display:flex;gap:10px;flex-wrap:wrap;margin:8px 0 10px;">']
    for label, val, color in cards:
        html.append(
            f'<div style="{tile_style}border-top:4px solid {color};">'
            f'<div style="font-size:22px;font-weight:700;color:{color};line-height:1;">{val}</div>'
            f'<div style="font-size:12px;color:#555;margin-top:6px;">{label}</div>'
            f'</div>'
        )
    html.append("</div>")
    return "".join(html)


def get_merchandiser_breakdown(data):
    groups = {}
    for r in data:
        groups.setdefault(r.merchandiser or "— Unassigned —", []).append(r)
    if not groups:
        return ""

    cols = [("Merchandiser", "left"), ("Orders", "center"), ("On-Time %", "center"),
            ("Overdue %", "center"), ("On Time", "center"), ("Delayed", "center"),
            ("Partial", "center"), ("In Production", "center"), ("Overdue", "center")]
    th = "".join(
        f"<th style='padding:10px 14px;text-align:{a};font-weight:600;font-size:11px;"
        f"letter-spacing:.4px;text-transform:uppercase;'>{h}</th>" for h, a in cols)
    head = f"<thead><tr style='background:#1F4E78;color:#fff;'>{th}</tr></thead>"

    body = []
    for i, merch in enumerate(sorted(groups, key=lambda m: -len(groups[m]))):
        g        = groups[merch]
        pct      = _otd_pct(g)
        due_cnt  = sum(1 for r in g if r.on_time in ("On time", "Delayed", "Overdue"))
        if due_cnt == 0:
            pct_str = "—"
            pc      = "#9ca3af"
        else:
            pct_str = f"{pct:.1f}%"
            pc      = _otd_color(pct)
        overdue   = sum(1 for r in g if r.on_time == "Overdue")
        on_time_d = sum(1 for r in g if r.on_time == "On time")
        delayed   = sum(1 for r in g if r.on_time == "Delayed")
        partial   = sum(1 for r in g if r.stage == "Partially Dispatched" and r.on_time != "Overdue")
        in_prod   = sum(1 for r in g if str(r.stage).startswith("In Production") and r.on_time != "Overdue")
        if due_cnt == 0:
            ovd_pct_str = "—"
            opc         = "#9ca3af"
        else:
            ovd_pct     = overdue / due_cnt * 100
            ovd_pct_str = f"{ovd_pct:.1f}%"
            opc         = "#dc2626" if ovd_pct > 10 else ("#f59e0b" if ovd_pct > 0 else "#16a34a")
        bg  = "#ffffff" if i % 2 == 0 else "#f8fafc"
        td  = "padding:9px 14px;text-align:center;border-bottom:1px solid #eef2f7;"
        odc = f"color:{'#dc2626' if overdue else '#9ca3af'};font-weight:{'700' if overdue else '400'};"
        dlc = f"color:{'#f59e0b' if delayed else '#9ca3af'};font-weight:{'600' if delayed else '400'};"
        body.append(
            f"<tr style='background:{bg};'>"
            f"<td style='padding:9px 14px;border-bottom:1px solid #eef2f7;font-weight:500;'>"
            f"{frappe.utils.escape_html(str(merch))}</td>"
            f"<td style='{td}'>{len(g)}</td>"
            f"<td style='{td}color:{pc};font-weight:700;'>{pct_str}</td>"
            f"<td style='{td}color:{opc};font-weight:700;'>{ovd_pct_str}</td>"
            f"<td style='{td}color:#16a34a;font-weight:500;'>{on_time_d}</td>"
            f"<td style='{td}{dlc}'>{delayed}</td>"
            f"<td style='{td}'>{partial}</td>"
            f"<td style='{td}'>{in_prod}</td>"
            f"<td style='{td}{odc}'>{overdue}</td></tr>"
        )

    table = (f"<table style='border-collapse:collapse;width:100%;font-size:13px;background:#fff;'>"
             f"{head}<tbody>{''.join(body)}</tbody></table>")
    return (
        "<details style='margin:4px 0 16px;border:1px solid #e5e7eb;border-radius:8px;overflow:hidden;'>"
        "<summary style='cursor:pointer;font-weight:600;font-size:14px;color:#1F4E78;"
        "padding:11px 14px;background:#f8fafc;'>"
        f"Merchandiser Performance "
        f"<span style='color:#94a3b8;font-weight:400;'>({len(groups)} merchandisers)</span>"
        "</summary>"
        f"<div style='max-height:380px;overflow-y:auto;overflow-x:auto;'>{table}</div>"
        "</details>"
    )
