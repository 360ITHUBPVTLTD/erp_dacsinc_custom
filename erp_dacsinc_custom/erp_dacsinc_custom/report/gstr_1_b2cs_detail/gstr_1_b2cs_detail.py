"""
GSTR-1 B2CS Detail — invoice-level breakdown of B2C(Small) invoices.

Classification mirrors India Compliance exactly:
  - billing_address_gstin IS NULL or '' → B2CS candidate
  - inter-state AND abs(invoice total) > ₹2.5L → excluded (B2CL)
  - only items with gst_treatment = 'Taxable'
  - credit-note item amounts already negative in ERPNext

Restricted to System Manager / Accounts Manager / Admin.
"""

import frappe

_ALLOWED_ROLES = {"System Manager", "Accounts Manager", "Admin"}


def execute(filters=None):
    if not _ALLOWED_ROLES.intersection(frappe.get_roles()):
        frappe.throw("Not permitted", frappe.PermissionError)

    f = filters or {}
    company_gstin = f.get("company_gstin")
    from_date     = f.get("from_date")
    to_date       = f.get("to_date")
    company       = f.get("company")

    if not company_gstin or not from_date or not to_date:
        return _columns(), []

    return _columns(), _data(company_gstin, from_date, to_date, company=company)


def _columns():
    return [
        {
            "label": "Invoice No", "fieldname": "invoice_no",
            "fieldtype": "Link", "options": "Sales Invoice", "width": 170,
        },
        {
            "label": "Date", "fieldname": "posting_date",
            "fieldtype": "Date", "width": 90,
        },
        {
            "label": "Customer", "fieldname": "customer_name",
            "fieldtype": "Data", "width": 220,
        },
        {
            "label": "Place of Supply", "fieldname": "place_of_supply",
            "fieldtype": "Data", "width": 150,
        },
        {
            "label": "Type", "fieldname": "invoice_type",
            "fieldtype": "Data", "width": 80,
        },
        {
            "label": "GST Rate %", "fieldname": "gst_rate",
            "fieldtype": "Int", "width": 85, "disable_total": 1,
        },
        {
            "label": "Taxable Value", "fieldname": "taxable_amount",
            "fieldtype": "Currency", "width": 130,
        },
        {
            "label": "CGST", "fieldname": "cgst",
            "fieldtype": "Currency", "width": 110,
        },
        {
            "label": "SGST", "fieldname": "sgst",
            "fieldtype": "Currency", "width": 110,
        },
        {
            "label": "IGST", "fieldname": "igst",
            "fieldtype": "Currency", "width": 110,
        },
        {
            "label": "Total Tax", "fieldname": "total_tax",
            "fieldtype": "Currency", "width": 115,
        },
    ]


def _data(company_gstin, from_date, to_date, company=None):
    from erp_dacsinc_custom.gstr1_b2cs import _b2c_exclusion_reason, _fetch_rows

    raw_rows = _fetch_rows(company_gstin, from_date, to_date, company=company)
    grouped = {}
    for r in raw_rows:
        if _b2c_exclusion_reason(r, company_gstin):
            continue
        if r.gst_treatment not in ("Taxable", "Zero-Rated"):
            continue
        rate_f = float(r.gst_rate or 0)
        rate = int(round(rate_f)) if rate_f.is_integer() else round(rate_f, 2)
        key = (r.invoice_no, rate)
        inv = grouped.setdefault(key, {
            "invoice_no": r.invoice_no,
            "posting_date": r.posting_date,
            "customer_name": r.customer_name,
            "place_of_supply": r.place_of_supply,
            "is_pos": r.is_pos,
            "is_return": r.is_return,
            "gst_rate": rate,
            "taxable_amount": 0.0,
            "cgst": 0.0,
            "sgst": 0.0,
            "igst": 0.0,
        })
        inv["taxable_amount"] += float(r.taxable_value or 0)
        inv["cgst"] += float(r.cgst_amount or 0)
        inv["sgst"] += float(r.sgst_amount or 0)
        inv["igst"] += float(r.igst_amount or 0)

    result = []
    for r in sorted(grouped.values(), key=lambda x: (x["place_of_supply"] or "", str(x["posting_date"]), x["invoice_no"])):
        if r["is_pos"] and r["is_return"]:
            itype = "POS-CN"
        elif r["is_pos"]:
            itype = "POS"
        elif r["is_return"]:
            itype = "CN"
        else:
            itype = "Regular"

        taxable = round(r["taxable_amount"], 2)
        cgst = round(r["cgst"], 2)
        sgst = round(r["sgst"], 2)
        igst = round(r["igst"], 2)

        result.append({
            "invoice_no": r["invoice_no"],
            "posting_date": r["posting_date"],
            "customer_name": r["customer_name"],
            "place_of_supply": r["place_of_supply"],
            "invoice_type": itype,
            "gst_rate": r["gst_rate"],
            "taxable_amount": taxable,
            "cgst": cgst,
            "sgst": sgst,
            "igst": igst,
            "total_tax": round(cgst + sgst + igst, 2),
        })

    return result
