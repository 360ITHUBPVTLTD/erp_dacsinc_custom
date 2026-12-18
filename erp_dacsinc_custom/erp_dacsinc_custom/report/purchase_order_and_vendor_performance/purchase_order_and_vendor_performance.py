"""Purchase & Vendor Performance Tracker — Script Report.

Shows both Subcontracting POs (is_subcontracted = 1, job-worker orders) and
Normal POs (is_subcontracted = 0, direct material purchases).  Use the
"PO Type" filter to restrict to one type.

On-time rule (applies to both types):
  Completed / Closed → "✓ Completed"
  To Bill (received) → "✓ Received"
  Past schedule_date → "⚠ Overdue"
  Due today          → "Due Today"
  Future due date    → "Due in Nd"
  No schedule date   → "—"

Receipt Status: Fully Received / Partially Received / Not Received
Billing Status: Fully Billed  / Partially Billed  / Not Billed
"""

import json
import frappe
from frappe.utils import getdate, nowdate, flt, date_diff


def _parse_multiselect(val):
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
        filters.setdefault("to_date",   None)

    # Unpack Due Date Range
    ddr = filters.get("due_date_range") or []
    if isinstance(ddr, str):
        try:
            ddr = json.loads(ddr)
        except Exception:
            ddr = []
    if ddr and len(ddr) >= 2:
        filters["from_due_date"] = ddr[0] or None
        filters["to_due_date"]   = ddr[1] or None
    else:
        filters.setdefault("from_due_date", None)
        filters.setdefault("to_due_date",   None)

    columns  = get_columns()
    all_rows = get_data(filters)
    summary_html = get_summary_cards(all_rows)

    # Post-query MultiSelectList filters for computed fields
    rows = all_rows
    for fkey, field in [
        ("receipt_status", "receipt_status"),
        ("billing_status", "billing_status"),
        ("timeline_filter", "on_time_key"),
    ]:
        vals = _parse_multiselect(filters.get(fkey))
        if vals:
            rows = [r for r in rows if (r.get(field) or "") in vals]

    return columns, rows, summary_html


def get_columns():
    return [
        {"label": "Purchase Order",   "fieldname": "po_name",          "fieldtype": "Link",
         "options": "Purchase Order", "width": 155},
        {"label": "Type",             "fieldname": "po_type_label",    "fieldtype": "Data",     "width": 115},
        {"label": "Order Date",       "fieldname": "transaction_date", "fieldtype": "Date",     "width": 92},
        {"label": "Delay (Days)",     "fieldname": "delay_days",       "fieldtype": "Int",      "width": 90, "disable_total": 1},
        {"label": "Timeline",         "fieldname": "on_time",          "fieldtype": "Data",     "width": 118},
        {"label": "Supplier",         "fieldname": "supplier_name",    "fieldtype": "Data",     "width": 185},
        {"label": "Ordered Qty",      "fieldname": "total_qty",        "fieldtype": "Int",      "width": 90},
        {"label": "Received Qty",     "fieldname": "received_qty",     "fieldtype": "Int",      "width": 95},
        {"label": "% Received",       "fieldname": "pct_received",     "fieldtype": "Data",     "width": 76},
        {"label": "Receipt Status",   "fieldname": "receipt_status",   "fieldtype": "Data",     "width": 128},
        {"label": "Pending Qty",      "fieldname": "pending_qty",      "fieldtype": "Int",      "width": 85},
        {"label": "% Billed",         "fieldname": "pct_billed",       "fieldtype": "Data",     "width": 70},
        {"label": "Billing Status",   "fieldname": "billing_status",   "fieldtype": "Data",     "width": 118},
        {"label": "PO Value",         "fieldname": "grand_total",      "fieldtype": "Currency", "width": 110},
        {"label": "Items",            "fieldname": "item_names",       "fieldtype": "Data",     "width": 165},
        {"label": "Sales Orders",     "fieldname": "sales_orders",     "fieldtype": "Data",     "width": 115},
        {"label": "SCO Status",       "fieldname": "sco_status",       "fieldtype": "Data",     "width": 108},
        {"label": "Status",           "fieldname": "status",           "fieldtype": "Data",     "width": 130},
        {"label": "Due Date",         "fieldname": "schedule_date",    "fieldtype": "Date",     "width": 92},
        {"label": "Last Receipt Date","fieldname": "actual_receipt",   "fieldtype": "Date",     "width": 110},
        # Hidden pass-throughs for JS formatter
        {"label": "Supplier ID",     "fieldname": "supplier",          "fieldtype": "Data",  "hidden": 1},
        {"label": "Is SCO",          "fieldname": "is_subcontracted",  "fieldtype": "Int",   "hidden": 1, "disable_total": 1},
        {"label": "FG Items Full",   "fieldname": "fg_items_full",     "fieldtype": "Data",  "hidden": 1},
        {"label": "FG Item Count",   "fieldname": "fg_item_count",     "fieldtype": "Int",   "hidden": 1, "disable_total": 1},
        {"label": "POI FG Items",    "fieldname": "poi_fg_items",      "fieldtype": "Data",  "hidden": 1},
        {"label": "On-Time Key",     "fieldname": "on_time_key",       "fieldtype": "Data",  "hidden": 1},
    ]


