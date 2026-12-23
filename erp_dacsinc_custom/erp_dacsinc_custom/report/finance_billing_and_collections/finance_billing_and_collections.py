"""Finance Billing and Collections — billing register with KPI tiles and daily log.

Sales side  : Sales Invoices (Normal / POS) and Credit Notes.
Purchase side: Purchase Invoices and Debit Notes.
Side, Doc Type, and Invoice Type filters adapt the entire report context.
Doc Type blank ("Doc Type: All") = invoices and credit / debit notes together.
Tiles are display-only summaries; all filtering is via the filter bar.
"""

import json
import frappe
from frappe import _
from frappe.utils import date_diff, flt, getdate, today

RETURNS = ("Credit Note", "Debit Note")


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def execute(filters=None):
    filters  = frappe._dict(filters or {})
    side = filters.get("side") or "Sales"
    # blank Doc Type = All (invoices + credit / debit notes), not a silent "Invoice"
    if side == "Purchase":
        doc_type = filters.get("doc_type_pi") or "All"
    else:
        doc_type = filters.get("doc_type") or "All"
    filters["side"]     = side
    filters["doc_type"] = doc_type

    # Unpack DateRange → from_date / to_date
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

    # Item filter: only the invoices with a line of a picked item, and that item's own qty / amount on each
    filters["item_lines"] = _item_lines(side, _parse_list_filter(filters.get("items")))

    if side == "Purchase":
        all_rows = get_purchase_data(filters)
        cols     = get_purchase_columns(filters)
    else:
        all_rows = get_sales_data(filters)
        cols     = get_sales_columns(filters)
    if filters.item_lines is not None:
        key = "purchase_invoice" if side == "Purchase" else "sales_invoice"
        for r in all_rows:
            r.update(filters.item_lines[r[key]])
        at = next(i for i, c in enumerate(cols) if c["fieldname"] == "taxable_value")
        cols[at:at] = [
            {"fieldname": "item_qty",    "label": _("Item Qty"),    "fieldtype": "Float",    "width": 90},
            {"fieldname": "item_amount", "label": _("Item Amount"), "fieldtype": "Currency", "width": 115},
        ]

    message = get_summary_cards(all_rows, side, doc_type) + get_daily_billing_html(all_rows, side)
    return cols, all_rows, message


# ---------------------------------------------------------------------------
# Columns
# ---------------------------------------------------------------------------

def get_sales_columns(filters):
    doc_type = filters.get("doc_type") or "All"
    is_cn, is_all = doc_type in RETURNS, doc_type == "All"
    cols = [
        {"fieldname": "sales_invoice",
         "label": _("CN No" if is_cn else "Invoice / CN No" if is_all else "Invoice No"),
         "fieldtype": "Link", "options": "Sales Invoice", "width": 150},
        {"fieldname": "posting_date",      "label": _("Date"),              "fieldtype": "Date",     "width": 90},
        {"fieldname": "invoice_type",      "label": _("Type"),              "fieldtype": "Data",     "width": 80},
        {"fieldname": "customer_name",     "label": _("Customer"),          "fieldtype": "Data",     "width": 185},
        # "N items" — click opens the invoice's lines, get_bill_items
        {"fieldname": "items",             "label": _("Items"),             "fieldtype": "Data",     "width": 105},
        {"fieldname": "taxable_value",     "label": _("Taxable Value"),     "fieldtype": "Currency", "width": 115},
        {"fieldname": "gst_amount",        "label": _("GST"),               "fieldtype": "Currency", "width": 100},
        {"fieldname": "rounded_total",
         "label": _("Amount Reversed" if is_cn else "Amount" if is_all else "Invoice Amount"),
         "fieldtype": "Currency", "width": 118},
        {"fieldname": "outstanding_amount","label": _("Outstanding"),       "fieldtype": "Currency", "width": 108},
        {"fieldname": "payment_status",    "label": _("Payment Status"),    "fieldtype": "Data",     "width": 108},
        {"fieldname": "due_date",          "label": _("Due Date"),          "fieldtype": "Date",     "width": 90},
        {"fieldname": "overdue_days",      "label": _("Overdue (Days)"),    "fieldtype": "Int",      "width": 95,
         "disable_total": 1},
        {"fieldname": "place_of_supply",   "label": _("Place of Supply"),   "fieldtype": "Data",     "width": 140},
        {"fieldname": "customer_group",    "label": _("Customer Group"),    "fieldtype": "Data",     "width": 100},
        {"fieldname": "customer_gstin",    "label": _("Customer GSTIN"),    "fieldtype": "Data",     "width": 148},
        {"fieldname": "gst_category",      "label": _("GST Category"),      "fieldtype": "Data",     "width": 130},
        {"fieldname": "merchandiser",      "label": _("Merchandiser"),      "fieldtype": "Data",     "width": 118},
        {"fieldname": "sales_persons",     "label": _("Sales Person(s)"),   "fieldtype": "Data",     "width": 125},
        {"fieldname": "order_category",    "label": _("Order Category"),    "fieldtype": "Data",     "width": 110},
        {"fieldname": "po_no",             "label": _("Customer PO No"),    "fieldtype": "Data",     "width": 115},
        {"fieldname": "po_date",           "label": _("PO Date"),           "fieldtype": "Date",     "width": 90},
        {"fieldname": "billing_address",   "label": _("Billing Address"),   "fieldtype": "Data",     "width": 112},
        {"fieldname": "shipping_address",  "label": _("Ship-to Address"),   "fieldtype": "Data",     "width": 112},
    ]
    if not is_cn:
        cols.append({"fieldname": "linked_credit_notes", "label": _("Credit Notes"),
                     "fieldtype": "Data", "width": 115})
    if doc_type != "Invoice":
        cols.append({"fieldname": "return_against", "label": _("Original Invoice"),
                     "fieldtype": "Link", "options": "Sales Invoice", "width": 150})
    cols += [
        {"fieldname": "so_no",             "label": _("SO No"),             "fieldtype": "Data",     "width": 115},
        {"fieldname": "delivery_note",     "label": _("DC No"),             "fieldtype": "Data",     "width": 115},
        {"fieldname": "einvoice_status",   "label": _("e-Invoice"),         "fieldtype": "Data",     "width": 100},
        {"fieldname": "ewaybill",          "label": _("e-Way Bill"),        "fieldtype": "Data",     "width": 120},
        {"fieldname": "mode_of_payment",   "label": _("Mode of Payment"),   "fieldtype": "Data",     "width": 112},
        {"fieldname": "pos_profile",       "label": _("POS Profile"),       "fieldtype": "Link",
         "options": "POS Profile", "width": 100},
        {"fieldname": "remarks",           "label": _("Remarks"),           "fieldtype": "Data",     "width": 145},
        # Hidden pass-throughs for JS formatters
        {"fieldname": "customer",           "label": _("_cust_id"),         "fieldtype": "Data",     "width": 0, "hidden": 1},
        {"fieldname": "mode_of_payment_raw","label": _("_mop_raw"),         "fieldtype": "Data",     "width": 0, "hidden": 1},
        {"fieldname": "payment_entry",      "label": _("_pe_names"),        "fieldtype": "Data",     "width": 0, "hidden": 1},
        {"fieldname": "linked_cn_raw",      "label": _("_cn_raw"),          "fieldtype": "Data",     "width": 0, "hidden": 1},
        {"fieldname": "billing_addr_full",  "label": _("_bill_addr"),       "fieldtype": "Data",     "width": 0, "hidden": 1},
        {"fieldname": "shipping_addr_full", "label": _("_ship_addr"),       "fieldtype": "Data",     "width": 0, "hidden": 1},
    ]
    return cols


