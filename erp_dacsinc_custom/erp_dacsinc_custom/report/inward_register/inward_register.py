"""Inward Register — Script Report.

Combines Purchase Receipts (fabric/material inward) and Subcontracting Receipts
(job work inward) into a single date-ordered register with KPI tiles and a
collapsible supplier breakdown.

Columns: PR No | SCR No | Receipt Date | Type | Supplier/Job Worker |
         PO/SCO Ref | Item(s) | Item Group | Received Qty | Accepted Qty |
         Rejected Qty | Rejection % | Value | Status
"""

import json

import frappe
from frappe.utils import flt, nowdate, add_months


def execute(filters=None):
    filters = frappe._dict(filters or {})

    # Unpack DateRange → from_date / to_date
    dr = filters.get("date_range") or []
    if isinstance(dr, str):
        try:
            dr = json.loads(dr)
        except Exception:
            dr = []
    if dr and len(dr) >= 2:
        filters["from_date"] = dr[0] or ""
        filters["to_date"] = dr[1] or ""

    columns = get_columns()
    all_rows = get_data(filters)
    summary_html = get_summary_cards(all_rows) + get_supplier_breakdown(all_rows)
    bucket = (filters.get("bucket") or "").strip()
    data = [r for r in all_rows if _in_bucket(r, bucket)] if bucket else all_rows
    return columns, data, summary_html


# ---------------------------------------------------------------------------
# Bucket filter
# ---------------------------------------------------------------------------

def _in_bucket(r, bucket):
    return {
        "Material Inward": r.receipt_type == "Material Inward",
        "Job Work":        r.receipt_type == "Job Work",
        "With Rejections": flt(r.rejected_qty) > 0,
        "High Value":      flt(r.grand_total) > 50000,
    }.get(bucket, True)


# ---------------------------------------------------------------------------
# Columns
# ---------------------------------------------------------------------------

def get_columns():
    return [
        {"label": "PR No",                "fieldname": "pr_no",          "fieldtype": "Link",     "options": "Purchase Receipt",       "width": 145},
        {"label": "SCR No",               "fieldname": "scr_no",         "fieldtype": "Link",     "options": "Subcontracting Receipt", "width": 145},
        {"label": "Receipt Date",         "fieldname": "posting_date",   "fieldtype": "Date",                                          "width": 100},
        {"label": "Type",                 "fieldname": "receipt_type",   "fieldtype": "Data",                                          "width": 115},
        {"label": "Supplier / Job Worker","fieldname": "supplier_name",  "fieldtype": "Data",                                          "width": 190},
        {"label": "PO / SCO Ref",         "fieldname": "order_ref",      "fieldtype": "Data",                                          "width": 145},
        {"label": "Item(s)",              "fieldname": "items_summary",  "fieldtype": "Data",                                          "width": 200},
        {"label": "Item Group",           "fieldname": "item_group",     "fieldtype": "Data",                                          "width": 120},
        {"label": "Received Qty",         "fieldname": "received_qty",   "fieldtype": "Float",                                         "width": 100},
        {"label": "Accepted Qty",         "fieldname": "accepted_qty",   "fieldtype": "Float",                                         "width": 100},
        {"label": "Rejected Qty",         "fieldname": "rejected_qty",   "fieldtype": "Float",                                         "width": 90},
        {"label": "Rejection %",          "fieldname": "rejection_pct",  "fieldtype": "Percent",                                       "width": 95,
         "disable_total": 1},
        {"label": "Value",                "fieldname": "grand_total",    "fieldtype": "Currency",                                      "width": 115},
        {"label": "Status",               "fieldname": "status",         "fieldtype": "Data",                                          "width": 110},
    ]


# ---------------------------------------------------------------------------
# Data
# ---------------------------------------------------------------------------

def get_data(filters):
    pr_rows  = _get_pr_rows(filters)
    scr_rows = _get_scr_rows(filters)
    rows = pr_rows + scr_rows
    rows.sort(
        key=lambda r: (str(r.posting_date or ""), str(r.pr_no or r.scr_no or "")),
        reverse=True,
    )
    return rows


