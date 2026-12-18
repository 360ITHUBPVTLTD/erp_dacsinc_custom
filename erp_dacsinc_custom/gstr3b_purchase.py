"""GSTR-3B Purchase Detail: every purchase document behind the inward rows of a GSTR-3B (3.1(d), 4 and 5),
document by document, for the report "GSTR-3B Purchase Detail", its full Excel workbook and the
"Purchase Detail" buttons on the GSTR 3B Report form (docs/gstr3b-purchase.md).

The rules are India Compliance's own (doctype/gstr_3b_report/gstr_3b_report.py and its IneligibleITC),
applied per document, so each section's total equals the GSTR 3B Report form for the same Company GSTIN,
Year and Month or Quarter. India Compliance itself is not changed.
"""

import base64
import io
import json
import re
from collections import OrderedDict, defaultdict

import frappe
from frappe import _
from frappe.utils import cint, cstr, flt, get_first_day, get_last_day, getdate

ALLOWED_ROLES = {"System Manager", "Accounts Manager", "Admin"}
PERIODS = ("Apr - Jun", "Jul - Sep", "Oct - Dec", "Jan - Mar", "January", "February", "March", "April", "May",
           "June", "July", "August", "September", "October", "November", "December")

POS_RULES = "ITC restricted due to PoS rules"
SEC_17_5 = "Ineligible As Per Section 17(5)"
RULES_42_43 = "As per rules 42 & 43 of CGST Rules"
TAX_KEYS = ("iamt", "camt", "samt", "csamt")
GST_TAX_TYPE_MAP = {"sgst": "samt", "cgst": "camt", "igst": "iamt", "cess": "csamt", "cess_non_advol": "csamt"}

# The inward rows of the GSTR-3B form, in form order: key, label, where the form keeps it (json_output).
SECTIONS = OrderedDict([
	("3.1(d)", (_("3.1(d) Inward supplies liable to reverse charge"), ("sup_details", "isup_rev"))),
	("4A1", (_("4(A)(1) Import of goods"), ("itc_elg", "itc_avl", "IMPG"))),
	("4A2", (_("4(A)(2) Import of services"), ("itc_elg", "itc_avl", "IMPS"))),
	("4A3", (_("4(A)(3) Inward supplies liable to reverse charge"), ("itc_elg", "itc_avl", "ISRC"))),
	("4A4", (_("4(A)(4) Inward supplies from ISD"), ("itc_elg", "itc_avl", "ISD"))),
	("4A5", (_("4(A)(5) All other ITC"), ("itc_elg", "itc_avl", "OTH"))),
	("4B1", (_("4(B)(1) ITC reversed: rules 38, 42, 43 / section 17(5)"), ("itc_elg", "itc_rev", "RUL"))),
	("4B2", (_("4(B)(2) ITC reversed: others"), ("itc_elg", "itc_rev", "OTH"))),
	("4C", (_("4(C) Net ITC available (A − B)"), ("itc_elg", "itc_net"))),
	("4D1", (_("4(D)(1) ITC reclaimed (reversed earlier)"), ("itc_elg", "itc_inelg", "RUL"))),
	("4D2", (_("4(D)(2) Ineligible ITC: PoS rules"), ("itc_elg", "itc_inelg", "OTH"))),
	("5GST", (_("5 Nil rated / exempt / composition inward supplies"), ("inward_sup", "isup_details", "GST"))),
	("5NONGST", (_("5 Non-GST inward supplies"), ("inward_sup", "isup_details", "NONGST"))),
])
ITC_CLASS_SECTION = {"Import Of Goods": "4A1", "Import Of Service": "4A2", "ITC on Reverse Charge": "4A3",
                     "Input Service Distributor": "4A4", "All Other ITC": "4A5"}
SECTION_SHORT = {"3.1(d)": "3.1(d)", "4A1": "4(A)(1)", "4A2": "4(A)(2)", "4A3": "4(A)(3)", "4A4": "4(A)(4)",
                 "4A5": "4(A)(5)", "4B1": "4(B)(1)", "4B2": "4(B)(2)", "4D1": "4(D)(1)", "4D2": "4(D)(2)",
                 "5GST": "5 Nil/Exempt", "5NONGST": "5 Non-GST"}


# ---------------------------------------------------------------------------------------------------
# Whitelisted
# ---------------------------------------------------------------------------------------------------

@frappe.whitelist()
def get_purchase_detail(company, company_gstin, year, month_or_quarter):
	"""Everything the page shows for one GSTIN and period; its Supplier / Category / Rate / Document filters
	work on this in the browser."""
	_check_access()
	return build(company, company_gstin, year, month_or_quarter)


@frappe.whitelist()
def get_purchase_detail_excel(company, company_gstin, year, month_or_quarter, supplier=None, category=None,
                              rate=None, document=None):
	"""{"b64": <xlsx>, "filename": …} for a client-side download — the page's filters applied, except to the
	GSTR-3B Figures sheet, which is always the whole period (what is filed)."""
	_check_access()
	data = apply_filters(build(company, company_gstin, year, month_or_quarter),
	                     frappe._dict(supplier=supplier, category=category, rate=rate, document=document))
	wb = _workbook(data)
	from erp_dacsinc_custom.export_letter_head import add_to_workbook, period_line
	add_to_workbook(wb, _("GSTR-3B Purchase Detail — {0}").format(company_gstin),
	                [period_line(data["from_date"], data["to_date"])], company=company)
	buf = io.BytesIO()
	wb.save(buf)
	period = month_or_quarter.replace(" ", "")
	return {"b64": base64.b64encode(buf.getvalue()).decode(),
	        "filename": f"GSTR3B_Purchase_{period}_{year}_{company_gstin}.xlsx"}


@frappe.whitelist()
def get_company_gstins(company):
	"""The company's GSTINs for the page's Company GSTIN box — India Compliance's get_gstin_list without its Company
	read check (the custom Admin role can't read Company), behind this page's own access check."""
	_check_access()
	gstins = frappe.get_all("Address", filters={"link_doctype": "Company", "link_name": company, "gstin": ("is", "set")},
	                        pluck="gstin", distinct=True)
	default = frappe.db.get_value("Company", company, "gstin")
	if default and default not in gstins:
		gstins.insert(0, default)
	return gstins


def _check_access():
	if not ALLOWED_ROLES.intersection(frappe.get_roles()) or not frappe.has_permission("Purchase Invoice", "read"):
		frappe.throw(_("Not permitted"), frappe.PermissionError)


# ---------------------------------------------------------------------------------------------------
# Build
# ---------------------------------------------------------------------------------------------------

def period_dates(year, month_or_quarter):
	"""First and last day exactly as the GSTR 3B Report works them out (india_compliance get_period)."""
	from india_compliance.gst_india.utils import get_period

	if month_or_quarter not in PERIODS:
		frappe.throw(_("Choose a month or quarter"))
	months = get_period(month_or_quarter)
	return (get_first_day(f"{cint(year)}-{months[0]}-01"), get_last_day(f"{cint(year)}-{months[1]}-01"), months)


def build(company, company_gstin, year, month_or_quarter):
	if not (company and company_gstin and cint(year)):
		frappe.throw(_("Company, Company GSTIN and Year are needed"))
	from_date, to_date, months = period_dates(year, month_or_quarter)
	ctx = frappe._dict(company=company, gstin=company_gstin, year=cint(year), months=months,
	                   from_date=from_date, to_date=to_date, state=_state_of(company_gstin))

	period_pis = _period_purchase_invoices(ctx)
	base = OrderedDict((n, p) for n, p in period_pis.items() if _in_base(p, ctx))
	items = _items(list(base))
	# supplier address → GST state, as the form's get_address_state_map (only the addresses needed)
	ctx.address_states = _address_states([p.supplier_address for p in base.values()])
	in_gstin = [n for n, p in period_pis.items() if p.company_gstin == ctx.gstin and p.is_opening == "No"]
	inel_17_5 = _ineligible(ctx, SEC_17_5)
	inel_pos = _ineligible(ctx, POS_RULES)

	invoices = []
	for name, p in base.items():
		invoices.append(_invoice_row(p, items.get(name, []), ctx, inel_17_5.get(name), inel_pos.get(name)))
	# 17(5) / PoS amounts of invoices outside the base set (IneligibleITC doesn't skip own-GSTIN suppliers)
	for name in in_gstin:
		if name not in base and (inel_17_5.get(name) or inel_pos.get(name)):
			p = period_pis[name]
			invoices.append(_invoice_row(p, [], ctx, inel_17_5.get(name), inel_pos.get(name), outside_base=True))

	others = _journal_entries(ctx) + _bills_of_entry(ctx)
	excluded = _excluded(period_pis, base, invoices, ctx)
	summary = summarise(invoices, others)
	saved = _saved_form(ctx, month_or_quarter)

	invoices.sort(key=lambda r: (r.posting_date, r.name))
	by_name = {r.name: r for r in invoices}
	for name, p in base.items():
		by_name[name].category = _category(p)
	rate_rows = _rate_rows(base, items, by_name)
	return {
		"company": company, "company_gstin": company_gstin, "year": cint(year), "month_or_quarter": month_or_quarter,
		"from_date": str(from_date), "to_date": str(to_date),
		"summary": summary, "invoices": invoices, "items": _item_rows(base, items, by_name),
		"rate_rows": rate_rows, "checks": _checks(base, items, by_name),
		"others": others, "excluded": excluded,
		"saved_form": saved, "categories": CATEGORIES,
		"form": gstr3b_form(company, company_gstin, year, month_or_quarter),
		"outward": outward(ctx),
		"itc_rows": itc_rows(invoices, others),
		"itc_labels": ITC_LABELS,
	}


def gstr3b_form(company, company_gstin, year, month_or_quarter):
	"""The whole GSTR-3B form (3.1, 3.1.1, 3.2, 4, 5), exactly as India Compliance works it out when a GSTR 3B
	Report is saved — its own get_data(), run in memory for this GSTIN and period; nothing is saved.
	None without Sales Invoice read (3.1 / 3.2 are sales); {"error": …} if India Compliance fails."""
	if not frappe.has_permission("Sales Invoice", "read"):
		return None
	from india_compliance.gst_india.constants import STATE_NUMBERS

	doc = frappe.new_doc("GSTR 3B Report")
	doc.update({"company": company, "company_gstin": company_gstin, "year": cstr(cint(year)),
	            "month_or_quarter": month_or_quarter, "enqueue_report": 0})
	# a name no saved report has: get_data() ends with a realtime "rebuilt" event for doc.name — with no name it
	# goes to the whole site and reloads every open GSTR 3B Report form
	doc.name = "gstr3b-purchase-preview-" + frappe.generate_hash(length=10)
	try:
		doc.get_data()
	except Exception as e:
		if isinstance(e, frappe.ValidationError):
			frappe.clear_last_message()
		return {"error": cstr(e) or e.__class__.__name__}
	d = doc.report_dict
	names = {v: k for k, v in STATE_NUMBERS.items()}
	for rows in (d.get("inter_sup") or {}).values():
		for r in rows:
			code = cstr(r.get("pos"))[:2]
			r["pos_label"] = f"{code}-{names[code]}" if code in names else cstr(r.get("pos"))
	missing = [{"doctype": "Sales Invoice" if frappe.db.exists("Sales Invoice", n) else "Purchase Invoice", "name": n}
	           for n in cstr(doc.missing_field_invoices).split(",") if n]
	return {"ret_period": d.get("ret_period"), "sections": _form_sections(d), "missing": missing,
	        "outward_totals": _outward_form_totals(d), "inward_totals": _inward_figures(d)}


