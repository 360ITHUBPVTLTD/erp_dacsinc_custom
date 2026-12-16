import json

import frappe
from frappe import _
from frappe.utils import cint

# Customer: submitted, non-return Sales Invoices (the price billed). Supplier: submitted Purchase Orders (the
# price agreed) — far more of them than Purchase Invoices. Drafts are proposals, never shown.
# (parent, child, party field, party name field, date field, extra filter)
SOURCES = {
    "Customer": ("Sales Invoice", "Sales Invoice Item", "customer", "customer_name", "posting_date",
                 "AND IFNULL(p.is_return, 0) = 0"),
    "Supplier": ("Purchase Order", "Purchase Order Item", "supplier", "supplier_name", "transaction_date", ""),
}


def _source(party_type):
    if party_type not in SOURCES:
        frappe.throw(_("Invalid party type"))
    src = SOURCES[party_type]
    if not frappe.has_permission(src[0], "read"):
        return None
    return src


def _parse_items(items):
    if isinstance(items, str):
        items = json.loads(items or "[]")
    return list(dict.fromkeys(i for i in (items or []) if i))


@frappe.whitelist()
def get_recent_rates(party_type, party, items, exclude=None, limit=3):
    """Last `limit` billed rates per item for this customer / supplier."""
    src = _source(party_type)
    item_codes = _parse_items(items)
    if not src or not party or not item_codes:
        return {"allowed": bool(src), "rows": {}}
    parent_dt, child_dt, party_field, _name_field, date_field, extra = src
    limit = min(max(cint(limit) or 3, 1), 10)

    rows = frappe.db.sql(f"""
        SELECT * FROM (
            SELECT g.*,
                   ROW_NUMBER() OVER (PARTITION BY g.item_code
                                      ORDER BY g.posting_date DESC, g.creation DESC, g.first_idx) AS rn,
                   COUNT(*) OVER (PARTITION BY g.item_code) AS total
            FROM (
                -- one entry per invoice + rate: an item on several lines of one bill is one billing
                SELECT i.item_code, i.rate, i.uom, SUM(i.qty) AS qty, p.name AS invoice,
                       p.`{date_field}` AS posting_date, p.creation, p.currency, MIN(i.idx) AS first_idx
                FROM `tab{child_dt}` i
                JOIN `tab{parent_dt}` p ON p.name = i.parent
                WHERE p.docstatus = 1 {extra}
                  AND p.`{party_field}` = %(party)s
                  AND i.item_code IN %(items)s
                  AND p.name != %(exclude)s
                GROUP BY i.item_code, p.name, i.rate, i.uom
            ) g
        ) t WHERE t.rn <= %(limit)s
        ORDER BY item_code, rn
    """, {"party": party, "items": tuple(item_codes), "exclude": exclude or "", "limit": limit}, as_dict=True)

    out = {}
    for r in rows:
        out.setdefault(r.item_code, {"total": r.total, "rates": []})["rates"].append({
            "rate": r.rate, "uom": r.uom, "qty": r.qty, "invoice": r.invoice,
            "date": r.posting_date, "currency": r.currency,
        })
    return {"allowed": True, "invoice_doctype": parent_dt, "rows": out}


@frappe.whitelist()
def get_rate_history(party_type, party, item_code, exclude=None):
    """Full date-wise billed history of one item for this customer / supplier."""
    src = _source(party_type)
    if not src:
        frappe.throw(_("Not permitted"), frappe.PermissionError)
    parent_dt, child_dt, party_field, name_field, date_field, extra = src
    rows = frappe.db.sql(f"""
        SELECT p.name AS invoice, p.`{date_field}` AS posting_date, p.currency, p.`{name_field}` AS party_name,
               i.qty, i.uom, i.price_list_rate, i.discount_percentage, i.discount_amount,
               i.rate, i.amount, i.item_name
        FROM `tab{child_dt}` i
        JOIN `tab{parent_dt}` p ON p.name = i.parent
        WHERE p.docstatus = 1 {extra}
          AND p.`{party_field}` = %(party)s
          AND i.item_code = %(item)s
          AND p.name != %(exclude)s
        ORDER BY p.`{date_field}` DESC, p.creation DESC, i.idx
        LIMIT 500
    """, {"party": party, "item": item_code, "exclude": exclude or ""}, as_dict=True)
    return {"invoice_doctype": parent_dt, "rows": rows}