def _common_conditions_params(filters, table_alias, skip_draft):
    """Return (conditions_list, params_dict) for shared date/supplier/status filters."""
    conditions = [f"{table_alias}.docstatus = 1" if skip_draft
                  else f"{table_alias}.docstatus IN (0, 1, 2)"]
    params = {}

    from_date = filters.get("from_date") or add_months(nowdate(), -3)
    to_date   = filters.get("to_date")   or nowdate()
    conditions.append(f"{table_alias}.posting_date >= %(from_date)s")
    conditions.append(f"{table_alias}.posting_date <= %(to_date)s")
    params["from_date"] = from_date
    params["to_date"]   = to_date

    if filters.get("supplier"):
        conditions.append(f"{table_alias}.supplier = %(supplier)s")
        params["supplier"] = filters.supplier

    return conditions, params


def _get_pr_rows(filters):
    skip_draft = frappe.utils.cint(filters.get("show_draft", 0)) == 0
    conditions, params = _common_conditions_params(filters, "pr", skip_draft)

    if filters.get("status"):
        # Closed counts as Completed: the "Completed" filter takes both
        conditions.append("pr.status IN %(pr_status)s")
        params["pr_status"] = ("Completed", "Closed") if filters.status == "Completed" else (filters.status,)

    receipt_type = filters.get("receipt_type") or ""
    if receipt_type == "Job Work":
        return []

    if filters.get("item_group"):
        conditions.append(
            "pr.name IN (SELECT pri2.parent FROM `tabPurchase Receipt Item` pri2 "
            "WHERE pri2.item_group = %(item_group)s)"
        )
        params["item_group"] = filters.item_group

    if filters.get("item_code"):
        conditions.append(
            "pr.name IN (SELECT pri3.parent FROM `tabPurchase Receipt Item` pri3 "
            "WHERE pri3.item_code = %(item_code)s)"
        )
        params["item_code"] = filters.item_code

    where = " AND ".join(conditions)

    rows = frappe.db.sql(
        f"""
        SELECT
            pr.name                                                     AS pr_no,
            NULL                                                        AS scr_no,
            pr.posting_date,
            'Material Inward'                                           AS receipt_type,
            pr.supplier_name,
            pr.supplier,
            pr.status,
            pr.grand_total,
            SUM(pri.qty)                                                AS received_qty,
            SUM(pri.qty)                                                AS accepted_qty,
            SUM(IFNULL(pri.rejected_qty, 0))                           AS rejected_qty,
            GROUP_CONCAT(DISTINCT pri.purchase_order
                         ORDER BY pri.purchase_order SEPARATOR ', ')   AS order_ref_raw,
            GROUP_CONCAT(DISTINCT pri.item_name
                         ORDER BY pri.item_name SEPARATOR ', ')        AS items_raw,
            GROUP_CONCAT(DISTINCT pri.item_group
                         ORDER BY pri.item_group SEPARATOR ', ')       AS item_group
        FROM `tabPurchase Receipt` pr
        INNER JOIN `tabPurchase Receipt Item` pri ON pri.parent = pr.name
        WHERE {where}
        GROUP BY pr.name
        ORDER BY pr.posting_date DESC, pr.name DESC
        """,
        params,
        as_dict=True,
    )

    for r in rows:
        r.scr_no = None
        r.order_ref = r.order_ref_raw or "—"
        raw = r.get("items_raw") or ""
        r.items_summary = (raw[:60] + "…") if len(raw) > 60 else raw
        recv = flt(r.received_qty)
        rej  = flt(r.rejected_qty)
        r.rejection_pct = round(rej / recv * 100, 2) if recv > 0 else 0.0

    return rows