def get_purchase_columns(filters):
    doc_type = filters.get("doc_type") or "All"
    is_dn, is_all = doc_type in RETURNS, doc_type == "All"
    cols = [
        {"fieldname": "purchase_invoice",
         "label": _("DN No" if is_dn else "Bill / DN No" if is_all else "Bill No"),
         "fieldtype": "Link", "options": "Purchase Invoice", "width": 150},
        {"fieldname": "posting_date",      "label": _("Date"),              "fieldtype": "Date",     "width": 90},
        {"fieldname": "supplier_name",     "label": _("Supplier"),          "fieldtype": "Data",     "width": 185},
        # "N items" — click opens the bill's lines (FG + service item on job work), get_bill_items
        {"fieldname": "items",             "label": _("Items"),             "fieldtype": "Data",     "width": 105},
        # Job work = bill for subcontract (SCO / its receipt); Purchase = other bill of a jobber
        {"fieldname": "jobber",            "label": _("Jobber"),            "fieldtype": "Data",     "width": 85},
        {"fieldname": "taxable_value",     "label": _("Taxable Value"),     "fieldtype": "Currency", "width": 115},
        # the bill's tax rows split by ledger (_purchase_tax_split)
        {"fieldname": "cgst",              "label": _("CGST"),              "fieldtype": "Currency", "width": 95},
        {"fieldname": "sgst",              "label": _("SGST"),              "fieldtype": "Currency", "width": 95},
        {"fieldname": "igst",              "label": _("IGST"),              "fieldtype": "Currency", "width": 95},
        {"fieldname": "gst_amount",        "label": _("GST Total"),         "fieldtype": "Currency", "width": 105},
        {"fieldname": "tds_amount",        "label": _("TDS"),               "fieldtype": "Currency", "width": 110},
        {"fieldname": "other_charges",     "label": _("Other Charges"),     "fieldtype": "Currency", "width": 105},
        {"fieldname": "rounded_total",
         "label": _("Amount Reversed" if is_dn else "Amount" if is_all else "Bill Amount"),
         "fieldtype": "Currency", "width": 118},
        {"fieldname": "outstanding_amount","label": _("Outstanding"),       "fieldtype": "Currency", "width": 108},
        {"fieldname": "payment_status",    "label": _("Payment Status"),    "fieldtype": "Data",     "width": 108},
        {"fieldname": "due_date",          "label": _("Due Date"),          "fieldtype": "Date",     "width": 90},
        {"fieldname": "overdue_days",      "label": _("Overdue (Days)"),    "fieldtype": "Int",      "width": 95,
         "disable_total": 1},
        {"fieldname": "place_of_supply",   "label": _("Place of Supply"),   "fieldtype": "Data",     "width": 140},
        {"fieldname": "supplier_group",    "label": _("Supplier Group"),    "fieldtype": "Data",     "width": 100},
        {"fieldname": "supplier_gstin",    "label": _("Supplier GSTIN"),    "fieldtype": "Data",     "width": 148},
        {"fieldname": "gst_category",      "label": _("GST Category"),      "fieldtype": "Data",     "width": 130},
        {"fieldname": "bill_no",           "label": _("Supplier Invoice No"),"fieldtype": "Data",    "width": 128},
        {"fieldname": "bill_date",         "label": _("Supplier Inv Date"), "fieldtype": "Date",     "width": 100},
        {"fieldname": "billing_address",   "label": _("Billing Address"),   "fieldtype": "Data",     "width": 112},
        {"fieldname": "shipping_address",  "label": _("Ship-to Address"),   "fieldtype": "Data",     "width": 112},
    ]
    if not is_dn:
        cols.append({"fieldname": "linked_debit_notes", "label": _("Debit Notes"),
                     "fieldtype": "Data", "width": 115})
    if doc_type != "Invoice":
        cols.append({"fieldname": "return_against", "label": _("Original Invoice"),
                     "fieldtype": "Link", "options": "Purchase Invoice", "width": 150})
    cols += [
        {"fieldname": "ewaybill",          "label": _("e-Way Bill"),        "fieldtype": "Data",    "width": 120},
        {"fieldname": "mode_of_payment",   "label": _("Mode of Payment"),   "fieldtype": "Data",    "width": 112},
        {"fieldname": "purchase_order",    "label": _("PO No"),              "fieldtype": "Data",    "width": 115},
        {"fieldname": "remarks",           "label": _("Remarks"),            "fieldtype": "Data",    "width": 145},
        # Hidden pass-throughs
        {"fieldname": "supplier",           "label": _("_supp_id"),          "fieldtype": "Data",    "width": 0, "hidden": 1},
        {"fieldname": "tds_added",          "label": _("_tds_added"),        "fieldtype": "Data",    "width": 0, "hidden": 1},
        {"fieldname": "mode_of_payment_raw","label": _("_mop_raw"),          "fieldtype": "Data",    "width": 0, "hidden": 1},
        {"fieldname": "payment_entry",      "label": _("_pe_names"),         "fieldtype": "Data",    "width": 0, "hidden": 1},
        {"fieldname": "linked_dn_raw",      "label": _("_dn_raw"),           "fieldtype": "Data",    "width": 0, "hidden": 1},
        {"fieldname": "billing_addr_full",  "label": _("_bill_addr"),        "fieldtype": "Data",    "width": 0, "hidden": 1},
        {"fieldname": "shipping_addr_full", "label": _("_ship_addr"),        "fieldtype": "Data",    "width": 0, "hidden": 1},
    ]
    return cols


# ---------------------------------------------------------------------------
# Sales data query
# ---------------------------------------------------------------------------