def get_data(filters):
    _has_sco_po = frappe.db.has_column("Subcontracting Order", "purchase_order")

    conditions = ["po.docstatus = 1"]
    params = {}

    # PO Type
    po_type = (filters.get("po_type") or "").strip()
    if po_type == "Subcontracting":
        conditions.append("po.is_subcontracted = 1")
    elif po_type == "Normal":
        conditions.append("po.is_subcontracted = 0")

    # SCO Status — only meaningful for subcontracting POs
    sco_status_f = (filters.get("sco_status") or "").strip()
    if sco_status_f and _has_sco_po:
        conditions.append("po.is_subcontracted = 1")
        if sco_status_f == "No SCO":
            conditions.append(
                "NOT EXISTS (SELECT 1 FROM `tabSubcontracting Order` sco"
                " WHERE sco.purchase_order = po.name AND sco.docstatus < 2)"
            )
        elif sco_status_f == "SCO Created":
            conditions.append(
                "EXISTS (SELECT 1 FROM `tabSubcontracting Order` sco"
                " WHERE sco.purchase_order = po.name AND sco.docstatus < 2)"
            )

    if filters.get("from_date"):
        conditions.append("po.transaction_date >= %(from_date)s")
        params["from_date"] = filters.from_date
    if filters.get("to_date"):
        conditions.append("po.transaction_date <= %(to_date)s")
        params["to_date"] = filters.to_date
    if filters.get("from_due_date"):
        conditions.append("po.schedule_date >= %(from_due_date)s")
        params["from_due_date"] = filters.from_due_date
    if filters.get("to_due_date"):
        conditions.append("po.schedule_date <= %(to_due_date)s")
        params["to_due_date"] = filters.to_due_date
    if filters.get("item_code"):
        conditions.append(
            "po.name IN (SELECT poi4.parent FROM `tabPurchase Order Item` poi4"
            " WHERE poi4.item_code = %(item_code)s)"
        )
        params["item_code"] = filters.item_code
    if filters.get("supplier"):
        conditions.append("po.supplier = %(supplier)s")
        params["supplier"] = filters.supplier
    if filters.get("sales_order"):
        conditions.append(
            "po.name IN (SELECT poi2.parent FROM `tabPurchase Order Item` poi2"
            " WHERE poi2.sales_order = %(sales_order)s)"
        )
        params["sales_order"] = filters.sales_order

    status_list = _parse_multiselect(filters.get("status"))
    if status_list:
        conditions.append("po.status IN %(status_list)s")
        params["status_list"] = tuple(status_list)

    if filters.get("so_linked") == "Against SO":
        conditions.append(
            "EXISTS (SELECT 1 FROM `tabPurchase Order Item` poi3"
            " WHERE poi3.parent = po.name"
            " AND poi3.sales_order IS NOT NULL AND poi3.sales_order != '')"
        )
    elif filters.get("so_linked") == "Not Against SO":
        conditions.append(
            "NOT EXISTS (SELECT 1 FROM `tabPurchase Order Item` poi3"
            " WHERE poi3.parent = po.name"
            " AND poi3.sales_order IS NOT NULL AND poi3.sales_order != '')"
        )

    where = " AND ".join(conditions)
    sco_sub = (
        "EXISTS (SELECT 1 FROM `tabSubcontracting Order` sco"
        " WHERE sco.purchase_order = po.name AND sco.docstatus < 2)"
        if _has_sco_po else "0"
    )

    rows = frappe.db.sql(
        f"""
        SELECT
            po.name            AS po_name,
            po.transaction_date,
            po.schedule_date,
            po.supplier,
            po.supplier_name,
            po.status,
            po.is_subcontracted,
            po.grand_total,
            ROUND(po.per_received, 2) AS per_received,
            ROUND(po.per_billed,   2) AS per_billed,
            SUM(poi.qty)       AS total_qty,
            (SELECT MAX(prec2.posting_date)
             FROM `tabPurchase Receipt Item` pri2
             INNER JOIN `tabPurchase Receipt` prec2 ON prec2.name = pri2.parent AND prec2.docstatus = 1
             WHERE pri2.purchase_order = po.name) AS actual_receipt,
            GROUP_CONCAT(
                DISTINCT IFNULL(poi.sales_order, '')
                ORDER BY poi.sales_order SEPARATOR ', '
            ) AS sales_orders_raw,
            GROUP_CONCAT(
                DISTINCT poi.item_name
                ORDER BY poi.item_name SEPARATOR ', '
            ) AS item_names,
            GROUP_CONCAT(
                DISTINCT NULLIF(TRIM(poi.fg_item), '')
                ORDER BY poi.fg_item SEPARATOR ', '
            ) AS poi_fg_items,
            CASE WHEN po.is_subcontracted = 1 AND {sco_sub} THEN 1 ELSE 0 END AS has_sco
        FROM `tabPurchase Order` po
        LEFT JOIN `tabPurchase Order Item` poi ON poi.parent = po.name
        WHERE {where}
        GROUP BY po.name
        ORDER BY po.transaction_date DESC, po.name DESC
        """,
        params,
        as_dict=True,
    )

    # Batch-fetch FG item names from linked Sales Orders (SCO rows only)
    all_so_names = set()
    for r in rows:
        for s in (r.sales_orders_raw or "").split(","):
            s = s.strip()
            if s:
                all_so_names.add(s)

    so_items_map = {}
    if all_so_names:
        so_list = list(all_so_names)
        ph = ", ".join(["%s"] * len(so_list))
        for soi in frappe.db.sql(
            f"SELECT DISTINCT parent, item_name FROM `tabSales Order Item`"
            f" WHERE parent IN ({ph}) ORDER BY parent, item_name",
            so_list, as_dict=True,
        ):
            so_items_map.setdefault(soi.parent, []).append(soi.item_name)

    today = getdate(nowdate())
    for r in rows:
        r.actual_receipt = getdate(r.actual_receipt) if r.actual_receipt else None
        is_sco = int(r.is_subcontracted or 0)
        r.po_type_label = "Subcontracting" if is_sco else "Normal PO"

        if is_sco:
            r.sco_status = "SCO Created" if int(r.has_sco or 0) else "No SCO"
        else:
            r.sco_status = "—"

        total   = flt(r.total_qty)
        pr      = flt(r.per_received)
        pb      = flt(r.per_billed)
        rcvd    = round(total * pr / 100, 2)
        pending = max(0.0, total - rcvd)
        r.received_qty = int(round(rcvd))
        r.pending_qty  = int(round(pending))
        # 2-decimal display — avoids rounding 99.60 → "100%" on a partially-received PO
        r.pct_received = f"{pr:.2f}%"
        r.pct_billed   = f"{pb:.2f}%"

        # Receipt Status — Closed does not force "Fully Received"; use actual per_received
        if pr >= 100 or r.status in ("To Bill", "Completed"):
            r.receipt_status = "Fully Received"
        elif pr > 0:
            r.receipt_status = "Partially Received"
        else:
            r.receipt_status = "Not Received"

        # Billing Status — Closed does not force "Fully Billed"; use actual per_billed
        if pb >= 100 or r.status == "Completed":
            r.billing_status = "Fully Billed"
        elif pb > 0:
            r.billing_status = "Partially Billed"
        else:
            r.billing_status = "Not Billed"

        # Sales Orders (SCO) or blank (Normal)
        raw      = r.sales_orders_raw or ""
        so_parts = [s.strip() for s in raw.split(",") if s.strip()]
        r.sales_orders = ", ".join(sorted(set(so_parts))) if so_parts else "—"

        # FG / item display
        if is_sco:
            seen_fg, fg_parts = set(), []
            for so in so_parts:
                for item in so_items_map.get(so, []):
                    if item not in seen_fg:
                        seen_fg.add(item)
                        fg_parts.append(item)
            fg_parts.sort()
            if not fg_parts:
                fg_parts = [s.strip() for s in (r.poi_fg_items or "").split(",") if s.strip()]
            if not fg_parts:
                fg_parts = [s.strip() for s in (r.item_names or "").split(",") if s.strip()]
        else:
            fg_parts = [s.strip() for s in (r.item_names or "").split(",") if s.strip()]

        r.fg_items_full = "|||".join(fg_parts)
        r.fg_item_count = len(fg_parts)
        r.item_names    = (f"{len(fg_parts)} items" if len(fg_parts) > 1
                           else fg_parts[0] if fg_parts else "—")

        # On-time / Timeline
        is_done     = r.status == "Completed"
        is_closed   = r.status == "Closed"
        is_received = r.status == "To Bill"
        sched       = getdate(r.schedule_date) if r.schedule_date else None

        if is_done or is_received:
            # Fully received — judge on-time vs late using actual receipt date
            if sched and r.actual_receipt:
                diff = date_diff(getdate(r.actual_receipt), sched)
                if diff <= 0:
                    r.delay_days  = 0
                    r.on_time     = "✓ On Time"
                    r.on_time_key = "On Time"
                else:
                    r.delay_days  = diff
                    r.on_time     = f"⚠ Late ({diff}d)"
                    r.on_time_key = "Late"
            else:
                r.delay_days  = 0
                r.on_time     = "✓ Received" if is_received else "✓ Completed"
                r.on_time_key = "Received"   if is_received else "Completed"
        elif is_closed:
            # Manually closed — may have partial receipt; don't call it Overdue
            r.delay_days  = 0
            r.on_time     = "✓ Closed"
            r.on_time_key = "Closed"
        elif r.status == "On Hold":
            # paused by the user — not counted as Overdue
            r.delay_days  = 0
            r.on_time     = "⏸ On Hold"
            r.on_time_key = "On Hold"
        elif sched and sched < today:
            r.delay_days  = date_diff(today, sched)
            r.on_time     = "⚠ Overdue"
            r.on_time_key = "Overdue"
        elif sched:
            days_left     = date_diff(sched, today)
            r.delay_days  = 0
            r.on_time     = f"Due in {days_left}d" if days_left > 0 else "Due Today"
            r.on_time_key = "Due Today" if days_left == 0 else "In Progress"
        else:
            r.delay_days  = 0
            r.on_time     = "—"
            r.on_time_key = "—"

    return rows