def _form_sections(d):
	"""The GSTR-3B form as tables, in the order and wording of the return (India Compliance's "View Form"), for the
	page and the Excel alike. A cell is a number, text, or None = greyed (not asked on the form). "key" ties a
	purchase row to this page's sections (its documents)."""
	sd, itc = d.get("sup_details") or {}, d.get("itc_elg") or {}
	eco = d.get("eco_dtls") or {}
	t5 = lambda s: [flt((s or {}).get(k), 2) for k in ("txval", "iamt", "camt", "samt", "csamt")]
	t4 = lambda s: [flt((s or {}).get(k), 2) for k in TAX_KEYS]
	by_ty = lambda rows, ty: next((x for x in (rows or []) if x.get("ty") == ty), {})
	txval_only = lambda s: [flt((s or {}).get("txval"), 2), None, None, None, None]
	blank4 = ["", "", "", ""]

	inter = []
	for key, label in (("unreg_details", _("Supplies made to Unregistered Persons")),
	                   ("comp_details", _("Supplies made to Composition Taxable Persons")),
	                   ("uin_details", _("Supplies made to UIN holders"))):
		rows = [x for x in ((d.get("inter_sup") or {}).get(key) or []) if x]
		if not rows:
			inter.append({"label": label, "cells": ["", "", ""]})
		for n, x in enumerate(rows):
			inter.append({"label": label if n == 0 else "", "cells": [x.get("pos_label") or x.get("pos"), flt(x.get("txval"), 2), flt(x.get("iamt"), 2)],
			              "key": "3.2"})

	return [
		{"no": "3.1", "title": _("Details of Outward Supplies and inward supplies liable to reverse charge"),
		 "headers": [_("Nature of Supplies"), _("Total Taxable Value"), _("Integrated Tax"), _("Central Tax"), _("State/UT Tax"), _("Cess")],
		 "rows": [
			 {"label": _("(a) Outward taxable supplies (other than zero rated, nil rated and exempted)"), "cells": t5(sd.get("osup_det")), "key": "3.1(a)"},
			 {"label": _("(b) Outward taxable supplies (zero rated)"),
			  "cells": [flt(sd.get("osup_zero", {}).get("txval"), 2), flt(sd.get("osup_zero", {}).get("iamt"), 2), None, None,
			            flt(sd.get("osup_zero", {}).get("csamt"), 2)], "key": "3.1(b)"},
			 {"label": _("(c) Other outward supplies (Nil rated, exempted)"), "cells": txval_only(sd.get("osup_nil_exmp")), "key": "3.1(c)"},
			 {"label": _("(d) Inward supplies (liable to reverse charge)"), "cells": t5(sd.get("isup_rev")), "key": "3.1(d)"},
			 {"label": _("(e) Non-GST outward supplies"), "cells": txval_only(sd.get("osup_nongst")), "key": "3.1(e)"},
		 ]},
		{"no": "3.1.1", "title": _("Supplies notified under section 9(5) of the CGST Act, 2017"),
		 "headers": [_("Description"), _("Total Taxable Value"), _("Integrated Tax"), _("Central Tax"), _("State/UT Tax"), _("Cess")],
		 "rows": [
			 {"label": _("(i) Taxable supplies on which electronic commerce operator pays tax u/s 9(5) (to be furnished by the electronic commerce operator)"),
			  "cells": t5(eco.get("eco_sup"))},
			 {"label": _("(ii) Taxable supplies made by registered person through electronic commerce operator, on which electronic commerce operator is required to pay tax u/s 9(5) (to be furnished by the registered person making the supplies)"),
			  "cells": txval_only(eco.get("eco_reg_sup")), "key": "3.1.1(ii)"},
		 ]},
		{"no": "3.2", "title": _("Of the supplies shown in 3.1 (a) above, details of inter-State supplies made to unregistered persons, composition taxable persons and UIN holders"),
		 "headers": ["", _("Place of Supply (State/UT)"), _("Total Taxable Value"), _("Amount of Integrated Tax")],
		 "rows": inter},
		{"no": "4", "title": _("Eligible ITC"),
		 "headers": [_("Details"), _("Integrated Tax"), _("Central Tax"), _("State/UT Tax"), _("Cess")],
		 "rows": [
			 {"label": _("(A) ITC Available (whether in full or part)"), "cells": blank4, "head": 1},
			 {"label": _("(1) Import of goods"), "cells": t4(by_ty(itc.get("itc_avl"), "IMPG")), "key": "4A1", "indent": 1},
			 {"label": _("(2) Import of services"), "cells": t4(by_ty(itc.get("itc_avl"), "IMPS")), "key": "4A2", "indent": 1},
			 {"label": _("(3) Inward supplies liable to reverse charge (other than 1 & 2 above)"), "cells": t4(by_ty(itc.get("itc_avl"), "ISRC")), "key": "4A3", "indent": 1},
			 {"label": _("(4) Inward supplies from ISD"), "cells": t4(by_ty(itc.get("itc_avl"), "ISD")), "key": "4A4", "indent": 1},
			 {"label": _("(5) All other ITC"), "cells": t4(by_ty(itc.get("itc_avl"), "OTH")), "key": "4A5", "indent": 1},
			 {"label": _("(B) ITC Reversed"), "cells": blank4, "head": 1},
			 {"label": _("(1) As per rules 38, 42 & 43 of CGST Rules and section 17(5)"), "cells": t4(by_ty(itc.get("itc_rev"), "RUL")), "key": "4B1", "indent": 1},
			 {"label": _("(2) Others"), "cells": t4(by_ty(itc.get("itc_rev"), "OTH")), "key": "4B2", "indent": 1},
			 {"label": _("(C) Net ITC Available (A) - (B)"), "cells": t4(itc.get("itc_net")), "key": "4C", "total": 1},
			 {"label": _("(D) Other Details"), "cells": blank4, "head": 1},
			 {"label": _("(1) ITC reclaimed which was reversed under Table 4(B)(2) in earlier tax period"), "cells": t4(by_ty(itc.get("itc_inelg"), "RUL")), "key": "4D1", "indent": 1},
			 {"label": _("(2) Ineligible ITC under section 16(4) & ITC restricted due to PoS rules"), "cells": t4(by_ty(itc.get("itc_inelg"), "OTH")), "key": "4D2", "indent": 1},
		 ]},
		{"no": "5", "title": _("Values of exempt, nil-rated and non-GST inward supplies"),
		 "headers": [_("Nature of Supplies"), _("Inter-State Supplies"), _("Intra-State Supplies")],
		 "rows": [
			 {"label": _("From a supplier under composition scheme, Exempt and Nil rated supply"),
			  "cells": [flt(by_ty((d.get("inward_sup") or {}).get("isup_details"), "GST").get(k), 2) for k in ("inter", "intra")], "key": "5GST"},
			 {"label": _("Non GST supply"),
			  "cells": [flt(by_ty((d.get("inward_sup") or {}).get("isup_details"), "NONGST").get(k), 2) for k in ("inter", "intra")], "key": "5NONGST"},
		 ]},
	]


# ---------------------------------------------------------------------------------------------------
# Outward supplies (3.1 (a) (b) (c) (e), 3.1.1 (ii), 3.2): every Sales Invoice / Credit Note / POS day-close
# invoice and advance behind them — India Compliance's set_outward_taxable_supplies and
# set_advances_received_or_adjusted, one row per document × GST treatment × rate
# ---------------------------------------------------------------------------------------------------

OUT_SECTIONS = OrderedDict([
	("3.1(a)", _("3.1(a) Sales with GST")),
	("3.1(b)", _("3.1(b) Export / SEZ sales (zero rated)")),
	("3.1(c)", _("3.1(c) Sales with no GST (nil rated / exempt)")),
	("3.1(e)", _("3.1(e) Non-GST sales")),
	("3.1.1(ii)", _("3.1.1(ii) Sales through e-commerce operator")),
])
OUT_FORM_KEY = {"3.1(a)": ("sup_details", "osup_det"), "3.1(b)": ("sup_details", "osup_zero"),
                "3.1(c)": ("sup_details", "osup_nil_exmp"), "3.1(e)": ("sup_details", "osup_nongst"),
                "3.1.1(ii)": ("eco_dtls", "eco_reg_sup")}
TREATMENT_SECTION = {"Taxable": "3.1(a)", "Zero-Rated": "3.1(b)", "Nil-Rated": "3.1(c)", "Exempted": "3.1(c)",
                     "Non-GST": "3.1(e)"}
# the form only asks these columns per row (3.1(c) / (e) / 3.1.1(ii): taxable value only)
OUT_TAX_COLS = {"3.1(a)": TAX_KEYS, "3.1(b)": ("iamt", "csamt"), "3.1(c)": (), "3.1(e)": (), "3.1.1(ii)": ()}
INTER_32 = ("Unregistered", "Registered Composition", "UIN Holders")


def _outward_form_totals(d):
	out = {}
	for key, (a, b) in OUT_FORM_KEY.items():
		x = (d.get(a) or {}).get(b) or {}
		out[key] = {k: flt(x.get(k), 2) for k in ("txval",) + TAX_KEYS}
	t32 = {"txval": 0.0, "iamt": 0.0}
	for rows in (d.get("inter_sup") or {}).values():
		for x in rows or []:
			t32["txval"] += flt(x.get("txval"))
			t32["iamt"] += flt(x.get("iamt"))
	out["3.2"] = {k: flt(v, 2) for k, v in t32.items()}
	return out


def _out_doc_type(inv):
	if inv.is_return:
		return _("Credit Note")
	if inv.is_debit_note:
		return _("Debit Note")
	if inv.is_consolidated:
		return _("POS Day-Close")
	if inv.is_pos:
		return _("POS Invoice")
	return _("Invoice")


