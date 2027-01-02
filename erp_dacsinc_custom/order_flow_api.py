"""
Data API for the "Order Flow" desk page.

One place to watch a Sales Order travel through the business:
    Sales Order -> Material Request -> Purchase Order -> Receipt
                -> Subcontracting / Embroidery job work
                -> Pick List -> Delivery Note -> Invoice

Every document type is joined back to the Sales Order it serves, so the page can
answer "what happened to my order?" without opening ten list views.

All queries are read-only and scoped by the standard Sales Order read permission.
"""

import re
from collections import defaultdict

import frappe
from frappe import _
from frappe.utils import cint, cstr, flt, add_days, getdate, nowdate

from erp_dacsinc_custom.order_flow_permissions import (
    OF_TABS,
    can_view_tab,
    can_export,
    guard_tab as _guard_tab,
    guard_act as _guard_act,
    get_order_flow_permissions,
    is_admin,
    is_scoped_to_own_customers,
)
from erp_dacsinc_custom.ops_manager import is_ops_manager
from erp_dacsinc_custom.custom_script import (
    _so_has_submitted_dn, _so_has_submitted_stock_si, _so_draft_delivery_notes,
    check_bom_raw_materials_in_stock,
)


# --------------------------------------------------------------------------
# Linkage
# --------------------------------------------------------------------------

# is_return marks a return (Sales Return DN, Credit Note, Purchase Return, Debit Note, SCR return):
# it carries the Sales Order links of what it reverses but is not progress — the tracker keeps it out
# of the document-flow counts and stage (row["returns"] instead) and the activity stream labels it.
#
# is_rm_tier marks a document raised for a BOM RAW MATERIAL rather than for
# the item the Sales Order actually sells — it drives the separate "RM:"
# pipeline indicator and is kept out of stage computation entirely.
#
# A missing sales_order_item link alone does NOT make something raw material.
# ERPNext's own Material Request -> Purchase Order mapping carries
# sales_order through but not sales_order_item, so a PO for the order's OWN
# sold item arrives with that link empty — confirmed live: a PO for "Item 1
# without BOM" (an item with no BOM at all, so it can have no raw material
# tier) was reported on the tracker as "RM: 1 PO". The test is therefore
# whether the line is for an item this Sales Order itself sells; only a line
# that is neither linked to an SO line nor for a sold item is raw material.
#
# Except when the row SAYS it is raw material (custom_procurement_purpose =
# "Raw Material", set by the SO's "Request RM" and carried MR -> PO -> PR):
# that wins over the sold-item test. Without it, an order that sells Fabric
# blue as a plain line AND uses it as BOM raw material (SAL-ORD-2026-00147)
# read its RM receipt as "Stock Arrived (PL Needed) → Create Pick List".
_EVENT_SQL = """
    SELECT 'Material Request' AS doctype, mr.name, mri.sales_order AS sales_order,
           mr.modified AS ts, mr.creation AS created, mr.status, mr.docstatus, mr.owner,
           NULL AS party, NULL AS party_name,
           IF(MAX(CASE WHEN IFNULL(mri.custom_procurement_purpose, '') != 'Raw Material' AND ((mri.sales_order_item IS NOT NULL AND mri.sales_order_item != '')
                          OR EXISTS (SELECT 1 FROM `tabSales Order Item` soi
                                     WHERE soi.parent = mri.sales_order AND soi.item_code = mri.item_code))
                     THEN 1 ELSE 0 END) > 0, 0, 1) AS is_rm_tier, 0 AS is_return
    FROM `tabMaterial Request Item` mri
    JOIN `tabMaterial Request` mr ON mr.name = mri.parent
    WHERE mri.sales_order IS NOT NULL AND mri.sales_order != '' AND mr.docstatus <= 2
    GROUP BY mr.name, mri.sales_order, mr.modified, mr.creation, mr.status, mr.docstatus, mr.owner

    UNION ALL

    SELECT 'Purchase Order', po.name, poi.sales_order,
           po.modified, po.creation, po.status, po.docstatus, po.owner,
           po.supplier, sup.supplier_name,
           IF(MAX(CASE WHEN IFNULL(poi.custom_procurement_purpose, '') != 'Raw Material' AND ((poi.sales_order_item IS NOT NULL AND poi.sales_order_item != '')
                          OR EXISTS (SELECT 1 FROM `tabSales Order Item` soi
                                     WHERE soi.parent = poi.sales_order
                                       AND soi.item_code IN (poi.item_code, IFNULL(poi.fg_item, poi.item_code))))
                     THEN 1 ELSE 0 END) > 0, 0, 1) AS is_rm_tier, 0 AS is_return
    FROM `tabPurchase Order Item` poi
    JOIN `tabPurchase Order` po ON po.name = poi.parent
    LEFT JOIN `tabSupplier` sup ON sup.name = po.supplier
    WHERE poi.sales_order IS NOT NULL AND poi.sales_order != '' AND po.docstatus <= 2
    GROUP BY po.name, poi.sales_order, po.modified, po.creation, po.status, po.docstatus, po.owner, po.supplier, sup.supplier_name

    UNION ALL

    SELECT 'Purchase Receipt', pr.name, pri.sales_order,
           pr.modified, pr.creation, pr.status, pr.docstatus, pr.owner,
           pr.supplier, sup.supplier_name,
           IF(MAX(CASE WHEN IFNULL(pri.custom_procurement_purpose, '') != 'Raw Material' AND ((pri.sales_order_item IS NOT NULL AND pri.sales_order_item != '')
                          OR EXISTS (SELECT 1 FROM `tabSales Order Item` soi
                                     WHERE soi.parent = pri.sales_order AND soi.item_code = pri.item_code))
                     THEN 1 ELSE 0 END) > 0, 0, 1) AS is_rm_tier, MAX(IFNULL(pr.is_return, 0)) AS is_return
    FROM `tabPurchase Receipt Item` pri
    JOIN `tabPurchase Receipt` pr ON pr.name = pri.parent
    LEFT JOIN `tabSupplier` sup ON sup.name = pr.supplier
    WHERE pri.sales_order IS NOT NULL AND pri.sales_order != '' AND pr.docstatus <= 2
    GROUP BY pr.name, pri.sales_order, pr.modified, pr.creation, pr.status, pr.docstatus, pr.owner, pr.supplier, sup.supplier_name

    UNION ALL

    SELECT 'Subcontracting Receipt', scr.name, poi.sales_order,
           scr.modified, scr.creation, scr.status, scr.docstatus, scr.owner,
           scr.supplier, sup.supplier_name,
           IF(MAX(CASE WHEN IFNULL(poi.custom_procurement_purpose, '') != 'Raw Material' AND ((poi.sales_order_item IS NOT NULL AND poi.sales_order_item != '')
                          OR EXISTS (SELECT 1 FROM `tabSales Order Item` soi
                                     WHERE soi.parent = poi.sales_order
                                       AND soi.item_code IN (poi.item_code, IFNULL(poi.fg_item, poi.item_code))))
                     THEN 1 ELSE 0 END) > 0, 0, 1) AS is_rm_tier, MAX(IFNULL(scr.is_return, 0)) AS is_return
    FROM `tabSubcontracting Receipt Item` scri
    JOIN `tabSubcontracting Receipt` scr ON scr.name = scri.parent
    JOIN `tabPurchase Order Item` poi ON poi.name = scri.purchase_order_item
    LEFT JOIN `tabSupplier` sup ON sup.name = scr.supplier
    WHERE poi.sales_order IS NOT NULL AND poi.sales_order != '' AND scr.docstatus <= 2
    GROUP BY scr.name, poi.sales_order, scr.modified, scr.creation, scr.status, scr.docstatus, scr.owner, scr.supplier, sup.supplier_name

    UNION ALL

    -- Subcontracting Orders are tracked through their Purchase Order: the event
    -- carries the PO id, never the SCO id, so nothing in the dashboard links to
    -- a Subcontracting Order. The doctype label keeps the "job work" signal.
    -- Always main-item tier: a subcontract Job Work IS the finished good's own
    -- production step, never a raw-material-only request.
    SELECT 'Job Work (Subcontract)', sco.purchase_order, poi.sales_order,
           sco.modified, sco.creation, sco.status, sco.docstatus, sco.owner,
           sco.supplier, sup.supplier_name, 0 AS is_rm_tier, 0 AS is_return
    FROM `tabSubcontracting Order` sco
    JOIN `tabPurchase Order Item` poi ON poi.parent = sco.purchase_order
    LEFT JOIN `tabSupplier` sup ON sup.name = sco.supplier
    WHERE poi.sales_order IS NOT NULL AND poi.sales_order != '' AND sco.docstatus <= 2
      AND sco.purchase_order IS NOT NULL AND sco.purchase_order != ''
    GROUP BY sco.purchase_order, poi.sales_order, sco.modified, sco.creation, sco.status, sco.docstatus, sco.owner, sco.supplier, sup.supplier_name

    UNION ALL

    SELECT 'Embroidery Work Order', ewo.purchase_order, poi.sales_order,
           ewo.modified, ewo.creation, ewo.status, ewo.docstatus, ewo.owner,
           COALESCE(ewo.full_piece_jobber, ewo.panel_jobber),
           COALESCE(fp.supplier_name, pn.supplier_name), 0 AS is_rm_tier, 0 AS is_return
    FROM `tabEmbroidery Work Order` ewo
    JOIN `tabPurchase Order Item` poi ON poi.parent = ewo.purchase_order
    LEFT JOIN `tabSupplier` fp ON fp.name = ewo.full_piece_jobber
    LEFT JOIN `tabSupplier` pn ON pn.name = ewo.panel_jobber
    WHERE poi.sales_order IS NOT NULL AND poi.sales_order != '' AND ewo.docstatus <= 2
    GROUP BY ewo.purchase_order, poi.sales_order, ewo.modified, ewo.creation, ewo.status, ewo.docstatus, ewo.owner,
             ewo.full_piece_jobber, ewo.panel_jobber, fp.supplier_name, pn.supplier_name

    UNION ALL

    SELECT 'Pick List', pl.name, pli.sales_order,
           pl.modified, pl.creation, pl.status, pl.docstatus, pl.owner,
           pl.customer, cust.customer_name, 0 AS is_rm_tier, 0 AS is_return
    FROM `tabPick List Item` pli
    JOIN `tabPick List` pl ON pl.name = pli.parent
    LEFT JOIN `tabCustomer` cust ON cust.name = pl.customer
    WHERE pli.sales_order IS NOT NULL AND pli.sales_order != '' AND pl.docstatus <= 2
    GROUP BY pl.name, pli.sales_order, pl.modified, pl.creation, pl.status, pl.docstatus, pl.owner, pl.customer, cust.customer_name

    UNION ALL

    SELECT 'Delivery Note', dn.name, dni.against_sales_order,
           dn.modified, dn.creation, dn.status, dn.docstatus, dn.owner,
           dn.customer, cust.customer_name, 0 AS is_rm_tier, MAX(IFNULL(dn.is_return, 0)) AS is_return
    FROM `tabDelivery Note Item` dni
    JOIN `tabDelivery Note` dn ON dn.name = dni.parent
    LEFT JOIN `tabCustomer` cust ON cust.name = dn.customer
    WHERE dni.against_sales_order IS NOT NULL AND dni.against_sales_order != '' AND dn.docstatus <= 2
    GROUP BY dn.name, dni.against_sales_order, dn.modified, dn.creation, dn.status, dn.docstatus, dn.owner, dn.customer, cust.customer_name

    UNION ALL

    SELECT 'Sales Invoice', si.name, sii.sales_order,
           si.modified, si.creation, si.status, si.docstatus, si.owner,
           si.customer, cust.customer_name, 0 AS is_rm_tier, MAX(IFNULL(si.is_return, 0)) AS is_return
    FROM `tabSales Invoice Item` sii
    JOIN `tabSales Invoice` si ON si.name = sii.parent
    LEFT JOIN `tabCustomer` cust ON cust.name = si.customer
    WHERE sii.sales_order IS NOT NULL AND sii.sales_order != '' AND si.docstatus <= 2
    GROUP BY si.name, sii.sales_order, si.modified, si.creation, si.status, si.docstatus, si.owner, si.customer, cust.customer_name

    UNION ALL

    SELECT 'Purchase Invoice', pi.name, poi.sales_order,
           pi.modified, pi.creation, pi.status, pi.docstatus, pi.owner,
           pi.supplier, sup.supplier_name, 0 AS is_rm_tier, MAX(IFNULL(pi.is_return, 0)) AS is_return
    FROM `tabPurchase Invoice Item` pii
    JOIN `tabPurchase Invoice` pi ON pi.name = pii.parent
    JOIN `tabPurchase Order Item` poi ON poi.parent = pii.purchase_order
    LEFT JOIN `tabSupplier` sup ON sup.name = pi.supplier
    WHERE poi.sales_order IS NOT NULL AND poi.sales_order != '' AND pi.docstatus <= 2
    GROUP BY pi.name, poi.sales_order, pi.modified, pi.creation, pi.status, pi.docstatus, pi.owner, pi.supplier, sup.supplier_name

    UNION ALL

    SELECT 'Sales Order' AS doctype, so.name, so.name AS sales_order,
           so.modified AS ts, so.creation AS created, COALESCE(so.workflow_state, so.status) AS status, so.docstatus, so.owner,
           so.customer AS party, so.customer_name AS party_name, 0 AS is_rm_tier, 0 AS is_return
    FROM `tabSales Order` so
    WHERE so.docstatus <= 2

    UNION ALL

    SELECT 'Comment' AS doctype, c.name, c.reference_name AS sales_order,
           c.modified AS ts, c.creation AS created, c.content AS status, 0 AS docstatus, c.owner,
           NULL AS party, NULL AS party_name, 0 AS is_rm_tier, 0 AS is_return
    FROM `tabComment` c
    WHERE c.reference_doctype = 'Sales Order' AND c.comment_type = 'Comment'

    UNION ALL

    -- Embroidery stock transfers (Embroidery Work Orders of work type Stock Transfer) are
    -- warehouse-to-warehouse moves with no Sales Order behind them, so sales_order is NULL here.
    -- They exist in this feed so the Embroidery Transfers tab can notify on its own records; every
    -- consumer has to tolerate a NULL sales_order. Their status reads "Stock Transfer <status>"
    -- so the feed words them as transfers, not as job work.
    SELECT 'Embroidery Work Order' AS doctype, st.name, NULL AS sales_order,
           st.modified AS ts, st.creation AS created, CONCAT('Stock Transfer ', st.status), st.docstatus, st.owner,
           st.full_piece_jobber, st_sup.supplier_name, 0 AS is_rm_tier, 0 AS is_return
    FROM `tabEmbroidery Work Order` st
    LEFT JOIN `tabSupplier` st_sup ON st_sup.name = st.full_piece_jobber
    WHERE st.work_type = 'Stock Transfer'
"""


# Tabs built on Sales Orders; the others (Purchase, Job Work, Stock, Finance, Logistics,
# Pick Lists, Embroidery Transfers) are guarded by their own tab rule, so a user who may
# see one of them but can't read Sales Orders (e.g. Logistics, Purchase Executive) isn't
# refused on the whole page.
SO_TABS = ("approval", "tracker", "billing")


def _reads_so():
    return frappe.has_permission("Sales Order", "read")


# What a scoped Merchandiser User sees of an order, in every Order Flow query that joins the
# Sales Order as `so` and its customer as `cust`.
def _hide_pos(clause):
    """`clause` (a "not a POS document" condition) unless the user switched on
    "Show POS documents" (order_flow_permissions.show_pos_docs); else None."""
    from erp_dacsinc_custom.order_flow_permissions import show_pos_docs

    return None if show_pos_docs() else clause


def _merch_scope_so():
    """The orders a scoped Merchandiser User sees on the Order Flow dashboard: the Sales Orders
    they created or approved as merchandiser (an unassigned customer's order they took: the
    workflow's "Pending Final Approval" comment is theirs — without it the order vanished from
    their view the moment they approved it); with "Show my customers' orders" on (the default,
    order_flow_permissions.show_my_customers) also those of customers assigned to them. Rows with
    no Sales Order stay out."""
    from erp_dacsinc_custom.order_flow_permissions import show_my_customers

    own = ("so.owner = %(merch_scope)s OR EXISTS (SELECT 1 FROM `tabComment` mc"
           " WHERE mc.reference_doctype = 'Sales Order' AND mc.reference_name = so.name"
           " AND mc.comment_type = 'Workflow' AND mc.content = 'Pending Final Approval'"
           " AND mc.owner = %(merch_scope)s)")
    if show_my_customers():
        return f"({own} OR cust.custom_merchandiser_user = %(merch_scope)s)"
    return f"({own})"


def _guard(tab=None):
    """Sales Order read, or — for a tab that isn't about Sales Orders — seeing that tab
    ("*" = any such tab: helpers shared by several of them)."""
    if _reads_so():
        return
    if tab == "*" and any(can_view_tab(t) for t in OF_TABS if t not in SO_TABS):
        return
    if tab and tab != "*" and tab not in SO_TABS and can_view_tab(tab):
        return
    frappe.throw(_("You are not permitted to view Sales Orders."), frappe.PermissionError)


# A Sales Order flagged "Old Record Item Is Disabled" is a superseded/legacy
# record that must never surface anywhere on this dashboard — not the
# tracker, not approvals, not any PO/MR/receipt/invoice row derived from it.
# Every query below joins Sales Order as `so` (or the activity subquery as
# `so2`); this fragment is NULL-tolerant so it never drops a row that simply
# has no Sales Order behind it (e.g. a standalone embroidery transfer).
_NOT_DISABLED_SO = "(so.name IS NULL OR IFNULL(so.custom_old_record_item_is_disabled, 0) = 0)"
_NOT_DISABLED_SO2 = "(so2.name IS NULL OR IFNULL(so2.custom_old_record_item_is_disabled, 0) = 0)"

# Bulk / make-to-stock Sales Orders (custom_is_bulk_order) live only in the Bulk Production tab — they
# never go through the merchandiser / final approval flow, the Sales Tracker, or the billing flow. Their
# only approval is the one-step Bulk Approve transition. NULL-tolerant for the same reason as above.
_NOT_BULK_SO = "(so.name IS NULL OR IFNULL(so.custom_is_bulk_order, 0) = 0)"


def _date_range(days):
    """The page's date filter: "Last N days" (a number) or a custom range sent as
    "YYYY-MM-DD~YYYY-MM-DD". Returns (from_date, to_date); to_date is None for "Last N days"."""
    text = cstr(days).strip()
    if "~" in text:
        start, end = (part.strip() for part in text.split("~", 1))
        start = getdate(start) if start else getdate("2000-01-01")
        end = getdate(end) if end else None
        if end and end < start:
            start, end = end, start
        return start, end
    return getdate(add_days(nowdate(), -abs(int(flt(days) or 120)))), None


def _from_date(days):
    return _date_range(days)[0]


def _to_next(days):
    """Exclusive upper bound for the custom range's last day ("x < to_next" works for date
    and datetime columns alike); far in the future for "Last N days"."""
    end = _date_range(days)[1]
    return add_days(end, 1) if end else "9999-12-31"

def _tf(list_key):
    """This table's own filters from the page: of_tf = {"<tab>.<table>": {field: value}} —
    the controls beside each table's All / Draft / Submitted pills (order_flow.js,
    OF_TABLE_FILTERS). A table not in it has no filters."""
    if not list_key:
        return {}
    cache = getattr(frappe.local, "_of_tf", None)
    if cache is None:
        raw = (frappe.form_dict or {}).get("of_tf")
        try:
            cache = (frappe.parse_json(raw) if isinstance(raw, str) else raw) or {}
        except Exception:
            cache = {}
        if not isinstance(cache, dict):
            cache = {}
        frappe.local._of_tf = cache
    return cache.get(list_key) or {}


def _tf_name(list_key, field):
    return "tf_" + "".join(c if c.isalnum() else "_" for c in f"{list_key}_{field}")


def _tf_param(params, list_key, field, value):
    """A bind-parameter name unique to this table and field (two tables in one request can
    filter the same field to different values)."""
    name = _tf_name(list_key, field)
    params[name] = value
    return name


_TF_LABEL = {"Customer": "customer_name", "Supplier": "supplier_name", "Warehouse": "warehouse_name",
             "Item": "item_name"}


def _filter_options(list_key, pieces, params, fields):
    """The values a table's Customer / Supplier / Warehouse dropdowns offer: the distinct
    parties in that table under all its other filters — its own choice for that field left
    out, so the dropdown keeps listing everyone. `pieces` = [(from_join, conditions)] (more
    than one for a combined list like Receipts); `fields` = {field: (column, doctype)}.
    Returned as {"list": list_key, field: [[value, label], ...]} on the table's data; the page
    collects them (OF_TABLE_FILTERS type 'link' renders a select from them)."""
    out = {"list": list_key}
    for field, (col, doctype) in fields.items():
        mark = _tf_name(list_key, field)
        values = set()
        for from_join, conditions in pieces:
            conds = [c for c in conditions if mark not in c] or ["1 = 1"]
            for (v,) in frappe.db.sql(f"""
                SELECT DISTINCT {col} FROM {from_join}
                WHERE {' AND '.join(conds)} AND IFNULL({col}, '') != '' LIMIT 1000""", params):
                values.add(v)
        label_field = _TF_LABEL.get(doctype)
        labels = dict(frappe.get_all(doctype, filters={"name": ["in", list(values)]},
                                     fields=["name", label_field], as_list=True)) if values and label_field else {}
        for chosen in _tf_values(_tf(list_key).get(field)):
            values.add(chosen)
        out[field] = sorted(([v, labels.get(v) or v] for v in values), key=lambda x: cstr(x[1]).lower())
    return out


# One filter entry can stand for several records that share a name (five suppliers called
# "DAC"): the page shows the name once and sends their ids joined by this.
TF_MULTI_SEP = "||"


def _tf_values(value):
    return [v for v in (x.strip() for x in cstr(value).split(TF_MULTI_SEP)) if v]


def _tf_condition(params, list_key, field, value, sql):
    """`sql` = a column (matched with = / IN) or a full condition with {p} for the bound value
    (OR-ed once per value). Every bind name starts with _tf_name, which _filter_options uses
    to leave this table's own choice out."""
    values = _tf_values(value)
    if not values:
        return None
    names = []
    for i, v in enumerate(values):
        name = _tf_name(list_key, field) + (f"_{i}" if i else "")
        params[name] = v
        names.append(name)
    if "{p}" in sql:
        parts = [sql.replace("{p}", f"%({n})s") for n in names]
        return parts[0] if len(parts) == 1 else "(" + " OR ".join(f"({x})" for x in parts) + ")"
    if len(names) == 1:
        return f"{sql} = %({names[0]})s"
    return f"{sql} IN (" + ", ".join(f"%({n})s" for n in names) + ")"


def _add_party_filter(conditions, params, customer=None, supplier=None, list_key=None):
    """The table's Customer / Supplier filter. `customer` / `supplier` is the column it
    matches, or a full condition with {p} where the bound value goes. A table that names no
    column for a filter, or has no list_key, ignores it."""
    tf = _tf(list_key)
    for field, sql in (("customer", customer), ("supplier", supplier)):
        if not sql:
            continue
        cond = _tf_condition(params, list_key, field, tf.get(field), sql)
        if cond:
            conditions.append(cond)


def _add_choice_filter(conditions, list_key, field, choices):
    """A fixed-option table filter: `choices` maps the option key to its SQL condition."""
    sql = choices.get(cstr(_tf(list_key).get(field)))
    if sql:
        conditions.append(sql)


def _add_value_filter(conditions, params, list_key, field, column, allowed=None):
    """A table filter that matches one column to the chosen value (warehouse, stage…)."""
    value = cstr(_tf(list_key).get(field)).strip()
    if not value or (allowed is not None and value not in allowed):
        return
    cond = _tf_condition(params, list_key, field, value, column)
    if cond:
        conditions.append(cond)



# Per-table Status filter options (field "status" of the table's filters, _tf). Labels on the
# page: OF_STATUS_OPTIONS in order_flow.js.
_LPR_TO_BILL = ("EXISTS (SELECT 1 FROM `tabPurchase Receipt` lpr WHERE lpr.subcontracting_receipt = scr.name "
                "AND lpr.docstatus = 1 AND lpr.status = 'To Bill')")
_STATUS_SQL = {
    "po": {
        "not_received": "po.docstatus = 1 AND IFNULL(po.per_received, 0) <= 0 AND po.status != 'Closed'",
        "partly_received": "po.per_received > 0 AND po.per_received < 100 AND po.status != 'Closed'",
        "fully_received": "po.per_received >= 100",
        "not_billed": "po.docstatus = 1 AND IFNULL(po.per_billed, 0) <= 0 AND po.status != 'Closed'",
        "partly_billed": "po.per_billed > 0 AND po.per_billed < 100 AND po.status != 'Closed'",
        "fully_billed": "po.per_billed >= 100",
        "overdue": ("po.docstatus = 1 AND IFNULL(po.per_received, 0) < 100 AND po.schedule_date < CURDATE() "
                    "AND po.status NOT IN ('Closed', 'Completed')"),
    },
    "pr": {"to_bill": "pr.status = 'To Bill'", "completed": "pr.status IN ('Completed', 'Closed')",
           "returns": "IFNULL(pr.is_return, 0) = 1"},
    "scr": {"to_bill": _LPR_TO_BILL, "completed": f"scr.docstatus = 1 AND NOT {_LPR_TO_BILL}",
            "returns": "IFNULL(scr.is_return, 0) = 1"},
    "mr": {
        "pending": "mr.docstatus = 1 AND IFNULL(mr.per_ordered, 0) <= 0 AND mr.status NOT IN ('Stopped', 'Cancelled')",
        "partly_ordered": "mr.per_ordered > 0 AND mr.per_ordered < 100",
        "ordered": "mr.per_ordered >= 100",
        "partly_received": "mr.per_received > 0 AND mr.per_received < 100",
        "received": "mr.per_received >= 100",
    },
    "ewo": {"not_received": "IFNULL(ewo.per_received, 0) <= 0",
            "partly_received": "ewo.per_received > 0 AND ewo.per_received < 100",
            "fully_received": "ewo.per_received >= 100"},
    "si": {"unpaid": "si.docstatus = 1 AND si.status IN ('Unpaid', 'Unpaid and Discounted')",
           "partly_paid": "si.status IN ('Partly Paid', 'Partly Paid and Discounted')",
           "overdue": "si.status IN ('Overdue', 'Overdue and Discounted')",
           "paid": "si.status = 'Paid'",
           "returns": "(IFNULL(si.is_return, 0) = 1 OR si.status IN ('Return', 'Credit Note Issued'))"},
    "pi": {"unpaid": "pi.docstatus = 1 AND pi.status = 'Unpaid'",
           "partly_paid": "pi.status = 'Partly Paid'",
           "overdue": "pi.status = 'Overdue'",
           "paid": "pi.status = 'Paid'",
           "returns": "(IFNULL(pi.is_return, 0) = 1 OR pi.status IN ('Return', 'Debit Note Issued'))"},
    "pl": {"draft": "pl.status = 'Draft'", "open": "pl.status = 'Open'",
           "partly_delivered": "pl.status = 'Partly Delivered'", "completed": "pl.status = 'Completed'"},
    "logi": {"lr_missing": "IFNULL(si.lr_no, '') = ''",
             "signed_missing": "IFNULL(si.custom_signed_copy, '') = ''",
             "lr_done_signed_missing": "IFNULL(si.lr_no, '') != '' AND IFNULL(si.custom_signed_copy, '') = ''"},
}


def _tri(col, submitted=None):
    """Not / Partly / Fully for a 0–100 percentage column (per_received, per_billed…). "Not"
    includes drafts — nothing has been received / billed against a draft either (the
    All / Draft / Submitted pills narrow it further). `submitted` is kept for callers only."""
    return {"not": f"IFNULL({col}, 0) <= 0", "partly": f"{col} > 0 AND {col} < 100", "fully": f"{col} >= 100"}


def _add_po_filters(conditions, list_key):
    """Purchase / Sub PO table: Received, Billed, Overdue, LR (one dropdown per question)."""
    _add_choice_filter(conditions, list_key, "received", _tri("po.per_received", "po.docstatus"))
    _add_choice_filter(conditions, list_key, "billed", _tri("po.per_billed", "po.docstatus"))
    _add_choice_filter(conditions, list_key, "overdue", {"yes": _STATUS_SQL["po"]["overdue"]})
    # LR Number (po.custom_lr_number) filled vs not yet entered.
    _add_choice_filter(conditions, list_key, "lr", {
        "filled": "IFNULL(po.custom_lr_number, '') != ''",
        "missing": "IFNULL(po.custom_lr_number, '') = ''"})


def _add_status_filter(conditions, list_key, kind):
    """This table's Status filter (_STATUS_SQL[kind])."""
    sql = _STATUS_SQL.get(kind, {}).get(cstr(_tf(list_key).get("status")))
    if sql:
        conditions.append(sql)




def _paged_query(sql, params, page, page_size):
    """
    Run `sql` (a complete SELECT — GROUP BY/UNION/ORDER BY all fine, but no
    trailing LIMIT/OFFSET of its own) paginated, plus a COUNT(*) over the
    same filtered result for an honest total. This is the one place every
    tab's row-cap-to-real-pagination rewrite shares: replaces a hardcoded
    `LIMIT 300` (silently dropping anything past it, with no total anyone
    could see) with a real page + a true count of everything that matches.
    """
    page = max(1, cint(page))
    page_size = cint(page_size) or 100
    offset = (page - 1) * page_size

    total = frappe.db.sql(f"SELECT COUNT(*) FROM ({sql}) _pg_count", params)[0][0]
    rows = frappe.db.sql(
        f"{sql} LIMIT %(_pg_limit)s OFFSET %(_pg_offset)s",
        {**params, "_pg_limit": page_size, "_pg_offset": offset}, as_dict=1,
    )
    return {"rows": rows, "total": total, "page": page, "page_size": page_size}


def _with_docstatus(conditions, column, value):
    """conditions + a docstatus condition when `value` is a real filter-pill
    selection ("draft"/"submitted"); unchanged for "all"/None/anything else,
    so the default keeps mixing Draft and Submitted together exactly like
    every one of these sub-lists did before this filter existed."""
    if value == "draft":
        return conditions + [f"{column} = 0"]
    if value == "submitted":
        return conditions + [f"{column} = 1"]
    return list(conditions)  # always a copy: callers append list-only conditions to it


def _docstatus_pill_counts(pieces, params):
    """Draft/Submitted counts for a sub-list's filter-pill row (All / Draft /
    Submitted), computed by re-running the exact FROM/JOIN/WHERE that
    sub-list's own paginated query already uses — MINUS its own docstatus
    filter — so a pill's count can never disagree with what selecting it
    actually returns, and "Draft" can be hidden client-side when its count
    is 0 instead of showing an always-empty choice.

    `pieces` is one (name_col, docstatus_col, from_join_sql, conditions)
    tuple per doctype folded into the sub-list — more than one for a
    UNIONed list like Receipts (Purchase Receipt + Subcontracting Receipt),
    which must count each document once, not once per doctype.
    """
    selects = [
        f"""(SELECT DISTINCT {name_col} AS _n, {docstatus_col} AS docstatus
             FROM {from_join_sql}
             WHERE {' AND '.join(conditions)})"""
        for name_col, docstatus_col, from_join_sql, conditions in pieces
    ]
    rows = frappe.db.sql(f"""
        SELECT docstatus, COUNT(*) AS cnt
        FROM ({' UNION ALL '.join(selects)}) x
        GROUP BY docstatus
    """, params, as_dict=1)
    counts = {"draft": 0, "submitted": 0}
    for r in rows:
        ds = cint(r.docstatus)
        if ds == 0:
            counts["draft"] = cint(r.cnt)
        elif ds == 1:
            counts["submitted"] = cint(r.cnt)
    return counts


def _attach_creator_names(*row_lists):
    """
    Resolves each row's `owner` (a user id/email) to a display name, as
    `creator_name`, in ONE query across however many row lists are passed —
    the same bulk-fetch-then-map shape _get_primary_contact_names_map already
    uses for contacts, so a page with several sub-tabs (Purchase Flow's POs +
    MRs + Receipts + Bills, say) doesn't run one User lookup per sub-list.

    Mutates each row in place; safe to call with any mix of populated, empty
    or None lists — every tab's page calls this once, unconditionally, right
    before returning.
    """
    owners = {r["owner"] for rows in row_lists for r in (rows or []) if r.get("owner")}
    if not owners:
        return

    name_map = {
        u.name: u.full_name for u in frappe.db.sql("""
            SELECT name, full_name FROM `tabUser` WHERE name IN %(owners)s
        """, {"owners": tuple(owners)}, as_dict=True)
    }
    for rows in row_lists:
        for r in (rows or []):
            if r.get("owner"):
                # Falls back to the raw id — a deleted/renamed User must never
                # make the row's creator disappear entirely.
                r["creator_name"] = name_map.get(r["owner"]) or r["owner"]


# --------------------------------------------------------------------------
# Event importance & per-user relevance
#
# _EVENT_SQL fires a row for every touch on every linked document — including
# the `modified` bump each save makes — which is far more than an operator can
# read. The helpers below decide which rows are real milestones ("important")
# and which of them the logged-in user actually has to act on.
# --------------------------------------------------------------------------

# Milestone wording per doctype, used once the document is submitted.
# Events whose `name` is NOT a document of the event's own doctype. The
# job-work and embroidery events are keyed by the PURCHASE ORDER that raised
# them (see _EVENT_SQL — they select ewo.purchase_order / the PO behind the
# SCO, deliberately, because that is what the user manages the job from). Any
# link built from such an event must therefore route to a Purchase Order, not
# to the doctype named in the milestone wording.
_EVENT_LINK_DOCTYPE = {
    "Embroidery Work Order": "Purchase Order",
    "Job Work (Subcontract)": "Purchase Order",
}

_SUBMITTED_LABELS = {
    "Material Request": "Material Request submitted",
    "Purchase Order": "Purchase Order placed",
    "Job Work (Subcontract)": "Job Work sent to vendor",
    "Embroidery Work Order": "Embroidery work started",
    "Purchase Receipt": "Stock received",
    "Subcontracting Receipt": "Subcontract goods received",
    "Pick List": "Pick List submitted",
    "Delivery Note": "Dispatched (Delivery Note submitted)",
    "Sales Invoice": "Invoiced — Delivered",
    "Purchase Invoice": "Supplier bill booked",
}

# A return document by its doctype, and what its submit means.
_RETURN_NAMES = {
    "Delivery Note": "Sales Return", "Sales Invoice": "Credit Note", "Purchase Receipt": "Purchase Return",
    "Subcontracting Receipt": "Subcontract Return", "Purchase Invoice": "Debit Note",
}
_RETURN_SUBMITTED_LABELS = {
    "Delivery Note": "Goods returned by customer (Sales Return)",
    "Sales Invoice": "Credit Note issued to customer",
    "Purchase Receipt": "Goods returned to supplier (Purchase Return)",
    "Subcontracting Receipt": "Goods returned to jobber",
    "Purchase Invoice": "Debit Note issued to supplier",
}


def _plain_text(html):
    if not html:
        return ""
    return re.sub(r"\s+", " ", re.sub(r"<[^>]*>", " ", str(html))).strip()


# The dashboard's notification tabs. Only the names live here — which doctypes
# each tab shows is the page's business (see OF_TAB_FILTERS in order_flow.js).
# The dashboard's tab set now lives in order_flow_permissions.OF_TABS, which
# also drives the per-tab role gating — kept as one list so the two can never
# drift apart.
_ACTIVITY_TABS = OF_TABS


def _seen_key(tab, doctype, name, docstatus=None, status=None):
    """
    Identity of one *notification*, not of the document behind it.

    Two things are folded into the key on purpose:

    `tab`, because one event surfaces on several tabs — a Purchase Order shows
    up under both Purchase and the Tracker — and clearing it where you work
    should not silently clear it for the colleague working the other tab.

    the document's state, because keying purely on doctype:name makes "seen"
    stick to the document for the rest of its life: mark the draft Purchase
    Order seen (or hit "Mark all seen" once) and its submission, and later its
    cancellation, are born already-seen and never notify again.

    Seen marks are stored per session user (a DefaultValue row parented to that
    user), so one user clearing a notification never affects another's.
    """
    return f"{tab}|{doctype}:{name}:{cint(docstatus)}:{_plain_text(status)[:80]}"


_SEEN_DEFKEY = "dac_seen_notifications"

# One event can hold a key per tab, so this sits well above the number of
# notifications a user actually works through.
_SEEN_MAX = 6000


def _load_seen_dict():
    """This user's seen marks. Keys predating the tab|... format are dropped."""
    import json
    val_str = frappe.db.get_value(
        "DefaultValue", {"parent": frappe.session.user, "defkey": _SEEN_DEFKEY}, "defvalue")
    if not val_str:
        return {}
    try:
        stored = json.loads(val_str)
    except Exception:
        return {}
    # Legacy "doctype:name" keys can never match a tab-scoped lookup again, so
    # they are dead weight — drop them the next time this user is written.
    return {k: v for k, v in stored.items() if "|" in k}


def _save_seen_dict(seen_dict):
    import json
    if len(seen_dict) > _SEEN_MAX:
        for k in list(seen_dict.keys())[:-_SEEN_MAX]:
            seen_dict.pop(k, None)

    val_json = json.dumps(seen_dict)
    name = frappe.db.get_value(
        "DefaultValue", {"parent": frappe.session.user, "defkey": _SEEN_DEFKEY}, "name")
    if name:
        frappe.db.set_value("DefaultValue", name, "defvalue", val_json)
    else:
        frappe.get_doc({
            "doctype": "DefaultValue",
            "parent": frappe.session.user,
            "parenttype": "User",
            "parentfield": "defaults",
            "defkey": _SEEN_DEFKEY,
            "defvalue": val_json,
        }).insert(ignore_permissions=True)
    frappe.db.commit()


def _comment_importance(content):
    """(is_important, plain text) for a Sales Order comment.

    Every comment on a Sales Order is a real, human-authored action and must
    notify — it is never a routine re-save the way a plain draft "save" is.
    """
    text = _plain_text(content)
    return True, text


def _event_importance(ev):
    """
    (is_important, short label) for one event row.

    Important means a document was created, submitted or cancelled, an
    approval decision was taken, or a comment was left. The one exception is a
    plain Sales Order draft with no live approval state — that is a routine
    re-save, not activity worth a notification.
    """
    dt = ev.get("doctype")
    ds = cint(ev.get("docstatus"))
    status = str(ev.get("status") or "")
    st = status.lower()

    if dt == "Comment":
        important, text = _comment_importance(status)
        return important, (text[:160] or "Comment")

    if dt == "Embroidery Work Order" and st.startswith("stock transfer"):
        # an Embroidery Transfer (see _EVENT_SQL): sent / received back, not job work
        if ds == 2:
            return True, "Embroidery transfer cancelled — stock put back"
        if "completed" in st or "receiv" in st:
            return True, "Embroidery transfer received back"
        return True, "Plain stock sent to embroidery"

    # Returns (is_return, see _EVENT_SQL): their own wording, never "Invoiced" / "Dispatched".
    if cint(ev.get("is_return")) and dt in _RETURN_NAMES:
        name = _RETURN_NAMES[dt]
        if ds == 2:
            return True, f"{name} cancelled"
        if ds == 1:
            return True, _RETURN_SUBMITTED_LABELS[dt]
        return True, f"{name} created (Draft)"

    if dt == "Sales Order":
        if ds == 2:
            return True, "Sales Order cancelled"
        if ds == 1:
            # `status` here is the workflow state, which sits at "Approved" for
            # the rest of a submitted order's life. so_status is the fulfilment
            # status that actually keeps moving.
            fulfilment = str(ev.get("so_status") or "").lower()
            if fulfilment == "completed":
                return True, "Order completed"
            if fulfilment == "closed":
                return True, "Order closed"
            if fulfilment == "on hold":
                return True, "Order on hold"
            if fulfilment == "to bill":
                return True, "Delivered — to be invoiced"
            if fulfilment == "to deliver":
                return True, "Invoiced — to be delivered"
            return True, "Sales Order approved"
        # Creating the order is itself the milestone the Approval tab exists
        # to show — it must notify the moment it happens, not only once it
        # reaches a specific approval state. This mirrors the generic
        # doctype fallback below ("{dt} created (Draft)"): the row is keyed
        # by document name, so this same event is superseded in place once
        # the order is actually submitted for approval, not duplicated.
        return True, status or "Draft"

    if ds == 2:
        return True, f"{dt} cancelled"

    if ds == 1:
        label = _SUBMITTED_LABELS.get(dt, f"{dt} submitted")
        # Compare the whole status, never a substring: "Unpaid" contains "paid"
        # and "Partially Ordered" contains "ordered", so `in` silently inverts
        # the meaning of the milestone.
        if dt in ("Sales Invoice", "Purchase Invoice"):
            if st == "paid":
                label = f"{dt} paid"
            elif st in ("partly paid", "partly paid and discounted"):
                label = f"{dt} part-paid"
            elif st in ("overdue", "overdue and discounted"):
                label = f"{dt} overdue"
        elif dt == "Purchase Order":
            if st == "completed":
                label = "Purchase Order completed"
            elif st == "closed":
                label = "Purchase Order closed"
            elif st == "to bill":
                label = "Purchase Order fully received"
            elif st == "on hold":
                label = "Purchase Order on hold"
        elif dt == "Material Request":
            if st == "stopped":
                label = "Material Request stopped"
            elif st == "partially ordered":
                label = "Material Request partly ordered"
            elif st == "ordered":
                label = "Material Request fully ordered"
            elif st == "received":
                label = "Material Request received"
        return True, label

    # Draft — created but not yet submitted. Still a real, human-initiated
    # action (raising an MR, opening a PO) that the relevant tab should
    # surface; it simply gets superseded by this same document's own
    # "submitted"/"cancelled" milestone once that happens.
    return True, f"{dt} created (Draft)"


def is_merchandiser_user(user=None):
    """
    True only for someone who actually owns customer relationships.

    A bare `"Merchandiser User" in frappe.get_roles()` is NOT this test.
    Administrator implicitly holds every role in the system, so that check
    passes for admins too, and a System Manager is an operator rather than a
    merchandiser. Both must answer False here.

    This gates who may become a Customer's `custom_merchandiser_user`. Getting
    it wrong is not cosmetic: that field drives the Customer and Sales Order
    permission rules, so writing an admin into it silently narrows the customer
    to that admin. Anything that assigns merchandiser ownership must use this.
    """
    roles = frappe.get_roles(user or frappe.session.user)
    return (
        "Merchandiser User" in roles
        and "System Manager" not in roles
        and "Administrator" not in roles
    )


def is_scoped_merchandiser_for_doctype(doctype, user=None):
    """
    True if `user` is scoped to their own customers for `doctype`: they hold
    Merchandiser User and are not an admin.

    This used to exempt anyone who ALSO held another role granting read on
    the doctype, so a "broader operational" role would keep company-wide
    visibility. In practice that exemption cancelled the scoping for
    essentially every real merchandiser: the roles a merchandiser must hold
    to do the job at all — Sales User, DAC CRM, and even the peer role
    Junior Merchandiser — all grant Sales Order / Customer read, so holding
    any of them switched scoping off. Confirmed live: the one merchandiser
    on this site with a working role set saw all 28 Sales Orders, while the
    four with no extra role saw none.

    The reason that exemption existed — a merchandiser being denied a Sales
    Order they created themselves, for a customer assigned to someone else —
    is now handled directly by the callers, which allow `owner = user`
    alongside the customer check rather than dropping the scoping wholesale.

    Mirrors order_flow_permissions.is_scoped_to_own_customers.
    """
    if not is_merchandiser_user(user):
        return False
    # Admin/override roles keep the whole picture — support and
    # administration cannot work blind. Everyone else holding Merchandiser
    # User is scoped to their own customers plus what they raised
    # themselves, per the callers below.
    return not is_admin(user or frappe.session.user)


def claim_customer_merchandiser(customer, user=None):
    """
    Give an unowned Customer to `user` as its merchandiser, if that is allowed.

    Two guards, both deliberate:
      * only a real merchandiser may claim (see is_merchandiser_user) — an admin
        approving an order must never become the customer's merchandiser;
      * an existing merchandiser is never overwritten, so approving someone
        else's customer does not steal it from them.

    Returns True only when the field was actually written.
    """
    user = user or frappe.session.user
    if not customer or not is_merchandiser_user(user):
        return False
    if frappe.db.get_value("Customer", customer, "custom_merchandiser_user"):
        return False
    frappe.db.set_value("Customer", customer, "custom_merchandiser_user", user)
    return True


def _user_context():
    """Everything the relevance rules need about the session user, read once."""
    roles = frappe.get_roles()
    user = frappe.session.user
    is_admin = "System Manager" in roles or user == "Administrator"

    final_users = []
    try:
        settings = frappe.get_cached_doc("Admin Settings")
        final_users = [d.user for d in (settings.get("sales_order_final_approval") or []) if d.user]
    except Exception:
        frappe.log_error(title="Order Flow: could not read final approvers",
                         message=frappe.get_traceback())

    return {
        "user": user,
        "is_admin": is_admin,
        "is_merchandiser": "Merchandiser User" in roles,
        # Operations Manager: the merchandiser step of every customer's orders (ops_manager.py)
        "is_ops_manager": "Operations Manager" in roles and not is_admin,
        "is_final_approver": bool(is_admin or user in final_users),
    }


def _event_relevance(ev, ctx):
    """
    Whether — and why — this event belongs to the session user.

    for_me         the user is responsible for this order
    is_own_action  the user performed it themselves, so it is not news to them
    action_needed  the order is parked waiting on this user
    """
    user = ctx["user"]
    own = 1 if ev.get("owner") == user else 0
    merch = ev.get("so_merchandiser")
    ws = ev.get("so_workflow_state") or ""
    dt = ev.get("doctype")

    reasons = []
    action = 0

    if merch and merch == user:
        reasons.append(_("You are the merchandiser for this customer"))
    if ev.get("so_owner") == user:
        reasons.append(_("You created this Sales Order"))
    if dt == "Comment" and f'data-id="{user}"' in str(ev.get("status") or ""):
        reasons.insert(0, _("You were mentioned in this comment"))
        action = 1

    if dt == "Sales Order" and cint(ev.get("docstatus")) == 0:
        if ws == "Pending Final Approval" and ctx["is_final_approver"]:
            reasons.insert(0, _("Waiting for your final approval"))
            action = 1
        elif ws in ("Pending Merchandiser Approval", "Draft", "") and (
                (ctx["is_merchandiser"] and (not merch or merch == user))
                or (ws == "Pending Merchandiser Approval" and ctx.get("is_ops_manager"))):
            reasons.insert(0, _("Waiting for your merchandiser approval"))
            action = 1
        elif ws == "Rejected" and (ev.get("so_owner") == user or (merch and merch == user)):
            reasons.insert(0, _("Rejected — needs your correction"))
            action = 1

    # "for_me" is about ownership of the order (I'm the merchandiser / creator /
    # approver), not about who happened to click submit. A merchandiser running
    # a customer end-to-end still needs their own past actions to count as their
    # own orders — is_own_action only mutes the styling, it never drops the row
    # from "for me", or a single-operator account would see an empty stream.
    for_me = 1 if reasons else 0

    return {
        "for_me": for_me,
        "is_own_action": own,
        "action_needed": action,
        "relevance_reason": reasons[0] if reasons else "",
    }


# NOTE: merchandiser scoping applies to the SO Approvals tab (handled inline in
# get_pending_approvals()) and to the Sales Tracker tab (handled inline in
# get_sales_tracker(), via order_flow_permissions.is_scoped_to_own_customers)
# — a user whose ONLY reason for tracker access is Merchandiser User sees only
# their own customers' orders there, since that role's job is per-customer,
# not company-wide. Someone who ALSO holds a broader tracker-granting role
# (Production Manager, Accounts Executive, ...) keeps the full picture.
# Purchase Flow, Job Work & Embroidery, and Accounts remain intentionally
# unscoped regardless of role combination.


# --------------------------------------------------------------------------
# Tab 1 — Sales Order tracker + activity
# --------------------------------------------------------------------------

# Sales Orders matching the days/scope/search/merchandiser/approval_stage
# filters can, in principle, be unbounded — this ceiling is the same
# "explicit, surfaced cap instead of a silent one" pattern used throughout
# this app's other large-data work (see custom_script.py's scalability
# pass): pagination itself has no upper bound, but the one thing that
# CANNOT be pushed into SQL here is `stage_filter` (it depends on
# _compute_stage_info, business logic this app has hardened multiple times
# and does not want reimplemented a second time as a WHERE clause), so the
# candidate set that gets enriched+staged before that filter applies is
# capped here. 5,000 is far above any real "orders active in the last N
# days" count; if it's ever hit, `truncated` tells the caller so the UI can
# say so instead of silently dropping rows.
_TRACKER_ROW_CEILING = 5000


def _get_tracker_rows(days=120, search=None, scope="open", merchandiser=None, approval_stage=None, tab="tracker", industry=None,
                      order_category=None, with_filter_options=False, names=None):
    """
    Sales Orders ordered by most recent downstream activity, each enriched
    with doc-flow counts and `stage` (via _compute_stage_info) — the full
    matching set, unpaginated and not yet filtered by stage. Shared by
    get_sales_tracker (which paginates and applies stage_filter on top),
    get_summary (which counts across every stage without paginating), and
    get_billing_flow (which reuses this same query for its own tab), so
    none of them can ever compute different figures for the same filters.

    `tab` decides WHICH tab's own of_tab_<tab>_roles config the merchandiser
    scoping check below is keyed off — it defaults to "tracker" for the
    Sales Tracker's own callers, but get_billing_flow passes tab="billing"
    so a merchandiser's billing-tab visibility is governed by
    of_tab_billing_roles, not silently inherited from of_tab_tracker_roles
    (those two lists can differ — someone with Merchandiser User + Accounts
    Executive might be scoped for one tab's purposes but not the other's).

    Returns {"rows": [...], "truncated": bool} — see _TRACKER_ROW_CEILING.

    `names` (so_stage.py) computes exactly those Sales Orders, any date, draft or
    submitted, with no tab filter or user scoping — the stage stored on the order
    must not depend on who saved the document that changed it.
    """
    from_date = _from_date(days)

    if approval_stage in ("Draft", "Pending Merchandiser Approval", "Pending Final Approval", "Rejected"):
        conditions = ["so.docstatus = 0", "so.transaction_date >= %(from_date)s AND so.transaction_date < %(to_next)s"]
    elif approval_stage:
        conditions = ["so.docstatus = 1", "so.transaction_date >= %(from_date)s AND so.transaction_date < %(to_next)s"]
    else:
        # Sales Tracker shows only approved/submitted Sales Orders — drafts and
        # pending-approval orders belong in the SO Approvals tab.
        conditions = ["so.docstatus = 1", "so.transaction_date >= %(from_date)s AND so.transaction_date < %(to_next)s"]
    conditions.append(_NOT_DISABLED_SO)
    conditions.append(_NOT_BULK_SO)   # bulk orders live only in the Bulk Production tab
    params = {"from_date": from_date, "to_next": _to_next(days)}
    list_key = "tracker.so" if tab == "tracker" else tab   # the table's own filters (_tf)
    _add_party_filter(conditions, params, customer="so.customer", list_key=list_key)
    _add_choice_filter(conditions, list_key, "delivery", {
        "not": "IFNULL(so.per_delivered, 0) <= 0",
        "partly": "so.per_delivered > 0 AND so.per_delivered < 100",
        "fully": "so.per_delivered >= 100",
    })

    if approval_stage:
        if approval_stage == "Draft":
            conditions.append("(so.workflow_state = 'Draft' OR so.workflow_state IS NULL OR so.workflow_state = '')")
        else:
            conditions.append("so.workflow_state = %(approval_stage)s")
            params["approval_stage"] = approval_stage

    if scope == "open":
        conditions.append("so.status NOT IN ('Closed', 'Completed', 'Cancelled')")
    
    if scope == "mine":
        conditions.append("so.owner = %(me)s")
        params["me"] = frappe.session.user

    _search_or_item(conditions, params, search,
                    "so.name LIKE {k} OR so.customer_name LIKE {k} OR so.customer LIKE {k} OR so.po_no LIKE {k}",
                    "Sales Order", "so", "customer")

    # An explicit "view as this merchandiser" pick from the tracker's own
    # filter dropdown — distinct from is_scoped_to_own_customers below, which
    # forces a plain Merchandiser User to their own customers regardless of
    # this argument. Only an admin/final-approver can even see this dropdown
    # (see update_merchandiser_visibility in order_flow.js), so the two never
    # fight over the same condition.
    if merchandiser:
        conditions.append("cust.custom_merchandiser_user = %(merchandiser)s")
        params["merchandiser"] = merchandiser

    if industry:
        conditions.append("cust.industry = %(industry)s")
        params["industry"] = industry

    if order_category:
        conditions.append("so.custom_order_category = %(order_category)s")
        params["order_category"] = order_category

    # A user whose ONLY reason for seeing this tab is Merchandiser User (no
    # other tracker-granting role held) uses it to answer "where is MY order",
    # not to browse the whole company's order book — scope to the customers
    # assigned to them. Someone who ALSO holds a broader role (Production
    # Manager, Accounts Executive, ...) keeps the full, unscoped picture, since
    # that role's own reason for tracker access is company-wide visibility.
    # See is_scoped_to_own_customers's docstring — this is the same function
    # get_order_flow_permissions() uses for tracker_scoped_to_own_customers,
    # so the client's button-hiding can never disagree with what rows the
    # server actually returns.
    if is_scoped_to_own_customers(tab):
        conditions.append(_merch_scope_so())
        params["merch_scope"] = frappe.session.user

    if names:
        conditions, params = ["so.docstatus < 2", "so.name IN %(only)s"], {"only": tuple(names)}

    filter_options = _filter_options(
        list_key, [("`tabSales Order` so LEFT JOIN `tabCustomer` cust ON cust.name = so.customer", conditions)],
        params, {"customer": ("so.customer", "Customer")}) if with_filter_options else None

    total_matching = frappe.db.sql(f"""
        SELECT COUNT(*) FROM `tabSales Order` so
        LEFT JOIN `tabCustomer` cust ON cust.name = so.customer
        WHERE {' AND '.join(conditions)}
    """, params)[0][0]
    truncated = total_matching > _TRACKER_ROW_CEILING
    if truncated:
        frappe.log_error(
            title="Order Flow: tracker row ceiling hit",
            message=f"{total_matching} orders matched (days={days}, scope={scope}, "
                    f"search={search!r}, merchandiser={merchandiser!r}, approval_stage={approval_stage!r}); "
                    f"truncated to {_TRACKER_ROW_CEILING}.",
        )

    orders = frappe.db.sql(f"""
        SELECT so.name, so.customer, so.customer_name, so.transaction_date, so.delivery_date,
               so.status, so.grand_total, so.currency, so.per_delivered, so.per_billed,
               so.owner, so.modified, so.skip_delivery_note, so.docstatus,
               so.po_no, so.po_date, so.custom_order_category, cust.industry,
               cust.custom_merchandiser_user, mu.full_name AS custom_merchandiser_name
        FROM `tabSales Order` so
        LEFT JOIN `tabCustomer` cust ON cust.name = so.customer
        LEFT JOIN `tabUser` mu ON mu.name = cust.custom_merchandiser_user
        WHERE {' AND '.join(conditions)}
        ORDER BY so.transaction_date DESC
        LIMIT %(ceiling)s
    """, {**params, "ceiling": _TRACKER_ROW_CEILING}, as_dict=1)

    if not orders:
        return {"rows": [], "truncated": truncated, "filter_options": filter_options}

    names = [o.name for o in orders]
    by_name = {o.name: o for o in orders}
    for o in orders:
        o["counts"] = {}
        o["pick_lists"] = []
        o["draft_pick_lists"] = []
        o["submitted_pick_lists"] = []
        o["pos"] = []
        o["open_pos"] = []
        o["receipts"] = []
        o["draft_receipts"] = []
        o["submitted_receipts"] = []
        o["mrs"] = []
        o["jobworks"] = []
        o["embroidery_orders"] = []
        o["invoices"] = []
        o["draft_invoices"] = []
        o["delivery_notes"] = []
        o["draft_delivery_notes"] = []
        o["returns"] = []   # Sales Returns / Credit Notes / Purchase Returns … against this order (chip only)
        # Raw-material-tier procurement (an MR/PO/Receipt for a BOM component,
        # not the SO's own sold item) — tracked separately so it can be shown
        # as its own pipeline without ever driving the main stage/action below.
        # See is_rm_tier in _EVENT_SQL: true only when every item on that
        # document has no sales_order_item, i.e. it was never mapped from a
        # Sales Order Item row (so_make_rm_material_request never sets it;
        # the standard "Raise MR from SO" / subcontract-PO flows always do).
        o["rm_ready_for_sco"] = False
        o["rm_ready_fg_qty"] = 0.0
        o["rm_ready_items"] = []
        o["rm_counts"] = {}
        o["rm_mrs"] = []
        o["rm_pos"] = []
        o["rm_open_pos"] = []
        o["rm_receipts"] = []
        # Submitted Sales Invoices carrying "Update Stock". On a Direct Bill
        # order the goods leave on the invoice, so these — not Delivery Notes —
        # are the documents that delivered the order.
        o["stock_invoices"] = []
        o["last_event"] = None
        o["last_event_on"] = None
        o["last_event_doc"] = None
        o["last_event_doc_doctype"] = None
        o["last_event_label"] = None
        o["last_event_important"] = 0
        o["_minor_event"] = None

    # Which invoices actually moved stock. ERPNext posts the delivery straight
    # from a Sales Invoice when "Update Stock" is ticked (it maintains
    # delivered_qty / per_delivered exactly as a Delivery Note would), so on a
    # Direct Bill order these are the delivering documents and there is no DN to
    # point at.
    for r in frappe.db.sql("""
        SELECT DISTINCT sii.sales_order, si.name
        FROM `tabSales Invoice Item` sii
        JOIN `tabSales Invoice` si ON si.name = sii.parent
        WHERE si.docstatus = 1 AND IFNULL(si.update_stock, 0) = 1 AND IFNULL(si.is_return, 0) = 0
          AND sii.sales_order IN %(names)s
    """, {"names": tuple(names)}, as_dict=1):
        row = by_name.get(r.sales_order)
        if row and r.name not in row["stock_invoices"]:
            row["stock_invoices"].append(r.name)

    # Whether this order's own items are made-to-order (a bom_no on the Sales
    # Order Item, produced via Subcontract PO) or plain trade items (bought
    # via a Material Request) — the "Newly Created" fallback stage below needs
    # this to word its action correctly. A Sales Order full of BOM items has
    # no Material Request step at all in this company's flow (see the
    # per-item widget's own so_buy_btn: is_bom_item always routes to
    # "Subcontract PO", never "Material Request"), so defaulting every such
    # order's first action to "Raise MR from SO" was simply wrong for it.
    for r in frappe.db.sql("""
        SELECT parent AS sales_order, COUNT(*) AS item_count,
               SUM(CASE WHEN bom_no IS NOT NULL AND bom_no != '' THEN 1 ELSE 0 END) AS bom_item_count
        FROM `tabSales Order Item`
        WHERE parent IN %(names)s
        GROUP BY parent
    """, {"names": tuple(names)}, as_dict=1):
        row = by_name.get(r.sales_order)
        if not row:
            continue
        item_count = cint(r.item_count)
        bom_item_count = cint(r.bom_item_count)
        row["has_bom_items"] = bom_item_count > 0
        row["all_bom_items"] = item_count > 0 and bom_item_count == item_count

    # Ordered-vs-received quantity on this order's own linked Purchase Order
    # rows (FG tier only — sales_order_item is only ever set by the
    # SO-linked buy flow, never the RM-tier one). A submitted Purchase
    # Receipt existing at all used to be read as "stock has arrived, go
    # make a Pick List" — true, but silent about a PO raised for more than
    # what's been received so far (e.g. a 600-qty PO with only 300 received):
    # the balance still sitting on order needs to stay visible, not vanish
    # the moment the first partial receipt lands.
    for r in frappe.db.sql("""
        SELECT poi.sales_order AS sales_order,
               SUM(poi.qty) AS ordered_qty,
               SUM(poi.received_qty) AS received_qty
        FROM `tabPurchase Order Item` poi
        JOIN `tabPurchase Order` po ON po.name = poi.parent
        WHERE poi.sales_order IN %(names)s
          AND po.docstatus = 1
          AND poi.sales_order_item IS NOT NULL AND poi.sales_order_item != ''
        GROUP BY poi.sales_order
    """, {"names": tuple(names)}, as_dict=1):
        row = by_name.get(r.sales_order)
        if not row:
            continue
        row["po_ordered_qty"] = flt(r.ordered_qty)
        row["po_received_qty"] = flt(r.received_qty)

    # "What's left to do, overall" — the same three zones the Sales Order's
    # own Item Stock & Action Plan widget already shows per-line
    # (generate_stock_overview_table's so_summary), aggregated here across
    # every line of the order in one cheap query so the tracker table can
    # show a whole-order checklist without opening that widget. Deliberately
    # uses ONLY Sales Order Item's own fields (qty/delivered_qty/picked_qty/
    # billed_amt/rate) — no live stock/PO lookup — since this runs for every
    # row on the page, not just one expanded order; "shortfall" here means
    # "not yet delivered or picked", not "confirmed out of stock", but is
    # still a meaningful signal of what's outstanding.
    for r in frappe.db.sql("""
        SELECT
            parent AS sales_order,
            SUM(qty) AS ordered_qty,
            SUM(GREATEST(0, delivered_qty - IF(rate > 0, billed_amt / rate, 0))) AS needs_invoice_qty,
            SUM(GREATEST(0, LEAST(qty, picked_qty) - delivered_qty)) AS ready_to_ship_qty,
            -- Not yet delivered, not on a submitted pick, and not on a DRAFT
            -- Pick List either ("Pending — Not Picked Yet"). Draft picks only
            -- move soi.picked_qty on submit, so they are added back here.
            SUM(GREATEST(0, qty - GREATEST(delivered_qty, LEAST(qty, picked_qty))
                             - IFNULL(dp.draft_qty, 0))) AS shortfall_qty
        FROM `tabSales Order Item` soi
        LEFT JOIN (
            SELECT pli.sales_order_item, SUM(pli.qty) AS draft_qty
            FROM `tabPick List Item` pli
            JOIN `tabPick List` pl ON pl.name = pli.parent AND pl.docstatus = 0
            WHERE pli.sales_order IN %(names)s
            GROUP BY pli.sales_order_item
        ) dp ON dp.sales_order_item = soi.name
        WHERE soi.parent IN %(names)s
        GROUP BY soi.parent
    """, {"names": tuple(names)}, as_dict=1):
        row = by_name.get(r.sales_order)
        if not row:
            continue
        row["ordered_qty"] = flt(r.ordered_qty)
        row["needs_invoice_qty"] = flt(r.needs_invoice_qty)
        row["ready_to_ship_qty"] = flt(r.ready_to_ship_qty)
        row["shortfall_qty"] = flt(r.shortfall_qty)

    # Goods delivered and then RETURNED (a submitted Sales Return / is_return Delivery Note). ERPNext
    # nets these back out of delivered_qty, so a fully-delivered order whose goods all came back reads
    # per_delivered = 0 and would be re-shown as needing a pick / delivery. Counting the returned qty as
    # "was shipped" lets the stage treat it as fulfilled-and-returned, not fresh. Only orders that
    # actually have a Sales Return are touched; everything else keeps returned_qty 0.
    for r in frappe.db.sql("""
        SELECT dni.against_sales_order AS sales_order, SUM(ABS(dni.qty)) AS returned_qty
        FROM `tabDelivery Note Item` dni
        JOIN `tabDelivery Note` dn ON dn.name = dni.parent
        WHERE dn.docstatus = 1 AND IFNULL(dn.is_return, 0) = 1 AND dni.against_sales_order IN %(names)s
        GROUP BY dni.against_sales_order
    """, {"names": tuple(names)}, as_dict=1):
        row = by_name.get(r.sales_order)
        if row:
            row["returned_qty"] = flt(r.returned_qty)

    # "Raw material has arrived — a Subcontract PO can be raised now."
    rm_pools = {}   # what it read, for the stages below
    for so_name, info in _rm_ready_for_sco(names, rm_pools).items():
        row = by_name.get(so_name)
        if not row:
            continue
        # `items` now carries every pending BOM line, blocked ones included,
        # so the badge has to key off how many are actually raisable.
        #
        # Raisable, NOT fully-covered: an order whose material covers 5 of a
        # 10-unit line can have a Subcontract PO raised for those 5 right
        # now, and that IS the order's most important next action — keying
        # this off ready_count hid exactly that order from the "RM Ready —
        # Make SCO PO" stage while its own row offered the button.
        if not info.get("raisable_count"):
            continue
        row["rm_ready_for_sco"] = True
        row["rm_ready_fg_qty"] = info["raisable_qty"]
        row["rm_ready_items"] = [i for i in info["items"] if flt(i.get("ready_qty")) > 0.001]

    # Roll every linked document up to its Sales Order in one pass.
    events = frappe.db.sql(f"""
        SELECT sales_order, doctype, name, ts, status, docstatus, is_rm_tier, is_return
        FROM ({_EVENT_SQL}) ev
        WHERE ev.sales_order IN %(names)s
        ORDER BY ts DESC
    """, {"names": tuple(names)}, as_dict=1)

    ewo_pos = list({ev.name for ev in events if ev.doctype == "Embroidery Work Order" and ev.name})
    pos_with_open_ewo = set(frappe.db.sql_list(f"""
        SELECT DISTINCT ewo.purchase_order FROM `tabEmbroidery Work Order` ewo
        WHERE ewo.docstatus = 1 AND ewo.purchase_order IN %(pos)s AND {_EWO_OPEN_SQL}
    """, {"pos": tuple(ewo_pos)})) if ewo_pos else set()

    for ev in events:
        row = by_name.get(ev.sales_order)
        if not row:
            continue
        dt = ev.doctype
        ds = ev.docstatus
        # True only for a Material Request / Purchase Order / Receipt raised for
        # a BOM raw material (see is_rm_tier in _EVENT_SQL) — never for the SO's
        # own sold item. Kept out of row["counts"]/mrs/pos/receipts entirely so
        # it can never reach _compute_stage_info and flip the order's main
        # Current Stage / Action Required; it is rolled up into the rm_* lists
        # below instead, for its own "RM Pipeline" indicator on the tracker row.
        is_rm = bool(ev.get("is_rm_tier")) and dt in (
            "Material Request", "Purchase Order", "Purchase Receipt", "Subcontracting Receipt")

        # A return (Sales Return DN, Credit Note, Purchase / Subcontract Return, Debit Note) carries
        # the order's links but is not progress: listed for its own chip, never counted as a
        # delivery / invoice / receipt, never a stage — it still shows as last activity, labelled.
        if cint(ev.get("is_return")):
            if ds != 2:
                ret = {"name": ev.name, "doctype": dt, "docstatus": ds, "label": _RETURN_NAMES.get(dt, dt)}
                if ret not in row["returns"]:
                    row["returns"].append(ret)
        # A cancelled document is not live progress — it must still surface as
        # the order's last activity (below) but must never count toward doc-flow
        # tallies or stage computation, or a cancelled PO/MR/Receipt would make
        # an order look further along than it actually is.
        elif ds != 2:
            if is_rm:
                row["rm_counts"][dt] = row["rm_counts"].get(dt, 0) + 1
            else:
                row["counts"][dt] = row["counts"].get(dt, 0) + 1

            if dt == "Pick List":
                if ev.name not in row["pick_lists"]:
                    row["pick_lists"].append(ev.name)
                if ds == 0:
                    if ev.name not in row["draft_pick_lists"]:
                        row["draft_pick_lists"].append(ev.name)
                elif ds == 1:
                    if ev.name not in row["submitted_pick_lists"]:
                        row["submitted_pick_lists"].append(ev.name)
            elif dt == "Purchase Order":
                if is_rm:
                    if ev.name not in row["rm_pos"]:
                        row["rm_pos"].append(ev.name)
                    if ds == 1 and ev.name not in row["rm_open_pos"]:
                        row["rm_open_pos"].append(ev.name)
                else:
                    if ev.name not in row["pos"]:
                        row["pos"].append(ev.name)
                    if ds == 1 and ev.name not in row["open_pos"]:
                        row["open_pos"].append(ev.name)
            elif dt in ("Purchase Receipt", "Subcontracting Receipt"):
                receipt_obj = {"name": ev.name, "doctype": ev.doctype}
                if is_rm:
                    if receipt_obj not in row["rm_receipts"]:
                        row["rm_receipts"].append(receipt_obj)
                    # RM-tier receipts only ever feed the separate RM Pipeline
                    # indicator, never stage computation — draft/submitted
                    # distinction is irrelevant there, so it isn't tracked.
                else:
                    if receipt_obj not in row["receipts"]:
                        row["receipts"].append(receipt_obj)
                    # A draft Receipt has posted nothing to the stock ledger yet —
                    # only a submitted one actually brings stock in. Tracked
                    # separately so _compute_stage_info never calls stock
                    # "Arrived" off a document that hasn't moved anything.
                    if ds == 1:
                        if receipt_obj not in row["submitted_receipts"]:
                            row["submitted_receipts"].append(receipt_obj)
                    elif ds == 0:
                        if receipt_obj not in row["draft_receipts"]:
                            row["draft_receipts"].append(receipt_obj)
            elif dt == "Material Request":
                if is_rm:
                    if ev.name not in row["rm_mrs"]:
                        row["rm_mrs"].append(ev.name)
                else:
                    if ev.name not in row["mrs"]:
                        row["mrs"].append(ev.name)
            elif dt == "Job Work (Subcontract)":
                # ev.name is the Purchase Order, not the Subcontracting Order.
                job_obj = {"name": ev.name, "doctype": "Purchase Order"}
                if job_obj not in row["jobworks"]:
                    row["jobworks"].append(job_obj)
            elif dt == "Embroidery Work Order":
                # ev.name is the Purchase Order, not the Embroidery Work Order.
                # Only a PO with an embroidery job still open puts the order
                # in the Embroidery stage — a finished one is history.
                job_obj = {"name": ev.name, "doctype": "Purchase Order"}
                if ev.name in pos_with_open_ewo:
                    if job_obj not in row["embroidery_orders"]:
                        row["embroidery_orders"].append(job_obj)
                    if job_obj not in row["jobworks"]:
                        row["jobworks"].append(job_obj)
            elif dt == "Sales Invoice":
                if ev.name not in row["invoices"]:
                    row["invoices"].append(ev.name)
                if ds == 0 and ev.name not in row["draft_invoices"]:
                    row["draft_invoices"].append(ev.name)
            elif dt == "Delivery Note":
                if ev.name not in row["delivery_notes"]:
                    row["delivery_notes"].append(ev.name)
                # A saved-but-unsubmitted Delivery Challan means the goods are
                # packed for this order but have not left: the Delivery column
                # says "To Be Dispatched" for exactly this state, rather than
                # falling back to whatever pick/stage label applied before it
                # was raised. per_delivered only moves on submit, so nothing
                # else on the row can tell that the DC exists yet.
                if ds == 0 and ev.name not in row["draft_delivery_notes"]:
                    row["draft_delivery_notes"].append(ev.name)

        # "Last Activity" is a milestone column, not a change log: events arrive
        # newest first, so the first important one is the one worth showing. A
        # minor event is kept only as a fallback for orders that have none yet.
        # The event's own status is the workflow state; _event_importance needs
        # the order's fulfilment status to label a submitted order correctly.
        if dt == "Sales Order":
            ev["so_status"] = row.get("status")
        important, label = _event_importance(ev)
        if important:
            if not row["last_event_on"]:
                row["last_event_on"] = ev.ts
                row["last_event"] = dt
                row["last_event_doc"] = ev.name
                row["last_event_doc_doctype"] = _EVENT_LINK_DOCTYPE.get(dt, dt)
                row["last_event_label"] = label
                row["last_event_important"] = 1
        elif not row["_minor_event"]:
            row["_minor_event"] = {"ts": ev.ts, "doctype": dt, "name": ev.name, "label": label,
                                   "link_doctype": _EVENT_LINK_DOCTYPE.get(dt, dt)}

    for o in orders:
        minor = o.pop("_minor_event", None)
        if not o["last_event_on"] and minor:
            o["last_event_on"] = minor["ts"]
            o["last_event"] = minor["doctype"]
            o["last_event_doc"] = minor["name"]
            o["last_event_doc_doctype"] = minor.get("link_doctype") or minor["doctype"]
            o["last_event_label"] = minor["label"]
            o["last_event_important"] = 0

    # Embroidery Work Orders sent straight from the order's own stock (see
    # so_embroidery) have no Purchase Order, so _EVENT_SQL — which reaches
    # an EWO's order through its PO — never sees them. Added here as the
    # EWO itself: they count in the Document Flow's Job column, and one
    # still out at the jobber puts the order in the Embroidery stage.
    for r in frappe.db.sql("""
        SELECT ewo.saels_order_id AS sales_order, ewo.name,
               SUM(GREATEST(c.ordered_qty - IFNULL(c.received_qty, 0), 0)) AS pending
        FROM `tabEmbroidery Work Order` ewo
        JOIN `tabEmbroidery Work Order Item` c ON c.parent = ewo.name
        WHERE ewo.docstatus = 1 AND IFNULL(ewo.purchase_order, '') = ''
          AND ewo.saels_order_id IN %(names)s
        GROUP BY ewo.saels_order_id, ewo.name
        ORDER BY ewo.creation DESC
    """, {"names": tuple(names)}, as_dict=1):
        row = by_name.get(r.sales_order)
        if not row:
            continue
        job_obj = {"name": r.name, "doctype": "Embroidery Work Order"}
        row["counts"]["Embroidery Work Order"] = row["counts"].get("Embroidery Work Order", 0) + 1
        # Only a trip still out drives the stage ("Embroidery"); a finished
        # one is history — it must not keep the order "In Job Work".
        if flt(r.pending) > 0.001:
            row["embroidery_orders"].append(job_obj)
            row["jobworks"].append(job_obj)

    # Orders with fresh activity first; then by order date.
    orders.sort(key=lambda r: (r.get("last_event_on") or r.get("modified") or ""), reverse=True)

    # What the stages below need of every order is asked once for all of them, not order by order.
    # (Not for the few orders of so_stage.py, on every save: usually none of them needs it.)
    if len(names) > 5:
        # the orders that can come down to the raw-material check (_has_bom_rm_shortage): nothing open on them
        fresh = [o.name for o in orders if not (o["mrs"] or o["pos"] or o["draft_pick_lists"] or o["receipts"])]
        frappe.local._of_facts = _load_order_facts(names, fresh)
        frappe.local._of_rm_pools = rm_pools
    try:
        for o in orders:
            o["stage"] = _compute_stage_info(o)
    finally:
        frappe.local._of_facts = frappe.local._of_rm_pools = None

    for o in orders:
        # A completed order (including "Delivered & Returned") must not still carry any leftover "to do"
        # qty that a Sales Return pulled out of delivered_qty — those goods WERE shipped and then came
        # back, so there is nothing left to make / ship / source. Clear the RM-ready action AND the
        # ready-to-ship / shortfall indicators, so Action Required shows only "Completed".
        if o["stage"].get("stage_key") in ("completed", "on_hold"):
            o["rm_ready_for_sco"] = False
            o["rm_ready_fg_qty"] = 0.0
            o["rm_ready_items"] = []
            o["ready_to_ship_qty"] = 0.0
            o["shortfall_qty"] = 0.0

    return {"rows": orders, "truncated": truncated, "filter_options": filter_options}


@frappe.whitelist()
def get_sales_tracker(days=120, search=None, scope="open", stage_filter=None, merchandiser=None,
                       approval_stage=None, page=1, page_size=100, so_page=1, so_page_size=100,
                       mr_page=1, mr_page_size=100, industry=None, order_category=None, mr_docstatus=None,
                       ewo_fp_page=1, ewo_fp_page_size=100, ewo_pn_page=1, ewo_pn_page_size=100,
                       ewo_fp_docstatus=None, ewo_pn_docstatus=None, bulk_closed=0):
    """
    Paginated view over _get_tracker_rows, with `stage_filter` applied in
    Python (stage is a computed field, not a column — see
    _compute_stage_info) before slicing to the requested page. `total` is
    the count AFTER stage_filter, matching what the pagination bar shows.
    Also fetches material_requests for the Material Request subtab, and
    ewo_fp / ewo_pn for the Embroidery - FP / Embroidery - Panel subtabs
    (the same lists the Job Work tab shows, via _ewo_lists, but scoped by
    this tab's merchandiser rule).
    """
    # Without Sales Order read, can_view_tab lets a user in only for Material Requests.
    reads_so = _reads_so()
    _guard_tab("tracker")
    # Same restriction get_summary applies to its counts: an order sitting in
    # "need_to_bill" / "ready_to_deliver" is exactly what the "billing" tab
    # (Pending DN/SI) shows, so a user without of_tab_billing_roles access
    # must not see those orders here either — otherwise Tracker would leak
    # everything the billing tab exists to restrict.
    billing_visible = (can_view_tab("billing") or is_scoped_to_own_customers("tracker")
                       or is_ops_manager())
    # ...except a Merchandiser User, whose tracker holds only their own orders anyway: they
    # follow those orders through every stage (Ready for Delivery, Need to Bill) without
    # being given the Pending DN/SI tab, which lists everyone's. An Operations Manager follows
    # every order the same way (stage counts only — no invoice amounts, no Pending DN/SI tab).
    # Completed orders are excluded at the SQL level under scope="open" (see
    # _get_tracker_rows) — force scope to "all" so clicking the "Completed"
    # stage tile can actually find them, same override get_summary already
    # applies for its own always-count-every-stage needs.
    effective_scope = "all" if stage_filter == "completed" else scope
    full = _get_tracker_rows(days=days, search=search, scope=effective_scope,
                              merchandiser=merchandiser, approval_stage=approval_stage,
                              industry=industry, order_category=order_category,
                              with_filter_options=True) if reads_so else {"rows": [], "truncated": False}
    rows = full["rows"]
    # The stage cards' counts come with the list, from the same rows (get_summary would work them out again).
    summary = _count_stages(rows, scope, billing_visible) if reads_so and effective_scope == scope else None
    if effective_scope == "open":  # ERPNext may still say "To Deliver" (delivered and returned): finished all the same
        rows = [o for o in rows if o.get("stage", {}).get("stage_key") != "completed"]
    if not billing_visible:
        rows = [o for o in rows if o.get("stage", {}).get("stage_key") not in ("need_to_bill", "ready_to_deliver")]
    if stage_filter and stage_filter != "all":
        if stage_filter == "overdue":
            rows = [o for o in rows if o.get("is_overdue")]
        elif stage_filter in _FLAG_FILTERS:
            # Filters backed by a per-row boolean, not by stage_key. A stage is
            # exclusive (a row has exactly one); these are parallel signals that
            # can be true alongside any stage, so matching them against
            # stage_key would always return nothing.
            rows = [o for o in rows if o.get(stage_filter)]
        else:
            rows = [o for o in rows if o.get("stage", {}).get("stage_key") == stage_filter]

    total = len(rows)
    effective_page = max(1, cint(so_page or page))
    effective_page_size = cint(so_page_size or page_size) or 100
    start = (effective_page - 1) * effective_page_size
    page_rows = rows[start:start + effective_page_size]

    # Bulk-fetched only for the page actually being returned, not the full
    # (possibly thousands-long, pre-pagination) `rows` list above.
    contact_map = _get_primary_contact_names_map([o.get("customer") for o in page_rows])
    for o in page_rows:
        o["contact_person_name"] = contact_map.get(o.get("customer"), "")
    _attach_tracker_insights(page_rows)

    mr_conditions = ["mr.docstatus < 2", "mr.transaction_date >= %(from_date)s AND mr.transaction_date < %(to_next)s", _NOT_DISABLED_SO]
    mr_params = {"from_date": _from_date(days), "to_next": _to_next(days)}
    _add_party_filter(mr_conditions, mr_params, customer="so.customer", list_key="tracker.mr")
    _add_choice_filter(mr_conditions, "tracker.mr", "type", {
        "purchase": "mr.material_request_type = 'Purchase'",
        "transfer": "mr.material_request_type = 'Material Transfer'",
    })
    _add_choice_filter(mr_conditions, "tracker.mr", "ordered", _tri("mr.per_ordered", "mr.docstatus"))
    _add_choice_filter(mr_conditions, "tracker.mr", "received", _tri("mr.per_received", "mr.docstatus"))
    if scope == "open":
        mr_conditions.append("mr.status NOT IN ('Received', 'Stopped', 'Cancelled')")
        mr_conditions.append("(mri.sales_order IS NULL OR mri.sales_order = '' OR so.status NOT IN ('Closed', 'Completed', 'Cancelled'))")
    elif scope == "mine":
        mr_conditions.append("mr.owner = %(me)s")
        mr_params["me"] = frappe.session.user

    if search:
        for idx, word in enumerate(search.strip().split()):
            param_key = f"q_{idx}"
            mr_conditions.append(f"(mr.name LIKE %({param_key})s OR mri.sales_order LIKE %({param_key})s OR mri.item_code LIKE %({param_key})s)")
            mr_params[param_key] = f"%{word}%"

    if is_scoped_to_own_customers("tracker"):
        mr_params["merch_scope"] = frappe.session.user
        mr_conditions.append(_merch_scope_so())

    # POS logins: the same Material Requests as their list (pos_scope.material_request_query).
    from erp_dacsinc_custom.pos_scope import material_request_query
    pos_mr = material_request_query()
    if pos_mr:
        mr_conditions.append(pos_mr.replace("`tabMaterial Request`", "mr"))
    if (c := _hide_pos("IFNULL(mr.custom_is_pos_request, 0) = 0")):
        mr_conditions.append(c)  # stores' stock requests only with "Show POS documents"

    _mr_from_join = """`tabMaterial Request Item` mri
        JOIN `tabMaterial Request` mr ON mr.name = mri.parent
        LEFT JOIN `tabSales Order` so ON so.name = mri.sales_order
        LEFT JOIN `tabCustomer` cust ON cust.name = so.customer"""
    mr_docstatus_counts = _docstatus_pill_counts(
        [("mr.name", "mr.docstatus", _mr_from_join, mr_conditions)], mr_params)
    mr_list_conditions = _with_docstatus(mr_conditions, "mr.docstatus", mr_docstatus)

    material_requests = _paged_query(f"""
        SELECT mr.name, mr.transaction_date, mr.schedule_date, mr.material_request_type,
               mr.status, mr.docstatus, mr.per_ordered, mr.per_received, mr.owner,
               GROUP_CONCAT(DISTINCT mri.sales_order ORDER BY mri.sales_order SEPARATOR ', ') AS sales_orders,
               GROUP_CONCAT(DISTINCT so.customer_name ORDER BY so.customer_name SEPARATOR ', ') AS so_customer_names,
               COUNT(DISTINCT mri.item_code) AS item_count,
               SUM(mri.qty) AS qty, SUM(mri.ordered_qty) AS ordered_qty,
               SUM(mri.received_qty) AS received_qty
        FROM {_mr_from_join}
        WHERE {' AND '.join(mr_list_conditions)}
        GROUP BY mr.name, mr.transaction_date, mr.schedule_date, mr.material_request_type,
                 mr.status, mr.docstatus, mr.per_ordered, mr.per_received, mr.owner
        ORDER BY mr.transaction_date DESC
    """, mr_params, mr_page, mr_page_size)
    material_requests["docstatus_counts"] = mr_docstatus_counts
    material_requests["filter_options"] = _filter_options(
        "tracker.mr", [(_mr_from_join, mr_conditions)], mr_params, {"customer": ("so.customer", "Customer")})

    ewo = _ewo_lists(days=days, search=search, scope=scope, scope_tab="tracker",
                     fp_page=ewo_fp_page, fp_page_size=ewo_fp_page_size,
                     pn_page=ewo_pn_page, pn_page_size=ewo_pn_page_size,
                     fp_docstatus=ewo_fp_docstatus, pn_docstatus=ewo_pn_docstatus)

    _attach_creator_names(page_rows, material_requests["rows"], ewo["ewo_fp"]["rows"], ewo["ewo_pn"]["rows"])

    # Bulk / make-to-stock orders — their own Sales-Tracker sub-tab (full production tracking), keyed on the
    # customer's Bulk Production flag (mirrored to the order as custom_is_bulk_order). These orders are kept
    # out of every OTHER list/count here (_NOT_BULK_SO); this sub-tab is the one place they surface.
    # Closed ones only when its own Status filter asks for them (Closed / All), or with All orders.
    from erp_dacsinc_custom import bulk_order
    bulk = bulk_order.get_bulk_orders(days=days, scope=scope, search=search, include_closed=bulk_closed)

    return {
        "rows": page_rows,
        "total": total,
        "page": effective_page,
        "page_size": effective_page_size,
        "truncated": full["truncated"],
        "summary": summary,
        "filter_options": full.get("filter_options"),
        "material_requests": material_requests,
        "ewo_fp": ewo["ewo_fp"],
        "ewo_pn": ewo["ewo_pn"],
        "bulk": bulk,
    }


def _fmt_qty(qty):
    qty = flt(qty)
    return str(int(qty)) if qty == int(qty) else str(qty)


# Stage filters that are really per-row booleans (see get_sales_tracker).
_FLAG_FILTERS = ("rm_ready_for_sco",)


def _multi_so_consumption_weights(rows, rm_codes):
    """
    {(item_code, sco): {sales_order: weight}} — for raw material sent to a
    Subcontracting Order whose Purchase Order spans several Sales Orders,
    how much of that item each spanned order's OWN finished-good lines on
    the SAME Purchase Order actually call for, so `_rm_stock_pools` can
    apportion the physical qty that left the shelf for their shared job by
    real, causal need rather than a guess.

    `rows` is [{"item_code", "sco"}, ...] — only the (item, sco) pairs that
    actually need a weight (i.e. already known to span several orders); a
    weight is 0 (and so contributes nothing) for a spanned order whose own
    lines on that Purchase Order don't call for this item at all.

    Every finished-good line is read against the SAME `bom_no` the Sales
    Order Item itself carries — the one authoritative BOM reference every
    other RM check in this app reuses (`check_bom_raw_materials_in_stock`,
    `_rm_ready_for_sco`), not a BOM re-derived from the Item's current
    default, which could silently disagree with what that order actually
    built against.
    """
    if not rows:
        return {}
    scos = tuple({r["sco"] for r in rows})

    po_rows = frappe.db.sql("""
        SELECT sco.name AS sco, poi.sales_order,
               IFNULL(NULLIF(poi.fg_item, ''), poi.item_code) AS fg_item,
               IFNULL(poi.fg_item_qty, poi.qty) AS fg_item_qty
        FROM `tabSubcontracting Order` sco
        JOIN `tabPurchase Order Item` poi ON poi.parent = sco.purchase_order
        WHERE sco.name IN %(scos)s AND IFNULL(poi.sales_order, '') != ''
    """, {"scos": scos}, as_dict=True)
    if not po_rows:
        return {}

    bom_by_line = {}
    for so_name, fg_item in {(r.sales_order, r.fg_item) for r in po_rows}:
        bom_by_line[(so_name, fg_item)] = frappe.db.get_value(
            "Sales Order Item", {"parent": so_name, "item_code": fg_item}, "bom_no")

    qty_per_fg_by_bom = {}  # bom_no -> {item_code: qty_per_fg}
    for bom_no in {b for b in bom_by_line.values() if b}:
        try:
            bom_doc = frappe.get_doc("BOM", bom_no)
        except frappe.DoesNotExistError:
            qty_per_fg_by_bom[bom_no] = {}
            continue
        batch_qty = flt(bom_doc.quantity) or 1.0
        qty_per_fg_by_bom[bom_no] = {
            bi.item_code: flt(bi.stock_qty if bi.stock_qty else bi.qty) / batch_qty
            for bi in bom_doc.items
        }

    weights = defaultdict(lambda: defaultdict(float))
    for r in po_rows:
        per_fg = qty_per_fg_by_bom.get(bom_by_line.get((r.sales_order, r.fg_item))) or {}
        for item_code in rm_codes:
            qty_per_fg = per_fg.get(item_code)
            if qty_per_fg:
                weights[(item_code, r.sco)][r.sales_order] += flt(r.fg_item_qty) * qty_per_fg
    return weights


def _rm_stock_pools(rm_codes, warehouse):
    """
    Split each raw material's physical stock into who actually has a claim on
    it, instead of reading tabBin as one shared pool:

        {item_code: {"physical", "picked", "free", "earmarked": {so: qty}}}

    Raw material bought against a Sales Order belongs to THAT order until its
    own subcontracting consumes it. Reading the Bin total instead is what lets
    one order's fabric quietly go out on another order's Subcontract PO, and
    then lets the SPO prompt offer the same fabric to both — confirmed live on
    Fabric blue, where 62 units had been consumed by orders that never bought
    them (SO-00116 over by 40, 00131 by 20, 00130 by 2).

      earmarked[so]  bought as RM against that SO, minus what that SO's own
                     subcontracting already sent out. Surplus only; an order
                     that has over-consumed earmarks nothing, and its debt
                     shows up as a smaller `free` — which is the truth.
      picked         physically picked on a submitted Pick List for a line
                     that has not shipped: staged for a delivery, so not
                     available to anyone as raw material.
      free           what is left — bought against no order, plus anything
                     the arithmetic cannot attribute. Shareable.

    Anchored to tabBin rather than summed from movements, so it always
    reconciles with physical stock even when a movement is missing a link:
    `free` absorbs the difference, and goes negative when stock is
    over-committed, which is a signal worth seeing rather than an error.

    Attribution follows Stock Entry -> Subcontracting Order -> Purchase Order
    -> sales_order. A Subcontracting Order whose PO spans SEVERAL Sales
    Orders apportions that consumption across them by each order's own
    bought (earmarked) share of the same raw material — never a single
    guessed "whichever row came back first", which would silently move
    another order's earmark. See the apportionment comment further down for
    why leaving it unattributed instead (the previous behaviour) was worse:
    it let every spanned order's earmark keep reading full long after the
    shelf emptied for their shared job.
    """
    if not rm_codes:
        return {}
    codes = tuple(rm_codes)

    physical = {}
    for r in frappe.db.sql("""
        SELECT item_code, SUM(actual_qty) AS qty FROM `tabBin`
        WHERE item_code IN %(codes)s AND warehouse = %(wh)s GROUP BY item_code
    """, {"codes": codes, "wh": warehouse}, as_dict=True):
        physical[r.item_code] = flt(r.qty)

    # Bought as RAW MATERIAL against a specific order. The test is whether the
    # receipt line is tied to a SOLD line of that same item — not the blunter
    # "is this item sold anywhere on that order", which breaks exactly where
    # it matters most: an order that both SELLS an item and CONSUMES it as raw
    # material. Confirmed live on SAL-ORD-2026-00131, which sells Fabric blue
    # (line 9ps7h09n9q, 13 bought against it) and also needs Fabric blue for
    # its BOM items (18 bought with no sales_order_item at all). The blunt
    # test called all 31 "for sale" and left that order no raw material to
    # subcontract with, so every one of its BOM lines read "not ready".
    bought = defaultdict(lambda: defaultdict(float))
    for r in frappe.db.sql("""
        SELECT pri.item_code, pri.sales_order, SUM(pri.qty) AS qty
        FROM `tabPurchase Receipt Item` pri
        JOIN `tabPurchase Receipt` pr ON pr.name = pri.parent
        WHERE pri.item_code IN %(codes)s AND pr.docstatus = 1
          AND IFNULL(pri.sales_order, '') != ''
          AND (
                -- Explicit wins: Procurement Purpose says what this line is
                -- for, so nothing has to be deduced (see procurement_purpose.py).
                pri.custom_procurement_purpose = 'Raw Material'
                OR (
                    IFNULL(pri.custom_procurement_purpose, '') = ''
                    AND NOT EXISTS (SELECT 1 FROM `tabSales Order Item` soi
                                    WHERE soi.name = pri.sales_order_item
                                      AND soi.item_code = pri.item_code)
                )
              )
        GROUP BY pri.item_code, pri.sales_order
    """, {"codes": codes}, as_dict=True):
        bought[r.item_code][r.sales_order] += flt(r.qty)

    sco_so = {}
    for r in frappe.db.sql("""
        SELECT sco.name AS sco, poi.sales_order
        FROM `tabSubcontracting Order` sco
        JOIN `tabPurchase Order Item` poi ON poi.parent = sco.purchase_order
        WHERE IFNULL(poi.sales_order, '') != ''
        GROUP BY sco.name, poi.sales_order
    """, as_dict=True):
        sco_so.setdefault(r.sco, set()).add(r.sales_order)

    raw_consumption_rows = frappe.db.sql("""
        SELECT sed.item_code, se.subcontracting_order AS sco, SUM(sed.qty) AS qty
        FROM `tabStock Entry Detail` sed
        JOIN `tabStock Entry` se ON se.name = sed.parent
        WHERE sed.item_code IN %(codes)s AND se.docstatus = 1
          AND se.purpose = 'Send to Subcontractor'
          AND IFNULL(se.subcontracting_order, '') != ''
        GROUP BY sed.item_code, se.subcontracting_order
    """, {"codes": codes}, as_dict=True)

    # A Subcontracting Order whose PO spans SEVERAL Sales Orders used to
    # leave this consumption unattributed entirely — safer than crediting the
    # wrong single order, but it meant NONE of the spanned orders' earmarks
    # ever went down for material that had, in physical fact, already left
    # the warehouse on their behalf. `earmarked` (and every "Covered" reading
    # built on it — the RM Pipeline, the Subcontract PO checks) stayed high
    # long after the shelf emptied. Confirmed live on `fabric red`:
    # SC-ORD-2026-00020 (spanning SO-00143/144/145) sent 19 units to the
    # jobber for Item 2 with BOM lines of 10 (SO-00144) and 9 (SO-00145) —
    # none of it ever subtracted, so SO-00144's earmark still read a full 10
    # while only 6 units existed anywhere in the warehouse for every order
    # combined.
    #
    # Apportioned instead by each spanned order's own CAUSAL share — how
    # much of this raw material its OWN finished-good lines on that same
    # Purchase Order actually call for, exploded through the same BOM
    # reference (the Sales Order Item's own `bom_no`) every other RM check
    # in this app uses. Matches this fabric red example exactly: 10/19 to
    # SO-00144, 9/19 to SO-00145, 0 to SO-00143 (whose only line there is
    # Beige T Shirt, whose BOM has no fabric red at all).
    multi_so_rows = [r for r in raw_consumption_rows if len(sco_so.get(r.sco) or ()) > 1]
    bom_weights = _multi_so_consumption_weights(multi_so_rows, codes) if multi_so_rows else {}

    consumed = defaultdict(lambda: defaultdict(float))
    for r in raw_consumption_rows:
        orders = sco_so.get(r.sco) or set()
        if not orders:
            continue
        if len(orders) == 1:
            consumed[r.item_code][next(iter(orders))] += flt(r.qty)
            continue
        weights = dict(bom_weights.get((r.item_code, r.sco)) or {})
        total_weight = sum(weights.values())
        if total_weight <= 0.001:
            # No spanned order's own finished-good lines call for this raw
            # material at all (an item outside every BOM this PO carries —
            # a manual addition, most likely) — fall back to each order's
            # own bought (earmarked) share of it, same reasoning as above
            # one level up; an order that bought none of it absorbs none of
            # the consumption either way.
            weights = {so: flt(bought[r.item_code].get(so, 0)) for so in orders}
            total_weight = sum(weights.values())
        for so in orders:
            share = (weights.get(so, 0) / total_weight) if total_weight > 0.001 else (1.0 / len(orders))
            consumed[r.item_code][so] += flt(r.qty) * share

    # Stock a Pick List holds for a delivery — DRAFT ones included, at their
    # allocated qty, the same held-qty rule _get_global_pick_reservations and
    # the Item Stock widget use (submitted: picked − delivered; draft:
    # stock_qty; Completed/Cancelled Pick Lists hold nothing). Counting only
    # submitted ones left a draft's stock looking free as raw material: an
    # item both sold and consumed by a BOM (fabric red) was sent to a jobber
    # off the very units a draft Pick List had allocated for its sold line,
    # and that Pick List then refused to submit — "stock not available"
    # (confirmed live: STO-PICK-2026-00101, 10 fabric red for SO-00141, 1
    # left after SC-ORD-2026-00021's transfer). Picked stock is never
    # offered as raw material, not even with the "belongs to another order"
    # confirm — `on_shelf` everywhere is physical − picked.
    picked = defaultdict(float)
    picked_docs = defaultdict(dict)
    for r in frappe.db.sql("""
        SELECT pli.item_code, pl.name AS pick_list,
               SUM(CASE WHEN pl.docstatus = 1
                        THEN GREATEST(IFNULL(pli.picked_qty, 0) - IFNULL(pli.delivered_qty, 0), 0)
                        ELSE IFNULL(pli.stock_qty, 0) END) AS qty
        FROM `tabPick List Item` pli
        JOIN `tabPick List` pl ON pl.name = pli.parent
        WHERE pli.item_code IN %(codes)s AND pl.docstatus < 2
          AND pl.status NOT IN ('Completed', 'Cancelled')
          AND pli.warehouse = %(wh)s
        GROUP BY pli.item_code, pl.name
    """, {"codes": codes, "wh": warehouse}, as_dict=True):
        if flt(r.qty) > 0.001:
            picked[r.item_code] += flt(r.qty)
            picked_docs[r.item_code][r.pick_list] = flt(r.qty, 3)

    # Stock owed to CUSTOMERS. A raw material is very often also something this
    # company sells, and a unit promised on a Sales Order line cannot also be
    # consumed by a BOM. Without this the material bought expressly to sell
    # landed in `free` and was offered straight back as raw material —
    # confirmed live on Fabric blue: 63 units bought against sold lines and 131
    # units of undelivered sell commitment, all of it being counted as
    # available to subcontract with. Already-picked qty is excluded because
    # `picked` above counts it, so the two cannot double-subtract.
    sell_demand = {}
    for r in frappe.db.sql("""
        SELECT soi.item_code,
               SUM(GREATEST(0, soi.qty - IFNULL(soi.delivered_qty, 0)
                               - IFNULL(soi.picked_qty, 0) - IFNULL(dp.qty, 0))) AS qty
        FROM `tabSales Order Item` soi
        JOIN `tabSales Order` so ON so.name = soi.parent
        -- soi.picked_qty only moves on Pick List SUBMIT; a draft's qty is
        -- already in `picked` above, so it comes off here too.
        LEFT JOIN (
            SELECT pli.sales_order_item, SUM(IFNULL(pli.stock_qty, 0)) AS qty
            FROM `tabPick List Item` pli
            JOIN `tabPick List` pl ON pl.name = pli.parent
            WHERE pl.docstatus = 0 AND pl.status != 'Cancelled'
              AND IFNULL(pli.sales_order_item, '') != ''
            GROUP BY pli.sales_order_item
        ) dp ON dp.sales_order_item = soi.name
        WHERE soi.item_code IN %(codes)s AND so.docstatus = 1
          AND so.status NOT IN ('Closed', 'Completed', 'Cancelled')
        GROUP BY soi.item_code
    """, {"codes": codes}, as_dict=True):
        sell_demand[r.item_code] = flt(r.qty)

    raw_earmarks = {}
    for code in rm_codes:
        earmarked = {}
        for so, qty in bought[code].items():
            surplus = flt(qty) - flt(consumed[code].get(so, 0))
            if surplus > 0.001:
                earmarked[so] = flt(surplus, 3)
        raw_earmarks[code] = earmarked
    priority = _earmark_priority({so for e in raw_earmarks.values() for so in e})

    pools = {}
    for code in rm_codes:
        on_paper = raw_earmarks[code]
        phys = flt(physical.get(code, 0))
        held = flt(picked.get(code, 0))
        owed = flt(sell_demand.get(code, 0))
        # An earmark is "bought for this order, minus what this order's own
        # subcontracting already sent out" — arithmetic on documents, not a
        # reservation ERPNext enforces. Anything else that takes this
        # material off the shelf (a sale of it as a finished item, a stock
        # reconciliation, a transfer, wastage) lowers `physical` but no
        # order's earmark. Left as-is, several orders are then each told the
        # same few units are theirs: confirmed live on `fabric red`, 6 units
        # on the shelf against earmarks of 6 (SO-00122) + 10 (SO-00133) +
        # 5 (SO-00141). All three read "Covered"; the first Subcontract PO
        # to actually send material to the jobber would take the lot and
        # the others would hit ERPNext's own "insufficient stock".
        #
        # So earmarks are honoured only up to what is physically here and
        # not already picked for a delivery, earliest-due order first — the
        # same priority _rm_ready_for_sco gives competing candidates. A
        # trimmed order keeps its paper figure in `earmarked_on_paper`, so
        # the RM Pipeline can say why its share went down.
        earmarked = _fit_earmarks_to_stock(on_paper, max(0.0, phys - held), priority)
        pools[code] = {
            "physical": phys,
            "picked": held,
            "picked_docs": dict(picked_docs.get(code) or {}),
            "sell_committed": owed,
            "earmarked": earmarked,
            "earmarked_on_paper": dict(on_paper),
            "free": flt(phys - sum(earmarked.values()) - held - owed, 3),
        }
    return pools


def _load_order_facts(names, fresh):
    """{fact: {order: value}} — what _compute_stage_info otherwise asks the database order by order, for all these
    orders in one query each. Same conditions as the single-order queries it stands in for (_fact, the callers).
    Lives in frappe.local only while the tracker computes its stages; saving documents never reads it."""
    p = {"names": tuple(names), "fresh": tuple(fresh) or ("",)}

    def group(sql, value):
        out = {}
        for r in frappe.db.sql(sql, p, as_dict=True):
            out.setdefault(r.so, []).append(value(r))
        return out

    from erp_dacsinc_custom.custom_script import prime_bom_cache
    prime_bom_cache(_pending_boms(fresh))
    dn = """FROM `tabDelivery Note Item` dni JOIN `tabDelivery Note` dn ON dn.name = dni.parent
        WHERE dni.against_sales_order IN %(names)s AND IFNULL(dn.is_return, 0) = 0"""
    return {
        "orders": set(names),
        "items": group("""SELECT parent AS so, name AS so_item, item_code, bom_no, qty, delivered_qty, picked_qty
            FROM `tabSales Order Item` WHERE parent IN %(names)s ORDER BY parent, idx""", lambda r: r),
        "open_picks": group("""SELECT pli.sales_order AS so, pl.name,
                GREATEST(IFNULL(pli.picked_qty, 0) - IFNULL(pli.delivered_qty, 0), 0) AS left_qty
            FROM `tabPick List Item` pli JOIN `tabPick List` pl ON pl.name = pli.parent
            WHERE pli.sales_order IN %(names)s AND pl.docstatus = 1 AND pl.status IN ('Open', 'Partly Delivered')
            ORDER BY pli.sales_order, pli.name""", lambda r: r),
        "submitted_dn": group(f"SELECT DISTINCT dni.against_sales_order AS so {dn} AND dni.docstatus = 1", lambda r: 1),
        "draft_dns": group(f"""SELECT DISTINCT dni.against_sales_order AS so, dni.parent, dn.modified {dn}
            AND dn.docstatus = 0 ORDER BY dn.modified DESC""", lambda r: r.parent),
        "billable_dns": group(f"""SELECT DISTINCT dni.against_sales_order AS so, dni.parent {dn} AND dn.docstatus = 1
            AND IFNULL(dn.per_billed, 0) < 100 AND IFNULL(dn.status, '') NOT IN ('Closed', 'Return Issued')
            ORDER BY dni.parent""", lambda r: r.parent),
        "stock_si": group("""SELECT DISTINCT sii.sales_order AS so FROM `tabSales Invoice Item` sii
            JOIN `tabSales Invoice` si ON si.name = sii.parent
            WHERE sii.sales_order IN %(names)s AND si.docstatus = 1 AND si.update_stock = 1""", lambda r: 1),
        # per Sales Order Item of the `fresh` orders: on Pick Lists and not delivered yet
        "fresh": set(fresh),
        "pick_qty": {r.so_item: flt(r.qty) for r in frappe.db.sql("""
            SELECT pli.sales_order_item AS so_item, SUM(CASE
                WHEN pl.docstatus = 1 THEN GREATEST(0, IFNULL(pli.picked_qty, 0) - IFNULL(pli.delivered_qty, 0))
                WHEN pl.docstatus = 0 THEN IFNULL(pli.qty, 0) ELSE 0 END) AS qty
            FROM `tabSales Order Item` soi JOIN `tabPick List Item` pli ON pli.sales_order_item = soi.name
            JOIN `tabPick List` pl ON pl.name = pli.parent
            WHERE soi.parent IN %(fresh)s AND IFNULL(soi.bom_no, '') != '' AND pl.docstatus < 2
            GROUP BY pli.sales_order_item""", p, as_dict=True)},
    }


def _fact(name, order, ask):
    """This order's rows of one fact: from _load_order_facts while the tracker runs, else ask()."""
    facts = getattr(frappe.local, "_of_facts", None)
    return facts[name].get(order, []) if facts and order in facts["orders"] else ask()


def _order_item_qtys(order):
    return _fact("items", order, lambda: frappe.db.get_values(
        "Sales Order Item", {"parent": order}, ["qty", "delivered_qty", "picked_qty"], as_dict=True))


def _pending_boms(order_names):
    """The BOMs of these orders' lines still to be delivered."""
    return frappe.db.sql_list("""SELECT DISTINCT bom_no FROM `tabSales Order Item` WHERE parent IN %(names)s
        AND IFNULL(bom_no, '') != '' AND qty > IFNULL(delivered_qty, 0)""", {"names": tuple(order_names)}) if order_names else []


def _pools_for_pending_boms(order_names):
    """Read the BOMs these orders still have to make, and the _rm_stock_pools of all their raw material, in one go.
    One raw material's pool doesn't depend on which others are asked with it, so this equals asking per BOM.
    Put in frappe.local._of_rm_pools by a list that only reads; check_bom_raw_materials_in_stock takes it there."""
    from erp_dacsinc_custom.custom_script import _bom_rm_lines, _request_bom_cache

    boms = _bom_rm_lines(_pending_boms(order_names))
    _request_bom_cache().update(boms)
    return _rm_stock_pools({l["item_code"] for lines in boms.values() for l in lines}, "VV Puram - IND")


def _earmark_priority(sales_orders):
    """
    {sales_order: sort key} — which order's earmark is honoured first when
    there isn't physical stock for all of them. Open orders before closed
    ones (a Closed/Completed order no longer needs what it bought), then
    earliest delivery date, then name so the result is stable between loads.
    """
    if not sales_orders:
        return {}
    keys = {}
    for r in frappe.db.sql("""
        SELECT name, status, COALESCE(delivery_date, transaction_date) AS due
        FROM `tabSales Order` WHERE name IN %(names)s
    """, {"names": tuple(sales_orders)}, as_dict=True):
        closed = 1 if r.status in ("Closed", "Completed", "Cancelled") else 0
        keys[r.name] = (closed, str(r.due or "9999-12-31"), r.name)
    return keys


def _fit_earmarks_to_stock(earmarks, capacity, priority):
    """Earmarks cut down to `capacity` in total, honoured in `priority` order."""
    if sum(earmarks.values()) <= capacity + 0.001:
        return dict(earmarks)
    fitted = {}
    left = flt(capacity, 3)
    for so in sorted(earmarks, key=lambda s: priority.get(s, (2, "9999-12-31", s))):
        take = min(flt(earmarks[so]), left)
        if take > 0.001:
            fitted[so] = flt(take, 3)
        left = flt(left - take, 3)
    return fitted


def _rm_available_for(pool, sales_order):
    """
    How much of one raw material this order may draw WITHOUT borrowing: its
    own earmark plus whatever is genuinely free. Stock earmarked to a
    different order is excluded — borrowable, but only as a deliberate,
    visible act, never silently inside a readiness check.
    """
    if not pool:
        return 0.0
    return flt(flt(pool["earmarked"].get(sales_order, 0)) + max(0.0, flt(pool["free"])), 3)


def _rm_borrowable_from(pool, sales_order):
    """
    {other_so: qty} this order could borrow if its own share falls short —
    what the prompt names when it asks the user to confirm a borrow, and
    what flags the lending order afterwards.
    """
    if not pool:
        return {}
    return {so: qty for so, qty in pool["earmarked"].items()
            if so != sales_order and flt(qty) > 0.001}


def _rm_draw(pool, sales_order, qty):
    """
    Consume `qty` on behalf of `sales_order`, taking its OWN earmark first and
    only then the free pool — so an order spends what was bought for it before
    it eats shareable stock, and two candidates in one pass can never be
    handed the same material. Mutates `pool`; the caller has already checked
    the whole BOM is coverable, so this never half-draws.
    """
    if not pool:
        return
    own = flt(pool["earmarked"].get(sales_order, 0))
    take_own = min(own, flt(qty))
    if take_own > 0:
        pool["earmarked"][sales_order] = flt(own - take_own, 3)
    pool["free"] = flt(flt(pool["free"]) - (flt(qty) - take_own), 3)


def _rm_ready_for_sco(order_names, share=None):
    """
    {so_name: {"fg_qty": x, "items": [{"item_code", "item_name", "so_item",
    "bom_no", "qty", "warehouse"}, ...]}} for orders whose raw material has
    ARRIVED — i.e. a Subcontracting PO can be raised right now, from stock on
    hand, for finished-good qty that is not already on one. `items` is the
    exact set the "Create Subcontract PO" multi-select prompt offers (see
    get_rm_ready_bom_items) — the same allocation this function already did
    for the tracker's "RM Ready" badge, not a second, independent check that
    could disagree with it.

    Stock is ALLOCATED as it goes, not merely compared. check_bom_raw_materials_in_stock
    documents that each of its calls is an independent snapshot against current
    Bin quantities, so calling it once per candidate would hand the same
    fabric to every order that needs it and report "5 ready" off stock that
    covers 2. Here the same working stock map is decremented as each candidate
    claims it, so the count only ever promises stock that exists. Candidates
    are taken earliest-delivery-first (then by name, so the result is stable
    between loads rather than shuffling with row order) — for two candidates
    on the SAME order, that tie-breaks to SO Item row order, so if two lines
    compete for the same raw material, only the earlier one is ever offered.

    "Physically in stock" matches the rule used everywhere else in this app: a
    pending Material Request or Purchase Order for the shortfall does not
    count — only what is on the shelf at the main stock warehouse now.
    """
    if not order_names:
        return {}

    target_warehouse = "VV Puram - IND"

    candidates = frappe.db.sql("""
        SELECT soi.parent AS sales_order, soi.name AS so_item, soi.item_code,
               soi.bom_no, soi.qty, soi.delivered_qty, soi.warehouse,
               soi.uom, soi.stock_uom,
               COALESCE(so.delivery_date, so.transaction_date) AS due
        FROM `tabSales Order Item` soi
        JOIN `tabSales Order` so ON so.name = soi.parent
        WHERE soi.parent IN %(names)s
          AND IFNULL(soi.bom_no, '') != ''
          AND so.docstatus = 1
          AND so.status NOT IN ('Closed', 'Completed', 'Cancelled')
          AND soi.qty > IFNULL(soi.delivered_qty, 0)
        ORDER BY due ASC, soi.parent ASC, soi.idx ASC
    """, {"names": tuple(order_names)}, as_dict=True)
    if not candidates:
        return {}

    # Finished-good qty already committed to a Subcontracting PO per SO line —
    # that part needs no new PO (and its raw material may already be gone).
    # Only these candidates' SO items are ever read back (already.get(c.so_item)),
    # so restrict the aggregate to them instead of scanning every subcontracted
    # PO item in the system — value-identical, bounded by this request's orders.
    so_item_names = tuple({c.so_item for c in candidates})
    already = defaultdict(float)
    for r in frappe.db.sql("""
        SELECT poi.sales_order_item AS so_item, SUM(poi.fg_item_qty) AS qty
        FROM `tabPurchase Order Item` poi
        JOIN `tabPurchase Order` po ON po.name = poi.parent
        WHERE po.is_subcontracted = 1 AND po.docstatus < 2
          AND poi.sales_order_item IN %(so_items)s
        GROUP BY poi.sales_order_item
    """, {"so_items": so_item_names}, as_dict=True):
        already[r.so_item] = flt(r.qty)

    # Qty delivered then RETURNED per SO line (a submitted Sales Return — is_return Delivery Note). The
    # Sales Order Item's delivered_qty is netted down by the return, so without this a returned line looks
    # like it still needs making/sourcing (the SPO prompt and the tracker's "RM Ready" badge both offered
    # a Subcontract PO for qty that was delivered and simply came back). Subtracting the returned qty makes
    # the remaining-to-make exclude it (user, 04-12-2026).
    returned_by_item = defaultdict(float)
    for r in frappe.db.sql("""
        SELECT dni.so_detail AS so_item, SUM(ABS(dni.qty)) AS qty
        FROM `tabDelivery Note Item` dni
        JOIN `tabDelivery Note` dn ON dn.name = dni.parent
        WHERE dn.docstatus = 1 AND IFNULL(dn.is_return, 0) = 1
          AND dni.so_detail IN %(so_items)s
        GROUP BY dni.so_detail
    """, {"so_items": so_item_names}, as_dict=True):
        returned_by_item[r.so_item] = flt(r.qty)

    # Quantities already on Pick Lists (draft or submitted) per SO line item —
    # any quantity for which a Pick List is created should not be shown in
    # Subcontract PO prompts or have raw material calculated for it.
    pick_list_qty = defaultdict(float)
    for r in frappe.db.sql("""
        SELECT pli.sales_order_item AS so_item,
               SUM(CASE
                   WHEN pl.docstatus = 1 THEN GREATEST(0, IFNULL(pli.picked_qty, 0) - IFNULL(pli.delivered_qty, 0))
                   WHEN pl.docstatus = 0 THEN IFNULL(pli.qty, 0)
                   ELSE 0 END) AS qty
        FROM `tabPick List Item` pli
        JOIN `tabPick List` pl ON pl.name = pli.parent
        WHERE pli.sales_order IN %(names)s AND pl.docstatus < 2
          AND IFNULL(pli.sales_order_item, '') != ''
        GROUP BY pli.sales_order_item
    """, {"names": tuple(order_names)}, as_dict=True):
        pick_list_qty[r.so_item] = flt(r.qty)

    # Explode each BOM once — one batched read of `tabBOM Item` for every BOM in
    # play instead of a full `frappe.get_doc("BOM", ...)` (which hydrates every
    # child table) per BOM. Value-identical: same four columns, same qty_per_fg
    # rule; a BOM with no rows (missing / empty) stays [] as before.
    bom_nos = {c.bom_no for c in candidates if c.bom_no}
    boms = {b: [] for b in bom_nos}
    if bom_nos:
        for bi in frappe.db.sql("""
            SELECT parent, item_code, item_name, stock_uom, uom, stock_qty, qty
            FROM `tabBOM Item`
            WHERE parent IN %(bom_nos)s
            ORDER BY parent, idx
        """, {"bom_nos": tuple(bom_nos)}, as_dict=True):
            boms[bi.parent].append(
                {"item_code": bi.item_code,
                 "item_name": bi.item_name or bi.item_code,
                 "uom": bi.stock_uom or bi.uom,
                 "qty_per_fg": flt(bi.stock_qty) if bi.stock_qty else flt(bi.qty)})

    rm_codes = {rm["item_code"] for lines in boms.values() for rm in lines}
    # Per-order claims, not one shared Bin total — see _rm_stock_pools. An
    # order draws its own earmarked material plus whatever is genuinely free;
    # another order's earmark is borrowable, but never silently here.
    pools = _rm_stock_pools(rm_codes, target_warehouse)
    if share is not None:   # as read, before the draws below change them
        share.update({code: {**pool, "earmarked": dict(pool["earmarked"])} for code, pool in pools.items()})
    # What is physically on the shelf and not picked, whoever it belongs to —
    # decremented by what each candidate actually draws, like `pools`. Only
    # used for `shelf_ready_qty`: how much MORE a line could make by using
    # stock held for another order (the prompt's amber "use held stock",
    # always confirmed first). Never feeds ready/ready_qty themselves.
    shelf_left = {code: max(0.0, flt((pools.get(code) or {}).get("physical", 0))
                            - flt((pools.get(code) or {}).get("picked", 0)))
                  for code in rm_codes}

    ready = {}
    for c in candidates:
        remaining = (flt(c.qty) - flt(c.delivered_qty) - flt(returned_by_item.get(c.so_item, 0))
                     - flt(already.get(c.so_item, 0)) - flt(pick_list_qty.get(c.so_item, 0)))
        if remaining <= 0.001:
            continue
        rm_lines = boms.get(c.bom_no) or []
        if not rm_lines:
            continue

        need = {}
        for rm in rm_lines:
            need[rm["item_code"]] = flt(need.get(rm["item_code"], 0)
                                        + flt(rm["qty_per_fg"]) * remaining)

        # Snapshot what this candidate WOULD consume before the working map is
        # decremented, so the prompt shows the real "needed vs may draw" per
        # raw material rather than what is left after it claimed its share.
        # Built for blocked candidates too: an item that silently disappears
        # from the prompt is the single most confusing thing this feature can
        # do, so every pending BOM line is returned with the arithmetic that
        # decided its fate, and `ready` says which way it went.
        # Per-unit consumption per raw material code, aggregated — a BOM may
        # list the same material on more than one line, and how much of it a
        # single finished unit eats is the SUM of those, not either one.
        per_unit = {}
        for rm in rm_lines:
            per_unit[rm["item_code"]] = flt(per_unit.get(rm["item_code"], 0) + flt(rm["qty_per_fg"]))

        rm_detail = []
        blocked_on = []
        avail_by_code = {}
        for rm in rm_lines:
            code = rm["item_code"]
            required = flt(flt(rm["qty_per_fg"]) * remaining, 3)
            available = _rm_available_for(pools.get(code), c.sales_order)
            avail_by_code[code] = available
            short = flt(required - available, 3)
            held = _rm_borrowable_from(pools.get(code), c.sales_order) if short > 0.001 else {}
            rm_detail.append({
                "item_code": code,
                "item_name": rm.get("item_name") or code,
                "uom": rm.get("uom") or "",
                "qty_per_fg": flt(rm["qty_per_fg"], 4),
                "required": required,
                # What THIS order may draw, not the warehouse total — the
                # number shown must be the number the check actually used.
                "available": available,
                "short": max(0.0, short),
                # Who is holding the rest, so the shortfall names a cause
                # instead of just a number.
                "held_by": held,
            })
            if short > 0.001:
                blocked_on.append(code)

        is_ready = not blocked_on

        # How much of `remaining` the material on hand covers RIGHT NOW.
        # "Blocked" used to be all-or-nothing against the full remaining qty,
        # which hid a real and ordinary case: 10 units pending, material for
        # 5 on the shelf. That is a perfectly good Subcontract PO — the other
        # 5 stay claimable later, because `already` above nets off whatever a
        # partial PO commits. Reporting it as a flat "not enough raw
        # material" left the user with a blocked row and no way to act on the
        # half they could.
        if is_ready:
            ready_qty = remaining
        else:
            coverable = remaining
            for code, per in per_unit.items():
                if per <= 0:
                    continue
                coverable = min(coverable, flt(avail_by_code.get(code, 0)) / per)
            ready_qty = max(0.0, coverable)
        ready_qty = flt(ready_qty, 3)

        shelf_ready_qty = remaining
        for code, per in per_unit.items():
            if per > 0:
                shelf_ready_qty = min(shelf_ready_qty, flt(shelf_left.get(code, 0)) / per)
        shelf_ready_qty = flt(max(ready_qty, shelf_ready_qty, 0.0), 3)

        # Draw what this candidate will actually consume — the partial batch
        # too, not just a fully-ready one. Without this, two lines competing
        # for the same fabric would each be offered a partial qty off the
        # very same stock, which is the double-promise this whole function
        # exists to prevent.
        if ready_qty > 0.001:
            draw_need = {}
            for rm in rm_lines:
                draw_need[rm["item_code"]] = flt(
                    draw_need.get(rm["item_code"], 0) + flt(rm["qty_per_fg"]) * ready_qty)
            for code, qty in draw_need.items():
                _rm_draw(pools.get(code), c.sales_order, qty)
                shelf_left[code] = max(0.0, flt(shelf_left.get(code, 0)) - qty)

        entry = ready.setdefault(c.sales_order, {
            "fg_qty": 0.0, "ready_count": 0, "raisable_qty": 0.0, "raisable_count": 0, "items": [],
        })
        if is_ready:
            entry["fg_qty"] = flt(entry["fg_qty"] + remaining, 3)
            entry["ready_count"] += 1
        # Raisable = a Subcontract PO can go out for this line TODAY, for the
        # whole of it or for the batch the material covers. This is what the
        # tracker's "RM Ready — Make SCO PO" stage and every Subcontract PO
        # button key off; fg_qty/ready_count stay strictly fully-coverable.
        if ready_qty > 0.001:
            entry["raisable_qty"] = flt(entry["raisable_qty"] + ready_qty, 3)
            entry["raisable_count"] += 1
        entry["items"].append({
            "item_code": c.item_code,
            "so_item": c.so_item,
            "bom_no": c.bom_no,
            # `qty` is the CAP — the most that can be raised right now. The
            # prompt lets the user dial it down for a partial PO; the
            # remainder stays claimable later, because `already` above nets
            # off whatever an earlier partial PO already committed.
            "qty": flt(remaining, 3),
            "so_qty": flt(c.qty, 3),
            "delivered_qty": flt(c.delivered_qty, 3),
            "already_qty": flt(already.get(c.so_item, 0), 3),
            "uom": c.uom or c.stock_uom or "",
            "warehouse": c.warehouse,
            "ready": is_ready,
            # The real cap for a PO raised right now: the whole line when
            # nothing is short, the coverable batch when only part of the
            # material is here, 0 when none of it is. `qty` stays the full
            # outstanding qty so the prompt can still say "N of M".
            "ready_qty": ready_qty,
            # Up to this much if stock reserved for OTHER orders were counted
            # too — informational only (explains "it's on the shelf, but not
            # yours"); never raisable.
            "shelf_ready_qty": shelf_ready_qty,
            "blocked_on": blocked_on,
            "rm": rm_detail,
        })

    if ready:
        item_names = {
            r.name: r.item_name for r in frappe.db.sql("""
                SELECT name, item_name FROM `tabItem` WHERE name IN %(items)s
            """, {"items": tuple({i["item_code"] for e in ready.values() for i in e["items"]})}, as_dict=True)
        }
        for entry in ready.values():
            for item in entry["items"]:
                item["item_name"] = item_names.get(item["item_code"]) or item["item_code"]

    return ready


@frappe.whitelist()
def get_rm_ready_bom_items(sales_order):
    """
    Backs the "Create Subcontract PO" multi-select prompt (Sales Tracker →
    Action Required): which of this Sales Order's own BOM items can have a
    Subcontract PO raised for them RIGHT NOW, with the qty that's actually
    covered. A thin, fresh-snapshot wrapper over _rm_ready_for_sco, not a
    second independent stock check — so the prompt can never offer an item
    the tracker's own "RM Ready" badge disagrees with, and can never offer
    two items that are only jointly satisfiable off the same raw material
    (see that function's item-ordering note).
    """
    frappe.get_doc("Sales Order", sales_order).check_permission("read")
    items = _rm_ready_for_sco([sales_order]).get(sales_order, {}).get("items", [])
    # Raisable-right-now ONLY. make_subcontract_purchase_orders_bulk validates
    # against this, so a line with no material at all must never appear here or
    # it would become creatable. A PARTIALLY covered line does belong: it can
    # genuinely have a PO raised for `ready_qty` today (see _rm_ready_for_sco),
    # and that endpoint caps every row at exactly that figure. Stock reserved
    # for another order never makes a line raisable (strict rule — see
    # docs/so-rm-po-subcontracting-flow.md "One rule").
    return [i for i in items if flt(i.get("ready_qty")) > 0.001]


@frappe.whitelist()
def get_so_bom_items_for_spo(sales_order):
    """
    Every pending BOM line on this order — raisable or not — for the
    "Create Subcontract PO" prompt.

    Deliberately separate from get_rm_ready_bom_items, which stays
    ready-only because it is what the creation endpoint validates against.
    The prompt wants the fuller picture: an item that simply vanishes with
    no explanation is the most confusing thing this feature can do, so a
    blocked line is shown greyed with the raw material that blocked it, how
    short it is, and which order is holding the rest.
    """
    frappe.get_doc("Sales Order", sales_order).check_permission("read")
    return _rm_ready_for_sco([sales_order]).get(sales_order, {}).get("items", [])


def _billable_delivery_notes(sales_order):
    """
    Submitted Delivery Notes for this order that still have qty to invoice.

    ERPNext's own make_sales_invoice throws "All these items have already been
    Invoiced/Returned" the moment the document it is mapping yields no items —
    so handing it a fully-invoiced Delivery Note fails the WHOLE call and takes
    every genuinely unbilled Delivery Note selected alongside it down with it
    (confirmed live, and it happened regardless of the order they were passed
    in). Filtering here is what keeps that impossible.
    """
    return _fact("billable_dns", sales_order, lambda: frappe.db.sql("""
        SELECT DISTINCT dni.parent
        FROM `tabDelivery Note Item` dni
        JOIN `tabDelivery Note` dn ON dn.name = dni.parent
        WHERE dni.against_sales_order = %s AND dn.docstatus = 1
          AND IFNULL(dn.is_return, 0) = 0   -- a Sales Return is never invoiced from
          AND IFNULL(dn.per_billed, 0) < 100
          AND IFNULL(dn.status, '') NOT IN ('Closed', 'Return Issued')
        ORDER BY dni.parent
    """, sales_order, pluck=True))


def _resolve_secondary_billing_action(order):
    """
    Same three-way "where does the invoice come from" resolution as the
    primary need_to_bill stage below (draft invoice already exists > submitted
    DN to invoice against > raise a fresh one) — used when SOME qty is
    delivered-and-unbilled but the order's PRIMARY stage is about something
    else entirely (the remaining qty still being picked, awaiting stock,
    etc.). Deliberately worded "(Delivered Qty)" rather than a bare "Create
    Sales Invoice" — this only ever covers what's already shipped, never the
    rest of the order the primary action is about.
    """
    draft_invoices = order.get("draft_invoices") or []
    if draft_invoices:
        inv_name = draft_invoices[0]
        return {
            "action_type": "open_doc",
            "action_label": "Submit Invoice (Draft)",
            "action_hint": f"Open draft Sales Invoice {inv_name} and submit it — the order then reads Delivered",
            "action_btn_class": "of-btn--warning",
            "target_doc": inv_name,
            "target_doctype": "Sales Invoice",
            "icon": "file-text-o",
        }

    dns = _billable_delivery_notes(order["name"])
    if dns:
        return {
            "action_type": "make_invoice_from_dn",
            "action_label": "Create Sales Invoice (Delivered Qty)",
            "action_btn_class": "of-btn--warning",
            "target_doc": ",".join(dns),
            "target_doctype": "Delivery Note",
            "icon": "file-text-o",
        }

    return {
        "action_type": "make_invoice",
        "action_label": "Create Sales Invoice (Delivered Qty)",
        "action_btn_class": "of-btn--warning",
        "icon": "file-text-o",
    }


def _needs_invoice(order):
    """True when some delivered qty has no Sales Invoice yet (needs_invoice_qty
    from Sales Order Item: delivered_qty − billed_amt / rate). Falls back to the
    percentage comparison only when that figure wasn't loaded."""
    if order.get("needs_invoice_qty") is not None:
        return flt(order.get("needs_invoice_qty")) > 0.001
    return flt(order.get("per_delivered")) > 0 and flt(order.get("per_billed")) < 100


def _compute_stage_info(order):
    """
    Computes exact workflow stage & required action for a Sales Order.

    A real order can be in more than one state at once — say, awaiting more
    stock for its remaining qty while ALSO having an earlier batch already
    delivered and unbilled. _compute_primary_stage_info below returns the
    single most-actionable PRIMARY stage exactly as before; this wrapper
    additionally attaches a "secondary_action" whenever some delivered qty
    isn't billed yet and billing isn't already what the primary stage is
    about — so the Action Required column can surface both instead of
    silently dropping whichever one didn't win the primary slot.
    """
    result = _compute_primary_stage_info(order)

    # Qty delivered but not yet invoiced — NOT per_delivered vs per_billed:
    # per_delivered is by qty and per_billed is by amount, so an order whose
    # one delivered line is fully invoiced (SAL-ORD-2026-00147: 29% delivered
    # by qty, 19% billed by amount) still read "+ Needs Invoice".
    if _needs_invoice(order) and result.get("stage_key") not in ("need_to_bill", "completed", "on_hold"):
        result["secondary_action"] = _resolve_secondary_billing_action(order)

    return result


def _compute_primary_stage_info(order):
    """
    Computes exact workflow stage & required action for a Sales Order.
    """
    if order.get("docstatus") == 0:
        return {
            "stage_key": "draft",
            "stage_label": "Draft SO (Awaiting Approval)",
            "badge_class": "of-pill--draft",
            "icon": "clock-o",
            "action_type": "open_doc",
            "target_doc": order["name"],
            "target_doctype": "Sales Order",
            "action_label": "Approve Sales Order",
            "action_btn_class": "of-btn--warning"
        }

    # ERPNext's Close / Hold on the order: Closed counts as Completed everywhere; On Hold is a paused
    # order — shown with its status, no action (ERPNext refuses to deliver / bill a held order anyway).
    if order.get("status") == "Closed":
        return {
            "stage_key": "completed",
            "stage_label": "Closed",
            "badge_class": "of-pill--done",
            "icon": "lock",
            "action_type": "none",
            "action_label": "Closed",
            "action_btn_class": "of-btn-disabled",
            "closed": True,
        }
    if order.get("status") == "On Hold":
        return {
            "stage_key": "on_hold",
            "stage_label": "On Hold",
            "badge_class": "of-pill--warn",
            "icon": "pause-circle",
            "action_type": "none",
            "action_label": "On Hold",
            "action_btn_class": "of-btn-disabled",
        }

    delivered = flt(order.get("per_delivered"))
    billed = flt(order.get("per_billed"))
    draft_pls = order.get("draft_pick_lists") or []
    subm_pls = order.get("submitted_pick_lists") or []
    open_pos = order.get("open_pos") or []
    submitted_receipts = order.get("submitted_receipts") or []
    draft_receipts = order.get("draft_receipts") or []
    mrs = order.get("mrs") or []
    jobworks = order.get("jobworks") or []
    embroidery_orders = order.get("embroidery_orders") or []
    draft_invoices = order.get("draft_invoices") or []

    skip_dn = bool(order.get("skip_delivery_note"))
    needs_invoice = _needs_invoice(order)
    # Goods that were shipped at some point = still-delivered PLUS what was delivered then returned. Using
    # this (not just per_delivered, which a Sales Return nets back to 0) means a fully-delivered-then-
    # returned order reads as fulfilled, and a partial return only leaves the genuinely-never-shipped qty
    # outstanding. per_returned is the returned qty as a share of the order; capped so a correction that
    # returns slightly more than ordered can't push it over 100.
    returned_qty = flt(order.get("returned_qty"))
    ordered_qty = flt(order.get("ordered_qty"))
    per_returned = min(100.0, returned_qty / ordered_qty * 100.0) if ordered_qty else 0.0
    shipped = min(100.0, delivered + per_returned)   # how much ever left the shelf
    has_return = per_returned > 0.01
    # The Delivery / Billing columns show the ACTUAL forward figures (what was delivered / billed), not
    # reduced by a return — a return is its own event, shown separately (the Document Flow's Sales Return /
    # Credit Note chips, and the returned marker on the delivery chip). So the delivery column uses this
    # gross figure, never the net per_delivered a Sales Return pulls down. per_billed is already a forward
    # amount (a Credit Note is a separate is_return invoice), so billing needs nothing extra.
    order["per_delivered_gross"] = shipped
    order["per_returned"] = per_returned
    # per_delivered is stored to 2 dp, so delivered + per_returned for a fully-accounted return order can
    # land at 99.99 — allow a hair of tolerance, but ONLY when a return is involved, so a genuinely
    # near-complete non-return order (e.g. 99.9 % delivered, 1 still to pick) is never falsely completed.
    ship_done = shipped >= (99.9 if has_return else 100.0)
    is_completed = billed >= 100 if skip_dn else (ship_done and (billed >= 100 or not needs_invoice))
    # Some of this order already shipped, and it isn't done yet — every
    # stage below this point describes what's blocking the *remaining*
    # balance, which reads as if nothing had happened at all unless it's
    # tagged as a continuation of a partial delivery, not a fresh start.
    is_partially_delivered = shipped > 0 and not is_completed

    is_overdue = False
    today = nowdate()
    if order.get("delivery_date") and not is_completed:
        if str(order["delivery_date"]) < today:
            is_overdue = True
    order["is_overdue"] = is_overdue

    if is_completed:
        # Fulfilled by returns: the goods were delivered and (fully, or down to the balance) came back.
        # Say so plainly instead of a bare "Completed", and never prompt a pick / delivery for them.
        returned_done = has_return and delivered < 100
        return {
            "stage_key": "completed",
            "stage_label": "Delivered & Returned" if returned_done else "Completed",
            "badge_class": "of-pill--ready",
            "icon": "undo" if returned_done else "check-circle",
            "action_type": "none",
            "action_label": "Delivered & Returned" if returned_done else "Completed",
            "action_btn_class": "of-btn-disabled",
            "returned_done": returned_done,
        }

    # If skip_dn, Pick List submitted triggers need_to_bill directly
    is_ready_to_bill = False
    is_fully_picked_or_delivered = False
    if skip_dn:
        # Load so_items to compute picker status
        so_items = _order_item_qtys(order["name"])
        total_qty = sum(flt(i.qty) for i in so_items)
        total_picked_or_delivered = sum(min(flt(i.qty), flt(i.picked_qty) + flt(i.delivered_qty)) for i in so_items)
        is_fully_picked_or_delivered = (total_picked_or_delivered >= total_qty) if total_qty > 0 else False

        if subm_pls or delivered >= 100:
            is_ready_to_bill = True
    else:
        if delivered >= 100:
            is_ready_to_bill = True
            is_fully_picked_or_delivered = True
        elif delivered > 0 and not subm_pls and not draft_pls:
            is_ready_to_bill = True
            is_fully_picked_or_delivered = False

    if is_ready_to_bill and (billed < 100 if skip_dn else needs_invoice):
        # DN submitted = Dispatched; the invoice is what makes it Delivered.
        # A Direct Bill order has no DN — the invoice itself dispatches it.
        if skip_dn:
            bill_stage_label = "Picked — Create Invoice to Deliver"
        else:
            bill_stage_label = ("Dispatched — Create Invoice" if is_fully_picked_or_delivered
                                else "Partly Dispatched — Create Invoice")
        if draft_invoices:
            inv_name = draft_invoices[0]
            return {
                "stage_key": "need_to_bill",
                # SI saved as draft = Delivered (Draft); submitting it = Delivered.
                "stage_label": "Delivered (Draft) — Submit Invoice",
                "badge_class": "of-pill--need-bill" if is_fully_picked_or_delivered else "of-pill--warn",
                "icon": "file-text-o",
                "target_doc": inv_name,
                "target_doctype": "Sales Invoice",
                "action_type": "open_doc",
                "action_label": "Submit Invoice",
                "action_hint": f"Open draft Sales Invoice {inv_name} and submit it — the order then reads Delivered",
                "action_btn_class": "of-btn--warning"
            }
        else:
            dns = _billable_delivery_notes(order["name"])
            if dns:
                return {
                    "stage_key": "need_to_bill",
                    "stage_label": bill_stage_label,
                    "badge_class": "of-pill--need-bill" if is_fully_picked_or_delivered else "of-pill--warn",
                    "icon": "file-text-o",
                    "target_doc": ",".join(dns),
                    "target_doctype": "Delivery Note",
                    "action_type": "make_invoice_from_dn",
                    "action_label": "Create Sales Invoice" if is_fully_picked_or_delivered else "Create Sales Invoice (Partial)",
                    "action_btn_class": "of-btn--primary" if is_fully_picked_or_delivered else "of-btn--warning"
                }
            else:
                return {
                    "stage_key": "need_to_bill",
                    "stage_label": bill_stage_label,
                    "badge_class": "of-pill--need-bill" if is_fully_picked_or_delivered else "of-pill--warn",
                    "icon": "file-text-o",
                    "action_type": "make_invoice",
                    "action_label": "Create Sales Invoice" if is_fully_picked_or_delivered else "Create Sales Invoice (Partial)",
                    "action_btn_class": "of-btn--primary" if is_fully_picked_or_delivered else "of-btn--warning"
                }

    if draft_pls:
        pl_name = draft_pls[0]
        return {
            "stage_key": "draft_pick_list",
            "stage_label": "Draft Pick List",
            "badge_class": "of-pill--draft",
            "icon": "clock-o",
            "target_doc": pl_name,
            "target_doctype": "Pick List",
            # Not open_doc: submitting is done from the dashboard's own
            # review table (every draft pick on the order, each qty editable
            # before it commits stock), the same modal the Sales Order
            # widget's "Pick Lists" button opens. Redirecting to the Pick
            # List form instead made the one action the row is waiting on a
            # navigation away from the queue.
            "action_type": "submit_pick_list",
            "action_label": "Submit Pick List",
            "action_hint": f"Review and submit Pick List {pl_name}",
            "action_btn_class": "of-btn--warning"
        }

    # For standard flow, if Pick List is submitted, we create Delivery Note
    # OR a Sales Invoice with Update Stock — same either-route choice the
    # Sales Order's own "Item Stock & Action Plan" widget already offers
    # per item (so_prompt_dn_or_si). Once this order has committed to one
    # route (a submitted DN, or a submitted SI with Update Stock already
    # exists), the button collapses to that single route instead of asking
    # again — mirroring guard_so_fulfillment_route_lock, which would reject
    # the other route at submit time anyway.
    if subm_pls and not skip_dn:
        pl_name = subm_pls[0]
        so_items = _order_item_qtys(order["name"])
        total_qty = sum(flt(i.qty) for i in so_items)
        # picked_qty is a cumulative, ever-picked total — it does NOT drop
        # back down once a Delivery Note ships those same units, so adding
        # it to delivered_qty double-counted whatever's already gone out
        # (e.g. picked_qty=300, delivered_qty=300 for the SAME 300 units
        # read as "600 covered", not 300). This is what let a Pick List
        # whose entire picked batch had already shipped still read as
        # "Ready for Delivery" with nothing actually left to put on a new
        # DN — the real remaining gap (needing a fresh MR/PO, exactly what
        # the Sales Order's own Item Stock & Action Plan widget already
        # showed as a Shortfall) was hidden behind a stage that implied
        # "just deliver it".
        # "Picked and not yet delivered" is what still sits on an Open / Partly Delivered Pick List
        # (its lines' picked − delivered) — the very lists Create Delivery Note works from. The order's
        # own picked_qty − delivered_qty counted goods a customer RETURNED (a Sales Return lowers
        # delivered_qty, never picked_qty) as picked-and-waiting: SAL-ORD-2026-00209 read "Partially
        # Ready for Delivery" with all its Pick Lists Completed, and the button found nothing.
        open_pl_rows = _fact("open_picks", order["name"], lambda: frappe.db.sql("""
            SELECT pl.name, GREATEST(IFNULL(pli.picked_qty, 0) - IFNULL(pli.delivered_qty, 0), 0) AS left_qty
            FROM `tabPick List Item` pli JOIN `tabPick List` pl ON pl.name = pli.parent
            WHERE pli.sales_order = %s AND pl.docstatus = 1 AND pl.status IN ('Open', 'Partly Delivered')
            ORDER BY pli.name
        """, order["name"], as_dict=True))
        undelivered_picked_qty = sum(flt(r.left_qty) for r in open_pl_rows)
        open_pls = list(dict.fromkeys(r.name for r in open_pl_rows if flt(r.left_qty) > 0.001))
        if open_pls:
            pl_name = open_pls[0]
        total_delivered_qty = sum(flt(i.delivered_qty) for i in so_items)
        total_picked_or_delivered = total_delivered_qty + undelivered_picked_qty
        is_fully_picked = (total_picked_or_delivered >= total_qty) if total_qty > 0 else False

        # Only a real signal to deliver when something is actually sitting
        # picked-and-undelivered right now — a submitted Pick List whose
        # entire batch already shipped is stale for this purpose; fall
        # through to whatever the real current blocker is instead (a PO
        # awaiting receipt, an MR still open, or genuinely needing a fresh
        # one raised).
        if undelivered_picked_qty > 0.001:
            route_lock = ""
            if _fact("submitted_dn", order["name"], lambda: _so_has_submitted_dn(order["name"])):
                route_lock = "dn"
            elif _fact("stock_si", order["name"], lambda: _so_has_submitted_stock_si(order["name"])):
                route_lock = "si"

            # Commented out as per requirement: always force Delivery Note creation instead of SI with Update Stock
            # if route_lock == "si":
            #     label = "Create Sales Invoice (Update Stock)" if is_fully_picked else "Create Sales Invoice (Update Stock, Partial)"
            #     icon = "file-text-o"
            # else:
            #     label = "Create DN / SI" if not route_lock else "Create Delivery Note"
            #     if not is_fully_picked:
            #         label += " (Partial)"
            #     icon = "truck"

            label = "Create Delivery Note" if is_fully_picked else "Create Delivery Note (Partial)"
            icon = "truck"

            # A Delivery Challan already saved for this order: the goods are
            # mapped and packed, the only thing left is to submit it and
            # dispatch. "Create Delivery Note" here sent the user into a
            # dialog whose entire content was "this order already has a draft
            # Delivery Note" — an action that exists only to tell you not to
            # take it. Offer the document itself instead, under the same
            # wording the Delivery column uses for this state.
            draft_dns = _fact("draft_dns", order["name"], lambda: _so_draft_delivery_notes(order["name"]))
            if draft_dns:
                return {
                    "stage_key": "ready_to_deliver",
                    "stage_label": "To Be Dispatched (Draft)",
                    "badge_class": "of-pill--dn",
                    "icon": "truck",
                    "target_doc": draft_dns[0],
                    "target_doctype": "Delivery Note",
                    "action_type": "open_doc",
                    "action_label": "Submit DN to Dispatch",
                    "action_hint": (
                        f"Delivery Challan {draft_dns[0]} is saved but not submitted"
                        + (f" (+{len(draft_dns) - 1} more draft)" if len(draft_dns) > 1 else "")
                        + " — open it and submit to dispatch."
                    ),
                    "action_btn_class": "of-btn--warning",
                    "route_lock": route_lock,
                }

            if is_fully_picked:
                return {
                    "stage_key": "ready_to_deliver",
                    "stage_label": "Ready for Delivery",
                    "badge_class": "of-pill--dn",
                    "icon": icon,
                    "target_doc": pl_name,
                    "target_doctype": "Pick List",
                    "action_type": "make_dn_or_si",
                    "action_label": label,
                    "action_btn_class": "of-btn--success",
                    "route_lock": route_lock
                }
            else:
                return {
                    "stage_key": "ready_to_deliver",
                    "stage_label": "Partially Ready for Delivery",
                    "badge_class": "of-pill--warn",
                    "icon": icon,
                    "target_doc": pl_name,
                    "target_doctype": "Pick List",
                    "action_type": "make_dn_or_si",
                    "action_label": label,
                    "action_btn_class": "of-btn--warning",
                    "route_lock": route_lock
                }

    # A Purchase/Subcontracting Receipt only posts to the stock ledger on
    # submit — a draft one has moved nothing yet, so it must never read as
    # "Stock Arrived". Checked first so a submitted receipt still wins even
    # if an unrelated draft receipt also exists on the same order.
    if submitted_receipts:
        po_ordered_qty = flt(order.get("po_ordered_qty"))
        po_received_qty = flt(order.get("po_received_qty"))
        po_pending_qty = max(0, po_ordered_qty - po_received_qty)

        # A submitted receipt only proves SOME stock arrived — if the PO
        # behind it is itself still short (e.g. 600 ordered, only 300
        # received so far), that balance is real, untracked work that must
        # stay visible instead of silently disappearing the moment the
        # first partial receipt lands and the stage reads "Stock Arrived"
        # as if the order were fully covered.
        if po_pending_qty > 0.001:
            return {
                "stage_key": "stock_received_partial",
                "stage_label": f"Stock Partially Arrived ({_fmt_qty(po_received_qty)}/{_fmt_qty(po_ordered_qty)})"
                    + (" — Partial Delivery" if is_partially_delivered else ""),
                "badge_class": "of-pill--warn",
                "icon": "inbox",
                "action_type": "make_picklist",
                "action_label": f"Create Pick List — {_fmt_qty(po_pending_qty)} Still on Order",
                "action_btn_class": "of-btn--warning"
            }

        return {
            "stage_key": "stock_received",
            "stage_label": "Stock Arrived — Create Pick List" + (" — Partial Delivery" if is_partially_delivered else ""),
            "badge_class": "of-pill--ready",
            "icon": "inbox",
            "action_type": "make_picklist",
            "action_label": "Create Pick List",
            "action_btn_class": "of-btn--primary"
        }

    if draft_receipts:
        rcpt = draft_receipts[0]
        return {
            "stage_key": "receipt_draft",
            "stage_label": "Receiving Stock (Draft PR)" + (" — Partial Delivery" if is_partially_delivered else ""),
            "badge_class": "of-pill--draft",
            "icon": "inbox",
            "target_doc": rcpt["name"],
            "target_doctype": rcpt["doctype"],
            "action_type": "open_doc",
            "action_label": "Submit Receipt",
            "action_hint": f"Submit Receipt {rcpt['name']}",
            "action_btn_class": "of-btn--warning"
        }

    if embroidery_orders:
        # These are {"name", "doctype"} dicts, not plain names — see
        # _get_tracker_rows: {"name": <Purchase Order>, "doctype": "Purchase
        # Order"} for a PO-raised EWO (ev.name is the PO, never the EWO), and
        # {"name": <EWO>, "doctype": "Embroidery Work Order"} for one sent
        # straight from the Sales Order. Interpolating the dict directly used
        # to print its Python repr straight into the action label.
        ewo = embroidery_orders[0]
        ewo_name = ewo.get("name") if isinstance(ewo, dict) else ewo
        ewo_doctype = ewo.get("doctype") if isinstance(ewo, dict) else "Purchase Order"
        return {
            "stage_key": "in_embroidery",
            "stage_label": "Embroidery" + (" — Partial Delivery" if is_partially_delivered else ""),
            "badge_class": "of-pill--planned",
            "icon": "magic",
            "target_doc": ewo_name,
            "target_doctype": ewo_doctype,
            "action_type": "open_doc",
            "action_label": "Track Embroidery",
            "action_hint": f"Track Embroidery Work Order {ewo_name}",
            "action_btn_class": "of-btn--info"
        }

    if jobworks:
        # Same shape as embroidery_orders above — {"name": <Purchase Order>,
        # "doctype": "Purchase Order"}.
        jw = jobworks[0]
        jw_name = jw.get("name") if isinstance(jw, dict) else jw
        jw_doctype = jw.get("doctype") if isinstance(jw, dict) else "Purchase Order"
        return {
            "stage_key": "in_jobwork",
            "stage_label": "In Job Work" + (" — Partial Delivery" if is_partially_delivered else ""),
            "badge_class": "of-pill--planned",
            "icon": "cogs",
            "target_doc": jw_name,
            "target_doctype": jw_doctype,
            "action_type": "open_doc",
            "action_label": "Track Job Work",
            "action_hint": f"Track Job Work {jw_name}",
            "action_btn_class": "of-btn--info"
        }

    if open_pos:
        po_name = open_pos[0]
        return {
            "stage_key": "awaiting_stock",
            "stage_label": "PO Raised (Awaiting Stock)" + (" — Partial Delivery" if is_partially_delivered else ""),
            "badge_class": "of-pill--wait",
            "icon": "shopping-cart",
            "target_doc": po_name,
            "target_doctype": "Purchase Order",
            "action_type": "open_doc",
            "action_label": "Track PO",
            "action_hint": f"Track Purchase Order {po_name}",
            "action_btn_class": "of-btn--info"
        }

    if mrs:
        mr_name = mrs[0]
        return {
            "stage_key": "mr_raised",
            "stage_label": "MR Raised" + (" — Partial Delivery" if is_partially_delivered else ""),
            "badge_class": "of-pill--warn",
            "icon": "file-text-o",
            "target_doc": mr_name,
            "target_doctype": "Material Request",
            "action_type": "make_po_from_mr",
            "action_label": "Order from MR",
            "action_hint": f"Raise a Purchase Order against Material Request {mr_name}",
            "action_btn_class": "of-btn--primary"
        }

    # "Raise MR from SO" only makes sense for a plain trade item — a BOM item
    # is produced via Subcontract PO, with no Material Request step at all
    # (see so_buy_btn on the Sales Order widget). Word the action to match
    # what this order's own items actually need, not a one-size label that
    # was wrong for every made-to-order line.
    all_bom = bool(order.get("all_bom_items"))
    has_bom = bool(order.get("has_bom_items"))
    # Short labels; the Request prompt then asks Raw Material vs Trade Items
    # and lists the exact records.
    if all_bom:
        action_label = "Request RM"
    elif has_bom:
        action_label = "Request (2)"
    else:
        action_label = "Raise MR"

    # Calling this "Create Subcontract PO" would be a lie if the raw material
    # for it isn't physically in stock — the SO's own widget (so_buy_btn) and
    # the backend (make_subcontract_purchase_order) both hard-block that PO,
    # so the label here must say so too instead of sending the user to a dead
    # end. Only worth checking for orders with a BOM item that could actually
    # reach this branch (see _has_bom_rm_shortage's own docstring for why the
    # "newly_created" state makes the qty math simple here).
    # An order that has already shipped part of itself must never fall
    # through to "Newly Created" just because nothing is currently tracked
    # (no open PO/MR/receipt/pick list left standing) — that reads as if
    # nothing has happened yet, when in fact the remaining balance is a
    # genuine fresh shortfall (this is exactly the case the SO's own Item
    # Stock & Action Plan widget already flags as "Shortfall").
    # Nothing raised yet for what is left. Say exactly what is blocking it,
    # in the same words the Sales Order's Item Stock & Action Plan uses:
    #   raw material short for a BOM line  → "Waiting for Raw Material" / Request RM
    #   raw material in stock for a line   → "RM Ready — Make Subcontract PO"
    #                                        (the Create Subcontract PO button
    #                                        itself is rendered next to it)
    #   plain trade items only             → "New Order" / Raise MR
    # "Newly Created — RM Shortage" + "RM Not in Stock — Cannot Create PO Yet"
    # used to say what you can't do instead of what to do next.
    prefix = "Partially Delivered — " if is_partially_delivered else ""
    stage_key = "partially_delivered" if is_partially_delivered else "newly_created"
    has_trade = has_bom and not all_bom or not has_bom
    if has_bom and _has_bom_rm_shortage(order["name"]):
        return {
            "stage_key": "partial_rm_shortage" if is_partially_delivered else "newly_created",
            "stage_label": prefix + "Waiting for Raw Material",
            "badge_class": "of-pill--warn",
            "icon": "exclamation-triangle",
            # Opens the Request prompt: choose Raw Material or Trade Items,
            # then the exact records that are short (get_so_request_options).
            "action_type": "request",
            "action_label": "Request (2)" if has_trade else "Request RM",
            "action_hint": "Raw material for a BOM item is not in stock for this order (stock bought for other orders stays with them). Open the order and use Request RM.",
            "action_btn_class": "of-btn--warning",
            "rm_ready_stage": bool(order.get("rm_ready_for_sco")),
        }

    if order.get("rm_ready_for_sco"):
        return {
            "stage_key": stage_key,
            "stage_label": prefix + "RM Ready — Make Subcontract PO",
            "badge_class": "of-pill--planned",
            "icon": "cogs",
            # The Subcontract PO button sits next to this (rm_ready_for_sco);
            # the primary action is only for plain trade lines still to buy.
            "action_type": "request" if has_trade else "none",
            "action_label": "Raise MR" if has_trade else "",
            "action_btn_class": "of-btn--warning",
            "rm_ready_stage": True,
        }

    if is_partially_delivered:
        return {
            "stage_key": "partially_delivered",
            "stage_label": "Partially Delivered — Nothing Raised for the Rest",
            "badge_class": "of-pill--warn",
            "icon": "exclamation-triangle",
            "action_type": "request",
            "action_label": action_label,
            "action_btn_class": "of-btn--warning"
        }

    return {
        "stage_key": "newly_created",
        "stage_label": "New Order — Nothing Raised Yet",
        "badge_class": "of-pill--new",
        "icon": "star",
        # Opens the Sales Order — the per-item widget there offers the right
        # button (Material Request / Subcontract PO) for each line.
        "action_type": "request",
        "action_label": action_label,
        "action_btn_class": "of-btn--primary"
    }


STALE_AFTER_DAYS = 7


def _attach_tracker_insights(rows):
    """
    `insights` on each Sales Tracker row, shown under Action Required:

      waiting     what this order still waits to receive, always as the Purchase
                  Order: a Subcontract PO with goods still at the jobber (from its
                  Subcontracting Orders, or its own qty until the SCO exists) and
                  plain POs not yet received, each with
                  its pending / total qty, due date and days overdue — the document
                  number only, never the supplier / jobber (not exposed to users)
      late        the latest of those due dates falls after the order's delivery date
      embroidery  goods out at an embroidery jobber, how many back, out since how long
      last_mile   picked and ready to ship, draft Delivery Notes / Sales Invoices left
                  open, delivered but not invoiced
      stale_days  no activity on the order for STALE_AFTER_DAYS or more

    Only documents the user may open are listed (a Merchandiser never sees a plain
    purchase PO here, same as in the list). One query per kind for the whole page.
    """
    names = [o["name"] for o in rows]
    if not names:
        return
    today = getdate(nowdate())
    can_open = {}

    def openable(doctype, name):
        key = (doctype, name)
        if key not in can_open:
            can_open[key] = bool(frappe.has_permission(doctype, "read", doc=name))
        return can_open[key]

    waiting = defaultdict(list)
    po_rows = frappe.db.sql("""
        SELECT po.name, po.supplier_name, po.is_subcontracted, poi.sales_order,
               SUM(CASE WHEN po.is_subcontracted THEN IFNULL(poi.fg_item_qty, poi.qty) ELSE poi.qty END) AS qty,
               SUM(IFNULL(poi.received_qty, 0)) AS received, MAX(poi.uom) AS uom, MIN(poi.schedule_date) AS due
        FROM `tabPurchase Order Item` poi JOIN `tabPurchase Order` po ON po.name = poi.parent
        WHERE poi.sales_order IN %(sos)s AND po.docstatus = 1
          AND po.status NOT IN ('Closed', 'Completed', 'Cancelled', 'Delivered')
        GROUP BY po.name, po.supplier_name, po.is_subcontracted, poi.sales_order
    """, {"sos": tuple(names)}, as_dict=True)
    po_so = defaultdict(set)
    for r in po_rows:
        po_so[r.name].add(r.sales_order)
    scos = {}
    if po_so:
        for r in frappe.db.sql("""
            SELECT sco.name, sco.supplier_name, sco.purchase_order, SUM(sci.qty) AS qty,
                   SUM(IFNULL(sci.received_qty, 0)) AS received, MAX(sci.stock_uom) AS uom, MIN(sci.schedule_date) AS due
            FROM `tabSubcontracting Order` sco JOIN `tabSubcontracting Order Item` sci ON sci.parent = sco.name
            WHERE sco.purchase_order IN %(pos)s AND sco.docstatus = 1 AND sco.status NOT IN ('Completed', 'Closed', 'Cancelled')
            GROUP BY sco.name, sco.supplier_name, sco.purchase_order
        """, {"pos": tuple(po_so)}, as_dict=True):
            scos.setdefault(r.purchase_order, []).append(r)

    def add(so, kind, doctype, name, party, qty, received, uom, due, note=""):
        pending = flt(qty) - flt(received)
        if pending <= 0.001 or not openable(doctype, name):
            return
        due = getdate(due) if due else None
        waiting[so].append({"kind": kind, "doctype": doctype, "name": name,
                            "pending": flt(pending, 3), "qty": flt(qty, 3), "received": flt(received, 3), "uom": uom or "",
                            "due": str(due) if due else "", "overdue_days": (today - due).days if due and due < today else 0,
                            "note": note})

    for r in po_rows:
        if r.is_subcontracted and scos.get(r.name):
            # Shown as its Subcontract PO (users know the PO, not the SCO), with what
            # the jobber still owes on the PO's Subcontracting Orders.
            sc = scos[r.name]
            dues = [x.due for x in sc if x.due]
            add(r.sales_order, "jobber", "Purchase Order", r.name, r.supplier_name,
                sum(flt(x.qty) for x in sc), sum(flt(x.received) for x in sc), sc[0].uom, min(dues) if dues else None)
        else:
            add(r.sales_order, "jobber" if r.is_subcontracted else "supplier", "Purchase Order", r.name,
                r.supplier_name, r.qty, r.received, r.uom, r.due,
                note="Subcontracting Order not created yet" if r.is_subcontracted else "")

    embroidery = defaultdict(list)
    ewo_rows = frappe.db.sql("""
        SELECT ewo.name, ewo.work_type, COALESCE(NULLIF(ewo.full_piece_jobber, ''), ewo.panel_jobber) AS jobber, ewo.date,
               ewo.saels_order_id, ewo.purchase_order,
               SUM(i.ordered_qty) AS out_qty, SUM(IFNULL(i.received_qty, 0)) AS back_qty
        FROM `tabEmbroidery Work Order` ewo JOIN `tabEmbroidery Work Order Item` i ON i.parent = ewo.name
        WHERE ewo.docstatus = 1 AND (ewo.saels_order_id IN %(sos)s OR ewo.purchase_order IN %(pos)s)
        GROUP BY ewo.name, ewo.work_type, jobber, ewo.date, ewo.saels_order_id, ewo.purchase_order
    """, {"sos": tuple(names), "pos": tuple(po_so) or ("",)}, as_dict=True)
    for r in ewo_rows:
        if flt(r.out_qty) - flt(r.back_qty) <= 0.001 or not openable("Embroidery Work Order", r.name):
            continue
        sos = {r.saels_order_id} if r.saels_order_id else po_so.get(r.purchase_order, set())
        for so in sos:
            embroidery[so].append({"name": r.name, "work": "Panel" if "Panel" in (r.work_type or "") else "Full Piece",
                                   "out": flt(r.out_qty, 3), "back": flt(r.back_qty, 3),
                                   "since_days": (today - getdate(r.date)).days if r.date else None})

    for o in rows:
        so = o["name"]
        w = sorted(waiting.get(so, []), key=lambda x: (-x["overdue_days"], x["due"] or "9999"))
        late = None
        dues = [getdate(x["due"]) for x in w if x["due"]]
        if dues and o.get("delivery_date") and flt(o.get("per_delivered")) < 100 and max(dues) > getdate(o["delivery_date"]):
            late = {"expected": str(max(dues)), "order_due": str(getdate(o["delivery_date"]))}
        last_event = o.get("last_event_on")
        stale = (today - getdate(last_event)).days if last_event else None
        o["insights"] = {
            "waiting": w,
            "late": late,
            "embroidery": embroidery.get(so, []),
            "last_mile": {
                "ready_to_ship": flt(o.get("ready_to_ship_qty")),
                "draft_dns": [d for d in (o.get("draft_delivery_notes") or []) if openable("Delivery Note", d)],
                "draft_invoices": [d for d in (o.get("draft_invoices") or []) if openable("Sales Invoice", d)],
                "needs_invoice": flt(o.get("needs_invoice_qty")),
            },
            "stale_days": stale if (stale is not None and stale >= STALE_AFTER_DAYS
                                    and o.get("status") not in ("Completed", "Closed")) else None,
        }


def _has_bom_rm_shortage(sales_order_name):
    """
    True when at least one BOM item still pending on this Sales Order (qty >
    delivered_qty) has a raw material that is not yet physically in stock —
    see check_bom_raw_materials_in_stock. This is only ever called from the
    "newly_created" branch of _compute_stage_info, which is reached only when
    the order has no MR/PO/pick/receipt anywhere on it yet — so each BOM
    row's own qty - delivered_qty is exactly what's still needed, with no
    further netting against other documents required. Fails open (treats as
    fulfilled) on any lookup error so a bad BOM never breaks the tracker.
    """
    try:
        facts = getattr(frappe.local, "_of_facts", None)
        facts = facts if facts and sales_order_name in facts["fresh"] else None
        bom_rows = [r for r in _fact("items", sales_order_name, lambda: frappe.db.sql("""
            SELECT name AS so_item, item_code, bom_no, qty, delivered_qty
            FROM `tabSales Order Item`
            WHERE parent = %s AND bom_no IS NOT NULL AND bom_no != ''
        """, sales_order_name, as_dict=True)) if r.bom_no]

        for row in bom_rows:
            pl_qty = facts["pick_qty"].get(row.so_item, 0) if facts else frappe.db.sql("""
                SELECT SUM(CASE
                    WHEN pl.docstatus = 1 THEN GREATEST(0, IFNULL(pli.picked_qty, 0) - IFNULL(pli.delivered_qty, 0))
                    WHEN pl.docstatus = 0 THEN IFNULL(pli.qty, 0)
                    ELSE 0 END) AS qty
                FROM `tabPick List Item` pli
                JOIN `tabPick List` pl ON pl.name = pli.parent
                WHERE pli.sales_order_item = %s AND pl.docstatus < 2
            """, row.so_item)[0][0] or 0.0

            qty_needed = flt(row.qty) - flt(row.delivered_qty) - flt(pl_qty)
            if qty_needed <= 0:
                continue
            # Scoped to this order: material sitting in the warehouse for a
            # DIFFERENT Sales Order must not make this one's action read
            # "Create Subcontract PO" while its own Raw Material Pipeline
            # shows Shortage for the same item. BOM explosion / stock snapshot
            # is shared request-wide (default _request_bom_cache) so the same
            # BOM isn't re-read once per order.
            is_fulfilled, _shortages = check_bom_raw_materials_in_stock(
                row.bom_no, qty_needed, sales_order=sales_order_name)
            if not is_fulfilled:
                return True
        return False
    except Exception:
        frappe.log_error(title="Order Flow: RM shortage check failed",
                          message=frappe.get_traceback())
        return False


# what filter_tab_rows and the unseen counts in order_flow.js look at
_ACTIVITY_COUNT_FIELDS = ("doctype", "name", "sales_order", "docstatus", "so_docstatus", "is_subcontracted", "for_me", "seen_tabs")


@frappe.whitelist()
def get_activity(days=21, limit=80, merchandiser=None, scope="open", search=None, counts_only=0):
    """`counts_only`: the same rows with just what the page counts its badges by (_ACTIVITY_COUNT_FIELDS) — asked
    for while the stream is closed; opening it asks for the whole rows.

    The notification stream: what happened to the records the page is showing.

    Scope matters as much as content here. The stream is deliberately held to the
    same Sales Orders the tab tables are filtered to — same `days`, same `scope`,
    same `search` — so a tab never reports activity on orders the operator cannot
    see in front of them. Without that the feed drifts into a firehose of every
    event in the system and stops being readable. The page then narrows it once
    more per tab, to the doctypes that tab actually lists.

    Only milestones are returned (see _event_importance) — a document's creation,
    submission and cancellation each count once, but a plain re-save of an
    already-known draft does not spawn a new row (the underlying query reflects
    each document's current state, not its full revision history).

    `limit` is a per-doctype allowance rather than a global cut, because the page
    fans this single feed out across six tabs and a global cut lets a chatty
    doctype starve a quiet one. The SQL window is wider again so that trimming
    still leaves each doctype its full slice.
    """
    if not _reads_so():
        return []  # built on Sales Orders: nothing to show, not an error
    limit = int(limit)
    fetch_limit = min(max(limit * 20, 400), 3000)
    conditions = ["ev.ts >= %(from_date)s AND ev.ts < %(to_next)s"]
    params = {"from_date": _from_date(days), "to_next": _to_next(days), "limit": fetch_limit}

    # Hold the feed to the orders the tables are showing. Events with no Sales
    # Order of their own (embroidery stock transfers) are exempt — they are
    # matched by their tab's doctype list instead.
    so_conditions = ["so2.transaction_date >= %(from_date)s AND so2.transaction_date < %(to_next)s", _NOT_DISABLED_SO2]
    if scope == "open":
        so_conditions.append("so2.status NOT IN ('Closed', 'Completed', 'Cancelled')")
    if search:
        for idx, word in enumerate(search.strip().split()):
            param_key = f"q_{idx}"
            so_conditions.append(
                f"(so2.name LIKE %({param_key})s OR so2.customer_name LIKE %({param_key})s OR so2.customer LIKE %({param_key})s)")
            params[param_key] = f"%{word}%"

    conditions.append(f"""(
        ev.sales_order IS NULL
        OR ev.sales_order IN (
            SELECT so2.name FROM `tabSales Order` so2
            WHERE {' AND '.join(so_conditions)}
        )
    )""")

    # The dashboard's notification stream is intentionally unscoped for every
    # role — see the note above _event_relevance: merchandiser scoping belongs
    # only to get_pending_approvals() / the SO Approvals tab. Auto-restricting
    # this feed to the session user's own role (as used to happen here) meant a
    # Merchandiser User never saw a PO/MR/Receipt/etc. notification for any
    # customer not explicitly assigned to them — nearly every customer in this
    # system has no merchandiser assigned, so the stream was effectively empty.
    # Only an explicit `merchandiser` argument (an admin viewing "as" a specific
    # merchandiser) narrows it now; the viewer's own role never does.
    if merchandiser:
        conditions.append("""(
            cust.custom_merchandiser_user = %(merchandiser)s
            OR (
                (cust.custom_merchandiser_user IS NULL OR cust.custom_merchandiser_user = '')
                AND ev.doctype = 'Sales Order'
                AND ev.docstatus = 0
            )
        )""")
        params["merchandiser"] = merchandiser
    
    rows = frappe.db.sql(f"""
        SELECT ev.*, so.customer_name, so.status AS so_status, u.full_name AS owner_fullname,
               so.owner AS so_owner, so.workflow_state AS so_workflow_state,
               so.docstatus AS so_docstatus,
               IFNULL(po_sc.is_subcontracted, 0) AS is_subcontracted,
               po_sc.per_received AS po_per_received,
               po_sc.per_billed AS po_per_billed,
               cust.custom_merchandiser_user AS so_merchandiser
        FROM ({_EVENT_SQL}) ev
        LEFT JOIN `tabSales Order` so ON so.name = ev.sales_order
        LEFT JOIN `tabCustomer` cust ON cust.name = so.customer
        LEFT JOIN `tabUser` u ON u.name = ev.owner
        -- A subcontracting Purchase Order is Job Work, not buying: the Purchase
        -- Flow table excludes it, so the Purchase notifications must too.
        LEFT JOIN `tabPurchase Order` po_sc
               ON po_sc.name = ev.name AND ev.doctype = 'Purchase Order'
        WHERE {' AND '.join(conditions)}
        ORDER BY ev.ts DESC
        LIMIT %(limit)s
    """, params, as_dict=1)

    # This user's own seen marks, keyed per tab and per milestone — see _seen_key.
    seen_dict = _load_seen_dict()

    # Keep only real milestones, annotate seen status and what this means for
    # the session user.
    ctx = _user_context()
    # A user who cannot read invoices (e.g. Merchandiser User) is told an invoice was raised /
    # submitted, never paid / part-paid / overdue (invoice_money.py).
    from erp_dacsinc_custom.invoice_money import neutral_invoice_status
    no_inv_read = {dt for dt in ("Sales Invoice", "Purchase Invoice") if not frappe.has_permission(dt, "read")}
    important_rows = []
    for row in rows:
        important, label = _event_importance(row)
        if not important:
            continue
        if row.get("doctype") in no_inv_read:
            row["status"] = neutral_invoice_status(row.get("status"))

        # Seen is per tab, so the row carries the set of tabs it has been
        # cleared on rather than one flat flag.
        row["seen_tabs"] = {
            t: 1 for t in _ACTIVITY_TABS
            if _seen_key(t, row.get("doctype"), row.get("name"),
                         row.get("docstatus"), row.get("status")) in seen_dict
        }
        row["is_important"] = 1
        row["event_label"] = label
        row.update(_event_relevance(row, ctx))
        important_rows.append(row)

    # The page splits this one feed across six tabs, so a single global cut
    # would let a chatty doctype bury a quiet one: 26 comments and 9 draft
    # orders are enough to push every Job Work and Invoice event past a
    # limit of 60, leaving those tabs looking idle while work is happening.
    # Give each doctype its own newest slice instead, then cap the whole
    # payload so the response stays small.
    per_doctype = {}
    balanced = []
    for row in important_rows:                      # already newest-first
        dt = row.get("doctype")
        taken = per_doctype.get(dt, 0)
        if taken >= limit:
            continue
        per_doctype[dt] = taken + 1
        balanced.append(row)

    balanced = balanced[: limit * 6]
    if cint(counts_only):
        return [{f: row.get(f) for f in _ACTIVITY_COUNT_FIELDS} for row in balanced]
    return balanced


# --------------------------------------------------------------------------
# Tab 2 — Purchase flow
# --------------------------------------------------------------------------

# The supplier's bill no / date typed on a Purchase Receipt; the date is matched as shown on screen (dd-mm-yyyy)
_SUPPLIER_BILL_MATCH = ("IFNULL({a}.custom_supplier_invoice_no, '') LIKE {k} "
                        "OR IFNULL(DATE_FORMAT({a}.custom_supplier_invoice_date, '%%d-%%m-%%Y'), '') LIKE {k}")

def _search_or_item(conditions, params, search, word_match, doctype, alias, party):
    """A tab's search box. word_match: what one typed word ({k}) is looked up in, every word must match. Or: every word
    matches one item line of the document (item code / name), together with the document's own number and party. The
    document is picked in a subquery, so its figures stay those of the whole document."""
    words = cstr(search).split()
    if not words:
        return
    keys = []
    for idx, word in enumerate(words):
        params[f"q_{idx}"] = f"%{word}%"
        keys.append(f"%(q_{idx})s")
    fields = " AND ".join(f"({word_match.format(k=k)})" for k in keys)
    line = " AND ".join(f"(i.item_code LIKE {k} OR i.item_name LIKE {k} OR h.name LIKE {k} OR h.{party}_name LIKE {k})" for k in keys)
    conditions.append(f"""(({fields}) OR {alias}.name IN (SELECT i.parent FROM `tab{doctype} Item` i
        JOIN `tab{doctype}` h ON h.name = i.parent WHERE {line}))""")


# Purchase Flow / Job Work search boxes: doctype -> what one item line (i), its document (h) and supplier (s) match on
_PURCHASE_SEARCH = {
    # fg_item: a subcontract PO's own item is the stitching charge, the garment is its finished good
    "Purchase Order": ("LEFT JOIN `tabItem` fg ON fg.name = i.fg_item",
                       "i.sales_order LIKE {k} OR i.item_code LIKE {k} OR i.item_name LIKE {k}"
                       " OR i.fg_item LIKE {k} OR fg.item_name LIKE {k} OR h.order_confirmation_no LIKE {k}"),
    "Purchase Receipt": ("", "i.item_code LIKE {k} OR i.item_name LIKE {k} OR " + _SUPPLIER_BILL_MATCH.format(a="h", k="{k}")),
    # the bill no / date of a job-work receipt is on the Purchase Receipt made with it
    "Subcontracting Receipt": ("LEFT JOIN `tabPurchase Receipt` lpr ON lpr.subcontracting_receipt = h.name",
                               "i.item_code LIKE {k} OR i.item_name LIKE {k} OR "
                               + _SUPPLIER_BILL_MATCH.format(a="lpr", k="{k}")),
}


def _purchase_search(conditions, params, search, doctype, alias, extra=""):
    """Every typed word must match the document, its supplier or the same item line. The document is picked in a
    subquery, so a search on an item still shows the whole document's qty, not only the matching lines'."""
    words = cstr(search).split()
    if not words:
        return
    join, fields = _PURCHASE_SEARCH[doctype]
    match = f"(h.name LIKE {{k}} OR h.supplier LIKE {{k}} OR s.supplier_name LIKE {{k}} OR {fields}{extra})"
    for idx, word in enumerate(words):
        params[f"ps_{idx}"] = f"%{word}%"
    where = " AND ".join(match.format(k=f"%(ps_{idx})s") for idx in range(len(words)))
    conditions.append(f"""{alias}.name IN (SELECT i.parent FROM `tab{doctype} Item` i
        JOIN `tab{doctype}` h ON h.name = i.parent
        LEFT JOIN `tabSupplier` s ON s.name = h.supplier {join}
        WHERE {where})""")


@frappe.whitelist()
def get_purchase_flow(days=120, search=None, scope="open", merchandiser=None,
                       po_page=1, po_page_size=100, mr_page=1, mr_page_size=100,
                       receipt_page=1, receipt_page_size=100, bill_page=1, bill_page_size=100,
                       po_docstatus=None, receipt_docstatus=None):
    """Purchase Orders with their receipt progress, tied back to the Sales Order.

    Returns four independently-paginated sub-lists (material_requests,
    purchase_orders, receipts, bill_orders) — one per sub-tab in the UI —
    each its own {"rows", "total", "page", "page_size"} envelope, since a
    Sales Order can be far along on POs while its MRs/receipts sub-tab has a
    totally different page count.
    """
    _guard("purchase")
    _guard_tab("purchase")
    conditions = ["po.docstatus < 2", "po.transaction_date >= %(from_date)s AND po.transaction_date < %(to_next)s", "IFNULL(po.is_subcontracted, 0) = 0", _NOT_DISABLED_SO]
    params = {"from_date": _from_date(days), "to_next": _to_next(days)}

    if scope == "open":
        conditions.append("po.status NOT IN ('Closed', 'Completed', 'Cancelled')")
        conditions.append("(poi.sales_order IS NULL OR poi.sales_order = '' OR so.status NOT IN ('Closed', 'Completed', 'Cancelled'))")
    elif scope == "mine":
        conditions.append("po.owner = %(me)s")
        params["me"] = frappe.session.user

    _purchase_search(conditions, params, search, "Purchase Order", "po", " OR h.custom_lr_number LIKE {k}")
    # A plain Merchandiser User only sees the lines of a PO/MR/Receipt that
    # are for their own customers — same is_scoped_to_own_customers guard as
    # Tracker/Approval/Billing (see order_flow_permissions.py). Because these
    # are header+item JOIN queries GROUPed by the document, adding this to
    # the WHERE clause does double duty: a PO with none of its lines tied to
    # one of the merchandiser's customers disappears from the list entirely
    # (every joined item-row gets filtered out, so GROUP BY produces nothing
    # for it), and a PO that DOES have some matching lines still shows, but
    # its GROUP_CONCAT/SUM aggregates roll up only the matching lines — the
    # merchandiser sees "their" portion of a shared PO, not the whole
    # company's. Applied identically to every sub-list below (they all
    # already JOIN through to `cust` the same way).
    if is_scoped_to_own_customers("purchase"):
        params["merch_scope"] = frappe.session.user
        conditions.append(_merch_scope_so())
        # a Merchandiser sees only Subcontract POs (same as the Purchase Order list hook)
        conditions.append("po.is_subcontracted = 1")

    _po_from_join = """`tabPurchase Order Item` poi
        JOIN `tabPurchase Order` po ON po.name = poi.parent
        LEFT JOIN `tabSupplier` sup ON sup.name = po.supplier
        LEFT JOIN `tabSales Order` so ON so.name = poi.sales_order
        LEFT JOIN `tabCustomer` cust ON cust.name = so.customer"""
    po_docstatus_counts = _docstatus_pill_counts(
        [("po.name", "po.docstatus", _po_from_join, conditions)], params)
    po_list_conditions = _with_docstatus(conditions, "po.docstatus", po_docstatus)
    # the PO table's own filters — not applied to `conditions`, which the To Bill list shares
    _add_po_filters(po_list_conditions, "purchase.po")
    _add_party_filter(po_list_conditions, params, supplier="po.supplier", customer="so.customer", list_key="purchase.po")

    purchase_orders = _paged_query(f"""
        SELECT po.name, po.transaction_date, po.schedule_date, po.status, po.docstatus,
               po.supplier, sup.supplier_name, po.is_subcontracted, po.currency,
               po.per_received, po.per_billed, po.grand_total,
               po.order_confirmation_no, po.order_confirmation_date, po.owner,
               po.custom_lr_number, po.custom_lr_date,
               GROUP_CONCAT(DISTINCT poi.sales_order ORDER BY poi.sales_order SEPARATOR ', ') AS sales_orders,
               GROUP_CONCAT(DISTINCT so.customer_name ORDER BY so.customer_name SEPARATOR ', ') AS so_customer_names,
               COUNT(DISTINCT poi.item_code) AS item_count,
               SUM(CASE WHEN po.is_subcontracted = 1 THEN poi.fg_item_qty ELSE poi.qty END) AS qty,
               SUM(poi.received_qty) AS received_qty
        FROM {_po_from_join}
        WHERE {' AND '.join(po_list_conditions)}
        GROUP BY po.name, po.transaction_date, po.schedule_date, po.status, po.docstatus,
                 po.supplier, sup.supplier_name, po.is_subcontracted, po.currency,
                 po.per_received, po.per_billed, po.grand_total,
                 po.order_confirmation_no, po.order_confirmation_date, po.owner,
                 po.custom_lr_number, po.custom_lr_date
        ORDER BY po.transaction_date DESC, po.name DESC
    """, params, po_page, po_page_size)
    purchase_orders["docstatus_counts"] = po_docstatus_counts
    purchase_orders["filter_options"] = _filter_options("purchase.po", [(_po_from_join, po_list_conditions)], params, {"supplier": ("po.supplier", "Supplier"), "customer": ("so.customer", "Customer")})

    # "To Bill" sub-tab: submitted Purchase Receipts with something still to bill — the supplier's bill
    # is made from the receipt (ERPNext's standard: the bill's lines carry purchase_receipt / pr_detail,
    # so it clears Stock Received But Not Billed and the receipt turns Completed). Goods sent back on a
    # Purchase Return against the receipt are not billed (ERPNext's make_purchase_invoice leaves out the
    # returned qty); a fully returned receipt is not listed. Its own independently-paginated list.
    bill_conditions = ["pr.docstatus = 1", "IFNULL(pr.is_return, 0) = 0", "pr.per_billed < 99.99",
                       "IFNULL(pr.per_returned, 0) < 99.99",
                       "pr.status NOT IN ('Closed', 'Cancelled', 'Return Issued')", "IFNULL(pr.is_subcontracted, 0) = 0",
                       "pr.posting_date >= %(from_date)s AND pr.posting_date < %(to_next)s", _NOT_DISABLED_SO]
    _purchase_search(bill_conditions, params, search, "Purchase Receipt", "pr",
                     " OR i.purchase_order LIKE {k} OR i.sales_order LIKE {k}")
    if is_scoped_to_own_customers("purchase"):
        bill_conditions.append(_merch_scope_so())
    _add_party_filter(bill_conditions, params, supplier="pr.supplier", list_key="purchase.bill")
    _bill_from_join = """`tabPurchase Receipt Item` pri
        JOIN `tabPurchase Receipt` pr ON pr.name = pri.parent
        LEFT JOIN `tabSupplier` sup ON sup.name = pr.supplier
        LEFT JOIN `tabSales Order` so ON so.name = pri.sales_order
        LEFT JOIN `tabCustomer` cust ON cust.name = so.customer"""
    bill_filter_options = _filter_options("purchase.bill", [(_bill_from_join, bill_conditions)], params,
                                          {"supplier": ("pr.supplier", "Supplier")})
    bill_orders = _paged_query(f"""
        SELECT pr.name, pr.posting_date, pr.status, pr.docstatus, pr.supplier, sup.supplier_name,
               pr.currency, pr.grand_total, pr.per_billed, pr.per_returned, pr.owner,
               pr.custom_supplier_invoice_no, pr.custom_supplier_invoice_date, pr.supplier_delivery_note,
               pr.lr_no, pr.lr_date,
               GROUP_CONCAT(DISTINCT pri.purchase_order ORDER BY pri.purchase_order SEPARATOR ', ') AS purchase_orders,
               GROUP_CONCAT(DISTINCT pri.sales_order ORDER BY pri.sales_order SEPARATOR ', ') AS sales_orders,
               GROUP_CONCAT(DISTINCT so.customer_name ORDER BY so.customer_name SEPARATOR ', ') AS so_customer_names,
               COUNT(DISTINCT pri.item_code) AS item_count,
               SUM(pri.qty) AS qty, SUM(IFNULL(pri.returned_qty, 0)) AS returned_qty,
               SUM(GREATEST((pri.qty - IFNULL(pri.returned_qty, 0)) * pri.rate - IFNULL(pri.billed_amt, 0), 0)) AS to_bill_value
        FROM {_bill_from_join}
        WHERE {' AND '.join(bill_conditions)}
        GROUP BY pr.name, pr.posting_date, pr.status, pr.docstatus, pr.supplier, sup.supplier_name,
                 pr.currency, pr.grand_total, pr.per_billed, pr.per_returned, pr.owner,
                 pr.custom_supplier_invoice_no, pr.custom_supplier_invoice_date, pr.supplier_delivery_note,
                 pr.lr_no, pr.lr_date
        ORDER BY pr.posting_date ASC, pr.name ASC
    """, params, bill_page, bill_page_size)

    mr_conditions = ["mr.docstatus < 2", "mr.transaction_date >= %(from_date)s AND mr.transaction_date < %(to_next)s", _NOT_DISABLED_SO]
    if scope == "open":
        mr_conditions.append("mr.status NOT IN ('Received', 'Stopped', 'Cancelled')")
        mr_conditions.append("(mri.sales_order IS NULL OR mri.sales_order = '' OR so.status NOT IN ('Closed', 'Completed', 'Cancelled'))")
    elif scope == "mine":
        mr_conditions.append("mr.owner = %(me)s")
    if search:
        for idx, word in enumerate(search.strip().split()):
            param_key = f"q_{idx}"
            mr_conditions.append(f"(mr.name LIKE %({param_key})s OR mri.sales_order LIKE %({param_key})s OR mri.item_code LIKE %({param_key})s)")
            params[param_key] = f"%{word}%"
    if is_scoped_to_own_customers("purchase"):
        mr_conditions.append(_merch_scope_so())

    pr_conditions = ["pr.docstatus < 2", "pr.posting_date >= %(from_date)s AND pr.posting_date < %(to_next)s", "IFNULL(pr.is_subcontracted, 0) = 0", _NOT_DISABLED_SO]
    scr_conditions = ["scr.docstatus < 2", "scr.posting_date >= %(from_date)s AND scr.posting_date < %(to_next)s", _NOT_DISABLED_SO]
    _add_party_filter(pr_conditions, params, supplier="pr.supplier", list_key="purchase.receipt")
    _add_party_filter(scr_conditions, params, supplier="scr.supplier", list_key="purchase.receipt")
    _add_status_filter(pr_conditions, "purchase.receipt", "pr")
    _add_status_filter(scr_conditions, "purchase.receipt", "scr")
    # returns (goods sent back) are kept apart: listed only under Billing › Returns
    if cstr(_tf("purchase.receipt").get("status")) != "returns":
        pr_conditions.append("IFNULL(pr.is_return, 0) = 0")
        scr_conditions.append("IFNULL(scr.is_return, 0) = 0")
    if scope == "open":
        # a receipt is open while it is not fully billed — whatever its Sales Order's status (the customer
        # side can be delivered and billed while the supplier's / jobber's bill is still pending)
        pr_conditions.append("pr.status NOT IN ('Completed', 'Cancelled', 'Closed', 'Return')")  # a submitted return is done
        scr_conditions.append("scr.status NOT IN ('Completed', 'Cancelled', 'Closed', 'Return')")
    elif scope == "mine":
        pr_conditions.append("pr.owner = %(me)s")
        scr_conditions.append("scr.owner = %(me)s")
    _purchase_search(pr_conditions, params, search, "Purchase Receipt", "pr")
    _purchase_search(scr_conditions, params, search, "Subcontracting Receipt", "scr")
    if is_scoped_to_own_customers("purchase"):
        pr_conditions.append(_merch_scope_so())
        scr_conditions.append(_merch_scope_so())

    _pr_from_join = """`tabPurchase Receipt Item` pri
        JOIN `tabPurchase Receipt` pr ON pr.name = pri.parent
        LEFT JOIN `tabSupplier` sup ON sup.name = pr.supplier
        LEFT JOIN `tabSales Order` so ON so.name = pri.sales_order
        LEFT JOIN `tabCustomer` cust ON cust.name = so.customer"""
    _scr_from_join = """`tabSubcontracting Receipt Item` scri
        JOIN `tabSubcontracting Receipt` scr ON scr.name = scri.parent
        LEFT JOIN `tabPurchase Order Item` poi ON poi.name = scri.purchase_order_item
        LEFT JOIN `tabSupplier` sup ON sup.name = scr.supplier
        LEFT JOIN `tabSales Order` so ON so.name = poi.sales_order
        LEFT JOIN `tabCustomer` cust ON cust.name = so.customer"""
    receipt_docstatus_counts = _docstatus_pill_counts([
        ("pr.name", "pr.docstatus", _pr_from_join, pr_conditions),
        ("scr.name", "scr.docstatus", _scr_from_join, scr_conditions),
    ], params)
    pr_list_conditions = _with_docstatus(pr_conditions, "pr.docstatus", receipt_docstatus)
    scr_list_conditions = _with_docstatus(scr_conditions, "scr.docstatus", receipt_docstatus)

    receipts = _paged_query(f"""
        (SELECT 'Purchase Receipt' AS doctype, pr.name, pr.posting_date, pr.status, pr.docstatus,
                pr.supplier, sup.supplier_name, pr.is_subcontracted, pr.currency, pr.grand_total,
                pr.owner AS owner,
                GROUP_CONCAT(DISTINCT pri.sales_order ORDER BY pri.sales_order SEPARATOR ', ') AS sales_orders,
                GROUP_CONCAT(DISTINCT so.customer_name ORDER BY so.customer_name SEPARATOR ', ') AS so_customer_names,
                GROUP_CONCAT(DISTINCT pri.purchase_order ORDER BY pri.purchase_order SEPARATOR ', ') AS purchase_orders,
                SUM(pri.received_qty) AS qty, NULL AS linked_pr, MAX(IFNULL(pr.is_return, 0)) AS is_return,
                pr.custom_supplier_invoice_no, pr.custom_supplier_invoice_date
         FROM {_pr_from_join}
         WHERE {' AND '.join(pr_list_conditions)}
         GROUP BY pr.name, pr.posting_date, pr.status, pr.docstatus, pr.supplier,
                  sup.supplier_name, pr.is_subcontracted, pr.currency, pr.grand_total, pr.owner,
                  pr.custom_supplier_invoice_no, pr.custom_supplier_invoice_date)

        UNION ALL

        (SELECT 'Subcontracting Receipt', scr.name, scr.posting_date, scr.status, scr.docstatus,
                scr.supplier, sup.supplier_name, 1, NULL, NULL,
                scr.owner,
                GROUP_CONCAT(DISTINCT poi.sales_order ORDER BY poi.sales_order SEPARATOR ', '),
                GROUP_CONCAT(DISTINCT so.customer_name ORDER BY so.customer_name SEPARATOR ', '),
                GROUP_CONCAT(DISTINCT scri.purchase_order ORDER BY scri.purchase_order SEPARATOR ', '),
                SUM(scri.qty),
                (SELECT pr2.name FROM `tabPurchase Receipt` pr2
                 WHERE pr2.subcontracting_receipt = scr.name LIMIT 1), MAX(IFNULL(scr.is_return, 0)),
                NULL, NULL
         FROM {_scr_from_join}
         WHERE {' AND '.join(scr_list_conditions)}
         GROUP BY scr.name, scr.posting_date, scr.status, scr.docstatus, scr.supplier, sup.supplier_name, scr.owner)

        ORDER BY posting_date DESC
    """, params, receipt_page, receipt_page_size)
    # a job-work receipt's supplier bill is on the Purchase Receipt made with it
    linked = [r.linked_pr for r in receipts["rows"] if r.linked_pr]
    bills = {b.name: b for b in frappe.get_all("Purchase Receipt", {"name": ["in", linked]},
             ["name", "custom_supplier_invoice_no", "custom_supplier_invoice_date"])} if linked else {}
    for r in receipts["rows"]:
        if r.linked_pr in bills:
            r.update({k: bills[r.linked_pr][k] for k in ("custom_supplier_invoice_no", "custom_supplier_invoice_date")})
    receipts["docstatus_counts"] = receipt_docstatus_counts
    receipts["return_count"] = cint(frappe.db.sql("""SELECT
        (SELECT COUNT(*) FROM `tabPurchase Receipt` WHERE docstatus = 1 AND IFNULL(is_return, 0) = 1
            AND IFNULL(is_subcontracted, 0) = 0 AND posting_date >= %(from_date)s AND posting_date < %(to_next)s)
        + (SELECT COUNT(*) FROM `tabSubcontracting Receipt` WHERE docstatus = 1 AND IFNULL(is_return, 0) = 1
            AND posting_date >= %(from_date)s AND posting_date < %(to_next)s)""", params)[0][0])
    receipts["filter_options"] = _filter_options("purchase.receipt", [(_pr_from_join, pr_conditions), (_scr_from_join, scr_conditions)],
                                                 params, {"supplier": ("sup.name", "Supplier")})

    bill_orders["filter_options"] = bill_filter_options
    _attach_creator_names(purchase_orders["rows"], bill_orders["rows"], receipts["rows"])

    draft_pis = frappe.db.sql("""
        SELECT pii.purchase_order, pi.name
        FROM `tabPurchase Invoice Item` pii
        JOIN `tabPurchase Invoice` pi ON pi.name = pii.parent
        WHERE pi.docstatus = 0 AND pii.purchase_order IS NOT NULL AND pii.purchase_order != ''
    """, as_dict=1)
    
    po_draft_pi = {}
    for d in draft_pis:
        po_draft_pi[d.purchase_order] = d.name

    for p in purchase_orders["rows"]:
        p["draft_invoice"] = po_draft_pi.get(p.name)
    pr_draft_pi = {d.purchase_receipt: d.name for d in frappe.db.sql("""
        SELECT pii.purchase_receipt, pi.name
        FROM `tabPurchase Invoice Item` pii
        JOIN `tabPurchase Invoice` pi ON pi.name = pii.parent
        WHERE pi.docstatus = 0 AND IFNULL(pii.purchase_receipt, '') != ''
    """, as_dict=1)}
    for p in bill_orders["rows"]:
        p["draft_invoice"] = pr_draft_pi.get(p.name)

    po_agg = frappe.db.sql(f"""
        SELECT
            SUM(CASE WHEN x.status IN ('To Receive and Bill', 'To Receive') THEN 1 ELSE 0 END) AS open_count,
            SUM(x.grand_total) AS total_ordered
        FROM (
            SELECT DISTINCT po.name, po.status, po.grand_total
            FROM `tabPurchase Order Item` poi
            JOIN `tabPurchase Order` po ON po.name = poi.parent
            LEFT JOIN `tabSupplier` sup ON sup.name = po.supplier
            LEFT JOIN `tabSales Order` so ON so.name = poi.sales_order
            LEFT JOIN `tabCustomer` cust ON cust.name = so.customer
            WHERE {' AND '.join(conditions)}
        ) x
    """, params, as_dict=1)[0]

    return {
        "purchase_orders": purchase_orders,
        "receipts": receipts,
        "bill_orders": bill_orders,
        "metrics": {
            "open_pos": cint(po_agg.open_count),
            "total_ordered": flt(po_agg.total_ordered),
        },
    }


# --------------------------------------------------------------------------
# Tab 3 — Job work (subcontracting + embroidery)
# --------------------------------------------------------------------------

# An Embroidery Work Order reaches its Sales Order one of two ways: through
# the Purchase Order that raised it (poi.sales_order), or directly, when it
# was sent from the Sales Order's own stock (saels_order_id, no Purchase
# Order — see so_embroidery). `so` below is whichever applies, so the
# open-order, disabled-order and merchandiser conditions treat both the same.
_EWO_FROM_JOIN = """`tabEmbroidery Work Order` ewo
        LEFT JOIN `tabSupplier` fp ON fp.name = ewo.full_piece_jobber
        LEFT JOIN `tabSupplier` pn ON pn.name = ewo.panel_jobber
        LEFT JOIN `tabPurchase Order` po ON po.name = ewo.purchase_order
        LEFT JOIN `tabSupplier` po_sup ON po_sup.name = po.supplier
        LEFT JOIN `tabPurchase Order Item` poi ON poi.parent = ewo.purchase_order
        LEFT JOIN `tabSales Order` so ON so.name = COALESCE(NULLIF(ewo.saels_order_id, ''), poi.sales_order)
        LEFT JOIN `tabCustomer` cust ON cust.name = so.customer"""


# An Embroidery Work Order's own `status` stays "Open" for its whole life
# (and per_received is never updated), so "finished" has to be read from the
# work itself: a Full Piece job is done once every piece is received back; a
# Panel job once its stage is "Returned to Jobber (Closed)". Used by the Open
# filter, the Job Work count, and the tracker's Embroidery / In Job Work stage.
_EWO_OPEN_SQL = """(
    (ewo.work_type = 'Panel Job Work' AND IFNULL(ewo.panel_stage, '') != 'Returned to Jobber (Closed)')
    OR (ewo.work_type != 'Panel Job Work' AND EXISTS (
        SELECT 1 FROM `tabEmbroidery Work Order Item` c_open
        WHERE c_open.parent = ewo.name AND c_open.ordered_qty - IFNULL(c_open.received_qty, 0) > 0.001))
)"""


_EWO_STAGES = {
    "ewo_fp": ("Sent to Full Piece Jobber", "Received from Full Piece Jobber"),
    "ewo_pn": ("Pending Process Start", "Received from Jobber (Internal)", "Sent to Panel Jobber",
               "Received from Panel Jobber", "Returned to Jobber (Closed)"),
}


def _ewo_lists(days=180, search=None, scope="open", scope_tab="jobwork",
               fp_page=1, fp_page_size=100, pn_page=1, pn_page_size=100,
               fp_docstatus=None, pn_docstatus=None):
    """
    Full Piece and Panel Embroidery Work Orders as two independently paged
    lists — shared by the Job Work tab and the Sales Tracker's Embroidery
    subtabs so both show the same rows for the same filters.

    `scope_tab` is whose of_tab_<tab>_roles decide merchandiser scoping: a
    plain Merchandiser User sees only work orders for their own customers'
    orders (or orders they raised), on whichever tab asked.

    Returns {"ewo_fp", "ewo_pn", "active_count"}.
    """
    # Full Piece and Panel only: a Stock Transfer work order is listed on the Embroidery Transfers tab
    conditions = ["ewo.docstatus < 2", "ewo.work_type IN ('Full Piece Job Work', 'Panel Job Work')",
                  "ewo.date >= %(from_date)s AND ewo.date < %(to_next)s", _NOT_DISABLED_SO]
    params = {"from_date": _from_date(days), "to_next": _to_next(days)}

    if scope == "open":
        conditions.append("ewo.status NOT IN ('Closed', 'Completed', 'Cancelled')")
        conditions.append(_EWO_OPEN_SQL)
        # A PO that no longer exists (deleted) leaves po.status NULL — still
        # unfinished work at the jobber, so it must not silently drop out.
        conditions.append("(ewo.purchase_order IS NULL OR ewo.purchase_order = '' OR po.name IS NULL OR po.status NOT IN ('Closed', 'Completed', 'Cancelled'))")
        conditions.append("(so.name IS NULL OR so.status NOT IN ('Closed', 'Completed', 'Cancelled'))")
    elif scope == "mine":
        conditions.append("ewo.owner = %(me)s")
        params["me"] = frappe.session.user

    if search:
        for idx, word in enumerate(search.strip().split()):
            param_key = f"q_{idx}"
            conditions.append(f"""(ewo.name LIKE %({param_key})s OR ewo.purchase_order LIKE %({param_key})s
                                  OR so.name LIKE %({param_key})s OR so.customer_name LIKE %({param_key})s
                                  OR fp.supplier_name LIKE %({param_key})s OR pn.supplier_name LIKE %({param_key})s)""")
            params[param_key] = f"%{word}%"

    if is_scoped_to_own_customers(scope_tab):
        params["merch_scope"] = frappe.session.user
        conditions.append(_merch_scope_so())

    def _sql(conds):
        return f"""
            SELECT ewo.name, ewo.date, ewo.status, ewo.docstatus, ewo.work_type,
                   ewo.purchase_order, ewo.subcontracting_order, ewo.completed_on,
                   ewo.panel_stage, ewo.full_piece_stage, ewo.per_received,
                   ewo.panel_jobber, ewo.full_piece_jobber, ewo.owner AS owner, ewo.notes,
                   NULLIF(ewo.saels_order_id, '') AS direct_sales_order,
                   COALESCE(fp.supplier_name, pn.supplier_name) AS jobber_name,
                   po.supplier AS po_supplier, po_sup.supplier_name AS po_supplier_name,
                   -- 0 when the EWO points at a Purchase Order that was deleted:
                   -- the page then shows it as "(deleted)" instead of a dead link.
                   IF(IFNULL(ewo.purchase_order, '') = '' OR po.name IS NOT NULL, 1, 0) AS po_exists,
                   (SELECT SUM(c.ordered_qty) FROM `tabEmbroidery Work Order Item` c WHERE c.parent = ewo.name) AS ordered_qty,
                   (SELECT SUM(c.received_qty) FROM `tabEmbroidery Work Order Item` c WHERE c.parent = ewo.name) AS received_qty,
                   COALESCE(NULLIF(ewo.saels_order_id, ''),
                            (SELECT GROUP_CONCAT(DISTINCT poi2.sales_order ORDER BY poi2.sales_order SEPARATOR ', ')
                               FROM `tabPurchase Order Item` poi2 WHERE poi2.parent = ewo.purchase_order)) AS sales_orders,
                   GROUP_CONCAT(DISTINCT so.customer_name ORDER BY so.customer_name SEPARATOR ', ') AS so_customer_names
            FROM {_EWO_FROM_JOIN}
            WHERE {' AND '.join(conds)}
            GROUP BY ewo.name, ewo.date, ewo.status, ewo.docstatus, ewo.work_type,
                     ewo.purchase_order, ewo.subcontracting_order, ewo.completed_on,
                     ewo.panel_stage, ewo.full_piece_stage, ewo.per_received,
                     ewo.panel_jobber, ewo.full_piece_jobber, ewo.owner, ewo.saels_order_id,
                     fp.supplier_name, pn.supplier_name, po.name, po.supplier, po_sup.supplier_name
            ORDER BY ewo.date DESC
        """

    out = {}
    for key, work_type, page, page_size, docstatus in (
            ("ewo_fp", "Full Piece Job Work", fp_page, fp_page_size, fp_docstatus),
            ("ewo_pn", "Panel Job Work", pn_page, pn_page_size, pn_docstatus)):
        wt_params = {**params, "work_type": work_type}
        wt_conditions = conditions + ["ewo.work_type = %(work_type)s"]
        tkey = f"{scope_tab}.{key}"   # its own table's filters (_tf)
        _add_choice_filter(wt_conditions, tkey, "received", _tri("ewo.per_received"))
        _add_party_filter(wt_conditions, wt_params, customer="so.customer", list_key=tkey,
                          supplier="(ewo.panel_jobber = {p} OR ewo.full_piece_jobber = {p} OR po.supplier = {p})")
        stage_col = "ewo.full_piece_stage" if key == "ewo_fp" else "ewo.panel_stage"
        _add_value_filter(wt_conditions, wt_params, tkey, "stage", stage_col, _EWO_STAGES[key])
        counts = _docstatus_pill_counts([("ewo.name", "ewo.docstatus", _EWO_FROM_JOIN, wt_conditions)], wt_params)
        env = _paged_query(_sql(_with_docstatus(wt_conditions, "ewo.docstatus", docstatus)), wt_params, page, page_size)
        env["docstatus_counts"] = counts
        env["filter_options"] = _filter_options(tkey, [(_EWO_FROM_JOIN, wt_conditions)], wt_params, {
            "supplier": ("COALESCE(NULLIF(ewo.full_piece_jobber, ''), NULLIF(ewo.panel_jobber, ''), po.supplier)", "Supplier"),
            "customer": ("so.customer", "Customer"),
        })
        # Attached images / files per work order — thumbnails in the row.
        from erp_dacsinc_custom.so_embroidery import ewo_attachments
        files = ewo_attachments([r["name"] for r in env.get("rows") or []])
        for r in env.get("rows") or []:
            r["attachments"] = files.get(r["name"], [])
        out[key] = env

    out["active_count"] = cint(frappe.db.sql(f"""
        SELECT COUNT(DISTINCT CASE WHEN ewo.docstatus = 1 AND {_EWO_OPEN_SQL} THEN ewo.name END)
        FROM {_EWO_FROM_JOIN}
        WHERE {' AND '.join(conditions)}
    """, params)[0][0])
    return out


@frappe.whitelist()
def get_jobwork_flow(days=180, search=None, scope="open", merchandiser=None,
                      po_page=1, po_page_size=100, receipt_page=1, receipt_page_size=100,
                      ewo_fp_page=1, ewo_fp_page_size=100, ewo_pn_page=1, ewo_pn_page_size=100,
                      po_docstatus=None, receipt_docstatus=None,
                      ewo_fp_docstatus=None, ewo_pn_docstatus=None):
    """Subcontracting/Job Work POs with their receipt progress, tied back to the Sales Order.

    Four independently-paginated sub-lists (purchase_orders, receipts,
    ewo_fp, ewo_pn), same reasoning as get_purchase_flow — Full Piece and
    Panel embroidery work used to be one query the client split in Python by
    work_type, which meant pagination on the combined list could put every
    Full Piece row on a page with none of the Panel rows a user actually
    wanted, or vice versa.
    """
    _guard("jobwork")
    _guard_tab("jobwork")
    conditions = ["po.docstatus < 2", "po.transaction_date >= %(from_date)s AND po.transaction_date < %(to_next)s", "po.is_subcontracted = 1", _NOT_DISABLED_SO]
    params = {"from_date": _from_date(days), "to_next": _to_next(days)}
    _add_party_filter(conditions, params, supplier="po.supplier", list_key="jobwork.po")
    _add_po_filters(conditions, "jobwork.po")
    _sco_exists = ("EXISTS (SELECT 1 FROM `tabSubcontracting Order` sco_f "
                   "WHERE sco_f.purchase_order = po.name AND sco_f.docstatus = 1)")
    _add_choice_filter(conditions, "jobwork.po", "sco", {"has": _sco_exists, "missing": f"NOT {_sco_exists}"})

    if scope == "open":
        conditions.append("po.status NOT IN ('Closed', 'Completed', 'Cancelled')")
        conditions.append("(poi.sales_order IS NULL OR poi.sales_order = '' OR so.status NOT IN ('Closed', 'Completed', 'Cancelled'))")
    elif scope == "mine":
        conditions.append("po.owner = %(me)s")
        params["me"] = frappe.session.user

    _purchase_search(conditions, params, search, "Purchase Order", "po")
    # Same is_scoped_to_own_customers guard as Tracker/Approval/Billing/
    # Purchase — see the detailed comment in get_purchase_flow. A plain
    # Merchandiser User only sees the lines of a subcontract PO/Receipt/EWO
    # tied to their own customers; a PO/Receipt spanning several customers
    # still shows, but its rolled-up GROUP_CONCAT/SUM figures cover only the
    # matching lines.
    if is_scoped_to_own_customers("jobwork"):
        params["merch_scope"] = frappe.session.user
        conditions.append(_merch_scope_so())

    _po_from_join = """`tabPurchase Order Item` poi
        JOIN `tabPurchase Order` po ON po.name = poi.parent
        LEFT JOIN `tabSupplier` sup ON sup.name = po.supplier
        LEFT JOIN `tabSales Order` so ON so.name = poi.sales_order
        LEFT JOIN `tabCustomer` cust ON cust.name = so.customer"""
    po_docstatus_counts = _docstatus_pill_counts(
        [("po.name", "po.docstatus", _po_from_join, conditions)], params)
    po_list_conditions = _with_docstatus(conditions, "po.docstatus", po_docstatus)

    purchase_orders = _paged_query(f"""
        SELECT po.name, po.transaction_date, po.schedule_date, po.status, po.docstatus,
               po.supplier, sup.supplier_name, po.is_subcontracted, po.currency,
               po.per_received, po.per_billed, po.grand_total, po.owner,
               po.order_confirmation_no, po.order_confirmation_date,
               (SELECT sco.name FROM `tabSubcontracting Order` sco
                WHERE sco.purchase_order = po.name AND sco.docstatus = 1 LIMIT 1) AS sco_name,
               (SELECT sco.name FROM `tabSubcontracting Order` sco
                WHERE sco.purchase_order = po.name AND sco.docstatus = 0 LIMIT 1) AS sco_draft,
               GROUP_CONCAT(DISTINCT poi.sales_order ORDER BY poi.sales_order SEPARATOR ', ') AS sales_orders,
               GROUP_CONCAT(DISTINCT so.customer_name ORDER BY so.customer_name SEPARATOR ', ') AS so_customer_names,
               COUNT(DISTINCT poi.item_code) AS item_count,
               SUM(poi.fg_item_qty) AS qty,
               SUM(poi.received_qty) AS received_qty
        FROM {_po_from_join}
        WHERE {' AND '.join(po_list_conditions)}
        GROUP BY po.name, po.transaction_date, po.schedule_date, po.status, po.docstatus,
                 po.supplier, sup.supplier_name, po.is_subcontracted, po.currency,
                 po.per_received, po.per_billed, po.grand_total, po.owner,
                 po.order_confirmation_no, po.order_confirmation_date
        ORDER BY po.transaction_date DESC, po.name DESC
    """, params, po_page, po_page_size)
    purchase_orders["docstatus_counts"] = po_docstatus_counts
    purchase_orders["filter_options"] = _filter_options("jobwork.po", [(_po_from_join, po_list_conditions)], params, {"supplier": ("po.supplier", "Supplier")})

    pr_conditions = ["pr.docstatus < 2", "pr.posting_date >= %(from_date)s AND pr.posting_date < %(to_next)s", "pr.is_subcontracted = 1", _NOT_DISABLED_SO]
    scr_conditions = ["scr.docstatus < 2", "scr.posting_date >= %(from_date)s AND scr.posting_date < %(to_next)s", _NOT_DISABLED_SO]
    _add_party_filter(pr_conditions, params, supplier="pr.supplier", list_key="jobwork.receipt")
    _add_party_filter(scr_conditions, params, supplier="scr.supplier", list_key="jobwork.receipt")
    _add_status_filter(pr_conditions, "jobwork.receipt", "pr")
    _add_status_filter(scr_conditions, "jobwork.receipt", "scr")

    if scope == "open":
        # a receipt is open while it is not fully billed — whatever its Sales Order's status (the customer
        # side can be delivered and billed while the supplier's / jobber's bill is still pending)
        pr_conditions.append("pr.status NOT IN ('Completed', 'Cancelled', 'Closed', 'Return')")  # a submitted return is done
        scr_conditions.append("scr.status NOT IN ('Completed', 'Cancelled', 'Closed', 'Return')")
    elif scope == "mine":
        pr_conditions.append("pr.owner = %(me)s")
        scr_conditions.append("scr.owner = %(me)s")

    _purchase_search(pr_conditions, params, search, "Purchase Receipt", "pr")
    _purchase_search(scr_conditions, params, search, "Subcontracting Receipt", "scr")
    if is_scoped_to_own_customers("jobwork"):
        pr_conditions.append(_merch_scope_so())
        scr_conditions.append(_merch_scope_so())

    _pr_from_join = """`tabPurchase Receipt Item` pri
        JOIN `tabPurchase Receipt` pr ON pr.name = pri.parent
        LEFT JOIN `tabSupplier` sup ON sup.name = pr.supplier
        LEFT JOIN `tabSales Order` so ON so.name = pri.sales_order
        LEFT JOIN `tabCustomer` cust ON cust.name = so.customer"""
    _scr_from_join = """`tabSubcontracting Receipt Item` scri
        JOIN `tabSubcontracting Receipt` scr ON scr.name = scri.parent
        LEFT JOIN `tabPurchase Order Item` poi ON poi.name = scri.purchase_order_item
        LEFT JOIN `tabSupplier` sup ON sup.name = scr.supplier
        LEFT JOIN `tabSales Order` so ON so.name = poi.sales_order
        LEFT JOIN `tabCustomer` cust ON cust.name = so.customer"""
    receipt_docstatus_counts = _docstatus_pill_counts([
        ("pr.name", "pr.docstatus", _pr_from_join, pr_conditions),
        ("scr.name", "scr.docstatus", _scr_from_join, scr_conditions),
    ], params)
    pr_list_conditions = _with_docstatus(pr_conditions, "pr.docstatus", receipt_docstatus)
    scr_list_conditions = _with_docstatus(scr_conditions, "scr.docstatus", receipt_docstatus)

    receipts = _paged_query(f"""
        (SELECT 'Purchase Receipt' AS doctype, pr.name, pr.posting_date, pr.status, pr.docstatus,
                pr.supplier, sup.supplier_name, pr.is_subcontracted, pr.currency, pr.grand_total,
                pr.owner AS owner,
                GROUP_CONCAT(DISTINCT pri.sales_order ORDER BY pri.sales_order SEPARATOR ', ') AS sales_orders,
                GROUP_CONCAT(DISTINCT so.customer_name ORDER BY so.customer_name SEPARATOR ', ') AS so_customer_names,
                GROUP_CONCAT(DISTINCT pri.purchase_order ORDER BY pri.purchase_order SEPARATOR ', ') AS purchase_orders,
                SUM(pri.received_qty) AS qty, NULL AS linked_pr, MAX(IFNULL(pr.is_return, 0)) AS is_return
         FROM {_pr_from_join}
         WHERE {' AND '.join(pr_list_conditions)}
         GROUP BY pr.name, pr.posting_date, pr.status, pr.docstatus, pr.supplier, sup.supplier_name, pr.is_subcontracted, pr.currency, pr.grand_total, pr.owner)
        UNION
        (SELECT 'Subcontracting Receipt' AS doctype, scr.name, scr.posting_date, scr.status, scr.docstatus,
                scr.supplier, sup.supplier_name, 1 AS is_subcontracted, '' AS currency, 0 AS grand_total,
                scr.owner AS owner,
                (SELECT GROUP_CONCAT(DISTINCT poi.sales_order ORDER BY poi.sales_order SEPARATOR ', ')
                 FROM `tabPurchase Order Item` poi
                 JOIN `tabSubcontracting Receipt Item` scri2 ON scri2.purchase_order = poi.parent
                 WHERE scri2.parent = scr.name) AS sales_orders,
                (SELECT GROUP_CONCAT(DISTINCT so2.customer_name ORDER BY so2.customer_name SEPARATOR ', ')
                 FROM `tabPurchase Order Item` poi2
                 JOIN `tabSubcontracting Receipt Item` scri3 ON scri3.purchase_order = poi2.parent
                 LEFT JOIN `tabSales Order` so2 ON so2.name = poi2.sales_order
                 WHERE scri3.parent = scr.name) AS so_customer_names,
                GROUP_CONCAT(DISTINCT scri.purchase_order ORDER BY scri.purchase_order SEPARATOR ', ') AS purchase_orders,
                SUM(scri.qty) AS qty,
                -- Every Subcontracting Receipt this app creates immediately gets a
                -- mapped Purchase Receipt (create_receipt_documents in
                -- purchase_order.py) — that PR, not the SCR, is the document this
                -- business actually works from day to day.
                (SELECT pr2.name FROM `tabPurchase Receipt` pr2
                 WHERE pr2.subcontracting_receipt = scr.name LIMIT 1) AS linked_pr, MAX(IFNULL(scr.is_return, 0)) AS is_return
         FROM {_scr_from_join}
         WHERE {' AND '.join(scr_list_conditions)}
         GROUP BY scr.name, scr.posting_date, scr.status, scr.docstatus, scr.supplier, sup.supplier_name, scr.owner)
        ORDER BY posting_date DESC, name DESC
    """, params, receipt_page, receipt_page_size)
    receipts["docstatus_counts"] = receipt_docstatus_counts
    receipts["filter_options"] = _filter_options("jobwork.receipt", [(_pr_from_join, pr_conditions), (_scr_from_join, scr_conditions)],
                                                 params, {"supplier": ("sup.name", "Supplier")})

    ewo = _ewo_lists(days=days, search=search, scope=scope, scope_tab="jobwork",
                     fp_page=ewo_fp_page, fp_page_size=ewo_fp_page_size,
                     pn_page=ewo_pn_page, pn_page_size=ewo_pn_page_size,
                     fp_docstatus=ewo_fp_docstatus, pn_docstatus=ewo_pn_docstatus)
    ewo_fp, ewo_pn = ewo["ewo_fp"], ewo["ewo_pn"]

    # Same reasoning as get_purchase_flow's metrics block: aggregate over
    # every matching row, not just the displayed page.
    po_agg = frappe.db.sql(f"""
        SELECT
            SUM(CASE WHEN x.status NOT IN ('Completed', 'Closed') THEN 1 ELSE 0 END) AS active_count,
            SUM(GREATEST(x.qty - x.received_qty, 0)) AS pending_qty
        FROM (
            SELECT po.name, po.status, SUM(poi.fg_item_qty) AS qty, SUM(poi.received_qty) AS received_qty
            FROM `tabPurchase Order Item` poi
            JOIN `tabPurchase Order` po ON po.name = poi.parent
            LEFT JOIN `tabSupplier` sup ON sup.name = po.supplier
            LEFT JOIN `tabSales Order` so ON so.name = poi.sales_order
            LEFT JOIN `tabCustomer` cust ON cust.name = so.customer
            WHERE {' AND '.join(conditions)}
            GROUP BY po.name, po.status
        ) x
    """, params, as_dict=1)[0]

    active_ewos = ewo["active_count"]

    _attach_creator_names(purchase_orders["rows"], receipts["rows"], ewo_fp["rows"], ewo_pn["rows"])

    return {
        "purchase_orders": purchase_orders,
        "receipts": receipts,
        "ewo_fp": ewo_fp,
        "ewo_pn": ewo_pn,
        "metrics": {
            "active_pos": cint(po_agg.active_count),
            "pending_po_qty": flt(po_agg.pending_qty),
            "active_ewos": cint(active_ewos),
        },
    }


# --------------------------------------------------------------------------
# Header counters & Stage Breakdown
# --------------------------------------------------------------------------

@frappe.whitelist()
def get_summary(days=120, scope="open", search=None, merchandiser=None, approval_stage=None, industry=None, order_category=None):
    """
    Headline stage counters for Number Cards on the Order Flow page.
    """
    if not _reads_so():
        return {}  # Sales Order counts: nothing for a user who can't read them
    _guard()
    _guard_tab("tracker")  # only called from the Sales Tracker tab
    # "need_to_bill" / "ready_to_deliver" are exactly what the "billing" tab
    # (labelled "Pending DN/SI") shows — a user without of_tab_billing_roles
    # access must not see those counts here either, or the billing tab's own
    # restriction would be pointless (see docs/order-flow-dashboard.md).
    billing_visible = (can_view_tab("billing") or is_scoped_to_own_customers("tracker")
                       or is_ops_manager())
    # ...except a Merchandiser User, whose tracker holds only their own orders anyway: they
    # follow those orders through every stage (Ready for Delivery, Need to Bill) without
    # being given the Pending DN/SI tab, which lists everyone's. An Operations Manager follows
    # every order the same way (stage counts only — no invoice amounts, no Pending DN/SI tab).
    # "Open orders" doesn't read the finished ones just to count them: completed is None then, and the page
    # hides that card. With "All orders" it is counted.
    rows = _get_tracker_rows(days=days, scope=scope, search=search,
                                    merchandiser=merchandiser, approval_stage=approval_stage,
                                    industry=industry, order_category=order_category)["rows"]
    return _count_stages(rows, scope, billing_visible)


def _count_stages(orders_all, scope, billing_visible):
    """The Sales Tracker's stage counts, from the rows of its own list."""
    open_orders = 0
    completed = 0
    need_to_bill = 0
    draft_pick_list = 0
    ready_to_deliver = 0
    stock_received = 0
    receipt_draft = 0
    in_jobwork = 0
    in_embroidery = 0
    awaiting_stock = 0
    newly_created = 0
    overdue = 0
    rm_ready_for_sco = 0

    for o in orders_all:
        if o.get("status") in ('Closed', 'Completed', 'Cancelled') or o.get("stage", {}).get("stage_key") == "completed":
            completed += 1
            continue

        open_orders += 1
        if o.get("is_overdue"):
            overdue += 1
        # Counted independently of stage_key: an order can be sitting at any
        # stage while its raw material is ready for a Subcontract PO, so this
        # is a parallel signal rather than one of the mutually-exclusive
        # stages below.
        if o.get("rm_ready_for_sco"):
            rm_ready_for_sco += 1

        st = o.get("stage", {}).get("stage_key")
        if st == "need_to_bill":
            need_to_bill += 1
        elif st == "draft_pick_list":
            draft_pick_list += 1
        elif st == "ready_to_deliver":
            ready_to_deliver += 1
        elif st == "stock_received":
            stock_received += 1
        elif st == "receipt_draft":
            receipt_draft += 1
        elif st == "in_jobwork":
            in_jobwork += 1
        elif st == "in_embroidery":
            in_embroidery += 1
        elif st == "awaiting_stock":
            awaiting_stock += 1
        elif st == "newly_created":
            newly_created += 1

    return {
        "open_orders": open_orders,
        "need_to_bill": need_to_bill if billing_visible else None,
        "draft_pick_list": draft_pick_list,
        "ready_to_deliver": ready_to_deliver if billing_visible else None,
        "stock_received": stock_received,
        "receipt_draft": receipt_draft,
        "in_jobwork": in_jobwork,
        "in_embroidery": in_embroidery,
        "awaiting_stock": awaiting_stock,
        "newly_created": newly_created,
        "overdue": overdue,
        "rm_ready_for_sco": rm_ready_for_sco,
        "completed": None if scope == "open" else completed,
        "billing_visible": billing_visible,
    }


# --------------------------------------------------------------------------
# Tab 4 — Accounts & Financials (Receivables, Supplier Payables & Jobber Payables)
# --------------------------------------------------------------------------

@frappe.whitelist()
def get_accounts_flow(days=120, search=None, scope="open", merchandiser=None,
                       sales_page=1, sales_page_size=100, supplier_page=1, supplier_page_size=100,
                       jobber_page=1, jobber_page_size=100,
                       sales_docstatus=None, supplier_docstatus=None, jobber_docstatus=None,
                       notes_page=1, notes_page_size=100, notes_docstatus=None):
    """
    Financial summary & invoices split into Receivables, Supplier Payables, and Jobber Payables
    (supplier custom_is_jobber = 1, or the invoice is subcontracted).

    Supplier vs jobber payables used to be one query, split into two lists
    in Python after the fact — that meant they couldn't be paginated
    independently (a page of the combined result could be all-supplier or
    all-jobber depending on sort order) and `metrics` totals were computed
    over whatever page happened to be fetched. Now each is its own query
    with its own page, and `metrics` comes from separate aggregate queries
    over every matching row, not just the displayed page.
    """
    _guard("accounts")
    _guard_tab("accounts")
    from_date = _from_date(days)
    params = {"from_date": from_date, "to_next": _to_next(days)}

    # Draft and submitted invoices both list (All / Draft / Submitted pills); the totals,
    # tiles and collection bar count submitted invoices only — a draft is not owed yet.
    # Credit Notes (returns) are not invoices to collect: they list on Returns / Notes (_accounts_notes).
    si_conditions = ["si.docstatus < 2", "IFNULL(si.is_return, 0) = 0",
                     "si.posting_date >= %(from_date)s AND si.posting_date < %(to_next)s", _NOT_DISABLED_SO]
    _add_party_filter(si_conditions, params, customer="si.customer", list_key="accounts.receivables")
    _add_choice_filter(si_conditions, "accounts.receivables", "goods", _done_choices(_SI_DONE_SQL))
    if _gst_fields_ready():
        _add_choice_filter(si_conditions, "accounts.receivables", "einvoice", _EINV_CHOICES)
        _add_choice_filter(si_conditions, "accounts.receivables", "ewaybill", _EWB_CHOICES)
    _add_status_filter(si_conditions, "accounts.receivables", "si")
    if scope == "open":
        # still something to collect (an invoice cleared by its credit note is not open)
        si_conditions.append("(si.docstatus = 0 OR si.outstanding_amount > 0)")
    elif scope == "mine":
        si_conditions.append("si.owner = %(me)s")
        params["me"] = frappe.session.user
    _search_or_item(si_conditions, params, search,
                    "si.name LIKE {k} OR si.customer LIKE {k} OR cust.customer_name LIKE {k} OR sii.sales_order LIKE {k}"
                    " OR si.po_no LIKE {k}", "Sales Invoice", "si", "customer")
    # Same is_scoped_to_own_customers guard as every other tab (see
    # get_purchase_flow's comment for the full reasoning). A Sales Invoice
    # belongs to exactly one Customer (si.customer), so this is a clean,
    # unambiguous WHERE condition — no multi-customer aggregation caveat.
    if is_scoped_to_own_customers("accounts"):
        params["merch_scope"] = frappe.session.user
        si_conditions.append(_merch_scope_so())
    if (c := _hide_pos("IFNULL(si.is_pos, 0) = 0")):
        si_conditions.append(c)  # POS Sales Invoices only with "Show POS documents"

    _si_from_join = """`tabSales Invoice Item` sii
        JOIN `tabSales Invoice` si ON si.name = sii.parent
        LEFT JOIN `tabCustomer` cust ON cust.name = si.customer
        LEFT JOIN `tabSales Order` so ON so.name = sii.sales_order"""
    sales_docstatus_counts = _docstatus_pill_counts(
        [("si.name", "si.docstatus", _si_from_join, si_conditions)], params)

    sales_invoices = _paged_query(f"""
        SELECT si.name, si.posting_date, si.due_date, si.status, si.docstatus,
               si.customer, cust.customer_name, si.currency, si.po_no, si.po_date,
               IF(IFNULL(si.rounded_total, 0) = 0, si.grand_total, si.rounded_total) AS grand_total,
               si.outstanding_amount, si.owner, NULLIF(TRIM(si.remarks), 'No Remarks') AS remarks,
               ((IF(IFNULL(si.rounded_total, 0) = 0, si.grand_total, si.rounded_total) - si.outstanding_amount)) AS paid_amount,
               GROUP_CONCAT(DISTINCT sii.sales_order ORDER BY sii.sales_order SEPARATOR ', ') AS sales_orders,
               GROUP_CONCAT(DISTINCT so.customer_name ORDER BY so.customer_name SEPARATOR ', ') AS so_customer_names,
               GROUP_CONCAT(DISTINCT so.custom_order_category ORDER BY so.custom_order_category SEPARATOR ', ') AS order_categories
        FROM {_si_from_join}
        WHERE {' AND '.join(_with_docstatus(si_conditions, "si.docstatus", sales_docstatus))}
        GROUP BY si.name, si.posting_date, si.due_date, si.status, si.docstatus,
                 si.customer, cust.customer_name, si.currency, si.po_no, si.po_date, si.grand_total, si.rounded_total, si.outstanding_amount, si.owner, si.remarks
        ORDER BY si.posting_date DESC, si.name DESC
    """, params, sales_page, sales_page_size)

    sales_agg = frappe.db.sql(f"""
        SELECT SUM(x.grand_total) AS total, SUM(x.grand_total - x.outstanding_amount) AS paid,
               SUM(x.outstanding_amount) AS outstanding
        FROM (
            SELECT si.name, IF(IFNULL(si.rounded_total, 0) = 0, si.grand_total, si.rounded_total) AS grand_total, si.outstanding_amount
            FROM {_si_from_join}
            WHERE {' AND '.join(si_conditions + ["si.docstatus = 1"])}
            GROUP BY si.name, si.grand_total, si.rounded_total, si.outstanding_amount
        ) x
    """, params, as_dict=1)[0]

    pi_params = {"from_date": from_date, "to_next": _to_next(days)}
    # Debit Notes (purchase returns) list on Returns / Notes, not as bills to pay.
    pi_conditions = ["pi.docstatus < 2", "IFNULL(pi.is_return, 0) = 0",
                     "pi.posting_date >= %(from_date)s AND pi.posting_date < %(to_next)s", _NOT_DISABLED_SO]
    if scope == "open":
        pi_conditions.append("(pi.docstatus = 0 OR pi.outstanding_amount > 0)")
    elif scope == "mine":
        pi_conditions.append("pi.owner = %(me)s")
        pi_params["me"] = frappe.session.user
    _search_or_item(pi_conditions, pi_params, search,
                    "pi.name LIKE {k} OR pi.supplier LIKE {k} OR sup.supplier_name LIKE {k} OR poi.sales_order LIKE {k}"
                    " OR pi.bill_no LIKE {k}", "Purchase Invoice", "pi", "supplier")
    # Same guard, applied transitively: a Purchase/Jobber Invoice is a
    # Supplier bill, not a Customer one, but a merchandiser scoped to their
    # own customers should only see the payables tied to fulfilling THEIR
    # customers' orders — same "shows if any line matches, aggregates roll
    # up to only the matching lines" behavior as Purchase/Job Work.
    if is_scoped_to_own_customers("accounts"):
        pi_params["merch_scope"] = frappe.session.user
        pi_conditions.append(_merch_scope_so())

    _pi_from_join = """`tabPurchase Invoice Item` pii
            JOIN `tabPurchase Invoice` pi ON pi.name = pii.parent
            LEFT JOIN `tabPurchase Order Item` poi ON poi.parent = pii.purchase_order
            LEFT JOIN `tabSupplier` sup ON sup.name = pi.supplier
            LEFT JOIN `tabSales Order` so ON so.name = poi.sales_order
            LEFT JOIN `tabCustomer` cust ON cust.name = so.customer"""

    # Jobber Payables = job work: the supplier is a jobber OR the invoice is subcontracted
    # (a subcontract bill whose supplier's Is Jobber was never ticked still belongs here).
    # Supplier Payables = everything else.
    _is_jobwork = "(IFNULL(sup.custom_is_jobber, 0) = 1 OR IFNULL(pi.is_subcontracted, 0) = 1)"

    def _pi_conds(jobber_flag, docstatus=None, submitted_only=False):
        conds = pi_conditions + [_is_jobwork if jobber_flag else f"NOT {_is_jobwork}"]
        tkey = "accounts.jobber" if jobber_flag else "accounts.supplier"   # the table's own filters
        _add_status_filter(conds, tkey, "pi")
        _add_party_filter(conds, pi_params, supplier="pi.supplier", list_key=tkey)
        _add_choice_filter(conds, tkey, "goods", _done_choices(_PI_DONE_SQL))
        if submitted_only:
            return conds + ["pi.docstatus = 1"]
        return _with_docstatus(conds, "pi.docstatus", docstatus)

    def _purchase_invoice_sql(jobber_flag, docstatus=None):
        return f"""
            SELECT pi.name, pi.posting_date, pi.due_date, pi.status, pi.docstatus,
                   pi.supplier, sup.supplier_name, pi.currency, pi.bill_no, pi.bill_date,
                   IFNULL(sup.custom_is_jobber, 0) AS is_jobber,
                   IF(IFNULL(pi.rounded_total, 0) = 0, pi.grand_total, pi.rounded_total) AS grand_total,
                   pi.outstanding_amount, pi.owner, IF(pi.remarks LIKE 'Against Supplier Invoice %%', NULL, NULLIF(TRIM(pi.remarks), 'No Remarks')) AS remarks,
                   IFNULL(pi.on_hold, 0) AS on_hold, pi.release_date,
                   ((IF(IFNULL(pi.rounded_total, 0) = 0, pi.grand_total, pi.rounded_total) - pi.outstanding_amount)) AS paid_amount,
                   GROUP_CONCAT(DISTINCT poi.sales_order ORDER BY poi.sales_order SEPARATOR ', ') AS sales_orders,
                   GROUP_CONCAT(DISTINCT so.customer_name ORDER BY so.customer_name SEPARATOR ', ') AS so_customer_names
            FROM {_pi_from_join}
            WHERE {' AND '.join(_pi_conds(jobber_flag, docstatus))}
            GROUP BY pi.name, pi.posting_date, pi.due_date, pi.status, pi.docstatus,
                     pi.supplier, sup.supplier_name, sup.custom_is_jobber, pi.currency, pi.bill_no, pi.bill_date, pi.grand_total, pi.rounded_total, pi.outstanding_amount, pi.owner, pi.remarks,
                     pi.on_hold, pi.release_date
            ORDER BY pi.posting_date DESC, pi.name DESC
        """

    def _purchase_invoice_agg(jobber_flag):
        return frappe.db.sql(f"""
            SELECT SUM(x.grand_total) AS total, SUM(x.grand_total - x.outstanding_amount) AS paid,
                   SUM(x.outstanding_amount) AS outstanding
            FROM (
                SELECT pi.name, IF(IFNULL(pi.rounded_total, 0) = 0, pi.grand_total, pi.rounded_total) AS grand_total, pi.outstanding_amount
                FROM {_pi_from_join}
                WHERE {' AND '.join(_pi_conds(jobber_flag, submitted_only=True))}
                GROUP BY pi.name, pi.grand_total, pi.rounded_total, pi.outstanding_amount
            ) x
        """, pi_params, as_dict=1)[0]

    supplier_invoices = _paged_query(_purchase_invoice_sql(0, supplier_docstatus), pi_params, supplier_page, supplier_page_size)
    jobber_invoices = _paged_query(_purchase_invoice_sql(1, jobber_docstatus), pi_params, jobber_page, jobber_page_size)
    sales_invoices["docstatus_counts"] = sales_docstatus_counts
    sales_invoices["filter_options"] = _filter_options("accounts.receivables", [(_si_from_join, si_conditions)], params,
                                                       {"customer": ("si.customer", "Customer")})
    supplier_invoices["filter_options"] = _filter_options("accounts.supplier", [(_pi_from_join, _pi_conds(0))], pi_params,
                                                          {"supplier": ("pi.supplier", "Supplier")})
    jobber_invoices["filter_options"] = _filter_options("accounts.jobber", [(_pi_from_join, _pi_conds(1))], pi_params,
                                                        {"supplier": ("pi.supplier", "Supplier")})
    supplier_invoices["docstatus_counts"] = _docstatus_pill_counts(
        [("pi.name", "pi.docstatus", _pi_from_join, _pi_conds(0))], pi_params)
    jobber_invoices["docstatus_counts"] = _docstatus_pill_counts(
        [("pi.name", "pi.docstatus", _pi_from_join, _pi_conds(1))], pi_params)
    supplier_agg = _purchase_invoice_agg(0)
    jobber_agg = _purchase_invoice_agg(1)

    # Only Sales Invoices are tied to a Customer (supplier/jobber invoices
    # show a Supplier instead), so only that page needs a contact lookup.
    contact_map = _get_primary_contact_names_map([r.customer for r in sales_invoices["rows"]])
    for r in sales_invoices["rows"]:
        r["contact_person_name"] = contact_map.get(r.customer, "")

    _attach_creator_names(sales_invoices["rows"], supplier_invoices["rows"], jobber_invoices["rows"])
    _attach_si_delivery_status(sales_invoices["rows"])
    _attach_si_gst_docs(sales_invoices["rows"])
    _attach_pi_receipt_status(supplier_invoices["rows"] + jobber_invoices["rows"])
    _attach_returns("Sales Invoice", sales_invoices["rows"])
    _attach_returns("Purchase Invoice", supplier_invoices["rows"] + jobber_invoices["rows"])
    _attach_payments("Sales Invoice", sales_invoices["rows"])
    _attach_payments("Purchase Invoice", supplier_invoices["rows"] + jobber_invoices["rows"])

    notes = _accounts_notes(days, search, scope, notes_page, notes_page_size, notes_docstatus)

    from erp_dacsinc_custom.dashboard_payment import can_record_payment
    from erp_dacsinc_custom.si_return_approval import _is_approver, _get_approvers, _pending_si_returns

    si_return_approvals = None
    if _get_approvers() and _is_approver():
        rows = _pending_si_returns()
        si_return_approvals = {"rows": rows, "total": len(rows)}

    return {
        "can_pay": can_record_payment(),
        "sales_invoices": sales_invoices,
        "supplier_invoices": supplier_invoices,
        "jobber_invoices": jobber_invoices,
        "notes": notes,
        "si_return_approvals": si_return_approvals,
        "metrics": {
            "sales_total": flt(sales_agg.total),
            "sales_received": flt(sales_agg.paid),
            "sales_outstanding": flt(sales_agg.outstanding),
            "supplier_total": flt(supplier_agg.total),
            "supplier_paid": flt(supplier_agg.paid),
            "supplier_outstanding": flt(supplier_agg.outstanding),
            "jobber_total": flt(jobber_agg.total),
            "jobber_paid": flt(jobber_agg.paid),
            "jobber_outstanding": flt(jobber_agg.outstanding),
            **notes.pop("metrics"),
        }
    }


# ── Finance › Returns / Notes ───────────────────────────────────────────────
# Credit Notes (Sales Invoice returns) and Debit Notes (Purchase Invoice returns), with what each
# one means in the accounts and what is left to do — the ERPNext v15 rule: a return made against
# an invoice reduces THAT invoice's outstanding (its own outstanding stays 0) unless it is larger
# than what the invoice still owed — then (update_outstanding_for_self) it carries its own negative
# outstanding: a credit the customer has with us (refund, or adjust against their next invoice) /
# a refund the supplier owes us (receive it, or adjust against their next bill).
_NOTE_NEXT_SQL = {
    "draft": "{t}.docstatus = 0",
    "refund": "{t}.docstatus = 1 AND {t}.outstanding_amount < -0.005",
    "settled": "{t}.docstatus = 1 AND {t}.outstanding_amount >= -0.005",
}


def _accounts_notes(days, search, scope, page, page_size, docstatus):
    tf = _tf("accounts.notes")
    params = {"from_date": _from_date(days), "to_next": _to_next(days)}

    def conds(t, party_col, name_col_search):
        c = [f"{t}.docstatus < 2", f"IFNULL({t}.is_return, 0) = 1",
             f"{t}.posting_date >= %(from_date)s AND {t}.posting_date < %(to_next)s"]
        if scope == "open":
            c.append(f"({t}.docstatus = 0 OR {t}.outstanding_amount < -0.005)")
        elif scope == "mine":
            c.append(f"{t}.owner = %(me)s")
            params["me"] = frappe.session.user
        if search:
            for idx, word in enumerate(search.strip().split()):
                k = f"nq_{idx}"
                c.append(f"({t}.name LIKE %({k})s OR {party_col} LIKE %({k})s OR {name_col_search} LIKE %({k})s"
                         f" OR IFNULL({t}.return_against, '') LIKE %({k})s)")
                params[k] = f"%{word}%"
        nxt = cstr(tf.get("next"))
        if nxt in _NOTE_NEXT_SQL:
            c.append(_NOTE_NEXT_SQL[nxt].format(t=t))
        party = _tf_condition(params, "accounts.notes", "party", tf.get("party"), party_col)
        if party:
            c.append(party)
        return c

    si_c = conds("si", "si.customer", "IFNULL(cust.customer_name, '')")
    pi_c = conds("pi", "pi.supplier", "IFNULL(sup.supplier_name, '')")
    if (c := _hide_pos("IFNULL(si.is_pos, 0) = 0")):
        si_c.append(c)
    if is_scoped_to_own_customers("accounts"):
        params["merch_scope"] = frappe.session.user
        scope_sql = _merch_scope_so()
        si_c.append(f"""EXISTS (SELECT 1 FROM `tabSales Invoice Item` sii JOIN `tabSales Order` so ON so.name = sii.sales_order
                        LEFT JOIN `tabCustomer` cust ON cust.name = so.customer WHERE sii.parent = si.name AND {scope_sql})""")
        pi_c.append(f"""EXISTS (SELECT 1 FROM `tabPurchase Invoice Item` pii JOIN `tabPurchase Order Item` poi ON poi.parent = pii.purchase_order
                        JOIN `tabSales Order` so ON so.name = poi.sales_order LEFT JOIN `tabCustomer` cust ON cust.name = so.customer
                        WHERE pii.parent = pi.name AND {scope_sql})""")
    kind = cstr(tf.get("kind"))
    si_from = "`tabSales Invoice` si LEFT JOIN `tabCustomer` cust ON cust.name = si.customer"
    pi_from = "`tabPurchase Invoice` pi LEFT JOIN `tabSupplier` sup ON sup.name = pi.supplier"

    def select_si(c):
        return f"""SELECT 'credit_note' AS kind, 'Sales Invoice' AS doctype, si.name, si.posting_date, si.docstatus, si.status,
                'Customer' AS party_type, si.customer AS party, cust.customer_name AS party_name, 0 AS is_jobber, si.currency,
                IF(IFNULL(si.rounded_total, 0) = 0, si.grand_total, si.rounded_total) AS grand_total, si.outstanding_amount,
                si.return_against, IFNULL(si.update_outstanding_for_self, 0) AS own_outstanding, si.owner, si.modified,
                NULLIF(TRIM(si.remarks), 'No Remarks') AS remarks
            FROM {si_from} WHERE {' AND '.join(c)}"""

    def select_pi(c):
        return f"""SELECT 'debit_note' AS kind, 'Purchase Invoice' AS doctype, pi.name, pi.posting_date, pi.docstatus, pi.status,
                'Supplier' AS party_type, pi.supplier AS party, sup.supplier_name AS party_name,
                IF(IFNULL(sup.custom_is_jobber, 0) = 1 OR IFNULL(pi.is_subcontracted, 0) = 1, 1, 0) AS is_jobber, pi.currency,
                IF(IFNULL(pi.rounded_total, 0) = 0, pi.grand_total, pi.rounded_total) AS grand_total, pi.outstanding_amount,
                pi.return_against, IFNULL(pi.update_outstanding_for_self, 0) AS own_outstanding, pi.owner, pi.modified,
                IF(pi.remarks LIKE 'Against Supplier Invoice %%', NULL, NULLIF(TRIM(pi.remarks), 'No Remarks')) AS remarks
            FROM {pi_from} WHERE {' AND '.join(c)}"""

    def union(si_cond, pi_cond, kinds=None):
        parts = []
        k = kind if kinds is None else kinds
        if k in ("", "credit"):
            parts.append(select_si(si_cond))
        if k in ("", "debit"):
            parts.append(select_pi(pi_cond))
        return " UNION ALL ".join(parts) if parts else select_si(si_cond + ["1 = 0"])

    env = _paged_query(union(_with_docstatus(si_c, "si.docstatus", docstatus), _with_docstatus(pi_c, "pi.docstatus", docstatus))
                       + " ORDER BY posting_date DESC, name DESC", params, page, page_size)

    # Draft / Submitted pill counts over the same list
    counts = frappe.db.sql(f"SELECT docstatus, COUNT(*) AS n FROM ({union(si_c, pi_c)}) x GROUP BY docstatus", params, as_dict=1)
    by = {cint(r.docstatus): cint(r.n) for r in counts}
    env["docstatus_counts"] = {"all": sum(by.values()), "draft": by.get(0, 0), "submitted": by.get(1, 0)}

    # Party search box: everyone in the list (its own party choice left out, like _filter_options)
    mark = _tf_name("accounts.notes", "party")
    opt_params = {k: v for k, v in params.items() if not k.startswith(mark)}
    opt_si = [c for c in si_c if mark not in c]
    opt_pi = [c for c in pi_c if mark not in c]
    opts = frappe.db.sql(f"SELECT DISTINCT party, party_name FROM ({union(opt_si, opt_pi)}) x", opt_params)
    env["filter_options"] = {"list": "accounts.notes",
                             "party": sorted(([p, n or p] for p, n in opts if p), key=lambda x: cstr(x[1]).lower())}

    _describe_notes(env["rows"])
    _attach_creator_names(env["rows"])

    # The goods side (return_goods.py): each note's Sales / Purchase Return status, and the
    # submitted Sales / Purchase Returns in the date range still waiting for their note.
    from erp_dacsinc_custom.return_goods import goods_credit, note_goods
    for dt in ("Sales Invoice", "Purchase Invoice"):
        names = [r.name for r in env["rows"] if r.doctype == dt]
        if names:
            g = note_goods(dt, names)
            for r in env["rows"]:
                if r.doctype == dt:
                    r["goods"] = g.get(r.name)
    waiting = []
    for gdt, party in (("Delivery Note", "customer_name"), ("Purchase Receipt", "supplier_name")):
        rets = frappe.get_all(gdt, filters=[["is_return", "=", 1], ["docstatus", "=", 1],
                                            ["posting_date", ">=", params["from_date"]], ["posting_date", "<", params["to_next"]]],
                              fields=["name", "posting_date", party + " AS party_name", "grand_total"], order_by="posting_date desc", limit=200)
        st = goods_credit(gdt, [r.name for r in rets])
        waiting += [dict(r, doctype=gdt, text=st[r.name]["text"]) for r in rets if (st.get(r.name) or {}).get("status") == "pending"
                    and kind in ("", "credit" if gdt == "Delivery Note" else "debit")]
    env["goods_waiting"] = waiting

    # Card figures: notes still to act on, and the money still to move, over the whole date range
    agg = frappe.db.sql(f"""SELECT kind,
            SUM(docstatus = 0) AS drafts,
            SUM(docstatus = 1 AND outstanding_amount < -0.005) AS refund_count,
            SUM(IF(docstatus = 1 AND outstanding_amount < -0.005, -outstanding_amount, 0)) AS refund_due,
            COUNT(*) AS total
        FROM ({union(si_c, pi_c, "")}) x GROUP BY kind""", params, as_dict=1)
    a = {r.kind: r for r in agg}
    cn, dn = a.get("credit_note") or {}, a.get("debit_note") or {}
    env["metrics"] = {
        "notes_credit_count": cint(cn.get("total")), "notes_debit_count": cint(dn.get("total")),
        "notes_drafts": cint(cn.get("drafts")) + cint(dn.get("drafts")),
        "notes_customer_credit": flt(cn.get("refund_due")), "notes_customer_credit_count": cint(cn.get("refund_count")),
        "notes_supplier_refund": flt(dn.get("refund_due")), "notes_supplier_refund_count": cint(dn.get("refund_count")),
    }
    return env


def _describe_notes(rows):
    """Each note's effect and next step (chips and buttons on Returns / Notes)."""
    against = {"Sales Invoice": [], "Purchase Invoice": []}
    for r in rows:
        if r.return_against:
            against[r.doctype].append(r.return_against)
    info = {}
    for dt, names in against.items():
        if names:
            for x in frappe.get_all(dt, filters={"name": ["in", list(set(names))]},
                                    fields=["name", "status", "outstanding_amount", "docstatus"]):
                info[(dt, x.name)] = x
    # What each party still owes us / we still owe them on ordinary invoices: a credit is best
    # adjusted against that (Payment Reconciliation) rather than refunded.
    open_by = {}
    for dt, party_col in (("Sales Invoice", "customer"), ("Purchase Invoice", "supplier")):
        parties = list({r.party for r in rows if r.doctype == dt and r.party})
        if parties:
            for p_, amt, n, first in frappe.db.sql(f"""SELECT {party_col}, SUM(outstanding_amount), COUNT(*), MIN(name)
                    FROM `tab{dt}` WHERE docstatus = 1 AND IFNULL(is_return, 0) = 0 AND outstanding_amount > 0.005
                    AND {party_col} IN %(p)s GROUP BY {party_col}""", {"p": tuple(parties)}):
                open_by[(dt, p_)] = (flt(amt), cint(n), first)
    # The items on each note (key details on the row; the arrow opens the full list)
    items = {}
    for dt, child in (("Sales Invoice", "Sales Invoice Item"), ("Purchase Invoice", "Purchase Invoice Item")):
        names = [r.name for r in rows if r.doctype == dt]
        if names:
            for x in frappe.get_all(child, filters={"parent": ["in", names]},
                                    fields=["parent", "item_code", "item_name", "qty", "uom", "rate", "amount"], order_by="idx asc"):
                items.setdefault(x.parent, []).append({"item_code": x.item_code, "item_name": x.item_name, "qty": flt(x.qty),
                                                       "uom": x.uom, "rate": flt(x.rate), "amount": flt(x.amount)})
    for r in rows:
        r["items"] = items.get(r.name, [])
        r["party_open"], r["party_open_count"], r["party_open_first"] = open_by.get((r.doctype, r.party), (0, 0, None))
        credit = r.kind == "credit_note"
        out = flt(r.outstanding_amount)
        inv = info.get((r.doctype, r.return_against)) if r.return_against else None
        r["against_status"] = inv.status if inv else None
        r["against_outstanding"] = flt(inv.outstanding_amount) if inv else None
        if cint(r.docstatus) == 0:
            r["effect"], r["next"] = "draft", "submit"
            r["next_text"] = _("Draft — submit it to apply the return")
        elif out < -0.005:
            r["effect"] = "credit"
            r["refund_due"] = -out
            amt = frappe.format_value(-out, {"fieldtype": "Currency"})
            if flt(r.party_open) > 0.005:
                # they still have unpaid invoices: set the credit off against those first
                r["next"] = "adjust"
                due = frappe.format_value(r.party_open, {"fieldtype": "Currency"})
                r["next_text"] = (_("Customer credit {0} — adjust it against their unpaid invoices ({1} due) in Payment Reconciliation. Refund only if they want the money back.")
                                  if credit else _("Supplier owes us {0} — adjust it against their unpaid bills ({1} to pay) in Payment Reconciliation, or receive the refund.")
                                  ).format(amt, due)
            else:
                r["next"] = "refund" if credit else "receive_refund"
                r["next_text"] = (_("Customer credit {0} — nothing else is due from them: refund it, or keep it for their next invoice")
                                  if credit else _("Supplier owes us {0} — nothing else is due to them: receive the refund, or keep it for their next bill")
                                  ).format(amt)
        elif r.return_against and not cint(r.own_outstanding):
            r["effect"], r["next"] = "reduced", "none"
            left = flt(inv.outstanding_amount) if inv else 0
            if credit:
                r["next_text"] = (_("Reduced {0}. Nothing to refund — {1} still to collect on {0}").format(
                    r.return_against, frappe.format_value(left, {"fieldtype": "Currency"})) if left > 0.005
                    else _("Reduced {0}. Nothing to refund").format(r.return_against))
            else:
                r["next_text"] = (_("Reduced {0}. Nothing to receive — {1} still to pay on {0}").format(
                    r.return_against, frappe.format_value(left, {"fieldtype": "Currency"})) if left > 0.005
                    else _("Reduced {0}. Nothing to receive").format(r.return_against))
        else:
            r["effect"], r["next"] = "settled", "none"
            r["next_text"] = _("Settled — refunded or adjusted")


def _attach_returns(doctype, rows):
    """Credit / Debit Notes made against each listed invoice (chips on the invoice rows)."""
    names = [r.name for r in rows]
    if not names:
        return
    by = {}
    for x in frappe.get_all(doctype, filters={"is_return": 1, "return_against": ["in", names], "docstatus": ["<", 2]},
                            fields=["name", "return_against", "docstatus", "grand_total", "rounded_total"]):
        by.setdefault(x.return_against, []).append({"name": x.name, "docstatus": x.docstatus,
                                                    "amount": flt(x.rounded_total) or flt(x.grand_total)})
    for r in rows:
        r["returns"] = by.get(r.name, [])


def _attach_payments(doctype, rows):
    """What settled each listed invoice (lines under Paid on the Finance rows): Payment Entries —
    date, mode, cheque / ref. no., the amount set off on this invoice, how many invoices that one
    entry settled (a cheque can cover several) — and Journal Entries that set a credit note or an
    advance off against it (Payment Reconciliation). Drafts show too, marked; cancelled never."""
    names = [r.name for r in rows if cint(r.docstatus) == 1]
    if not names:
        for r in rows:
            r["payments"] = []
        return
    by = {}
    for x in frappe.db.sql("""
            SELECT pe.name, pe.docstatus, pe.posting_date, pe.payment_type, pe.mode_of_payment, pe.reference_no,
                   pe.reference_date, per.reference_name, SUM(per.allocated_amount) AS amount,
                   (SELECT COUNT(DISTINCT r2.reference_name) FROM `tabPayment Entry Reference` r2 WHERE r2.parent = pe.name) AS n_refs
            FROM `tabPayment Entry Reference` per JOIN `tabPayment Entry` pe ON pe.name = per.parent
            WHERE per.reference_doctype = %(dt)s AND per.reference_name IN %(names)s AND pe.docstatus < 2
            GROUP BY pe.name, per.reference_name""", {"dt": doctype, "names": tuple(names)}, as_dict=1):
        by.setdefault(x.reference_name, []).append({
            "doctype": "Payment Entry", "name": x.name, "docstatus": x.docstatus, "date": x.posting_date,
            "mode": x.mode_of_payment, "ref_no": x.reference_no, "amount": flt(x.amount), "n_refs": cint(x.n_refs)})
    # a Journal Entry line against the invoice: credit on Debtors (SI) / debit on Creditors (PI) settles it
    sign = "jea.credit - jea.debit" if doctype == "Sales Invoice" else "jea.debit - jea.credit"
    for x in frappe.db.sql(f"""
            SELECT je.name, je.docstatus, je.posting_date, je.voucher_type, je.cheque_no, jea.reference_name,
                   SUM({sign}) AS amount
            FROM `tabJournal Entry Account` jea JOIN `tabJournal Entry` je ON je.name = jea.parent
            WHERE jea.reference_type = %(dt)s AND jea.reference_name IN %(names)s AND je.docstatus < 2
            GROUP BY je.name, jea.reference_name HAVING SUM({sign}) > 0.005""", {"dt": doctype, "names": tuple(names)}, as_dict=1):
        by.setdefault(x.reference_name, []).append({
            "doctype": "Journal Entry", "name": x.name, "docstatus": x.docstatus, "date": x.posting_date,
            "mode": x.voucher_type, "ref_no": x.cheque_no, "amount": flt(x.amount), "n_refs": 1})
    for r in rows:
        r["payments"] = sorted(by.get(r.name, []), key=lambda p: (cstr(p["date"]), p["name"]))


# Share of an invoice's goods already delivered / received (same rule as _attach_*_status
# below; -1 when it has no stock lines) — backs the Finance tables' Delivery / Receipt filter.
_SI_DONE_SQL = """(SELECT IFNULL(SUM(CASE WHEN si.update_stock = 1 OR IFNULL(x.dn_detail, '') != '' THEN x.qty
        ELSE LEAST(x.qty, GREATEST(x.delivered_qty, IFNULL(xs.delivered_qty, 0))) END) / NULLIF(SUM(x.qty), 0), -1)
    FROM `tabSales Invoice Item` x JOIN `tabItem` xi ON xi.name = x.item_code AND xi.is_stock_item = 1
    LEFT JOIN `tabSales Order Item` xs ON xs.name = x.so_detail WHERE x.parent = si.name)"""
_PI_DONE_SQL = """(SELECT IFNULL(SUM(CASE WHEN pi.update_stock = 1 OR IFNULL(x.pr_detail, '') != '' THEN x.qty
        ELSE x.qty * LEAST(100, IFNULL(xp.per_received, 0)) / 100 END) / NULLIF(SUM(x.qty), 0), -1)
    FROM `tabPurchase Invoice Item` x LEFT JOIN `tabPurchase Order` xp ON xp.name = x.purchase_order
    WHERE x.parent = pi.name AND (pi.update_stock = 1 OR IFNULL(x.pr_detail, '') != '' OR IFNULL(x.purchase_order, '') != ''))"""


def _done_choices(expr):
    return {"fully": f"{expr} >= 0.9999", "partly": f"{expr} > 0 AND {expr} < 0.9999", "not": f"{expr} = 0"}


def _goods_status(done, total, words):
    """"Delivered" / "Partly Delivered" / "Not Delivered" (or the Received set) from qty
    done vs qty billed; None when the document has no stock lines to move."""
    total, done = flt(total, 3), flt(done, 3)
    if total <= 0:
        return None
    if done >= total:
        return words[0]
    return words[1] if done > 0 else words[2]


def _attach_si_delivery_status(rows):
    """Finance › Receivables: has the stock billed on each Sales Invoice left the
    warehouse? A line counts as delivered when the invoice itself moved stock
    (Update Stock), when it was billed from a Delivery Note, or up to what a Delivery
    Note made from the invoice — or from its Sales Order line — has delivered.
    Returns and non-stock lines are left out."""
    names = [r.name for r in rows]
    if not names:
        return
    got = {d.parent: d for d in frappe.db.sql("""
        SELECT sii.parent, SUM(sii.qty) AS qty,
               SUM(CASE WHEN si.update_stock = 1 OR IFNULL(sii.dn_detail, '') != '' THEN sii.qty
                        ELSE LEAST(sii.qty, GREATEST(sii.delivered_qty, IFNULL(soi.delivered_qty, 0))) END) AS done
        FROM `tabSales Invoice Item` sii
        JOIN `tabSales Invoice` si ON si.name = sii.parent
        JOIN `tabItem` it ON it.name = sii.item_code AND it.is_stock_item = 1
        LEFT JOIN `tabSales Order Item` soi ON soi.name = sii.so_detail
        WHERE sii.parent IN %(names)s AND IFNULL(si.is_return, 0) = 0
        GROUP BY sii.parent
    """, {"names": names}, as_dict=1)}
    for r in rows:
        d = got.get(r.name)
        r["goods_status"] = _goods_status(d.done, d.qty, ("Delivered", "Partly Delivered", "Not Delivered")) if d else None


# Finance › Receivables "e-Invoice" / "e-Way Bill" filters (India Compliance's status fields on the invoice).
_EINV_DONE = "('Generated', 'Manually Generated')"
_EINV_CHOICES = {
    "generated": f"si.einvoice_status IN {_EINV_DONE}",
    "pending": "si.docstatus = 1 AND si.einvoice_status IN ('Pending', 'Auto-Retry', 'Failed')",
    "cancelled": "si.einvoice_status IN ('Cancelled', 'Manually Cancelled', 'Pending Cancellation')",
    "na": "si.docstatus = 1 AND IFNULL(si.einvoice_status, '') IN ('', 'Not Applicable')",
}
_EWB_CHOICES = {
    "generated": "IFNULL(si.ewaybill, '') != ''",
    "pending": "si.docstatus = 1 AND IFNULL(si.ewaybill, '') = '' AND si.e_waybill_status IN ('Pending', 'Auto-Retry')",
    "cancelled": "IFNULL(si.ewaybill, '') = '' AND si.e_waybill_status IN ('Cancelled', 'Manually Cancelled')",
    "na": "si.docstatus = 1 AND IFNULL(si.ewaybill, '') = '' AND IFNULL(si.e_waybill_status, '') IN ('', 'Not Applicable')",
}


def _gst_fields_ready():
    return all(frappe.db.has_column("Sales Invoice", c) for c in ("irn", "einvoice_status", "ewaybill", "e_waybill_status"))


def _attach_si_gst_docs(rows):
    """Finance › Receivables: e-Invoice / e-Way Bill of each Sales Invoice — the status India Compliance
    keeps on the invoice, and from its logs the IRN acknowledgement (number, date) and the e-Way Bill
    date / valid-upto. Display only."""
    names = [r.name for r in rows]
    if not names or not _gst_fields_ready():
        return
    got = {d.name: d for d in frappe.db.sql("""
        SELECT si.name, si.irn, si.einvoice_status, si.ewaybill, si.e_waybill_status,
               eil.acknowledgement_number AS ack_no, eil.acknowledged_on AS ack_date,
               ewl.created_on AS ewb_date, ewl.valid_upto AS ewb_valid_upto
        FROM `tabSales Invoice` si
        LEFT JOIN `tabe-Invoice Log` eil ON eil.name = si.irn AND IFNULL(si.irn, '') != ''
        LEFT JOIN `tabe-Waybill Log` ewl ON ewl.name = si.ewaybill AND IFNULL(si.ewaybill, '') != ''
        WHERE si.name IN %(names)s
    """, {"names": names}, as_dict=1)}
    for r in rows:
        d = got.get(r.name) or {}
        r["gst_docs"] = {k: d.get(k) for k in ("irn", "einvoice_status", "ewaybill", "e_waybill_status",
                                                "ack_no", "ack_date", "ewb_date", "ewb_valid_upto")}


def _attach_pi_receipt_status(rows):
    """Finance › Supplier / Jobber Payables: has what each Purchase Invoice bills
    actually arrived? A line counts as received when the invoice itself moved stock
    (Update Stock) or was made from a Purchase Receipt; otherwise its Purchase Order
    line's received share (per_received of the PO, which ERPNext also keeps current
    for subcontracted POs through the receipt their Subcontracting Receipt makes).
    Lines with neither a receipt nor a PO (plain service bills) are left out."""
    names = [r.name for r in rows]
    if not names:
        return
    got = {d.parent: d for d in frappe.db.sql("""
        SELECT pii.parent, SUM(pii.qty) AS qty,
               SUM(CASE WHEN pi.update_stock = 1 OR IFNULL(pii.pr_detail, '') != '' THEN pii.qty
                        ELSE pii.qty * LEAST(100, IFNULL(po.per_received, 0)) / 100 END) AS done
        FROM `tabPurchase Invoice Item` pii
        JOIN `tabPurchase Invoice` pi ON pi.name = pii.parent
        LEFT JOIN `tabPurchase Order` po ON po.name = pii.purchase_order
        WHERE pii.parent IN %(names)s AND IFNULL(pi.is_return, 0) = 0
          AND (pi.update_stock = 1 OR IFNULL(pii.pr_detail, '') != '' OR IFNULL(pii.purchase_order, '') != '')
        GROUP BY pii.parent
    """, {"names": names}, as_dict=1)}
    for r in rows:
        d = got.get(r.name)
        r["goods_status"] = _goods_status(d.done, d.qty, ("Received", "Partly Received", "Not Received")) if d else None


# --------------------------------------------------------------------------
# Logistics — submitted Sales Invoices still missing proof-of-delivery
# paperwork (LR Number / Signed Copy). See logistics_tab.py for the fields
# and the reasoning behind what does and does not clear this queue.
# --------------------------------------------------------------------------

@frappe.whitelist()
def get_logistics_flow(days=None, search=None, scope="open", page=1, page_size=100):
    """
    Default (scope="open"): submitted Sales Invoices where NEITHER LR Number
    nor Signed Copy is filled in yet — an invoice drops off this default
    list the moment either one is, regardless of the separate Proof of
    Delivery checkbox (see logistics_tab.py for why that checkbox does not
    also clear it).

    scope="all" lifts that exclusion so an invoice that HAS since been
    updated (LR Number and/or Signed Copy filled in) shows up too — the
    filter to go looking for what's already been taken care of, same
    "Open"/"All" convention get_billing_flow uses for its own
    pending-vs-completed split. scope="mine" still narrows to the
    caller's own invoices, but keeps the pending-only default (someone
    checking "my paperwork backlog" wants what's still outstanding).

    No date filter by default: this is a documentation backlog, not an
    activity feed — an invoice missing its paperwork does not become less
    relevant for being old, so nothing should silently age out of view
    unless a caller explicitly narrows it with `days`.
    """
    _guard("logistics")
    _guard_tab("logistics")

    conditions = ["si.docstatus = 1", "IFNULL(si.is_return, 0) = 0"]   # a Credit Note has no LR / signed copy
    if scope != "all":
        conditions.append("IFNULL(si.lr_no, '') = ''")
        conditions.append("IFNULL(si.custom_signed_copy, '') = ''")
    params = {}
    _add_party_filter(conditions, params, customer="si.customer", supplier="si.transporter", list_key="logistics")
    _add_choice_filter(conditions, "logistics", "lr", {"missing": "IFNULL(si.lr_no, '') = ''", "filled": "IFNULL(si.lr_no, '') != ''"})
    _add_choice_filter(conditions, "logistics", "signed", {"missing": "IFNULL(si.custom_signed_copy, '') = ''",
                                                           "uploaded": "IFNULL(si.custom_signed_copy, '') != ''"})

    if days:
        conditions.append("si.posting_date >= %(from_date)s AND si.posting_date < %(to_next)s")
        params["from_date"] = _from_date(days)
        params["to_next"] = _to_next(days)

    if scope == "mine":
        conditions.append("si.owner = %(me)s")
        params["me"] = frappe.session.user

    _search_or_item(conditions, params, search,
                    "si.name LIKE {k} OR si.customer LIKE {k} OR si.customer_name LIKE {k} OR si.lr_no LIKE {k}"
                    " OR si.transporter_name LIKE {k} OR sii.sales_order LIKE {k}", "Sales Invoice", "si", "customer")

    # Same merchandiser scoping as every other Sales-Invoice-bearing tab
    # (Finance) — a plain Merchandiser User sees only their own customers'
    # invoices here too; a combined-role user, or one actually configured on
    # of_tab_logistics_roles, sees the full company-wide queue.
    if is_scoped_to_own_customers("logistics"):
        from erp_dacsinc_custom.order_flow_permissions import show_my_customers
        own = ("(si.owner = %(merch_scope)s OR EXISTS (SELECT 1 FROM `tabSales Invoice Item` sii"
               " JOIN `tabSales Order` so2 ON so2.name = sii.sales_order"
               " WHERE sii.parent = si.name AND so2.owner = %(merch_scope)s))")
        conditions.append(f"({own} OR cust.custom_merchandiser_user = %(merch_scope)s)" if show_my_customers() else own)
        params["merch_scope"] = frappe.session.user
    if (c := _hide_pos("IFNULL(si.is_pos, 0) = 0")):
        conditions.append(c)  # POS Sales Invoices only with "Show POS documents"

    logistics_filter_options = _filter_options("logistics", [(
        "`tabSales Invoice` si LEFT JOIN `tabSales Invoice Item` sii ON sii.parent = si.name "
        "LEFT JOIN `tabCustomer` cust ON cust.name = si.customer", conditions)], params,
        {"customer": ("si.customer", "Customer"), "supplier": ("si.transporter", "Supplier")})
    result = _paged_query(f"""
        SELECT si.name, si.posting_date, si.customer, si.customer_name, si.currency,
               si.grand_total, si.owner,
               si.transporter, si.transporter_name, si.lr_no, si.custom_signed_copy,
               GROUP_CONCAT(DISTINCT sii.sales_order ORDER BY sii.sales_order SEPARATOR ', ') AS sales_orders,
               GROUP_CONCAT(DISTINCT so.custom_order_category ORDER BY so.custom_order_category SEPARATOR ', ') AS order_categories
        FROM `tabSales Invoice` si
        LEFT JOIN `tabSales Invoice Item` sii ON sii.parent = si.name
        LEFT JOIN `tabSales Order` so ON so.name = sii.sales_order
        LEFT JOIN `tabCustomer` cust ON cust.name = si.customer
        WHERE {' AND '.join(conditions)}
        GROUP BY si.name, si.posting_date, si.customer, si.customer_name, si.currency,
                 si.grand_total, si.owner,
                 si.transporter, si.transporter_name, si.lr_no, si.custom_signed_copy
        ORDER BY si.posting_date ASC, si.name ASC
    """, params, page, page_size)

    _attach_creator_names(result["rows"])
    result["filter_options"] = logistics_filter_options
    return result


@frappe.whitelist()
def update_logistics_fields(sales_invoice, transporter=None, lr_no=None, signed_copy=None):
    """
    The Logistics tab's one "Update" prompt: Transporter, LR No and Signed
    Copy for a submitted Sales Invoice, saved together. Only a value that is
    actually PASSED is touched (None = leave it), so clearing a field back to
    blank still works. All three are allow_on_submit (property setters).
    """
    _guard("logistics")
    _guard_tab("logistics")
    _guard_act("logistics")  # "Update" is an action: view-only roles see the tab only

    doc = frappe.get_doc("Sales Invoice", sales_invoice)
    doc.check_permission("write")

    changed = False
    if transporter is not None:
        transporter = cstr(transporter).strip() or None
        if transporter and not frappe.db.get_value("Supplier", transporter, "is_transporter"):
            frappe.throw(_("{0} is not a transporter. Pick a Supplier marked \"Is Transporter\".").format(
                frappe.db.get_value("Supplier", transporter, "supplier_name") or transporter), title=_("Not a Transporter"))
        doc.transporter = transporter
        changed = True
    if lr_no is not None:
        doc.lr_no = cstr(lr_no).strip()
        changed = True
    if signed_copy is not None:
        doc.custom_signed_copy = signed_copy or None
        changed = True

    if changed:
        doc.save()

    return {
        "name": doc.name,
        "transporter": doc.transporter,
        "transporter_name": doc.get("transporter_name"),
        "lr_no": doc.lr_no,
        "custom_signed_copy": doc.custom_signed_copy,
    }

# --------------------------------------------------------------------------
# Pick List review, for the Sales Order stock widget's "Pick Lists" button
# (public/js/sales_order.js — shared by the real Sales Order form and every
# dashboard tab that expands a Sales Order row)
# --------------------------------------------------------------------------

@frappe.whitelist()
def get_pick_lists_for_so(sales_order):
    """Every draft/submitted Pick List line tied to this Sales Order — one
    item now maps to one Pick List (see
    custom_script._create_pick_lists_one_per_item), so an order with several
    lines can have several to review at once. `pick_list_item` is the child
    row's own name, needed to edit a draft's quantity before submitting it
    (custom_script.update_and_submit_pick_list)."""
    _guard()
    rows = frappe.db.sql("""
        SELECT pl.name, pl.status, pl.docstatus, pli.name AS pick_list_item,
               pli.item_code, pli.item_name, pli.qty, pli.picked_qty, IFNULL(pli.delivered_qty, 0) AS delivered_qty,
               pli.warehouse,
               IFNULL(pl.custom_embroidery_hold_qty, 0) AS embroidery_hold_qty,
               pl.custom_embroidery_ewo AS embroidery_ewo
        FROM `tabPick List Item` pli
        JOIN `tabPick List` pl ON pl.name = pli.parent
        WHERE pli.sales_order = %(so)s AND pl.docstatus < 2
        ORDER BY pl.docstatus ASC, pl.creation ASC
    """, {"so": sales_order}, as_dict=1)
    # Embroidery trips each Pick List fed (sent → received), kept after the
    # hold is released — the flag + history the Pick List prompts show.
    from erp_dacsinc_custom.so_embroidery import embroidery_history_for_pick_lists
    hist = embroidery_history_for_pick_lists(list({r.name for r in rows}))
    for r in rows:
        r["embroidery_history"] = [t for t in hist.get(r.name, []) if t["item_code"] == r.item_code]
    # Submitted and no Delivery Note yet → can go back to draft (Revert to Draft).
    from erp_dacsinc_custom.so_embroidery import pick_list_revert_state
    pl_delivered = defaultdict(float)
    for r in rows:
        pl_delivered[r.name] += flt(r.delivered_qty)
    state = pick_list_revert_state([{"name": n, "docstatus": next(x.docstatus for x in rows if x.name == n),
                                     "status": next(x.status for x in rows if x.name == n),
                                     "delivered_qty": q} for n, q in pl_delivered.items()])
    by = {x["name"]: x for x in state}
    for r in rows:
        r["delivery_notes"] = by[r.name]["delivery_notes"]
        r["revertable"] = by[r.name]["revertable"]
    return rows


@frappe.whitelist()
def get_pick_list_rows(pick_list):
    """
    The lines of ONE Pick List — what is about to be picked, so the Pick Lists
    tab can ask for the actual picked qty per line before submitting instead of
    committing the full allocated qty on a bare confirm.

    `pick_list_item` is the child row's own name, which is what
    custom_script.update_and_submit_pick_list expects back.
    """
    _guard()
    frappe.get_doc("Pick List", pick_list).check_permission("read")
    return frappe.db.sql("""
        SELECT pli.name AS pick_list_item, pli.item_code, pli.item_name,
               pli.qty, pli.picked_qty, pli.warehouse, pli.uom, pli.stock_uom,
               pli.sales_order
        FROM `tabPick List Item` pli
        WHERE pli.parent = %(pl)s
        ORDER BY pli.idx ASC
    """, {"pl": pick_list}, as_dict=1)


@frappe.whitelist()
def get_draft_dn_si_for_so(sales_order):
    """Existing draft Delivery Notes/Sales Invoices already against this
    Sales Order — surfaced before offering to create a new one from the
    dashboard's "Create DN / SI" action, so that action never builds a
    duplicate draft next to one the user already started."""
    _guard()
    # Item-level detail, not just the ids: the whole question the user has at
    # this point is "is the thing I am about to create the same as the one I
    # already have?", and a bare document name cannot answer it. Returned per
    # draft so the prompt can list exactly what each one already covers —
    # which is also what create_dn_or_si_from_pick_lists nets off before
    # building anything (it refuses outright when a draft already covers the
    # lot), so the prompt and the guard describe the same facts.
    def _detail(doctype, rows):
        by_doc = {}
        for r in rows:
            by_doc.setdefault(r.parent, []).append({
                "item_code": r.item_code,
                "item_name": r.item_name or "",
                "qty": flt(r.qty, 3),
                "uom": r.uom or "",
            })
        return [{"name": name, "doctype": doctype, "items": items}
                for name, items in by_doc.items()]

    dn_rows = frappe.db.sql("""
        SELECT dn.name AS parent, dni.item_code, dni.item_name, dni.qty, dni.uom
        FROM `tabDelivery Note Item` dni
        JOIN `tabDelivery Note` dn ON dn.name = dni.parent
        WHERE dni.against_sales_order = %s AND dn.docstatus = 0 AND IFNULL(dn.is_return, 0) = 0
        ORDER BY dn.name, dni.idx
    """, sales_order, as_dict=True)
    si_rows = frappe.db.sql("""
        SELECT si.name AS parent, sii.item_code, sii.item_name, sii.qty, sii.uom
        FROM `tabSales Invoice Item` sii
        JOIN `tabSales Invoice` si ON si.name = sii.parent
        WHERE sii.sales_order = %s AND si.docstatus = 0 AND si.update_stock = 1 AND IFNULL(si.is_return, 0) = 0
        ORDER BY si.name, sii.idx
    """, sales_order, as_dict=True)

    draft_dns = sorted({r.parent for r in dn_rows})
    draft_sis = sorted({r.parent for r in si_rows})
    return {
        "draft_dns": draft_dns,
        "draft_sis": draft_sis,
        "draft_details": _detail("Delivery Note", dn_rows) + _detail("Sales Invoice", si_rows),
    }


# --------------------------------------------------------------------------
# Tab — Pending DN/SI (Sales Orders with a submitted Pick List still
# waiting on a Delivery Note or Sales Invoice)
# --------------------------------------------------------------------------

@frappe.whitelist()
def get_pick_list_flow(search=None, scope="open", page=1, page_size=100, days=None, merchandiser=None, order_category=None):
    """
    Every Pick List still needing someone to act on it, so a draft never sits
    forgotten — a draft Pick List holds no stock and delivers nothing until
    it's submitted, and until then the order behind it silently looks
    unfulfilled everywhere else.

    scope="open" (the default) means exactly that actionable set: Draft,
    Open, and Partly Delivered. scope="all" adds Completed and Cancelled for
    history/lookup. Deliberately NOT the same shape as the Sales-Order-centric
    tabs — the row here IS the Pick List, since the whole point is working
    through the Pick Lists themselves.
    """
    _guard_tab("picklist")

    conditions = []
    params = {}
    _add_party_filter(conditions, params, customer="pl.customer", list_key="picklist")
    # Item: Pick Lists with a line for that item (all picking is from the one warehouse,
    # so the table filters by item instead of warehouse).
    cond = _tf_condition(params, "picklist", "item", _tf("picklist").get("item"),
                         "EXISTS (SELECT 1 FROM `tabPick List Item` fi WHERE fi.parent = pl.name AND fi.item_code = {p})")
    if cond:
        conditions.append(cond)
    _add_status_filter(conditions, "picklist", "pl")
    # "All orders" = every live Pick List, finished ones included — never a
    # cancelled one (a Revert to Draft leaves the cancelled original behind,
    # and each revert would otherwise add another dead row).
    if cstr(scope) == "all":
        conditions.append("pl.docstatus < 2")
    else:
        conditions.append("pl.status IN ('Draft', 'Open', 'Partly Delivered')")
        conditions.append("pl.docstatus < 2")
    # The page's "Last N days" — by when the Pick List was created.
    if days:
        conditions.append("DATE(pl.creation) >= %(from_date)s AND DATE(pl.creation) < %(to_next)s")
        params["from_date"] = _from_date(days)
        params["to_next"] = _to_next(days)

    if search:
        for idx, word in enumerate(cstr(search).strip().split()):
            key = f"q_{idx}"
            conditions.append(
                f"(pl.name LIKE %({key})s OR pl.customer LIKE %({key})s"
                f" OR pl.customer_name LIKE %({key})s OR pl.parent_warehouse LIKE %({key})s"
                f" OR EXISTS (SELECT 1 FROM `tabPick List Item` s"
                f"            WHERE s.parent = pl.name AND (s.sales_order LIKE %({key})s"
                f"                  OR s.item_code LIKE %({key})s OR s.item_name LIKE %({key})s)))"
            )
            params[key] = f"%{word}%"

    # The row here is the Pick List itself, not a Sales Order, so the scope
    # goes through its own lines: a merchandiser sees a Pick List only when
    # it picks for an order that is theirs (their customer, or one they
    # raised), or when they raised the Pick List themselves. Without this
    # the one tab whose row IS the document showed every order's picks.
    if is_scoped_to_own_customers("picklist"):
        params["merch_scope"] = frappe.session.user
        conditions.append("""(pl.owner = %(merch_scope)s OR EXISTS (
            SELECT 1 FROM `tabPick List Item` pli
            JOIN `tabSales Order` so ON so.name = pli.sales_order
            LEFT JOIN `tabCustomer` cust ON cust.name = so.customer
            WHERE pli.parent = pl.name
              AND """ + _merch_scope_so() + "))")

    # The merchandiser is the one assigned to the Pick List's customer
    # (Customer.custom_merchandiser_user) — shown on every row and, like the
    # Sales Tracker, filterable by an admin/final-approver from the dropdown.
    # LEFT JOIN so a Pick List with no customer (e.g. a plain transfer) still
    # lists, just with no merchandiser.
    merch_join = ("LEFT JOIN `tabCustomer` plcust ON plcust.name = pl.customer"
                  " LEFT JOIN `tabUser` plmu ON plmu.name = plcust.custom_merchandiser_user")
    if merchandiser:
        conditions.append("plcust.custom_merchandiser_user = %(merchandiser)s")
        params["merchandiser"] = merchandiser

    # Order Category is per Sales Order, and a Pick List can pick for more than
    # one order, so filter to Pick Lists that have at least one line for an
    # order of that category (EXISTS, only when the filter is set — no cost
    # otherwise), and show every category it covers on the row (subquery below).
    if order_category:
        conditions.append("""EXISTS (SELECT 1 FROM `tabPick List Item` pcat
            JOIN `tabSales Order` pcatso ON pcatso.name = pcat.sales_order
            WHERE pcat.parent = pl.name AND pcatso.custom_order_category = %(order_category)s)""")
        params["order_category"] = order_category

    picklist_filter_options = _filter_options("picklist", [(f"`tabPick List` pl {merch_join}", conditions)], params, {
        "customer": ("pl.customer", "Customer")})
    picklist_filter_options.update({k: v for k, v in _filter_options(
        "picklist", [(f"`tabPick List` pl JOIN `tabPick List Item` fo ON fo.parent = pl.name {merch_join}", conditions)],
        params, {"item": ("fo.item_code", "Item")}).items() if k == "item"})
    paged = _paged_query(f"""
        SELECT pl.name, pl.docstatus, pl.status, pl.purpose, pl.company,
               pl.customer, pl.customer_name, pl.parent_warehouse,
               pl.per_delivered, pl.delivery_status, pl.modified, pl.creation, pl.owner,
               IFNULL(pl.custom_embroidery_hold_qty, 0) AS embroidery_hold_qty,
               pl.custom_embroidery_ewo AS embroidery_ewo,
               plcust.custom_merchandiser_user AS merchandiser_user,
               plmu.full_name AS merchandiser_name,
               (SELECT GROUP_CONCAT(DISTINCT pcatso.custom_order_category ORDER BY pcatso.custom_order_category SEPARATOR ', ')
                  FROM `tabPick List Item` pcat JOIN `tabSales Order` pcatso ON pcatso.name = pcat.sales_order
                  WHERE pcat.parent = pl.name) AS order_categories
        FROM `tabPick List` pl {merch_join}
        WHERE {' AND '.join(conditions)}
        ORDER BY FIELD(pl.status, 'Draft', 'Open', 'Partly Delivered') ASC, pl.modified DESC
    """, params, page, page_size)

    rows = paged["rows"]
    if not rows:
        return {**paged, "rows": [], "metrics": {"draft": 0, "open": 0, "partly": 0, "total": 0}, "filter_options": picklist_filter_options}

    names = [r.name for r in rows]

    # One aggregate for every listed Pick List rather than a query per row.
    # A draft row's own picked_qty is still 0 (only `qty` is populated until
    # submit — the same submit-only-counter trap as everywhere else in this
    # app), so "what this Pick List is actually for" has to read `qty` for a
    # draft and `picked_qty` for a submitted one.
    item_rows = frappe.db.sql("""
        SELECT parent,
               COUNT(*) AS item_count,
               COUNT(DISTINCT item_code) AS distinct_items,
               SUM(qty) AS total_qty,
               SUM(IFNULL(picked_qty, 0)) AS picked_qty,
               SUM(IFNULL(delivered_qty, 0)) AS delivered_qty,
               GROUP_CONCAT(DISTINCT sales_order) AS sales_orders,
               GROUP_CONCAT(DISTINCT warehouse) AS warehouses
        FROM `tabPick List Item`
        WHERE parent IN %(names)s
        GROUP BY parent
    """, {"names": tuple(names)}, as_dict=1)
    by_parent = {r.parent: r for r in item_rows}
    # The lines themselves (item, name, qty, picked) so the row says WHAT is picked.
    lines_by_parent = defaultdict(list)
    for li in frappe.db.sql("""
        SELECT parent, item_code, item_name, qty, IFNULL(picked_qty, 0) AS picked_qty, uom, stock_uom
        FROM `tabPick List Item`
        WHERE parent IN %(names)s
        ORDER BY parent, idx
    """, {"names": tuple(names)}, as_dict=1):
        lines_by_parent[li.parent].append({
            "item_code": li.item_code, "item_name": li.item_name or "",
            "qty": flt(li.qty), "picked_qty": flt(li.picked_qty), "uom": li.uom or li.stock_uom or ""})

    for r in rows:
        agg = by_parent.get(r.name)
        r["items"] = lines_by_parent.get(r.name, [])
        r["item_count"] = cint(agg.item_count) if agg else 0
        r["distinct_items"] = cint(agg.distinct_items) if agg else 0
        r["total_qty"] = flt(agg.total_qty) if agg else 0.0
        r["picked_qty"] = flt(agg.picked_qty) if agg else 0.0
        r["effective_qty"] = r["total_qty"] if cint(r.docstatus) == 0 else r["picked_qty"]

        # A Pick List can be delivered by EITHER route, and they update
        # different things: a Delivery Note writes each row's own
        # delivered_qty, while a Sales Invoice with Update Stock never touches
        # the child rows at all — only the parent's per_delivered /
        # delivery_status, which _reconcile_pick_lists_for_sales_orders keeps
        # current for both routes. Summing the child rows alone therefore
        # reported a fully-delivered Pick List as still awaiting a DN/SI —
        # confirmed live: three Pick Lists on a Completed, 100%-delivered,
        # 100%-billed order (delivered through one Update Stock invoice) each
        # showed "awaiting DN / SI" for their full picked qty. Take whichever
        # figure shows MORE delivery, so neither route is missed.
        child_delivered = flt(agg.delivered_qty) if agg else 0.0
        pct_delivered = flt(r.get("per_delivered")) * flt(r["effective_qty"]) / 100.0
        r["delivered_qty"] = max(child_delivered, pct_delivered)
        r["pending_delivery_qty"] = max(0.0, flt(r["effective_qty"]) - flt(r["delivered_qty"]))
        r["sales_orders"] = [s for s in ((agg.sales_orders or "").split(",") if agg else []) if s]
        r["warehouses"] = [w for w in ((agg.warehouses or "").split(",") if agg else []) if w]
        # The single thing this row is waiting on — what the tab exists to surface.
        # Held (qty out at a Full Piece embroidery jobber — see so_embroidery.py)
        # overrides "submit": the goods it would reserve for shipping are not
        # physically here yet, and Pick List.before_submit refuses it anyway.
        r["next_action"] = (
            "held" if flt(r.get("embroidery_hold_qty")) > 0.001
            else "submit" if cint(r.docstatus) == 0
            else ("deliver" if r["pending_delivery_qty"] > 0.001 else "none")
        )

    from erp_dacsinc_custom.so_embroidery import embroidery_history_for_pick_lists
    hist = embroidery_history_for_pick_lists(names)
    for r in rows:
        r["embroidery_history"] = hist.get(r.name, [])
    from erp_dacsinc_custom.so_embroidery import pick_list_revert_state
    pick_list_revert_state(rows)
    # Picked stock that is no longer on the shelf (stock_hold.missing_by_pick_list).
    from erp_dacsinc_custom.stock_hold import missing_by_pick_list
    missing = missing_by_pick_list([r.name for r in rows if cint(r.docstatus) < 2 and r.status not in ("Completed", "Cancelled")])
    for r in rows:
        r["stock_missing_qty"] = flt(missing.get(r.name, 0), 3)

    metrics = {
        "stock_missing": sum(1 for r in rows if r.get("stock_missing_qty")),
        "draft": sum(1 for r in rows if cint(r.docstatus) == 0),
        "open": sum(1 for r in rows if r.status == "Open"),
        "partly": sum(1 for r in rows if r.status == "Partly Delivered"),
        "total": paged.get("total", len(rows)),
    }
    _attach_creator_names(rows)
    return {**paged, "rows": rows, "metrics": metrics, "filter_options": picklist_filter_options}


@frappe.whitelist()
def get_billing_flow(days=120, search=None, scope="open", page=1, page_size=100, order_category=None):
    """
    Sales Orders still short of fully billed once picking has started — the
    Sales Tracker's own "Ready for Delivery" stage (a submitted Pick List,
    fully or partially, with no DN/SI yet) AND its "Need to Bill" stage (a
    Delivery Note already went out, but no Sales Invoice against it yet).

    Both come from the SAME single computation Sales Tracker's own
    stage_filter uses (_get_tracker_rows/_compute_stage_info) rather than an
    independent SQL definition, so this tab can never disagree with what the
    Tracker calls an order's stage. The two stages are combined on purpose:
    creating a Delivery Note is not the end of the job — the order is not
    actually done until a Sales Invoice exists too — so an order must stay
    visible here through both steps, not just the pre-DN one, or it reads as
    "handled" the moment a DN exists even though billing hasn't happened.
    """
    _guard()
    _guard_tab("billing")
    full = _get_tracker_rows(days=days, search=search, scope=scope, tab="billing",
                             order_category=order_category, with_filter_options=True)
    # Choosing "All" in the shared scope selector (#of-scope) already tells
    # _get_tracker_rows above to stop excluding Completed orders at the SQL
    # level — but this tab's own stage_key filter, unconditionally limited to
    # the two still-pending stages, silently threw them right back out
    # regardless of that choice. "All" on this tab specifically should mean
    # "every order that ever passed through this queue", not just the ones
    # still in it.
    allowed_stage_keys = ("ready_to_deliver", "need_to_bill", "completed") if scope == "all" \
        else ("ready_to_deliver", "need_to_bill")

    # An order can need billing without billing being its PRIMARY stage: part
    # of it shipped on a Delivery Note while the rest is still being picked or
    # sourced, so its primary stage is "partially_delivered" and the unbilled
    # delivered qty rides along as a secondary_action instead. Filtering on the
    # primary stage_key alone dropped exactly that order from this queue —
    # confirmed live: an 81.8%-delivered, 0%-billed order with a submitted
    # Delivery Note ready to invoice showed nowhere here at all. If
    # _compute_stage_info decided there is a billing action to take, this tab
    # is where it belongs, whichever slot that action ended up in.
    rows = [
        o for o in full["rows"]
        if o.get("stage", {}).get("stage_key") in allowed_stage_keys
        or o.get("stage", {}).get("secondary_action")
    ]

    # "Waiting for invoice" (on unless the table filter says "all"): only orders with delivered qty
    # not yet invoiced — billing is the primary stage, or a secondary action next to another stage
    # (part delivered / part invoiced). Orders only ready for a Delivery Note are left out.
    if cstr(_tf("billing").get("invoice")) != "all":
        rows = [o for o in rows if o.get("stage", {}).get("stage_key") == "need_to_bill"
                or o.get("stage", {}).get("secondary_action")]

    # The table's Stage filter: orders ready for a Delivery Note, or delivered and waiting
    # for the invoice (billing as the primary stage or as the secondary action).
    stage_pick = cstr(_tf("billing").get("stage"))
    if stage_pick == "deliver":
        rows = [o for o in rows if o.get("stage", {}).get("stage_key") == "ready_to_deliver"]
    elif stage_pick == "bill":
        rows = [o for o in rows if o.get("stage", {}).get("stage_key") == "need_to_bill"
                or o.get("stage", {}).get("secondary_action")]
    # Customer dropdown: the customers of the orders actually in this queue (when none is
    # chosen; with one chosen the queue holds only that customer, so keep the wider list).
    filter_options = full.get("filter_options")
    if filter_options and not cstr(_tf("billing").get("customer")):
        names = {o.get("customer"): o.get("customer_name") or o.get("customer") for o in rows if o.get("customer")}
        filter_options = {"list": "billing", "customer": sorted(([k, v] for k, v in names.items()), key=lambda x: cstr(x[1]).lower())}
    total = len(rows)
    page = max(1, cint(page))
    page_size = cint(page_size) or 100
    start = (page - 1) * page_size
    page_rows = rows[start:start + page_size]

    contact_map = _get_primary_contact_names_map([o.get("customer") for o in page_rows])
    for o in page_rows:
        o["contact_person_name"] = contact_map.get(o.get("customer"), "")

    # Total order value still sitting in this queue, across every matching
    # order — not just the displayed page.
    pending_value = sum(flt(o.get("grand_total")) * (100 - flt(o.get("per_billed"))) / 100 for o in rows)

    _attach_creator_names(page_rows)

    return {
        "orders": {
            "rows": page_rows,
            "total": total,
            "page": page,
            "page_size": page_size,
            "filter_options": filter_options,
        },
        "metrics": {
            "count": total,
            "pending_value": flt(pending_value),
        }
    }


# --------------------------------------------------------------------------
# Purchase Flow / Job Work / Finance — row-level "see items" toggle
# --------------------------------------------------------------------------

@frappe.whitelist()
def get_document_items(doctype, docname):
    """
    Item child-table rows for one document — backs the row-level "see items"
    toggle on Purchase Flow / Job Work / Finance (those rows are Purchase
    Orders, Material Requests, Receipts and Invoices, not Sales Orders, so
    the Sales Order stock widget doesn't apply — this shows the document's
    own line items instead).

    A subcontracted Purchase Order is a named special case: its own `items`
    are the raw/service material sent to the jobber, and `fg_item`/
    `fg_item_qty` on those same rows describe the finished good it produces
    — both are surfaced as separate rows so the panel reads as "sent X, get
    back Y" rather than just the raw material.
    """
    _guard("*")
    allowed = {"Purchase Order", "Material Request", "Purchase Receipt",
               "Subcontracting Receipt", "Sales Invoice", "Purchase Invoice"}
    if doctype not in allowed:
        frappe.throw(_("Unsupported document type: {0}").format(doctype))

    doc = frappe.get_doc(doctype, docname)
    doc.check_permission("read")
    is_subcontracted_po = doctype == "Purchase Order" and bool(doc.get("is_subcontracted"))

    rows = []
    for item in doc.get("items") or []:
        base = {
            "item_code": item.item_code, "item_name": item.get("item_name"),
            "qty": item.qty, "uom": item.get("uom"),
            "rate": item.get("rate"), "warehouse": item.get("warehouse"),
            "role": "Raw / Service Item" if is_subcontracted_po else None,
        }
        base.update(_doc_item_progress(doctype, item))
        rows.append(base)

        if is_subcontracted_po and item.get("fg_item"):
            # The finished good this row produces — ordered is fg_item_qty,
            # and received_qty on the SAME row is what has come back so far.
            fg_ordered = flt(item.get("fg_item_qty"))
            fg_received = flt(item.get("received_qty"))
            rows.append({
                "item_code": item.get("fg_item"), "item_name": None, "qty": item.get("fg_item_qty"),
                "uom": None, "rate": None, "warehouse": None, "role": "Finished Good",
                "ordered_qty": fg_ordered, "received_qty": fg_received,
                "pending_qty": max(0.0, fg_ordered - fg_received),
                "progress_label": "Received",
            })
    return rows


def _doc_item_progress(doctype, item):
    """
    Per-line "how much was asked for vs how much has actually arrived" for
    whichever document this row belongs to — the single question the items
    toggle exists to answer, and which a bare qty column can't.

    Each doctype tracks that under a different field, and for some the row's
    own `qty` IS the arrival (a Receipt) rather than the request, so this is
    resolved per doctype rather than assuming one shared field name.
    `progress_label` names what `received_qty` actually means there, so the
    column can never claim "Received" over a figure that means something else.
    """
    ordered = flt(item.get("qty"))

    if doctype == "Material Request":
        # The only doctype with BOTH figures natively: how much has been
        # turned into a Purchase Order, and how much of that has arrived.
        received = flt(item.get("received_qty"))
        return {
            "ordered_qty": ordered,
            "po_ordered_qty": flt(item.get("ordered_qty")),
            "received_qty": received,
            "pending_qty": max(0.0, ordered - received),
            "progress_label": "Received",
        }

    if doctype in ("Purchase Receipt", "Subcontracting Receipt"):
        # This row IS the receipt — `qty` is what arrived, so there is no
        # separate "ordered" to compare against on the row itself.
        return {
            "ordered_qty": None,
            "received_qty": ordered,
            "pending_qty": None,
            "rejected_qty": flt(item.get("rejected_qty")),
            "returned_qty": flt(item.get("returned_qty")),
            "progress_label": "Received",
        }

    if doctype == "Sales Invoice":
        delivered = flt(item.get("qty"))
        return {
            "ordered_qty": ordered,
            "received_qty": delivered,
            "pending_qty": 0.0,
            "progress_label": "Delivered",
        }

    if doctype == "Purchase Invoice":
        received = flt(item.get("qty"))
        return {
            "ordered_qty": ordered,
            "received_qty": received,
            "pending_qty": 0.0,
            "progress_label": "Received",
        }

    # Purchase Order tracks arrivals in received_qty.
    received = flt(item.get("received_qty"))
    return {
        "ordered_qty": ordered,
        "received_qty": received,
        "pending_qty": max(0.0, ordered - received),
        "progress_label": "Received",
    }


# --------------------------------------------------------------------------
# Tab — Stock Tracker (global item availability & Pick List reservations)
# --------------------------------------------------------------------------

def _get_global_pick_reservations(item_codes, warehouse=None):
    """
    {item_code: {"draft_qty": x, "submitted_qty": y}} — the same held_qty
    computation custom_script._get_pick_blockers already uses per Sales
    Order (draft rows count stock_qty, submitted rows count picked_qty
    minus delivered_qty, excluding Completed/Cancelled Pick Lists),
    aggregated globally across every Sales Order instead of scoped to one.
    """
    if not item_codes:
        return {}

    params = {"items": tuple(item_codes)}
    wh_filter = ""
    if warehouse:
        wh_filter = "AND pli.warehouse = %(warehouse)s"
        params["warehouse"] = warehouse

    rows = frappe.db.sql(f"""
        SELECT pli.item_code, pl.docstatus,
               SUM(CASE WHEN pli.picked_qty > 0 AND pl.docstatus = 1
                        THEN pli.picked_qty - IFNULL(pli.delivered_qty, 0)
                        ELSE pli.stock_qty END) AS reserved_qty
        FROM `tabPick List Item` pli
        JOIN `tabPick List` pl ON pl.name = pli.parent
        WHERE pli.item_code IN %(items)s
          AND (pli.picked_qty > 0 OR pli.stock_qty > 0)
          AND pl.status NOT IN ('Completed', 'Cancelled')
          AND pli.docstatus != 2
          {wh_filter}
        GROUP BY pli.item_code, pl.docstatus
    """, params, as_dict=1)

    out = {}
    for r in rows:
        entry = out.setdefault(r.item_code, {"draft_qty": 0.0, "submitted_qty": 0.0})
        entry["submitted_qty" if r.docstatus == 1 else "draft_qty"] += flt(r.reserved_qty)
    return out


def _pick_holds_by_warehouse(item_codes, warehouse=None):
    """{(item_code, warehouse): {"draft": x, "submitted": y}} — same rule as
    _get_global_pick_reservations (draft rows count stock_qty, submitted rows picked − delivered,
    Completed / Cancelled Pick Lists left out), per warehouse."""
    if not item_codes:
        return {}
    params = {"items": tuple(item_codes)}
    wh = ""
    if warehouse:
        wh, params["warehouse"] = "AND pli.warehouse = %(warehouse)s", warehouse
    out = {}
    for r in frappe.db.sql(f"""
        SELECT pli.item_code, pli.warehouse, pl.docstatus,
               SUM(CASE WHEN pl.docstatus = 1 THEN GREATEST(IFNULL(pli.picked_qty, 0) - IFNULL(pli.delivered_qty, 0), 0)
                        ELSE pli.stock_qty END) AS qty
        FROM `tabPick List Item` pli JOIN `tabPick List` pl ON pl.name = pli.parent
        WHERE pli.item_code IN %(items)s AND pl.docstatus < 2 AND pl.status NOT IN ('Completed', 'Cancelled') {wh}
        GROUP BY pli.item_code, pli.warehouse, pl.docstatus
    """, params, as_dict=1):
        e = out.setdefault((r.item_code, r.warehouse), {"draft": 0.0, "submitted": 0.0})
        e["submitted" if r.docstatus == 1 else "draft"] += flt(r.qty)
    return out


@frappe.whitelist()
def get_stock_tracker(search=None, warehouse=None, page=1, page_size=100):
    """
    Global (not per-Sales-Order) item availability report: physical stock by
    warehouse, how much of it is already reserved by draft/submitted Pick
    Lists across every Sales Order, and the resulting net-available
    quantity — stock that looks free in Bin may already be claimed by
    another order's Pick List.
    """
    _guard("stock")
    _guard_tab("stock")

    # Every stock item shows by default — search/warehouse only narrow from
    # there, they never gate which items appear. An item with zero stock and
    # no reservation is still a valid, useful row (it's the "out of stock"
    # signal); the warehouse filter narrows each item's figures below, not
    # the item list itself.
    conditions = ["i.disabled = 0", "i.is_stock_item = 1"]
    _has_stock = ("EXISTS (SELECT 1 FROM `tabBin` bf WHERE bf.item_code = i.name AND bf.actual_qty > 0"
                  + (" AND bf.warehouse = %(warehouse)s" if warehouse else "") + ")")
    _add_choice_filter(conditions, "stock", "stock", {"in": _has_stock, "out": f"NOT {_has_stock}"})
    params = {"warehouse": warehouse} if warehouse else {}
    if search:
        for idx, word in enumerate(search.strip().split()):
            param_key = f"q_{idx}"
            conditions.append(f"(i.item_code LIKE %({param_key})s OR i.item_name LIKE %({param_key})s)")
            params[param_key] = f"%{word}%"

    paged_items = _paged_query(f"""
        SELECT i.item_code, i.item_name, i.stock_uom
        FROM `tabItem` i
        WHERE {' AND '.join(conditions)}
        ORDER BY i.item_code
    """, params, page, page_size)
    items = paged_items["rows"]
    if not items:
        return {**paged_items, "rows": []}

    item_codes = [i.item_code for i in items]

    # What each number means (also on the page's header tooltips and legend):
    #   held   = set aside for orders, not free: draft Pick Lists + submitted Pick Lists (picked,
    #            not delivered) + goods at the embroidery jobber from an order's stock + raw
    #            material bought for an order (the last two live in the hold warehouse only)
    #   free   = on hand − held
    #   booked = submitted Sales Orders still to deliver (ERPNext's Bin.reserved_qty; draft Sales
    #            Orders never count); booked_not_picked = booked − what Pick Lists already cover
    #   after_orders = free − booked_not_picked (negative = short)
    from erp_dacsinc_custom import stock_hold
    bin_params = {"items": tuple(item_codes)}
    bin_where = "item_code IN %(items)s AND (actual_qty != 0 OR reserved_qty != 0)"
    if warehouse:
        bin_where += " AND warehouse = %(warehouse)s"
        bin_params["warehouse"] = warehouse
    bins = frappe.db.sql(f"""
        SELECT item_code, warehouse, actual_qty, reserved_qty
        FROM `tabBin` WHERE {bin_where} ORDER BY actual_qty DESC
    """, bin_params, as_dict=1)
    picks = _pick_holds_by_warehouse(item_codes, warehouse)
    hold_wh = stock_hold.HOLD_WAREHOUSE
    other_holds = {}
    if not warehouse or warehouse == hold_wh:
        for code, hs in stock_hold.holds_for(item_codes).items():
            e = other_holds.setdefault(code, {"embroidery": 0.0, "earmark": 0.0})
            for h in hs:
                if h["kind"] in e:
                    e[h["kind"]] += flt(h["qty"])

    by_item = {}
    for b_ in bins:
        by_item.setdefault(b_.item_code, {})[b_.warehouse] = b_
    for (code, wh) in picks:
        by_item.setdefault(code, {}).setdefault(wh, frappe._dict(item_code=code, warehouse=wh, actual_qty=0, reserved_qty=0))
    for code in other_holds:
        by_item.setdefault(code, {}).setdefault(hold_wh, frappe._dict(item_code=code, warehouse=hold_wh, actual_qty=0, reserved_qty=0))

    def figures(code, wh, b_):
        pk = picks.get((code, wh), {})
        oh = other_holds.get(code, {}) if wh == hold_wh else {}
        f = {"warehouse": wh, "actual_qty": flt(b_.actual_qty), "picked_draft_qty": flt(pk.get("draft")),
             "picked_submitted_qty": flt(pk.get("submitted")), "embroidery_qty": flt(oh.get("embroidery")),
             "earmark_qty": flt(oh.get("earmark")), "booked_qty": flt(b_.reserved_qty)}
        f["held_qty"] = f["picked_draft_qty"] + f["picked_submitted_qty"] + f["embroidery_qty"] + f["earmark_qty"]
        f["free_qty"] = max(0.0, f["actual_qty"] - f["held_qty"])
        f["over_held"] = max(0.0, f["held_qty"] - f["actual_qty"])
        f["booked_not_picked"] = max(0.0, f["booked_qty"] - f["picked_draft_qty"] - f["picked_submitted_qty"])
        f["after_orders"] = f["free_qty"] - f["booked_not_picked"]
        return f

    result = []
    keys = ("actual_qty", "picked_draft_qty", "picked_submitted_qty", "embroidery_qty", "earmark_qty", "booked_qty",
            "held_qty", "free_qty", "over_held", "booked_not_picked", "after_orders")
    # With one warehouse chosen (VV Puram by default), the stock everywhere else — shown apart.
    other = {}
    if warehouse:
        for r in frappe.db.sql("""
            SELECT item_code, warehouse, actual_qty FROM `tabBin`
            WHERE item_code IN %(items)s AND warehouse != %(wh)s AND actual_qty != 0
            ORDER BY actual_qty DESC
        """, {"items": tuple(item_codes), "wh": warehouse}, as_dict=1):
            other.setdefault(r.item_code, []).append({"warehouse": r.warehouse, "actual_qty": flt(r.actual_qty)})
    for i in items:
        whs = [figures(i.item_code, wh, b_) for wh, b_ in (by_item.get(i.item_code) or {}).items()]
        whs.sort(key=lambda w: -w["actual_qty"])
        tot = {k: flt(sum(w[k] for w in whs), 3) for k in keys}
        result.append({
            "item_code": i.item_code, "item_name": i.item_name, "stock_uom": i.stock_uom,
            "total_available_stock": tot["actual_qty"], "warehouse_stock": whs, **tot,
            "net_available": tot["free_qty"],
            "other_warehouses": other.get(i.item_code, []),
            "other_qty": flt(sum(o["actual_qty"] for o in other.get(i.item_code, [])), 3),
        })
    return {**paged_items, "rows": result, "hold_warehouse": hold_wh}

@frappe.whitelist()
def get_warehouses():
    _guard("*")
    return frappe.get_all("Warehouse", filters={"disabled": 0, "is_group": 0},
                           fields=["name"], order_by="name")


@frappe.whitelist()
def get_stock_reservation_details(item_code, warehouse, kind):
    """
    Which documents are actually behind one of the Stock Tracker's three
    Bin reservation counters, for its "click the count, see why" drill-down.
    Bin itself only stores the number — this re-derives the source rows the
    same way ERPNext's own Bin recalculation does for each counter:

      reserved                -> submitted, open Sales Order Item lines
      reserved_for_production -> submitted, open Work Order requirements
      reserved_for_subcontract -> submitted, open Subcontracting Order /
                                  old-flow Purchase Order raw-material
                                  requirements (both subcontracting flows)
    """
    _guard("*")
    params = {"item_code": item_code, "warehouse": warehouse}

    if kind in ("embroidery", "earmark"):
        from erp_dacsinc_custom import stock_hold
        rows = [h for h in stock_hold.holds_for([item_code]).get(item_code, []) if h["kind"] == kind]
        names = {h.get("sales_order") for h in rows if h.get("sales_order")}
        cust = dict(frappe.get_all("Sales Order", filters={"name": ["in", list(names)]}, fields=["name", "customer_name"],
                                   as_list=True)) if names else {}
        return [{"name": h["doc"], "sales_order": h.get("sales_order"), "customer_name": cust.get(h.get("sales_order"), ""),
                 "qty": h["qty"], "doctype": "Embroidery Work Order" if kind == "embroidery" else "Sales Order"} for h in rows]

    if kind == "reserved" and not warehouse:
        return frappe.db.sql("""
            SELECT so.name, so.customer_name, soi.warehouse, soi.qty, soi.delivered_qty,
                   (soi.qty - soi.delivered_qty) AS outstanding_qty
            FROM `tabSales Order Item` soi JOIN `tabSales Order` so ON so.name = soi.parent
            WHERE soi.item_code = %(item_code)s AND IFNULL(soi.delivered_by_supplier, 0) = 0
              AND so.docstatus = 1 AND so.status NOT IN ('On Hold', 'Closed') AND soi.qty > soi.delivered_qty
            ORDER BY so.transaction_date DESC
        """, params, as_dict=1)

    if kind == "reserved":
        # Matches erpnext.stock.stock_balance.get_reserved_qty's own two
        # sources: a direct Sales Order Item line, or the item riding along
        # as a component of a Product Bundle sold on the order (a Packed
        # Item row) — Bin.reserved_qty sums both, so a bundle-only
        # reservation would otherwise show a count with nothing behind it.
        direct = frappe.db.sql("""
            SELECT so.name, so.customer_name, soi.qty, soi.delivered_qty,
                   (soi.qty - soi.delivered_qty) AS outstanding_qty
            FROM `tabSales Order Item` soi
            JOIN `tabSales Order` so ON so.name = soi.parent
            WHERE soi.item_code = %(item_code)s AND soi.warehouse = %(warehouse)s
              AND (soi.delivered_by_supplier IS NULL OR soi.delivered_by_supplier = 0)
              AND so.docstatus = 1 AND so.status NOT IN ('On Hold', 'Closed')
              AND soi.qty > soi.delivered_qty
            ORDER BY so.transaction_date DESC
        """, params, as_dict=1)

        bundled = frappe.db.sql("""
            SELECT so.name, so.customer_name, pi.qty,
                   IFNULL(soi.delivered_qty, 0) AS delivered_qty,
                   (pi.qty - IFNULL(soi.delivered_qty, 0)) AS outstanding_qty
            FROM `tabPacked Item` pi
            JOIN `tabSales Order` so ON so.name = pi.parent AND pi.parenttype = 'Sales Order'
            LEFT JOIN `tabSales Order Item` soi ON soi.name = pi.parent_detail_docname
            WHERE pi.item_code = %(item_code)s AND pi.warehouse = %(warehouse)s
              AND pi.item_code != pi.parent_item
              AND so.docstatus = 1 AND so.status NOT IN ('On Hold', 'Closed')
            ORDER BY so.transaction_date DESC
        """, params, as_dict=1)

        return list(direct) + list(bundled)

    if kind == "production":
        return frappe.db.sql("""
            SELECT wo.name, wo.status, woi.required_qty, woi.transferred_qty,
                   (woi.required_qty - woi.transferred_qty) AS outstanding_qty
            FROM `tabWork Order Item` woi
            JOIN `tabWork Order` wo ON wo.name = woi.parent
            WHERE woi.item_code = %(item_code)s AND wo.source_warehouse = %(warehouse)s
              AND wo.docstatus = 1 AND wo.status NOT IN ('Stopped', 'Completed', 'Closed')
              AND (woi.required_qty - woi.transferred_qty) > 0
            ORDER BY wo.creation DESC
        """, params, as_dict=1)

    if kind == "subcontract":
        new_flow = frappe.db.sql("""
            SELECT sco.name, 'Subcontracting Order' AS doctype, sco.supplier, sup.supplier_name,
                   scosi.required_qty AS qty
            FROM `tabSubcontracting Order Supplied Item` scosi
            JOIN `tabSubcontracting Order` sco ON sco.name = scosi.parent
            LEFT JOIN `tabSupplier` sup ON sup.name = sco.supplier
            WHERE scosi.rm_item_code = %(item_code)s AND scosi.reserve_warehouse = %(warehouse)s
              AND sco.docstatus = 1 AND sco.per_received < 100
        """, params, as_dict=1)
        old_flow = frappe.db.sql("""
            SELECT po.name, 'Purchase Order' AS doctype, po.supplier, sup.supplier_name,
                   poisup.required_qty AS qty
            FROM `tabPurchase Order Item Supplied` poisup
            JOIN `tabPurchase Order` po ON po.name = poisup.parent
            LEFT JOIN `tabSupplier` sup ON sup.name = po.supplier
            WHERE poisup.rm_item_code = %(item_code)s AND poisup.reserve_warehouse = %(warehouse)s
              AND po.docstatus = 1 AND IFNULL(po.is_old_subcontracting_flow, 0) = 1
              AND po.per_received < 100
        """, params, as_dict=1)
        return list(new_flow) + list(old_flow)

    if kind == "pick_draft":
        wh_cond = ""
        if warehouse:
            wh_cond = "AND pli.warehouse = %(warehouse)s"
        from erp_dacsinc_custom import pick_people
        # who made it / which merchandiser looks after the order (pick_people.py)
        return pick_people.attach(frappe.db.sql(f"""
            SELECT pl.name, pli.warehouse, pli.sales_order, so.customer_name, pli.stock_qty AS qty
            FROM `tabPick List Item` pli
            JOIN `tabPick List` pl ON pl.name = pli.parent
            LEFT JOIN `tabSales Order` so ON so.name = pli.sales_order
            WHERE pli.item_code = %(item_code)s
              AND pli.stock_qty > 0
              AND pl.docstatus = 0
              AND pl.status NOT IN ('Completed', 'Cancelled')
              AND pli.docstatus != 2
              {wh_cond}
            ORDER BY pl.creation DESC
        """, params, as_dict=1), pl_key="name")

    if kind == "pick_submitted":
        wh_cond = ""
        if warehouse:
            wh_cond = "AND pli.warehouse = %(warehouse)s"
        from erp_dacsinc_custom import pick_people
        # who made it / which merchandiser looks after the order (pick_people.py)
        return pick_people.attach(frappe.db.sql(f"""
            SELECT pl.name, pli.warehouse, pli.sales_order, so.customer_name,
                   (pli.picked_qty - IFNULL(pli.delivered_qty, 0)) AS qty
            FROM `tabPick List Item` pli
            JOIN `tabPick List` pl ON pl.name = pli.parent
            LEFT JOIN `tabSales Order` so ON so.name = pli.sales_order
            WHERE pli.item_code = %(item_code)s
              AND pli.picked_qty > IFNULL(pli.delivered_qty, 0)
              AND pl.docstatus = 1
              AND pl.status NOT IN ('Completed', 'Cancelled')
              AND pli.docstatus != 2
              {wh_cond}
            ORDER BY pl.creation DESC
        """, params, as_dict=1), pl_key="name")

    frappe.throw(_("Unknown reservation kind: {0}").format(kind))


@frappe.whitelist()
def get_approval_permissions():
    """
    Deprecated: kept as a thin wrapper because it is a whitelisted, public
    method and something outside this app may still call it by name.

    Superseded by get_order_flow_permissions(), which returns everything this
    used to plus the per-tab visibility map (`tabs` / `allowed_tabs`).
    """
    return get_order_flow_permissions()


def _get_primary_contact_names_map(customers):
    """Bulk-fetch each customer's primary contact's first name, keyed by
    customer — one query for a whole page of rows instead of a Contact
    fetch per row. Used everywhere a dashboard shows a customer name, so
    the merchandiser/approver can see at a glance who to actually call.

    Falls back to any Contact linked via Dynamic Link when
    customer_primary_contact itself isn't set — same fallback
    verify_customer_details uses for the same reason: a customer that has
    a contact on file but never got it marked "primary" shouldn't just
    show nothing.
    """
    customers = list({c for c in customers if c})
    if not customers:
        return {}

    rows = frappe.db.sql("""
        SELECT cust.name AS customer, con.first_name AS contact_first_name
        FROM `tabCustomer` cust
        JOIN `tabContact` con ON con.name = cust.customer_primary_contact
        WHERE cust.name IN %(customers)s
    """, {"customers": tuple(customers)}, as_dict=1)
    contact_map = {r.customer: r.contact_first_name for r in rows if r.contact_first_name}

    missing = [c for c in customers if c not in contact_map]
    if missing:
        fallback_rows = frappe.db.sql("""
            SELECT dl.link_name AS customer, con.first_name AS contact_first_name
            FROM `tabDynamic Link` dl
            JOIN `tabContact` con ON con.name = dl.parent
            WHERE dl.link_doctype = 'Customer' AND dl.link_name IN %(customers)s AND dl.parenttype = 'Contact'
        """, {"customers": tuple(missing)}, as_dict=1)
        for r in fallback_rows:
            if r.contact_first_name:
                contact_map.setdefault(r.customer, r.contact_first_name)

    return contact_map


@frappe.whitelist()
def get_pending_approvals(search=None, merchandiser=None, approval_stage=None, page=1, page_size=100, days=None, order_category=None):
    _guard()
    _guard_tab("approval")
    setup_sales_order_workflow()
    
    conditions = ["so.docstatus = 0", _NOT_DISABLED_SO, _NOT_BULK_SO]
    params = {}
    _add_party_filter(conditions, params, customer="so.customer", list_key="approval")
    # The page's "Last N days" — by order date, like the Sales Tracker.
    if days:
        conditions.append("so.transaction_date >= %(from_date)s AND so.transaction_date < %(to_next)s")
        params["from_date"] = _from_date(days)
        params["to_next"] = _to_next(days)

    conditions.append("(so.workflow_state in ('Draft', 'Pending Merchandiser Approval', 'Pending Final Approval', 'Rejected') or so.workflow_state is null or so.workflow_state = '')")
    
    if approval_stage:
        if approval_stage == "Draft":
            conditions.append("(so.workflow_state = 'Draft' OR so.workflow_state IS NULL OR so.workflow_state = '')")
        else:
            conditions.append("so.workflow_state = %(approval_stage)s")
            params["approval_stage"] = approval_stage

    settings = frappe.get_single("Admin Settings")
    final_users = [d.user for d in settings.sales_order_final_approval or []]
    is_final_approver = frappe.session.user in final_users or "System Manager" in frappe.get_roles() or frappe.session.user == "Administrator"

    if merchandiser:
        conditions.append("cust.custom_merchandiser_user = %(me)s")
        params["me"] = merchandiser
    elif is_scoped_to_own_customers("approval"):
        # scoped merchandiser: their own orders (+ their customers' with the filter on), and —
        # always — every order of a customer with no merchandiser yet while it can still be
        # approved and claimed (Unassigned Orders), whoever created it
        own = _merch_scope_so().replace("%(merch_scope)s", "%(me)s")
        conditions.append(f"""({own} OR (IFNULL(cust.custom_merchandiser_user, '') = ''
            AND (IFNULL(so.workflow_state, '') IN ('', 'Draft', 'Pending Merchandiser Approval'))))""")
        params["me"] = frappe.session.user
    else:
        clause = [
            "LOWER(cust.custom_merchandiser_user) = LOWER(%(me)s)",
            "cust.custom_merchandiser_user IS NULL",
            "cust.custom_merchandiser_user = ''",
            "LOWER(so.owner) = LOWER(%(me)s)"
        ]
        if is_final_approver:
            # Same "sees every merchandiser" breadth already granted for
            # Pending Final Approval — without this, a final approver who
            # rejects an order (Pending Final Approval -> Rejected) loses
            # visibility of it the moment they do, for any order whose
            # customer isn't also their own. The Rejected Orders tab
            # (below) is exactly where they'd expect to keep seeing it.
            clause.append("so.workflow_state IN ('Pending Final Approval', 'Rejected')")
        conditions.append(f"({' OR '.join(clause)})")
        params["me"] = frappe.session.user

    if order_category:
        conditions.append("so.custom_order_category = %(order_category)s")
        params["order_category"] = order_category

    if search:
        for idx, word in enumerate(search.strip().split()):
            param_key = f"q_{idx}"
            conditions.append(f"""(
                so.name LIKE %({param_key})s 
                OR so.customer_name LIKE %({param_key})s 
                OR so.customer LIKE %({param_key})s 
                OR EXISTS(SELECT 1 FROM `tabSales Order Item` WHERE parent = so.name AND (item_code LIKE %({param_key})s OR item_name LIKE %({param_key})s))
            )""")
            params[param_key] = f"%{word}%"
        
    approval_filter_options = _filter_options(
        "approval", [("`tabSales Order` so LEFT JOIN `tabCustomer` cust ON cust.name = so.customer", conditions)], params,
        {"customer": ("so.customer", "Customer")})
    paged = _paged_query(f"""
        SELECT so.name, so.customer, so.customer_name, so.transaction_date, so.delivery_date,
               so.workflow_state, so.grand_total, so.currency, so.owner, so.modified,
               so.custom_order_category,
               cust.custom_merchandiser_user,
               u.full_name AS custom_merchandiser_name,
               owner_u.full_name AS creator_name,
               (SELECT content FROM `tabComment`
                WHERE reference_doctype = 'Sales Order' AND reference_name = so.name
                  AND (content LIKE '%%Rejected%%' OR content LIKE '%%Rejection%%')
                ORDER BY creation DESC LIMIT 1) as rejection_comment
        FROM `tabSales Order` so
        LEFT JOIN `tabCustomer` cust ON cust.name = so.customer
        LEFT JOIN `tabUser` u ON u.name = cust.custom_merchandiser_user
        LEFT JOIN `tabUser` owner_u ON owner_u.name = so.owner
        WHERE {' AND '.join(conditions)}
        ORDER BY so.modified DESC
    """, params, page, page_size)
    orders = paged["rows"]

    # Bulk-fetch every displayed order's items in one query instead of one
    # `Sales Order Item` fetch per row — with a full page of orders this
    # used to mean a query per row just to build the "items" summary text.
    items_by_so = defaultdict(list)
    if orders:
        for it in frappe.get_all(
            "Sales Order Item", filters={"parent": ["in", [o.name for o in orders]]},
            fields=["parent", "item_name", "qty"],
        ):
            items_by_so[it.parent].append(it)

    contact_map = _get_primary_contact_names_map([o.customer for o in orders])
    # who sent each order for approval and who approved it as merchandiser (so_stage.py)
    from erp_dacsinc_custom.so_stage import approval_trails
    trails = approval_trails([o.name for o in orders])

    for o in orders:
        o["approval_trail"] = trails.get(o.name)
        items_formatted = []
        for it in items_by_so.get(o.name, []):
            qty_val = it.qty
            if qty_val == int(qty_val):
                qty_str = str(int(qty_val))
            else:
                qty_str = str(qty_val)
            items_formatted.append(f"{it.item_name} ({qty_str})")
        o["items_list"] = ", ".join(items_formatted)
        o["contact_person_name"] = contact_map.get(o.customer, "")
        # Which stage rejected this order — for the Rejected Orders tab's
        # own filter pills. Derived from the same rejection_comment already
        # fetched above rather than a new column: reject_sales_orders now
        # writes a distinct "Rejected at Final Approval" label specifically
        # for that stage (see there), so its presence is a reliable signal.
        # A comment predating that change reads as plain "Rejected by ..."
        # and defaults to "merchandiser" — the correct guess for every
        # rejection recorded before this distinction existed, since a
        # final-stage rejection was the less common path.
        if o.get("workflow_state") == "Rejected":
            comment = o.get("rejection_comment") or ""
            o["rejected_stage"] = "final" if "Final Approval" in comment else "merchandiser"
            # who / when / why for the row's Reason line — the same reading as the
            # Sales Order form's alert (so_stage.rejection)
            from erp_dacsinc_custom.so_stage import rejection
            o["rejection"] = rejection(o.name)

    # This tab already resolves creator_name via the owner_u JOIN above — this
    # call is a no-op for any row that JOIN matched. It only helps a row whose
    # owner is a deleted/renamed User, where the LEFT JOIN silently leaves
    # creator_name NULL; _attach_creator_names falls back to the raw id there
    # instead of the row showing no creator at all.
    _attach_creator_names(orders)

    paged["filter_options"] = approval_filter_options
    return paged


@frappe.whitelist()
def verify_customer_details(sales_order):
    _guard()
    so = frappe.get_doc("Sales Order", sales_order)
    customer_name = so.customer
    customer = frappe.get_doc("Customer", customer_name)
    
    address = customer.customer_primary_address
    if not address:
        address = frappe.db.get_value("Dynamic Link", {"parenttype": "Address", "link_doctype": "Customer", "link_name": customer_name}, "parent")

    contact = customer.customer_primary_contact
    if not contact:
        contact = frappe.db.get_value("Dynamic Link", {"parenttype": "Contact", "link_doctype": "Customer", "link_name": customer_name}, "parent")

    # Defaults for the dialog's Billing/Shipping Address pickers: whatever
    # this SO already has set wins (a merchandiser may have already picked a
    # specific address for this order); only fall back to the Customer's
    # primary address when the SO has never had one set at all.
    default_billing_address = so.customer_address or address or ""
    default_shipping_address = so.shipping_address_name or so.customer_address or address or ""

    from frappe.contacts.doctype.address.address import get_address_display
    billing_address_display = get_address_display(default_billing_address) if default_billing_address else ""
    shipping_address_display = get_address_display(default_shipping_address) if default_shipping_address else ""

    contact_details = {}
    if contact:
        cont_doc = frappe.get_cached_doc("Contact", contact)
        mobile_no = cont_doc.mobile_no or ""
        if not mobile_no and cont_doc.phone_nos:
            mobile_no = cont_doc.phone_nos[0].phone or ""
        email = cont_doc.email_id or ""
        if not email and cont_doc.email_ids:
            email = cont_doc.email_ids[0].email_id or ""
            
        contact_details = {
            "first_name": cont_doc.first_name or "",
            "mobile_no": mobile_no,
            "email": email
        }
    
    return {
        "customer": customer_name,
        "customer_display_name": customer.customer_name or customer_name,
        "gstin": customer.gstin or "",
        "gst_category": customer.gst_category or "",
        "tax_category": customer.tax_category or "",
        "customer_primary_address": address or "",
        "customer_primary_contact": contact or "",
        "billing_address": default_billing_address,
        "shipping_address": default_shipping_address,
        "billing_address_display": billing_address_display or "",
        "shipping_address_display": shipping_address_display or "",
        "contact_details": contact_details,
        "workflow_state": so.workflow_state,
        "skip_delivery_note": so.skip_delivery_note or 0,
        "missing": {
            "gstin": not customer.gstin,
            "tax_category": not customer.tax_category,
            "customer_primary_address": not address,
            "customer_primary_contact": not contact
        }
    }


@frappe.whitelist()
def verify_bulk_sales_orders(sales_orders):
    _guard()
    import json
    if isinstance(sales_orders, str):
        sales_orders = json.loads(sales_orders)
        
    results = {}
    for so_name in sales_orders:
        results[so_name] = verify_customer_details(so_name)
    return results


def add_custom_workflow_comment(ref_doctype, ref_name, label, detail_comment=None):
    import datetime
    now_str = datetime.datetime.now().strftime("%d-%b-%Y %I:%M %p")
    user_fullname = frappe.db.get_value("User", frappe.session.user, "full_name") or frappe.session.user
    
    text = f"{label} by {user_fullname} on {now_str}"
    if detail_comment:
        text += f": {detail_comment}"
        
    comment = frappe.new_doc("Comment")
    comment.comment_type = "Comment"
    comment.reference_doctype = ref_doctype
    comment.reference_name = ref_name
    comment.content = text
    comment.insert(ignore_permissions=True)


@frappe.whitelist()
def approve_sales_orders(sales_orders):
    _guard()
    _guard_act("approval", "final")  # bulk approve lives only on Pending Final SO Approval
    import json
    if isinstance(sales_orders, str):
        sales_orders = json.loads(sales_orders)
        
    settings = frappe.get_single("Admin Settings")
    allowed_final_users = [d.user for d in settings.sales_order_final_approval or []]
    is_admin_or_system_mgr = "System Manager" in frappe.get_roles() or frappe.session.user == "Administrator"
    
    for so_name in sales_orders:
        doc = frappe.get_doc("Sales Order", so_name)
        state_before = doc.workflow_state or "Draft"
        
        if doc.workflow_state == "Pending Final Approval":
            if frappe.session.user not in allowed_final_users and not is_admin_or_system_mgr:
                frappe.throw(_("You are not authorized to perform Final Approval for Sales Order {0}.").format(so_name))
        
        if state_before in ("Draft", "", "Rejected"):
            # Transition from Draft/Rejected to Pending Merchandiser Approval first
            frappe.model.workflow.apply_workflow(doc, "Submit for Merchandiser Approval")
            doc = frappe.get_doc("Sales Order", so_name)

        transitions = frappe.model.workflow.get_transitions(doc)
        action = None
        for t in transitions:
            if t.next_state in ("Pending Final Approval", "Approved") and t.action in ("Approve", "Final Approve"):
                action = t.action
                break
        
        if not action:
            for t in transitions:
                if "approve" in t.action.lower() or "final" in t.action.lower():
                    action = t.action
                    break
                    
        if not action:
            frappe.throw(_("No valid transition found to approve Sales Order {0} in state {1}.").format(so_name, doc.workflow_state))
            
        frappe.model.workflow.apply_workflow(doc, action)
        
        if state_before in ("Draft", "Pending Merchandiser Approval", "Rejected", ""):
            add_custom_workflow_comment(doc.doctype, doc.name, "Merchandiser Approved")
        elif state_before == "Pending Final Approval":
            add_custom_workflow_comment(doc.doctype, doc.name, "Final Approved")
        
        # A merchandiser who pushes an order through to final approval takes
        # ownership of that customer; an admin doing the same does not.
        if doc.workflow_state == "Pending Final Approval":
            claim_customer_merchandiser(doc.customer)


@frappe.whitelist()
def reject_sales_orders(sales_orders, comment):
    _guard()
    import json
    if isinstance(sales_orders, str):
        sales_orders = json.loads(sales_orders)
        
    for so_name in sales_orders:
        doc = frappe.get_doc("Sales Order", so_name)
        # Captured before apply_workflow overwrites workflow_state — the only
        # place that still records WHICH stage rejected this order. The
        # Rejected Orders tab's stage pills (get_pending_approvals' own
        # rejected_stage, derived from this same comment) rely on it.
        state_before = doc.workflow_state or "Draft"

        transitions = frappe.model.workflow.get_transitions(doc)
        action = None
        for t in transitions:
            if t.next_state == "Rejected" and t.action in ("Reject", "Cancel"):
                action = t.action
                break

        if not action:
            for t in transitions:
                if "reject" in t.action.lower() or "reject" in t.next_state.lower():
                    action = t.action
                    break

        if not action:
            frappe.throw(_("No valid transition found to reject Sales Order {0}.").format(so_name))

        frappe.model.workflow.apply_workflow(doc, action)
        label = "Rejected at Final Approval" if state_before == "Pending Final Approval" else "Rejected"
        add_custom_workflow_comment(doc.doctype, doc.name, label, comment)


def _drop_stale_contact_links(cont):
    """
    Remove any `links` row (Dynamic Link) whose target document no longer
    exists — e.g. a Lead that was later deleted without also cleaning up
    the Contact it once pointed at. Frappe's own link validation refuses to
    save a Contact carrying a dangling reference ("Could not find Link
    Name: ..."), so without this, an action that has nothing to do with
    that stale link (approving a Sales Order, which re-saves the customer's
    primary contact along the way) fails on data the approval step never
    touched. Confirmed live: DAC-CID-0032's primary contact "Parth Mehta"
    still carried a `links` row to Lead DAC-LEAD-0059, deleted at some
    point after that Lead was converted to a Customer.
    """
    stale = [d for d in cont.links if not frappe.db.exists(d.link_doctype, d.link_name)]
    for d in stale:
        cont.links.remove(d)


def _billing_gst_check(so, gstin, billing_address=None):
    """An order takes its GST Category and GSTIN from the billing address, not from the customer. When the customer has a
    GSTIN and the address does not give one: {"level", "message"}, else None.
    - use_customer: no address, same state → the order takes them from the customer
    - fill_address: the address (of this customer only) has no GSTIN, same state → put the customer's in it
    - ask:          another state's or a shared address without GSTIN → only the user can say; the order stays Unregistered
    - block:        no address and another state → CGST + SGST or IGST can't be known"""
    gstin = (gstin or "").strip()
    if not gstin or (so.gst_category or "Unregistered") != "Unregistered" and not billing_address:
        return None
    number = frappe.bold(frappe.utils.escape_html(gstin))
    address = billing_address or so.customer_address
    if not address:
        if (so.place_of_supply or "")[:2] == gstin[:2]:
            return {"level": "use_customer", "message": _("This order has no Billing Address. The GST number {0} is taken from the customer. Please add the address before making the invoice.").format(number)}
        return {"level": "block", "message": _("Please choose the Billing Address. The customer's GST number {0} is of another state than the order's Place of Supply ({1}), so the address decides between CGST + SGST and IGST.").format(
            number, frappe.utils.escape_html(so.place_of_supply or "-"))}

    a = frappe.db.get_value("Address", address, ["gstin", "gst_category", "gst_state_number"], as_dict=True) or frappe._dict()
    if a.gstin or a.gst_category == "Overseas":
        return None
    link = frappe.utils.get_link_to_form("Address", address)
    parties = set(frappe.get_all("Dynamic Link", filters={"parenttype": "Address", "parent": address,
        "link_doctype": ["in", ["Customer", "Supplier", "Company"]]}, fields=["link_doctype", "link_name"], as_list=True))
    if a.gst_state_number == gstin[:2] and parties == {("Customer", so.customer)}:
        return {"level": "fill_address", "message": _("The billing address {0} had no GST number. The customer's GST number {1} is put in it.").format(link, number)}
    return {"level": "ask", "message": _("The billing address {0} has no GST number, and the customer's {1} can't be put in it: the address is in another state or belongs to others too. The order will be Unregistered, and its invoice will not carry a GST number. Approve it like this?").format(link, number)}


@frappe.whitelist()
def check_billing_gst(sales_order, gstin=None, billing_address=None):
    """The approval windows ask this before they save anything (workflow.js › wf_check_billing_gst)."""
    _guard()
    return _billing_gst_check(frappe.get_doc("Sales Order", sales_order), gstin, billing_address) or {}


@frappe.whitelist()
def save_and_approve_sales_order(sales_order, gstin=None, gst_category=None, tax_category=None, billing_address=None, shipping_address=None, contact_data=None, skip_delivery_note=None):
    _guard()
    so = frappe.get_doc("Sales Order", sales_order)
    gst = _billing_gst_check(so, gstin, billing_address) or {}
    if gst.get("level") == "block":
        frappe.throw(gst["message"], title=_("Billing Address needed"))
    customer_name = so.customer

    customer = frappe.get_doc("Customer", customer_name)
    if gstin is not None:
        customer.gstin = gstin
    if gst_category is not None:
        customer.gst_category = gst_category
    if tax_category is not None:
        customer.tax_category = tax_category

    customer.save(ignore_permissions=True)

    # billing_address / shipping_address are Address doc names picked from
    # this Customer's existing addresses (or a brand-new one created via the
    # Link field's own "Create a New Address" option) — deliberately scoped
    # to THIS Sales Order alone. Earlier this used to write into the
    # Customer's own customer_primary_address, so picking or adding an
    # address for one order silently changed the default for every other
    # order against the same customer too.

    cont_name = None
    if contact_data:
        contact_dict = frappe.parse_json(contact_data)
        if contact_dict.get("first_name"):
            primary_contact = customer.customer_primary_contact
            if not primary_contact:
                primary_contact = frappe.db.get_value("Dynamic Link", {"parenttype": "Contact", "link_doctype": "Customer", "link_name": customer_name}, "parent")
                
            if primary_contact:
                cont = frappe.get_doc("Contact", primary_contact)
            else:
                cont = frappe.new_doc("Contact")
                cont.is_primary_contact = 1
                cont.append("links", {
                    "link_doctype": "Customer",
                    "link_name": customer_name
                })
                
            cont.first_name = contact_dict.get("first_name")
            
            if contact_dict.get("mobile_no"):
                if not cont.phone_nos:
                    cont.append("phone_nos", {
                        "phone": contact_dict.get("mobile_no"),
                        "is_primary_phone": 1
                    })
                else:
                    cont.phone_nos[0].phone = contact_dict.get("mobile_no")
            if contact_dict.get("email"):
                if not cont.email_ids:
                    cont.append("email_ids", {
                        "email_id": contact_dict.get("email"),
                        "is_primary": 1
                    })
                else:
                    cont.email_ids[0].email_id = contact_dict.get("email")

            _drop_stale_contact_links(cont)
            cont.save(ignore_permissions=True)
            cont_name = cont.name
            
            if not customer.customer_primary_contact:
                customer.db_set("customer_primary_contact", cont_name)
                
    if billing_address:
        so.customer_address = billing_address
    if shipping_address:
        so.shipping_address_name = shipping_address
    if cont_name:
        so.contact_person = cont_name
    if gstin is not None:
        so.billing_address_gstin = gstin
    if gst.get("level") == "use_customer":
        so.gst_category = customer.gst_category
    elif gst.get("level") == "fill_address":
        # the order then takes both from the address, as always
        address = frappe.get_doc("Address", billing_address or so.customer_address)
        address.gstin, address.gst_category = customer.gstin, customer.gst_category
        address.save(ignore_permissions=True)
        address.add_comment("Comment", _("GST number {0} added from the customer while approving {1}.").format(customer.gstin, so.name))
    if skip_delivery_note is not None:
        so.skip_delivery_note = int(skip_delivery_note)
    so.save(ignore_permissions=True)
            
    approve_sales_orders([sales_order])


@frappe.whitelist()
def approve_sales_order_with_comment(sales_order, comment, skip_delivery_note=None):
    _guard()
    so = frappe.get_doc("Sales Order", sales_order)
    if skip_delivery_note is not None:
        so.skip_delivery_note = int(skip_delivery_note)
        so.save(ignore_permissions=True)
    
    state_before = so.workflow_state or "Draft"
    if state_before in ("Draft", "", "Rejected"):
        frappe.model.workflow.apply_workflow(so, "Submit for Merchandiser Approval")
        so = frappe.get_doc("Sales Order", sales_order)

    add_custom_workflow_comment(so.doctype, so.name, "Merchandiser Approved (with missing details)", comment)
    
    transitions = frappe.model.workflow.get_transitions(so)
    action = None
    for t in transitions:
        if t.next_state == "Pending Final Approval" and t.action in ("Approve", "Final Approve"):
            action = t.action
            break
            
    if not action:
        for t in transitions:
            if "approve" in t.action.lower():
                action = t.action
                break
                
    if not action:
        frappe.throw(_("No valid transition found to approve Sales Order {0}.").format(sales_order))
        
    frappe.model.workflow.apply_workflow(so, action)

    # Same ownership rule as the bulk approval path — merchandisers claim, admins don't.
    claim_customer_merchandiser(so.customer)


def setup_sales_order_workflow(force=False):
    if not force and frappe.db.exists("Workflow", "Sales Order Workflow"):
        return
        
    # Ensure Workflow States exist
    for s in ["Draft", "Pending Merchandiser Approval", "Pending Final Approval", "Approved", "Rejected"]:
        if not frappe.db.exists("Workflow State", s):
            state_doc = frappe.new_doc("Workflow State")
            state_doc.workflow_state_name = s
            state_doc.insert(ignore_permissions=True)
            
    # Ensure Merchandiser User role exists
    if not frappe.db.exists("Role", "Merchandiser User"):
        role_doc = frappe.new_doc("Role")
        role_doc.role_name = "Merchandiser User"
        role_doc.insert(ignore_permissions=True)

    # Ensure the Sales Order Final Approver role exists — see
    # order_flow_permissions.sync_sales_order_final_approver_role for why it
    # exists and how it stays assigned to the right users.
    if not frappe.db.exists("Role", "Sales Order Final Approver"):
        role_doc = frappe.new_doc("Role")
        role_doc.role_name = "Sales Order Final Approver"
        role_doc.desk_access = 1
        role_doc.insert(ignore_permissions=True)

    # Ensure Workflow Actions exist in Workflow Action Master
    for a in ["Submit for Merchandiser Approval", "Approve", "Reject", "Bulk Approve"]:
        if not frappe.db.exists("Workflow Action Master", a):
            action_doc = frappe.new_doc("Workflow Action Master")
            action_doc.workflow_action_name = a
            action_doc.insert(ignore_permissions=True)

    if frappe.db.exists("Workflow", "Sales Order Workflow"):
        workflow = frappe.get_doc("Workflow", "Sales Order Workflow")
        workflow.states = []
        workflow.transitions = []
    else:
        workflow = frappe.new_doc("Workflow")
        workflow.workflow_name = "Sales Order Workflow"
        workflow.document_type = "Sales Order"
        workflow.workflow_state_field = "workflow_state"
        workflow.is_active = 1
        workflow.override_status = 1
    
    workflow.append("states", {"state": "Draft", "doc_status": 0, "allow_edit": "All"})
    workflow.append("states", {"state": "Pending Merchandiser Approval", "doc_status": 0, "allow_edit": "Merchandiser User"})
    # Admin edits an order waiting for final approval (user, 18-11-2026; every System Manager user on live also
    # holds Admin) — patches/so_final_approval_edit_admin.py sets the same on existing sites.
    workflow.append("states", {"state": "Pending Final Approval", "doc_status": 0, "allow_edit": "Admin"})
    workflow.append("states", {"state": "Approved", "doc_status": 1, "allow_edit": "System Manager"})
    workflow.append("states", {"state": "Rejected", "doc_status": 0, "allow_edit": "All"})
    # More roles may edit an order waiting for approval (user, 18-11-2026): a second row for the same state adds a
    # role (Frappe's form reads every row) — patches/so_pending_states_edit_rows.py adds the same on existing sites.
    workflow.append("states", {"state": "Pending Merchandiser Approval", "doc_status": 0, "allow_edit": "Admin"})
    workflow.append("states", {"state": "Pending Merchandiser Approval", "doc_status": 0, "allow_edit": "Sales Order Final Approver"})
    workflow.append("states", {"state": "Pending Final Approval", "doc_status": 0, "allow_edit": "Sales Order Final Approver"})
    # Operations Manager: the merchandiser step for every customer (patches/operations_manager_role.py on existing sites)
    if frappe.db.exists("Role", "Operations Manager"):
        workflow.append("states", {"state": "Pending Merchandiser Approval", "doc_status": 0, "allow_edit": "Operations Manager"})
    
    # allow_self_approval=1 here too: approve_sales_orders() auto-submits a
    # Draft straight through this transition before applying "Approve" in
    # the very same call, as the very same acting user — so when that user
    # is also the order's creator (see the Approve transitions below), this
    # earlier step would already trip Frappe's "Self approval is not
    # allowed" guard before ever reaching Approve. This transition alone
    # only enters the approval queue; it grants no approval by itself.
    workflow.append("transitions", {
        "state": "Draft",
        "action": "Submit for Merchandiser Approval",
        "next_state": "Pending Merchandiser Approval",
        "allowed": "All",
        "allow_self_approval": 1,
        # NOT for bulk / make-to-stock orders — those go Draft → Approved via "Bulk Approve" only, never through
        # the merchandiser sales flow. A normal order (flag 0/NULL) still matches, so it is unchanged.
        "condition": "doc.custom_is_bulk_order != 1"
    })
    workflow.append("transitions", {
        "state": "Draft",
        "action": "Reject",
        "next_state": "Rejected",
        "allowed": "All"
    })
    # Bulk / make-to-stock orders: one-step Draft → Approved, and ONLY for an order carrying the bulk flag
    # (the condition). A normal order never matches, so every other transition is left exactly as it was
    # (see bulk_order.py). Allowed to the Bulk Order Approver bridge role (synced from Admin Settings > Bulk
    # Production Approval) plus System Manager / Super Admin, same as the final-approval transition — a row
    # per role is Frappe's way to allow any one of several roles. allow_self_approval=1: a bulk order has no
    # customer/merchandiser, so whoever may approve it can.
    bulk_roles = ["System Manager", "Super Admin"]
    if frappe.db.exists("Role", "Bulk Order Approver"):
        bulk_roles.append("Bulk Order Approver")
    for bulk_role in bulk_roles:
        workflow.append("transitions", {
            "state": "Draft",
            "action": "Bulk Approve",
            "next_state": "Approved",
            "allowed": bulk_role,
            "condition": "doc.custom_is_bulk_order == 1",
            "allow_self_approval": 1
        })
    # allow_self_approval=1 on the Approve transition only (not Reject —
    # rejecting your own order needs no such exception): the creator of a
    # Sales Order may push it through the merchandiser-approval step
    # themselves even when its customer's assigned merchandiser is someone
    # else — e.g. an operational user who places an order on a
    # merchandiser's behalf. Without this, Frappe's own workflow engine
    # (has_approval_access in frappe/model/workflow.py) throws "Self
    # approval is not allowed" for anyone whose own Sales Order this is,
    # regardless of role. This is a deliberate exception, confirmed with the
    # business: only the merchandiser-approval Approve transitions get it —
    # the separate Pending Final Approval stage's Approve transitions do
    # NOT, so final approval still requires someone other than the creator.
    workflow.append("transitions", {
        "state": "Pending Merchandiser Approval",
        "action": "Approve",
        "next_state": "Pending Final Approval",
        "allowed": "Merchandiser User",
        "allow_self_approval": 1
    })
    workflow.append("transitions", {
        "state": "Pending Merchandiser Approval",
        "action": "Reject",
        "next_state": "Rejected",
        "allowed": "Merchandiser User"
    })
    # Sales Order Final Approver also covers the merchandiser step, not just
    # final approval — a final approver can push an order through both
    # stages without needing the separate Merchandiser User role too.
    workflow.append("transitions", {
        "state": "Pending Merchandiser Approval",
        "action": "Approve",
        "next_state": "Pending Final Approval",
        "allowed": "Sales Order Final Approver",
        "allow_self_approval": 1
    })
    workflow.append("transitions", {
        "state": "Pending Merchandiser Approval",
        "action": "Reject",
        "next_state": "Rejected",
        "allowed": "Sales Order Final Approver"
    })
    # Operations Manager approves / rejects the merchandiser step like a merchandiser, for every customer
    # (docs/operations-manager.md).
    if frappe.db.exists("Role", "Operations Manager"):
        workflow.append("transitions", {"state": "Pending Merchandiser Approval", "action": "Approve",
                                        "next_state": "Pending Final Approval", "allowed": "Operations Manager",
                                        "allow_self_approval": 1})
        workflow.append("transitions", {"state": "Pending Merchandiser Approval", "action": "Reject",
                                        "next_state": "Rejected", "allowed": "Operations Manager"})
    workflow.append("transitions", {
        "state": "Pending Final Approval",
        "action": "Approve",
        "next_state": "Approved",
        "allowed": "System Manager"
    })
    workflow.append("transitions", {
        "state": "Pending Final Approval",
        "action": "Reject",
        "next_state": "Rejected",
        "allowed": "System Manager"
    })
    # Extra rows for the SAME transition, each gated on a different role, are
    # the standard Frappe way to allow any one of several roles to trigger
    # it: System Manager and Super Admin for the admin override (matching
    # ADMIN_ROLES in order_flow_permissions.py — Super Admin exists
    # specifically to bypass Order Flow checks the same way System Manager
    # does, so it must clear this workflow gate too), and Sales Order Final
    # Approver for whoever is actually listed in Admin Settings > Sales
    # Order Final Approval (see
    # order_flow_permissions.sync_sales_order_final_approver_role).
    for extra_role in ("Super Admin", "Sales Order Final Approver"):
        workflow.append("transitions", {
            "state": "Pending Final Approval",
            "action": "Approve",
            "next_state": "Approved",
            "allowed": extra_role
        })
        workflow.append("transitions", {
            "state": "Pending Final Approval",
            "action": "Reject",
            "next_state": "Rejected",
            "allowed": extra_role
        })
    workflow.append("transitions", {
        "state": "Rejected",
        "action": "Submit for Merchandiser Approval",
        "next_state": "Pending Merchandiser Approval",
        "allowed": "All"
    })
    
    workflow.save(ignore_permissions=True)


def add_docshare(share_doctype, share_name, user, read=1, write=0, share=0, everyone=0, notify=0):
    if not user:
        return
        
    share_name_db = frappe.db.get_value("DocShare", {
        "share_doctype": share_doctype,
        "share_name": share_name,
        "user": user
    })

    # A Quotation's lead owner (DAC CRM) can also submit it (docs/quotation-sharing.md)
    submit = 0
    if share_doctype == "Quotation":
        from erp_dacsinc_custom.quotation_sharing import submit_for_lead_owner_share
        submit = submit_for_lead_owner_share(user, write)

    if share_name_db:
        values = {
            "read": read,
            "write": write,
            "share": share,
            "notify_by_email": notify
        }
        if share_doctype == "Quotation":
            values["submit"] = submit
        frappe.db.set_value("DocShare", share_name_db, values, update_modified=False)
    else:
        name = frappe.generate_hash(length=10)
        frappe.db.sql("""
            INSERT INTO `tabDocShare` 
            (name, creation, modified, modified_by, owner, docstatus, idx,
             share_doctype, share_name, user, `read`, `write`, submit, share, notify_by_email, everyone)
            VALUES (%s, NOW(), NOW(), %s, %s, 0, 0, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        """, (name, frappe.session.user or "Administrator", frappe.session.user or "Administrator",
              share_doctype, share_name, user, read, write, submit, share, notify, everyone))


@frappe.whitelist()
def get_so_approvers(sales_order):
    from erp_dacsinc_custom.so_stage import for_form as so_stage_for_form
    _guard()
    so = frappe.get_doc("Sales Order", sales_order)
    state = so.workflow_state or "Draft"
    
    # Merchandiser info
    merchandiser = frappe.db.get_value("Customer", so.customer, "custom_merchandiser_user")
    merchandiser_fullname = None
    if merchandiser:
        merchandiser_fullname = frappe.db.get_value("User", merchandiser, "full_name") or merchandiser
        
    # Final approval info
    settings = frappe.get_doc("Admin Settings")
    final_users = [d.user for d in settings.sales_order_final_approval or []]
    final_fullnames = []
    for u in final_users:
        fn = frappe.db.get_value("User", u, "full_name") or u
        final_fullnames.append(fn)
        
    return {
        "state": state,
        "merchandiser": merchandiser,
        "merchandiser_fullname": merchandiser_fullname,
        "final_approvers": final_fullnames,
        "final_users": final_users,
        # the form's Order Stage / rejection alert (so_stage.py)
        "stage": so_stage_for_form(so.name),
    }


@frappe.whitelist()
def get_merchandisers():
    if not _reads_so():
        return []  # built on Sales Orders: nothing to show, not an error
    return frappe.db.sql("""
        SELECT DISTINCT u.name, u.full_name
        FROM `tabUser` u
        JOIN `tabHas Role` hr ON hr.parent = u.name
        WHERE hr.role = 'Merchandiser User' AND u.enabled = 1
        ORDER BY u.full_name ASC
    """, as_dict=1)


@frappe.whitelist()
def get_customer_industries():
    """Distinct Customer.industry values actually in use — for the Sales
    Tracker's industry filter dropdown. Sourced from real Customer data
    rather than the full Industry Type master (get_warehouses's "every
    non-disabled warehouse" precedent doesn't fit here: Industry Type ships
    with ~20 default entries, most never assigned to a customer, which
    would only pad the dropdown with choices that can never match a row)."""
    if not _reads_so():
        return []  # built on Sales Orders: nothing to show, not an error
    return frappe.db.sql("""
        SELECT DISTINCT cust.industry AS name
        FROM `tabCustomer` cust
        WHERE IFNULL(cust.industry, '') != ''
        ORDER BY cust.industry ASC
    """, as_dict=1)


@frappe.whitelist()
def get_last_seen():
    val = frappe.db.get_value("DefaultValue", {"parent": frappe.session.user, "defkey": "dac_order_flow_last_seen"}, "defvalue")
    return val or ""


@frappe.whitelist()
def set_last_seen(ts):
    # Check if value already exists for this user
    name = frappe.db.get_value("DefaultValue", {"parent": frappe.session.user, "defkey": "dac_order_flow_last_seen"}, "name")
    if name:
        frappe.db.set_value("DefaultValue", name, "defvalue", ts)
    else:
        # Create a new DefaultValue record
        doc = frappe.get_doc({
            "doctype": "DefaultValue",
            "parent": frappe.session.user,
            "parenttype": "User",
            "parentfield": "defaults",
            "defkey": "dac_order_flow_last_seen",
            "defvalue": ts
        })
        doc.insert(ignore_permissions=True)
    frappe.db.commit()


@frappe.whitelist()
def mark_notification_as_seen(event_doctype, event_name, event_docstatus=None, event_status=None, tab="tracker"):
    """Clear one notification on ONE tab, for the session user only."""
    seen_dict = _load_seen_dict()
    seen_dict[_seen_key(tab, event_doctype, event_name, event_docstatus, event_status)] = 1
    _save_seen_dict(seen_dict)
    return True


@frappe.whitelist()
def mark_all_notifications_as_seen(events, tab="tracker"):
    """
    Clear a batch of notifications on ONE tab only, for the session user only.

    "Mark all seen" is per tab by design: the same event surfaces on several
    tabs, and clearing the Purchase queue must not silently clear the Tracker
    for whoever works that one — see _seen_key.
    """
    import json
    if isinstance(events, str):
        events = json.loads(events)

    seen_dict = _load_seen_dict()
    for ev in events:
        seen_dict[_seen_key(tab, ev.get("doctype"), ev.get("name"),
                            ev.get("docstatus"), ev.get("status"))] = 1
    _save_seen_dict(seen_dict)
    return True


@frappe.whitelist()
def mark_notification_as_unseen(event_doctype, event_name, event_docstatus=None, event_status=None, tab="tracker"):
    """Bring one notification back as pending on ONE tab, for this user only."""
    seen_dict = _load_seen_dict()
    seen_dict.pop(_seen_key(tab, event_doctype, event_name, event_docstatus, event_status), None)
    _save_seen_dict(seen_dict)
    return True


@frappe.whitelist()
def repost_bin_qty(item_code, warehouse):
    _guard("stock")
    _guard_act("stock")  # "Recalculate Bin Qty" in the Stock Tracker's reservation popup
    from erpnext.stock.stock_balance import repost_stock
    repost_stock(item_code, warehouse, only_bin=True)
    return True


# Every doctype that feeds the Order Flow dashboard (see hooks.py's doc_events —
# Sales Order, Material Request, Purchase Order, Purchase Receipt, Pick List,
# Delivery Note, Sales Invoice, Purchase Invoice, Subcontracting Order,
# Subcontracting Receipt, Embroidery Work Order — Full Piece, Panel and Stock Transfer)
# calls this on on_update/on_cancel. order_flow.js listens for this exact
# event and silently re-fetches whatever tab is currently open — so the
# dashboard reflects any change (anyone's, anywhere) without the user ever
# needing to reload or even switch away and back. Broadcast to every
# connected Desk user (no room/user/doctype given) since any open dashboard
# may be looking at data this change affects; after_commit so a change that
# gets rolled back later in the same request never fires a false signal.
# Deliberately never allowed to raise — a notification side-channel must
# never be able to break the document's own save/submit/cancel.
def _broadcast_scope(doc):
    """
    (sales_orders, item_codes) a document change touches — so an open Sales
    Order form can tell whether ITS Item Stock & Action Plan is affected and
    refresh itself (public/js/sales_order.js, so_listen_realtime). Items are
    included because a stock move for an item (a receipt, a transfer) changes
    every order that uses it, not just the one it is tagged to.
    """
    sos, items = set(), set()
    if doc.doctype == "Sales Order":
        sos.add(doc.name)
    for row in (doc.get("items") or []) + (doc.get("locations") or []):
        for f in ("sales_order", "against_sales_order"):
            if row.get(f):
                sos.add(row.get(f))
        for f in ("item_code", "fg_item", "main_item_code", "rm_item_code"):
            if row.get(f):
                items.add(row.get(f))
    if doc.get("saels_order_id"):
        sos.add(doc.get("saels_order_id"))
    pos = {doc.get("purchase_order")} if doc.get("purchase_order") else set()
    if doc.get("subcontracting_order"):
        pos.add(frappe.db.get_value("Subcontracting Order", doc.get("subcontracting_order"), "purchase_order"))
    pos |= {r.get("purchase_order") for r in (doc.get("items") or []) if r.get("purchase_order")}
    pos.discard(None)
    if pos:
        sos |= set(frappe.get_all("Purchase Order Item", filters={"parent": ["in", list(pos)], "sales_order": ["is", "set"]},
                                  pluck="sales_order", distinct=True))
    return sorted(s for s in sos if s), sorted(items)


def broadcast_order_flow_change(doc, method=None):
    try:
        sales_orders, item_codes = _broadcast_scope(doc)
        frappe.publish_realtime(
            "order_flow_changed",
            {"doctype": doc.doctype, "name": doc.name, "user": frappe.session.user,
             "sales_orders": sales_orders, "item_codes": item_codes},
            after_commit=True,
        )
        if sales_orders:
            # the stage the Sales Order list shows and filters by (so_stage.py) — after
            # commit, since a DN's on_update runs before per_delivered is updated
            frappe.enqueue("erp_dacsinc_custom.so_stage.refresh", queue="short",
                           names=sales_orders, enqueue_after_commit=True)
    except Exception:
        frappe.log_error(title="Order Flow: realtime broadcast failed")





@frappe.whitelist()
def get_so_request_options(sales_order):
    """
    Backs the Sales Tracker's "Request" prompt: what this Sales Order still
    has to ask for, split the way the Sales Order's own Item Stock & Action
    Plan splits it —

      rm  raw material for BOM lines (Material Request, purpose Raw Material):
          the RM table's "To Request", combined per raw material
      fg  trade items (plain lines, bought as-is): the line's To Make/Buy
          less anything already on a PO / MR

    Read straight from get_item_stock_details_bulk (one order), so the
    prompt can never offer a qty the Sales Order page disagrees with.
    """
    from erp_dacsinc_custom.custom_script import get_item_stock_details_bulk
    so = frappe.get_doc("Sales Order", sales_order)
    so.check_permission("read")
    pairs = list(dict.fromkeys(
        f"{(i.item_code or '').strip()}||{(i.bom_no or '').strip() or 'no_bom'}"
        for i in sorted(so.items, key=lambda x: x.idx)))
    data = get_item_stock_details_bulk(pairs, sales_order)

    rm, fg = {}, []
    for d in data.values():
        rp = d.get("rm_procurement_status") or {}
        if d.get("is_bom_item") and d.get("bom_no"):
            for it in rp.get("rm_items_status") or []:
                short = flt(it.get("rm_shortfall_total"))
                if short <= 0.001:
                    continue
                key = (it["rm_code"], d.get("warehouse") or "")
                row = rm.setdefault(key, {
                    "item_code": it["rm_code"], "item_name": it.get("rm_name") or it["rm_code"],
                    "uom": it.get("rm_uom") or "", "warehouse": d.get("warehouse") or "",
                    "qty": 0.0, "needed_by": [],
                    "reserved_for": list((it.get("rm_held_by") or {}).keys()),
                })
                row["qty"] = flt(row["qty"] + short, 3)
                row["needed_by"].append(f"{d['item_code']} ({flt(short, 2)})")
        else:
            covered = flt(d.get("total_incoming_qty")) + flt(d.get("total_paper_coverage_qty"))
            qty = flt(max(0.0, flt(rp.get("fg_shortfall")) - covered), 3)
            if qty <= 0.001:
                continue
            fg.append({
                "item_code": d["item_code"], "item_name": d.get("item_name") or d["item_code"],
                "uom": d.get("stock_uom") or "", "warehouse": d.get("warehouse") or "",
                "qty": qty, "ordered": flt(d.get("required_qty")),
                "delivered": flt(d.get("delivered_qty")), "covered": flt(covered, 3),
                "reserved_as_rm": flt(d.get("rm_earmarked_qty"), 3),
            })
    return {"company": so.company, "rm": list(rm.values()), "fg": fg}


# The steps a Sales Order line moves through, furthest-along first — how the
# Order Status view splits each line's qty. Labels are the dashboard's own
# words (Delivery column, Current Stage).
_SO_STATUS_STEPS = (
    ("delivered", "Delivered", "ready"),               # dispatched AND invoiced
    ("dispatched", "Dispatched", "dn"),                 # DN submitted, not invoiced yet
    ("to_dispatch", "To Be Dispatched (Draft)", "wait"),# on a draft DN
    ("picked", "Picked", "planned"),                    # submitted Pick List, not on a DN
    ("picking", "Picking (Draft PL)", "draft"),         # draft Pick List
    ("at_embroidery", "At Embroidery", "planned"),      # out at an SO-direct embroidery jobber
    ("in_stock", "In Stock (not picked)", "ready"),     # free finished stock for this line
    ("incoming", "On PO / Being Made", "info"),         # submitted PO / Subcontract PO / EWO
    ("requested", "Requested (MR / draft PO)", "wait"),
    ("not_started", "Not Started", "blocked"),
)


@frappe.whitelist()
def get_so_overall_status(sales_order):
    """
    "Where is this order, exactly?" — every line of one Sales Order split
    into the steps above (qty per step, summing to the line's qty), one plain
    sentence per line, and whole-order totals. Built from the same
    get_item_stock_details_bulk figures as the Item Stock & Action Plan, so the
    two never disagree.
    """
    from erp_dacsinc_custom.custom_script import get_item_stock_details_bulk
    so = frappe.get_doc("Sales Order", sales_order)
    so.check_permission("read")
    pairs = list(dict.fromkeys(
        f"{(i.item_code or '').strip()}||{(i.bom_no or '').strip() or 'no_bom'}"
        for i in sorted(so.items, key=lambda x: x.idx)))
    data = get_item_stock_details_bulk(pairs, sales_order)

    lines, totals = [], defaultdict(float)
    for pair in pairs:
        d = data.get(pair) or {}
        item_code, bom = pair.split("||", 1)
        rows = [i for i in so.items if (i.item_code or "").strip() == item_code
                and ((i.bom_no or "").strip() or "no_bom") == bom]
        ordered = sum(flt(i.qty) for i in rows)
        delivered = min(ordered, sum(flt(i.delivered_qty) for i in rows))
        billed = sum(flt(i.billed_amt) / flt(i.rate) if flt(i.rate) else 0 for i in rows)
        invoiced = min(delivered, billed)
        rp = d.get("rm_procurement_status") or {}
        draft_dn = sum(flt(x.get("qty")) for x in (d.get("row_dns") or []) if cint(x.get("docstatus")) == 0)

        left = max(0.0, ordered - delivered)
        steps = {"delivered": invoiced, "dispatched": max(0.0, delivered - invoiced)}

        def take(key, qty):
            nonlocal left
            q = max(0.0, min(left, flt(qty)))
            steps[key] = flt(q, 3)
            left = flt(left - q, 3)
        # Qty sent for embroidery from a DRAFT Pick List is on that Pick List
        # AND at the jobber — it counts once, as At Embroidery.
        held_on_draft = sum(flt(v) for v in {p.get("pick_list_name"): p.get("embroidery_hold_qty")
                                             for p in (d.get("picked_for_this_so_details") or [])
                                             if cint(p.get("docstatus")) == 0}.values())
        take("to_dispatch", draft_dn)
        take("picked", max(0.0, flt(d.get("picked_submitted_undelivered_qty")) - draft_dn))
        take("at_embroidery", d.get("embroidery_this_so_qty"))
        take("picking", max(0.0, flt(d.get("picked_draft_qty_so")) - held_on_draft))
        take("in_stock", rp.get("fg_free_stock") if rp.get("fg_free_stock") is not None else 0)
        take("incoming", d.get("total_incoming_qty"))
        take("requested", d.get("total_paper_coverage_qty"))
        steps["not_started"] = flt(left, 3)

        parts = [f"{flt(steps[k], 2):g} {lbl}" for k, lbl, _t in _SO_STATUS_STEPS if flt(steps.get(k)) > 0.001]
        note = ""
        if flt(steps["not_started"]) > 0.001 and d.get("is_bom_item"):
            # The Item Stock & Action Plan's own rule (sales_order.js › so_buy_btn): a Subcontract PO
            # needs the raw material on the shelf for this qty; missing material that is all on an
            # MR / PO already (nothing left To Request) is waiting, not short.
            rm_rows = rp.get("rm_items_status") or []
            missing = [x for x in rm_rows if flt(x.get("rm_available_stock"), 2)
                       < flt(flt(steps["not_started"]) * flt(x.get("rm_qty_per_fg")), 2)]
            if not missing:
                note = "raw material ready — create Subcontract PO"
            elif all(flt(x.get("rm_shortfall_total")) <= 0.0005 for x in missing):
                note = "raw material requested — waiting for stock, then Subcontract PO"
            else:
                note = "raw material short — Request RM"
        elif flt(steps["not_started"]) > 0.001:
            note = "nothing raised yet — Raise MR / PO"
        for k in steps:
            totals[k] += flt(steps[k])
        totals["ordered"] += ordered
        lines.append({
            "item_code": item_code, "item_name": d.get("item_name") or item_code,
            "bom_no": None if bom == "no_bom" else bom, "uom": d.get("stock_uom"),
            "ordered": flt(ordered, 3), "steps": {k: flt(v, 3) for k, v in steps.items()},
            "where": " · ".join(parts) or "—", "note": note,
            "done": flt(invoiced, 3) >= flt(ordered, 3) - 0.001,
        })

    ordered_total = flt(totals["ordered"]) or 1.0
    return {
        "sales_order": so.name, "customer": so.customer, "customer_name": so.customer_name,
        "transaction_date": str(so.transaction_date), "delivery_date": str(so.delivery_date) if so.delivery_date else None,
        "status": so.status, "steps": [{"key": k, "label": l, "tone": t} for k, l, t in _SO_STATUS_STEPS],
        "lines": lines,
        "totals": {k: flt(v, 3) for k, v in totals.items()},
        "pct_delivered": flt(100.0 * totals["delivered"] / ordered_total, 1),
        "pct_dispatched": flt(100.0 * (totals["delivered"] + totals["dispatched"]) / ordered_total, 1),
        "lines_done": sum(1 for l in lines if l["done"]), "lines_total": len(lines),
    }


@frappe.whitelist()
def get_bom_split(sales_orders):
    """
    Before a Sales Order's final approval: which of its rows carry a BOM (bom_no —
    they go to a Subcontract PO) and which are normal items. The approver confirms
    this split explicitly (workflow.js dacs_confirm_bom_split), because after final
    approval a normal row can't be turned into a BOM row or the other way round.
    """
    names = frappe.parse_json(sales_orders) if isinstance(sales_orders, str) else sales_orders
    out = {}
    for so in names or []:
        if not frappe.has_permission("Sales Order", "read", so):
            continue
        doc = frappe.get_doc("Sales Order", so)
        rows = [{"idx": d.idx, "item_code": d.item_code, "item_name": d.item_name, "qty": flt(d.qty), "uom": d.uom,
                 "bom_no": d.get("bom_no") or ""} for d in doc.items]
        out[so] = {"customer": doc.customer_name or doc.customer, "rows": rows}
    return out


# --------------------------------------------------------------------------
# Export to Excel
# --------------------------------------------------------------------------

# A single xlsx can't be unbounded; the dashboard tables never approach this,
# but a forged request could. Cap rows/cols/cell length so one call can't be
# turned into a memory-exhaustion lever.
_EXPORT_MAX_ROWS = 100000
_EXPORT_MAX_COLS = 60
_EXPORT_MAX_CELL = 2000


@frappe.whitelist(methods=["POST"])
def export_table_to_excel(data, title=None, sheet_name=None):
    """
    Turn a dashboard table (already rendered and already permission-scoped on the
    server when it was fetched) into an .xlsx for download.

    `data` is a 2-D array the client scraped from the painted table — the first
    row is the header, the rest are data rows, all plain text. We only format it;
    we do not re-query, so a user can never pull more than what the dashboard
    already showed them. The one real gate is can_export() (Admin Settings ›
    of_export_roles, empty = admins only) — re-checked here so a forged client
    can't reach the button it was never shown.

    Returns {"b64": <base64 xlsx>, "filename": "..."}.
    """
    if not can_export():
        frappe.throw(_("You are not permitted to export dashboard tables."), frappe.PermissionError)

    rows = frappe.parse_json(data) if isinstance(data, str) else data
    if not isinstance(rows, (list, tuple)) or not rows:
        frappe.throw(_("Nothing to export."))

    clean = []
    for r in list(rows)[:_EXPORT_MAX_ROWS]:
        if not isinstance(r, (list, tuple)):
            r = [r]
        clean.append([cstr(c)[:_EXPORT_MAX_CELL] for c in list(r)[:_EXPORT_MAX_COLS]])

    from frappe.utils import xlsxutils
    import base64

    sheet = (cstr(sheet_name or title or "Export").strip() or "Export")[:31]
    # Excel forbids these in a sheet name; strip rather than error.
    for ch in "[]:*?/\\":
        sheet = sheet.replace(ch, " ")
    # letter head on top, the scraped header row bold, columns fitted (docs/export-letter-head.md);
    # xlsxutils.make_xlsx looked up inside the block, where the letter head hook is installed
    from erp_dacsinc_custom.export_letter_head import xlsx_letter_head
    with xlsx_letter_head(cstr(title or sheet_name or _("Order Flow"))):
        xlsx = xlsxutils.make_xlsx(clean, sheet.strip() or "Export")
    b64 = base64.b64encode(xlsx.getvalue()).decode()

    base = re.sub(r"[^A-Za-z0-9._-]+", "_", cstr(title or "order-flow-export")).strip("_") or "order-flow-export"
    return {"b64": b64, "filename": f"{base[:80]}.xlsx"}
