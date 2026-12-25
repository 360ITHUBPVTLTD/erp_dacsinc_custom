"""Red Flags page (/app/red-flags, docs/red-flags.md): what management should look at, module by module.

Read-only: it never changes a document. Every flag is one entry in FLAGS below — add, change or remove one there and the
page, the counts and the Excel follow.
"""

import html
import io
import re
from difflib import SequenceMatcher

import frappe
from frappe import _
from frappe.utils import add_days, cint, flt, format_datetime, getdate, now_datetime, nowdate

from erp_dacsinc_custom.bank_line_guard import wrong_side_lines

PAGE = "red-flags"
CACHE_KEY = "red_flags_summary"
CACHE_SECONDS = 600

# after how many days something becomes a flag
LIMITS = {
	"quotation_draft": 7, "approval": 2, "mr": 7, "embroidery": 7, "receipt_unbilled": 15, "delivery_unbilled": 3, "irn": 2,
	"unallocated": 7, "late_entry": 15, "statement": 5, "recent": 30, "traded": 60, "expired_quotation": 90,
}
BIG_OVERDUE = 100000   # customers owing more than this should have a credit limit
WRONG_SIDE_FROM = 1000   # smaller ledger differences are left out
EWAY_FROM = 50000   # an e-Way Bill is needed above this invoice value

TABS = {
	"crm": _("CRM"), "operations": _("Operations"), "accounts": _("Accounts"), "bank": _("Bank & Entries"), "stores": _("Stores"), "master": _("Master Data"),
}


def _params():
	today = getdate(nowdate())
	out = {k: getdate(add_days(today, -v)) for k, v in LIMITS.items()}
	return dict(out, today=today, next7=getdate(add_days(today, 7)), big_overdue=BIG_OVERDUE, eway=EWAY_FROM, late_days=LIMITS["late_entry"])


# ------------------------------------------------------------------ flags that need more than one query
def _norm(name):
	"""Company name without punctuation and legal endings: 'A J Textiles Pvt. Ltd' → 'ajtextiles'."""
	words = re.sub(r"[^a-z0-9]+", " ", (name or "").lower().replace("&", " and ")).split()
	return "".join(w for w in words if w not in ("pvt", "private", "ltd", "limited", "llp", "and", "the"))


def _alike(a, b):
	"""Same name, or one small typing difference. Different numbers are different places ('Store 1' / 'Store 2')."""
	if a == b:
		return bool(a)
	return re.sub(r"\D", "", a) == re.sub(r"\D", "", b) and abs(len(a) - len(b)) <= 2 and SequenceMatcher(None, a, b).ratio() >= 0.95


def _same_gstin(doctype, alike):
	"""Parties sharing a GSTIN: with nearly the same name (one party entered twice), or with other names (branches)."""
	field = "customer_name" if doctype == "Customer" else "supplier_name"
	groups = {}
	for r in frappe.db.sql(f"""SELECT name, {field} AS title, gstin, mobile_no, creation, owner FROM `tab{doctype}`
			WHERE disabled = 0 AND IFNULL(gstin, '') != '' ORDER BY gstin, {field}""", as_dict=True):
		r.norm = _norm(r.title)
		groups.setdefault(r.gstin, []).append(r)
	out = []
	for gstin, rows in groups.items():
		if len(rows) < 2:
			continue
		sets = []
		for r in rows:
			hit = next((s for s in sets if any(_alike(r.norm, x.norm) for x in s)), None)
			hit.append(r) if hit else sets.append([r])
		if alike:
			for i, s in enumerate(s for s in sets if len(s) > 1):
				out += [dict(r, grp=f"{gstin}-{i}") for r in s]
		elif len(sets) > 1:
			out += [dict(r, grp=gstin) for r in rows]
	return out


def _no_irn(p):
	"""B2B invoices without an e-Invoice, from the day e-Invoicing applies (GST Settings)."""
	start = frappe.db.get_single_value("GST Settings", "e_invoice_applicable_from")
	if not start or not cint(frappe.db.get_single_value("GST Settings", "enable_e_invoice")):
		return []
	return frappe.db.sql("""SELECT name, customer_name AS party, posting_date AS date, DATEDIFF(%(today)s, posting_date) AS days,
			billing_address_gstin AS gstin, ABS(base_grand_total) AS amount, IF(is_return = 1, 'Credit Note', 'Invoice') AS kind, owner AS person
		FROM `tabSales Invoice` WHERE docstatus = 1 AND IFNULL(irn, '') = '' AND IFNULL(billing_address_gstin, '') != ''
			AND billing_address_gstin != IFNULL(company_gstin, '') AND is_opening != 'Yes' AND posting_date >= %(start)s AND posting_date < %(irn)s
		ORDER BY posting_date""", dict(p, start=start), as_dict=True)


def _cancelled(p):
	out = []
	for dt, party in (("Sales Order", "customer_name"), ("Sales Invoice", "customer_name"), ("Purchase Order", "supplier_name"), ("Purchase Invoice", "supplier_name")):
		out += frappe.db.sql(f"""SELECT '{dt}' AS doctype, d.name, d.{party} AS party, DATE(d.modified) AS date, d.base_grand_total AS amount,
				d.modified_by AS person, (SELECT x.name FROM `tab{dt}` x WHERE x.amended_from = d.name LIMIT 1) AS amended
			FROM `tab{dt}` d WHERE d.docstatus = 2 AND d.modified >= %(recent)s""", p, as_dict=True)
	return sorted(out, key=lambda r: -flt(r.amount))


def _statement_accounts():
	"""Bank ledgers that have a statement loaded: {ledger: (bank account, last statement date)}."""
	return {r[0]: (r[1], r[2]) for r in frappe.db.sql("""SELECT b.account, b.name, MAX(t.date) FROM `tabBank Account` b
		JOIN `tabBank Transaction` t ON t.bank_account = b.name AND t.docstatus = 1 WHERE b.is_company_account = 1 GROUP BY b.name""")}


def _bank_lines_twice(p):
	"""Bank lines that are there two or more times (same account, date, amounts and description), with the copy to keep:
	the one matched already, else the one uploaded first."""
	rows = frappe.db.sql("""SELECT x.k AS grp, t.name, t.date, t.description AS subject, t.deposit AS in_amt, t.withdrawal AS out_amt, t.status,
			DATE(t.creation) AS uploaded, t.unallocated_amount AS still_open
		FROM `tabBank Transaction` t JOIN (SELECT MD5(CONCAT_WS('|', bank_account, date, deposit, withdrawal, TRIM(description))) AS k FROM `tabBank Transaction`
			WHERE docstatus = 1 AND LENGTH(IFNULL(description, '')) > 12 GROUP BY k HAVING COUNT(*) > 1) x
			ON x.k = MD5(CONCAT_WS('|', t.bank_account, t.date, t.deposit, t.withdrawal, TRIM(t.description)))
		WHERE t.docstatus = 1 ORDER BY GREATEST(t.deposit, t.withdrawal) DESC, x.k, t.unallocated_amount, t.creation, t.name""", as_dict=True)
	seen = set()
	for r in rows:   # in each group the first row is the one to keep
		if r.grp not in seen:
			seen.add(r.grp)
			r.suggest = _("Keep this one")
		elif flt(r.still_open) == flt(r.in_amt) + flt(r.out_amt):
			r.suggest = _("Extra copy, can be cancelled")
		else:
			r.suggest = _("Extra copy, but matched: undo that first")
	return rows


def _payment_twice(p):
	"""Same reference for more money than the bank shows (payment_duplicate.py), and same party, day and amount."""
	from erp_dacsinc_custom.payment_duplicate import flagged_groups
	groups, fine = flagged_groups()
	taken = {n for names in groups.values() for n in names}
	same_day = {}
	for r in frappe.db.sql("""SELECT CONCAT_WS('|', p.party, p.paid_amount, p.posting_date, p.payment_type) AS grp, p.name
			FROM `tabPayment Entry` p JOIN (SELECT party, paid_amount, posting_date, payment_type FROM `tabPayment Entry`
				WHERE docstatus < 2 AND IFNULL(party, '') != '' GROUP BY 1, 2, 3, 4 HAVING COUNT(*) > 1) x
				ON x.party = p.party AND x.paid_amount = p.paid_amount AND x.posting_date = p.posting_date AND x.payment_type = p.payment_type
			WHERE p.docstatus < 2 ORDER BY p.name""", as_dict=True):
		same_day.setdefault(r.grp, []).append(r.name)
	for key, names in same_day.items():
		if not (set(names) <= fine or set(names) <= taken):
			groups[key] = names
	names = {n for v in groups.values() for n in v}
	if not names:
		return []
	info = {r.name: r for r in frappe.db.sql("""SELECT name, IF(payment_type = 'Receive', 'Received', 'Paid') AS kind, party_name AS party, posting_date AS date,
			reference_no AS ref, IF(clearance_date IS NULL, 'Not matched', 'Matched') AS matched, paid_amount AS amount, owner AS person
		FROM `tabPayment Entry` WHERE name IN %s""", (tuple(names),), as_dict=True)}
	out, seen = [], set()
	for key, group in sorted(groups.items(), key=lambda g: (-max(flt(info[n].amount) for n in g[1]), g[0])):
		for n in group:
			if n not in seen:   # one payment is listed once
				seen.add(n)
				out.append(dict(info[n], grp=key))
	return out


def _bank_unmatched(p):
	rows = frappe.db.sql("""SELECT name, date, DATEDIFF(%(today)s, date) AS days, IF(deposit > 0, 'Received', 'Paid') AS kind, description AS subject, unallocated_amount AS amount
		FROM `tabBank Transaction` WHERE docstatus = 1 AND unallocated_amount > 0.5 ORDER BY unallocated_amount DESC""", p, as_dict=True)
	extra = {r.name for r in _bank_lines_twice(p) if r.suggest != _("Keep this one")}
	for r in rows:
		r.note = _("Extra copy") if r.name in extra else None
	return rows


def _bank_unmatched_hint(rows):
	n = [flt(r["amount"]) for r in rows if r.get("note")]
	return _("{0} of these are extra copies from a statement uploaded twice. Without them, {1} lines are really pending. See: Bank statement line loaded twice.").format(
		len(n), len(rows) - len(n)) if n else ""


def _not_in_bank(p):
	"""Bank entries in the books, up to the last statement date, that no statement line was matched to."""
	out = []
	for account, (_bank, upto) in _statement_accounts().items():
		q = dict(p, account=account, upto=upto)
		out += frappe.db.sql("""SELECT 'Payment Entry' AS doctype, name, posting_date AS date, DATEDIFF(%(today)s, posting_date) AS days, party_name AS party,
				IF(paid_to = %(account)s, 'Received', 'Paid') AS kind, IF(paid_to = %(account)s, received_amount, paid_amount) AS amount, reference_no AS ref, owner AS person
			FROM `tabPayment Entry` WHERE docstatus = 1 AND clearance_date IS NULL AND %(account)s IN (paid_from, paid_to) AND posting_date <= %(upto)s
			UNION ALL SELECT 'Journal Entry', j.name, j.posting_date, DATEDIFF(%(today)s, j.posting_date), COALESCE(NULLIF(j.pay_to_recd_from, ''), j.title),
				IF(SUM(d.debit - d.credit) > 0, 'Received', 'Paid'), ABS(SUM(d.debit - d.credit)), j.cheque_no, j.owner
			FROM `tabJournal Entry` j JOIN `tabJournal Entry Account` d ON d.parent = j.name AND d.account = %(account)s
			WHERE j.docstatus = 1 AND j.is_opening != 'Yes' AND j.clearance_date IS NULL AND j.posting_date <= %(upto)s GROUP BY j.name""", q, as_dict=True)
	return sorted(out, key=lambda r: -flt(r.amount))


def _statement_old(p):
	"""Company bank accounts whose last statement line is old (or none loaded), when the ledger is in use."""
	have = _statement_accounts()
	rows = frappe.db.sql("""SELECT b.name, b.account, MAX(g.posting_date) AS last_entry FROM `tabBank Account` b
		JOIN `tabGL Entry` g ON g.account = b.account AND g.is_cancelled = 0 AND g.is_opening != 'Yes' WHERE b.is_company_account = 1 GROUP BY b.name""", as_dict=True)
	out = []
	for r in rows:
		last = have.get(r.account, (None, None))[1]
		if not last or last < p["statement"]:
			by = frappe.db.sql("SELECT owner FROM `tabBank Transaction` WHERE bank_account = %s AND docstatus = 1 ORDER BY creation DESC LIMIT 1", r.name)
			out.append(dict(r, date=last, days=(p["today"] - last).days if last else None, person=by[0][0] if by else None))
	return out


