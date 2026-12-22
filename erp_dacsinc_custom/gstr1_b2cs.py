"""
GSTR-1 B2CS invoice Excel export & page API — server-side.

Whitelisted methods called from gstr_1_b2cs.js and gstr1_b2cs_export.js.
Generates structured breakup data and a read-only, password-protected Excel
workbook with:
  • Summary tab  — (place_of_supply, GST-rate) rows with Invoices vs Credit
                   Notes breakup, CGST/SGST/IGST split, GSTR-1 rate-tax check,
                   and Excluded / Reconciliation breakdown
  • Detail tabs  — one tab per group, every invoice listed with Invoices,
                   Credit Notes, and Net B2CS subtotals

Classification logic mirrors India Compliance GSTR-1 (B2C Small):
  • docstatus = 1, is_opening != 'Yes'
  • gst_category IN ('Unregistered', 'Overseas') and place_of_supply != '96-*'
  • billing_address_gstin IS NULL or '' (and != company_gstin)
  • Inter-state invoices > B2C limit (₹1,00,000 after 2024-07-31; ₹2,50,000 before)
    → excluded as B2C Large
  • Inter-state Credit/Debit Notes where original/note total > B2C limit
    → excluded as CDNR-UNREG
  • Only items with gst_treatment IN ('Taxable', 'Zero-Rated') are summed in B2CS;
    Nil-Rated / Exempted / Non-GST values are reported in Reconciliation
"""

import base64
import datetime
import io
import re
from collections import defaultdict

import frappe
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Protection, Side
from openpyxl.utils import get_column_letter

SHEET_PW = "dacsinc2026"
_B2C_LIMIT_CUTOFF = datetime.date(2024, 7, 31)
_ALLOWED_ROLES = {"System Manager", "Accounts Manager", "Admin"}


def _b2c_limit(posting_date):
    """Mirror india_compliance.gst_india.utils.gstr_1.get_b2c_limit."""
    if isinstance(posting_date, str):
        posting_date = datetime.date.fromisoformat(posting_date[:10])
    elif isinstance(posting_date, datetime.datetime):
        posting_date = posting_date.date()
    return 250_000 if posting_date and posting_date <= _B2C_LIMIT_CUTOFF else 100_000


def _empty_bucket():
    return {
        "count": 0,
        "taxable_amount": 0.0,
        "cgst": 0.0,
        "sgst": 0.0,
        "igst": 0.0,
        "total_tax": 0.0,
        "invoice_total": 0.0,
    }


def _add_to_bucket(bucket, taxable, cgst, sgst, igst, total_tax):
    bucket["count"] += 1
    bucket["taxable_amount"] = round(bucket["taxable_amount"] + taxable, 2)
    bucket["cgst"] = round(bucket["cgst"] + cgst, 2)
    bucket["sgst"] = round(bucket["sgst"] + sgst, 2)
    bucket["igst"] = round(bucket["igst"] + igst, 2)
    bucket["total_tax"] = round(bucket["total_tax"] + total_tax, 2)
    bucket["invoice_total"] = round(bucket["taxable_amount"] + bucket["total_tax"], 2)


