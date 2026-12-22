# TDS Register — every TDS we deduct (Purchase Invoice "Deduct" rows, Payment Entry TDS deductions,
# Journal Entries for rent / remuneration…) and every deposit to the government, read from the GL of
# the TDS ledgers so nothing is missed whichever way it was booked (docs/tds-report.md).
#
# ERPNext's own "Tax Withholding Details" / "TDS Computation Summary" see only ledgers attached to a
# Tax Withholding Category; ours are not ("No Tax Withholding Accounts found for this company").

from collections import OrderedDict, defaultdict

import frappe
from frappe import _
from erpnext.accounts.utils import get_fiscal_year
from frappe.utils import add_days, add_months, cint, flt, get_first_day, get_last_day, getdate

# Section by ledger (docs/chart-of-accounts.md). A ledger attached to a Tax Withholding Category takes
# the section from the category instead. Ledgers not listed show "—" until the accountant names one.
SECTION_BY_LEDGER = {
	"TDS on Contract": "194C",
	"TDS on Professional": "194J",
	"TDS on Rent": "194I",
	"TDS on Commission": "194H",
	"TDS on Purchases": "194Q",
}

# 4th character of a PAN → deductee status (Income Tax Department PAN structure).
PAN_STATUS = {
	"P": "Individual", "C": "Company", "H": "HUF", "F": "Firm / LLP", "A": "AOP", "T": "Trust",
	"B": "BOI", "L": "Local Authority", "J": "Artificial Juridical Person", "G": "Government",
}

VIEWS = ("Deductions", "By Ledger", "By Month", "By Supplier")


def execute(filters=None):
	filters = frappe._dict(filters or {})
	if not filters.company:
		filters.company = frappe.defaults.get_user_default("Company") or frappe.get_all("Company", pluck="name", limit=1)[0]
	filters.from_date = getdate(filters.from_date or get_fiscal_year(getdate(), company=filters.company)[1])
	filters.to_date = getdate(filters.to_date or getdate())
	if filters.from_date > filters.to_date:
		frappe.throw(_("From Date must be before To Date"))
	view = filters.view if filters.view in VIEWS else "Deductions"
	if view != "Deductions":
		# Entry is a Deductions-only filter; its box is hidden in the other views but its value is still sent.
		filters.entry = None

	ledgers = tds_ledgers(filters.company)
	if filters.tds_account:
		wanted = set(_as_list(filters.tds_account))
		ledgers = OrderedDict((k, v) for k, v in ledgers.items() if k in wanted)
	if not ledgers:
		return _columns(view), [], _("No TDS ledger found for {0}.").format(filters.company)

	rows = get_entries(filters, ledgers)
	opening = get_opening(filters, ledgers)
	summary = _report_summary(rows, opening, filters)

	if view == "By Ledger":
		data = by_ledger(rows, opening, ledgers, filters)
	elif view == "By Month":
		data = by_month(rows, opening, ledgers, filters)
	elif view == "By Supplier":
		data = by_supplier(rows)
	else:
		data = rows
	return _columns(view), data, None, None, summary


# ---------------------------------------------------------------------------------------------------
# Ledgers
# ---------------------------------------------------------------------------------------------------

def tds_ledgers(company):
	"""{account: section} for the TDS ledgers we owe (liability): named "TDS…", or attached to a Tax
	Withholding Category. TDS Receivable (customers' TDS, an asset) is not ours to deposit."""
	accounts = frappe.get_all("Account", filters={"company": company, "is_group": 0, "root_type": "Liability",
	                                              "account_name": ["like", "%TDS%"]},
	                          fields=["name", "account_name"], order_by="lft")
	twc = {r.account: r.parent for r in frappe.get_all("Tax Withholding Account", filters={"company": company},
	                                                    fields=["account", "parent"])}
	names = {a.name: a.account_name for a in accounts}
	for acc in twc:
		if acc not in names and frappe.db.get_value("Account", acc, "root_type") == "Liability":
			names[acc] = frappe.db.get_value("Account", acc, "account_name")
	out = OrderedDict()
	for acc, account_name in names.items():
		out[acc] = _section_from_category(twc.get(acc)) or SECTION_BY_LEDGER.get((account_name or "").strip(), "")
	return out


def _section_from_category(category):
	# "TDS - 194C - Individual" → "194C"
	parts = [p.strip() for p in (category or "").split(" - ")]
	return parts[1] if len(parts) >= 2 and parts[1][:3].isdigit() else ""