def _get_scr_rows(filters):
    skip_draft = frappe.utils.cint(filters.get("show_draft", 0)) == 0
    conditions, params = _common_conditions_params(filters, "scr", skip_draft)

    if filters.get("status"):
        # Closed counts as Completed: the "Completed" filter takes both
        conditions.append("scr.status IN %(scr_status)s")
        params["scr_status"] = ("Completed", "Closed") if filters.status == "Completed" else (filters.status,)

    receipt_type = filters.get("receipt_type") or ""
    if receipt_type == "Material Inward":
        return []

    if filters.get("item_group"):
        conditions.append(
            "scr.name IN (SELECT scri2.parent FROM `tabSubcontracting Receipt Item` scri2 "
            "INNER JOIN `tabItem` itm2 ON itm2.name = scri2.item_code "
            "WHERE itm2.item_group = %(item_group)s)"
        )
        params["item_group"] = filters.item_group

    if filters.get("item_code"):
        conditions.append(
            "scr.name IN (SELECT scri3.parent FROM `tabSubcontracting Receipt Item` scri3 "
            "WHERE scri3.item_code = %(item_code)s)"
        )
        params["item_code"] = filters.item_code

    where = " AND ".join(conditions)

    rows = frappe.db.sql(
        f"""
        SELECT
            NULL                                                            AS pr_no,
            scr.name                                                        AS scr_no,
            scr.posting_date,
            'Job Work'                                                      AS receipt_type,
            scr.supplier_name,
            scr.supplier,
            scr.status,
            COALESCE(scr.total, 0)                                          AS grand_total,
            SUM(IFNULL(scri.received_qty, 0))                               AS received_qty,
            SUM(IFNULL(scri.qty, 0))                                        AS accepted_qty,
            SUM(IFNULL(scri.rejected_qty, 0))                               AS rejected_qty,
            GROUP_CONCAT(DISTINCT scri.subcontracting_order
                         ORDER BY scri.subcontracting_order SEPARATOR ', ') AS order_ref_raw,
            GROUP_CONCAT(DISTINCT scri.item_name
                         ORDER BY scri.item_name SEPARATOR ', ')            AS items_raw,
            GROUP_CONCAT(DISTINCT itm.item_group
                         ORDER BY itm.item_group SEPARATOR ', ')            AS item_group
        FROM `tabSubcontracting Receipt` scr
        INNER JOIN `tabSubcontracting Receipt Item` scri ON scri.parent = scr.name
        LEFT JOIN `tabItem` itm ON itm.name = scri.item_code
        WHERE {where}
        GROUP BY scr.name
        ORDER BY scr.posting_date DESC, scr.name DESC
        """,
        params,
        as_dict=True,
    )

    for r in rows:
        r.pr_no = None
        r.order_ref = r.order_ref_raw or "—"
        raw = r.get("items_raw") or ""
        r.items_summary = (raw[:60] + "…") if len(raw) > 60 else raw
        recv = flt(r.received_qty)
        rej  = flt(r.rejected_qty)
        r.rejection_pct = round(rej / recv * 100, 2) if recv > 0 else 0.0

    return rows


# ---------------------------------------------------------------------------
# KPI tiles
# ---------------------------------------------------------------------------

def get_summary_cards(data):
    total       = len(data)
    pr_count    = sum(1 for r in data if r.receipt_type == "Material Inward")
    scr_count   = sum(1 for r in data if r.receipt_type == "Job Work")
    total_value = sum(flt(r.grand_total) for r in data)
    with_rej    = sum(1 for r in data if flt(r.rejected_qty) > 0)
    total_recv  = sum(flt(r.received_qty) for r in data)
    total_rej   = sum(flt(r.rejected_qty) for r in data)
    avg_rej_pct = round(total_rej / total_recv * 100, 2) if total_recv > 0 else 0.0

    avg_rej_color = (
        "#16a34a" if avg_rej_pct <= 2
        else ("#f59e0b" if avg_rej_pct <= 5 else "#dc2626")
    )

    cards = [
        ("Total Receipts",    total,                    "#1F4E78", "#eff6ff", "#bfdbfe", ""),
        ("Material Inward",   pr_count,                 "#0891b2", "#ecfeff", "#a5f3fc", "Material Inward"),
        ("Job Work",          scr_count,                "#7c3aed", "#eef2ff", "#c7d2fe", "Job Work"),
        ("Total Value",       f"₹{total_value:,.0f}",  "#16a34a", "#f0fdf4", "#bbf7d0", ""),
        ("With Rejections",   with_rej,                 "#dc2626", "#fef2f2", "#fecaca", "With Rejections"),
        (
            "Avg Rejection %<br><small style='font-weight:400'>target &le; 2%</small>",
            f"{avg_rej_pct:.2f}%", avg_rej_color,
            "#f0fdf4" if avg_rej_color == "#16a34a" else ("#fffbeb" if avg_rej_color == "#f59e0b" else "#fef2f2"),
            "#bbf7d0" if avg_rej_color == "#16a34a" else ("#fde68a" if avg_rej_color == "#f59e0b" else "#fecaca"),
            "With Rejections",
        ),
        ("Qty Received",      f"{total_recv:,.0f}",    "#6366f1", "#eef2ff", "#c7d2fe", ""),
    ]

    tile_style = (
        "flex:1 1 118px;max-width:200px;padding:14px 13px 12px;border-radius:10px;"
        "cursor:pointer;position:relative;overflow:hidden;"
        "box-shadow:0 2px 6px rgba(0,0,0,.07),0 5px 16px rgba(0,0,0,.08);"
    )
    html = ['<div style="display:flex;gap:10px;flex-wrap:wrap;margin:10px 0 14px;padding:2px;">']
    for label, val, color, bg, bdr, bucket in cards:
        html.append(
            f'<div class="inw-tile" data-bucket="{bucket}" title="Click to filter" '
            f'style="{tile_style}background:{bg};">'
            f'<div style="position:absolute;top:0;left:0;right:0;height:4px;'
            f'background:{color};border-radius:10px 10px 0 0;"></div>'
            f'<div style="font-size:22px;font-weight:800;color:{color};line-height:1.1;'
            f'margin-bottom:6px;">{val}</div>'
            f'<div style="font-size:10px;font-weight:700;color:#6b7280;'
            f'letter-spacing:.4px;text-transform:uppercase;">{label}</div>'
            f'</div>'
        )
    html.append("</div>")
    return "".join(html)