def _merge_bucket(dst, src):
    dst["count"] += src["count"]
    dst["taxable_amount"] = round(dst["taxable_amount"] + src["taxable_amount"], 2)
    dst["cgst"] = round(dst["cgst"] + src["cgst"], 2)
    dst["sgst"] = round(dst["sgst"] + src["sgst"], 2)
    dst["igst"] = round(dst["igst"] + src["igst"], 2)
    dst["total_tax"] = round(dst["total_tax"] + src["total_tax"], 2)
    dst["invoice_total"] = round(dst["taxable_amount"] + dst["total_tax"], 2)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def _build_full_payload(company_gstin, from_date, to_date, company=None):
    rows = _fetch_rows(company_gstin, from_date, to_date, company=company)
    groups, reconciliation, excluded_items = _build_groups(rows, company_gstin)
    other_recon, other_items = _fetch_other_excluded(company_gstin, from_date, to_date, company=company)
    reconciliation.extend(other_recon)
    excluded_items.extend(other_items)
    excluded_items.sort(key=lambda x: (x["category"], str(x["posting_date"]), x["invoice_no"], x["item_code"]))

    result_groups = []
    grand_sales = _empty_bucket()
    grand_cn = _empty_bucket()
    grand_totals = _empty_bucket()
    grand_gstr1_taxable = 0.0
    grand_rate_tax = 0.0
    unique_invoices = set()

    for (place, rate), inv_dict in groups:
        state = place.split("-", 1)[1].strip() if "-" in place else place
        abbr = "".join(w[0] for w in state.split())[:3].upper() or "OTH"

        sales_b = _empty_bucket()
        cn_b = _empty_bucket()
        tot_b = _empty_bucket()
        raw_taxable = 0.0
        invoices = []

        for inv in sorted(inv_dict.values(), key=lambda x: (str(x["posting_date"]), x["invoice_no"])):
            unique_invoices.add(inv["invoice_no"])
            raw_taxable += inv["taxable_amount"]

            taxable_r = round(inv["taxable_amount"], 2)
            cgst_r = round(inv["cgst"], 2)
            sgst_r = round(inv["sgst"], 2)
            igst_r = round(inv["igst"], 2)
            total_tax_r = round(cgst_r + sgst_r + igst_r, 2)

            if inv["is_pos"] and inv.get("is_return"):
                itype = "POS-CN"
            elif inv["is_pos"]:
                itype = "POS"
            elif inv.get("is_return"):
                itype = "CN"
            else:
                itype = "Regular"

            is_cn = bool(inv.get("is_return"))
            _add_to_bucket(cn_b if is_cn else sales_b, taxable_r, cgst_r, sgst_r, igst_r, total_tax_r)
            _add_to_bucket(tot_b, taxable_r, cgst_r, sgst_r, igst_r, total_tax_r)

            invoices.append({
                "invoice_no": inv["invoice_no"],
                "posting_date": str(inv["posting_date"]),
                "customer_name": inv["customer_name"],
                "invoice_type": itype,
                "is_return": 1 if is_cn else 0,
                "taxable_amount": taxable_r,
                "cgst": cgst_r,
                "sgst": sgst_r,
                "igst": igst_r,
                "total_tax": total_tax_r,
            })

        gstr1_taxable = round(raw_taxable, 2)
        rate_tax = round((raw_taxable * float(rate)) / 100.0, 2)
        rounding_diff_taxable = round(gstr1_taxable - tot_b["taxable_amount"], 2)
        tax_diff_vs_rate = round(tot_b["total_tax"] - rate_tax, 2)

        _merge_bucket(grand_sales, sales_b)
        _merge_bucket(grand_cn, cn_b)
        _merge_bucket(grand_totals, tot_b)
        grand_gstr1_taxable = round(grand_gstr1_taxable + gstr1_taxable, 2)
        grand_rate_tax = round(grand_rate_tax + rate_tax, 2)

        result_groups.append({
            "place": place,
            "state": state,
            "state_abbr": abbr,
            "rate": rate,
            "invoice_count": len(invoices),
            "invoices": invoices,
            "sales": sales_b,
            "credit_notes": cn_b,
            "totals": tot_b,
            "gstr1_totals": {
                "taxable_amount": gstr1_taxable,
                "rate_tax": rate_tax,
                "rounding_diff_taxable": rounding_diff_taxable,
                "tax_diff_vs_rate": tax_diff_vs_rate,
            },
        })

    return {
        "groups": result_groups,
        "sales_totals": grand_sales,
        "cn_totals": grand_cn,
        "grand_totals": {
            **grand_totals,
            "invoice_count": grand_totals["count"],
            "unique_invoice_count": len(unique_invoices),
            "gstr1_taxable_amount": grand_gstr1_taxable,
            "gstr1_rate_tax": grand_rate_tax,
            "rounding_diff_taxable": round(grand_gstr1_taxable - grand_totals["taxable_amount"], 2),
            "tax_diff_vs_rate": round(grand_totals["total_tax"] - grand_rate_tax, 2),
        },
        "reconciliation": reconciliation,
        "excluded_items": excluded_items,
    }


@frappe.whitelist()
def get_b2cs_data(company_gstin, from_date, to_date, company=None):
    """Return structured grouped data for the GSTR-1 B2CS browser page."""
    if not _ALLOWED_ROLES.intersection(frappe.get_roles()):
        frappe.throw("Not permitted", frappe.PermissionError)

    return _build_full_payload(company_gstin, from_date, to_date, company=company)


@frappe.whitelist()
def get_b2cs_excel(company_gstin, from_date, to_date, company=None):
    """Return {"b64": <base64 xlsx>, "filename": "..."} for client-side download."""
    if not _ALLOWED_ROLES.intersection(frappe.get_roles()):
        frappe.throw("Not permitted", frappe.PermissionError)

    payload = _build_full_payload(company_gstin, from_date, to_date, company=company)
    wb = _build_workbook(payload, company_gstin, from_date, to_date)
    # letter head on top of every sheet (docs/export-letter-head.md)
    from erp_dacsinc_custom.export_letter_head import add_to_workbook, period_line
    add_to_workbook(wb, f"GSTR-1 B2CS — {company_gstin}", [period_line(from_date, to_date)], company=company)

    buf = io.BytesIO()
    wb.save(buf)
    b64 = base64.b64encode(buf.getvalue()).decode()

    from frappe.utils import getdate
    d = getdate(from_date)
    period = d.strftime("%b%Y")
    return {"b64": b64, "filename": f"GSTR1_B2CS_{period}.xlsx"}


# ---------------------------------------------------------------------------
# Data
# ---------------------------------------------------------------------------