# ---------------------------------------------------------------------------------------------------
# Entries (one row per GL movement on a TDS ledger)
# ---------------------------------------------------------------------------------------------------

def get_entries(filters, ledgers):
	gl = frappe.db.sql("""
		SELECT name, posting_date, account, voucher_type, voucher_no, debit, credit, party_type, party, remarks
		FROM `tabGL Entry`
		WHERE company = %(company)s AND is_cancelled = 0 AND is_opening = 'No'
		  AND account IN %(accounts)s AND posting_date BETWEEN %(from)s AND %(to)s
		ORDER BY posting_date, voucher_no, account, name
	""", {"company": filters.company, "accounts": tuple(ledgers), "from": filters.from_date, "to": filters.to_date},
		as_dict=True)
	if filters.doc_type:
		gl = [g for g in gl if g.voucher_type == TYPE_VOUCHER.get(filters.doc_type)]
	if not gl:
		return []

	by_type = defaultdict(set)
	for g in gl:
		by_type[g.voucher_type].add(g.voucher_no)
	banked = _vouchers_touching_bank([v for vs in by_type.values() for v in vs])
	pi = _purchase_invoice_details(by_type.get("Purchase Invoice"))
	pe = _payment_entry_details(by_type.get("Payment Entry"))
	je = _journal_entry_details(by_type.get("Journal Entry"))

	rows = []
	for g in gl:
		amount = flt(g.credit) - flt(g.debit)
		if amount > 0:
			entry = "Deducted"
		elif g.voucher_type in ("Journal Entry", "Payment Entry") and g.voucher_no in banked:
			entry = "Deposited"
		else:
			entry = "Reversed"
		row = frappe._dict(
			posting_date=g.posting_date, entry=entry, voucher_type=g.voucher_type, voucher_no=g.voucher_no,
			doc_type=_doc_type(g, pi), tds_account=g.account, section=ledgers.get(g.account) or "",
			tds_amount=amount if entry != "Deposited" else 0.0,
			deposited=-amount if entry == "Deposited" else 0.0,
			party_type=g.party_type, party=g.party, remarks=g.remarks,
		)
		if entry == "Deposited":
			_fill_deposit(row, g, pe, je)
		else:
			_fill_details(row, g, pi, pe, je)
		rows.append(row)

	_fill_parties(rows)
	if filters.doc_type:
		rows = [r for r in rows if r.doc_type == filters.doc_type]  # Invoice vs Debit Note
	if filters.supplier:
		rows = [r for r in rows if r.party_type == "Supplier" and r.party == filters.supplier]
	if filters.entry:
		rows = [r for r in rows if r.entry == filters.entry]
	if cint(filters.no_pan_only):
		rows = [r for r in rows if r.entry != "Deposited" and not r.pan]
	return rows


# Short document type shown in the Type column; the Type filter takes the same values.
TYPE_LABEL = {"Purchase Invoice": "Invoice", "Payment Entry": "Payment", "Journal Entry": "JV"}
TYPE_VOUCHER = {"Invoice": "Purchase Invoice", "Debit Note": "Purchase Invoice", "Payment": "Payment Entry",
                "JV": "Journal Entry"}


def _partial(filters):
	"""A filter that keeps only some of a ledger's entries: its opening balance and payable can't be shown
	against them (opening + invoices only − no deposits would overstate what is owed)."""
	return bool(filters.supplier or filters.no_pan_only or filters.doc_type or filters.entry)


def _doc_type(g, pi):
	if g.voucher_type == "Purchase Invoice" and pi.get(g.voucher_no, {}).get("is_return"):
		return "Debit Note"
	return TYPE_LABEL.get(g.voucher_type, g.voucher_type)


def _fill_deposit(row, g, pe, je):
	"""A deposit (challan payment): the bank / cash ledger it was paid from, and the challan reference."""
	if g.voucher_type == "Journal Entry" and g.voucher_no in je:
		d = je[g.voucher_no]
		row.against_account = ", ".join(d.bank_accounts)
		row.bill_no, row.bill_date = d.cheque_no, d.cheque_date
		row.remarks = d.user_remark or row.remarks
	elif g.voucher_type == "Payment Entry" and g.voucher_no in pe:
		d = pe[g.voucher_no]
		row.against_account = d.paid_from
		row.bill_no, row.bill_date = d.reference_no, d.reference_date