def outward(ctx):
	"""Every document behind the outward rows, with the same selection and arithmetic as the GSTR 3B Report:
	submitted Sales Invoices of the period, this company GSTIN, not opening, customer GSTIN not our own; the line's
	GST treatment picks the row; reverse-charge invoices give taxable value only; inter-State taxable supplies to
	unregistered / composition / UIN customers are also 3.2; advances received (+) and adjusted (−) are 3.1(a)."""
	if not frappe.has_permission("Sales Invoice", "read"):
		return None
	from india_compliance.gst_india.overrides.transaction import is_inter_state_supply

	invs = frappe.db.sql("""
		SELECT name, posting_date, customer, customer_name, billing_address_gstin, gst_category, place_of_supply,
		       IFNULL(is_reverse_charge, 0) AS is_reverse_charge, IFNULL(ecommerce_gstin, '') AS ecommerce_gstin,
		       IFNULL(is_return, 0) AS is_return, IFNULL(is_debit_note, 0) AS is_debit_note, return_against,
		       IFNULL(is_pos, 0) AS is_pos, IFNULL(is_consolidated, 0) AS is_consolidated, pos_profile,
		       IFNULL(irn, '') AS irn,
		       IF(IFNULL(rounded_total, 0) = 0, grand_total, rounded_total) AS invoice_total
		FROM `tabSales Invoice`
		WHERE docstatus = 1 AND posting_date BETWEEN %(f)s AND %(t)s AND company = %(c)s AND company_gstin = %(g)s
		  AND is_opening = 'No' AND company_gstin != IFNULL(billing_address_gstin, '')
		ORDER BY posting_date, name
	""", {"f": ctx.from_date, "t": ctx.to_date, "c": ctx.company, "g": ctx.gstin}, as_dict=True)
	by_name = {i.name: i for i in invs}
	lines = frappe.db.sql("""
		SELECT parent, IFNULL(gst_treatment, '') AS gst_treatment,
		       ROUND(IFNULL(cgst_rate, 0) + IFNULL(sgst_rate, 0) + IFNULL(igst_rate, 0), 3) AS rate,
		       SUM(taxable_value) AS txval, SUM(igst_amount) AS iamt, SUM(cgst_amount) AS camt, SUM(sgst_amount) AS samt,
		       SUM(IFNULL(cess_amount, 0) + IFNULL(cess_non_advol_amount, 0)) AS csamt, COUNT(*) AS line_count,
		       SUM(qty) AS qty, GROUP_CONCAT(DISTINCT gst_hsn_code ORDER BY gst_hsn_code SEPARATOR ', ') AS hsn
		FROM `tabSales Invoice Item`
		WHERE parent IN %(names)s
		GROUP BY parent, IFNULL(gst_treatment, ''), ROUND(IFNULL(cgst_rate, 0) + IFNULL(sgst_rate, 0) + IFNULL(igst_rate, 0), 3)
	""", {"names": tuple(by_name) or ("",)}, as_dict=True)

	rows = []
	for ln in lines:
		inv = by_name[ln.parent]
		treat = ln.gst_treatment or ""
		sec = TREATMENT_SECTION.get(treat)
		pos = inv.place_of_supply or "00-Other Territory"
		inter = is_inter_state_supply(frappe._dict(gst_category=inv.gst_category, place_of_supply=pos,
		                                           company_gstin=ctx.gstin))
		rcm = cint(inv.is_reverse_charge)
		if sec == "3.1(a)" and rcm and inv.ecommerce_gstin:
			sec = "3.1.1(ii)"
		cols = OUT_TAX_COLS.get(sec, ())
		tax = {k: (0.0 if rcm or k not in cols else flt(ln[k], 2)) for k in TAX_KEYS}
		note = []
		if not sec:
			note.append(_("GST treatment not set on {0} line(s): the GSTR 3B Report fails on it").format(ln.line_count))
		if rcm:
			note.append(_("Reverse charge: customer pays the GST, taxable value only"))
		if not inv.place_of_supply:
			note.append(_("No Place of Supply"))
		rows.append({
			"section": sec or "", "doctype": "Sales Invoice", "name": inv.name, "posting_date": str(inv.posting_date),
			"doc_type": _out_doc_type(inv), "customer": inv.customer, "customer_name": inv.customer_name,
			"gstin": inv.billing_address_gstin or "", "gst_category": inv.gst_category or "",
			"place_of_supply": pos, "supply": _("Inter-State") if inter else _("Intra-State"),
			"source": inv.pos_profile or (_("POS") if inv.is_pos else _("Head Office")),
			"return_against": inv.return_against or "", "irn": inv.irn, "treatment": treat or _("Not set"),
			"rate": (f"{flt(ln.rate):g}%" if treat == "Taxable" else treat or _("Not set")), "rate_sort": flt(ln.rate) if treat == "Taxable" else 100,
			"hsn": ln.hsn or "", "lines": ln.line_count, "qty": flt(ln.qty),
			"txval": flt(ln.txval, 2), **tax, "total_gst": flt(sum(tax.values()), 2),
			"invoice_total": flt(inv.invoice_total, 2),
			"in_32": bool(treat == "Taxable" and inv.gst_category in INTER_32 and inter),
			"note": "; ".join(note),
		})
	# an invoice's value only once in the Invoice Value column total
	seen = set()
	for r in rows:
		r["invoice_value_once"] = 0.0 if r["name"] in seen else r["invoice_total"]
		seen.add(r["name"])
	rows += _outward_advances(ctx)
	rows.sort(key=lambda r: (list(OUT_SECTIONS).index(r["section"]) if r["section"] in OUT_SECTIONS else 99,
	                         r["posting_date"], r["name"]))
	return {"rows": rows, "sections": [{"key": k, "label": v} for k, v in OUT_SECTIONS.items()],
	        "documents": len(by_name)}


def _outward_advances(ctx):
	"""Advances received (GSTR-1 11A, +) and adjusted (11B, −): India Compliance's own queries, per Payment Entry."""
	from india_compliance.gst_india.report.gstr_1.gstr_1 import GSTR11A11BData
	from india_compliance.gst_india.utils import get_gst_accounts_by_type

	data = GSTR11A11BData(frappe._dict(company=ctx.company, company_gstin=ctx.gstin, from_date=ctx.from_date,
	                                   to_date=ctx.to_date), get_gst_accounts_by_type(ctx.company, "Output"))
	out = []
	for method, mult, label in (("get_11A_query", 1, _("Advance received")), ("get_11B_query", -1, _("Advance adjusted"))):
		q = getattr(data, method)().select(data.pe.name.as_("payment_entry"), data.pe.posting_date.as_("pe_date"),
		                                   data.pe.party.as_("party"), data.pe.party_name.as_("party_name"))
		if method == "get_11B_query":
			q = q.select(data.pe_ref.reference_name.as_("against"))
		for x in q.run(as_dict=True):
			intra = cstr(x.place_of_supply)[:2] == ctx.gstin[:2]
			tax = flt(x.tax_amount) * mult
			r = {"iamt": 0.0 if intra else flt(tax, 2), "camt": flt(tax / 2, 2) if intra else 0.0,
			     "samt": flt(tax / 2, 2) if intra else 0.0, "csamt": flt(flt(x.cess_amount) * mult, 2)}
			out.append({
				"section": "3.1(a)", "doctype": "Payment Entry", "name": x.payment_entry, "posting_date": str(x.pe_date),
				"doc_type": label, "customer": x.party, "customer_name": x.party_name, "gstin": "", "gst_category": "",
				"place_of_supply": x.place_of_supply or "", "supply": _("Intra-State") if intra else _("Inter-State"),
				"source": _("Advance"), "return_against": x.get("against") or "", "irn": "", "treatment": "Taxable",
				"rate": _("Advance"), "rate_sort": 99, "hsn": "", "lines": 1, "qty": 0,
				"txval": flt(flt(x.taxable_value) * mult, 2), **r, "total_gst": flt(sum(r.values()), 2),
				"invoice_total": 0.0, "invoice_value_once": 0.0, "in_32": False, "note": "",
			})
	return out


# ---------------------------------------------------------------------------------------------------
# Segregation: supplier category × GST rate (the GSTR-1 B2CS Detail layout, for purchases)
# ---------------------------------------------------------------------------------------------------

CATEGORIES = ("Registered", "Reverse Charge", "Composition", "Unregistered", "Import")
NON_RATE = ("Nil-Rated", "Exempted", "Non-GST", "No GST")


def _category(p):
	"""Registered (GSTIN, regular) / Reverse Charge (we pay the GST) / Composition / Unregistered / Import."""
	if cint(p.is_reverse_charge):
		return "Reverse Charge"
	if p.gst_category == "Overseas":
		return "Import"
	if p.gst_category == "Registered Composition":
		return "Composition"
	if p.gst_category == "Unregistered" or not p.supplier_gstin:
		return "Unregistered"
	return "Registered"


def _rate_label(i):
	"""'18%' for a taxed line; Nil-Rated / Exempted / Non-GST by the line's treatment; 'No GST' for a taxable
	line that carries no GST (e.g. an unregistered supplier)."""
	if i.gst_treatment in ("Nil-Rated", "Exempted", "Non-GST"):
		return i.gst_treatment
	rate = flt(i.igst_rate) or (flt(i.cgst_rate) + flt(i.sgst_rate))
	tax = flt(i.igst_amount) + flt(i.cgst_amount) + flt(i.sgst_amount)
	if not rate and tax and flt(i.taxable_value):
		rate = round(tax * 100 / flt(i.taxable_value), 1)
	if not rate:
		return "No GST"
	return f"{flt(rate, 2):g}%"


def _claimable(p, i):
	"""The line's GST counts as ITC on the form: classified, not PoS-restricted, not a 17(5) ineligible line."""
	if not p.itc_classification or cstr(p.ineligibility_reason) == POS_RULES:
		return False
	return not (cstr(p.ineligibility_reason) == SEC_17_5 and cint(i.is_ineligible_for_itc))


def _rate_rows(base, items, by_name):
	"""One row per invoice and GST rate (an invoice with 5% and 18% lines gives two rows), with its category."""
	out = []
	for name, p in base.items():
		r = by_name[name]
		per = OrderedDict()
		for i in items.get(name, []):
			label = _rate_label(i)
			a = per.setdefault(label, {"taxable": 0.0, "cgst": 0.0, "sgst": 0.0, "igst": 0.0, "cess": 0.0,
			                           "itc": 0.0, "no_itc": 0.0, "lines": 0})
			tax = flt(i.igst_amount) + flt(i.cgst_amount) + flt(i.sgst_amount) + flt(i.cess_amount) + flt(i.cess_non_advol_amount)
			a["taxable"] += flt(i.taxable_value)
			a["cgst"] += flt(i.cgst_amount)
			a["sgst"] += flt(i.sgst_amount)
			a["igst"] += flt(i.igst_amount)
			a["cess"] += flt(i.cess_amount) + flt(i.cess_non_advol_amount)
			a["itc" if _claimable(p, i) else "no_itc"] += tax
			a["lines"] += 1
		for label, a in per.items():
			out.append(frappe._dict(
				name=name, posting_date=p.posting_date, is_return=cint(p.is_return), doc_type=r.doc_type,
				return_against=p.return_against or "",
				supplier=p.supplier, supplier_name=p.supplier_name, supplier_gstin=p.supplier_gstin or "",
				bill_no=p.bill_no or "", bill_date=p.bill_date, place_of_supply=p.place_of_supply or "",
				category=r.category, rate=label, rate_sort=_rate_sort(label),
				total_tax=a["cgst"] + a["sgst"] + a["igst"] + a["cess"], **a))
	return out


def _rate_sort(label):
	if label in NON_RATE:
		return 1000 + NON_RATE.index(label)
	return -flt(label.rstrip("%"))


# ---------------------------------------------------------------------------------------------------
# Check Before Filing — things to correct before the return is filed (listed, never changed)
# ---------------------------------------------------------------------------------------------------

GSTIN_RE = re.compile(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][0-9A-Z]Z[0-9A-Z]$")


def _checks(base, items, by_name):
	out = []

	def add(severity, check, r, detail="", amount=None):
		out.append(frappe._dict(severity=severity, check=check, name=r.name, posting_date=r.posting_date,
		                        doc_type=r.doc_type, supplier=r.supplier, supplier_name=r.supplier_name,
		                        supplier_gstin=r.supplier_gstin, bill_no=r.bill_no, category=r.category,
		                        detail=detail, amount=r.total_gst if amount is None else amount))

	dupes = _duplicate_bills(base)
	for name, p in base.items():
		r = by_name[name]
		its = items.get(name, [])
		gstin = cstr(p.supplier_gstin).upper()
		tax = flt(r.total_gst)
		if r.category == "Unregistered" and abs(tax) > 0.005:
			add(_("Error"), _("GST charged by an unregistered supplier"), r,
			    _("ITC can't be claimed without the supplier's GSTIN. Add the GSTIN to the supplier, or remove the GST."))
		if p.gst_category in ("Registered Regular", "Registered Composition", "SEZ") and not gstin:
			add(_("Error"), _("Supplier GSTIN missing on the invoice"), r,
			    _("GST category is {0} but the invoice has no supplier GSTIN.").format(p.gst_category))
		elif gstin and not GSTIN_RE.match(gstin):
			add(_("Error"), _("Supplier GSTIN looks wrong"), r, _("'{0}' is not a valid 15-character GSTIN.").format(gstin))
		if r.category == "Registered" and any(
				i.gst_treatment == "Taxable" and flt(i.taxable_value) and not (flt(i.igst_amount) or flt(i.cgst_amount) or flt(i.sgst_amount))
				for i in its):
			add(_("Warning"), _("Taxable line with no GST from a registered supplier"), r,
			    _("Check the item's tax template / GST rate on the bill."), amount=0.0)
		pos = cstr(p.place_of_supply)[:2]
		if r.category in ("Registered", "Composition") and GSTIN_RE.match(gstin) and pos.isdigit() and abs(tax) > 0.005:
			if gstin[:2] == pos and abs(r.iamt) > 0.005:
				add(_("Error"), _("IGST on an in-state purchase"), r,
				    _("Supplier and place of supply are both state {0}: it should be CGST + SGST.").format(pos))
			elif gstin[:2] != pos and abs(r.camt + r.samt) > 0.005:
				add(_("Error"), _("CGST + SGST on an out-of-state purchase"), r,
				    _("Supplier state {0}, place of supply {1}: it should be IGST.").format(gstin[:2], pos))
		if not p.bill_no:
			add(_("Warning"), _("Supplier bill no missing"), r, _("Needed to match the supplier's bill in GSTR-2B."), amount=0.0)
		if not p.bill_date:
			add(_("Warning"), _("Supplier bill date missing"), r, _("Needed to match the supplier's bill in GSTR-2B."), amount=0.0)
		if not p.itc_classification and abs(tax) > 0.005:
			add(_("Warning"), _("ITC Classification blank"), r, _("Its GST is not counted in 4(A). Set it on the invoice (usually 'All Other ITC')."))
		if not p.place_of_supply and p.gst_category != "Overseas":
			add(_("Warning"), _("Place of supply missing"), r, _("GSTR-3B can't tell in-state from out-of-state."), amount=0.0)
		if name in dupes:
			add(_("Warning"), _("Same supplier bill no on another invoice"), r,
			    _("Bill {0} of this supplier is also on {1}.").format(p.bill_no, ", ".join(dupes[name])), amount=0.0)
	order = {_("Error"): 0, _("Warning"): 1}
	out.sort(key=lambda c: (order.get(c.severity, 2), c.check, str(c.posting_date), c.name))
	return out