def _fetch_rows(company_gstin, from_date, to_date, company=None):
    company_clause = "AND si.company = %(company)s" if company else ""
    return frappe.db.sql(f"""
        SELECT
            si.name            AS invoice_no,
            si.posting_date,
            si.customer_name,
            si.place_of_supply,
            si.is_pos,
            si.is_return,
            si.is_debit_note,
            si.grand_total,
            si.base_grand_total,
            si.return_against,
            (
                SELECT ra.base_grand_total
                FROM `tabSales Invoice` ra
                WHERE ra.name = si.return_against
                LIMIT 1
            ) AS return_against_invoice_total,
            IFNULL(sii.gst_treatment, '') AS gst_treatment,
            sii.item_code,
            sii.item_name,
            sii.qty,
            sii.uom,
            sii.taxable_value,
            (sii.igst_rate + sii.cgst_rate + sii.sgst_rate) AS gst_rate,
            sii.igst_amount,
            sii.cgst_amount,
            sii.sgst_amount
        FROM `tabSales Invoice` si
        JOIN `tabSales Invoice Item` sii
          ON sii.parent = si.name AND sii.parenttype = 'Sales Invoice'
        WHERE si.posting_date BETWEEN %(from_date)s AND %(to_date)s
          AND si.docstatus    = 1
          AND IFNULL(si.is_opening, 'No') = 'No'
          AND si.company_gstin = %(company_gstin)s
          AND IFNULL(si.billing_address_gstin, '') != si.company_gstin
          AND IFNULL(si.billing_address_gstin, '') = ''
          AND IFNULL(si.gst_category, '') IN ('Unregistered', 'Overseas')
          AND LEFT(IFNULL(si.place_of_supply, ''), 2) != '96'
          {company_clause}
        ORDER BY si.place_of_supply, si.posting_date, si.name
    """, {
        "from_date": from_date,
        "to_date": to_date,
        "company_gstin": company_gstin,
        "company": company,
    }, as_dict=True)


def _fetch_other_excluded(company_gstin, from_date, to_date, company=None):
    """Unregistered-looking invoices (blank billing_address_gstin) excluded by GSTR-1 rules."""
    company_clause = "AND si.company = %(company)s" if company else ""
    rows = frappe.db.sql(f"""
        SELECT
            CASE
                WHEN IFNULL(si.is_opening, 'No') = 'Yes' THEN 'Opening Invoices (excluded from GSTR-1)'
                WHEN LEFT(IFNULL(si.place_of_supply, ''), 2) = '96' THEN 'Exports / 96-Other Countries (Table 6A)'
                ELSE 'Other GST Category without GSTIN'
            END AS category,
            si.name            AS invoice_no,
            si.posting_date,
            si.customer_name,
            si.place_of_supply,
            sii.item_code,
            sii.item_name,
            IFNULL(sii.gst_treatment, '') AS gst_treatment,
            sii.qty,
            sii.uom,
            IFNULL(sii.taxable_value, 0) AS taxable_value,
            IFNULL(sii.cgst_amount + sii.sgst_amount + sii.igst_amount, 0) AS total_tax
        FROM `tabSales Invoice` si
        JOIN `tabSales Invoice Item` sii
          ON sii.parent = si.name AND sii.parenttype = 'Sales Invoice'
        WHERE si.posting_date BETWEEN %(from_date)s AND %(to_date)s
          AND si.docstatus = 1
          AND si.company_gstin = %(company_gstin)s
          AND IFNULL(si.billing_address_gstin, '') = ''
          AND NOT (
              IFNULL(si.is_opening, 'No') = 'No'
              AND IFNULL(si.gst_category, '') IN ('Unregistered', 'Overseas')
              AND LEFT(IFNULL(si.place_of_supply, ''), 2) != '96'
          )
          {company_clause}
        ORDER BY category, si.posting_date, si.name, sii.idx
    """, {
        "from_date": from_date,
        "to_date": to_date,
        "company_gstin": company_gstin,
        "company": company,
    }, as_dict=True)

    buckets = {}
    items = []
    for r in rows:
        val_r = round(float(r.taxable_value or 0), 2)
        tax_r = round(float(r.total_tax or 0), 2)
        b = buckets.setdefault(r.category, {
            "category": r.category,
            "gstr1_section": "Excluded / Export",
            "invoices": set(),
            "taxable_amount": 0.0,
            "total_tax": 0.0,
        })
        b["invoices"].add(r.invoice_no)
        b["taxable_amount"] = round(b["taxable_amount"] + val_r, 2)
        b["total_tax"] = round(b["total_tax"] + tax_r, 2)
        items.append({
            "category": r.category,
            "gstr1_section": "Excluded / Export",
            "invoice_no": r.invoice_no,
            "posting_date": str(r.posting_date),
            "customer_name": r.customer_name,
            "place_of_supply": r.place_of_supply or "",
            "item_code": r.item_code or "",
            "item_name": r.item_name or "",
            "gst_treatment": r.gst_treatment or "Unset",
            "qty": round(float(r.qty or 0), 3),
            "uom": r.uom or "",
            "taxable_amount": val_r,
            "total_tax": tax_r,
        })

    recon = [{
        "category": v["category"],
        "gstr1_section": v["gstr1_section"],
        "invoice_count": len(v["invoices"]),
        "taxable_amount": v["taxable_amount"],
        "total_tax": v["total_tax"],
    } for v in buckets.values()]
    return recon, items