def _ledger_side(p):
	"""Ledgers whose balance is on the side it should not be. Differences that are normal either way are left out."""
	out = []
	for r in frappe.db.sql("""SELECT a.name, a.root_type, a.account_type, SUM(g.debit - g.credit) AS bal, MAX(g.posting_date) AS date
			FROM `tabGL Entry` g JOIN tabAccount a ON a.name = g.account WHERE g.is_cancelled = 0
				AND IFNULL(a.account_type, '') NOT IN ('Cash', 'Bank', 'Receivable', 'Payable', 'Round Off', 'Stock Adjustment', 'Accumulated Depreciation', 'Temporary')
			GROUP BY a.name""", as_dict=True):
		debit_side = r.root_type in ("Asset", "Expense")
		if abs(flt(r.bal)) >= WRONG_SIDE_FROM and (flt(r.bal) < 0) == debit_side:
			out.append(dict(r, amount=abs(flt(r.bal)), is_now=_("Credit") if debit_side else _("Debit"), should=_("Debit") if debit_side else _("Credit")))
	out.sort(key=lambda r: -r["amount"])
	return _with_entry(out, {r["name"]: e for r in out if (e := _biggest_entry(r["name"], "credit" if flt(r["bal"]) < 0 else "debit"))})


def _owners(pairs):
	"""{(DocType, name): owner} of documents."""
	by, out = {}, {}
	for dt, name in pairs:
		if dt and name:
			by.setdefault(dt, set()).add(name)
	for dt, names in by.items():
		out.update({(dt, n): o for n, o in frappe.db.sql(f"SELECT name, owner FROM `tab{dt}` WHERE name IN %s", (tuple(names),))})
	return out


def _with_entry(rows, entries):
	"""Put one ledger entry (the one to look at first) and who entered it on each row; entries: {row name: entry}."""
	who = _owners((e.voucher_type, e.voucher_no) for e in entries.values())
	for r in rows:
		e = entries.get(r["name"])
		if e:
			r.update(entry_type=e.voucher_type, entry=e.voucher_no, entry_date=e.date, entry_amount=e.amount, person=who.get((e.voucher_type, e.voucher_no)))
	return rows


def _biggest_entry(account, side):
	"""The biggest voucher on one side ("debit" / "credit") of a ledger."""
	found = frappe.db.sql(f"""SELECT voucher_type, voucher_no, MIN(posting_date) AS date, SUM({side}) AS amount FROM `tabGL Entry`
		WHERE is_cancelled = 0 AND account = %s GROUP BY voucher_type, voucher_no ORDER BY amount DESC LIMIT 1""", account, as_dict=True)
	return found[0] if found and flt(found[0].amount) else None


def _paid_extra(party_type):
	"""Parties whose balance is on the other side: we paid a supplier, or a customer paid us, more than was billed."""
	field = "customer_name" if party_type == "Customer" else "supplier_name"

	def rows(p):
		out = frappe.db.sql(f"""SELECT s.name, s.{field} AS party, -SUM(p.amount) AS amount FROM `tabPayment Ledger Entry` p JOIN `tab{party_type}` s ON s.name = p.party
			WHERE p.delinked = 0 AND p.party_type = %s GROUP BY s.name HAVING amount > 1 ORDER BY amount DESC""", party_type, as_dict=True)
		entries = {}
		for e in frappe.db.sql("""SELECT party, against_voucher_type AS voucher_type, against_voucher_no AS voucher_no, MIN(posting_date) AS date, -SUM(amount) AS amount
				FROM `tabPayment Ledger Entry` WHERE delinked = 0 AND party_type = %s GROUP BY 1, 2, 3 HAVING amount > 0.005 ORDER BY amount DESC""", party_type, as_dict=True):
			entries.setdefault(e.party, e)
		return _with_entry(out, entries)
	return rows


def _negative_cash(p):
	"""Cash and wallet ledgers below zero, the day they last went below, and the biggest payment out."""
	out = frappe.db.sql("""SELECT a.name, SUM(g.debit - g.credit) AS amount FROM `tabGL Entry` g JOIN tabAccount a ON a.name = g.account
		WHERE g.is_cancelled = 0 AND (a.account_type = 'Cash' OR (a.account_type = 'Bank' AND a.name LIKE '%%Wallet%%')) GROUP BY a.name HAVING amount < -1 ORDER BY amount""", as_dict=True)
	for r in out:
		balance = 0
		for day, change in frappe.db.sql("SELECT posting_date, SUM(debit - credit) FROM `tabGL Entry` WHERE is_cancelled = 0 AND account = %s GROUP BY 1 ORDER BY 1", r.name):
			was, balance = balance, balance + flt(change)
			if balance < -1 and was >= -1:
				r.date = day
	return _with_entry(out, {r.name: e for r in out if (e := _biggest_entry(r.name, "credit"))})


def _opening_parts(p):
	"""What was entered against Temporary Opening, by kind. have − owe over all kinds is the difference to be found."""
	kinds = {"Receivable": _("Customers' old balances"), "Payable": _("Suppliers' old balances"), "Fixed Asset": _("Fixed assets"), "Bank": _("Bank balance")}
	other = dict(frappe.db.sql("""SELECT d.parent, GROUP_CONCAT(DISTINCT IF(IFNULL(a.account_type, '') IN ('Receivable', 'Payable', 'Fixed Asset', 'Bank'), a.account_type, 'Other'))
		FROM `tabJournal Entry Account` d JOIN tabAccount a ON a.name = d.account WHERE d.docstatus = 1 AND IFNULL(a.account_type, '') != 'Temporary'
			AND d.parent IN (SELECT voucher_no FROM `tabGL Entry` g JOIN tabAccount t ON t.name = g.account WHERE t.account_type = 'Temporary' AND g.is_cancelled = 0)
		GROUP BY d.parent"""))
	out, entries = {}, {}
	for e in frappe.db.sql("""SELECT g.voucher_type, g.voucher_no, DATE(MIN(g.creation)) AS date, SUM(g.debit) AS debit, SUM(g.credit) AS credit
			FROM `tabGL Entry` g JOIN tabAccount a ON a.name = g.account WHERE g.is_cancelled = 0 AND a.account_type = 'Temporary' GROUP BY 1, 2""", as_dict=True):
		stock = e.voucher_type in ("Stock Reconciliation", "Stock Entry")
		name = _("Stock") if stock else kinds.get(other.get(e.voucher_no)) or _("Loans, taxes, capital and others")
		r = out.setdefault(name, dict(name=name, have=0, owe=0, n=0))
		r["have"] += flt(e.credit)
		r["owe"] += flt(e.debit)
		r["n"] += 1
		e.amount = max(flt(e.debit), flt(e.credit))
		if name not in entries or e.amount > entries[name].amount:
			entries[name] = e
	have, owe, n = (sum(r[k] for r in out.values()) for k in ("have", "owe", "n"))
	if abs(have - owe) <= 1:
		return []
	rows = _with_entry(sorted(out.values(), key=lambda r: -max(r["have"], r["owe"])), entries)
	return rows + [dict(name=_("TOTAL"), have=have, owe=owe, n=n, amount=have - owe)]   # the difference belongs to the total only


def _wrong_gst(p):
	"""CGST / SGST charged to another state, or IGST inside the state (SEZ and exports are IGST anyway)."""
	out = []
	for dt, party, gstin, tax in (("Sales Invoice", "customer_name", "NULLIF(place_of_supply, '')", "Sales"), ("Purchase Invoice", "supplier_name", "NULLIF(supplier_gstin, '')", "Purchase")):
		out += frappe.db.sql(f"""SELECT '{dt}' AS doctype, d.name, d.{party} AS party, d.posting_date AS date, d.base_grand_total AS amount, d.owner AS person,
				IF(LEFT({gstin}, 2) = LEFT(d.company_gstin, 2), 'IGST inside the state', 'CGST / SGST to another state') AS note
			FROM `tab{dt}` d WHERE d.docstatus = 1 AND d.is_opening != 'Yes' AND IFNULL(d.company_gstin, '') != '' AND {gstin} IS NOT NULL
				AND d.gst_category NOT IN ('SEZ', 'Overseas', 'Deemed Export') AND EXISTS (SELECT 1 FROM `tab{tax} Taxes and Charges` t
					WHERE t.parent = d.name AND t.parenttype = '{dt}' AND t.tax_amount != 0
						AND t.account_head LIKE IF(LEFT({gstin}, 2) = LEFT(d.company_gstin, 2), '%%IGST%%', '%%CGST%%'))""", p, as_dict=True)
	return out


def _raw_material(kind):
	"""Open SCO POs whose raw material sent (net of returns) differs from what they need, with the items and the value.
	Same rule as the Jobber Tracker (jobber_report.RM_TOL)."""
	def rows(p):
		out = {}
		for r in frappe.db.sql("""SELECT s.purchase_order AS name, s.supplier_name AS party, s.transaction_date AS date, DATEDIFF(%(today)s, s.transaction_date) AS days,
				m.rm_item_code, m.stock_uom, SUM(m.required_qty) AS need, SUM(m.supplied_qty - IFNULL(m.returned_qty, 0)) AS sent, MAX(IFNULL(b.valuation_rate, m.rate)) AS rate
			FROM `tabSubcontracting Order` s JOIN `tabSubcontracting Order Supplied Item` m ON m.parent = s.name
			LEFT JOIN `tabPurchase Order` po ON po.name = s.purchase_order
			LEFT JOIN (SELECT item_code, MAX(valuation_rate) AS valuation_rate FROM tabBin GROUP BY item_code) b ON b.item_code = m.rm_item_code
			WHERE s.docstatus = 1 AND s.status NOT IN ('Completed', 'Closed', 'Cancelled') AND IFNULL(po.status, '') NOT IN ('Closed', 'Completed', 'Cancelled')
				AND EXISTS (SELECT 1 FROM `tabSubcontracting Order Item` i WHERE i.parent = s.name AND i.qty - i.received_qty > 0.001)
			GROUP BY s.name, m.rm_item_code, m.stock_uom""", p, as_dict=True):
			o = out.setdefault(r.name, dict(name=r.name, party=r.party, date=r.date, days=r.days, amount=0, bits=[], sent=0))
			o["sent"] += flt(r.sent)
			diff = flt(r.sent) - flt(r.need) if kind == "extra" else flt(r.need) - flt(r.sent)
			if diff > 0.01:
				o["bits"].append(f"{r.rm_item_code}: {flt(diff, 2):g} {r.stock_uom or ''}".strip())
				o["amount"] += diff * flt(r.rate)
		found = [o for o in out.values() if (o["sent"] <= 0.01 if kind == "none" else o["bits"] and o["sent"] > 0.01)]
		for o in found:
			o["item"] = "; ".join(o["bits"][:4]) + (_(" + {0} more").format(len(o["bits"]) - 4) if len(o["bits"]) > 4 else "")
		return sorted(found, key=lambda o: -o["amount"])
	return rows