def _duplicate_bills(base):
	"""{invoice: [other submitted, non-return Purchase Invoices of the same supplier with the same bill no]}."""
	pairs = {(p.supplier, cstr(p.bill_no).strip().lower()) for p in base.values() if p.bill_no and not cint(p.is_return)}
	if not pairs:
		return {}
	suppliers = list({s for s, _b in pairs})
	seen = defaultdict(list)
	for r in frappe.db.sql("""
		SELECT name, supplier, bill_no FROM `tabPurchase Invoice`
		WHERE docstatus = 1 AND is_return = 0 AND IFNULL(bill_no, '') != '' AND supplier IN %(s)s
	""", {"s": tuple(suppliers)}, as_dict=True):
		key = (r.supplier, cstr(r.bill_no).strip().lower())
		if key in pairs:
			seen[key].append(r.name)
	out = {}
	for name, p in base.items():
		if p.bill_no and not cint(p.is_return):
			others = [n for n in seen.get((p.supplier, cstr(p.bill_no).strip().lower()), []) if n != name]
			if others:
				out[name] = others
	return out


def apply_filters(data, f):
	"""The page's Supplier / Category / Rate / Document filters, for the Excel (the page does the same in JS).
	GSTR-3B figures, Journal Entries / Bills of Entry are left whole."""
	if not (f.supplier or f.category or f.rate or f.document):
		return data

	def ok(r, with_rate=False):
		return ((not f.supplier or r.get("supplier") == f.supplier)
		        and (not f.category or r.get("category") == f.category)
		        and (not f.document or r.get("doc_type") == _(f.document))
		        and (not with_rate or not f.rate or r.get("rate") == f.rate))

	data = dict(data)
	data["rate_rows"] = [r for r in data["rate_rows"] if ok(r, True)]
	keep = {r.name for r in data["rate_rows"]}
	data["invoices"] = [r for r in data["invoices"] if r.name in keep]
	data["items"] = [i for i in data["items"] if i.name in keep and (not f.rate or i.rate == f.rate)]
	data["checks"] = [c for c in data["checks"] if c.name in keep]
	data["excluded"] = [e for e in data["excluded"] if (not f.supplier or e.supplier == f.supplier)
	                    and (not f.document or e.doc_type == _(f.document))]
	data["filtered"] = True
	return data


def _state_of(gstin):
	from india_compliance.gst_india.constants import STATE_NUMBERS

	return next((k for k, v in STATE_NUMBERS.items() if v == cstr(gstin)[:2]), None)


def _period_purchase_invoices(ctx):
	"""Every submitted Purchase Invoice of the company in the period (any GSTIN), for the base set and for
	'Not in GSTR-3B'."""
	rows = frappe.db.sql("""
		SELECT name, posting_date, supplier, supplier_name, supplier_gstin, gst_category, bill_no, bill_date,
		       place_of_supply, supplier_address, is_reverse_charge, is_return, return_against, itc_classification,
		       ineligibility_reason, company_gstin, is_opening, base_grand_total, base_net_total
		FROM `tabPurchase Invoice`
		WHERE docstatus = 1 AND company = %(company)s AND posting_date BETWEEN %(from)s AND %(to)s
		ORDER BY posting_date, name
	""", {"company": ctx.company, "from": ctx.from_date, "to": ctx.to_date}, as_dict=True)
	return OrderedDict((r.name, r) for r in rows)


def _in_base(p, ctx):
	"""gstr_3b_report.get_query_with_conditions: submitted, in the period, this company and GSTIN, not an
	opening entry, and not a purchase from our own GSTIN."""
	return (p.company_gstin == ctx.gstin and p.is_opening == "No" and cstr(p.company_gstin) != cstr(p.supplier_gstin))


def _items(names):
	out = defaultdict(list)
	if not names:
		return out
	for i in frappe.db.sql("""
		SELECT parent, idx, item_code, item_name, gst_hsn_code, qty, uom, net_rate, taxable_value, gst_treatment,
		       igst_rate, cgst_rate, sgst_rate, igst_amount, cgst_amount, sgst_amount, cess_amount,
		       cess_non_advol_amount, is_ineligible_for_itc, expense_account
		FROM `tabPurchase Invoice Item` WHERE parenttype = 'Purchase Invoice' AND parent IN %(n)s ORDER BY parent, idx
	""", {"n": tuple(names)}, as_dict=True):
		out[i.parent].append(i)
	return out


def _ineligible(ctx, reason):
	"""{invoice: {iamt, camt, samt, csamt}} — India Compliance's IneligibleITC, as the form uses it."""
	from india_compliance.gst_india.report.gstr_3b_details.gstr_3b_details import IneligibleITC

	rows = IneligibleITC(ctx.company, ctx.gstin, ctx.months, ctx.year).get_for_purchase(reason, group_by="name")
	return {r.voucher_no: {k: flt(r.get(k)) for k in TAX_KEYS} for r in rows}


def _address_states(names):
	names = [n for n in set(names) if n]
	if not names:
		return {}
	return dict(frappe.get_all("Address", filters={"name": ["in", names]}, fields=["name", "gst_state"], as_list=True))


def _invoice_row(p, items, ctx, inel_17_5=None, inel_pos=None, outside_base=False):
	"""One purchase document: its amounts and the GSTR-3B rows it lands in (with its share of each)."""
	z = lambda: {k: 0.0 for k in TAX_KEYS}
	row = frappe._dict(
		name=p.name, posting_date=p.posting_date, doc_type=_("Debit Note") if p.is_return else _("Invoice"),
		supplier=p.supplier, supplier_name=p.supplier_name, supplier_gstin=p.supplier_gstin or "",
		gst_category=p.gst_category or "", bill_no=p.bill_no or "", bill_date=p.bill_date,
		place_of_supply=p.place_of_supply or "", reverse_charge=cint(p.is_reverse_charge),
		return_against=p.return_against or "", itc_classification=p.itc_classification or "",
		ineligibility_reason=p.ineligibility_reason or "", invoice_total=flt(p.base_grand_total),
		taxable_value=0.0, iamt=0.0, camt=0.0, samt=0.0, csamt=0.0, nil_exempt=0.0, non_gst=0.0,
		ineligible=0.0, sections=OrderedDict(), notes=[],
	)
	for i in items:
		row.taxable_value += flt(i.taxable_value)
		row.iamt += flt(i.igst_amount)
		row.camt += flt(i.cgst_amount)
		row.samt += flt(i.sgst_amount)
		row.csamt += flt(i.cess_amount) + flt(i.cess_non_advol_amount)

	if not outside_base:
		# 3.1(d): reverse-charge purchases — taxable value and tax of every line (set_supplies_liable_to_reverse_charge)
		if p.is_reverse_charge:
			s = dict(z(), txval=0.0)
			for i in items:
				s["txval"] += flt(i.taxable_value)
				for tax, key in GST_TAX_TYPE_MAP.items():
					s[key] += flt(i.get(f"{tax}_amount"))
			row.sections["3.1(d)"] = s
		# 4(A): by ITC classification, unless PoS-restricted (get_itc_details: cess_amount only)
		sec = ITC_CLASS_SECTION.get(p.itc_classification)
		if sec and cstr(p.ineligibility_reason) != POS_RULES:
			s = z()
			for i in items:
				s["iamt"] += flt(i.igst_amount)
				s["camt"] += flt(i.cgst_amount)
				s["samt"] += flt(i.sgst_amount)
				s["csamt"] += flt(i.cess_amount)
			row.sections[sec] = s
		elif not p.itc_classification and (row.iamt or row.camt or row.samt or row.csamt):
			row.notes.append(_("ITC Classification blank: its GST is not in 4(A)"))
		# 5: nil / exempt / composition and non-GST lines, intra or inter state (get_inward_nil_exempt)
		nil = _nil_exempt(p, items, ctx)
		for key, amounts in nil.items():
			row.sections[key] = amounts
		row.nil_exempt = nil.get("5GST", {}).get("intra", 0.0) + nil.get("5GST", {}).get("inter", 0.0)
		row.non_gst = nil.get("5NONGST", {}).get("intra", 0.0) + nil.get("5NONGST", {}).get("inter", 0.0)
		if not p.place_of_supply and p.gst_category != "Overseas":
			row.notes.append(_("Place of supply missing"))
	else:
		row.notes.append(_("Supplier GSTIN is our own GSTIN: only its ineligible ITC is in GSTR-3B"))

	if inel_17_5:
		row.sections["4B1"] = dict(inel_17_5)
		row.ineligible += sum(inel_17_5.values())
	if inel_pos:
		row.sections["4D2"] = dict(inel_pos)
		row.ineligible += sum(inel_pos.values())

	row.total_gst = row.iamt + row.camt + row.samt + row.csamt
	row.section_labels = ", ".join(SECTION_SHORT[k] for k in row.sections)
	row.note = "; ".join(row.notes)
	del row["notes"]
	return row


def _nil_exempt(p, items, ctx):
	out = {}
	for i in items:
		# SQL `gst_treatment != 'Taxable'` is false for NULL — mirror it
		if not ((i.gst_treatment is not None and i.gst_treatment != "Taxable") or p.gst_category == "Registered Composition"):
			continue
		pos = p.place_of_supply or ("00-" + cstr(ctx.state))
		supplier_state = (ctx.address_states or {}).get(p.supplier_address) or ctx.state
		intra = cstr(supplier_state) == cstr(pos.split("-")[1]) if "-" in pos else False
		key = "5NONGST" if i.gst_treatment == "Non-GST" else "5GST"
		s = out.setdefault(key, {"intra": 0.0, "inter": 0.0})
		s["intra" if intra else "inter"] += flt(i.taxable_value, 2)
	return out


def _journal_entries(ctx):
	"""ITC reversals (4(B)) and reclaims (4(D)(1)) booked as Journal Entries, per entry."""
	rows = frappe.db.sql("""
		SELECT je.name, je.posting_date, je.voucher_type, je.ineligibility_reason, je.user_remark,
		       jea.gst_tax_type, SUM(jea.credit_in_account_currency) AS credit, SUM(jea.debit_in_account_currency) AS debit
		FROM `tabJournal Entry` je JOIN `tabJournal Entry Account` jea ON jea.parent = je.name
		WHERE je.voucher_type IN ('Reversal Of ITC', 'Reclaim of ITC Reversal') AND IFNULL(jea.gst_tax_type, '') != ''
		  AND je.docstatus = 1 AND je.posting_date BETWEEN %(from)s AND %(to)s AND je.company = %(company)s
		  AND je.company_gstin = %(gstin)s AND je.is_opening = 'No' AND IFNULL(je.company_gstin, '') != ''
		GROUP BY je.name, jea.gst_tax_type ORDER BY je.posting_date, je.name
	""", {"from": ctx.from_date, "to": ctx.to_date, "company": ctx.company, "gstin": ctx.gstin}, as_dict=True)
	out = OrderedDict()
	for r in rows:
		reclaim = r.voucher_type == "Reclaim of ITC Reversal"
		sec = "4D1" if reclaim else ("4B1" if r.ineligibility_reason == RULES_42_43 else "4B2")
		d = out.setdefault(r.name, frappe._dict(
			doctype="Journal Entry", name=r.name, posting_date=r.posting_date, voucher_type=r.voucher_type,
			reason=r.ineligibility_reason or "", remarks=r.user_remark or "", section=sec,
			section_label=SECTION_SHORT[sec], iamt=0.0, camt=0.0, samt=0.0, csamt=0.0))
		key = GST_TAX_TYPE_MAP.get(r.gst_tax_type)
		if key:
			d[key] += flt(r.debit if reclaim else r.credit)
	return list(out.values())