def _b2c_exclusion_reason(row, company_gstin):
    """Return 'B2C Large' / 'CDNR-UNREG' if excluded from B2CS by GSTR-1 rules, else None."""
    place = row.place_of_supply or ""
    if not place or not company_gstin or place[:2] == company_gstin[:2]:
        return None
    limit = _b2c_limit(row.posting_date)
    if row.is_return or row.is_debit_note:
        ref_total = row.return_against_invoice_total or abs(float(row.base_grand_total or 0))
        if abs(float(ref_total or 0)) > limit:
            return "CDNR-UNREG (CN on B2CL > ₹1L)"
        return None
    if float(row.grand_total or 0) > limit:
        return "B2C Large (Inter-state > ₹1L)"
    return None


def _build_groups(rows, company_gstin):
    """Return (sorted_groups, reconciliation_list, excluded_items_list)."""
    groups = defaultdict(dict)
    excl = {}
    excluded_items = []

    def _add_excl(key, section, row, taxable, tax):
        val_r = round(float(taxable or 0), 2)
        tax_r = round(float(tax or 0), 2)
        b = excl.setdefault(key, {
            "category": key,
            "gstr1_section": section,
            "invoices": set(),
            "taxable_amount": 0.0,
            "total_tax": 0.0,
        })
        b["invoices"].add(row.invoice_no)
        b["taxable_amount"] = round(b["taxable_amount"] + val_r, 2)
        b["total_tax"] = round(b["total_tax"] + tax_r, 2)
        excluded_items.append({
            "category": key,
            "gstr1_section": section,
            "invoice_no": row.invoice_no,
            "posting_date": str(row.posting_date),
            "customer_name": row.customer_name,
            "place_of_supply": row.place_of_supply or "",
            "item_code": row.item_code or "",
            "item_name": row.item_name or "",
            "gst_treatment": row.gst_treatment or "Unset",
            "qty": round(float(row.qty or 0), 3),
            "uom": row.uom or "",
            "taxable_amount": val_r,
            "total_tax": tax_r,
        })

    for r in rows:
        reason = _b2c_exclusion_reason(r, company_gstin)
        item_tax = float(r.cgst_amount or 0) + float(r.sgst_amount or 0) + float(r.igst_amount or 0)
        if reason:
            section = "CDNR-UNREG" if reason.startswith("CDNR-UNREG") else "B2C Large"
            _add_excl(reason, section, r, r.taxable_value, item_tax)
            continue

        if r.gst_treatment not in ("Taxable", "Zero-Rated"):
            _add_excl(
                f"Non-Taxable Items ({r.gst_treatment or 'Unset'})",
                "Table 8 (Nil/Exempt)",
                r,
                r.taxable_value,
                item_tax,
            )
            continue

        place = r.place_of_supply or "Unknown"
        rate_f = float(r.gst_rate or 0)
        rate = int(rate_f) if rate_f.is_integer() else round(rate_f, 2)
        key = (place, rate)
        inv = groups[key].setdefault(r.invoice_no, {
            "invoice_no": r.invoice_no,
            "posting_date": r.posting_date,
            "customer_name": r.customer_name,
            "place_of_supply": place,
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

    sorted_groups = sorted(groups.items(), key=lambda x: -sum(i["taxable_amount"] for i in x[1].values()))
    reconciliation = [{
        "category": v["category"],
        "gstr1_section": v["gstr1_section"],
        "invoice_count": len(v["invoices"]),
        "taxable_amount": round(v["taxable_amount"], 2),
        "total_tax": round(v["total_tax"], 2),
    } for v in excl.values()]
    return sorted_groups, reconciliation, excluded_items


# ---------------------------------------------------------------------------
# Excel
# ---------------------------------------------------------------------------

_HDR_FILL   = PatternFill("solid", fgColor="1F4E78")
_SUB_FILL   = PatternFill("solid", fgColor="2E75B6")
_ALT_FILL   = PatternFill("solid", fgColor="EBF3FB")
_TOT_FILL   = PatternFill("solid", fgColor="D6E4F0")
_BRK_FILL   = PatternFill("solid", fgColor="F2F6FA")
_CN_FILL    = PatternFill("solid", fgColor="FDF2F2")
_TITLE_FILL = PatternFill("solid", fgColor="DEEAF1")
_thin       = Side(style="thin", color="B8CCE4")
_BD         = Border(left=_thin, right=_thin, top=_thin, bottom=_thin)
_INR        = "#,##0.00;(#,##0.00);0.00"


def _hdr(ws, row, col, val, fill=None):
    c = ws.cell(row=row, column=col, value=val)
    c.fill = fill or _HDR_FILL
    c.font = Font(color="FFFFFF", bold=True, size=10)
    c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    c.border = _BD
    c.protection = Protection(locked=True)


def _cel(ws, row, col, val, bold=False, fill=None, align="left", fmt=None, color=None):
    c = ws.cell(row=row, column=col, value=val)
    c.font = Font(bold=bold, size=10, color=color or "000000")
    c.alignment = Alignment(horizontal=align, vertical="center")
    c.border = _BD
    c.protection = Protection(locked=True)
    if fill:
        c.fill = fill
    if fmt:
        c.number_format = fmt


def _protect(ws):
    ws.sheet_view.showGridLines = False
    ws.protection.sheet = True
    ws.protection.password = SHEET_PW
    ws.protection.enable()


def _build_workbook(payload, company_gstin, from_date, to_date):
    wb = Workbook()
    wb.remove(wb.active)

    _build_summary(wb, payload, company_gstin, from_date, to_date)
    for g in payload["groups"]:
        _build_detail(wb, g)
    if payload.get("excluded_items"):
        _build_excluded_items_sheet(wb, payload["excluded_items"])

    return wb


def _build_summary(wb, payload, company_gstin, from_date, to_date):
    ws = wb.create_sheet("Summary")
    _protect(ws)

    col_w = [5, 22, 18, 9, 10, 17, 9, 15, 17, 11, 14, 14, 14, 17, 17, 12]
    for ci, w in enumerate(col_w, 1):
        ws.column_dimensions[get_column_letter(ci)].width = w

    ws.merge_cells("A1:P1")
    ws["A1"] = f"GSTR-1  B2C(Small) Breakup & Summary — {from_date}  to  {to_date}"
    ws["A1"].font = Font(bold=True, size=14, color="1F4E78")
    ws["A1"].alignment = Alignment(horizontal="center", vertical="center")
    ws["A1"].fill = _TITLE_FILL
    ws.row_dimensions[1].height = 30

    ws.merge_cells("A2:P2")
    ws["A2"] = f"GSTIN: {company_gstin}  |  Source: Live  |  Password to unlock sheets: {SHEET_PW}"
    ws["A2"].font = Font(size=10, color="595959")
    ws["A2"].alignment = Alignment(horizontal="center")
    ws.row_dimensions[3].height = 8

    headers = [
        "#", "Place of Supply", "State", "GST Rate",
        "Invoices", "Invoice Taxable (₹)", "CN", "CN Taxable (₹)",
        "Net Taxable (₹)", "Total Docs",
        "CGST (₹)", "SGST (₹)", "IGST (₹)",
        "Books Tax (₹)", "GSTR-1 Rate Tax (₹)", "Tax Diff (₹)",
    ]
    for ci, h in enumerate(headers, 1):
        _hdr(ws, 4, ci, h)
    ws.row_dimensions[4].height = 28

    groups = payload["groups"]
    for idx, g in enumerate(groups, 1):
        r = 4 + idx
        fill = _ALT_FILL if idx % 2 == 0 else None
        s = g["sales"]
        cn = g["credit_notes"]
        t = g["totals"]
        g1 = g["gstr1_totals"]
        _cel(ws, r, 1, idx, align="center", fill=fill)
        _cel(ws, r, 2, g["place"], fill=fill)
        _cel(ws, r, 3, g["state"], fill=fill)
        _cel(ws, r, 4, f"{g['rate']}%", align="center", fill=fill)
        _cel(ws, r, 5, s["count"], align="center", fill=fill)
        _cel(ws, r, 6, s["taxable_amount"], align="right", fill=fill, fmt=_INR)
        _cel(ws, r, 7, cn["count"], align="center", fill=fill)
        _cel(ws, r, 8, cn["taxable_amount"], align="right", fill=fill, fmt=_INR)
        _cel(ws, r, 9, t["taxable_amount"], align="right", fill=fill, fmt=_INR, bold=True)
        _cel(ws, r, 10, t["count"], align="center", fill=fill)
        _cel(ws, r, 11, t["cgst"], align="right", fill=fill, fmt=_INR)
        _cel(ws, r, 12, t["sgst"], align="right", fill=fill, fmt=_INR)
        _cel(ws, r, 13, t["igst"], align="right", fill=fill, fmt=_INR)
        _cel(ws, r, 14, t["total_tax"], align="right", fill=fill, fmt=_INR, bold=True)
        _cel(ws, r, 15, g1["rate_tax"], align="right", fill=fill, fmt=_INR)
        _cel(ws, r, 16, g1["tax_diff_vs_rate"], align="right", fill=fill, fmt=_INR)

    tr = 4 + len(groups) + 1
    ws.merge_cells(f"A{tr}:D{tr}")
    c = ws.cell(row=tr, column=1, value="GRAND TOTAL")
    c.font = Font(bold=True, size=10, color="1F4E78")
    c.alignment = Alignment(horizontal="right", vertical="center")
    c.fill = _TOT_FILL
    c.border = _BD

    start_r = 5
    end_r = tr - 1
    for ci in range(5, 17):
        col_ltr = get_column_letter(ci)
        formula = f"=SUM({col_ltr}{start_r}:{col_ltr}{end_r})" if groups else 0
        is_count = ci in (5, 7, 10)
        _cel(
            ws, tr, ci, formula, bold=True, fill=_TOT_FILL,
            align="center" if is_count else "right",
            fmt=None if is_count else _INR,
        )

    # --- Breakup Summary block below GRAND TOTAL ---
    br = tr + 2
    ws.merge_cells(f"B{br}:I{br}")
    ws.cell(row=br, column=2, value="BREAKUP SUMMARY (Sales Invoices vs Credit Notes & GSTR-1 Check)").font = Font(bold=True, size=11, color="1F4E78")
    br += 1
    for ci, h in enumerate(["Category", "Docs", "Taxable (₹)", "CGST (₹)", "SGST (₹)", "IGST (₹)", "Total Tax (₹)", "Incl. Tax (₹)"], 2):
        _hdr(ws, br, ci, h, fill=_SUB_FILL)

    st = payload["sales_totals"]
    ct = payload["cn_totals"]
    gt = payload["grand_totals"]
    brk_rows = [
        ("Sales Invoices (Regular / POS)", st, _BRK_FILL, False),
        ("Less: Credit Notes (CN / POS-CN)", ct, _CN_FILL, False),
        ("Net B2CS Total (Row Sum)", gt, _TOT_FILL, True),
    ]
    for offset, (lbl, b, fl, is_b) in enumerate(brk_rows, 1):
        rr = br + offset
        _cel(ws, rr, 2, lbl, bold=is_b, fill=fl)
        _cel(ws, rr, 3, b["count"], bold=is_b, fill=fl, align="center")
        _cel(ws, rr, 4, b["taxable_amount"], bold=is_b, fill=fl, align="right", fmt=_INR)
        _cel(ws, rr, 5, b["cgst"], bold=is_b, fill=fl, align="right", fmt=_INR)
        _cel(ws, rr, 6, b["sgst"], bold=is_b, fill=fl, align="right", fmt=_INR)
        _cel(ws, rr, 7, b["igst"], bold=is_b, fill=fl, align="right", fmt=_INR)
        _cel(ws, rr, 8, b["total_tax"], bold=is_b, fill=fl, align="right", fmt=_INR)
        _cel(ws, rr, 9, b["invoice_total"], bold=is_b, fill=fl, align="right", fmt=_INR)

    rr = br + len(brk_rows) + 1
    _cel(ws, rr, 2, "GSTR-1 Check (Unrounded Sum & Rate Tax)", bold=True, fill=_ALT_FILL)
    _cel(ws, rr, 3, gt["unique_invoice_count"], bold=True, fill=_ALT_FILL, align="center")
    _cel(ws, rr, 4, gt["gstr1_taxable_amount"], bold=True, fill=_ALT_FILL, align="right", fmt=_INR)
    _cel(ws, rr, 5, f"Tax Diff: {gt['tax_diff_vs_rate']:+.2f}", fill=_ALT_FILL, align="right")
    _cel(ws, rr, 6, f"Taxable Diff: {gt['rounding_diff_taxable']:+.2f}", fill=_ALT_FILL, align="right")
    _cel(ws, rr, 7, "", fill=_ALT_FILL)
    _cel(ws, rr, 8, gt["gstr1_rate_tax"], bold=True, fill=_ALT_FILL, align="right", fmt=_INR)
    _cel(ws, rr, 9, round(gt["gstr1_taxable_amount"] + gt["gstr1_rate_tax"], 2), bold=True, fill=_ALT_FILL, align="right", fmt=_INR)

    recon = payload.get("reconciliation") or []
    if recon:
        er = rr + 2
        ws.merge_cells(f"B{er}:F{er}")
        ws.cell(row=er, column=2, value="EXCLUDED FROM B2CS (Reconciliation Breakdown)").font = Font(bold=True, size=11, color="1F4E78")
        er += 1
        for ci, h in enumerate(["Category", "GSTR-1 Section", "Docs", "Taxable / Value (₹)", "Tax (₹)"], 2):
            _hdr(ws, er, ci, h, fill=_SUB_FILL)
        for idx, item in enumerate(recon, 1):
            ir = er + idx
            fl = _ALT_FILL if idx % 2 == 0 else None
            _cel(ws, ir, 2, item["category"], fill=fl)
            _cel(ws, ir, 3, item["gstr1_section"], fill=fl, align="center")
            _cel(ws, ir, 4, item["invoice_count"], fill=fl, align="center")
            _cel(ws, ir, 5, item["taxable_amount"], fill=fl, align="right", fmt=_INR)
            _cel(ws, ir, 6, item["total_tax"], fill=fl, align="right", fmt=_INR)


def _build_detail(wb, g):
    raw_title = f"{g['state_abbr']}-{g['rate']}%"
    safe_title = re.sub(r"[\\/*?:\[\]]", "", raw_title)[:31] or "Detail"
    ws = wb.create_sheet(safe_title)
    _protect(ws)

    col_w = [5, 20, 12, 36, 10, 16, 13, 13, 13, 14]
    for ci, w in enumerate(col_w, 1):
        ws.column_dimensions[get_column_letter(ci)].width = w

    ws.merge_cells("A1:J1")
    ws["A1"] = f"B2CS — {g['place']}  |  GST {g['rate']}%"
    ws["A1"].font = Font(bold=True, size=12, color="1F4E78")
    ws["A1"].alignment = Alignment(horizontal="center", vertical="center")
    ws["A1"].fill = _TITLE_FILL
    ws.row_dimensions[1].height = 24
    ws.row_dimensions[2].height = 8

    for ci, h in enumerate(["#", "Invoice No", "Date", "Customer", "Type",
                             "Taxable Value", "CGST", "SGST", "IGST", "Total Tax"], 1):
        _hdr(ws, 3, ci, h, fill=_SUB_FILL)
    ws.row_dimensions[3].height = 20

    inv_list = g["invoices"]
    for ri, inv in enumerate(inv_list, 1):
        r = ri + 3
        fill = _CN_FILL if inv["is_return"] else (_ALT_FILL if ri % 2 == 0 else None)
        _cel(ws, r, 1, ri, align="center", fill=fill)
        _cel(ws, r, 2, inv["invoice_no"], fill=fill)
        _cel(ws, r, 3, inv["posting_date"], fill=fill)
        _cel(ws, r, 4, inv["customer_name"], fill=fill)
        _cel(ws, r, 5, inv["invoice_type"], align="center", fill=fill)
        _cel(ws, r, 6, inv["taxable_amount"], align="right", fill=fill, fmt=_INR)
        _cel(ws, r, 7, inv["cgst"], align="right", fill=fill, fmt=_INR)
        _cel(ws, r, 8, inv["sgst"], align="right", fill=fill, fmt=_INR)
        _cel(ws, r, 9, inv["igst"], align="right", fill=fill, fmt=_INR)
        _cel(ws, r, 10, inv["total_tax"], align="right", fill=fill, fmt=_INR)

    last_row = len(inv_list) + 3
    s = g["sales"]
    cn = g["credit_notes"]
    g1 = g["gstr1_totals"]

    # Row: Sales Invoices Subtotal
    r_sales = last_row + 1
    ws.merge_cells(f"A{r_sales}:E{r_sales}")
    c = ws.cell(row=r_sales, column=1, value=f"Invoices Subtotal ({s['count']} Regular / POS)")
    c.font = Font(bold=True, size=10, color="1F4E78")
    c.alignment = Alignment(horizontal="right", vertical="center")
    c.fill = _BRK_FILL
    c.border = _BD
    for ci, k in [(6, "taxable_amount"), (7, "cgst"), (8, "sgst"), (9, "igst"), (10, "total_tax")]:
        _cel(ws, r_sales, ci, s[k], bold=True, fill=_BRK_FILL, align="right", fmt=_INR)

    # Row: Credit Notes Subtotal
    r_cn = last_row + 2
    ws.merge_cells(f"A{r_cn}:E{r_cn}")
    c = ws.cell(row=r_cn, column=1, value=f"Less: Credit Notes ({cn['count']} CN / POS-CN)")
    c.font = Font(bold=True, size=10, color="991B1B")
    c.alignment = Alignment(horizontal="right", vertical="center")
    c.fill = _CN_FILL
    c.border = _BD
    for ci, k in [(6, "taxable_amount"), (7, "cgst"), (8, "sgst"), (9, "igst"), (10, "total_tax")]:
        _cel(ws, r_cn, ci, cn[k], bold=True, fill=_CN_FILL, align="right", fmt=_INR, color="991B1B")

    # Row: Net Total (live SUM formula over invoice rows 4..last_row)
    r_tot = last_row + 3
    ws.merge_cells(f"A{r_tot}:E{r_tot}")
    c = ws.cell(row=r_tot, column=1, value=f"NET B2CS TOTAL ({len(inv_list)} Docs)")
    c.font = Font(bold=True, size=10, color="1F4E78")
    c.alignment = Alignment(horizontal="right", vertical="center")
    c.fill = _TOT_FILL
    c.border = _BD
    for ci in range(6, 11):
        col_ltr = get_column_letter(ci)
        formula = f"=SUM({col_ltr}4:{col_ltr}{last_row})" if inv_list else 0
        _cel(ws, r_tot, ci, formula, bold=True, fill=_TOT_FILL, align="right", fmt=_INR)

    if abs(g1["rounding_diff_taxable"]) >= 0.01 or abs(g1["tax_diff_vs_rate"]) >= 0.01:
        r_g1 = last_row + 4
        ws.merge_cells(f"A{r_g1}:E{r_g1}")
        c = ws.cell(row=r_g1, column=1, value=f"GSTR-1 Unrounded Check (Taxable Diff: {g1['rounding_diff_taxable']:+.2f} | Rate Tax Diff: {g1['tax_diff_vs_rate']:+.2f})")
        c.font = Font(italic=True, size=9, color="4B5563")
        c.alignment = Alignment(horizontal="right", vertical="center")
        c.fill = _ALT_FILL
        c.border = _BD
        _cel(ws, r_g1, 6, g1["taxable_amount"], fill=_ALT_FILL, align="right", fmt=_INR)
        _cel(ws, r_g1, 7, "", fill=_ALT_FILL)
        _cel(ws, r_g1, 8, "", fill=_ALT_FILL)
        _cel(ws, r_g1, 9, "", fill=_ALT_FILL)
        _cel(ws, r_g1, 10, g1["rate_tax"], fill=_ALT_FILL, align="right", fmt=_INR)


def _build_excluded_items_sheet(wb, excluded_items):
    ws = wb.create_sheet("Excluded Items")
    _protect(ws)

    col_w = [5, 28, 18, 20, 12, 28, 20, 22, 28, 14, 10, 8, 16, 14]
    for ci, w in enumerate(col_w, 1):
        ws.column_dimensions[get_column_letter(ci)].width = w

    ws.merge_cells("A1:N1")
    ws["A1"] = "Excluded / Non-Taxable Invoices & Items (Reconciliation Detail)"
    ws["A1"].font = Font(bold=True, size=12, color="1F4E78")
    ws["A1"].alignment = Alignment(horizontal="center", vertical="center")
    ws["A1"].fill = _TITLE_FILL
    ws.row_dimensions[1].height = 24
    ws.row_dimensions[2].height = 8

    headers = [
        "#", "Category", "GSTR-1 Table", "Invoice No", "Date", "Customer",
        "Place of Supply", "Item Code", "Item Name", "GST Treatment",
        "Qty", "UOM", "Value / Taxable", "Tax",
    ]
    for ci, h in enumerate(headers, 1):
        _hdr(ws, 3, ci, h, fill=_SUB_FILL)
    ws.row_dimensions[3].height = 22

    for ri, it in enumerate(excluded_items, 1):
        r = ri + 3
        fill = _ALT_FILL if ri % 2 == 0 else None
        _cel(ws, r, 1, ri, align="center", fill=fill)
        _cel(ws, r, 2, it["category"], fill=fill)
        _cel(ws, r, 3, it["gstr1_section"], align="center", fill=fill)
        _cel(ws, r, 4, it["invoice_no"], fill=fill)
        _cel(ws, r, 5, it["posting_date"], fill=fill)
        _cel(ws, r, 6, it["customer_name"], fill=fill)
        _cel(ws, r, 7, it["place_of_supply"], fill=fill)
        _cel(ws, r, 8, it["item_code"], fill=fill)
        _cel(ws, r, 9, it["item_name"], fill=fill)
        _cel(ws, r, 10, it["gst_treatment"], align="center", fill=fill)
        _cel(ws, r, 11, it["qty"], align="right", fill=fill)
        _cel(ws, r, 12, it["uom"], align="center", fill=fill)
        _cel(ws, r, 13, it["taxable_amount"], align="right", fill=fill, fmt=_INR)
        _cel(ws, r, 14, it["total_tax"], align="right", fill=fill, fmt=_INR)

    last_row = len(excluded_items) + 3
    tr = last_row + 1
    distinct_invs = len({x["invoice_no"] for x in excluded_items})
    ws.merge_cells(f"A{tr}:J{tr}")
    c = ws.cell(row=tr, column=1, value=f"TOTAL ({distinct_invs} invoices · {len(excluded_items)} item rows)")
    c.font = Font(bold=True, size=10, color="1F4E78")
    c.alignment = Alignment(horizontal="right", vertical="center")
    c.fill = _TOT_FILL
    c.border = _BD
    _cel(ws, tr, 11, f"=SUM(K4:K{last_row})" if excluded_items else 0, bold=True, fill=_TOT_FILL, align="right")
    _cel(ws, tr, 12, "", fill=_TOT_FILL)
    _cel(ws, tr, 13, f"=SUM(M4:M{last_row})" if excluded_items else 0, bold=True, fill=_TOT_FILL, align="right", fmt=_INR)
    _cel(ws, tr, 14, f"=SUM(N4:N{last_row})" if excluded_items else 0, bold=True, fill=_TOT_FILL, align="right", fmt=_INR)