# ---------------------------------------------------------------------------
# Supplier breakdown
# ---------------------------------------------------------------------------

def get_supplier_breakdown(data):
    groups = {}
    for r in data:
        key = r.supplier_name or r.supplier or "— Unknown —"
        groups.setdefault(key, []).append(r)

    if not groups:
        return ""

    cols = [
        ("Supplier / Job Worker", "left"),
        ("Type",                  "center"),
        ("Receipts",              "center"),
        ("Total Qty",             "center"),
        ("Rejected Qty",          "center"),
        ("Rejection %",           "center"),
        ("Value",                 "right"),
    ]
    th = "".join(
        f"<th style='padding:10px 14px;text-align:{a};font-weight:600;font-size:11px;"
        f"letter-spacing:.4px;text-transform:uppercase;'>{h}</th>"
        for h, a in cols
    )
    head = f"<thead><tr style='background:#1F4E78;color:#fff;'>{th}</tr></thead>"

    body = []
    for i, supplier in enumerate(sorted(groups, key=lambda s: -len(groups[s]))):
        g = groups[supplier]
        rtype     = g[0].receipt_type
        total_qty = sum(flt(r.received_qty) for r in g)
        rej_qty   = sum(flt(r.rejected_qty) for r in g)
        rej_pct   = round(rej_qty / total_qty * 100, 2) if total_qty > 0 else 0.0
        value     = sum(flt(r.grand_total) for r in g)
        bg = "#ffffff" if i % 2 == 0 else "#f8fafc"
        td = "padding:9px 14px;text-align:center;border-bottom:1px solid #eef2f7;"

        type_color = "#0891b2" if rtype == "Material Inward" else "#7c3aed"
        rej_color  = "#dc2626" if rej_qty > 0 else "#9ca3af"
        rej_weight = "600" if rej_qty > 0 else "400"

        body.append(
            f"<tr style='background:{bg};'>"
            f"<td style='padding:9px 14px;border-bottom:1px solid #eef2f7;font-weight:500;'>"
            f"{frappe.utils.escape_html(str(supplier))}</td>"
            f"<td style='{td}color:{type_color};font-weight:600;font-size:11px;'>"
            f"{frappe.utils.escape_html(rtype)}</td>"
            f"<td style='{td}'>{len(g)}</td>"
            f"<td style='{td}'>{total_qty:,.0f}</td>"
            f"<td style='{td}color:{rej_color};font-weight:{rej_weight};'>{rej_qty:,.0f}</td>"
            f"<td style='{td}color:{rej_color};font-weight:{rej_weight};'>{rej_pct:.2f}%</td>"
            f"<td style='padding:9px 14px;text-align:right;border-bottom:1px solid #eef2f7;'>"
            f"₹{value:,.0f}</td>"
            f"</tr>"
        )

    table = (
        f"<table style='border-collapse:collapse;width:100%;font-size:13px;background:#fff;'>"
        f"{head}<tbody>{''.join(body)}</tbody></table>"
    )
    scroll_wrap = f"<div style='max-height:380px;overflow-y:auto;overflow-x:auto;'>{table}</div>"
    return (
        "<details style='margin:4px 0 16px;border:1px solid #e5e7eb;border-radius:8px;overflow:hidden;'>"
        "<summary style='cursor:pointer;font-weight:600;font-size:14px;color:#1F4E78;"
        "padding:11px 14px;background:#f8fafc;'>"
        f"Supplier Breakdown <span style='color:#94a3b8;font-weight:400;'>({len(groups)})</span>"
        "</summary>"
        f"{scroll_wrap}</details>"
    )