def get_summary_cards(data):
    total_count   = len(data)
    total_qty     = sum(int(r.total_qty or 0) for r in data)
    sco_count     = sum(1 for r in data if int(r.is_subcontracted or 0))
    normal_count  = total_count - sco_count

    in_progress   = [r for r in data if r.status == "To Receive and Bill"]
    overdue       = [r for r in data if r.on_time_key == "Overdue"]
    late_recv     = [r for r in data if r.on_time_key == "Late"]
    on_time_recv  = [r for r in data if r.on_time_key == "On Time"]
    not_billed    = [r for r in data if r.billing_status == "Not Billed"]
    not_received  = [r for r in data if r.receipt_status == "Not Received"]
    no_sco        = [r for r in data if r.sco_status == "No SCO"]

    in_prog_qty   = sum(r.pending_qty for r in in_progress)
    overdue_qty   = sum(r.pending_qty for r in overdue)
    total_pending = sum(r.pending_qty for r in data)

    cards = [
        ("Total POs",          total_count,
         f"SCO: {sco_count}  ·  Normal: {normal_count}",          "#1d4ed8", "#eff6ff"),
        ("In Progress",        len(in_progress),
         f"{int(in_prog_qty):,} units pending",                    "#0e7490", "#ecfeff"),
        ("Overdue",            len(overdue),
         f"{int(overdue_qty):,} units pending",                    "#b91c1c", "#fef2f2"),
        ("Received On Time",   len(on_time_recv),
         "within promised date",                                   "#15803d", "#f0fdf4"),
        ("Received Late",      len(late_recv),
         "after promised date",                                    "#b45309", "#fffbeb"),
        ("Not Received",       len(not_received),
         "0% received",                                            "#7c3aed", "#faf5ff"),
        ("Not Billed",         len(not_billed),
         "invoice pending",                                        "#92400e", "#fef3c7"),
        ("No SCO Created",     len(no_sco),
         "subcontracting POs missing SCO",                        "#dc2626", "#fff1f2"),
        ("Pending Units",      int(total_pending),
         "yet to be received",                                     "#6366f1", "#eef2ff"),
    ]

    tile_style = (
        "flex:1 1 118px;max-width:200px;padding:14px 13px 12px;border-radius:10px;"
        "position:relative;overflow:hidden;"
        "box-shadow:0 2px 6px rgba(0,0,0,.07),0 5px 16px rgba(0,0,0,.08);"
    )

    html = ['<div style="display:flex;gap:10px;flex-wrap:wrap;margin:10px 0 14px;padding:2px;">']
    for label, main_val, sub_val, color, bg in cards:
        html.append(
            f'<div style="{tile_style}background:{bg};">'
            f'<div style="position:absolute;top:0;left:0;right:0;height:4px;'
            f'background:{color};border-radius:10px 10px 0 0;"></div>'
            f'<div style="font-size:22px;font-weight:800;color:{color};line-height:1.1;">'
            f'{main_val}</div>'
            f'<div style="font-size:10px;font-weight:700;color:#6b7280;'
            f'letter-spacing:.4px;text-transform:uppercase;margin-top:5px;">{label}</div>'
            f'<div style="font-size:11px;color:#9ca3af;margin-top:3px;">{sub_val}</div>'
            f'</div>'
        )
    html.append("</div>")
    return "".join(html) + get_vendor_breakdown(data)


