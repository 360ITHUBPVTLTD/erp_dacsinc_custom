"""
GSTR-1 B2CS invoice Excel export — server-side.

Whitelisted method called from gstr1_b2cs_export.js (button injected on the GSTR-1
query report).  Generates a read-only, password-protected Excel workbook with:
  • Summary tab  — one row per (place_of_supply, GST-rate) group
  • Detail tabs  — one tab per group, every invoice listed with tax breakdown

Classification logic mirrors India Compliance exactly:
  • Invoices where billing_address_gstin IS NULL or '' → B2CS candidates
  • Inter-state invoices where ABS(invoice total) > ₹2.5 L → excluded (B2CL)
  • Only items with gst_treatment = 'Taxable' are summed
  • Credit-note item amounts are already negative in ERPNext → no sign flip needed
"""

import io, base64
from collections import defaultdict

import frappe
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Protection, Side
from openpyxl.utils import get_column_letter

B2CL_LIMIT = 250_000  # ₹2.5 lakh inter-state threshold
SHEET_PW   = "dacsinc2026"


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

_ALLOWED_ROLES = {"System Manager", "Accounts Manager", "Admin"}


@frappe.whitelist()
def get_b2cs_data(company_gstin, from_date, to_date, company=None):
    """Return structured grouped data for the GSTR-1 B2CS browser page."""
    if not _ALLOWED_ROLES.intersection(frappe.get_roles()):
        frappe.throw("Not permitted", frappe.PermissionError)

    rows   = _fetch_rows(company_gstin, from_date, to_date)
    groups = _build_groups(rows, company_gstin)

    result_groups = []
    g_tax = g_cgst = g_sgst = g_igst = g_count = 0.0

    for (place, rate), inv_dict in groups:
        state = place.split("-", 1)[1].strip() if "-" in place else place
        abbr  = "".join(w[0] for w in state.split())[:3].upper()

        t_tax = t_cgst = t_sgst = t_igst = 0.0
        invoices = []
        for inv in sorted(inv_dict.values(), key=lambda x: (str(x["posting_date"]), x["invoice_no"])):
            cgst = inv["cgst"]; sgst = inv["sgst"]; igst = inv["igst"]
            total_tax = cgst + sgst + igst
            t_tax  += inv["taxable_amount"]
            t_cgst += cgst; t_sgst += sgst; t_igst += igst

            if inv["is_pos"] and inv.get("is_return"):
                itype = "POS-CN"
            elif inv["is_pos"]:
                itype = "POS"
            elif inv.get("is_return"):
                itype = "CN"
            else:
                itype = "Regular"

            invoices.append({
                "invoice_no":    inv["invoice_no"],
                "posting_date":  str(inv["posting_date"]),
                "customer_name": inv["customer_name"],
                "invoice_type":  itype,
                "taxable_amount": round(inv["taxable_amount"], 2),
                "cgst":  round(cgst, 2),
                "sgst":  round(sgst, 2),
                "igst":  round(igst, 2),
                "total_tax": round(total_tax, 2),
            })

        g_tax   += t_tax;  g_cgst += t_cgst
        g_sgst  += t_sgst; g_igst += t_igst; g_count += len(invoices)

        result_groups.append({
            "place": place,
            "state": state,
            "state_abbr": abbr,
            "rate":  rate,
            "invoice_count": len(invoices),
            "invoices": invoices,
            "totals": {
                "taxable_amount": round(t_tax, 2),
                "cgst":  round(t_cgst, 2),
                "sgst":  round(t_sgst, 2),
                "igst":  round(t_igst, 2),
                "total_tax": round(t_cgst + t_sgst + t_igst, 2),
            },
        })

    return {
        "groups": result_groups,
        "grand_totals": {
            "taxable_amount": round(g_tax,  2),
            "cgst":  round(g_cgst, 2),
            "sgst":  round(g_sgst, 2),
            "igst":  round(g_igst, 2),
            "total_tax": round(g_cgst + g_sgst + g_igst, 2),
            "invoice_count": int(g_count),
        },
    }