# ------------------------------------------------------------------ how much is linked to a record
# DocType → {column: count of its documents, by record}
LINKS = {
	"Customer": {
		"n_quotation": "SELECT party_name, COUNT(*) FROM tabQuotation WHERE quotation_to = 'Customer' AND docstatus < 2 AND party_name IN %(n)s GROUP BY 1",
		"n_order": "SELECT customer, COUNT(*) FROM `tabSales Order` WHERE docstatus < 2 AND customer IN %(n)s GROUP BY 1",
		"n_delivery": "SELECT customer, COUNT(*) FROM `tabDelivery Note` WHERE docstatus < 2 AND customer IN %(n)s GROUP BY 1",
		"n_invoice": "SELECT customer, COUNT(*) FROM `tabSales Invoice` WHERE docstatus < 2 AND customer IN %(n)s GROUP BY 1",
	},
	"Supplier": {
		"n_order": "SELECT supplier, COUNT(*) FROM `tabPurchase Order` WHERE docstatus < 2 AND supplier IN %(n)s GROUP BY 1",
		"n_receipt": """SELECT s, SUM(c) FROM (SELECT supplier AS s, COUNT(*) AS c FROM `tabPurchase Receipt` WHERE docstatus < 2 AND supplier IN %(n)s GROUP BY 1
			UNION ALL SELECT supplier, COUNT(*) FROM `tabSubcontracting Receipt` WHERE docstatus < 2 AND supplier IN %(n)s GROUP BY 1) x GROUP BY 1""",
		"n_invoice": "SELECT supplier, COUNT(*) FROM `tabPurchase Invoice` WHERE docstatus < 2 AND supplier IN %(n)s GROUP BY 1",
	},
	"Sales Order": {
		"n_purchase": "SELECT sales_order, COUNT(DISTINCT parent) FROM `tabPurchase Order Item` WHERE docstatus < 2 AND sales_order IN %(n)s GROUP BY 1",
		"n_delivery": "SELECT against_sales_order, COUNT(DISTINCT parent) FROM `tabDelivery Note Item` WHERE docstatus < 2 AND against_sales_order IN %(n)s GROUP BY 1",
		"n_invoice": "SELECT sales_order, COUNT(DISTINCT parent) FROM `tabSales Invoice Item` WHERE docstatus < 2 AND sales_order IN %(n)s GROUP BY 1",
	},
	"Purchase Receipt": {
		"n_invoice": "SELECT purchase_receipt, COUNT(DISTINCT parent) FROM `tabPurchase Invoice Item` WHERE docstatus < 2 AND purchase_receipt IN %(n)s GROUP BY 1",
	},
	"Purchase Invoice": {
		"n_payment": "SELECT reference_name, COUNT(DISTINCT parent) FROM `tabPayment Entry Reference` WHERE docstatus < 2 AND reference_doctype = 'Purchase Invoice' AND reference_name IN %(n)s GROUP BY 1",
	},
	"Lead": {
		"n_quotation": "SELECT custom_lead_id, COUNT(*) FROM tabQuotation WHERE docstatus < 2 AND custom_lead_id IN %(n)s GROUP BY 1",
		"n_activity": "SELECT reference_name, COUNT(*) FROM `tabEvent Activity` WHERE reference_type = 'Lead' AND reference_name IN %(n)s GROUP BY 1",
	},
}


def _add_links(doctype, rows):
	"""Count the documents of each row; for customers and suppliers also payments / journals and the balance."""
	names = {"n": list({r["name"] for r in rows}) or [""], "dt": doctype}
	found = {c: dict(frappe.db.sql(q, names)) for c, q in LINKS[doctype].items()}
	if doctype in ("Customer", "Supplier"):
		ledger = frappe.db.sql("""SELECT party, COUNT(DISTINCT IF(voucher_type IN ('Payment Entry', 'Journal Entry'), voucher_no, NULL)), SUM(amount)
			FROM `tabPayment Ledger Entry` WHERE delinked = 0 AND party_type = %(dt)s AND party IN %(n)s GROUP BY party""", names)
		found["n_payment"] = {x[0]: x[1] for x in ledger}
		found["balance"] = {x[0]: flt(x[2], 2) for x in ledger}
	for r in rows:
		for c, counts in found.items():
			r[c] = flt(counts.get(r["name"])) if c == "balance" else cint(counts.get(r["name"]))
		r["n_total"] = sum(r[c] for c in found if c != "balance")
	return rows


def _suggest(rows):
	"""For records entered twice: the one with the most linked documents is the one to keep."""
	groups = {}
	for r in rows:
		groups.setdefault(r["grp"], []).append(r)
	for g in groups.values():
		best = max(g, key=lambda r: (r["n_total"], abs(r["balance"]), -r["creation"].timestamp()))
		for r in g:
			if r is best:
				r["suggest"] = _("Keep this one")
			elif not r["n_total"] and abs(r["balance"]) < 1:
				r["suggest"] = _("Not used, can be disabled")
			else:
				r["suggest"] = _("Combine with {0}").format(best["name"])
	return rows


# ------------------------------------------------------------------ the flags
# tab, level (red = act now, amber = watch), title, why (what this means, in everyday words), who should act, what to do, columns, sql or rows (a function).
# Columns: (field, heading, type). Types: text, date, money, qty, days, user (shown as the full name),
# "link:<DocType>" (opens it) and "dyn:<field>" (the DocType is in that field). A `grp` field in the rows puts records
# that belong together under each other, and the count is then the number of groups. `hint` = a function giving one more line for the list. `links` = the DocType whose linked
# documents are counted for each row (LINKS); "count" columns show them.
PARTY, WHO, AMT, DAYS = ("party", _("Customer"), "text"), ("person", _("Created by"), "user"), ("amount", _("Amount"), "money"), ("days", _("Days"), "days")
SUPP = ("party", _("Supplier"), "text")
CUSTOMER_LINKS = [("n_quotation", _("Quotations"), "count"), ("n_order", _("Orders"), "count"), ("n_delivery", _("Deliveries"), "count"),
	("n_invoice", _("Invoices"), "count"), ("n_payment", _("Payments / JV"), "count"), ("balance", _("They owe"), "money")]
SUPPLIER_LINKS = [("n_order", _("Orders"), "count"), ("n_receipt", _("Receipts"), "count"), ("n_invoice", _("Bills"), "count"),
	("n_payment", _("Payments / JV"), "count"), ("balance", _("We owe"), "money")]

