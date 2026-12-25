"""One bank receipt / payment is not entered twice (docs/payment-duplicate.md).

A reference number (UTR, cheque) may be on several Payment Entries, because one receipt can be entered in parts. What they
add up to must not be more than what the bank line with that reference shows. Without a bank line yet, the same party with
the same amount is taken as a duplicate. The Red Flags page uses the same rule (`flagged_groups`).
"""

import re

import frappe
from frappe import _
from frappe.utils import flt, fmt_money, formatdate, get_link_to_form

MIN_LENGTH = 6      # shorter references ("cash", "NA", "1234") say nothing
UTR_LENGTH = 10     # shorter ones are cheque numbers: two parties can have the same one, so only one party is compared
TOLERANCE = 1       # rupee, for rounding
TITLE = "Reference already used"


def norm(ref):
	"""'IN4263 4853-635311' → 'IN42634853635311'; '' when it is too short, has no number in it, or Excel spoiled it
	('1.12E+11'). Zeros in front are left out: Excel drops them from bank statements."""
	if re.match(r"^\s*\d(\.\d+)?E\+\d+\s*$", ref or "", re.I):
		return ""
	ref = re.sub(r"[^A-Z0-9]", "", (ref or "").upper())
	return ref.lstrip("0") if len(ref) >= MIN_LENGTH and re.search(r"[1-9]", ref) else ""


def bank_side(row):
	"""What reaches or leaves the bank."""
	return flt(row.received_amount if row.payment_type == "Receive" else row.paid_amount)


def bank_amount(lines, payment_type):
	"""Total of the bank lines of one reference in this direction. The same line uploaded twice counts once.
	None: the bank has no such line (yet)."""
	seen = {}
	for t in lines:
		amount = flt(t.deposit if payment_type == "Receive" else t.withdrawal)
		if amount > 0:
			seen[(t.bank_account, str(t.date), amount, (t.description or "").strip())] = amount
	return sum(seen.values()) if seen else None


def is_duplicate(entry, others, bank):
	"""entry was entered although `others` (same reference and direction) are there: is it the same money again?"""
	if len(norm(entry.reference_no)) < UTR_LENGTH:
		others = [o for o in others if o.party == entry.party]
	if not others:
		return False
	if bank is not None:
		return bank_side(entry) + sum(bank_side(o) for o in others) > bank + TOLERANCE
	return any(o.party == entry.party and abs(bank_side(o) - bank_side(entry)) < 0.01 for o in others)


# ------------------------------------------------------------------ Payment Entry
def _others(doc, ref):
	return frappe.db.sql("""SELECT name, party, party_name, posting_date, payment_type, paid_amount, received_amount, reference_no, custom_bulk_payment
		FROM `tabPayment Entry` WHERE docstatus = 1 AND company = %s AND payment_type = %s AND name != %s
			AND TRIM(LEADING '0' FROM REGEXP_REPLACE(IFNULL(reference_no, ''), '[^A-Za-z0-9]', '')) = %s ORDER BY creation""",
		(doc.company, doc.payment_type, doc.name or "", ref), as_dict=True)


def _bank_lines(ref):
	return frappe.db.sql("""SELECT bank_account, date, deposit, withdrawal, description FROM `tabBank Transaction`
		WHERE docstatus = 1 AND TRIM(LEADING '0' FROM REGEXP_REPLACE(IFNULL(reference_number, ''), '[^A-Za-z0-9]', '')) = %s""", ref, as_dict=True)


def _list(rows):
	return "<ul>" + "".join("<li>{0}: {1}, {2}, {3}</li>".format(get_link_to_form("Payment Entry", o.name),
		frappe.utils.escape_html(o.party_name or o.party or ""), fmt_money(bank_side(o), currency="INR"), formatdate(o.posting_date)) for o in rows) + "</ul>"