@frappe.whitelist()
def get_b2cs_excel(company_gstin, from_date, to_date, company=None):
    """Return {"b64": <base64 xlsx>, "filename": "..."} for client-side download."""
    if not _ALLOWED_ROLES.intersection(frappe.get_roles()):
        frappe.throw("Not permitted", frappe.PermissionError)

    rows = _fetch_rows(company_gstin, from_date, to_date)
    groups = _build_groups(rows, company_gstin)
    wb    = _build_workbook(groups, company_gstin, from_date, to_date)

    buf = io.BytesIO()
    wb.save(buf)
    b64 = base64.b64encode(buf.getvalue()).decode()

    # Filename: GSTR1_B2CS_Nov2026.xlsx
    from frappe.utils import getdate
    d = getdate(from_date)
    period = d.strftime("%b%Y")
    return {"b64": b64, "filename": f"GSTR1_B2CS_{period}.xlsx"}


# ---------------------------------------------------------------------------
# Data
# ---------------------------------------------------------------------------

def _fetch_rows(company_gstin, from_date, to_date):
    return frappe.db.sql("""
        SELECT
            si.name            AS invoice_no,
            si.posting_date,
            si.customer_name,
            si.place_of_supply,
            si.is_pos,
            si.is_return,
            sii.taxable_value,
            (sii.igst_rate + sii.cgst_rate + sii.sgst_rate) AS gst_rate,
            sii.igst_amount,
            sii.cgst_amount,
            sii.sgst_amount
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
        ORDER BY si.place_of_supply, si.posting_date, si.name
    """, {
        "from_date":    from_date,
        "to_date":      to_date,
        "company_gstin": company_gstin,
        "b2cl_limit":   B2CL_LIMIT,
    }, as_dict=True)


def _build_groups(rows, company_gstin):
    """Return sorted list of ((place, rate), {invoice_no: row_dict})."""
    groups = defaultdict(dict)
    for r in rows:
        place = r.place_of_supply or "Unknown"
        rate  = int(float(r.gst_rate or 0))
        key   = (place, rate)
        inv   = groups[key].setdefault(r.invoice_no, {
            "invoice_no":     r.invoice_no,
            "posting_date":   r.posting_date,
            "customer_name":  r.customer_name,
            "place_of_supply": place,
            "is_pos":         r.is_pos,
            "is_return":      r.is_return,
            "gst_rate":       rate,
            "taxable_amount": 0.0,
            "cgst": 0.0, "sgst": 0.0, "igst": 0.0,
        })
        inv["taxable_amount"] += float(r.taxable_value or 0)
        inv["cgst"]           += float(r.cgst_amount   or 0)
        inv["sgst"]           += float(r.sgst_amount   or 0)
        inv["igst"]           += float(r.igst_amount   or 0)

    return sorted(groups.items(), key=lambda x: -sum(i["taxable_amount"] for i in x[1].values()))


# ---------------------------------------------------------------------------
# Excel
# ---------------------------------------------------------------------------

_HDR_FILL   = PatternFill("solid", fgColor="1F4E78")
_SUB_FILL   = PatternFill("solid", fgColor="2E75B6")
_ALT_FILL   = PatternFill("solid", fgColor="EBF3FB")
_TOT_FILL   = PatternFill("solid", fgColor="D6E4F0")
_TITLE_FILL = PatternFill("solid", fgColor="DEEAF1")
_thin       = Side(style="thin", color="B8CCE4")
_BD         = Border(left=_thin, right=_thin, top=_thin, bottom=_thin)
_INR        = "#,##0.00"


def _hdr(ws, row, col, val, fill=None):
    c = ws.cell(row=row, column=col, value=val)
    c.fill   = fill or _HDR_FILL
    c.font   = Font(color="FFFFFF", bold=True, size=10)
    c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    c.border    = _BD
    c.protection = Protection(locked=True)