FLAGS = {
	# ---------------------------------------------------------------- CRM
	"followup_overdue": dict(tab="crm", level="red", title=_("Follow-ups overdue"),
		why=_("A planned call or visit whose date has passed and nobody has closed it."),
		who=_("Sales person, CRM Head"),
		do=_("See who has the most overdue and review it with them. If one person has too many, share the work."),
		cols=[("name", _("Activity"), "link:Event Activity"), ("person", _("Assigned to"), "user"), ("party", _("Lead / Contact"), "text"), ("category", _("Type"), "text"), ("subject", _("Subject"), "text"), ("date", _("Planned on"), "date"), DAYS],
		sql="""SELECT name, assigned_to AS person, COALESCE(NULLIF(reference_doc_name, ''), reference_name) AS party, category, subject,
				DATE(starts_on) AS date, DATEDIFF(%(today)s, starts_on) AS days
			FROM `tabEvent Activity` WHERE status = 'Open' AND starts_on < %(today)s ORDER BY starts_on"""),
	"no_sales_person": dict(tab="crm", level="red", title=_("Customers without a sales person"),
		why=_("Customers with an order or invoice in the last {0} days, but no sales person: nobody owns them.").format(LIMITS["traded"]),
		who=_("CRM Head"),
		do=_("Decide who owns each customer, biggest first, so follow-up and targets are clear."),
		cols=[("name", _("ID"), "link:Customer"), PARTY, ("customer_group", _("Group"), "text"), ("last_date", _("Last order / invoice"), "date"), ("amount", _("Invoiced in {0} days").format(LIMITS["traded"]), "money"), ("person", _("Merchandiser"), "user")],
		sql="""SELECT c.name, c.customer_name AS party, c.customer_group, c.custom_merchandiser_user AS person, MAX(t.d) AS last_date, SUM(t.inv) AS amount
			FROM tabCustomer c JOIN (
				SELECT customer, transaction_date AS d, 0 AS inv FROM `tabSales Order` WHERE docstatus < 2 AND transaction_date >= %(traded)s
				UNION ALL SELECT customer, posting_date, base_grand_total FROM `tabSales Invoice` WHERE docstatus = 1 AND is_consolidated = 0 AND is_opening != 'Yes' AND posting_date >= %(traded)s
			) t ON t.customer = c.name
			WHERE c.disabled = 0 AND NOT EXISTS (SELECT 1 FROM `tabSales Team` s WHERE s.parenttype = 'Customer' AND s.parent = c.name)
			GROUP BY c.name ORDER BY amount DESC"""),
	"lead_no_activity": dict(tab="crm", level="amber", title=_("Open leads with no next step"),
		why=_("Enquiry or Pipeline leads with no open activity: nobody is planned to call them."),
		who=_("Sales person, CRM Head"),
		do=_("Review the biggest leads with the owner: fix the next call or visit, or drop the lead."),
		cols=[("name", _("Lead"), "link:Lead"), ("party", _("Company"), "text"), ("person", _("Lead owner"), "user"), ("category", _("Stage"), "text"), ("date", _("Created"), "date"), DAYS, ("amount", _("Expected revenue"), "money")],
		sql="""SELECT l.name, COALESCE(NULLIF(l.company_name, ''), l.lead_name) AS party, l.lead_owner AS person, l.custom_lead_category AS category,
				DATE(l.creation) AS date, DATEDIFF(%(today)s, l.creation) AS days, l.custom_expected_revenue AS amount
			FROM tabLead l WHERE l.custom_lead_category IN ('Enquiry', 'Pipeline')
				AND NOT EXISTS (SELECT 1 FROM `tabEvent Activity` e WHERE e.reference_type = 'Lead' AND e.reference_name = l.name AND e.status = 'Open')
			ORDER BY l.custom_expected_revenue DESC"""),
	"lead_closure_past": dict(tab="crm", level="amber", title=_("Leads past their closing date"),
		why=_("The expected closing date is over, but the lead is still open. The sales forecast is wrong until it is updated."),
		who=_("Sales person, CRM Head"),
		do=_("Ask the owner for a new closing date or a decision: won or lost."),
		cols=[("name", _("Lead"), "link:Lead"), ("party", _("Company"), "text"), ("person", _("Lead owner"), "user"), ("category", _("Stage"), "text"), ("date", _("Expected closing"), "date"), DAYS, ("amount", _("Expected revenue"), "money")],
		sql="""SELECT name, COALESCE(NULLIF(company_name, ''), lead_name) AS party, lead_owner AS person, custom_lead_category AS category,
				custom_expected_closure_date AS date, DATEDIFF(%(today)s, custom_expected_closure_date) AS days, custom_expected_revenue AS amount
			FROM tabLead WHERE custom_lead_category IN ('Enquiry', 'Pipeline') AND custom_expected_closure_date < %(today)s
			ORDER BY custom_expected_revenue DESC"""),
	"quotation_draft": dict(tab="crm", level="amber", title=_("Quotations never submitted"),
		why=_("Draft quotations older than {0} days: not finished, or sent to the client without submitting.").format(LIMITS["quotation_draft"]),
		who=_("Creator, CRM Head"),
		do=_("Ask the owner to submit what was really sent to the client and clear out the rest."),
		cols=[("name", _("Quotation"), "link:Quotation"), PARTY, WHO, ("date", _("Date"), "date"), DAYS, AMT],
		sql="""SELECT name, COALESCE(NULLIF(customer_name, ''), party_name) AS party, owner AS person, transaction_date AS date,
				DATEDIFF(%(today)s, transaction_date) AS days, base_grand_total AS amount
			FROM tabQuotation WHERE docstatus = 0 AND transaction_date < %(quotation_draft)s ORDER BY base_grand_total DESC"""),
	"quotation_expired": dict(tab="crm", level="amber", title=_("Quotations expired without an order"),
		why=_("Submitted in the last {0} days, now past their validity, and no order came.").format(LIMITS["expired_quotation"]),
		who=_("Creator, CRM Head"),
		do=_("Decide which clients are worth a new offer. Record why the others were lost."),
		cols=[("name", _("Quotation"), "link:Quotation"), PARTY, WHO, ("date", _("Valid till"), "date"), DAYS, AMT],
		sql="""SELECT name, COALESCE(NULLIF(customer_name, ''), party_name) AS party, owner AS person, valid_till AS date,
				DATEDIFF(%(today)s, valid_till) AS days, base_grand_total AS amount
			FROM tabQuotation WHERE docstatus = 1 AND status IN ('Open', 'Expired') AND valid_till < %(today)s AND transaction_date >= %(expired_quotation)s
			ORDER BY base_grand_total DESC"""),
	"lead_same_mobile": dict(tab="crm", level="amber", title=_("Open leads with the same mobile"),
		why=_("Two or more open leads for one number: two people may be calling the same client."),
		who=_("CRM Head"),
		do=_("Decide who handles the client, so only one person calls them."),
		links="Lead",
		cols=[("mobile", _("Mobile"), "text"), ("name", _("Lead"), "link:Lead"), ("party", _("Company"), "text"), ("person", _("Lead owner"), "user"), ("category", _("Stage"), "text"), ("date", _("Created"), "date"), ("n_activity", _("Activities"), "count"), ("n_quotation", _("Quotations"), "count")],
		sql="""SELECT x.k AS grp, x.k AS mobile, l.name, COALESCE(NULLIF(l.company_name, ''), l.lead_name) AS party, l.lead_owner AS person,
				l.custom_lead_category AS category, DATE(l.creation) AS date
			FROM tabLead l JOIN (SELECT RIGHT(REPLACE(mobile_no, ' ', ''), 10) AS k FROM tabLead
				WHERE custom_lead_category IN ('Enquiry', 'Pipeline') AND LENGTH(IFNULL(mobile_no, '')) >= 10 GROUP BY k HAVING COUNT(*) > 1) x
				ON x.k = RIGHT(REPLACE(l.mobile_no, ' ', ''), 10)
			WHERE l.custom_lead_category IN ('Enquiry', 'Pipeline') ORDER BY x.k, l.creation"""),

	# ---------------------------------------------------------------- Operations
	"so_same_po": dict(tab="operations", level="red", title=_("Same customer PO on more than one order"),
		why=_("The customer gave one PO, but it is on two or more of our Sales Orders. Either the order was entered twice, or one PO was split over branches."),
		who=_("Merchandiser, final approver"),
		do=_("Confirm with the merchandiser if it is one order or two. If it is one, stop the order with nothing linked before material is bought."),
		links="Sales Order",
		cols=[("po_no", _("Customer PO"), "text"), ("name", _("Sales Order"), "link:Sales Order"), PARTY, ("date", _("Date"), "date"), ("status", _("Status"), "text"), AMT, WHO, ("n_purchase", _("Purchase Orders"), "count"), ("n_delivery", _("Deliveries"), "count"), ("n_invoice", _("Invoices"), "count")],
		sql="""SELECT x.k AS grp, s.po_no, s.name, s.customer_name AS party, s.transaction_date AS date,
				IF(s.docstatus = 0, IFNULL(s.workflow_state, 'Draft'), s.status) AS status, s.base_grand_total AS amount, s.owner AS person
			FROM `tabSales Order` s JOIN (SELECT LOWER(TRIM(po_no)) AS k FROM `tabSales Order` WHERE docstatus < 2 AND IFNULL(TRIM(po_no), '') != ''
				GROUP BY k HAVING COUNT(*) > 1) x ON x.k = LOWER(TRIM(s.po_no))
			WHERE s.docstatus < 2 ORDER BY x.k, s.transaction_date, s.name"""),
	"so_late": dict(tab="operations", level="red", title=_("Orders past their delivery date"),
		why=_("Approved Sales Orders not fully delivered on the promised date."),
		who=_("Merchandiser, Production Manager"),
		do=_("Start with the oldest and biggest. Agree a new date with the customer and find what is holding it."),
		cols=[("name", _("Sales Order"), "link:Sales Order"), PARTY, ("date", _("Delivery date"), "date"), DAYS, ("pct", _("% delivered"), "qty"), ("amount", _("Not delivered"), "money"), ("person", _("Merchandiser"), "user")],
		sql="""SELECT s.name, s.customer_name AS party, s.delivery_date AS date, DATEDIFF(%(today)s, s.delivery_date) AS days, ROUND(s.per_delivered, 1) AS pct,
				s.base_grand_total * (100 - s.per_delivered) / 100 AS amount, COALESCE(NULLIF(c.custom_merchandiser_user, ''), s.owner) AS person
			FROM `tabSales Order` s LEFT JOIN tabCustomer c ON c.name = s.customer
			WHERE s.docstatus = 1 AND s.status NOT IN ('Completed', 'Closed', 'On Hold') AND s.per_delivered < 99.99 AND s.delivery_date < %(today)s
			ORDER BY s.delivery_date"""),
	"so_approval": dict(tab="operations", level="red", title=_("Orders waiting for approval"),
		why=_("The order was entered but nobody has approved it for more than {0} days. Buying and stitching can't start until then.").format(LIMITS["approval"]),
		who=_("Approver"),
		do=_("Approve or reject. If the same step is always late, name a second approver."),
		cols=[("name", _("Sales Order"), "link:Sales Order"), PARTY, ("status", _("Waiting for"), "text"), ("date", _("Since"), "date"), DAYS, AMT, ("person", _("Entered by"), "user")],
		sql="""SELECT name, customer_name AS party, workflow_state AS status, DATE(modified) AS date, DATEDIFF(%(today)s, modified) AS days,
				base_grand_total AS amount, owner AS person
			FROM `tabSales Order` WHERE docstatus = 0 AND workflow_state LIKE 'Pending%%' AND DATE(modified) < %(approval)s ORDER BY modified"""),
	"negative_stock": dict(tab="operations", level="red", title=_("Stock below zero"),
		why=_("More was sent out than the system has: a receipt is missing, or a wrong item was used."),
		who=_("Warehouse Incharge"),
		do=_("Ask the warehouse for a physical count of these items."),
		cols=[("name", _("Item"), "link:Item"), ("warehouse", _("Warehouse"), "text"), ("qty", _("Qty"), "qty"), ("amount", _("Value"), "money"), ("entry", _("Last movement"), "dyn:entry_type"), ("person", _("Entered by"), "user")],
		sql="""SELECT b.item_code AS name, b.warehouse, b.actual_qty AS qty, b.actual_qty * b.valuation_rate AS amount, l.voucher_type AS entry_type, l.voucher_no AS entry, l.owner AS person
			FROM tabBin b LEFT JOIN `tabStock Ledger Entry` l ON l.name = (SELECT z.name FROM `tabStock Ledger Entry` z WHERE z.item_code = b.item_code
				AND z.warehouse = b.warehouse AND z.is_cancelled = 0 ORDER BY z.posting_datetime DESC, z.creation DESC LIMIT 1)
			WHERE b.actual_qty < -0.001 ORDER BY amount"""),
	"task_overdue": dict(tab="operations", level="red", title=_("Tasks overdue"),
		why=_("Tasks past their end date and not completed."), who=_("Creator"),
		do=_("Ask the owner for a new date, or close the task."),
		cols=[("name", _("Task"), "link:Task"), ("subject", _("Subject"), "text"), ("status", _("Status"), "text"), ("date", _("End date"), "date"), DAYS, WHO],
		sql="""SELECT name, subject, status, DATE(exp_end_date) AS date, DATEDIFF(%(today)s, exp_end_date) AS days, owner AS person
			FROM tabTask WHERE status NOT IN ('Completed', 'Cancelled', 'Template') AND exp_end_date < %(today)s ORDER BY exp_end_date"""),
	"sco_late": dict(tab="operations", level="amber", title=_("Stitching orders (SCO PO) overdue"),
		why=_("We gave stitching work to a jobber (SCO PO). The date to get it back is over and some pieces have not come."), who=_("Production Manager"),
		do=_("Call the jobbers with the most pending. Move new work to others until it comes back."),
		cols=[("name", _("SCO PO"), "link:Purchase Order"), ("party", _("Jobber"), "text"), ("date", _("Required by"), "date"), DAYS, ("pct", _("% received"), "qty"), ("amount", _("Not received"), "money"), WHO],
		sql="""SELECT name, supplier_name AS party, schedule_date AS date, DATEDIFF(%(today)s, schedule_date) AS days, ROUND(per_received, 1) AS pct,
				base_grand_total * (100 - per_received) / 100 AS amount, owner AS person
			FROM `tabPurchase Order` WHERE docstatus = 1 AND is_subcontracted = 1 AND status NOT IN ('Completed', 'Closed', 'On Hold')
				AND per_received < 99.99 AND schedule_date < %(today)s ORDER BY schedule_date"""),
	"po_late": dict(tab="operations", level="amber", title=_("Purchase Orders overdue"),
		why=_("Suppliers have not sent everything by the required date."), who=_("Purchase"),
		do=_("Press the supplier for a date, or close the order if the rest is not needed."),
		cols=[("name", _("Purchase Order"), "link:Purchase Order"), SUPP, ("date", _("Required by"), "date"), DAYS, ("pct", _("% received"), "qty"), ("amount", _("Not received"), "money"), WHO],
		sql="""SELECT name, supplier_name AS party, schedule_date AS date, DATEDIFF(%(today)s, schedule_date) AS days, ROUND(per_received, 1) AS pct,
				base_grand_total * (100 - per_received) / 100 AS amount, owner AS person
			FROM `tabPurchase Order` WHERE docstatus = 1 AND is_subcontracted = 0 AND status NOT IN ('Completed', 'Closed', 'On Hold')
				AND per_received < 99.99 AND schedule_date < %(today)s ORDER BY schedule_date"""),
	"mr_pending": dict(tab="operations", level="amber", title=_("Material Requests not ordered"),
		why=_("Someone asked Purchase to buy material more than {0} days ago, and it is not fully ordered yet.").format(LIMITS["mr"]),
		who=_("Purchase"),
		do=_("Ask purchase why it is not ordered: price, supplier or payment."),
		cols=[("name", _("Material Request"), "link:Material Request"), ("date", _("Date"), "date"), DAYS, ("status", _("Status"), "text"), ("pct", _("% ordered"), "qty"), ("person", _("Raised by"), "user")],
		sql="""SELECT name, transaction_date AS date, DATEDIFF(%(today)s, transaction_date) AS days, status, ROUND(per_ordered, 1) AS pct, owner AS person
			FROM `tabMaterial Request` WHERE docstatus = 1 AND material_request_type = 'Purchase' AND status IN ('Pending', 'Partially Ordered')
				AND transaction_date < %(mr)s ORDER BY transaction_date"""),
	"embroidery_old": dict(tab="operations", level="amber", title=_("Embroidery not finished"),
		why=_("Sent more than {0} days ago and not finished.").format(LIMITS["embroidery"]), who=_("Production Manager"),
		do=_("Call the embroidery jobber for a date. Check these before giving new work."),
		cols=[("name", _("Embroidery No."), "link:Embroidery Work Order"), ("party", _("Jobber"), "text"), ("work_type", _("Type"), "text"), ("date", _("Sent on"), "date"), DAYS, ("qty", _("Pieces pending"), "qty"), WHO],
		sql="""SELECT e.name, COALESCE(s.supplier_name, _j.j) AS party, e.work_type, e.date, DATEDIFF(%(today)s, e.date) AS days,
				(SELECT SUM(GREATEST(i.ordered_qty - i.received_qty, 0)) FROM `tabEmbroidery Work Order Item` i WHERE i.parent = e.name) AS qty, e.owner AS person
			FROM `tabEmbroidery Work Order` e
			JOIN (SELECT name, COALESCE(NULLIF(panel_jobber, ''), full_piece_jobber) AS j FROM `tabEmbroidery Work Order`) _j ON _j.name = e.name
			LEFT JOIN tabSupplier s ON s.name = _j.j
			WHERE e.docstatus = 1 AND e.date < %(embroidery)s AND IF(e.work_type = 'Panel Job Work', IFNULL(e.panel_stage, '') != 'Returned to Jobber (Closed)',
				EXISTS (SELECT 1 FROM `tabEmbroidery Work Order Item` i WHERE i.parent = e.name AND i.ordered_qty - i.received_qty > 0.001))
			ORDER BY e.date"""),
	"rm_extra": dict(tab="operations", level="amber", title=_("Extra raw material with jobbers"),
		why=_("Open stitching orders where more raw material was sent than the order needs. The extra is ours, lying with the jobber."),
		who=_("Production Manager"),
		do=_("Ask for it back, or make sure it is used in the jobber's next order."),
		cols=[("name", _("SCO PO"), "link:Purchase Order"), ("party", _("Jobber"), "text"), ("date", _("Raised on"), "date"), DAYS, ("item", _("Raw material"), "text"), ("amount", _("Value"), "money")], rows=_raw_material("extra")),
	"rm_less": dict(tab="operations", level="amber", title=_("Raw material sent short to jobbers"),
		why=_("Open stitching orders where some raw material sent is less than needed: the jobber can't finish."),
		who=_("Production Manager, Warehouse"),
		do=_("Ask when the balance will be sent. Check if the material is in stock or still to be bought."),
		cols=[("name", _("SCO PO"), "link:Purchase Order"), ("party", _("Jobber"), "text"), ("date", _("Raised on"), "date"), DAYS, ("item", _("Raw material"), "text"), ("amount", _("Value"), "money")], rows=_raw_material("less")),
	"rm_none": dict(tab="operations", level="red", title=_("Stitching orders with no raw material sent"),
		why=_("The order is with the jobber but nothing was sent for it: no work has started."),
		who=_("Production Manager, Warehouse"),
		do=_("Find what is holding the material, oldest orders first."),
		cols=[("name", _("SCO PO"), "link:Purchase Order"), ("party", _("Jobber"), "text"), ("date", _("Raised on"), "date"), DAYS, ("item", _("Raw material"), "text"), ("amount", _("Value"), "money")], rows=_raw_material("none")),
	"so_no_po": dict(tab="operations", level="amber", title=_("Orders without a customer PO number"),
		why=_("Open orders with no customer PO number: payment is harder to claim, and a repeated order can't be caught."),
		who=_("Merchandiser"),
		do=_("Make the customer PO compulsory before approving, at least for big orders."),
		cols=[("name", _("Sales Order"), "link:Sales Order"), PARTY, ("date", _("Date"), "date"), AMT, ("person", _("Entered by"), "user")],
		sql="""SELECT name, customer_name AS party, transaction_date AS date, base_grand_total AS amount, owner AS person FROM `tabSales Order`
			WHERE docstatus = 1 AND status NOT IN ('Completed', 'Closed') AND IFNULL(TRIM(po_no), '') = '' AND IFNULL(custom_is_bulk_order, 0) = 0
			ORDER BY base_grand_total DESC"""),

	# ---------------------------------------------------------------- Accounts
	"receipt_same_invoice": dict(tab="accounts", level="red", title=_("Supplier invoice received twice"),
		why=_("Goods were received two or more times against one supplier invoice number. If the goods came only once, our stock is too high and we may pay twice."),
		who=_("Warehouse, Accounts"),
		do=_("Compare with the paper invoice before any payment. Two receipts are fine only if the goods came in two parts."),
		links="Purchase Receipt",
		cols=[("bill_no", _("Supplier invoice"), "text"), ("name", _("Receipt"), "link:Purchase Receipt"), SUPP, ("date", _("Date"), "date"), ("status", _("Status"), "text"), AMT, WHO, ("n_invoice", _("Bills made"), "count")],
		sql="""SELECT CONCAT(x.supplier, x.k) AS grp, r.custom_supplier_invoice_no AS bill_no, r.name, r.supplier_name AS party, r.posting_date AS date,
				r.status, r.base_grand_total AS amount, r.owner AS person
			FROM `tabPurchase Receipt` r JOIN (SELECT supplier, LOWER(TRIM(custom_supplier_invoice_no)) AS k FROM `tabPurchase Receipt`
				WHERE docstatus < 2 AND is_return = 0 AND IFNULL(TRIM(custom_supplier_invoice_no), '') != '' GROUP BY supplier, k HAVING COUNT(*) > 1) x
				ON x.supplier = r.supplier AND x.k = LOWER(TRIM(r.custom_supplier_invoice_no))
			WHERE r.docstatus < 2 AND r.is_return = 0 ORDER BY r.supplier_name, x.k, r.posting_date"""),
	"bill_same_no": dict(tab="accounts", level="red", title=_("Supplier bill entered twice"),
		why=_("One supplier bill number was entered two or more times as a Purchase Invoice. We could pay the same bill twice."),
		who=_("Accounts Manager"),
		do=_("Hold the payment until accounts confirms which bill is correct."),
		links="Purchase Invoice",
		cols=[("bill_no", _("Bill No."), "text"), ("name", _("Purchase Invoice"), "link:Purchase Invoice"), SUPP, ("date", _("Date"), "date"), ("status", _("Status"), "text"), AMT, WHO, ("n_payment", _("Payments made"), "count")],
		sql="""SELECT CONCAT(x.party, x.k) AS grp, p.bill_no, p.name, p.supplier_name AS party, p.posting_date AS date, p.status, p.base_grand_total AS amount, p.owner AS person
			FROM `tabPurchase Invoice` p JOIN (SELECT COALESCE(NULLIF(supplier_gstin, ''), supplier) AS party, LOWER(TRIM(bill_no)) AS k FROM `tabPurchase Invoice`
				WHERE docstatus < 2 AND is_return = 0 AND IFNULL(TRIM(bill_no), '') != '' GROUP BY 1, 2 HAVING COUNT(*) > 1) x
				ON x.party = COALESCE(NULLIF(p.supplier_gstin, ''), p.supplier) AND x.k = LOWER(TRIM(p.bill_no))
			WHERE p.docstatus < 2 AND p.is_return = 0 ORDER BY p.supplier_name, x.k, p.posting_date"""),
	"receivable_overdue": dict(tab="accounts", level="red", title=_("Customer invoices overdue"),
		why=_("Invoices past their due date and not fully paid. Old balances from before the new system are a separate flag."),
		who=_("Accounts, sales person"),
		do=_("Call the biggest customers. Hold new orders for those who don't commit to a date."),
		cols=[("name", _("Invoice"), "link:Sales Invoice"), PARTY, ("date", _("Due date"), "date"), DAYS, ("total", _("Invoice amount"), "money"), ("amount", _("Pending"), "money")],
		sql="""SELECT name, customer_name AS party, due_date AS date, DATEDIFF(%(today)s, due_date) AS days, base_grand_total AS total, outstanding_amount AS amount
			FROM `tabSales Invoice` WHERE docstatus = 1 AND is_return = 0 AND outstanding_amount > 1 AND due_date < %(today)s ORDER BY outstanding_amount DESC"""),
	"delivery_unbilled": dict(tab="accounts", level="red", title=_("Delivered but not invoiced"),
		why=_("Goods went to the customer more than {0} days ago but no invoice was made. We can't ask for this money until it is billed.").format(LIMITS["delivery_unbilled"]),
		who=_("Accounts"),
		do=_("Make the Sales Invoice, oldest first."),
		cols=[("name", _("Delivery Note"), "link:Delivery Note"), PARTY, ("date", _("Delivered on"), "date"), DAYS, ("pct", _("% invoiced"), "qty"), ("amount", _("Not invoiced"), "money"), WHO],
		sql="""SELECT name, customer_name AS party, posting_date AS date, DATEDIFF(%(today)s, posting_date) AS days, ROUND(per_billed, 1) AS pct,
				base_grand_total * (100 - per_billed) / 100 AS amount, owner AS person
			FROM `tabDelivery Note` WHERE docstatus = 1 AND is_return = 0 AND status NOT IN ('Closed', 'Completed') AND per_billed < 99.99
				AND posting_date < %(delivery_unbilled)s ORDER BY amount DESC"""),
	"no_irn": dict(tab="accounts", level="red", title=_("B2B invoices without e-Invoice"),
		why=_("Government rules need an e-Invoice number (IRN) on invoices to GST customers. These are more than {0} days old and have none, so the customer can't claim GST and there can be a penalty.").format(LIMITS["irn"]),
		who=_("Accounts"),
		do=_("Generate the e-Invoice now. The portal may refuse very old invoices, so check those with the auditor."),
		cols=[("name", _("Invoice"), "link:Sales Invoice"), ("kind", _("Kind"), "text"), PARTY, ("gstin", _("GSTIN"), "text"), ("date", _("Date"), "date"), DAYS, AMT, WHO], rows=_no_irn),
	"payable_overdue": dict(tab="accounts", level="amber", title=_("Supplier bills overdue"),
		why=_("Bills past their due date and not fully paid."), who=_("Accounts Manager"),
		do=_("Decide the payment order. Small suppliers (MSME) have a legal time limit."),
		cols=[("name", _("Bill"), "link:Purchase Invoice"), SUPP, ("bill_no", _("Supplier bill no."), "text"), ("date", _("Due date"), "date"), DAYS, ("amount", _("Pending"), "money")],
		sql="""SELECT name, supplier_name AS party, bill_no, due_date AS date, DATEDIFF(%(today)s, due_date) AS days, outstanding_amount AS amount
			FROM `tabPurchase Invoice` WHERE docstatus = 1 AND is_return = 0 AND outstanding_amount > 1 AND due_date < %(today)s ORDER BY outstanding_amount DESC"""),
	"opening_receivable": dict(tab="accounts", level="amber", title=_("Old customer balances still pending"),
		why=_("Money customers already owed before this system started (balance of 31-10-2026) and have still not paid."), who=_("Accounts Manager, management"),
		do=_("Set a collection target. Decide which old balances are doubtful and should be written off."),
		cols=[("name", _("ID"), "link:Customer"), PARTY, ("amount", _("Old balance pending"), "money"), ("person", _("Merchandiser"), "user")],
		sql="""SELECT c.name, c.customer_name AS party, SUM(p.v) AS amount, c.custom_merchandiser_user AS person
			FROM (SELECT party, against_voucher_no, SUM(amount) AS v FROM `tabPayment Ledger Entry`
				WHERE delinked = 0 AND party_type = 'Customer' AND against_voucher_type = 'Journal Entry' GROUP BY party, against_voucher_no HAVING v > 1) p
			JOIN `tabJournal Entry` j ON j.name = p.against_voucher_no AND j.is_opening = 'Yes'
			JOIN tabCustomer c ON c.name = p.party GROUP BY c.name ORDER BY amount DESC"""),
	"receipt_unbilled": dict(tab="accounts", level="amber", title=_("Received but no supplier bill"),
		why=_("We received goods or stitched pieces more than {0} days ago, but the supplier's bill is not entered. The cost is not in our accounts and we can't claim its GST.").format(LIMITS["receipt_unbilled"]),
		who=_("Accounts, Purchase"),
		do=_("Ask the suppliers and jobbers with the biggest amounts for their bills, so cost and GST credit are complete."),
		cols=[("name", _("Receipt"), "link:Purchase Receipt"), SUPP, ("kind", _("Kind"), "text"), ("date", _("Received on"), "date"), DAYS, ("amount", _("Not billed"), "money"), WHO],
		sql="""SELECT r.name, r.supplier_name AS party, IF(r.is_subcontracted = 1, 'Job work', 'Purchase') AS kind, r.posting_date AS date,
				DATEDIFF(%(today)s, r.posting_date) AS days, r.base_grand_total * (100 - r.per_billed) / 100 AS amount, r.owner AS person
			FROM `tabPurchase Receipt` r WHERE r.docstatus = 1 AND r.is_return = 0 AND r.status NOT IN ('Closed', 'Completed') AND r.per_billed < 99.99
				AND r.posting_date < %(receipt_unbilled)s ORDER BY amount DESC"""),
	"unallocated": dict(tab="accounts", level="amber", title=_("Payments not matched to a bill"),
		why=_("Money came in or went out more than {0} days ago, but nobody marked which bill it was for. The bill still shows as unpaid.").format(LIMITS["unallocated"]),
		who=_("Accounts"),
		do=_("Match each payment with its bill (Payment Reconciliation)."),
		cols=[("name", _("Payment"), "link:Payment Entry"), ("kind", _("Kind"), "text"), ("party", _("Party"), "text"), ("date", _("Date"), "date"), DAYS, ("amount", _("Not matched"), "money"), WHO],
		sql="""SELECT name, IF(payment_type = 'Receive', 'Received', 'Paid') AS kind, party_name AS party, posting_date AS date,
				DATEDIFF(%(today)s, posting_date) AS days, unallocated_amount AS amount, owner AS person
			FROM `tabPayment Entry` WHERE docstatus = 1 AND unallocated_amount > 1 AND posting_date < %(unallocated)s ORDER BY unallocated_amount DESC"""),
	"below_cost": dict(tab="accounts", level="amber", title=_("Items sold below cost"),
		why=_("Invoice lines of the last {0} days sold for less than the stock cost.").format(LIMITS["recent"]),
		who=_("Management, Accounts"),
		do=_("'Check item cost' means the cost itself looks wrong. For the others, review the selling price."),
		cols=[("name", _("Invoice"), "link:Sales Invoice"), PARTY, ("item", _("Item"), "text"), ("qty", _("Qty"), "qty"), ("rate", _("Sold at"), "money"), ("cost", _("Cost"), "money"), ("amount", _("Loss"), "money"), ("note", _("Note"), "text")],
		sql="""SELECT s.name, s.customer_name AS party, i.item_code AS item, i.stock_qty AS qty, i.base_net_amount / i.stock_qty AS rate, i.incoming_rate AS cost,
				i.incoming_rate * i.stock_qty - i.base_net_amount AS amount, IF(i.incoming_rate * i.stock_qty > 3 * i.base_net_amount, 'Check item cost', '') AS note
			FROM `tabSales Invoice Item` i JOIN `tabSales Invoice` s ON s.name = i.parent
			WHERE s.docstatus = 1 AND s.is_return = 0 AND s.is_consolidated = 0 AND s.posting_date >= %(recent)s AND i.stock_qty > 0 AND i.incoming_rate > 0
				AND i.base_net_amount < i.incoming_rate * i.stock_qty * 0.99 ORDER BY amount DESC"""),
	"cancelled": dict(tab="accounts", level="amber", title=_("Documents cancelled lately"),
		why=_("Orders and invoices cancelled in the last {0} days.").format(LIMITS["recent"]),
		who=_("Management"),
		do=_("Ask for the reason on big ones with no replacement."),
		cols=[("name", _("Document"), "dyn:doctype"), ("doctype", _("Kind"), "text"), ("party", _("Party"), "text"), ("date", _("Cancelled on"), "date"), AMT, ("amended", _("Replaced by"), "dyn:doctype"), ("person", _("Cancelled by"), "user")], rows=_cancelled),

	"receive_soon": dict(tab="accounts", level="amber", title=_("To receive in the next 7 days"),
		why=_("Customer invoices falling due this week."), who=_("Accounts"),
		do=_("Remind these customers before the due date."),
		cols=[("name", _("Invoice"), "link:Sales Invoice"), PARTY, ("date", _("Due date"), "date"), ("amount", _("Pending"), "money")],
		sql="""SELECT name, customer_name AS party, due_date AS date, outstanding_amount AS amount FROM `tabSales Invoice`
			WHERE docstatus = 1 AND is_return = 0 AND outstanding_amount > 1 AND due_date BETWEEN %(today)s AND %(next7)s ORDER BY due_date, outstanding_amount DESC"""),
	"pay_soon": dict(tab="accounts", level="amber", title=_("To pay in the next 7 days"),
		why=_("Supplier bills falling due this week."), who=_("Accounts Manager"),
		do=_("Keep the money ready, or agree a later date."),
		cols=[("name", _("Bill"), "link:Purchase Invoice"), SUPP, ("bill_no", _("Supplier bill no."), "text"), ("date", _("Due date"), "date"), ("amount", _("Pending"), "money")],
		sql="""SELECT name, supplier_name AS party, bill_no, due_date AS date, outstanding_amount AS amount FROM `tabPurchase Invoice`
			WHERE docstatus = 1 AND is_return = 0 AND outstanding_amount > 1 AND due_date BETWEEN %(today)s AND %(next7)s ORDER BY due_date, outstanding_amount DESC"""),
	"no_eway": dict(tab="accounts", level="amber", title=_("Big invoices without an e-Way Bill"),
		why=_("Invoices above ₹50,000 in the last {0} days with no e-Way Bill: goods can be stopped on the road.").format(LIMITS["recent"]),
		who=_("Dispatch / Accounts"),
		do=_("Ask dispatch why. It is fine if the goods were collected by hand or sent before."),
		cols=[("name", _("Invoice"), "link:Sales Invoice"), PARTY, ("date", _("Date"), "date"), DAYS, AMT, WHO],
		sql="""SELECT name, customer_name AS party, posting_date AS date, DATEDIFF(%(today)s, posting_date) AS days, base_grand_total AS amount, owner AS person
			FROM `tabSales Invoice` WHERE docstatus = 1 AND is_return = 0 AND is_consolidated = 0 AND is_opening != 'Yes' AND base_grand_total > %(eway)s
				AND IFNULL(ewaybill, '') = '' AND posting_date >= %(recent)s ORDER BY base_grand_total DESC"""),

	# ---------------------------------------------------------------- Bank & Entries
	"bank_unmatched": dict(tab="bank", level="red", title=_("In the bank, not matched in the books"),
		why=_("The bank statement shows this money coming in or going out, but it is not matched with any entry in our system. Either the entry is missing, or nobody has matched it yet."),
		who=_("Accounts"),
		do=_("Open the Bank Reconciliation Tool, start with the biggest amounts: match the line, or make the missing entry."),
		cols=[("name", _("Bank line"), "link:Bank Transaction"), ("date", _("Date"), "date"), DAYS, ("kind", _("In / out"), "text"), ("subject", _("Bank description"), "text"), ("amount", _("Not matched"), "money"), ("note", _("Note"), "text")],
		rows=_bank_unmatched, hint=_bank_unmatched_hint),
	"book_unmatched": dict(tab="bank", level="red", title=_("In the books, not matched with the bank"),
		why=_("Our system says this money was paid or received through the bank, but it is not matched with the bank statement. Either it is not matched yet, the cheque is not cleared, or the entry is wrong."),
		who=_("Accounts"),
		do=_("Match it with the bank line. If the bank never shows it, find out why and cancel the wrong entry."),
		cols=[("name", _("Entry"), "dyn:doctype"), ("date", _("Date"), "date"), DAYS, ("kind", _("In / out"), "text"), ("party", _("Party"), "text"), ("ref", _("Reference"), "text"), ("amount", _("Amount"), "money"), WHO], rows=_not_in_bank),
	"bank_line_twice": dict(tab="bank", level="red", title=_("Bank statement line loaded twice"),
		why=_("The same bank line (same date, amount and description) is in the system two or more times. Part of the statement was probably uploaded twice."),
		who=_("Accounts"),
		do=_("Compare with the real bank statement, then cancel the extra copies. Don't make a new entry for them: the money would be counted twice."),
		cols=[("name", _("Bank line"), "link:Bank Transaction"), ("date", _("Date"), "date"), ("suggest", _("Suggestion"), "suggest"), ("status", _("Status"), "text"), ("uploaded", _("Uploaded on"), "date"), ("subject", _("Bank description"), "text"), ("in_amt", _("Received"), "money"), ("out_amt", _("Paid"), "money")],
		rows=_bank_lines_twice),
	"bank_wrong_side": dict(tab="bank", level="red", title=_("Bank line on the wrong side"),
		why=_("The bank's description says money received, but the line was loaded as paid, or the other way round. It can't be matched correctly."), who=_("Accounts"),
		do=_("Compare with the real bank statement. Undo any match, cancel the line and enter it again on the right side."),
		cols=[("name", _("Bank line"), "link:Bank Transaction"), ("date", _("Date"), "date"), ("loaded", _("Loaded as"), "text"), ("should", _("Should be"), "text"), ("status", _("Status"), "text"), ("subject", _("Bank description"), "text"), ("amount", _("Amount"), "money")],
		rows=lambda p: wrong_side_lines()),
	"negative_cash": dict(tab="bank", level="red", title=_("Cash or wallet below zero"),
		why=_("The system says we paid out more cash than we had. That can't happen with real cash, so a receipt was not entered or a payment was put on the wrong account."),
		who=_("Accounts Manager"),
		do=_("Check the entries from the day it went below zero, add the missing receipt or correct the wrong payment. Count the cash the same day."),
		cols=[("name", _("Account"), "link:Account"), ("amount", _("Balance"), "money"), ("date", _("Below zero since"), "date"), ("entry", _("Biggest payment out"), "dyn:entry_type"), ("entry_date", _("Dated"), "date"), ("entry_amount", _("Entry amount"), "money"), ("person", _("Entered by"), "user")],
		rows=_negative_cash),
	"payment_twice": dict(tab="bank", level="red", title=_("Payment entered twice"),
		why=_("The same bank reference is entered for more money than the bank shows, or the same party has the same amount on the same day. One may be a double entry."), who=_("Accounts Manager"),
		do=_("Check the bank: if only one went, cancel the other. Usually it is the one not matched with the bank."),
		cols=[("name", _("Payment"), "link:Payment Entry"), ("kind", _("Kind"), "text"), ("party", _("Party"), "text"), ("date", _("Date"), "date"), ("ref", _("Reference"), "text"), ("matched", _("With the bank"), "text"), ("amount", _("Amount"), "money"), WHO],
		rows=_payment_twice),
	"wrong_gst": dict(tab="bank", level="red", title=_("Wrong type of GST"),
		why=_("Inside our state the GST must be CGST + SGST; for another state it must be IGST. These documents have the wrong one, so the GST return will be wrong."),
		who=_("Accounts"),
		do=_("Ask accounts to correct the invoice before filing GST."),
		cols=[("name", _("Document"), "dyn:doctype"), ("party", _("Party"), "text"), ("date", _("Date"), "date"), ("note", _("Problem"), "text"), AMT, WHO], rows=_wrong_gst),
	"supplier_advance": dict(tab="bank", level="amber", title=_("Suppliers paid more than their bills"),
		why=_("We paid these suppliers more than the bills we have from them. It is an advance, a bill we never entered, or a payment to the wrong supplier."),
		who=_("Accounts, Purchase"),
		do=_("Get the bill or the goods from the supplier. Don't pay them again before that."),
		cols=[("name", _("ID"), "link:Supplier"), SUPP, ("amount", _("Paid without bill"), "money"), ("entry", _("Biggest open payment"), "dyn:entry_type"), ("entry_date", _("Dated"), "date"), ("entry_amount", _("Entry amount"), "money"), ("person", _("Entered by"), "user")],
		rows=_paid_extra("Supplier")),
	"customer_credit": dict(tab="bank", level="amber", title=_("Customers who paid more than billed"),
		why=_("These customers paid us more than we billed them. It is an advance, an invoice we never made, or money put on the wrong customer."),
		who=_("Accounts"),
		do=_("Check if goods or an invoice are due to them, or if the money belongs to another customer."),
		cols=[("name", _("ID"), "link:Customer"), PARTY, ("amount", _("Extra received"), "money"), ("entry", _("Biggest open credit"), "dyn:entry_type"), ("entry_date", _("Dated"), "date"), ("entry_amount", _("Entry amount"), "money"), ("person", _("Entered by"), "user")],
		rows=_paid_extra("Customer")),
	"statement_old": dict(tab="bank", level="amber", title=_("Bank statement not up to date"),
		why=_("The bank statement was not uploaded for {0} days or more, so nobody can check if the bank and our system agree.").format(LIMITS["statement"]),
		who=_("Accounts"),
		do=_("Upload the statement now, and then every week."),
		cols=[("name", _("Bank account"), "link:Bank Account"), ("date", _("Statement up to"), "date"), DAYS, ("last_entry", _("Last entry in our system"), "date"), ("person", _("Last uploaded by"), "user")], rows=_statement_old),
	"opening_open": dict(tab="bank", level="amber", one=True, title=_("Opening balance not tallied"),
		why=_("In the old balances entered on 31-10-2026, what we have and what we owe should come to the same total. The difference in the last line is missing or entered wrong."),
		who=_("Accounts Manager, auditor"),
		do=_("Compare each line with the old software's closing balance of 31-10-2026 and correct the one that differs. Must be done before the year-end closing."),
		cols=[("name", _("What was entered"), "text"), ("have", _("What we have"), "money"), ("owe", _("What we owe"), "money"), ("amount", _("Difference"), "money"), ("n", _("Entries"), "qty"), ("entry", _("Biggest entry"), "dyn:entry_type"), ("entry_date", _("Entered on"), "date"), ("person", _("Entered by"), "user")],
		rows=_opening_parts),
	"ledger_side": dict(tab="bank", level="amber", title=_("Accounts with an unusual balance"),
		why=_("Some accounts can only go one way: an expense is money spent, a tax payable is money we owe. These show the opposite, so an entry was probably put on the wrong account. The list shows the biggest such entry."),
		who=_("Accounts Manager"),
		do=_("Open the entry shown and move it to the right account. If tax was paid in advance, it can be correct."),
		cols=[("name", _("Account"), "link:Account"), ("root_type", _("Type"), "text"), ("is_now", _("Balance is"), "text"), ("should", _("Normally"), "text"), ("amount", _("Balance"), "money"), ("entry", _("Biggest entry on this side"), "dyn:entry_type"), ("entry_date", _("Dated"), "date"), ("entry_amount", _("Entry amount"), "money"), ("person", _("Entered by"), "user")], rows=_ledger_side),
	"late_entry": dict(tab="bank", level="amber", title=_("Entries made late"),
		why=_("Entered in the last {0} days but with a date more than {1} days older. It changes the accounts and GST of a month that was already checked.").format(LIMITS["recent"], LIMITS["late_entry"]),
		who=_("Accounts Manager, management"),
		do=_("Check why it was late. Fix a closing date each month, after which old dates are not allowed."),
		cols=[("name", _("Entry"), "dyn:doctype"), ("doctype", _("Kind"), "text"), ("date", _("Dated"), "date"), ("made", _("Entered on"), "date"), ("days", _("Days late"), "days"), ("amount", _("Amount"), "money"), ("person", _("Entered by"), "user")],
		sql="""SELECT voucher_type AS doctype, voucher_no AS name, MIN(posting_date) AS date, DATE(MIN(creation)) AS made, DATEDIFF(MIN(creation), MIN(posting_date)) AS days,
				SUM(debit) AS amount, MIN(owner) AS person
			FROM `tabGL Entry` WHERE is_cancelled = 0 AND is_opening != 'Yes' AND creation >= %(recent)s AND DATEDIFF(creation, posting_date) > %(late_days)s
				AND voucher_type IN ('Sales Invoice', 'Purchase Invoice', 'Payment Entry', 'Journal Entry')
			GROUP BY voucher_type, voucher_no ORDER BY days DESC"""),

	# ---------------------------------------------------------------- Stores
	"pos_closing": dict(tab="stores", level="red", title=_("Store day not closed properly"),
		why=_("A POS closing failed or was left as a draft: that day's sales may not be in the accounts."),
		who=_("Store manager, Accounts"),
		do=_("Ask accounts to finish these closings, so the store's sales are complete."),
		cols=[("name", _("POS Closing"), "link:POS Closing Entry"), ("store", _("Store"), "text"), ("date", _("Date"), "date"), DAYS, ("status", _("Status"), "text"), AMT, ("person", _("Cashier"), "user")],
		sql="""SELECT name, pos_profile AS store, posting_date AS date, DATEDIFF(%(today)s, posting_date) AS days, status, grand_total AS amount, user AS person
			FROM `tabPOS Closing Entry` WHERE docstatus < 2 AND (status = 'Failed' OR docstatus = 0) AND posting_date < %(today)s ORDER BY posting_date DESC"""),
	"pos_cash": dict(tab="stores", level="amber", title=_("Store cash short or extra"),
		why=_("Cash counted at closing did not match the system in the last {0} days. Minus = short.").format(LIMITS["recent"]),
		who=_("Store manager"),
		do=_("Ask the store for the reason. If it is always the same store or cashier, check on site."),
		cols=[("name", _("POS Closing"), "link:POS Closing Entry"), ("store", _("Store"), "text"), ("date", _("Date"), "date"), ("amount", _("Short (−) / extra"), "money"), ("reason", _("Reason given"), "text"), ("person", _("Cashier"), "user")],
		sql="""SELECT name, pos_profile AS store, posting_date AS date, custom_cash_short_extra AS amount, custom_difference_reason AS reason, user AS person
			FROM `tabPOS Closing Entry` WHERE docstatus = 1 AND ABS(IFNULL(custom_cash_short_extra, 0)) >= 1 AND posting_date >= %(recent)s
			ORDER BY ABS(custom_cash_short_extra) DESC"""),

	# ---------------------------------------------------------------- Master Data
	"customer_twice": dict(tab="master", level="red", title=_("Customer entered twice"),
		why=_("Same GSTIN and nearly the same name: orders and payments are split over two accounts."),
		who=_("Admin"),
		do=_("Approve combining them. The suggestion keeps the one with the most linked documents, and its history stays."),
		links="Customer",
		cols=[("name", _("ID"), "link:Customer"), ("title", _("Customer"), "text"), ("suggest", _("Suggestion"), "suggest")] + CUSTOMER_LINKS + [("gstin", _("GSTIN"), "text")],
		rows=lambda p: _same_gstin("Customer", True)),
	"supplier_twice": dict(tab="master", level="red", title=_("Supplier entered twice"),
		why=_("Same GSTIN and nearly the same name: a bill can be entered and paid twice."),
		who=_("Admin"),
		do=_("Approve combining them. Until then, check both before paying."),
		links="Supplier",
		cols=[("name", _("ID"), "link:Supplier"), ("title", _("Supplier"), "text"), ("suggest", _("Suggestion"), "suggest")] + SUPPLIER_LINKS + [("gstin", _("GSTIN"), "text")],
		rows=lambda p: _same_gstin("Supplier", True)),
	"customer_same_gstin": dict(tab="master", level="amber", title=_("Customers sharing a GSTIN"),
		why=_("Different customer names with one GST number. This is normal for branches of one company, and wrong if the companies are different."),
		who=_("Admin"),
		do=_("Look for names that don't belong together. Branches of one company are fine."),
		links="Customer",
		cols=[("gstin", _("GSTIN"), "text"), ("name", _("ID"), "link:Customer"), ("title", _("Customer"), "text")] + CUSTOMER_LINKS,
		rows=lambda p: _same_gstin("Customer", False)),
	"supplier_same_gstin": dict(tab="master", level="amber", title=_("Suppliers sharing a GSTIN"),
		why=_("Different supplier names on one GSTIN."), who=_("Admin"),
		do=_("Confirm both are needed, for example one for goods and one for job work."),
		links="Supplier",
		cols=[("gstin", _("GSTIN"), "text"), ("name", _("ID"), "link:Supplier"), ("title", _("Supplier"), "text")] + SUPPLIER_LINKS,
		rows=lambda p: _same_gstin("Supplier", False)),
	"customer_same_name": dict(tab="master", level="amber", title=_("Customers with the same name"),
		why=_("Exactly the same name on two or more customers, whatever the GSTIN."), who=_("Admin"),
		do=_("Confirm if they are different places. If so, the branch should be in the name."),
		links="Customer",
		cols=[("title", _("Customer"), "text"), ("name", _("ID"), "link:Customer"), ("gstin", _("GSTIN"), "text")] + CUSTOMER_LINKS,
		sql="""SELECT x.k AS grp, c.name, c.customer_name AS title, c.gstin, c.mobile_no, c.creation, c.owner FROM tabCustomer c
			JOIN (SELECT LOWER(TRIM(customer_name)) AS k FROM tabCustomer WHERE disabled = 0 GROUP BY k HAVING COUNT(*) > 1) x ON x.k = LOWER(TRIM(c.customer_name))
			WHERE c.disabled = 0 ORDER BY x.k, c.creation"""),
	"supplier_same_name": dict(tab="master", level="amber", title=_("Suppliers with the same name"),
		why=_("Exactly the same name on two or more suppliers, whatever the GSTIN."), who=_("Admin"),
		do=_("Confirm if they are different places. If not, use only the one with the documents."),
		links="Supplier",
		cols=[("title", _("Supplier"), "text"), ("name", _("ID"), "link:Supplier"), ("gstin", _("GSTIN"), "text")] + SUPPLIER_LINKS,
		sql="""SELECT x.k AS grp, c.name, c.supplier_name AS title, c.gstin, c.mobile_no, c.creation, c.owner FROM tabSupplier c
			JOIN (SELECT LOWER(TRIM(supplier_name)) AS k FROM tabSupplier WHERE disabled = 0 GROUP BY k HAVING COUNT(*) > 1) x ON x.k = LOWER(TRIM(c.supplier_name))
			WHERE c.disabled = 0 ORDER BY x.k, c.creation"""),
	"customer_same_mobile": dict(tab="master", level="amber", title=_("Customers with the same mobile"),
		why=_("One mobile number on two or more customers. Normal for branches with one contact."), who=_("Admin"),
		do=_("Usually one contact for many branches. Look for a customer entered twice."),
		links="Customer",
		cols=[("mobile", _("Mobile"), "text"), ("name", _("ID"), "link:Customer"), ("title", _("Customer"), "text")] + CUSTOMER_LINKS,
		sql="""SELECT x.k AS grp, x.k AS mobile, c.name, c.customer_name AS title, c.gstin, c.creation FROM tabCustomer c
			JOIN (SELECT RIGHT(REPLACE(mobile_no, ' ', ''), 10) AS k FROM tabCustomer WHERE disabled = 0 AND LENGTH(IFNULL(mobile_no, '')) >= 10 GROUP BY k HAVING COUNT(*) > 1) x
				ON x.k = RIGHT(REPLACE(c.mobile_no, ' ', ''), 10)
			WHERE c.disabled = 0 ORDER BY x.k, c.creation"""),
	"no_credit_limit": dict(tab="master", level="amber", title=_("Big overdue, no credit limit"),
		why=_("Customers with overdue invoices above ₹1 lakh and no credit limit: the system never stops new orders for them."),
		who=_("Management"),
		do=_("Decide a credit limit for each, biggest overdue first."),
		cols=[("name", _("ID"), "link:Customer"), PARTY, ("days", _("Oldest (days)"), "days"), ("amount", _("Overdue"), "money"), ("person", _("Merchandiser"), "user")],
		sql="""SELECT c.name, c.customer_name AS party, DATEDIFF(%(today)s, MIN(s.due_date)) AS days, SUM(s.outstanding_amount) AS amount, c.custom_merchandiser_user AS person
			FROM `tabSales Invoice` s JOIN tabCustomer c ON c.name = s.customer
			WHERE s.docstatus = 1 AND s.is_return = 0 AND s.outstanding_amount > 1 AND s.due_date < %(today)s
				AND NOT EXISTS (SELECT 1 FROM `tabCustomer Credit Limit` l WHERE l.parenttype = 'Customer' AND l.parent = c.name AND l.credit_limit > 0)
			GROUP BY c.name HAVING amount > %(big_overdue)s ORDER BY amount DESC"""),
}