def get_sales_data(filters):
    _has_cust_gstin  = frappe.db.has_column("Sales Invoice", "billing_address_gstin")
    _has_merch_field = frappe.db.has_column("Customer",      "custom_merchandiser_user")

    conditions = ["si.docstatus = 1"]
    params     = {}

    if filters.item_lines is not None:
        if not filters.item_lines:
            return []
        conditions.append("si.name IN %(item_bills)s")
        params["item_bills"] = tuple(filters.item_lines)

    if filters.get("from_date"):
        conditions.append("si.posting_date >= %(from_date)s")
        params["from_date"] = filters.from_date
    if filters.get("to_date"):
        conditions.append("si.posting_date <= %(to_date)s")
        params["to_date"] = filters.to_date
    if filters.get("customer"):
        conditions.append("si.customer = %(customer)s")
        params["customer"] = filters.customer
    if filters.get("customer_group"):
        conditions.append("si.customer_group = %(customer_group)s")
        params["customer_group"] = filters.customer_group
    if filters.get("po_no"):
        conditions.append("si.po_no LIKE %(po_no)s")
        params["po_no"] = "%" + filters.po_no + "%"
    if _has_cust_gstin and filters.get("customer_gstin"):
        conditions.append("si.billing_address_gstin LIKE %(customer_gstin)s")
        params["customer_gstin"] = "%" + filters.customer_gstin + "%"
    if _has_cust_gstin and filters.get("no_gstin"):
        conditions.append("(si.billing_address_gstin IS NULL OR si.billing_address_gstin = '')")
    if filters.get("sales_person"):
        conditions.append(
            "EXISTS (SELECT 1 FROM `tabSales Team` st"
            " WHERE st.parent = si.name AND st.sales_person = %(sales_person)s)"
        )
        params["sales_person"] = filters.sales_person
    if _has_merch_field and filters.get("merchandiser"):
        conditions.append("cust.custom_merchandiser_user = %(merchandiser)s")
        params["merchandiser"] = filters.merchandiser

    doc_type = filters.get("doc_type") or "All"
    if doc_type in RETURNS:
        conditions.append("si.is_return = 1")
    elif doc_type == "Invoice":
        conditions.append("si.is_return = 0")
    # All: invoices and credit notes together

    cust_join = (
        "LEFT JOIN `tabCustomer` cust ON cust.name = si.customer"
        if _has_merch_field else ""
    )
    merch_col  = (
        "cust.custom_merchandiser_user AS merchandiser_user,"
        if _has_merch_field else "NULL AS merchandiser_user,"
    )
    gstin_col  = "si.billing_address_gstin AS customer_gstin," if _has_cust_gstin else "NULL AS customer_gstin,"
    # India Compliance / custom fields: NULL where a site doesn't have them
    gst_cols = _cols("Sales Invoice", "si", ("place_of_supply", "gst_category", "einvoice_status", "irn", "ewaybill"))
    order_cat = (
        "GROUP_CONCAT(DISTINCT so.custom_order_category ORDER BY so.custom_order_category SEPARATOR ', ')"
        if frappe.db.has_column("Sales Order", "custom_order_category") else "NULL"
    )
    where = " AND ".join(conditions)

    # Payments are read on their own below: joined here they repeated once per item line.
    rows = frappe.db.sql(f"""
        SELECT
            si.name             AS sales_invoice,
            si.posting_date,
            si.due_date,
            si.customer,
            si.customer_name,
            si.customer_group,
            {gstin_col}
            {gst_cols}
            si.po_no,
            si.po_date,
            si.customer_address,
            si.shipping_address_name,
            si.remarks,
            {merch_col}
            si.net_total                AS taxable_value,
            si.total_taxes_and_charges  AS gst_amount,
            IFNULL(NULLIF(si.rounded_total, 0), si.grand_total) AS rounded_total,
            si.outstanding_amount,
            si.is_pos,
            si.pos_profile,
            si.is_return,
            si.return_against,
            COUNT(sii.name)     AS item_count,
            GROUP_CONCAT(DISTINCT sii.sales_order
                ORDER BY sii.sales_order SEPARATOR ', ')   AS so_raw,
            GROUP_CONCAT(DISTINCT sii.delivery_note
                ORDER BY sii.delivery_note SEPARATOR ', ') AS delivery_note_raw,
            {order_cat} AS order_category_raw
        FROM `tabSales Invoice` si
        {cust_join}
        LEFT JOIN `tabSales Invoice Item` sii ON sii.parent = si.name
        LEFT JOIN `tabSales Order`        so  ON so.name = sii.sales_order
        WHERE {where}
        GROUP BY si.name
        ORDER BY si.posting_date DESC, si.name DESC
    """, params, as_dict=True)

    if not rows:
        return rows

    si_names = [r.sales_invoice for r in rows]

    # POS payments (Sales Invoice Payment), one amount per mode; modes with nothing paid left out
    pos_mop_map = {}
    for p in frappe.db.sql("""
        SELECT parent, mode_of_payment, SUM(amount) AS amount
        FROM `tabSales Invoice Payment`
        WHERE parent IN %(names)s AND parenttype = 'Sales Invoice'
        GROUP BY parent, mode_of_payment
        HAVING SUM(amount) != 0
        ORDER BY parent, mode_of_payment
    """, {"names": tuple(si_names)}, as_dict=True):
        pos_mop_map.setdefault(p.parent, []).append(f"{p.mode_of_payment}::{flt(p.amount)}")

    # Payment Entry MOP
    pe_mop_map  = {}
    pe_name_map = {}
    for p in frappe.db.sql("""
        SELECT
            per.reference_name AS si,
            GROUP_CONCAT(DISTINCT pe.name ORDER BY pe.name SEPARATOR ', ') AS pe_names,
            GROUP_CONCAT(CONCAT(pe.mode_of_payment, '::', IFNULL(per.allocated_amount, 0))
                ORDER BY pe.mode_of_payment SEPARATOR '~~') AS pe_mop
        FROM `tabPayment Entry` pe
        JOIN `tabPayment Entry Reference` per ON per.parent = pe.name
        WHERE per.reference_doctype = 'Sales Invoice'
          AND pe.docstatus = 1
          AND per.reference_name IN %(names)s
        GROUP BY per.reference_name
    """, {"names": tuple(si_names)}, as_dict=True):
        pe_mop_map[p.si]  = p.pe_mop   or ""
        pe_name_map[p.si] = p.pe_names or ""

    # Sales Team persons (batch)
    sp_map = {}
    for sp in frappe.db.sql("""
        SELECT parent,
               GROUP_CONCAT(DISTINCT sales_person ORDER BY sales_person SEPARATOR ', ') AS persons
        FROM `tabSales Team`
        WHERE parent IN %(names)s AND parenttype = 'Sales Invoice'
        GROUP BY parent
    """, {"names": tuple(si_names)}, as_dict=True):
        sp_map[sp.parent] = sp.persons or ""

    # Linked Credit Notes
    cn_map = {}
    if doc_type not in RETURNS:
        ph = ", ".join(["%s"] * len(si_names))
        for cn in frappe.db.sql(
            f"SELECT name, return_against FROM `tabSales Invoice`"
            f" WHERE return_against IN ({ph}) AND is_return = 1 AND docstatus = 1 ORDER BY name",
            si_names, as_dict=True,
        ):
            cn_map.setdefault(cn.return_against, []).append(cn.name)

    # Addresses
    all_addr_names = list({
        a for r in rows
        for a in [r.get("customer_address"), r.get("shipping_address_name")]
        if a
    })
    addr_map = _fetch_addresses(all_addr_names)

    # Merchandiser display names (User.full_name)
    merch_ids = list({r.merchandiser_user for r in rows if r.get("merchandiser_user")})
    user_name_map = {}
    if merch_ids:
        ph2 = ", ".join(["%s"] * len(merch_ids))
        for u in frappe.db.sql(
            f"SELECT name, full_name FROM `tabUser` WHERE name IN ({ph2})",
            merch_ids, as_dict=True,
        ):
            user_name_map[u.name] = u.full_name or u.name

    for r in rows:
        r.items          = _items_label(r.item_count)
        r.delivery_note  = r.delivery_note_raw or "—"
        r.so_no          = r.so_raw or "—"
        r.po_no          = r.po_no or "—"
        r.po_date        = r.po_date or None
        r.remarks        = r.remarks or ""
        r.merchandiser   = user_name_map.get(r.merchandiser_user or "", r.merchandiser_user or "")
        r.sales_persons  = sp_map.get(r.sales_invoice, "")
        r.customer_gstin = r.customer_gstin or ""
        r.order_category = r.order_category_raw or ""
        r.overdue_days   = _overdue_days(r)
        # e-Invoice: India Compliance's status; an IRN without one reads Generated
        r.einvoice_status = r.einvoice_status or ("Generated" if r.get("irn") else "")
        r.ewaybill       = r.ewaybill or ""

        raw_mop = "~~".join(pos_mop_map.get(r.sales_invoice, [])) or pe_mop_map.get(r.sales_invoice, "")
        mop_dict = {}
        for part in (raw_mop.split("~~") if raw_mop else []):
            if "::" in part:
                mode, _, amt_str = part.partition("::")
                mode = mode.strip()
                if mode:
                    mop_dict[mode] = mop_dict.get(mode, 0.0) + flt(amt_str)
        mop_names = list(mop_dict.keys())
        r.mode_of_payment_raw = "~~".join(f"{m}::{mop_dict[m]}" for m in mop_names)
        r.payment_entry       = pe_name_map.get(r.sales_invoice, "")
        r.mode_of_payment     = (
            "—" if not mop_names else
            (mop_names[0] if len(mop_names) == 1 else f"{len(mop_names)} modes")
        )

        if r.is_return:
            r.invoice_type = "CN · POS" if r.is_pos else "CN · Regular"
        elif r.is_pos:
            r.invoice_type = "POS"
        else:
            r.invoice_type = "Normal"

        r.payment_status = _payment_status(
            flt(r.outstanding_amount), flt(r.rounded_total), r.is_return
        )

        cns = cn_map.get(r.sales_invoice, [])
        r.linked_cn_raw       = "|||".join(cns)
        r.linked_credit_notes = (
            "—" if not cns else
            (cns[0] if len(cns) == 1 else f"{len(cns)} CNs ↗")
        )

        bill_name = r.get("customer_address") or ""
        ship_name = r.get("shipping_address_name") or ""
        r.billing_address    = addr_map[bill_name]["title"] if bill_name in addr_map else ""
        r.shipping_address   = addr_map[ship_name]["title"] if ship_name in addr_map else ""
        r.billing_addr_full  = addr_map[bill_name]["full"]  if bill_name in addr_map else ""
        r.shipping_addr_full = addr_map[ship_name]["full"]  if ship_name in addr_map else ""

    # Post-query filters (derived fields)
    rows = _apply_list_filter(rows, "payment_status", filters.get("payment_status"))
    if doc_type not in RETURNS:
        rows = _apply_invoice_type_filter(rows, filters.get("invoice_type"))

    return rows


