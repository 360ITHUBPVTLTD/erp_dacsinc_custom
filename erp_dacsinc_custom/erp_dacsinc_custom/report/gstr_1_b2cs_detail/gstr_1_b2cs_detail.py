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

B2CL_LIMIT    = 250_000
_ALLOWED_ROLES = {"System Manager", "Accounts Manager", "Admin"}


def execute(filters=None):
    if not _ALLOWED_ROLES.intersection(frappe.get_roles()):
        frappe.throw("Not permitted", frappe.PermissionError)

    f = filters or {}
    company_gstin = f.get("company_gstin")
    from_date     = f.get("from_date")
    to_date       = f.get("to_date")

    if not company_gstin or not from_date or not to_date:
        return _columns(), []

    return _columns(), _data(company_gstin, from_date, to_date)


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
            "fieldtype": "Int", "width": 85,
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


def _data(company_gstin, from_date, to_date):
    rows = frappe.db.sql("""
        SELECT
            si.name            AS invoice_no,
            si.posting_date,
            si.customer_name,
            si.place_of_supply,
            si.is_pos,
            si.is_return,
            (sii.igst_rate + sii.cgst_rate + sii.sgst_rate) AS gst_rate,
            SUM(sii.taxable_value) AS taxable_amount,
            SUM(sii.cgst_amount)   AS cgst,
            SUM(sii.sgst_amount)   AS sgst,
            SUM(sii.igst_amount)   AS igst
        FROM `tabSales Invoice` si
        JOIN `tabSales Invoice Item` sii ON sii.parent = si.name
        WHERE si.posting_date BETWEEN %(from_date)s AND %(to_date)s
          AND si.docstatus    = 1
          AND si.company_gstin = %(company_gstin)s
          AND IFNULL(si.billing_address_gstin, '') = ''
          AND sii.gst_treatment = 'Taxable'
          AND NOT (
              LEFT(si.place_of_supply, 2) != LEFT(si.company_gstin, 2)
              AND ABS(IFNULL(NULLIF(si.base_rounded_total, 0), si.base_grand_total)) > %(b2cl_limit)s
          )
        GROUP BY
            si.name, si.posting_date, si.customer_name,
            si.place_of_supply, si.is_pos, si.is_return,
            sii.igst_rate, sii.cgst_rate, sii.sgst_rate
        ORDER BY si.place_of_supply, si.posting_date, si.name
    """, {
        "from_date":    from_date,
        "to_date":      to_date,
        "company_gstin": company_gstin,
        "b2cl_limit":   B2CL_LIMIT,
    }, as_dict=True)

    result = []
    for r in rows:
        if r.is_pos and r.is_return:
            itype = "POS-CN"
        elif r.is_pos:
            itype = "POS"
        elif r.is_return:
            itype = "CN"
        else:
            itype = "Regular"

        taxable = float(r.taxable_amount or 0)
        cgst    = float(r.cgst or 0)
        sgst    = float(r.sgst or 0)
        igst    = float(r.igst or 0)

        result.append({
            "invoice_no":     r.invoice_no,
            "posting_date":   r.posting_date,
            "customer_name":  r.customer_name,
            "place_of_supply": r.place_of_supply,
            "invoice_type":   itype,
            "gst_rate":       int(r.gst_rate or 0),
            "taxable_amount": taxable,
            "cgst":           cgst,
            "sgst":           sgst,
            "igst":           igst,
            "total_tax":      cgst + sgst + igst,
        })

    return result