# ------------------------------------------------------------------ the reports and pages behind the flags
# key → (tab, name shown, kind, target, what it shows). Kinds: report, page (a desk page), route (any /app path).
REPORTS = {
	"order_flow": ("operations", _("Order Flow Dashboard"), "page", "order-flow", _("Every order from approval to delivery, with purchase, job work and logistics.")),
	"fulfilment": ("operations", _("Order Fulfilment and On-Time Delivery"), "report", "Order Fulfilment and On-Time Delivery", _("Each order's stage, and if it is on time, late or overdue.")),
	"vendor": ("operations", _("Purchase Order and Vendor Performance"), "report", "Purchase Order and Vendor Performance", _("Purchase and stitching orders: received, billed, on time or late, by supplier.")),
	"jobber": ("operations", _("Jobber Tracker"), "page", "jobber-tracker", _("Stitching jobbers: what is pending, for how long, and raw material sent less or extra.")),
	"embroidery": ("operations", _("Embroidery Tracker"), "page", "embroidery-tracker", _("Every embroidery job: where the goods are now and what is next.")),
	"inward": ("operations", _("Inward Register"), "report", "Inward Register", _("All goods and job work received, with rejections.")),
	"dispatch": ("operations", _("Dispatch and LR Tracking"), "report", "Dispatch and LR Tracking", _("Transporter and LR number of goods sent and received.")),
	"item_ledger": ("operations", _("Item Stock Ledger"), "page", "item-stock-ledger", _("One item's full movement, with what each jobber still holds.")),
	"lead": ("crm", _("Lead Report"), "report", "Lead Report", _("Leads and Business Contacts by stage, owner and activity.")),
	"crm": ("crm", _("CRM Dashboard"), "route", "crm-dashboard", _("Leads, pipeline, visits and follow-ups of the team.")),
	"billing": ("accounts", _("Finance Billing and Collections"), "report", "Finance Billing and Collections", _("Sales and purchase bills: paid, part paid and unpaid.")),
	"debtors": ("accounts", _("Debtors and Creditors Outstanding"), "report", "Debtors and Creditors Outstanding", _("What every customer owes, or we owe every supplier, on a date.")),
	"group": ("accounts", _("Group Outstanding"), "page", "group-outstanding", _("Outstanding of a whole customer or supplier group, with statement.")),
	"receivable": ("accounts", _("Accounts Receivable (ageing)"), "report", "Accounts Receivable", _("Customer dues by age: 30, 60, 90 days and more.")),
	"payable": ("accounts", _("Accounts Payable (ageing)"), "report", "Accounts Payable", _("Supplier dues by age: 30, 60, 90 days and more.")),
	"closing_stock": ("accounts", _("Closing Stock Summary"), "report", "Closing Stock Summary", _("Stock quantity and value by warehouse and item group.")),
	"tax": ("accounts", _("Tax and Statutory Filing Tracker"), "report", "Tax and Statutory Filing Tracker", _("GST, TDS, PF and other filings: due and overdue.")),
	"tds": ("accounts", _("TDS Register"), "report", "TDS Register", _("TDS deducted and deposited, by section and supplier.")),
	"gstr3b": ("accounts", _("GSTR-3B Purchase Detail"), "page", "gstr-3b-purchase", _("Every figure of GSTR-3B with the invoices behind it.")),
	"gstr1": ("accounts", _("GSTR-1 B2CS Detail"), "page", "gstr-1-b2cs", _("Sales to customers without GSTIN, for GSTR-1.")),
	"expense": ("accounts", _("Expense Claim Summary"), "report", "Expense Claim Summary", _("Staff expense claims and their approval.")),
	"reco_tool": ("bank", _("Bank Reconciliation Tool"), "route", "bank-reconciliation-tool", _("Match the bank statement with the entries.")),
	"reco": ("bank", _("Bank Reconciliation Statement"), "report", "Bank Reconciliation Statement", _("Books balance against bank balance, with the entries between them.")),
	"ledger": ("bank", _("General Ledger"), "report", "General Ledger", _("Every entry of an account or party.")),
	"trial": ("bank", _("Trial Balance"), "report", "Trial Balance", _("Balance of every account.")),
	"store_ops": ("stores", _("Store Daily Ops and Sales"), "report", "Store Daily Ops and Sales", _("Each store's day: sales, closing and cash difference.")),
	"store_cash": ("stores", _("Store Cash Book"), "report", "Store Cash Book", _("Cash in, out and in hand at each store.")),
	"store_stock": ("stores", _("Stock Balance Summary"), "report", "Stock Balance Summary", _("Stock at the stores by item.")),
	"pos_stock": ("stores", _("POS Stock Requests & Transfers"), "page", "pos-stock", _("Store stock, and goods sent back to HO.")),
	"roles": ("master", _("Roles and Permissions"), "page", "roles-and-permissions", _("Who can see and do what.")),
}
# flag → the reports that show it in full, opened with these filters
SEE = {
	"followup_overdue": [("crm", {}), ("lead", {})], "no_sales_person": [("fulfilment", {})], "lead_no_activity": [("lead", {}), ("crm", {})],
	"lead_closure_past": [("lead", {}), ("crm", {})], "quotation_draft": [("crm", {})], "quotation_expired": [("crm", {})], "lead_same_mobile": [("lead", {})],
	"so_late": [("fulfilment", {"on_time_filter": ["Overdue"]}), ("order_flow", {})], "so_approval": [("order_flow", {})], "so_same_po": [("fulfilment", {})],
	"negative_stock": [("item_ledger", {})], "sco_late": [("jobber", {}), ("vendor", {"po_type": "Subcontracting", "timeline_filter": ["Overdue"]})],
	"po_late": [("vendor", {"po_type": "Normal", "timeline_filter": ["Overdue"]})], "mr_pending": [("order_flow", {})], "embroidery_old": [("embroidery", {})],
	"rm_extra": [("jobber", {})], "rm_less": [("jobber", {})], "rm_none": [("jobber", {})], "so_no_po": [("fulfilment", {})],
	"receipt_same_invoice": [("inward", {})], "bill_same_no": [("billing", {"side": "Purchase"})],
	"receivable_overdue": [("group", {"party_type": "Customer", "show": "overdue"}), ("receivable", {}), ("billing", {"side": "Sales", "payment_status": ["Unpaid", "Partly Paid"]})],
	"receive_soon": [("receivable", {})], "opening_receivable": [("debtors", {"party_type": "Customer"}), ("group", {"party_type": "Customer"})],
	"payable_overdue": [("group", {"party_type": "Supplier", "show": "overdue"}), ("payable", {}), ("billing", {"side": "Purchase", "payment_status": ["Unpaid", "Partly Paid"]})],
	"pay_soon": [("payable", {})], "delivery_unbilled": [("fulfilment", {"stage_filter": ["Delivered (to bill)"]})],
	"receipt_unbilled": [("inward", {"status": "To Bill"}), ("vendor", {"billing_status": ["Not Billed", "Partially Billed"]})],
	"no_irn": [("billing", {"side": "Sales"}), ("tax", {})], "no_eway": [("dispatch", {})], "below_cost": [("closing_stock", {})], "unallocated": [("debtors", {})],
	"bank_unmatched": [("reco_tool", {}), ("reco", {})], "book_unmatched": [("reco_tool", {}), ("reco", {})], "bank_line_twice": [("reco_tool", {})], "bank_wrong_side": [("reco_tool", {})],
	"statement_old": [("reco_tool", {})], "negative_cash": [("ledger", {}), ("store_cash", {})], "payment_twice": [("reco", {})], "wrong_gst": [("gstr3b", {}), ("tax", {})],
	"supplier_advance": [("group", {"party_type": "Supplier", "show": "credits"}), ("debtors", {"party_type": "Supplier", "balance": "Dr only"})], "customer_credit": [("group", {"party_type": "Customer", "show": "credits"}), ("debtors", {"party_type": "Customer", "balance": "Cr only"})],
	"opening_open": [("trial", {})], "ledger_side": [("trial", {})], "late_entry": [("ledger", {})],
	"pos_closing": [("store_ops", {})], "pos_cash": [("store_ops", {}), ("store_cash", {})], "no_credit_limit": [("receivable", {})],
}