def _bills_of_entry(ctx):
	"""Imports: IGST / cess of Bills of Entry in 4(A)(1); their 17(5)-ineligible lines in 4(B)(1)."""
	if not frappe.db.exists("DocType", "Bill of Entry"):
		return []
	from india_compliance.gst_india.report.gstr_3b_details.gstr_3b_details import IneligibleITC

	out = OrderedDict()
	for r in frappe.db.sql("""
		SELECT boe.name, boe.posting_date, t.gst_tax_type, SUM(t.tax_amount) AS amount
		FROM `tabBill of Entry` boe JOIN `tabIndia Compliance Taxes and Charges` t ON t.parent = boe.name
		WHERE boe.docstatus = 1 AND boe.posting_date BETWEEN %(from)s AND %(to)s AND boe.company_gstin = %(gstin)s
		  AND t.parenttype = 'Bill of Entry' AND t.gst_tax_type IN ('igst', 'cess')
		GROUP BY boe.name, t.gst_tax_type
	""", {"from": ctx.from_date, "to": ctx.to_date, "gstin": ctx.gstin}, as_dict=True):
		d = out.setdefault((r.name, "4A1"), frappe._dict(
			doctype="Bill of Entry", name=r.name, posting_date=r.posting_date, voucher_type="Bill of Entry",
			reason="", remarks="", section="4A1", section_label=SECTION_SHORT["4A1"], iamt=0.0, camt=0.0, samt=0.0, csamt=0.0))
		d["iamt" if r.gst_tax_type == "igst" else "csamt"] += flt(r.amount)
	for r in IneligibleITC(ctx.company, ctx.gstin, ctx.months, ctx.year).get_for_bill_of_entry(group_by="name"):
		out[(r.voucher_no, "4B1")] = frappe._dict(
			doctype="Bill of Entry", name=r.voucher_no, posting_date=r.posting_date, voucher_type="Bill of Entry",
			reason=SEC_17_5, remarks="", section="4B1", section_label=SECTION_SHORT["4B1"],
			**{k: flt(r.get(k)) for k in TAX_KEYS})
	return list(out.values())


def _excluded(period_pis, base, invoices, ctx):
	"""Purchase Invoices of the period that GSTR-3B leaves out (or whose GST it leaves out), with the reason."""
	listed = {r.name: r for r in invoices}
	out = []
	for name, p in period_pis.items():
		reason = None
		if p.is_opening == "Yes":
			reason = _("Opening entry")
		elif not p.company_gstin:
			reason = _("Company GSTIN blank on the invoice")
		elif p.company_gstin != ctx.gstin:
			reason = _("Booked under another GSTIN ({0})").format(p.company_gstin)
		elif cstr(p.company_gstin) == cstr(p.supplier_gstin):
			reason = _("Supplier GSTIN is our own GSTIN")
		elif name in listed and not listed[name].sections:
			reason = (_("ITC Classification blank: its GST is not in 4(A)") if listed[name].total_gst
			          else _("In no GSTR-3B row (taxable lines without GST and no ITC Classification)"))
		elif name in listed and "ITC Classification blank" in (listed[name].note or ""):
			reason = _("ITC Classification blank: its GST is not in 4(A)")
		if reason:
			r = listed.get(name)
			out.append(frappe._dict(
				name=name, posting_date=p.posting_date, doc_type=_("Debit Note") if p.is_return else _("Invoice"),
				supplier=p.supplier, supplier_name=p.supplier_name, supplier_gstin=p.supplier_gstin or "",
				gst_category=p.gst_category or "", itc_classification=p.itc_classification or "",
				company_gstin=p.company_gstin or "", bill_no=p.bill_no or "", bill_date=p.bill_date,
				invoice_total=flt(p.base_grand_total),
				total_gst=r.total_gst if r else None, reason=reason))
	return out


def summarise(invoices, others):
	"""The GSTR-3B inward rows from document rows (all of them, or a filtered part)."""
	sums = OrderedDict((k, {"docs": 0, "txval": 0.0, "iamt": 0.0, "camt": 0.0, "samt": 0.0, "csamt": 0.0,
	                        "intra": 0.0, "inter": 0.0}) for k in SECTIONS)
	for r in invoices:
		for sec, amounts in r.sections.items():
			s = sums[sec]
			s["docs"] += 1
			for k, v in amounts.items():
				s[k] += flt(v)
	for o in others:
		s = sums[o.section]
		s["docs"] += 1
		for k in TAX_KEYS:
			s[k] += flt(o[k])
	net = sums["4C"]
	for k in TAX_KEYS:
		net[k] = sum(sums[a][k] for a in ("4A1", "4A2", "4A3", "4A4", "4A5")) - sums["4B1"][k] - sums["4B2"][k]
	out = []
	for key, (label, _path) in SECTIONS.items():
		s = sums[key]
		out.append(dict(key=key, label=label, help=SECTION_HELP.get(key),
		                **{k: (v if k == "docs" else flt(v, 2)) for k, v in s.items()}))
	return out


def _saved_form(ctx, month_or_quarter):
	"""The saved GSTR 3B Report for the same GSTIN and period, and its figures for the inward rows."""
	rep = frappe.db.get_value("GSTR 3B Report", {"company": ctx.company, "company_gstin": ctx.gstin, "year": cstr(ctx.year),
	                                             "month_or_quarter": month_or_quarter},
	                          ["name", "json_output", "modified", "generation_status"], as_dict=True)
	if not rep or not rep.json_output:
		return None
	try:
		data = json.loads(rep.json_output)
	except ValueError:
		return None
	return {"name": rep.name, "modified": str(rep.modified), "status": rep.generation_status, "figures": _inward_figures(data)}


def _inward_figures(data):
	"""The form's own figures for the inward rows (3.1(d), 4, 5), from its json / report_dict."""
	figures = {}
	for key, (_label, path) in SECTIONS.items():
		node = (data.get(path[0]) or {}).get(path[1])
		if len(path) == 3:
			node = next((x for x in (node or []) if x.get("ty") == path[2]), None)
		if node is not None:
			figures[key] = {k: flt(v, 2) for k, v in node.items() if k != "ty"}
	return figures


def _item_rows(base, items, by_name):
	out = []
	for name, p in base.items():
		r = by_name[name]
		for i in items.get(name, []):
			out.append(frappe._dict(
				category=r.category, rate=_rate_label(i), doc_type=r.doc_type, itc=_claimable(p, i),
				name=name, posting_date=p.posting_date, supplier=p.supplier, supplier_name=p.supplier_name,
				supplier_gstin=p.supplier_gstin or "", bill_no=p.bill_no or "", bill_date=p.bill_date,
				item_code=i.item_code, item_name=i.item_name, hsn=i.gst_hsn_code or "", qty=flt(i.qty), uom=i.uom,
				rate_value=flt(i.net_rate), taxable_value=flt(i.taxable_value), gst_treatment=i.gst_treatment or "",
				gst_rate=flt(i.igst_rate) or (flt(i.cgst_rate) + flt(i.sgst_rate)),
				iamt=flt(i.igst_amount), camt=flt(i.cgst_amount), samt=flt(i.sgst_amount),
				csamt=flt(i.cess_amount) + flt(i.cess_non_advol_amount),
				ineligible=cint(i.is_ineligible_for_itc), expense_account=i.expense_account or ""))
	return out


# plain names for the ITC (Table 4 & 5) tab
ITC_LABELS = {
	"3.1(d)": _("3.1(d) Purchases where we pay the GST (reverse charge)"),
	"4A1": _("4(A)(1) GST on imported goods"),
	"4A2": _("4(A)(2) GST on imported services"),
	"4A3": _("4(A)(3) Reverse-charge GST claimed back"),
	"4A4": _("4(A)(4) ITC from an Input Service Distributor"),
	"4A5": _("4(A)(5) GST on all other purchase bills (main ITC)"),
	"4B1": _("4(B)(1) ITC taken back: blocked items, rules 42 / 43"),
	"4B2": _("4(B)(2) ITC taken back: others"),
	"4C": _("4(C) Net ITC you can claim = 4(A) − 4(B)"),
	"4D1": _("4(D)(1) ITC reversed earlier, reclaimed now"),
	"4D2": _("4(D)(2) ITC not allowed (place-of-supply rules)"),
	"5GST": _("5 Purchases with no GST (nil rated / exempt / composition supplier)"),
	"5NONGST": _("5 Non-GST purchases"),
}


def itc_rows(invoices, others):
	"""One row per document × GSTR-3B inward row (3.1(d), 4, 5): what that document puts in that row. Same amounts as
	summarise(), so the rows of one GSTR-3B row add up to it."""
	out = []
	for r in invoices:
		for sec, a in r.sections.items():
			intra, inter = flt(a.get("intra")), flt(a.get("inter"))
			tax = {k: flt(a.get(k), 2) for k in TAX_KEYS}
			out.append(dict(
				section=sec, section_label=ITC_LABELS[sec], doctype="Purchase Invoice", name=r.name,
				posting_date=str(r.posting_date), doc_type=r.doc_type, supplier=r.supplier, supplier_name=r.supplier_name,
				supplier_gstin=r.supplier_gstin, category=r.get("category") or "", gst_category=r.gst_category,
				bill_no=r.bill_no, bill_date=str(r.bill_date or ""), place_of_supply=r.place_of_supply,
				itc_classification=r.itc_classification, return_against=r.return_against,
				value=flt(a.get("txval")) if sec == "3.1(d)" else flt(intra + inter, 2), intra=flt(intra, 2), inter=flt(inter, 2),
				**tax, total=flt(sum(tax.values()), 2), note=r.note or ""))
	for o in others:
		tax = {k: flt(o[k], 2) for k in TAX_KEYS}
		out.append(dict(
			section=o.section, section_label=ITC_LABELS[o.section], doctype=o.doctype, name=o.name,
			posting_date=str(o.posting_date), doc_type=_("Journal Entry") if o.doctype == "Journal Entry" else _("Bill of Entry"),
			supplier="", supplier_name=o.voucher_type, supplier_gstin="", category="", gst_category="", bill_no="", bill_date="",
			place_of_supply="", itc_classification="", return_against="", value=0.0, intra=0.0, inter=0.0,
			**tax, total=flt(sum(tax.values()), 2), note="; ".join(x for x in (o.reason, o.remarks) if x)))
	order = list(SECTIONS)
	out.sort(key=lambda x: (order.index(x["section"]), x["posting_date"], x["name"]))
	return out


SECTION_HELP = {
	"3.1(d)": _("Purchases where we pay the GST ourselves (reverse charge)"),
	"4A1": _("GST paid on imported goods (Bill of Entry)"),
	"4A2": _("GST on imported services"),
	"4A3": _("Reverse-charge GST we paid, claimed back as ITC"),
	"4A4": _("ITC passed on by an Input Service Distributor"),
	"4A5": _("GST on all other purchase bills: the main ITC"),
	"4B1": _("ITC to reverse: blocked items (section 17(5)), rules 42 / 43"),
	"4B2": _("Other ITC reversals"),
	"4C": _("ITC we can claim this period (4A minus 4B)"),
	"4D1": _("ITC reversed earlier and reclaimed now"),
	"4D2": _("ITC not allowed by place-of-supply rules"),
	"5GST": _("Purchases without GST: nil rated, exempt, composition suppliers"),
	"5NONGST": _("Purchases outside GST (e.g. petrol, liquor)"),
}


def groups_of(rate_rows):
	"""Category × GST rate groups (the Summary table and one sheet / tab each), in display order."""
	groups = OrderedDict()
	for r in sorted(rate_rows, key=lambda x: (CATEGORIES.index(x.category) if x.category in CATEGORIES else 9,
	                                          x.rate_sort, str(x.posting_date), x.name)):
		g = groups.setdefault((r.category, r.rate), frappe._dict(category=r.category, rate=r.rate, rows=[]))
		g.rows.append(r)
	for g in groups.values():
		g.inv = _sum_rows([r for r in g.rows if not r.is_return])
		g.dn = _sum_rows([r for r in g.rows if r.is_return])
		g.net = _sum_rows(g.rows)
	return list(groups.values())