def _cel(ws, row, col, val, bold=False, fill=None, align="left", fmt=None):
    c = ws.cell(row=row, column=col, value=val)
    c.font      = Font(bold=bold, size=10)
    c.alignment = Alignment(horizontal=align, vertical="center")
    c.border    = _BD
    c.protection = Protection(locked=True)
    if fill: c.fill = fill
    if fmt:  c.number_format = fmt


def _protect(ws):
    ws.sheet_view.showGridLines = False
    ws.protection.sheet    = True
    ws.protection.password = SHEET_PW
    ws.protection.enable()


def _build_workbook(sorted_groups, company_gstin, from_date, to_date):
    wb = Workbook()
    wb.remove(wb.active)

    _build_summary(wb, sorted_groups, company_gstin, from_date, to_date)
    for key, inv_dict in sorted_groups:
        _build_detail(wb, key, inv_dict)

    return wb


def _build_summary(wb, sorted_groups, company_gstin, from_date, to_date):
    ws = wb.create_sheet("Summary")
    _protect(ws)

    col_w = [5, 26, 22, 10, 20, 12, 18]
    for ci, w in enumerate(col_w, 1):
        ws.column_dimensions[get_column_letter(ci)].width = w

    ws.merge_cells("A1:G1")
    ws["A1"] = f"GSTR-1  B2C(Small) Invoices — {from_date}  to  {to_date}"
    ws["A1"].font      = Font(bold=True, size=14, color="1F4E78")
    ws["A1"].alignment = Alignment(horizontal="center", vertical="center")
    ws["A1"].fill      = _TITLE_FILL
    ws.row_dimensions[1].height = 30

    ws.merge_cells("A2:G2")
    ws["A2"] = f"GSTIN: {company_gstin}  |  Source: Live  |  Password to unlock sheets: {SHEET_PW}"
    ws["A2"].font      = Font(size=10, color="595959")
    ws["A2"].alignment = Alignment(horizontal="center")
    ws.row_dimensions[3].height = 8

    for ci, h in enumerate(["#", "Place of Supply", "State", "GST Rate", "Taxable Value (₹)", "Invoices", "Total Tax (₹)"], 1):
        _hdr(ws, 4, ci, h)
    ws.row_dimensions[4].height = 22

    grand_taxable = grand_tax = 0.0
    for idx, ((place, rate), inv_dict) in enumerate(sorted_groups, 1):
        state = place.split("-", 1)[1].strip() if "-" in place else place
        tot_tax = sum(i["taxable_amount"] for i in inv_dict.values())
        tot_gst = sum(i["cgst"] + i["sgst"] + i["igst"] for i in inv_dict.values())
        grand_taxable += tot_tax
        grand_tax     += tot_gst
        r    = 4 + idx
        fill = _ALT_FILL if idx % 2 == 0 else None
        _cel(ws, r, 1, idx,             align="center", fill=fill)
        _cel(ws, r, 2, place,           fill=fill)
        _cel(ws, r, 3, state,           fill=fill)
        _cel(ws, r, 4, f"{rate}%",      align="center", fill=fill)
        _cel(ws, r, 5, round(tot_tax, 2), align="right", fill=fill, fmt=_INR)
        _cel(ws, r, 6, len(inv_dict),   align="center", fill=fill)
        _cel(ws, r, 7, round(tot_gst, 2), align="right", fill=fill, fmt=_INR)

    tr = 4 + len(sorted_groups) + 1
    ws.merge_cells(f"A{tr}:D{tr}")
    c = ws.cell(row=tr, column=1, value="GRAND TOTAL")
    c.font = Font(bold=True, size=10, color="1F4E78")
    c.alignment = Alignment(horizontal="right")
    c.fill = _TOT_FILL; c.border = _BD
    _cel(ws, tr, 5, round(grand_taxable, 2), bold=True, fill=_TOT_FILL, align="right", fmt=_INR)
    _cel(ws, tr, 6, sum(len(v) for _, v in sorted_groups), bold=True, fill=_TOT_FILL, align="center")
    _cel(ws, tr, 7, round(grand_tax, 2),     bold=True, fill=_TOT_FILL, align="right", fmt=_INR)