def _fill_details(row, g, pi, pe, je):
	"""Party, the account the TDS was cut against, the amount TDS was worked on (paid / credited), rate,
	bill no / date and totals."""
	tds = abs(row.tds_amount)
	sign = 1 if row.tds_amount >= 0 else -1
	if g.voucher_type == "Purchase Invoice" and g.voucher_no in pi:
		d = pi[g.voucher_no]
		row.party_type, row.party = "Supplier", d.supplier
		row.against_account = d.expense_accounts
		row.bill_no, row.bill_date, row.invoice_total = d.bill_no, d.bill_date, d.base_grand_total
		tax = d.tds_rows.get(g.account)
		if tax and flt(tax.rate):
			row.rate = abs(flt(tax.rate))
			row.base_amount = sign * tds * 100 / row.rate
		else:
			base = flt(d.tax_withholding_net_total) if d.apply_tds and flt(d.tax_withholding_net_total) else flt(d.base_net_total)
			row.base_amount = sign * abs(base)
		row.remarks = d.remarks
	elif g.voucher_type == "Payment Entry" and g.voucher_no in pe:
		d = pe[g.voucher_no]
		row.party_type, row.party = d.party_type, d.party
		row.against_account = d.party_account
		row.base_amount = sign * abs(d.base_amount) if d.base_amount else None
		row.bill_no = d.bills
		row.remarks = d.remarks
	elif g.voucher_type == "Journal Entry" and g.voucher_no in je:
		d = je[g.voucher_no]
		row.against_account = ", ".join(d.other_accounts)
		if not row.party:
			row.party_type, row.party = d.party_type, d.party
		if not row.party:
			# No party on the entry (e.g. a partner's remuneration cut from their capital account):
			# name the other ledger so the row isn't anonymous; it stays flagged without PAN.
			row.deductee_label = d.counter_account
		# Base: the expense booked in the same entry; else the bills its lines reference; else unknown
		# (TDS moved in a separate entry from the bill — never guessed).
		base = d.expense or d.ref_net
		row.base_amount = sign * abs(base) if base else None
		row.bill_no = d.ref_bills or d.cheque_no
		row.bill_date = d.cheque_date
		row.remarks = d.user_remark or row.remarks
	if row.get("base_amount") and not row.get("rate"):
		row.rate = flt(abs(row.tds_amount) * 100 / abs(row.base_amount), 3)


def _vouchers_touching_bank(voucher_nos):
	if not voucher_nos:
		return set()
	return set(frappe.db.sql_list("""
		SELECT DISTINCT g.voucher_no FROM `tabGL Entry` g JOIN `tabAccount` a ON a.name = g.account
		WHERE g.voucher_no IN %(v)s AND g.is_cancelled = 0 AND a.account_type IN ('Bank', 'Cash')
	""", {"v": tuple(voucher_nos)}))


def _purchase_invoice_details(names):
	if not names:
		return {}
	out = {d.name: d for d in frappe.get_all("Purchase Invoice", filters={"name": ["in", list(names)]}, fields=[
		"name", "supplier", "bill_no", "bill_date", "base_net_total", "base_grand_total", "is_return",
		"apply_tds", "tax_withholding_net_total", "remarks"])}
	for d in out.values():
		d.tds_rows, d.expense_list = {}, []
	for t in frappe.get_all("Purchase Taxes and Charges", filters={"parenttype": "Purchase Invoice", "parent": ["in", list(names)]},
	                        fields=["parent", "account_head", "rate", "charge_type"], order_by="idx"):
		out[t.parent].tds_rows.setdefault(t.account_head, t)
	# the account(s) the bill was booked to — what the TDS was cut against
	for i in frappe.get_all("Purchase Invoice Item", filters={"parent": ["in", list(names)]},
	                        fields=["parent", "expense_account"], order_by="idx"):
		if i.expense_account and i.expense_account not in out[i.parent].expense_list:
			out[i.parent].expense_list.append(i.expense_account)
	for d in out.values():
		d.expense_accounts = ", ".join(d.expense_list)
	return out