# ---------------------------------------------------------------------------
# Purchase data query
# ---------------------------------------------------------------------------

def get_purchase_data(filters):
    _has_supp_gstin = frappe.db.has_column("Purchase Invoice", "supplier_gstin")

    conditions = ["pi.docstatus = 1"]
    params     = {}

    if filters.item_lines is not None:
        if not filters.item_lines:
            return []
        conditions.append("pi.name IN %(item_bills)s")
        params["item_bills"] = tuple(filters.item_lines)

    if filters.get("from_date"):
        conditions.append("pi.posting_date >= %(from_date)s")
        params["from_date"] = filters.from_date
    if filters.get("to_date"):
        conditions.append("pi.posting_date <= %(to_date)s")
        params["to_date"] = filters.to_date
    if filters.get("supplier"):
        conditions.append("pi.supplier = %(supplier)s")
        params["supplier"] = filters.supplier
    if filters.get("supplier_group"):
        conditions.append("pi.supplier_group = %(supplier_group)s")
        params["supplier_group"] = filters.supplier_group
    if filters.get("bill_no"):
        conditions.append("pi.bill_no LIKE %(bill_no)s")
        params["bill_no"] = "%" + filters.bill_no + "%"
    if _has_supp_gstin and filters.get("supplier_gstin"):
        conditions.append("pi.supplier_gstin LIKE %(supplier_gstin)s")
        params["supplier_gstin"] = "%" + filters.supplier_gstin + "%"
    if _has_supp_gstin and filters.get("no_gstin"):
        conditions.append("(pi.supplier_gstin IS NULL OR pi.supplier_gstin = '')")
    _has_jobber = frappe.db.has_column("Supplier", "custom_is_jobber")
    if _has_jobber and filters.get("jobber_only"):
        conditions.append("pi.supplier IN (SELECT name FROM `tabSupplier` WHERE custom_is_jobber = 1)")

    doc_type = filters.get("doc_type") or "All"
    if doc_type in RETURNS:
        conditions.append("pi.is_return = 1")
    elif doc_type == "Invoice":
        conditions.append("pi.is_return = 0")
    # All: bills and debit notes together

    where = " AND ".join(conditions)
    gst_cols = _cols("Purchase Invoice", "pi", ("place_of_supply", "gst_category", "ewaybill"))

    rows = frappe.db.sql(f"""
        SELECT
            pi.name             AS purchase_invoice,
            pi.posting_date,
            pi.due_date,
            pi.supplier,
            pi.supplier_name,
            pi.supplier_group,
            {"pi.supplier_gstin," if _has_supp_gstin else "NULL AS supplier_gstin,"}
            {gst_cols}
            pi.bill_no,
            pi.bill_date,
            pi.supplier_address,
            pi.shipping_address,
            pi.remarks,
            pi.net_total                AS taxable_value,
            pi.total_taxes_and_charges  AS gst_amount,
            IFNULL(NULLIF(pi.rounded_total, 0), pi.grand_total) AS rounded_total,
            pi.outstanding_amount,
            pi.is_return,
            pi.return_against,
            COUNT(pii.name)             AS item_count,
            {"(SELECT s.custom_is_jobber FROM `tabSupplier` s WHERE s.name = pi.supplier)"
             if _has_jobber else "0"} AS is_jobber,
            GROUP_CONCAT(DISTINCT pii.purchase_order
                ORDER BY pii.purchase_order SEPARATOR ', ') AS purchase_order_raw
        FROM `tabPurchase Invoice` pi
        LEFT JOIN `tabPurchase Invoice Item` pii ON pii.parent = pi.name
        WHERE {where}
        GROUP BY pi.name
        ORDER BY pi.posting_date DESC, pi.name DESC
    """, params, as_dict=True)

    if not rows:
        return rows

    # Job work: the bill (or, for a debit note, the bill it returns) is subcontract work
    subs = _subcontract_bills(
        [r.purchase_invoice for r in rows] + [r.return_against for r in rows if r.return_against]
    )
    for r in rows:
        r.is_subcontract = int(r.purchase_invoice in subs or (r.return_against or "") in subs)
        r.jobber = "Job work" if r.is_subcontract else ("Purchase" if r.is_jobber else "")
        r.items = _items_label(r.item_count)
    subcontract = filters.get("subcontract")
    if subcontract == "Subcontracted":
        rows = [r for r in rows if r.is_subcontract]
    elif subcontract == "Not Subcontracted":
        rows = [r for r in rows if not r.is_subcontract]
    # blank ("Subcontract: All") = every bill
    if not rows:
        return rows

    pi_names = [r.purchase_invoice for r in rows]

    pe_mop_map  = {}
    pe_name_map = {}
    for p in frappe.db.sql("""
        SELECT
            per.reference_name AS pi,
            GROUP_CONCAT(DISTINCT pe.name ORDER BY pe.name SEPARATOR ', ') AS pe_names,
            GROUP_CONCAT(CONCAT(pe.mode_of_payment, '::', IFNULL(per.allocated_amount, 0))
                ORDER BY pe.mode_of_payment SEPARATOR '~~') AS pe_mop
        FROM `tabPayment Entry` pe
        JOIN `tabPayment Entry Reference` per ON per.parent = pe.name
        WHERE per.reference_doctype = 'Purchase Invoice'
          AND pe.docstatus = 1
          AND per.reference_name IN %(names)s
        GROUP BY per.reference_name
    """, {"names": tuple(pi_names)}, as_dict=True):
        pe_mop_map[p.pi]  = p.pe_mop   or ""
        pe_name_map[p.pi] = p.pe_names or ""

    dn_map = {}
    if doc_type not in RETURNS:
        ph = ", ".join(["%s"] * len(pi_names))
        for dn in frappe.db.sql(
            f"SELECT name, return_against FROM `tabPurchase Invoice`"
            f" WHERE return_against IN ({ph}) AND is_return = 1 AND docstatus = 1 ORDER BY name",
            pi_names, as_dict=True,
        ):
            dn_map.setdefault(dn.return_against, []).append(dn.name)

    all_addr_names = list({
        a for r in rows
        for a in [r.get("supplier_address"), r.get("shipping_address")]
        if a
    })
    addr_map = _fetch_addresses(all_addr_names)
    tax_split = _purchase_tax_split(pi_names)

    for r in rows:
        r.update(tax_split.get(r.purchase_invoice) or _empty_tax_split())
        r.purchase_order = r.purchase_order_raw or "—"
        r.bill_no        = r.bill_no   or "—"
        r.bill_date      = r.bill_date or None
        r.remarks        = r.remarks   or ""
        r.supplier_gstin = r.supplier_gstin or ""
        r.overdue_days   = _overdue_days(r)
        r.ewaybill       = r.ewaybill or ""

        raw_mop = pe_mop_map.get(r.purchase_invoice, "")
        mop_dict = {}
        for part in (raw_mop.split("~~") if raw_mop else []):
            if "::" in part:
                mode, _, amt_str = part.partition("::")
                mode = mode.strip()
                if mode:
                    mop_dict[mode] = mop_dict.get(mode, 0.0) + flt(amt_str)
        mop_names = list(mop_dict.keys())
        r.mode_of_payment_raw = "~~".join(f"{m}::{mop_dict[m]}" for m in mop_names)
        r.payment_entry       = pe_name_map.get(r.purchase_invoice, "")
        r.mode_of_payment     = (
            "—" if not mop_names else
            (mop_names[0] if len(mop_names) == 1 else f"{len(mop_names)} modes")
        )

        r.payment_status = _payment_status(
            flt(r.outstanding_amount), flt(r.rounded_total), r.is_return
        )

        dns = dn_map.get(r.purchase_invoice, [])
        r.linked_dn_raw      = "|||".join(dns)
        r.linked_debit_notes = (
            "—" if not dns else
            (dns[0] if len(dns) == 1 else f"{len(dns)} DNs ↗")
        )

        bill_name = r.get("supplier_address") or ""
        ship_name = r.get("shipping_address") or ""
        r.billing_address    = addr_map[bill_name]["title"] if bill_name in addr_map else ""
        r.shipping_address   = addr_map[ship_name]["title"] if ship_name in addr_map else ""
        r.billing_addr_full  = addr_map[bill_name]["full"]  if bill_name in addr_map else ""
        r.shipping_addr_full = addr_map[ship_name]["full"]  if ship_name in addr_map else ""

    rows = _apply_list_filter(rows, "payment_status", filters.get("payment_status"))
    return rows