def _check(doc):
	"""(blocked, message) or None when the reference is fine."""
	ref = norm(doc.reference_no)
	if not ref or doc.payment_type not in ("Receive", "Pay") or not doc.party:
		return None
	others = _others(doc, ref)
	shown = frappe.utils.escape_html(doc.reference_no)
	if others:
		bank = bank_amount(_bank_lines(ref), doc.payment_type)
		if is_duplicate(doc, others, bank):
			if len(ref) < UTR_LENGTH:
				others = [o for o in others if o.party == doc.party]
			total = bank_side(doc) + sum(bank_side(o) for o in others)
			if bank is None:
				why = _("The same party and the same amount are already entered with reference {0}:").format(shown)
				do = _("If these are really two parts of one bank amount, upload the bank statement first, or use one payment for all the invoices.")
			else:
				why = _("Reference {0} is already entered:").format(shown)
				do = _("The bank shows {0} for it, but with this payment the entries would be {1}.").format(
					fmt_money(bank, currency="INR"), fmt_money(total, currency="INR"))
			return True, why + _list(others) + do
		if bank is None:
			# the entries of one Bulk Payment share the reference on purpose; a cheque number of another party says nothing
			others = [o for o in others if not (doc.get("custom_bulk_payment") and o.custom_bulk_payment == doc.custom_bulk_payment)
				and (len(ref) >= UTR_LENGTH or o.party == doc.party)]
			if others:
				return False, _("Reference {0} is already used here:").format(shown) + _list(others) + _("This is fine if one bank amount is entered in parts. Otherwise please check before you submit.")
	if len(ref) >= UTR_LENGTH:
		journals = frappe.db.sql_list("""SELECT name FROM `tabJournal Entry` WHERE docstatus = 1 AND company = %s
			AND TRIM(LEADING '0' FROM REGEXP_REPLACE(IFNULL(cheque_no, ''), '[^A-Za-z0-9]', '')) = %s ORDER BY creation LIMIT 5""", (doc.company, ref))
		if journals:
			return False, _("Reference {0} is already used in: {1}. Please check that the same money is not entered twice.").format(
				shown, ", ".join(get_link_to_form("Journal Entry", j) for j in journals))
	return None


def warn_on_save(doc, method=None):
	"""Draft saved: only tells. The block comes on submit."""
	if doc.docstatus != 0:
		return
	found = _check(doc)
	if found:
		message = found[1] + ("<br><b>" + _("It can't be submitted like this.") + "</b>" if found[0] else "")
		frappe.msgprint(message, title=_(TITLE), indicator="orange")


def block_on_submit(doc, method=None):
	found = _check(doc)
	if found and found[0]:
		# saved and submitted in one go: don't show the draft's notice as well
		frappe.local.message_log = [m for m in frappe.local.message_log if m.get("title") != _(TITLE)]
		frappe.throw(found[1], title=_("This payment is already entered"))


# ------------------------------------------------------------------ Red Flags page
def flagged_groups():
	"""(groups, fine): entries whose reference is used for more money than the bank shows, as {key: [names]}, and the
	names whose shared reference is within the bank amount (genuine parts)."""
	by_ref, lines, groups, fine = {}, {}, {}, set()
	for r in frappe.db.sql("""SELECT name, company, party, payment_type, paid_amount, received_amount, reference_no FROM `tabPayment Entry`
			WHERE docstatus = 1 AND payment_type IN ('Receive', 'Pay') AND IFNULL(party, '') != '' AND LENGTH(IFNULL(reference_no, '')) >= %s
			ORDER BY creation""", MIN_LENGTH, as_dict=True):
		ref = norm(r.reference_no)
		if ref:
			by_ref.setdefault((ref, r.company, r.payment_type, r.party if len(ref) < UTR_LENGTH else ""), []).append(r)
	by_ref = {k: v for k, v in by_ref.items() if len(v) > 1}
	if not by_ref:
		return groups, fine
	for t in frappe.db.sql("""SELECT reference_number, bank_account, date, deposit, withdrawal, description FROM `tabBank Transaction`
			WHERE docstatus = 1 AND IFNULL(reference_number, '') != ''""", as_dict=True):
		lines.setdefault(norm(t.reference_number), []).append(t)
	for key, rows in by_ref.items():
		bank = bank_amount(lines.get(key[0], []), key[2])
		if any(is_duplicate(r, rows[:i], bank) for i, r in enumerate(rows)):
			groups["|".join(key)] = [r.name for r in rows]
		elif bank is not None:
			fine.update(r.name for r in rows)
	return groups, fine