def _build_detail(wb, key, inv_dict):
    place, rate = key
    state = place.split("-", 1)[1].strip() if "-" in place else place
    abbr  = "".join(w[0] for w in state.split())[:3].upper()
    ws    = wb.create_sheet(f"{abbr}-{rate}%")
    _protect(ws)

    col_w = [5, 20, 12, 36, 10, 16, 13, 13, 13, 14]
    for ci, w in enumerate(col_w, 1):
        ws.column_dimensions[get_column_letter(ci)].width = w

    ws.merge_cells("A1:J1")
    ws["A1"] = f"B2CS — {place}  |  GST {rate}%"
    ws["A1"].font      = Font(bold=True, size=12, color="1F4E78")
    ws["A1"].alignment = Alignment(horizontal="center", vertical="center")
    ws["A1"].fill      = _TITLE_FILL
    ws.row_dimensions[1].height = 24
    ws.row_dimensions[2].height = 8

    for ci, h in enumerate(["#", "Invoice No", "Date", "Customer", "Type",
                             "Taxable Value", "CGST", "SGST", "IGST", "Total Tax"], 1):
        _hdr(ws, 3, ci, h, fill=_SUB_FILL)
    ws.row_dimensions[3].height = 20

    inv_list = sorted(inv_dict.values(), key=lambda x: (str(x["posting_date"]), x["invoice_no"]))
    t_tax = t_cgst = t_sgst = t_igst = 0.0

    for ri, inv in enumerate(inv_list, 1):
        r    = ri + 3
        fill = _ALT_FILL if ri % 2 == 0 else None
        tax  = inv["cgst"] + inv["sgst"] + inv["igst"]
        t_tax  += inv["taxable_amount"]
        t_cgst += inv["cgst"]
        t_sgst += inv["sgst"]
        t_igst += inv["igst"]
        itype  = ("POS-CN" if inv["is_return"] else "POS") if inv["is_pos"] else ("CN" if inv["is_return"] else "Regular")
        _cel(ws, r, 1,  ri,                            align="center", fill=fill)
        _cel(ws, r, 2,  inv["invoice_no"],              fill=fill)
        _cel(ws, r, 3,  str(inv["posting_date"]),       fill=fill)
        _cel(ws, r, 4,  inv["customer_name"],           fill=fill)
        _cel(ws, r, 5,  itype,                          align="center", fill=fill)
        _cel(ws, r, 6,  round(inv["taxable_amount"], 2), align="right", fill=fill, fmt=_INR)
        _cel(ws, r, 7,  round(inv["cgst"], 2),          align="right", fill=fill, fmt=_INR)
        _cel(ws, r, 8,  round(inv["sgst"], 2),          align="right", fill=fill, fmt=_INR)
        _cel(ws, r, 9,  round(inv["igst"], 2),          align="right", fill=fill, fmt=_INR)
        _cel(ws, r, 10, round(tax, 2),                  align="right", fill=fill, fmt=_INR)

    tr = len(inv_list) + 4
    ws.merge_cells(f"A{tr}:E{tr}")
    c = ws.cell(row=tr, column=1, value="TOTAL")
    c.font = Font(bold=True, size=10, color="1F4E78")
    c.alignment = Alignment(horizontal="right")
    c.fill = _TOT_FILL; c.border = _BD
    _cel(ws, tr, 6,  round(t_tax,  2), bold=True, fill=_TOT_FILL, align="right", fmt=_INR)
    _cel(ws, tr, 7,  round(t_cgst, 2), bold=True, fill=_TOT_FILL, align="right", fmt=_INR)
    _cel(ws, tr, 8,  round(t_sgst, 2), bold=True, fill=_TOT_FILL, align="right", fmt=_INR)
    _cel(ws, tr, 9,  round(t_igst, 2), bold=True, fill=_TOT_FILL, align="right", fmt=_INR)
    _cel(ws, tr, 10, round(t_cgst + t_sgst + t_igst, 2), bold=True, fill=_TOT_FILL, align="right", fmt=_INR)