def _empty_tax_split():
    return {"cgst": 0.0, "sgst": 0.0, "igst": 0.0, "gst_amount": 0.0,
            "tds_amount": 0.0, "other_charges": 0.0, "tds_added": 0, "tds_deducted": 0.0}


def _purchase_tax_split(pi_names):
    """{bill: split} from each bill's tax rows: CGST / SGST / IGST (+cess in GST Total) by the
    GST Settings accounts, TDS by the TDS Register's ledger rule (liability named "…TDS…" or a
    Tax Withholding Category account), anything else as Other Charges. A "Deduct" row counts
    negative, except TDS, which is shown as the amount cut; a TDS row set to "Add" is flagged.
    Debit notes keep their negative amounts. Valuation-only rows never reach the bill total."""
    if not pi_names:
        return {}
    gst_type = {}
    for g in frappe.get_all("GST Account",
                            fields=["cgst_account", "sgst_account", "igst_account", "cess_account"]):
        for key in ("cgst", "sgst", "igst", "cess"):
            if g.get(f"{key}_account"):
                gst_type[g.get(f"{key}_account")] = key
    tds = set(frappe.get_all("Account", filters={"is_group": 0, "root_type": "Liability",
                                                 "account_name": ["like", "%TDS%"]}, pluck="name"))
    tds.update(frappe.get_all("Tax Withholding Account", pluck="account"))

    out = {}
    for t in frappe.db.sql("""
        SELECT parent, account_head, add_deduct_tax, category,
               base_tax_amount_after_discount_amount AS amount
        FROM `tabPurchase Taxes and Charges`
        WHERE parenttype = 'Purchase Invoice' AND parent IN %(names)s
    """, {"names": tuple(pi_names)}, as_dict=True):
        if t.category == "Valuation":
            continue
        s = out.setdefault(t.parent, _empty_tax_split())
        amt = flt(t.amount)
        deduct = t.add_deduct_tax == "Deduct"
        if t.account_head in tds:
            s["tds_amount"] += amt
            if deduct:
                s["tds_deducted"] += amt
            else:
                s["tds_added"] = 1
            continue
        signed = -amt if deduct else amt
        key = gst_type.get(t.account_head)
        if key:
            if key != "cess":
                s[key] += signed
            s["gst_amount"] += signed
        else:
            s["other_charges"] += signed
    return out


def _subcontract_bills(names):
    """Bills that are job work: ticked Is Subcontracted, or any line from a subcontracted Purchase
    Order (SCO) or from a subcontracted Purchase Receipt (GRN made from a Subcontracting Receipt —
    hand-added receipt lines carry no PO link, so the receipt is checked too)."""
    names = tuple({n for n in names if n})
    if not names:
        return set()
    return set(frappe.db.sql_list("""
        SELECT pi.name FROM `tabPurchase Invoice` pi
        WHERE pi.name IN %(names)s
          AND (pi.is_subcontracted = 1
               OR EXISTS (SELECT 1 FROM `tabPurchase Invoice Item` x
                          JOIN `tabPurchase Order` po ON po.name = x.purchase_order
                          WHERE x.parent = pi.name AND po.is_subcontracted = 1)
               OR EXISTS (SELECT 1 FROM `tabPurchase Invoice Item` x
                          JOIN `tabPurchase Receipt` pr ON pr.name = x.purchase_receipt
                          WHERE x.parent = pi.name AND pr.is_subcontracted = 1))
    """, {"names": names}))


@frappe.whitelist()
def get_bill_items(bill, side="Purchase"):
    """Lines of one invoice / note of the side for the report's Items popup.

    A job-work line carries its finished good: from the SCO line (po_detail), else through the
    receipt line to its SCO line, else the receipt's Subcontracting Receipt line. FG Qty is the
    billed share of it (line qty × FG qty ÷ service qty of that order / receipt line). A line
    with none of these links (added by hand) shows no FG.
    """
    doctype = "Sales Invoice" if side == "Sales" else "Purchase Invoice"
    if not frappe.has_permission(doctype, "read", doc=bill):
        frappe.throw(_("Not permitted to view {0}").format(bill), frappe.PermissionError)

    if side == "Sales":
        return {
            "bill": frappe.db.get_value(
                doctype, bill,
                ["name", "customer_name AS party_name", "posting_date", "is_return", "net_total", "grand_total"],
                as_dict=True,
            ),
            "lines": frappe.get_all(
                "Sales Invoice Item", filters={"parent": bill}, order_by="idx",
                fields=["idx", "item_code", "item_name", "qty", "uom", "rate", "amount", "sales_order", "delivery_note"],
            ),
            "has_fg": False,
        }

    head = frappe.db.get_value(
        "Purchase Invoice", bill,
        ["name", "supplier_name AS party_name", "posting_date", "is_return", "net_total", "grand_total"], as_dict=True,
    )
    lines = frappe.db.sql("""
        SELECT pii.idx, pii.item_code, pii.item_name, pii.qty, pii.uom, pii.rate, pii.amount,
               COALESCE(NULLIF(pii.purchase_order, ''), pri.purchase_order) AS purchase_order,
               pii.purchase_receipt,
               poi.fg_item  AS fg_a, poi.fg_item_qty  AS fgq_a, poi.qty  AS sq_a,
               poi2.fg_item AS fg_b, poi2.fg_item_qty AS fgq_b, poi2.qty AS sq_b,
               scri.item_code AS fg_c, scri.qty AS fgq_c, pri.qty AS sq_c
        FROM `tabPurchase Invoice Item` pii
        LEFT JOIN `tabPurchase Order Item` poi        ON poi.name  = pii.po_detail
        LEFT JOIN `tabPurchase Receipt Item` pri      ON pri.name  = pii.pr_detail
        LEFT JOIN `tabPurchase Order Item` poi2       ON poi2.name = pri.purchase_order_item
        LEFT JOIN `tabSubcontracting Receipt Item` scri ON scri.name = pri.subcontracting_receipt_item
        WHERE pii.parent = %s
        ORDER BY pii.idx
    """, bill, as_dict=True)

    out = []
    for l in lines:
        fg, fg_qty = None, None
        for f, fq, sq in ((l.fg_a, l.fgq_a, l.sq_a), (l.fg_b, l.fgq_b, l.sq_b), (l.fg_c, l.fgq_c, l.sq_c)):
            if f:
                fg = f
                fg_qty = flt(l.qty) * flt(fq) / flt(sq) if flt(sq) else None
                break
        out.append({
            "idx": l.idx, "item_code": l.item_code, "item_name": l.item_name,
            "qty": flt(l.qty), "uom": l.uom, "rate": flt(l.rate), "amount": flt(l.amount),
            "purchase_order": l.purchase_order or "", "purchase_receipt": l.purchase_receipt or "",
            "fg_item": fg or "", "fg_qty": fg_qty,
        })

    fg_codes = list({l["fg_item"] for l in out if l["fg_item"]})
    names = dict(frappe.get_all("Item", filters={"name": ["in", fg_codes]},
                                fields=["name", "item_name"], as_list=True)) if fg_codes else {}
    for l in out:
        l["fg_item_name"] = names.get(l["fg_item"], "")

    return {"bill": head, "lines": out, "has_fg": bool(fg_codes)}


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------