def _reports():
	"""The reports and pages that exist on this site and this user may open."""
	out = []
	for key, (tab, label, kind, target, about) in REPORTS.items():
		if kind != "route":
			dt = kind.title()
			if not frappe.db.exists(dt, target) or (dt == "Report" and cint(frappe.db.get_value(dt, target, "disabled"))):
				continue
			if not frappe.get_doc(dt, target).is_permitted():
				continue
		route = f"query-report/{target}" if kind == "report" else target
		out.append({"key": key, "tab": tab, "label": label, "route": route, "about": about})
	return out


def _money():
	"""The figures on top of the Summary: label, amount, note, and the flag or report it opens."""
	from erp_dacsinc_custom.party_group import get_parties_outstanding

	def party(party_type):   # the page's own figures, so the two always agree
		rows = get_parties_outstanding(party_type)["parties"]
		return sum(r.due for r in rows), sum(r.overdue for r in rows)

	owed, owed_late = party("Customer")
	owe, owe_late = party("Supplier")
	kind = {t: v for t, v in frappe.db.sql("""SELECT IF(a.account_type = 'Cash', 'Cash', 'Bank'), SUM(g.debit - g.credit) FROM `tabGL Entry` g
		JOIN tabAccount a ON a.name = g.account WHERE g.is_cancelled = 0 AND a.account_type IN ('Bank', 'Cash') GROUP BY 1""")}
	return [
		{"label": _("Customers owe us"), "amount": owed, "late": owed_late, "report": "group", "options": {"party_type": "Customer"}},
		{"label": _("We owe suppliers"), "amount": owe, "late": owe_late, "report": "group", "options": {"party_type": "Supplier"}},
		{"label": _("Bank, as per books"), "amount": flt(kind.get("Bank")), "note": _("minus = overdrawn or entries missing"), "flag": "bank_unmatched"},
		{"label": _("Cash, as per books"), "amount": flt(kind.get("Cash")), "note": _("HO and stores"), "report": "store_cash"},
	]