def get_vendor_breakdown(data):
    """Collapsible per-vendor scorecard."""
    groups = {}
    for r in data:
        key = r.supplier_name or r.supplier or "— Unknown —"
        groups.setdefault(key, []).append(r)
    if not groups:
        return ""

    cols = [
        ("Supplier",          "left"),
        ("POs",               "center"),
        ("On-Time %",         "center"),
        ("On Time",           "center"),
        ("Late Received",     "center"),
        ("Overdue",           "center"),
        ("Partial",           "center"),
        ("Not Billed",        "center"),
    ]
    th = "".join(
        f"<th style='padding:10px 14px;text-align:{a};font-weight:600;font-size:11px;"
        f"letter-spacing:.4px;text-transform:uppercase;'>{h}</th>"
        for h, a in cols
    )
    head = f"<thead><tr style='background:#1d4ed8;color:#fff;'>{th}</tr></thead>"

    body = []
    for i, supplier in enumerate(sorted(groups, key=lambda s: -len(groups[s]))):
        g = groups[supplier]
        # OTP: use on_time_key computed per row (On Time vs Late)
        judged      = [r for r in g if r.on_time_key in ("On Time", "Late")]
        on_time_cnt = sum(1 for r in judged if r.on_time_key == "On Time")
        late_cnt    = sum(1 for r in judged if r.on_time_key == "Late")
        pct = (on_time_cnt / len(judged) * 100) if judged else None
        pct_disp = f"{pct:.1f}%" if pct is not None else "—"
        pc = ("#16a34a" if pct >= 95 else ("#f59e0b" if pct >= 85 else "#dc2626")) if pct is not None else "#9ca3af"

        partial = sum(1 for r in g if r.receipt_status == "Partially Received")
        overdue = sum(1 for r in g if r.on_time_key == "Overdue")
        nbilled = sum(1 for r in g if r.billing_status == "Not Billed")

        bg = "#ffffff" if i % 2 == 0 else "#f8fafc"
        td = "padding:9px 14px;text-align:center;border-bottom:1px solid #eef2f7;"
        ov_color  = "#b91c1c" if overdue   else "#9ca3af"
        ov_weight = "600"     if overdue   else "400"
        lt_color  = "#b45309" if late_cnt  else "#9ca3af"
        lt_weight = "600"     if late_cnt  else "400"
        nb_color  = "#92400e" if nbilled   else "#9ca3af"
        nb_weight = "600"     if nbilled   else "400"

        body.append(
            f"<tr style='background:{bg};'>"
            f"<td style='padding:9px 14px;border-bottom:1px solid #eef2f7;font-weight:500;'>"
            f"{frappe.utils.escape_html(str(supplier))}</td>"
            f"<td style='{td}'>{len(g)}</td>"
            f"<td style='{td}color:{pc};font-weight:700;'>{pct_disp}</td>"
            f"<td style='{td}color:#16a34a;font-weight:{'600' if on_time_cnt else '400'};'>{on_time_cnt}</td>"
            f"<td style='{td}color:{lt_color};font-weight:{lt_weight};'>{late_cnt}</td>"
            f"<td style='{td}color:{ov_color};font-weight:{ov_weight};'>{overdue}</td>"
            f"<td style='{td}'>{partial}</td>"
            f"<td style='{td}color:{nb_color};font-weight:{nb_weight};'>{nbilled}</td>"
            f"</tr>"
        )

    table = (
        f"<table style='border-collapse:collapse;width:100%;font-size:13px;background:#fff;'>"
        f"{head}<tbody>{''.join(body)}</tbody></table>"
    )
    return (
        "<details style='margin:4px 0 16px;border:1px solid #e5e7eb;border-radius:8px;overflow:hidden;'>"
        "<summary style='cursor:pointer;font-weight:600;font-size:14px;color:#1d4ed8;"
        "padding:11px 14px;background:#f8fafc;'>"
        f"Vendor Performance Scorecard "
        f"<span style='color:#94a3b8;font-weight:400;'>({len(groups)} suppliers)</span>"
        "</summary>"
        f"<div style='max-height:380px;overflow-y:auto;overflow-x:auto;'>{table}</div>"
        "</details>"
    )