def _item_lines(side, items):
    """{invoice: {item_qty, item_amount}} of the picked items' lines (amount without tax, after discount);
    None when no item is picked. A job-work bill lists the service item, so its line also counts for the
    finished good it was billed for (found as in get_bill_items), with the FG quantity."""
    if not items:
        return None
    if side == "Purchase":
        lines = frappe.db.sql("""
            SELECT x.* FROM (
                SELECT pii.parent, pii.item_code, pii.qty, pii.base_net_amount AS amount,
                       COALESCE(NULLIF(poi.fg_item, ''), NULLIF(poi2.fg_item, ''), scri.item_code) AS fg_item,
                       pii.qty * CASE
                           WHEN NULLIF(poi.fg_item, '')  IS NOT NULL THEN poi.fg_item_qty  / NULLIF(poi.qty, 0)
                           WHEN NULLIF(poi2.fg_item, '') IS NOT NULL THEN poi2.fg_item_qty / NULLIF(poi2.qty, 0)
                           ELSE scri.qty / NULLIF(pri.qty, 0) END AS fg_qty
                FROM `tabPurchase Invoice Item` pii
                LEFT JOIN `tabPurchase Order Item` poi          ON poi.name  = pii.po_detail
                LEFT JOIN `tabPurchase Receipt Item` pri        ON pri.name  = pii.pr_detail
                LEFT JOIN `tabPurchase Order Item` poi2         ON poi2.name = pri.purchase_order_item
                LEFT JOIN `tabSubcontracting Receipt Item` scri ON scri.name = pri.subcontracting_receipt_item
                WHERE pii.docstatus = 1
            ) x WHERE x.item_code IN %(items)s OR x.fg_item IN %(items)s
        """, {"items": tuple(items)}, as_dict=True)
    else:
        lines = frappe.db.sql("""
            SELECT parent, item_code, qty, base_net_amount AS amount
            FROM `tabSales Invoice Item` WHERE docstatus = 1 AND item_code IN %(items)s
        """, {"items": tuple(items)}, as_dict=True)

    out = {}
    for l in lines:
        t = out.setdefault(l.parent, {"item_qty": 0.0, "item_amount": 0.0})
        t["item_qty"] = flt(t["item_qty"] + flt(l.qty if l.item_code in items else l.fg_qty), 3)
        t["item_amount"] = flt(t["item_amount"] + flt(l.amount), 2)
    return out


def _items_label(n):
    return _("1 item") if n == 1 else _("{0} items").format(n)


def _cols(doctype, alias, fields):
    """`alias.field,` for each field the doctype has, else `NULL AS field,`."""
    return "".join(
        f"{alias}.`{f}` AS {f}," if frappe.db.has_column(doctype, f) else f"NULL AS {f},"
        for f in fields
    )


def _overdue_days(r):
    """Days past the due date while something is still outstanding (invoices only), else None."""
    if r.is_return or flt(r.outstanding_amount) <= 0 or not r.get("due_date"):
        return None
    days = date_diff(getdate(today()), getdate(r.due_date))
    return days if days > 0 else None


def _payment_status(out, total, is_return):
    if is_return:
        return "Return"
    if out <= 0:
        return "Paid"
    if out < total:
        return "Partly Paid"
    return "Unpaid"


def _parse_list_filter(val):
    """Normalise a filter value that may be a list, a JSON string, or a plain string."""
    if not val:
        return []
    if isinstance(val, list):
        return [v for v in val if v]
    if isinstance(val, str) and val.startswith("["):
        try:
            return [v for v in json.loads(val) if v]
        except Exception:
            pass
    return [val] if val else []


def _apply_list_filter(rows, field, val):
    allowed = _parse_list_filter(val)
    if not allowed:
        return rows
    return [r for r in rows if getattr(r, field, None) in allowed]


def _apply_invoice_type_filter(rows, val):
    allowed = _parse_list_filter(val)
    if not allowed:
        return rows
    type_map = {
        "Normal":      lambda r: not r.is_pos and not r.is_return,
        "POS":         lambda r: bool(r.is_pos) and not r.is_return,
        "CN · Regular":lambda r: r.is_return and not r.is_pos,
        "CN · POS":    lambda r: r.is_return and bool(r.is_pos),
    }
    return [r for r in rows if any(type_map.get(t, lambda r: False)(r) for t in allowed)]


def _fetch_addresses(names):
    if not names:
        return {}
    ph = ", ".join(["%s"] * len(names))
    result = {}
    for a in frappe.db.sql(
        f"SELECT name, address_title, address_line1, address_line2, city, state, pincode, country"
        f" FROM `tabAddress` WHERE name IN ({ph})",
        names, as_dict=True,
    ):
        parts = [
            a.address_line1 or "",
            a.address_line2 or "",
            ", ".join(filter(None, [a.city, a.state])) + (f" - {a.pincode}" if a.pincode else ""),
            a.country or "",
        ]
        result[a.name] = {
            "title": a.address_title or a.name,
            "full":  "\n".join(p for p in parts if p.strip()),
        }
    return result


def _lakh_fmt(v):
    if abs(v) >= 100000:
        return "₹{:.1f}L".format(v / 100000)
    return "₹{:,.0f}".format(v)


# ---------------------------------------------------------------------------
# KPI tiles (display-only, no click behaviour)
# ---------------------------------------------------------------------------