def _sum_rows(rows):
	keys = ("taxable", "cgst", "sgst", "igst", "cess", "total_tax", "itc", "no_itc")
	t = frappe._dict({k: sum(flt(r.get(k)) for r in rows) for k in keys})
	t.count = len({r.name for r in rows})
	t.rows = len(rows)
	return t


# ---------------------------------------------------------------------------------------------------
# Excel
# ---------------------------------------------------------------------------------------------------

def _workbook(data):
	from openpyxl import Workbook
	from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
	from openpyxl.utils import get_column_letter

	thin = Side(style="thin", color="B4C6E7")
	border = Border(left=thin, right=thin, top=thin, bottom=thin)
	fills = {k: PatternFill("solid", fgColor=v) for k, v in {
		"head": "1F4E78", "total": "D6E4F0", "inv": "F2F6FA", "dn": "FDF2F2", "err": "FDECEC", "warn": "FFF7E6",
		"green": "F0FDF4", "red": "FEF2F2", "blue": "EFF6FF", "grey": "F8FAFC", "disabled": "D9D9D9",
		"dnsub": "FBE3E3", "sub": "E8F0FA"}.items()}
	MONEY, DATE, INT = '₹ #,##0.00;[Red](₹ #,##0.00);"–"', "DD-MM-YYYY", "#,##0"
	FORM_MONEY = '₹ #,##0.00;[Red](₹ #,##0.00);₹ 0.00'
	wb = Workbook()
	wb.remove(wb.active)

	def cell(ws, r, c, v, fmt=None, bold=False, fill=None, color=None, align=None, wrap=False):
		x = ws.cell(row=r, column=c, value=v)
		x.border = border
		x.font = Font(bold=bold, size=10, color=color or "000000")
		x.alignment = Alignment(horizontal=align or ("right" if fmt in (MONEY, INT, FORM_MONEY) else "left"), vertical="center", wrap_text=wrap)
		if fmt:
			x.number_format = fmt
		if fill:
			x.fill = fills[fill]
		return x

	def header(ws, r, labels, widths=None):
		for c, label in enumerate(labels, 1):
			x = cell(ws, r, c, label, bold=True, fill="head", color="FFFFFF", align="center", wrap=True)
			x.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
			if widths:
				ws.column_dimensions[get_column_letter(c)].width = widths[c - 1]
		ws.row_dimensions[r].height = 30

	def finish(ws, head_row, n_cols, last_row, landscape=True):
		ws.freeze_panes = ws.cell(row=head_row + 1, column=1).coordinate
		if last_row > head_row:
			ws.auto_filter.ref = f"A{head_row}:{get_column_letter(n_cols)}{last_row}"
		ws.sheet_view.showGridLines = False
		ws.page_setup.orientation = "landscape" if landscape else "portrait"
		ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 1, 0
		ws.sheet_properties.pageSetUpPr.fitToPage = True
		ws.print_title_rows = f"{head_row}:{head_row}"

	def table(ws, start, cols, rows, totals=None, row_fill=None):
		"""cols: (label, key or fn, width, fmt). Returns the last row written."""
		header(ws, start, [c[0] for c in cols], [c[2] for c in cols])
		r = start
		for row in rows:
			r += 1
			fill = row_fill(row) if row_fill else None
			for ci, (_l, key, _w, fmt) in enumerate(cols, 1):
				v = key(row) if callable(key) else row.get(key)
				cell(ws, r, ci, v, fmt=fmt, fill=fill)
		for label, values, fill, color in (totals or []):
			r += 1
			total_row(ws, r, cols, label, values, fill, color)
		return r

	def total_row(ws, r, cols, label, values, fill, color=None):
		"""A total row: the label merged across the columns before the first total, so it reads in one line."""
		span = next((ci for ci, (_l, key, _w, _f) in enumerate(cols, 1)
		             if ci > 1 and isinstance(key, str) and values.get(key) is not None), len(cols) + 1) - 1
		for ci, (_l, key, _w, fmt) in enumerate(cols, 1):
			v = label if ci == 1 else (values.get(key) if isinstance(key, str) and ci > span else None)
			cell(ws, r, ci, v, fmt=fmt if ci > 1 else None, bold=True, fill=fill, color=color)
		if span > 1:
			ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=span)

	def grouped_table(ws, start, cols, groups, grand, grand_label, row_fill=None):
		"""Rows in groups, each closed by a coloured subtotal row, then a Grand Total. groups: (label, rows, totals,
		subtotal fill, subtotal colour). Returns the last row written."""
		header(ws, start, [c[0] for c in cols], [c[2] for c in cols])
		r, n = start, 0
		for label, rows, sub, fill, color in groups:
			for row in rows:
				r += 1
				n += 1
				f = row_fill(row) if row_fill else None
				for ci, (_l, key, _w, fmt) in enumerate(cols, 1):
					v = n if key == "i" else (key(row) if callable(key) else row.get(key))
					cell(ws, r, ci, v, fmt=fmt, fill=f)
			r += 1
			total_row(ws, r, cols, label, sub, fill, color)
		r += 1
		total_row(ws, r, cols, grand_label, grand, "total")
		return r

	def title(ws, text, sub=None):
		ws.cell(row=1, column=1, value=text).font = Font(bold=True, size=13, color="1F4E78")
		if sub:
			ws.cell(row=2, column=1, value=sub).font = Font(size=10, color="555555")
		return 4 if sub else 3

	period = f"{data['month_or_quarter']} {data['year']} · {data['company_gstin']}"
	filt = _(" (filtered)") if data.get("filtered") else ""
	groups = groups_of(data["rate_rows"])
	all_inv = _sum_rows([r for r in data["rate_rows"] if not r.is_return])
	all_dn = _sum_rows([r for r in data["rate_rows"] if r.is_return])
	net = _sum_rows(data["rate_rows"])
	s4c = next((x for x in data["summary"] if x["key"] == "4C"), {})

	# ---- Summary: the cards, then category × rate ----
	ws = wb.create_sheet(_("Summary"))
	r = title(ws, _("GSTR-3B Purchase Detail — Summary") + filt, period)
	# five cards, as on the page, each three columns wide (merged) over the 15-column table below
	cards = [
		(_("Purchase Invoices ({0})").format(all_inv.count), all_inv.taxable, _("GST {0:,.2f}").format(all_inv.total_tax), "green", "166534"),
		(_("Less: Debit Notes ({0})").format(all_dn.count), all_dn.taxable, _("GST {0:,.2f}").format(all_dn.total_tax), "red", "991B1B"),
		(_("Net Taxable ({0} documents)").format(net.count), net.taxable, _("Purchases before GST"), "blue", "1E3A8A"),
		(_("Total GST (books)"), net.total_tax, _("CGST {0:,.2f} · SGST {1:,.2f} · IGST {2:,.2f} · ITC claimable {3:,.2f}")
		 .format(net.cgst, net.sgst, net.igst, net.itc), "grey", "0F172A"),
		(_("Net ITC 4(C) — to file"), sum(flt(s4c.get(k)) for k in TAX_KEYS), _("Whole period (filters not applied)"), "blue", "3730A3"),
	]
	for n, (label, value, sub, fill, color) in enumerate(cards):
		c1 = 1 + n * 3
		for rr, v, fmt, bold, col in ((r, label, None, True, color), (r + 1, value, MONEY, True, color), (r + 2, sub, None, False, "475569")):
			for ci in range(c1, c1 + 3):
				cell(ws, rr, ci, v if ci == c1 else None, fmt=fmt, bold=bold, fill=fill, color=col, align="center", wrap=rr == r + 2)
			ws.merge_cells(start_row=rr, start_column=c1, end_row=rr, end_column=c1 + 2)
		ws.cell(row=r + 1, column=c1).font = Font(bold=True, size=13, color=color)
	ws.row_dimensions[r + 1].height = 24
	ws.row_dimensions[r + 2].height = 30
	r += 4
	gcols = [("#", "i", 5, INT), (_("Category"), "category", 16, None), (_("GST Rate"), "rate", 11, None),
	         (_("Invoices"), "inv_count", 9, INT), (_("Invoice Taxable"), "inv_taxable", 17, MONEY),
	         (_("Debit Notes"), "dn_count", 9, INT), (_("Debit Note Taxable"), "dn_taxable", 17, MONEY),
	         (_("Net Taxable"), "taxable", 17, MONEY), (_("CGST"), "cgst", 14, MONEY), (_("SGST"), "sgst", 14, MONEY),
	         (_("IGST"), "igst", 14, MONEY), (_("Cess"), "cess", 11, MONEY), (_("Total GST"), "total_tax", 15, MONEY),
	         (_("ITC Claimable"), "itc", 15, MONEY), (_("Not Claimable"), "no_itc", 15, MONEY)]
	grows = [dict(i=n, category=g.category, rate=g.rate, inv_count=g.inv.count, inv_taxable=g.inv.taxable,
	              dn_count=g.dn.count, dn_taxable=g.dn.taxable, **{k: g.net[k] for k in ("taxable", "cgst", "sgst", "igst", "cess", "total_tax", "itc", "no_itc")})
	         for n, g in enumerate(groups, 1)]
	tot = dict(inv_count=all_inv.count, inv_taxable=all_inv.taxable, dn_count=all_dn.count, dn_taxable=all_dn.taxable,
	           **{k: net[k] for k in ("taxable", "cgst", "sgst", "igst", "cess", "total_tax", "itc", "no_itc")})
	last = table(ws, r, gcols, grows, totals=[(_("Grand Total"), tot, "total", None)])
	finish(ws, r, len(gcols), last - 1)
	ws.auto_filter.ref = None
	if net.rows != net.count:
		ws.cell(row=last + 2, column=1, value=_("Note: {0} documents give {1} rate-wise rows: an invoice with lines at two GST rates is in both rate groups.")
		        .format(net.count, net.rows)).font = Font(italic=True, size=9, color="555555")

	# purchases outside ITC: Table 5 and what GSTR-3B leaves out (label merged over columns 1-4)
	r = last + 4
	ws.cell(row=r, column=1, value=_("Purchases outside ITC (Reconciliation Breakdown)")).font = Font(bold=True, size=11, color="1F4E78")
	r += 1
	rec_cols = [(_("Category"), "label", None, None), ("", None, None, None), ("", None, None, None), ("", None, None, None),
	            (_("GSTR-3B Table"), "table", None, None), (_("Docs"), "docs", None, INT), (_("Value / Taxable"), "value", None, MONEY),
	            (_("GST"), "gst", None, MONEY)]
	for ci, (label, *_rest) in enumerate(rec_cols, 1):
		cell(ws, r, ci, label or None, bold=True, fill="head", color="FFFFFF", align="left" if ci == 1 else "center")
	ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=4)
	listed = [x for x in data["invoices"] if x.get("category")]
	rec = []
	for key, label, field in (("5GST", _("Nil-rated / exempt / composition purchases"), "nil_exempt"),
	                          ("5NONGST", _("Non-GST purchases"), "non_gst")):
		docs = [x for x in listed if key in (x.sections or {})]
		if docs:
			rec.append(dict(label=label, table=_("Table 5"), docs=len(docs), value=sum(flt(x[field]) for x in docs), gst=0.0))
	for reason, rows in excluded_by_reason(data["excluded"]):
		rec.append(dict(label=reason, table=_("Not in GSTR-3B"), docs=len(rows), value=sum(flt(x.invoice_total) for x in rows),
		                gst=sum(flt(x.total_gst) for x in rows)))
	if not rec:
		rec.append(dict(label=_("Nothing outside ITC: every purchase document is in GSTR-3B table 4(A)."), table=None, docs=None, value=None, gst=None))
	tot = dict(label=_("Total"), table=None, docs=sum(x["docs"] or 0 for x in rec), value=sum(x["value"] or 0 for x in rec),
	           gst=sum(x["gst"] or 0 for x in rec))
	for x in rec + ([tot] if rec[0]["docs"] else []):
		r += 1
		fill = "total" if x is tot else None
		for ci, (_l, key, _w, fmt) in enumerate(rec_cols, 1):
			cell(ws, r, ci, x.get(key) if key else None, fmt=fmt, bold=x is tot, fill=fill, align="center" if key == "table" else None)
		ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=4)

	# ---- GSTR-3B Form: the whole return (sales and purchase side), whole period ----
	form = data.get("form") or {}
	if form.get("sections"):
		ws = wb.create_sheet(_("GSTR-3B Form"))
		ws.cell(row=1, column=1, value=_("GSTR-3B Form")).font = Font(bold=True, size=14, color="1F4E78")
		ws.cell(row=2, column=1, value=_("GSTIN: {0}      Period: {1} {2} ({3})").format(
			data["company_gstin"], data["month_or_quarter"], data["year"], form.get("ret_period") or "")).font = Font(bold=True, size=10)
		ws.cell(row=3, column=1, value=_("Worked out with India Compliance's GSTR 3B Report rules for the whole period (not saved; "
		                                 "the page filters don't apply). Grey cells are not asked on the form.")).font = Font(italic=True, size=9, color="555555")
		for ci, w in enumerate((72, 21, 21, 21, 21, 18), 1):
			ws.column_dimensions[get_column_letter(ci)].width = w
		r = 5
		for s in form["sections"]:
			ws.cell(row=r, column=1, value=f"{s['no']}   {s['title']}").font = Font(bold=True, size=11, color="1F4E78")
			r += 1
			for ci, label in enumerate(s["headers"], 1):
				cell(ws, r, ci, label, bold=True, fill="head", color="FFFFFF", align="left" if ci == 1 else "center", wrap=True)
			ws.row_dimensions[r].height = 30
			for row in s["rows"]:
				r += 1
				strong = bool(row.get("head") or row.get("total"))
				fill = "total" if row.get("total") else ("sub" if row.get("head") else None)
				label = ("    " if row.get("indent") else "") + row["label"]
				cell(ws, r, 1, label, bold=strong, fill=fill, wrap=True)
				for ci, v in enumerate(row["cells"], 2):
					if v is None:
						cell(ws, r, ci, None, fill="disabled")
					elif isinstance(v, (int, float)):
						cell(ws, r, ci, v, fmt=FORM_MONEY, bold=strong, fill=fill)
					else:
						cell(ws, r, ci, v or None, fill=fill, align="center")
				if len(row["label"]) > 75:
					ws.row_dimensions[r].height = 15 * (len(row["label"]) // 75 + 1)
			r += 2
		if form.get("missing"):
			ws.cell(row=r, column=1, value=_("Left out of the form — no Place of Supply: {0}").format(
				", ".join(m["name"] for m in form["missing"]))).font = Font(bold=True, size=10, color="991B1B")
		ws.sheet_view.showGridLines = False
		ws.page_setup.orientation = "portrait"
		ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 1, 0
		ws.sheet_properties.pageSetUpPr.fitToPage = True

	# ---- Outward supplies: every document behind 3.1 / 3.1.1 / 3.2 (whole period) ----
	out = data.get("outward")
	if out and out.get("rows") is not None:
		ws = wb.create_sheet(_("Outward Supplies"))
		r = title(ws, _("Outward supplies behind GSTR-3B 3.1 / 3.1.1 / 3.2 (whole period, purchase filters not applied)"), period)
		ft = (form or {}).get("outward_totals") or {}
		labels = dict((x["key"], x["label"]) for x in out["sections"])
		labels["3.2"] = _("3.2 Other-state sales to customers without GSTIN (already inside 3.1(a))")
		scols = [(_("GSTR-3B Row"), "label", 44, None), (_("Docs"), "docs", 8, INT), (_("Taxable Value"), "txval", 17, MONEY),
		         (_("Integrated Tax"), "iamt", 15, MONEY), (_("Central Tax"), "camt", 15, MONEY), (_("State/UT Tax"), "samt", 15, MONEY),
		         (_("Cess"), "csamt", 12, MONEY), (_("Return Taxable Value"), "form_txval", 17, MONEY), (_("Same as the return?"), "check", 20, None)]
		srows = []
		for key in list(labels):
			rs = [x for x in out["rows"] if (x["in_32"] if key == "3.2" else x["section"] == key)]
			t = {k: flt(sum(flt(x[k]) for x in rs), 2) for k in ("txval",) + TAX_KEYS}
			f = ft.get(key) or {}
			ok = all(abs(t[k] - flt(v)) <= 0.05 for k, v in f.items())
			srows.append(dict(t, label=labels[key], docs=len({x["doctype"] + x["name"] for x in rs}), form_txval=f.get("txval"),
			                  check=_("Yes") if ok else _("No — check")))
		last = table(ws, r, scols, srows)
		r = last + 3
		ocols = [("#", "i", 5, INT), (_("GSTR-3B Row"), lambda x: x["section"] + (" +3.2" if x["in_32"] else ""), 13, None),
		         (_("Document"), "name", 18, None), (_("Type"), "doc_type", 15, None), (_("Date"), "posting_date", 12, DATE),
		         (_("Customer"), "customer_name", 30, None), (_("Customer ID"), "customer", 15, None),
		         (_("Customer GSTIN"), "gstin", 18, None), (_("GST Category"), "gst_category", 18, None),
		         (_("Place of Supply"), "place_of_supply", 18, None), (_("Intra / Inter"), "supply", 12, None),
		         (_("Source"), "source", 16, None), (_("Against"), "return_against", 16, None), (_("GST Treatment"), "treatment", 13, None),
		         (_("GST Rate"), "rate", 10, None), (_("HSN/SAC"), "hsn", 16, None), (_("Lines"), "lines", 7, INT),
		         (_("Taxable Value"), "txval", 16, MONEY), (_("IGST"), "iamt", 13, MONEY), (_("CGST"), "camt", 13, MONEY),
		         (_("SGST"), "samt", 13, MONEY), (_("Cess"), "csamt", 10, MONEY), (_("Total GST"), "total_gst", 14, MONEY),
		         (_("Invoice Value"), "invoice_value_once", 15, MONEY), (_("IRN"), "irn", 20, None), (_("Note"), "note", 36, None)]
		orows = [dict(x, i=n, posting_date=getdate(x["posting_date"]) if x.get("posting_date") else None)
		         for n, x in enumerate(out["rows"], 1)]
		tot = {k: sum(flt(x.get(k)) for x in orows) for k in ("txval", "iamt", "camt", "samt", "csamt", "total_gst", "invoice_value_once")}
		last = table(ws, r, ocols, orows, totals=[(_("Total ({0} rows)").format(len(orows)), tot, "total", None)],
		             row_fill=lambda x: "dn" if flt(x.get("txval")) < 0 else None)
		finish(ws, r, len(ocols), last - 1)

	# ---- ITC: every document behind 3.1(d), Table 4 and Table 5 (whole period) ----
	itc = data.get("itc_rows")
	if itc is not None:
		ws = wb.create_sheet(_("ITC Table 4 & 5"))
		r = title(ws, _("Purchases and ITC behind GSTR-3B 3.1(d), Table 4 and Table 5 (whole period, purchase filters not applied)"), period)
		ft = (form or {}).get("inward_totals") or {}
		scols = [(_("GSTR-3B Row"), "label", 50, None), (_("Docs"), "docs", 8, INT), (_("Value (3.1(d) / 5)"), "value", 17, MONEY),
		         (_("Integrated Tax"), "iamt", 15, MONEY), (_("Central Tax"), "camt", 15, MONEY), (_("State/UT Tax"), "samt", 15, MONEY),
		         (_("Cess"), "csamt", 12, MONEY), (_("Same as the return?"), "check", 20, None)]
		srows = []
		for s in data["summary"]:
			key = s["key"]
			if key not in ITC_LABELS:
				continue
			value = flt(s.get("txval")) if key == "3.1(d)" else (flt(s.get("intra")) + flt(s.get("inter")) if key.startswith("5") else None)
			f = ft.get(key) or {}
			ok = all(abs(flt(s.get(k)) - flt(v)) <= 0.05 for k, v in f.items())
			srows.append(dict(label=ITC_LABELS[key], docs=s.get("docs"), value=value,
			                  **{k: flt(s.get(k), 2) for k in TAX_KEYS}, check=_("Yes") if ok else _("No — check")))
		last = table(ws, r, scols, srows)
		r = last + 3
		icols = [("#", "i", 5, INT), (_("GSTR-3B Row"), "section", 10, None), (_("Document"), "name", 18, None),
		         (_("Type"), "doc_type", 14, None), (_("Date"), "posting_date", 12, DATE), (_("Supplier"), "supplier_name", 30, None),
		         (_("Supplier ID"), "supplier", 14, None), (_("Supplier Bill No"), "bill_no", 18, None), (_("Bill Date"), "bill_date", 12, DATE),
		         (_("Value (3.1(d) / 5)"), "value", 16, MONEY), (_("Same State"), "intra", 14, MONEY), (_("Other State"), "inter", 14, MONEY),
		         (_("IGST"), "iamt", 13, MONEY), (_("CGST"), "camt", 13, MONEY), (_("SGST"), "samt", 13, MONEY), (_("Cess"), "csamt", 10, MONEY),
		         (_("Total GST"), "total", 14, MONEY), (_("Supplier GSTIN"), "supplier_gstin", 18, None),
		         (_("GST Category"), "gst_category", 18, None), (_("Category"), "category", 16, None),
		         (_("Place of Supply"), "place_of_supply", 18, None), (_("ITC Classification"), "itc_classification", 18, None),
		         (_("Against"), "return_against", 16, None), (_("Note"), "note", 36, None)]
		irows = [dict(x, i=n, posting_date=getdate(x["posting_date"]) if x.get("posting_date") else None,
		              bill_date=getdate(x["bill_date"]) if x.get("bill_date") else None) for n, x in enumerate(itc, 1)]
		tot = {k: sum(flt(x.get(k)) for x in irows) for k in ("value", "intra", "inter", "iamt", "camt", "samt", "csamt", "total")}
		last = table(ws, r, icols, irows, totals=[(_("Total ({0} rows)").format(len(irows)), tot, "total", None)],
		             row_fill=lambda x: "dn" if flt(x.get("total")) < 0 or flt(x.get("value")) < 0 else None)
		finish(ws, r, len(icols), last - 1)

	# ---- one sheet per category × rate ----
	dcols = [("#", "i", 5, INT), (_("Purchase Invoice"), "name", 15, None), (_("Posting Date"), "posting_date", 12, DATE),
	         (_("Supplier"), "supplier_name", 30, None), (_("Supplier GSTIN"), "supplier_gstin", 18, None),
	         (_("Bill No"), "bill_no", 16, None), (_("Bill Date"), "bill_date", 12, DATE), (_("Type"), "doc_type", 11, None),
	         (_("Taxable Value"), "taxable", 16, MONEY), (_("CGST"), "cgst", 13, MONEY), (_("SGST"), "sgst", 13, MONEY),
	         (_("IGST"), "igst", 13, MONEY), (_("Cess"), "cess", 10, MONEY), (_("Total GST"), "total_tax", 14, MONEY),
	         (_("ITC Claimable"), "itc", 14, MONEY), (_("Not Claimable"), "no_itc", 14, MONEY)]
	used = set()
	for g in groups:
		name = _sheet_name(f"{g.category} {g.rate}", used)
		ws = wb.create_sheet(name)
		r = title(ws, _("{0} purchases at {1}").format(g.category, g.rate) + filt, period)
		rows = [dict(row, i=n) for n, row in enumerate(g.rows, 1)]
		last = table(ws, r, dcols, rows, totals=[
			(_("Invoices ({0})").format(g.inv.count), g.inv, "inv", None),
			(_("Less: Debit Notes ({0})").format(g.dn.count), g.dn, "dn", "991B1B"),
			(_("Net ({0} documents)").format(g.net.count), g.net, "total", None)],
			row_fill=lambda x: "dn" if x.get("is_return") else None)
		finish(ws, r, len(dcols), last - 3)

	# ---- Debit Notes: every purchase return on its own, subtotal per category × rate ----
	dn_groups = [g for g in groups if g.dn.count]
	if dn_groups:
		ws = wb.create_sheet(_("Debit Notes"))
		r = title(ws, _("Debit notes (purchase returns): less from purchases") + filt, period)
		ncols = [("#", "i", 5, INT), (_("Debit Note"), "name", 15, None), (_("Posting Date"), "posting_date", 12, DATE),
		         (_("Against Invoice"), "return_against", 15, None), (_("Supplier"), "supplier_name", 30, None),
		         (_("Supplier GSTIN"), "supplier_gstin", 18, None), (_("Bill No"), "bill_no", 15, None),
		         (_("Category"), "category", 14, None), (_("GST Rate"), "rate", 10, None),
		         (_("Taxable Value"), "taxable", 16, MONEY), (_("CGST"), "cgst", 13, MONEY), (_("SGST"), "sgst", 13, MONEY),
		         (_("IGST"), "igst", 13, MONEY), (_("Cess"), "cess", 10, MONEY), (_("Total GST"), "total_tax", 14, MONEY),
		         (_("ITC Claimable"), "itc", 14, MONEY), (_("Not Claimable"), "no_itc", 14, MONEY)]
		last = grouped_table(ws, r, ncols, [
			(_("{0} {1} — {2} debit note(s)").format(g.category, g.rate, g.dn.count),
			 [x for x in g.rows if x.is_return], g.dn, "dnsub", "991B1B") for g in dn_groups],
			all_dn, _("Total debit notes ({0})").format(all_dn.count))
		finish(ws, r, len(ncols), last)
		ws.auto_filter.ref = None

	# ---- All Invoices ----
	ws = wb.create_sheet(_("All Invoices"))
	r = title(ws, _("All purchase invoices and debit notes") + filt, period)
	icols = [("#", "i", 5, INT), (_("Purchase Invoice"), "name", 15, None), (_("Posting Date"), "posting_date", 12, DATE),
	         (_("Category"), "category", 14, None), (_("Supplier"), "supplier_name", 30, None),
	         (_("Supplier GSTIN"), "supplier_gstin", 18, None), (_("GST Category"), "gst_category", 18, None),
	         (_("Bill No"), "bill_no", 16, None), (_("Bill Date"), "bill_date", 12, DATE), (_("Type"), "doc_type", 11, None),
	         (_("Place of Supply"), "place_of_supply", 16, None), (_("Reverse Charge"), lambda x: _("Yes") if x.get("reverse_charge") else "", 9, None),
	         (_("ITC Classification"), "itc_classification", 18, None), (_("Taxable Value"), "taxable_value", 16, MONEY),
	         (_("CGST"), "camt", 13, MONEY), (_("SGST"), "samt", 13, MONEY), (_("IGST"), "iamt", 13, MONEY),
	         (_("Cess"), "csamt", 10, MONEY), (_("Total GST"), "total_gst", 14, MONEY), (_("Ineligible ITC"), "ineligible", 13, MONEY),
	         (_("Nil / Exempt"), "nil_exempt", 13, MONEY), (_("Non-GST"), "non_gst", 12, MONEY),
	         (_("Invoice Value"), "invoice_total", 15, MONEY), (_("GSTR-3B Rows"), "section_labels", 20, None),
	         (_("Note"), "note", 36, None)]
	inv_rows = [dict(row, i=n) for n, row in enumerate([x for x in data["invoices"] if x.get("category")], 1)]
	keys = ("taxable_value", "camt", "samt", "iamt", "csamt", "total_gst", "ineligible", "nil_exempt", "non_gst", "invoice_total")
	tot = {k: sum(flt(x.get(k)) for x in inv_rows) for k in keys}
	last = table(ws, r, icols, inv_rows, totals=[(_("Total ({0})").format(len(inv_rows)), tot, "total", None)],
	             row_fill=lambda x: "dn" if x.get("doc_type") == _("Debit Note") else None)
	finish(ws, r, len(icols), last - 1)

	# ---- Items ----
	ws = wb.create_sheet(_("Items"))
	r = title(ws, _("Item lines") + filt, period)
	tcols = [("#", "i", 5, INT), (_("Purchase Invoice"), "name", 15, None), (_("Posting Date"), "posting_date", 12, DATE),
	         (_("Category"), "category", 14, None), (_("Supplier"), "supplier_name", 28, None), (_("Supplier GSTIN"), "supplier_gstin", 18, None),
	         (_("Bill No"), "bill_no", 15, None), (_("Item Code"), "item_code", 18, None), (_("Item Name"), "item_name", 28, None),
	         (_("HSN/SAC"), "hsn", 11, None), (_("Qty"), "qty", 9, "#,##0.###"), (_("UOM"), "uom", 8, None), (_("Rate"), "rate_value", 12, MONEY),
	         (_("Taxable Value"), "taxable_value", 15, MONEY), (_("GST Treatment"), "gst_treatment", 13, None), (_("GST Rate"), "rate", 10, None),
	         (_("CGST"), "camt", 12, MONEY), (_("SGST"), "samt", 12, MONEY), (_("IGST"), "iamt", 12, MONEY), (_("Cess"), "csamt", 10, MONEY),
	         (_("ITC Claimable"), lambda x: _("Yes") if x.get("itc") else _("No"), 10, None),
	         (_("Expense Account"), "expense_account", 26, None)]
	it_rows = [dict(row, i=n, rate_value=row.get("rate_value", row.get("net_rate"))) for n, row in enumerate(data["items"], 1)]
	keys = ("taxable_value", "camt", "samt", "iamt", "csamt")
	tot = {k: sum(flt(x.get(k)) for x in it_rows) for k in keys}
	last = table(ws, r, tcols, it_rows, totals=[(_("Total ({0} lines)").format(len(it_rows)), tot, "total", None)])
	finish(ws, r, len(tcols), last - 1)

	# ---- GSTR-3B Figures (always the whole period) ----
	ws = wb.create_sheet(_("Purchase Rows Explained"))
	r = title(ws, _("The purchase rows of GSTR-3B, in plain words, with the documents behind each — whole period"), period)
	saved = data.get("saved_form") or {}
	fcols = [(_("GSTR-3B Row"), "label", 46, None), (_("What it is"), "help", 46, None), (_("Documents"), "docs", 10, INT),
	         (_("Taxable Value"), "txval", 16, MONEY), (_("Integrated Tax"), "iamt", 15, MONEY), (_("Central Tax"), "camt", 15, MONEY),
	         (_("State/UT Tax"), "samt", 15, MONEY), (_("Cess"), "csamt", 11, MONEY), (_("Intra-State"), "intra", 15, MONEY),
	         (_("Inter-State"), "inter", 15, MONEY)]
	if saved:
		fcols.append((_("Saved form {0}").format(saved.get("name")), "check", 40, None))
	frows = []
	for x in data["summary"]:
		k = x["key"]
		is5 = k.startswith("5")
		frows.append(dict(label=x["label"], help=SECTION_HELP.get(k), docs=None if k == "4C" else x["docs"],
		                  txval=x["txval"] if k == "3.1(d)" else None,
		                  **{t: (None if is5 else x[t]) for t in TAX_KEYS},
		                  intra=x["intra"] if is5 else None, inter=x["inter"] if is5 else None,
		                  check=_check_text(x, (saved.get("figures") or {}).get(k)) if saved else None, key=k))
	last = table(ws, r, fcols, frows, row_fill=lambda x: "total" if x["key"] == "4C" else None)
	finish(ws, r, len(fcols), last)
	ws.auto_filter.ref = None

	# ---- Check Before Filing ----
	if data["checks"]:
		ws = wb.create_sheet(_("Check Before Filing"))
		r = title(ws, _("Check before filing: correct these on the invoices, then rebuild") + filt, period)
		ccols = [(_("Severity"), "severity", 10, None), (_("Check"), "check", 38, None), (_("Purchase Invoice"), "name", 15, None),
		         (_("Posting Date"), "posting_date", 12, DATE), (_("Supplier"), "supplier_name", 28, None),
		         (_("Supplier GSTIN"), "supplier_gstin", 18, None), (_("Bill No"), "bill_no", 15, None), (_("Category"), "category", 14, None),
		         (_("GST"), "amount", 13, MONEY), (_("What to do"), "detail", 60, None)]
		last = table(ws, r, ccols, data["checks"], row_fill=lambda x: "err" if x["severity"] == _("Error") else "warn")
		finish(ws, r, len(ccols), last)

	if data["others"]:
		ws = wb.create_sheet(_("Journal Entries & BoE"))
		r = title(ws, _("ITC reversals / reclaims and imports"), period)
		ocols = [(_("GSTR-3B Row"), "section_label", 12, None), (_("Document Type"), "doctype", 15, None), (_("Document"), "name", 18, None),
		         (_("Posting Date"), "posting_date", 12, DATE), (_("Voucher Type"), "voucher_type", 22, None), (_("Reason"), "reason", 30, None),
		         (_("IGST"), "iamt", 13, MONEY), (_("CGST"), "camt", 13, MONEY), (_("SGST"), "samt", 13, MONEY), (_("Cess"), "csamt", 10, MONEY),
		         (_("Remarks"), "remarks", 40, None)]
		last = table(ws, r, ocols, data["others"])
		finish(ws, r, len(ocols), last)

	if data["excluded"]:
		ws = wb.create_sheet(_("Not in GSTR-3B"))
		r = title(ws, _("Purchase invoices GSTR-3B leaves out, and why") + filt, period)
		xcols = [("#", "i", 5, INT), (_("Purchase Invoice"), "name", 15, None), (_("Type"), "doc_type", 11, None),
		         (_("Posting Date"), "posting_date", 12, DATE), (_("Supplier"), "supplier_name", 28, None),
		         (_("Supplier GSTIN"), "supplier_gstin", 18, None), (_("Company GSTIN on Invoice"), "company_gstin", 18, None),
		         (_("Bill No"), "bill_no", 15, None), (_("Total GST"), "total_gst", 13, MONEY),
		         (_("Invoice Value"), "invoice_total", 15, MONEY), (_("Why"), "reason", 60, None)]
		xgroups = []
		for reason, rows in excluded_by_reason(data["excluded"]):
			xgroups.append((_("{0} — {1} document(s)").format(reason, len(rows)), rows,
			                {"total_gst": sum(flt(x.total_gst) for x in rows), "invoice_total": sum(flt(x.invoice_total) for x in rows)},
			                "warn", "92400E"))
		last = grouped_table(ws, r, xcols, xgroups,
		                     {"total_gst": sum(flt(x.total_gst) for x in data["excluded"]),
		                      "invoice_total": sum(flt(x.invoice_total) for x in data["excluded"])},
		                     _("Total not in GSTR-3B ({0})").format(len(data["excluded"])))
		finish(ws, r, len(xcols), last)
		ws.auto_filter.ref = None
	return wb


def excluded_by_reason(excluded):
	"""[(reason, rows)] in first-seen order — the reconciliation breakdown of what GSTR-3B leaves out."""
	out = OrderedDict()
	for x in excluded:
		out.setdefault(x.reason, []).append(x)
	return list(out.items())


def _sheet_name(text, used):
	name = re.sub(r"[\[\]:*?/\\]", "-", text)[:31]
	base, n = name, 2
	while name.lower() in used:
		name = f"{base[:28]} {n}"
		n += 1
	used.add(name.lower())
	return name


def _check_text(s, f):
	if f is None:
		return ""
	keys = [k for k in ("txval", "iamt", "camt", "samt", "csamt", "intra", "inter") if k in f]
	diff = [k for k in keys if abs(flt(s.get(k)) - flt(f.get(k))) > 0.01]
	if not diff:
		return _("Matches")
	return _("Differs ({0}): save the GSTR-3B form again to rebuild it").format(
		", ".join(f"{k} {flt(f.get(k), 2)}" for k in diff))
