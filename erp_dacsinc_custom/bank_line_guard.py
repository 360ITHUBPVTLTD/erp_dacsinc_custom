"""A bank statement line is loaded once, and on the right side (docs/bank-line-check.md).

On Bank Transaction itself, so it covers every way a line is made: statement upload, typed by hand, API. In an upload only
the refused lines stay out, the others are loaded. Lines that are there already are never touched.
"""

import re

import frappe
from frappe import _
from frappe.utils import flt, fmt_money, format_date, get_link_to_form

SPOILED = re.compile(r"^\d(\.\d+)?E\+?\d+$", re.I)   # what Excel makes of a long number: 1.12E+11


def norm_ref(ref):
	"""Reference without spaces, dashes and zeros in front (Excel drops them). '' when it is blank or spoiled by Excel."""
	ref = re.sub(r"\s+", "", str(ref or ""))
	return "" if SPOILED.match(ref) else re.sub(r"[^A-Z0-9]", "", ref.upper()).lstrip("0")


def norm_text(text):
	return re.sub(r"\s+", "", text or "").upper()


def side_of(description):
	"""'in' / 'out' when the bank's own words say it clearly, else None."""
	text = norm_text(description)
	if re.search(r"RETURN|REVERS|REJECT", text):
		return None
	if re.match(r"(NEFT|RTGS|IMPS)[-/]?CR[-/]", text):
		return "in"
	if re.match(r"(NEFT|RTGS|IMPS)[-/]?O/W[-/]", text) or text.startswith("CASHWITHDRA"):
		return "out"
	return None


def same_line(a, b):
	"""Of two lines with the same bank account, date and amounts: is it the same line? The reference decides; the
	description only when one of the references is blank or spoiled."""
	ref_a, ref_b = norm_ref(a.reference_number), norm_ref(b.reference_number)
	if ref_a and ref_b:
		return ref_a == ref_b
	text = norm_text(a.description)
	return bool(text) and text == norm_text(b.description)


def check(doc, method=None):
	"""validate: a new line, or a draft being saved / submitted. Matching a submitted line with payments does not come here."""
	deposit, withdrawal = flt(doc.deposit, 2), flt(doc.withdrawal, 2)
	if not doc.bank_account or not doc.date or not (deposit or withdrawal):
		return
	side = side_of(doc.description)
	if (side == "in" and withdrawal and not deposit) or (side == "out" and deposit and not withdrawal):
		frappe.throw((_("The description says money received, but the amount is in Withdrawal. Please check the column: {0}") if side == "in"
			else _("The description says money paid, but the amount is in Deposit. Please check the column: {0}")).format(
				frappe.utils.escape_html(doc.description)), title=_("Bank line on the wrong side"))

	for other in frappe.db.sql("""SELECT name, reference_number, description, creation FROM `tabBank Transaction`
			WHERE docstatus < 2 AND bank_account = %s AND date = %s AND ROUND(deposit, 2) = %s AND ROUND(withdrawal, 2) = %s AND name != %s
			ORDER BY creation""", (doc.bank_account, doc.date, deposit, withdrawal, doc.name or ""), as_dict=True):
		if same_line(doc, other):
			frappe.throw(_("This bank line is already there: {0}, entered on {1}. Date {2}, {3} {4}, reference {5}.").format(
				get_link_to_form("Bank Transaction", other.name), format_date(other.creation), format_date(doc.date),
				_("received") if deposit else _("paid"), fmt_money(deposit or withdrawal, currency="INR"),
				frappe.utils.escape_html(other.reference_number or "-")), title=_("Bank line already loaded"))


# ------------------------------------------------------------------ Red Flags page
def wrong_side_lines():
	"""Lines loaded on the wrong side before this check was there."""
	out = []
	for r in frappe.db.sql("""SELECT name, date, deposit, withdrawal, deposit + withdrawal AS amount, description AS subject, status, reference_number AS ref
			FROM `tabBank Transaction` WHERE docstatus = 1 ORDER BY deposit + withdrawal DESC""", as_dict=True):
		side = side_of(r.subject)
		if (side == "in" and flt(r.withdrawal) and not flt(r.deposit)) or (side == "out" and flt(r.deposit) and not flt(r.withdrawal)):
			r.loaded = _("Money out") if side == "in" else _("Money in")
			r.should = _("Money in") if side == "in" else _("Money out")
			out.append(r)
	return out