def get_summary_cards(data, side, doc_type):
    is_purchase = side == "Purchase"
    is_ret_view = doc_type in ("Credit Note", "Debit Note")

    invoices    = [r for r in data if not r.is_return]
    returns     = [r for r in data if r.is_return]

    paid_rows   = [r for r in invoices if r.payment_status == "Paid"]
    partly_rows = [r for r in invoices if r.payment_status == "Partly Paid"]
    unpaid_rows = [r for r in invoices if r.payment_status == "Unpaid"]
    pos_rows    = [r for r in invoices if getattr(r, "is_pos", False)]
    reg_rows    = [r for r in invoices if not getattr(r, "is_pos", False)]

    total_billed      = sum(flt(r.rounded_total)      for r in invoices)
    total_outstanding = sum(flt(r.outstanding_amount) for r in invoices)
    paid_amount       = sum(flt(r.rounded_total)      for r in paid_rows)
    partly_due        = sum(flt(r.outstanding_amount) for r in partly_rows)
    unpaid_due        = sum(flt(r.outstanding_amount) for r in unpaid_rows)
    return_amount     = abs(sum(flt(r.rounded_total)  for r in returns))

    out_ok    = total_outstanding == 0
    out_color = "#15803d" if out_ok else "#b91c1c"
    out_bg    = "#f0fdf4" if out_ok else "#fef2f2"
    out_bdr   = "#bbf7d0" if out_ok else "#fecaca"
    pending   = len(partly_rows) + len(unpaid_rows)

    if is_ret_view:
        cards = [
            ("All Returns", len(returns), _lakh_fmt(return_amount) + " reversed",
             "#374151", "#f9fafb", "#e5e7eb"),
        ]
        if not is_purchase:
            pos_ret = [r for r in returns if getattr(r, "is_pos", False)]
            reg_ret = [r for r in returns if not getattr(r, "is_pos", False)]
            cards += [
                ("POS Returns",     len(pos_ret),
                 _lakh_fmt(abs(sum(flt(r.rounded_total) for r in pos_ret))),
                 "#4338ca", "#eef2ff", "#c7d2fe"),
                ("Regular Returns", len(reg_ret),
                 _lakh_fmt(abs(sum(flt(r.rounded_total) for r in reg_ret))),
                 "#6b7280", "#f3f4f6", "#d1d5db"),
            ]
    else:
        all_label = "All Bills" if is_purchase else "All Invoices"
        cards = [
            (all_label,     len(invoices),   _lakh_fmt(total_billed) + " billed",   "#1d4ed8", "#eff6ff", "#bfdbfe"),
            ("Paid",        len(paid_rows),  _lakh_fmt(paid_amount),                "#15803d", "#f0fdf4", "#bbf7d0"),
            ("Partly Paid", len(partly_rows),_lakh_fmt(partly_due) + " still due",  "#b45309", "#fffbeb", "#fde68a"),
            ("Unpaid",      len(unpaid_rows),_lakh_fmt(unpaid_due) + " due",        "#b91c1c", "#fef2f2", "#fecaca"),
            ("Outstanding", _lakh_fmt(total_outstanding), f"{pending} invoices",    out_color, out_bg,    out_bdr),
        ]
        if is_purchase:
            tds_rows   = [r for r in invoices if flt(r.get("tds_deducted"))]
            added_rows = [r for r in invoices if r.get("tds_added")]
            cards += [
                ("GST", _lakh_fmt(sum(flt(r.get("gst_amount")) for r in invoices)),
                 "CGST + SGST + IGST", "#0e7490", "#ecfeff", "#a5f3fc"),
                ("TDS Deducted", _lakh_fmt(sum(flt(r.get("tds_deducted")) for r in invoices)),
                 f"{len(tds_rows)} bills", "#7c3aed", "#f5f3ff", "#ddd6fe"),
            ]
            if added_rows:
                cards.append(
                    ("TDS Added ⚠", len(added_rows),
                     _lakh_fmt(sum(flt(r.get("tds_amount")) for r in added_rows)) + " — should be Deduct",
                     "#b91c1c", "#fef2f2", "#fecaca"))
        if not is_purchase:
            cards += [
                ("POS",     len(pos_rows), _lakh_fmt(sum(flt(r.rounded_total) for r in pos_rows)),
                 "#4338ca", "#eef2ff", "#c7d2fe"),
                ("Regular", len(reg_rows), _lakh_fmt(sum(flt(r.rounded_total) for r in reg_rows)),
                 "#0e7490", "#ecfeff", "#a5f3fc"),
            ]
        if returns:
            ret_label = "Debit Notes" if is_purchase else "Credit Notes"
            cards.append(
                (ret_label, len(returns), _lakh_fmt(return_amount) + " reversed",
                 "#6b7280", "#f3f4f6", "#d1d5db")
            )

    if any("item_amount" in r for r in data):
        cards.insert(0, ("Picked Items", _lakh_fmt(sum(flt(r.item_amount) for r in data)),
                         f"{sum(flt(r.item_qty) for r in data):,.10g} qty, without tax", "#7c2d12", "#fff7ed", "#fed7aa"))

    tile_style = (
        "flex:1 1 118px;max-width:190px;padding:14px 13px 12px;border-radius:10px;"
        "position:relative;overflow:hidden;"
        "box-shadow:0 2px 6px rgba(0,0,0,.07),0 5px 16px rgba(0,0,0,.08);"
    )
    html = ['<div style="display:flex;gap:10px;flex-wrap:wrap;margin:10px 0 14px;padding:2px;">']
    for label, main_val, sub_val, color, bg, bdr in cards:
        html.append(
            f'<div style="{tile_style}background:{bg};">'
            f'<div style="position:absolute;top:0;left:0;right:0;height:4px;'
            f'background:{color};border-radius:10px 10px 0 0;"></div>'
            f'<div style="font-size:22px;font-weight:800;color:{color};line-height:1.1;">{main_val}</div>'
            f'<div style="font-size:11px;font-weight:600;color:{color};opacity:.70;'
            f'margin:3px 0 6px;">{sub_val}</div>'
            f'<div style="font-size:10px;font-weight:700;color:#6b7280;letter-spacing:.4px;'
            f'text-transform:uppercase;">{label}</div>'
            f'</div>'
        )
    html.append("</div>")
    return "".join(html)


# ---------------------------------------------------------------------------
# Daily Billing (last 30 days, collapsible)
# ---------------------------------------------------------------------------

