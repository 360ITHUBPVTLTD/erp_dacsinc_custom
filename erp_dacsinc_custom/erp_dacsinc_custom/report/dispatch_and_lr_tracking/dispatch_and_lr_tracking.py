"""Dispatch & LR Tracking — Script Report.

LR register across Purchase Orders (inbound) and Sales Invoices (outbound).
The LR Type filter (default: PO) selects which document type is shown as rows.

PO rows  : tabPurchase Order — custom_lr_number / custom_lr_date
SI rows  : tabSales Invoice  — lr_no / lr_date  (India Compliance fields)

SOP target: 100% LR coverage on every submitted PO / SI.
"""

import json

import frappe
from frappe.utils import flt, cint


def execute(filters=None):
    filters = frappe._dict(filters or {})

    dr = filters.get("date_range") or []
    if isinstance(dr, str):
        try:
            dr = json.loads(dr)
        except Exception:
            dr = []
    if dr and len(dr) >= 2:
        filters["from_date"] = dr[0] or ""
        filters["to_date"] = dr[1] or ""

    lr_type = (filters.get("lr_type") or "PO").strip()

    columns = get_columns()
    all_rows = get_data(filters, lr_type)
    summary_html = get_summary_cards(all_rows) + get_party_breakdown(all_rows)
    return columns, all_rows, summary_html


def get_columns():
    return [
        {"label": "Doc No",          "fieldname": "doc_no",        "fieldtype": "Data",     "width": 160},
        {"label": "Date",            "fieldname": "doc_date",      "fieldtype": "Date",     "width": 100},
        {"label": "Type",            "fieldname": "doc_type",      "fieldtype": "Data",     "width": 60},
        {"label": "Party",           "fieldname": "party_name",    "fieldtype": "Data",     "width": 210},
        {"label": "Order Ref",       "fieldname": "sales_orders",  "fieldtype": "Data",     "width": 150},
        {"label": "Order Category",  "fieldname": "order_category","fieldtype": "Data",     "width": 90},
        {"label": "Doc Value",       "fieldname": "doc_value",     "fieldtype": "Currency", "width": 115},
        {"label": "LR No",           "fieldname": "lr_no",         "fieldtype": "Data",     "width": 140},
        {"label": "LR Date",         "fieldname": "lr_date",       "fieldtype": "Date",     "width": 90},
        {"label": "LR Status",       "fieldname": "lr_status",     "fieldtype": "Data",     "width": 95},
        {"label": "Doc Status",      "fieldname": "status",        "fieldtype": "Data",     "width": 115},
    ]


def get_data(filters, lr_type="PO"):
    rows = []
    if lr_type == "PO":
        rows = _get_po_rows(filters)
    elif lr_type == "SI":
        rows = _get_si_rows(filters)

    has_lr_filter = filters.get("has_lr") or ""
    result = []
    for r in rows:
        r.lr_status = "✓ Filled" if r.lr_no else "✗ Missing"
        r.doc_value = flt(r.doc_value)
        if has_lr_filter == "Yes" and not r.lr_no:
            continue
        if has_lr_filter == "No" and r.lr_no:
            continue
        result.append(r)
    return result


