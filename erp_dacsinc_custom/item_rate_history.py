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


# Admin Settings › Sales Order › Previously Supplied Rate: the roles that see each side
ROLE_FIELDS = {"Customer": "customer_rate_history_roles", "Supplier": "supplier_rate_history_roles"}


def _allowed(party_type, party=None):
    """Who sees the rates. A filled role list decides alone (admins always see them); an empty list = whoever can
    read the source document. A listed role needs no read on it, but then only gets a party it may read or pick."""
    from erp_dacsinc_custom.order_flow_permissions import is_admin

    can_read_source = frappe.has_permission(SOURCES[party_type][0], "read")
    settings = frappe.get_cached_doc("Admin Settings")
    roles = {d.role for d in (settings.get(ROLE_FIELDS[party_type]) or []) if d.role}
    if not roles:
        return can_read_source
    if is_admin():
        return True
    if not roles & set(frappe.get_roles()):
        return False
    return bool(can_read_source or not party or frappe.has_permission(party_type, "read", doc=party)
                or frappe.has_permission(party_type, "select", doc=party))


def _source(party_type, party=None):
    if party_type not in SOURCES:
        frappe.throw(_("Invalid party type"))
    return SOURCES[party_type] if _allowed(party_type, party) else None


def _parse_items(items):
    if isinstance(items, str):
        items = json.loads(items or "[]")
    return list(dict.fromkeys(i for i in (items or []) if i))


@frappe.whitelist()
def get_recent_rates(party_type, party, items, exclude=None, limit=3):
    """Last `limit` billed rates per item for this customer / supplier."""
    src = _source(party_type, party)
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
def get_order_rate_comparison(sales_order):
    """Sales Order approval dialogs (Verify Customer Details, Final Approve): the order's lines and the last 3 billed
    rates of each item to its customer — the form's Previously Supplied Rate. Nothing (allowed False, no lines) for
    a user who may not see the customer rates (_allowed), as everywhere else."""
    frappe.has_permission("Sales Order", "read", doc=sales_order, throw=True)
    if not _source("Customer"):
        return {"allowed": False}
    doc = frappe.get_doc("Sales Order", sales_order)
    if not _source("Customer", doc.customer):
        return {"allowed": False}
    lines = [{"name": r.name, "item_code": r.item_code, "item_name": r.item_name, "qty": r.qty, "uom": r.uom,
              "rate": r.rate, "amount": r.amount} for r in doc.items if r.item_code]
    out = get_recent_rates("Customer", doc.customer, [x["item_code"] for x in lines], exclude=doc.name)
    out["order"] = {"name": doc.name, "customer": doc.customer, "currency": doc.currency, "items": lines}
    return out


@frappe.whitelist()
def get_rate_history(party_type, party, item_code, exclude=None):
    """Full date-wise billed history of one item for this customer / supplier."""
    src = _source(party_type, party)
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