def _payment_entry_details(names):
	if not names:
		return {}
	out = {d.name: d for d in frappe.get_all("Payment Entry", filters={"name": ["in", list(names)]}, fields=[
		"name", "party_type", "party", "paid_amount", "remarks", "payment_type", "paid_from", "paid_to",
		"reference_no", "reference_date"])}
	for d in out.values():
		# the party's ledger (Creditors when we pay, Debtors when we receive)
		d.party_account = d.paid_to if d.payment_type == "Pay" else d.paid_from
	refs = frappe.get_all("Payment Entry Reference", filters={"parent": ["in", list(names)]},
	                      fields=["parent", "reference_doctype", "reference_name", "allocated_amount"], order_by="idx")
	pis = {r.reference_name for r in refs if r.reference_doctype == "Purchase Invoice"}
	ratio = {d.name: (flt(d.base_net_total) / flt(d.base_grand_total) if flt(d.base_grand_total) else 1.0)
	         for d in frappe.get_all("Purchase Invoice", filters={"name": ["in", list(pis)]},
	                                 fields=["name", "base_net_total", "base_grand_total"])} if pis else {}
	for d in out.values():
		d.base_amount, d.bills = 0.0, []
	for r in refs:
		d = out[r.parent]
		# TDS is on the value without GST: the share of the bill's net total this payment settles.
		d.base_amount += flt(r.allocated_amount) * ratio.get(r.reference_name, 1.0)
		d.bills.append(r.reference_name)
	for d in out.values():
		d.bills = ", ".join(d.bills)
	return out


def _journal_entry_details(names):
	if not names:
		return {}
	out = {d.name: d for d in frappe.get_all("Journal Entry", filters={"name": ["in", list(names)]}, fields=[
		"name", "user_remark", "cheque_no", "cheque_date"])}
	for d in out.values():
		d.expense, d.party_type, d.party, d.counter_account, d.refs = 0.0, None, None, None, []
		d.other_accounts, d.bank_accounts = [], []
	for a in frappe.db.sql("""
		SELECT jea.parent, jea.account, jea.party_type, jea.party, jea.debit, jea.credit, jea.reference_type,
		       jea.reference_name, acc.root_type, acc.account_type, acc.account_name
		FROM `tabJournal Entry Account` jea JOIN `tabAccount` acc ON acc.name = jea.account
		WHERE jea.parent IN %(n)s ORDER BY jea.idx
	""", {"n": tuple(names)}, as_dict=True):
		d = out[a.parent]
		if a.root_type == "Expense":
			d.expense += flt(a.debit) - flt(a.credit)
		if a.party and not d.party:
			d.party_type, d.party = a.party_type, a.party
		if a.reference_type == "Purchase Invoice" and a.reference_name and a.reference_name not in d.refs:
			d.refs.append(a.reference_name)
		is_tds = "TDS" in (a.account_name or "").upper()
		if a.account_type in ("Bank", "Cash"):
			if a.account not in d.bank_accounts:
				d.bank_accounts.append(a.account)
		elif not is_tds and a.account not in d.other_accounts:
			d.other_accounts.append(a.account)
		if not d.counter_account and not is_tds and a.account_type not in ("Bank", "Cash"):
			d.counter_account = a.account_name
	ref_names = {r for d in out.values() for r in d.refs}
	net = dict(frappe.get_all("Purchase Invoice", filters={"name": ["in", list(ref_names)]},
	                          fields=["name", "base_net_total"], as_list=True)) if ref_names else {}
	for d in out.values():
		d.ref_net = sum(flt(net.get(r)) for r in d.refs)
		d.ref_bills = ", ".join(d.refs)
	return out


def _fill_parties(rows):
	"""Party name, PAN (else from the GSTIN) and deductee status, batched per party type."""
	wanted = defaultdict(set)
	for r in rows:
		if r.party_type and r.party:
			wanted[r.party_type].add(r.party)
	info = {}
	for ptype, names in wanted.items():
		if ptype == "Supplier":
			recs = frappe.get_all("Supplier", filters={"name": ["in", list(names)]}, fields=["name", "supplier_name as title", "pan", "gstin"])
		elif ptype == "Customer":
			recs = frappe.get_all("Customer", filters={"name": ["in", list(names)]}, fields=["name", "customer_name as title", "pan", "gstin"])
		elif ptype == "Employee":
			pan_col = "pan_number" if frappe.db.has_column("Employee", "pan_number") else None
			recs = frappe.get_all("Employee", filters={"name": ["in", list(names)]},
			                      fields=["name", "employee_name as title"] + ([f"{pan_col} as pan"] if pan_col else []))
		else:
			recs = []
		for p in recs:
			pan = (p.get("pan") or "").strip().upper()
			if not pan and len(p.get("gstin") or "") == 15:
				pan = p.gstin[2:12].upper()
			info[(ptype, p.name)] = (p.title, pan)
	for r in rows:
		title, pan = info.get((r.party_type, r.party), (None, ""))
		r.party_name = title or r.party or r.get("deductee_label")
		r.pan = pan
		r.deductee_type = PAN_STATUS.get(pan[3:4], "") if len(pan) == 10 else ""