def _get_po_rows(filters):
    conditions = ["po.docstatus = 1"]
    params = {}
    if filters.get("from_date"):
        conditions.append("po.transaction_date >= %(from_date)s")
        params["from_date"] = filters.from_date
    if filters.get("to_date"):
        conditions.append("po.transaction_date <= %(to_date)s")
        params["to_date"] = filters.to_date
    if filters.get("supplier"):
        conditions.append("po.supplier = %(supplier)s")
        params["supplier"] = filters.supplier

    where = " AND ".join(conditions)
    rows = frappe.db.sql(
        f"""
        SELECT
            po.name                                 AS doc_no,
            po.transaction_date                     AS doc_date,
            'PO'                                    AS doc_type,
            po.supplier                             AS party,
            po.supplier_name                        AS party_name,
            po.grand_total                          AS doc_value,
            po.custom_lr_number                     AS lr_no,
            po.custom_lr_date                       AS lr_date,
            po.status,
            po.customer_name                        AS end_customer,
            GROUP_CONCAT(DISTINCT poi.sales_order
                         ORDER BY poi.sales_order
                         SEPARATOR ', ')            AS sales_orders_raw,
            GROUP_CONCAT(DISTINCT so.custom_order_category
                         ORDER BY so.custom_order_category
                         SEPARATOR ', ')            AS order_category
        FROM `tabPurchase Order` po
        LEFT JOIN `tabPurchase Order Item` poi ON poi.parent = po.name
        LEFT JOIN `tabSales Order` so
              ON so.name = poi.sales_order AND so.docstatus = 1
        WHERE {where}
        GROUP BY po.name
        ORDER BY po.transaction_date DESC, po.name DESC
        """,
        params,
        as_dict=True,
    )
    for r in rows:
        r.sales_orders = r.sales_orders_raw or "—"
    return rows


def _get_si_rows(filters):
    conditions = ["si.docstatus = 1", "si.is_return = 0"]
    params = {}
    if filters.get("from_date"):
        conditions.append("si.posting_date >= %(from_date)s")
        params["from_date"] = filters.from_date
    if filters.get("to_date"):
        conditions.append("si.posting_date <= %(to_date)s")
        params["to_date"] = filters.to_date
    if filters.get("customer"):
        conditions.append("si.customer = %(customer)s")
        params["customer"] = filters.customer
    invoice_type = filters.get("invoice_type") or ""
    if invoice_type == "POS":
        conditions.append("si.is_pos = 1")
    elif invoice_type == "Normal":
        conditions.append("si.is_pos = 0")

    where = " AND ".join(conditions)
    rows = frappe.db.sql(
        f"""
        SELECT
            si.name                                 AS doc_no,
            si.posting_date                         AS doc_date,
            'SI'                                    AS doc_type,
            si.customer                             AS party,
            si.customer_name                        AS party_name,
            si.grand_total                          AS doc_value,
            si.lr_no,
            si.lr_date,
            si.status,
            GROUP_CONCAT(DISTINCT sii.sales_order
                         ORDER BY sii.sales_order
                         SEPARATOR ', ')            AS sales_orders_raw,
            GROUP_CONCAT(DISTINCT so.custom_order_category
                         ORDER BY so.custom_order_category
                         SEPARATOR ', ')            AS order_category
        FROM `tabSales Invoice` si
        LEFT JOIN `tabSales Invoice Item` sii ON sii.parent = si.name
        LEFT JOIN `tabSales Order` so
              ON so.name = sii.sales_order AND so.docstatus = 1
        WHERE {where}
        GROUP BY si.name
        ORDER BY si.posting_date DESC, si.name DESC
        """,
        params,
        as_dict=True,
    )
    for r in rows:
        r.sales_orders = r.sales_orders_raw or "—"
    return rows