# ------------------------------------------------------------------ reading them
def _check():
	if not frappe.get_doc("Page", PAGE).is_permitted():
		frappe.throw(_("Not permitted to open Red Flags."), frappe.PermissionError)


def _rows(key, links=True):
	"""links=False: only the count is needed (the summary)."""
	f, p = FLAGS[key], _params()
	rows = f["rows"](p) if f.get("rows") else frappe.db.sql(f["sql"], p, as_dict=True)
	if links and f.get("links") and rows:
		_add_links(f["links"], rows)
		if any(c[0] == "suggest" for c in f["cols"]):
			_suggest(rows)
	return rows


def _totals(key, rows):
	groups = {r["grp"] for r in rows if r.get("grp")}
	has_amount = any(c[0] == "amount" for c in FLAGS[key]["cols"])
	return {"count": 1 if rows and FLAGS[key].get("one") else len(groups) or len(rows), "records": len(rows), "grouped": bool(groups),
	        "amount": sum(flt(r.get("amount")) for r in rows) if has_amount and not groups else None}


@frappe.whitelist()
def get_summary(refresh=0):
	"""Every flag with its count. Kept for 10 minutes; Refresh works it out again."""
	_check()
	cached = None if cint(refresh) else frappe.cache.get_value(CACHE_KEY)
	if cached:
		return dict(cached, reports=_reports())   # what a user may open is theirs, not kept
	flags = [dict(key=k, tab=f["tab"], level=f["level"], title=f["title"], why=f["why"], who=f["who"], do=f["do"], **_totals(k, _rows(k, links=False))) for k, f in FLAGS.items()]
	out = {"as_on": format_datetime(now_datetime(), "dd-MM-yyyy hh:mm a"), "tabs": TABS, "flags": flags, "money": _money(), "see": SEE}
	frappe.cache.set_value(CACHE_KEY, out, expires_in_sec=CACHE_SECONDS)
	return dict(out, reports=_reports())