# ---------------------------------------------------------------------------------------------------
# Opening and summaries
# ---------------------------------------------------------------------------------------------------

def get_opening(filters, ledgers):
	"""Balance owed per ledger before From Date, plus opening entries (the trial-balance load) up to To Date."""
	res = frappe.db.sql("""
		SELECT account, SUM(credit) - SUM(debit) AS bal FROM `tabGL Entry`
		WHERE company = %(company)s AND is_cancelled = 0 AND account IN %(accounts)s
		  AND (posting_date < %(from)s OR (is_opening = 'Yes' AND posting_date <= %(to)s))
		GROUP BY account
	""", {"company": filters.company, "accounts": tuple(ledgers), "from": filters.from_date, "to": filters.to_date})
	return {acc: flt(bal) for acc, bal in res}


def _totals(rows):
	t = frappe._dict(deducted=0.0, reversed=0.0, deposited=0.0)
	for r in rows:
		if r.entry == "Deducted":
			t.deducted += r.tds_amount
		elif r.entry == "Reversed":
			t.reversed += -r.tds_amount
		else:
			t.deposited += r.deposited
	return t


def by_ledger(rows, opening, ledgers, filters):
	per = defaultdict(list)
	for r in rows:
		per[r.tds_account].append(r)
	party_only = _partial(filters)
	out = []
	for acc, section in ledgers.items():
		t = _totals(per.get(acc, []))
		op = None if party_only else opening.get(acc, 0.0)
		if not (op or t.deducted or t.reversed or t.deposited):
			continue
		closing = None if party_only else op + t.deducted - t.reversed - t.deposited
		out.append(frappe._dict(tds_account=acc, section=section, opening=op, tds_amount=t.deducted,
		                        reversed=t.reversed, deposited=t.deposited, closing=closing,
		                        entries=len(per.get(acc, []))))
	return out


def _due_by(month_start):
	"""TDS deducted in a month is deposited by the 7th of the next month; March's by 30 April."""
	if month_start.month == 3:
		return getdate(f"{month_start.year}-04-30")
	return add_days(add_months(month_start, 1), 6)


def by_month(rows, opening, ledgers, filters):
	party_only = _partial(filters)
	per = defaultdict(list)
	for r in rows:
		per[(r.tds_account, get_first_day(r.posting_date))].append(r)
	out, today = [], getdate()
	for acc, section in ledgers.items():
		balance = None if party_only else opening.get(acc, 0.0)
		month = get_first_day(filters.from_date)
		while month <= filters.to_date:
			t = _totals(per.get((acc, month), []))
			if t.deducted or t.reversed or t.deposited:
				net = t.deducted - t.reversed
				if balance is not None:
					balance += net - t.deposited
				due = _due_by(month)
				out.append(frappe._dict(
					month=month.strftime("%b %Y"), month_end=get_last_day(month), tds_account=acc, section=section,
					tds_amount=net, deposited=t.deposited, closing=balance, due_by=due,
					status=("" if balance is None else "Deposited" if balance <= 0.5 else
					        "Overdue" if due < today else "Due"),
				))
			month = add_months(month, 1)
	return out


def by_supplier(rows):
	agg = OrderedDict()
	for r in rows:
		if r.entry == "Deposited":
			continue
		key = (r.party_type, r.party, r.tds_account)
		a = agg.setdefault(key, frappe._dict(party_type=r.party_type, party=r.party, party_name=r.party_name,
		                                     pan=r.pan, deductee_type=r.deductee_type, tds_account=r.tds_account,
		                                     section=r.section, base_amount=0.0, tds_amount=0.0, entries=0))
		a.base_amount += flt(r.base_amount)
		a.tds_amount += r.tds_amount
		a.entries += 1
	out = sorted(agg.values(), key=lambda a: (a.tds_account, -(a.tds_amount or 0)))
	for a in out:
		a.rate = flt(a.tds_amount * 100 / a.base_amount, 3) if a.base_amount else None
	return out


def _report_summary(rows, opening, filters):
	t = _totals(rows)
	no_pan = sum(1 for r in rows if r.entry != "Deposited" and not r.pan)
	cards = [
		{"value": t.deducted - t.reversed, "label": _("TDS Deducted"), "datatype": "Currency", "indicator": "Blue"},
		{"value": t.deposited, "label": _("Deposited"), "datatype": "Currency", "indicator": "Green"},
	]
	if not _partial(filters):
		op = sum(opening.values())
		closing = op + t.deducted - t.reversed - t.deposited
		cards.insert(0, {"value": op, "label": _("Opening Payable"), "datatype": "Currency", "indicator": "Grey"})
		cards.append({"value": closing, "label": _("Payable at To Date"), "datatype": "Currency",
		              "indicator": "Red" if closing > 0.5 else "Green"})
	cards.append({"value": no_pan, "label": _("Deductions without PAN"), "datatype": "Int",
	              "indicator": "Red" if no_pan else "Green"})
	return cards