def get_daily_billing_html(data, side):
    from collections import defaultdict
    from datetime import datetime as _dt
    is_purchase = side == "Purchase"

    def _empty():
        return {"count": 0, "pos": 0, "regular": 0,
                "value": 0.0, "outstanding": 0.0,
                "n_paid": 0, "n_partly": 0, "n_unpaid": 0}

    daily = defaultdict(_empty)
    for r in data:
        if r.is_return:
            continue
        d = str(r.posting_date)
        daily[d]["count"] += 1
        if not is_purchase:
            if getattr(r, "is_pos", False):
                daily[d]["pos"] += 1
            else:
                daily[d]["regular"] += 1
        daily[d]["value"]       += flt(r.rounded_total)
        daily[d]["outstanding"] += flt(r.outstanding_amount)
        ps = getattr(r, "payment_status", "") or ""
        if ps == "Paid":
            daily[d]["n_paid"] += 1
        elif ps == "Partly Paid":
            daily[d]["n_partly"] += 1
        else:
            daily[d]["n_unpaid"] += 1

    if not daily:
        return ""

    sorted_days = sorted(daily.keys(), reverse=True)[:90]

    def _fmt_date(iso):
        try:
            return _dt.strptime(iso, "%Y-%m-%d").strftime("%d-%b-%Y")
        except Exception:
            return iso

    uid   = "dac-daily-" + ("pi" if is_purchase else "si")
    title = "Daily Purchase Billing" if is_purchase else "Daily Sales Billing"

    # ── Period pill buttons ────────────────────────────────────────────────
    periods = [
        ("30",        "30 Days"),
        ("week",      "This Week"),
        ("month",     "This Month"),
        ("lastmonth", "Last Month"),
        ("90",        "3 Months"),
        ("all",       "All"),
    ]
    S_ACT = ("padding:3px 11px;border:1px solid #3b82f6;background:#3b82f6;"
             "color:#fff;border-radius:20px;font-size:0.76em;cursor:pointer;"
             "font-weight:500;white-space:nowrap;")
    S_IN  = ("padding:3px 11px;border:1px solid #d1d5db;background:#fff;"
             "color:#6b7280;border-radius:20px;font-size:0.76em;cursor:pointer;"
             "white-space:nowrap;")

    btns = []
    for p, label in periods:
        style = S_ACT if p == "30" else S_IN
        btns.append(
            "<button id='" + uid + "-btn-" + p + "' style='" + style + "'"
            " onclick=\"dacDailySet('" + uid + "','" + p + "')\">" + label + "</button>"
        )
    btns_html = "".join(btns)

    # ── Table styles ───────────────────────────────────────────────────────
    TH  = ("padding:9px 14px;background:#f1f5f9;color:#475569;font-weight:600;"
           "font-size:0.78em;text-transform:uppercase;letter-spacing:.04em;"
           "border-bottom:2px solid #e2e8f0;white-space:nowrap;")
    TD  = "padding:8px 14px;font-size:0.84em;color:#374151;border-bottom:1px solid #f1f5f9;"
    TDR = "padding:8px 14px;font-size:0.84em;text-align:right;border-bottom:1px solid #f1f5f9;"
    TDC = "padding:8px 14px;font-size:0.84em;text-align:center;color:#64748b;border-bottom:1px solid #f1f5f9;"

    def _badge(text, bg, fg):
        return (
            "<span style='display:inline-block;padding:1px 8px;background:" + bg + ";"
            "color:" + fg + ";border-radius:10px;font-size:0.82em;font-weight:500;"
            "white-space:nowrap;'>" + text + "</span>"
        )

    def _status_badges(v):
        parts = []
        if v["n_paid"]:
            parts.append(_badge(str(v["n_paid"]) + " paid",   "#dcfce7", "#15803d"))
        if v["n_partly"]:
            parts.append(_badge(str(v["n_partly"]) + " part", "#fef3c7", "#b45309"))
        if v["n_unpaid"]:
            parts.append(_badge(str(v["n_unpaid"]) + " unpaid", "#fee2e2", "#b91c1c"))
        return "&nbsp;".join(parts) if parts else \
               "<span style='color:#9ca3af;font-size:0.82em;'>—</span>"

    if is_purchase:
        hdr = (
            "<tr>"
            "<th style='" + TH + "text-align:left;'>Date</th>"
            "<th style='" + TH + "text-align:center;'>Bills</th>"
            "<th style='" + TH + "text-align:right;'>Billed</th>"
            "<th style='" + TH + "text-align:right;'>Paid</th>"
            "<th style='" + TH + "text-align:right;'>Outstanding</th>"
            "<th style='" + TH + "text-align:left;'>Status</th>"
            "</tr>"
        )
    else:
        hdr = (
            "<tr>"
            "<th style='" + TH + "text-align:left;'>Date</th>"
            "<th style='" + TH + "text-align:center;'>Invoices</th>"
            "<th style='" + TH + "text-align:center;'>POS / Regular</th>"
            "<th style='" + TH + "text-align:right;'>Sales</th>"
            "<th style='" + TH + "text-align:right;'>Collected</th>"
            "<th style='" + TH + "text-align:right;'>Outstanding</th>"
            "<th style='" + TH + "text-align:left;'>Status</th>"
            "</tr>"
        )

    rows_html = []
    for i, d in enumerate(sorted_days):
        v       = daily[d]
        coll    = v["value"] - v["outstanding"]
        row_bg  = "#ffffff" if i % 2 == 0 else "#f8fafc"
        out_sty = (TDR + "color:#dc2626;font-weight:600;") if v["outstanding"] > 0 \
                  else (TDR + "color:#15803d;")
        hover_out = row_bg
        if is_purchase:
            rows_html.append(
                "<tr data-date='" + d + "' style='background:" + row_bg + ";'"
                " onmouseover=\"this.style.background='#eff6ff'\""
                " onmouseout=\"this.style.background='" + hover_out + "'\">"
                "<td style='" + TD + "font-weight:500;color:#1e293b;'>" + _fmt_date(d) + "</td>"
                "<td style='" + TDC + "'>" + str(v["count"]) + "</td>"
                "<td style='" + TDR + "color:#1e293b;'>" + _lakh_fmt(v["value"]) + "</td>"
                "<td style='" + TDR + "color:#15803d;font-weight:500;'>" + _lakh_fmt(coll) + "</td>"
                "<td style='" + out_sty + "'>" + _lakh_fmt(v["outstanding"]) + "</td>"
                "<td style='" + TD + "'>" + _status_badges(v) + "</td>"
                "</tr>"
            )
        else:
            rows_html.append(
                "<tr data-date='" + d + "' style='background:" + row_bg + ";'"
                " onmouseover=\"this.style.background='#eff6ff'\""
                " onmouseout=\"this.style.background='" + hover_out + "'\">"
                "<td style='" + TD + "font-weight:500;color:#1e293b;'>" + _fmt_date(d) + "</td>"
                "<td style='" + TDC + "font-weight:600;color:#1e293b;'>" + str(v["count"]) + "</td>"
                "<td style='" + TDC + "'>" + str(v["pos"]) + "&nbsp;/&nbsp;" + str(v["regular"]) + "</td>"
                "<td style='" + TDR + "color:#1e293b;'>" + _lakh_fmt(v["value"]) + "</td>"
                "<td style='" + TDR + "color:#15803d;font-weight:500;'>" + _lakh_fmt(coll) + "</td>"
                "<td style='" + out_sty + "'>" + _lakh_fmt(v["outstanding"]) + "</td>"
                "<td style='" + TD + "'>" + _status_badges(v) + "</td>"
                "</tr>"
            )

    js = """<script>
if (!window._dacDailyV2) {
  window._dacDailyV2 = true;
  var _SA = 'padding:3px 11px;border:1px solid #3b82f6;background:#3b82f6;color:#fff;border-radius:20px;font-size:0.76em;cursor:pointer;font-weight:500;white-space:nowrap;';
  var _SI = 'padding:3px 11px;border:1px solid #d1d5db;background:#fff;color:#6b7280;border-radius:20px;font-size:0.76em;cursor:pointer;white-space:nowrap;';
  var _PS = ['30','week','month','lastmonth','90','all'];
  window.dacDailySet = function(uid, val) {
    _PS.forEach(function(p) {
      var b = document.getElementById(uid+'-btn-'+p);
      if (b) b.style.cssText = (p===val) ? _SA : _SI;
    });
    var tbody = document.getElementById(uid+'-tbody');
    if (!tbody) return;
    var now = new Date(); now.setHours(0,0,0,0);
    var from=null, to=null;
    if (val!=='all') {
      var n=parseInt(val);
      if (!isNaN(n)) {
        from=new Date(now); from.setDate(now.getDate()-n+1);
        to=new Date(now);   to.setDate(now.getDate()+1);
      } else {
        var dow=now.getDay(), mon=new Date(now);
        mon.setDate(now.getDate()-((dow+6)%7));
        to=new Date(now); to.setDate(now.getDate()+1);
        if (val==='week')      { from=mon; }
        else if (val==='month'){ from=new Date(now.getFullYear(),now.getMonth(),1); }
        else if (val==='lastmonth') {
          from=new Date(now.getFullYear(),now.getMonth()-1,1);
          to=new Date(now.getFullYear(),now.getMonth(),1);
        }
      }
    }
    tbody.querySelectorAll('tr[data-date]').forEach(function(tr){
      var d=new Date(tr.getAttribute('data-date'));
      tr.style.display=(!from||(d>=from&&d<to))?'':'none';
    });
  };
}
</script>"""

    cid = uid + "-content"
    return (
        "<div style='margin:16px 0 24px;border:1px solid #e2e8f0;border-radius:10px;"
        "overflow:hidden;box-shadow:0 1px 4px rgba(0,0,0,.07);'>"
        # Clickable header bar (collapsed by default)
        "<div style='display:flex;align-items:center;justify-content:space-between;"
        "padding:11px 16px;background:#f8fafc;border-bottom:1px solid #e2e8f0;"
        "flex-wrap:wrap;gap:8px;cursor:pointer;user-select:none;'"
        " onclick=\"(function(el){"
        "var c=document.getElementById('" + cid + "');"
        "var open=c.style.display!=='none';"
        "c.style.display=open?'none':'';"
        "el.querySelector('.dac-chev').textContent=open?'▶':'▼';"
        "})(this)\">"
        "<span style='display:flex;align-items:center;gap:7px;"
        "font-weight:600;font-size:0.88em;color:#1e293b;letter-spacing:-.01em;'>"
        "<span class='dac-chev' style='font-size:0.7em;color:#94a3b8;'>▶</span>"
        + title +
        "</span>"
        "<div style='display:flex;gap:5px;flex-wrap:wrap;' onclick='event.stopPropagation()'>"
        + btns_html +
        "</div>"
        "</div>"
        + js +
        # Table — hidden by default
        "<div id='" + cid + "' style='display:none;max-height:380px;overflow-y:auto;overflow-x:auto;'>"
        "<table style='border-collapse:collapse;width:100%;'>"
        "<thead>" + hdr + "</thead>"
        "<tbody id='" + uid + "-tbody'>" + "".join(rows_html) + "</tbody>"
        "</table></div></div>"
    )