def get_summary_cards(data):
    total = len(data)
    with_lr = [r for r in data if r.lr_no]
    without_lr = [r for r in data if not r.lr_no]
    lr_pct = (len(with_lr) / total * 100) if total else 0

    def _pct_color(p):
        return "#16a34a" if p >= 95 else ("#f59e0b" if p >= 70 else "#dc2626")

    _lr_color   = _pct_color(lr_pct)
    _miss_color = "#dc2626" if without_lr else "#16a34a"

    # has_lr_val: value to set on the has_lr filter when tile is clicked ("" = clear)
    cards = [
        ("Total", total, "#1F4E78", "#eff6ff", "#bfdbfe", ""),
        (
            f"LR Coverage %<br><small style='font-weight:400'>Filled {len(with_lr)} &middot; "
            f"Missing {len(without_lr)} &middot; target 100%</small>",
            f"{lr_pct:.1f}%", _lr_color,
            "#f0fdf4" if _lr_color == "#16a34a" else ("#fffbeb" if _lr_color == "#f59e0b" else "#fef2f2"),
            "#bbf7d0" if _lr_color == "#16a34a" else ("#fde68a" if _lr_color == "#f59e0b" else "#fecaca"),
            "Yes",
        ),
        ("Missing LR", len(without_lr), _miss_color,
            "#fef2f2" if _miss_color == "#dc2626" else "#f0fdf4",
            "#fecaca" if _miss_color == "#dc2626" else "#bbf7d0",
            "No"),
        ("LR Filled", len(with_lr), "#16a34a", "#f0fdf4", "#bbf7d0", "Yes"),
    ]

    tile_style = (
        "flex:1 1 118px;max-width:220px;padding:14px 13px 12px;border-radius:10px;"
        "cursor:pointer;position:relative;overflow:hidden;"
        "box-shadow:0 2px 6px rgba(0,0,0,.07),0 5px 16px rgba(0,0,0,.08);"
    )
    html = ['<div style="display:flex;gap:10px;flex-wrap:wrap;margin:10px 0 14px;padding:2px;">']
    for label, val, color, bg, bdr, has_lr_val in cards:
        html.append(
            f'<div class="dlt-tile" data-has-lr="{has_lr_val}" title="Click to filter" '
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


def get_party_breakdown(data):
    """Collapsible per-party LR coverage table with scroll wrapper."""
    if not data:
        return ""

    # Determine if we're in PO or SI mode from the first row
    doc_type = data[0].doc_type if data else "PO"
    party_label = "Supplier" if doc_type == "PO" else "Customer"

    groups = {}
    for r in data:
        groups.setdefault(r.party_name or r.party or "—", []).append(r)

    cols = [
        (party_label, "left"),
        ("Documents", "center"),
        ("LR Coverage %", "center"),
        ("LR Filled", "center"),
        ("Missing LR", "center"),
    ]
    th = "".join(
        f"<th style='padding:10px 14px;text-align:{a};font-weight:600;font-size:11px;"
        f"letter-spacing:.4px;text-transform:uppercase;'>{h}</th>"
        for h, a in cols
    )
    head = f"<thead><tr style='background:#1F4E78;color:#fff;'>{th}</tr></thead>"

    body = []
    for i, party in enumerate(sorted(groups, key=lambda p: -len(groups[p]))):
        g = groups[party]
        with_lr = sum(1 for r in g if r.lr_no)
        miss_lr = len(g) - with_lr
        lr_pct = with_lr / len(g) * 100 if g else 0
        lr_color = "#16a34a" if lr_pct >= 95 else ("#f59e0b" if lr_pct >= 70 else "#dc2626")
        miss_color = "#dc2626" if miss_lr else "#9ca3af"
        miss_weight = "600" if miss_lr else "400"
        bg = "#ffffff" if i % 2 == 0 else "#f8fafc"
        td = "padding:9px 14px;text-align:center;border-bottom:1px solid #eef2f7;"
        body.append(
            f"<tr style='background:{bg};'>"
            f"<td style='padding:9px 14px;border-bottom:1px solid #eef2f7;font-weight:500;'>"
            f"{frappe.utils.escape_html(str(party))}</td>"
            f"<td style='{td}'>{len(g)}</td>"
            f"<td style='{td}color:{lr_color};font-weight:700;'>{lr_pct:.0f}%</td>"
            f"<td style='{td}color:#16a34a;'>{with_lr}</td>"
            f"<td style='{td}color:{miss_color};font-weight:{miss_weight};'>{miss_lr}</td>"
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
        f"{party_label} LR Summary "
        f"<span style='color:#94a3b8;font-weight:400;'>({len(groups)})</span>"
        "</summary>"
        f"{scroll_wrap}</details>"
    )