# ---------------------------------------------------------------------------------------------------
# Columns
# ---------------------------------------------------------------------------------------------------

def _columns(view):
	ledger = {"fieldname": "tds_account", "label": _("TDS Ledger"), "fieldtype": "Link", "options": "Account", "width": 220}
	section = {"fieldname": "section", "label": _("Section"), "fieldtype": "Data", "width": 75}
	cur = lambda f, l, w=120: {"fieldname": f, "label": l, "fieldtype": "Currency", "width": w}
	party = [
		{"fieldname": "party_type", "label": _("Party Type"), "fieldtype": "Data", "width": 80, "hidden": 1},
		{"fieldname": "party", "label": _("Party"), "fieldtype": "Dynamic Link", "options": "party_type", "width": 120},
		{"fieldname": "party_name", "label": _("Deductee"), "fieldtype": "Data", "width": 200},
		{"fieldname": "pan", "label": _("PAN"), "fieldtype": "Data", "width": 110},
		{"fieldname": "deductee_type", "label": _("Deductee Type"), "fieldtype": "Data", "width": 110},
	]
	if view == "By Ledger":
		return [ledger, section, cur("opening", _("Opening")), cur("tds_amount", _("Deducted")),
		        cur("reversed", _("Reversed")), cur("deposited", _("Deposited")), cur("closing", _("Payable")),
		        {"fieldname": "entries", "label": _("Entries"), "fieldtype": "Int", "width": 75}]
	if view == "By Month":
		return [{"fieldname": "month", "label": _("Month"), "fieldtype": "Data", "width": 90}, ledger, section,
		        cur("tds_amount", _("Deducted")), cur("deposited", _("Deposited")), dict(cur("closing", _("Payable at Month End"), 150), disable_total=1),
		        {"fieldname": "due_by", "label": _("Deposit Due By"), "fieldtype": "Date", "width": 110},
		        {"fieldname": "status", "label": _("Status"), "fieldtype": "Data", "width": 90}]
	if view == "By Supplier":
		return party + [ledger, section, cur("base_amount", _("Amount Paid / Credited"), 160),
		                {"fieldname": "rate", "label": _("Rate %"), "fieldtype": "Float", "width": 75, "disable_total": 1},
		                cur("tds_amount", _("TDS")), {"fieldname": "entries", "label": _("Entries"), "fieldtype": "Int", "width": 75}]
	return [
		{"fieldname": "posting_date", "label": _("Date"), "fieldtype": "Date", "width": 110},
		{"fieldname": "doc_type", "label": _("Type"), "fieldtype": "Data", "width": 90},
		{"fieldname": "voucher_type", "label": _("Voucher Type"), "fieldtype": "Data", "width": 120, "hidden": 1},
		{"fieldname": "voucher_no", "label": _("Voucher No"), "fieldtype": "Dynamic Link", "options": "voucher_type", "width": 150},
		{"fieldname": "entry", "label": _("Entry"), "fieldtype": "Data", "width": 90},
	] + party + [
		ledger, section,
		{"fieldname": "against_account", "label": _("Against Account"), "fieldtype": "Data", "width": 230},
		cur("base_amount", _("Amount Paid / Credited"), 160),
		{"fieldname": "rate", "label": _("Rate %"), "fieldtype": "Float", "width": 75, "disable_total": 1},
		cur("tds_amount", _("TDS")),
		cur("deposited", _("Deposited")),
		{"fieldname": "bill_no", "label": _("Bill No"), "fieldtype": "Data", "width": 130},
		{"fieldname": "bill_date", "label": _("Bill Date"), "fieldtype": "Date", "width": 95},
		dict(cur("invoice_total", _("Bill Total")), disable_total=1),
		{"fieldname": "remarks", "label": _("Remarks"), "fieldtype": "Data", "width": 220},
	]


def _as_list(v):
	if isinstance(v, str):
		import json
		try:
			v = json.loads(v)
		except ValueError:
			v = [x.strip() for x in v.split(",")]
	return [x for x in (v or []) if x]