NO_CREATOR = ("Account", "Bank Account", "Item")   # set up once by the ERP team; the entry's own person is shown instead


def _cols(key):
	"""The flag's columns, with who created the document when no column says so already."""
	cols = FLAGS[key]["cols"]
	first = next((c[2][5:] for c in cols if c[2].startswith("link:")), None)
	if not first or first in NO_CREATOR or any(c[2] == "user" and c[1] in (_("Created by"), _("Entered by"), _("Raised by"), _("Cashier")) for c in cols):
		return cols
	return cols + [("made_by", _("Uploaded by") if first == "Bank Transaction" else _("Created by"), "user")]


def _with_names(key, rows):
	cols = _cols(key)
	if cols[-1][0] == "made_by" and rows:
		dt = next(c[2][5:] for c in cols if c[2].startswith("link:"))
		who = _owners((dt, r["name"]) for r in rows)
		for r in rows:
			r["made_by"] = who.get((dt, r["name"]))
	for r in rows:   # bank descriptions come with codes such as &apos;
		if r.get("subject"):
			r["subject"] = html.unescape(r["subject"])
	fields = [c[0] for c in cols if c[2] == "user"]
	names = dict(frappe.db.sql("SELECT name, full_name FROM tabUser")) if fields else {}
	for r in rows:
		for f in fields:
			r[f] = names.get(r.get(f)) or r.get(f) or ""
	return rows


@frappe.whitelist()
def get_flag(key):
	_check()
	if key not in FLAGS:
		frappe.throw(_("Unknown red flag."))
	rows = _rows(key)
	hint = FLAGS[key]["hint"](rows) if FLAGS[key].get("hint") else ""
	return dict(_totals(key, rows), hint=hint, cols=_cols(key), rows=_with_names(key, rows))


@frappe.whitelist()
def export_excel(key=None):
	"""One flag's list, or (no key) a summary sheet and every flag that has something."""
	_check()
	if key and key not in FLAGS:
		frappe.throw(_("Unknown red flag."))
	from openpyxl import Workbook
	from openpyxl.styles import Font, PatternFill

	from erp_dacsinc_custom.export_letter_head import add_to_workbook

	wb = Workbook()
	wb.remove(wb.active)

	def sheet(title, head, rows):
		ws = wb.create_sheet(re.sub(r"[\\/*?:\[\]]", " ", title)[:31])
		ws.append(head)
		for c in ws[1]:
			c.font, c.fill = Font(bold=True, color="1E40AF"), PatternFill("solid", fgColor="DBEAFE")
		for r in rows:
			ws.append(r)
			for c in ws[ws.max_row]:
				if c.data_type == "f":   # a name typed as "=..." is text, not a formula
					c.data_type = "s"
		for i, h in enumerate(head):
			longest = max([len(str(h))] + [len(str(r[i] if r[i] is not None else "")) for r in rows[:300]])
			ws.column_dimensions[ws.cell(row=1, column=i + 1).column_letter].width = min(max(longest + 2, 10), 50)

	lists = {k: _with_names(k, _rows(k)) for k in ([key] if key else FLAGS)}
	if not key:
		body = []
		for k, f in FLAGS.items():
			t = _totals(k, lists[k])
			body.append([TABS[f["tab"]], f["title"], "Act now" if f["level"] == "red" else "Watch", t["count"], t["amount"], f["why"], f["who"], f["do"]])
		sheet("Summary", ["Module", "Red flag", "Level", "Count", "Amount", "What this means", "Who should act", "What to do"], body)
	for k, rows in lists.items():
		if rows or key:
			cols = _cols(k)
			sheet(FLAGS[k]["title"], [c[1] for c in cols],
			      [[flt(r.get(c[0]), 2) if c[2] in ("money", "qty") else getdate(r.get(c[0])) if c[2] == "date" and r.get(c[0]) else r.get(c[0]) for c in cols] for r in rows])
	title = FLAGS[key]["title"] if key else _("Red Flags")
	add_to_workbook(wb, title)
	bio = io.BytesIO()
	wb.save(bio)
	frappe.response["filename"] = f"{title} {format_datetime(now_datetime(), 'dd-MM-yyyy')}.xlsx".replace("/", " ")
	frappe.response["filecontent"] = bio.getvalue()
	frappe.response["type"] = "binary"
