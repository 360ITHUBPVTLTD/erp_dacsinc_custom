"""Outstanding balance on the Customer / Supplier list views (public/js/party_balance_list.js).

The figure is the party's ledger balance — the ERPNext standard "Party Balance" (as on a Payment
Entry): GL Entries of the party, not cancelled, for the company. It nets unpaid invoices, credit /
debit notes, advances and adjustments. Customer: debit − credit (positive = they owe us);
Supplier: credit − debit (positive = we owe them). Plus the count of unpaid submitted invoices /
bills and how many are past their due date. Only for FINANCE_ROLES (Admin, System Manager, Accounts
Executive, Accounts Manager) who may also read that party and its invoices (Sales Invoice for
customers, Purchase Invoice for suppliers) — others get nothing.
"""

import json

import frappe
from frappe.utils import cint, flt, nowdate

INVOICE = {"Customer": ("Sales Invoice", "customer"), "Supplier": ("Purchase Invoice", "supplier")}

# Who sees a party's money on the Customer / Supplier list and form (and may adjust its advances).
FINANCE_ROLES = ("Admin", "System Manager", "Accounts Executive", "Accounts Manager")


def can_see_balances(user=None):
	return bool(set(frappe.get_roles(user)) & set(FINANCE_ROLES))


@frappe.whitelist()
def get_party_balances(party_type, names, company=None):
	if party_type not in INVOICE:
		return {}
	inv_dt, inv_field = INVOICE[party_type]
	if not can_see_balances() or not (frappe.has_permission(party_type, "read") and frappe.has_permission(inv_dt, "read")):
		return {}
	names = json.loads(names) if isinstance(names, str) else (names or [])
	names = [n for n in names if n][:500]
	if not names:
		return {}
	company = company or frappe.defaults.get_user_default("Company") or frappe.db.get_single_value("Global Defaults", "default_company")
	sign = "debit - credit" if party_type == "Customer" else "credit - debit"
	out = {n: {"balance": 0.0, "open": 0, "overdue": 0} for n in names}
	for r in frappe.db.sql(f"""SELECT party, SUM({sign}) AS bal FROM `tabGL Entry`
			WHERE party_type = %(pt)s AND party IN %(names)s AND company = %(company)s AND is_cancelled = 0
			GROUP BY party""", {"pt": party_type, "names": tuple(names), "company": company}, as_dict=1):
		out[r.party]["balance"] = flt(r.bal, 2)
	for r in frappe.db.sql(f"""SELECT {inv_field} AS party, COUNT(*) AS n, SUM(due_date < %(today)s) AS late
			FROM `tab{inv_dt}` WHERE docstatus = 1 AND IFNULL(is_return, 0) = 0 AND outstanding_amount > 0.005
			AND company = %(company)s AND {inv_field} IN %(names)s GROUP BY {inv_field}""",
			{"names": tuple(names), "company": company, "today": nowdate()}, as_dict=1):
		out[r.party]["open"] = cint(r.n)
		out[r.party]["overdue"] = cint(r.late)
	return out


@frappe.whitelist()
def get_party_summary(party_type, party, company=None):
	"""Account Summary on the Customer / Supplier form (public/js/party_summary.js): balance; what is still due
	(invoices, opening invoices, opening balances and other Journal Entries) with ageing and overdue; credits held
	(advances by Payment / Journal Entry, credit / debit notes) — both from the Payment Ledger, adding up to the
	balance; recent payments, this financial year's billing and payments, credit limit. Same access rule as the
	list pill; payments only for users who may read Payment Entries."""
	from erpnext.accounts.utils import get_fiscal_year
	from frappe.utils import date_diff, getdate

	if party_type not in INVOICE:
		return {}
	inv_dt, inv_field = INVOICE[party_type]
	if not can_see_balances() or not (frappe.has_permission(party_type, "read", party) and frappe.has_permission(inv_dt, "read")):
		return {}
	company = company or frappe.defaults.get_user_default("Company") or frappe.db.get_single_value("Global Defaults", "default_company")
	customer = party_type == "Customer"
	today = getdate(nowdate())
	sign = "debit - credit" if customer else "credit - debit"
	balance = flt(frappe.db.sql(f"""SELECT SUM({sign}) FROM `tabGL Entry` WHERE party_type = %s AND party = %s
		AND company = %s AND is_cancelled = 0""", (party_type, party, company))[0][0], 2)

	# what is open on the account — invoices, opening balances / Journal Entries, credit notes, advances — from
	# ERPNext's Payment Ledger (party_open_items); dues and credits add up to the ledger balance above
	from erp_dacsinc_custom.party_open_items import open_items

	items = open_items(party_type, [party], company).get(party, [])
	unpaid, credits = [], []
	ageing = {"not_due": 0.0, "d30": 0.0, "d60": 0.0, "d90": 0.0, "d90p": 0.0}
	overdue_amt, overdue_n = 0.0, 0
	for it in items:
		if it.outstanding < 0:
			credits.append(frappe._dict(it, amount=flt(-it.outstanding, 2)))
			continue
		late = date_diff(today, it.due_date) if it.due_date else 0
		r = frappe._dict(it, invoice_total=it.total, outstanding_amount=it.outstanding, days_overdue=max(late, 0))
		unpaid.append(r)
		if late <= 0:
			ageing["not_due"] += it.outstanding
		else:
			overdue_amt += it.outstanding
			overdue_n += 1
			ageing["d30" if late <= 30 else "d60" if late <= 60 else "d90" if late <= 90 else "d90p"] += it.outstanding
	dues_total = flt(sum(r.outstanding for r in unpaid), 2)
	credit_total = flt(sum(c.amount for c in credits), 2)
	drafts = frappe.db.count(inv_dt, {inv_field: party, "company": company, "docstatus": 0})

	try:
		fy = get_fiscal_year(today, company=company, as_dict=True)
		fy_from, fy_to, fy_name = fy.year_start_date, fy.year_end_date, fy.name
	except Exception:
		fy_from, fy_to, fy_name = getdate(f"{today.year}-01-01"), today, str(today.year)
	billed = flt(frappe.db.sql(f"""SELECT SUM(IF(base_rounded_total != 0, base_rounded_total, base_grand_total)) FROM `tab{inv_dt}` WHERE {inv_field} = %s AND company = %s
		AND docstatus = 1 AND posting_date BETWEEN %s AND %s""", (party, company, fy_from, fy_to))[0][0], 2)
	last_invoice = frappe.db.get_value(inv_dt, {inv_field: party, "company": company, "docstatus": 1, "is_return": 0},
		"posting_date", order_by="posting_date desc")

	can_pe = frappe.has_permission("Payment Entry", "read")
	payments, paid_fy = [], 0.0
	if can_pe:
		pe_filters = {"party_type": party_type, "party": party, "company": company, "docstatus": 1}
		payments = frappe.get_all("Payment Entry", filters=pe_filters,
			fields=["name", "posting_date", "payment_type", "paid_amount", "mode_of_payment", "reference_no", "custom_bulk_payment"],
			order_by="posting_date desc, creation desc", limit_page_length=8)
		paid_fy = flt(frappe.db.sql("""SELECT SUM(paid_amount) FROM `tabPayment Entry` WHERE party_type = %s AND party = %s
			AND company = %s AND docstatus = 1 AND payment_type = %s AND posting_date BETWEEN %s AND %s""",
			(party_type, party, company, "Receive" if customer else "Pay", fy_from, fy_to))[0][0], 2)

	orders = _order_status(party_type, party, company)
	returns = _returns(party_type, party, company, inv_dt, inv_field, credits, dues_total)
	credit_limit = 0.0
	if customer:
		credit_limit = flt(frappe.db.get_value("Customer Credit Limit", {"parent": party, "parenttype": "Customer",
			"company": company}, "credit_limit"))
	terms = frappe.db.get_value(party_type, party, "payment_terms")
	from erp_dacsinc_custom.party_open_items import bill_totals

	return {
		"bills": bill_totals(party_type, [party], company).get(party) or {"total": 0, "paid": 0, "n": 0, "n_paid": 0},
		"company": company, "currency": frappe.get_cached_value("Company", company, "default_currency"),
		"balance": balance, "unpaid": unpaid, "outstanding": dues_total,
		"overdue": flt(overdue_amt, 2), "overdue_count": overdue_n, "ageing": ageing,
		"credits": credits, "credit_total": credit_total, "returns": returns,
		# credit held beyond what they owe: money to pay back (or keep as advance)
		"to_pay_back": flt(max(credit_total - dues_total, 0), 2),
		# anything the open items don't explain (should be 0): shown as a warning, never hidden
		"difference": flt(balance - (dues_total - credit_total), 2),
		"drafts": drafts, "payments": payments, "can_pe": can_pe,
		"fy": fy_name, "billed_fy": billed, "paid_fy": paid_fy, "last_invoice": last_invoice,
		"credit_limit": credit_limit, "payment_terms": terms, "orders": orders,
		"can_pay": bool(frappe.has_permission("Payment Entry", "create") and frappe.has_permission("Payment Entry", "submit")),
		"group": _group(party_type, party),
	}


def _group(party_type, party):
	"""The party's Customer / Supplier Group when it is a real group (other members, not a catch-all like
	"Individual"): the summary links it to Group Outstanding (party_group.py)."""
	from erp_dacsinc_custom.party_group import GROUP, MAX_PROMPT_MEMBERS
	field = GROUP[party_type][1]
	group = frappe.db.get_value(party_type, party, field)
	if not group:
		return None
	n = frappe.db.count(party_type, {field: group, "disabled": 0})
	return {"name": group, "members": n} if 2 <= n <= MAX_PROMPT_MEMBERS else None


def _returns(party_type, party, company, inv_dt, inv_field, credits, dues_total, limit=20):
	"""The party's latest credit notes (customer) / debit notes (supplier), each with what is still open on it, what
	settled it (Payment Ledger: the invoice it was set against, a refund paid / received, a Journal Entry), the goods
	status (return_goods.note_goods) and one plain status:
	  settled — nothing open; adjust — open, and the party has dues it can be set off against; refund — open and
	  nothing to set it against: to be paid back (customer) / received back (supplier)."""
	from erp_dacsinc_custom.return_goods import note_goods

	notes = frappe.get_all(inv_dt, filters={inv_field: party, "company": company, "docstatus": 1, "is_return": 1},
		fields=["name", "posting_date", "return_against", "grand_total", "rounded_total", "update_stock"],
		order_by="posting_date desc, name desc", limit_page_length=limit)
	if not notes:
		return []
	names = [n.name for n in notes]
	open_by = {c.name: c.amount for c in credits if c.doctype == inv_dt}
	settled = {n: [] for n in names}
	for r in frappe.db.sql("""
		SELECT voucher_type, voucher_no, against_voucher_type, against_voucher_no, posting_date, amount
		FROM `tabPayment Ledger Entry`
		WHERE delinked = 0 AND company = %(c)s AND party_type = %(pt)s AND party = %(p)s
		AND ((voucher_type = %(dt)s AND voucher_no IN %(n)s AND NOT (against_voucher_type = %(dt)s AND against_voucher_no = voucher_no))
			OR (against_voucher_type = %(dt)s AND against_voucher_no IN %(n)s AND NOT (voucher_type = %(dt)s AND voucher_no = against_voucher_no)))
		ORDER BY posting_date""", {"c": company, "pt": party_type, "p": party, "dt": inv_dt, "n": tuple(names)}, as_dict=True):
		if r.voucher_type == inv_dt and r.voucher_no in settled:
			# the note set against an invoice (the one it returns, or another through Adjust)
			settled[r.voucher_no].append({"how": "against", "doctype": r.against_voucher_type, "name": r.against_voucher_no,
										  "date": r.posting_date, "amount": flt(abs(r.amount), 2)})
		elif r.against_voucher_no in settled:
			# a refund Payment Entry / a Journal Entry against the note
			settled[r.against_voucher_no].append({"how": "refund" if r.voucher_type == "Payment Entry" else "journal",
												  "doctype": r.voucher_type, "name": r.voucher_no, "date": r.posting_date,
												  "amount": flt(abs(r.amount), 2)})
	goods = note_goods(inv_dt, names)
	out = []
	for nt in notes:
		total = flt(abs(flt(nt.rounded_total) or flt(nt.grand_total)), 2)
		left = flt(open_by.get(nt.name, 0), 2)
		status = "settled" if left <= 0.005 else ("adjust" if dues_total > 0.005 else "refund")
		g = goods.get(nt.name) or {}
		out.append({"name": nt.name, "date": nt.posting_date, "return_against": nt.return_against, "total": total,
					"open": left, "status": status, "settled_by": settled.get(nt.name, []),
					"goods_status": g.get("status"), "goods_text": g.get("text")})
	return out


def _order_status(party_type, party, company):
	"""Where the party's orders stand (Sales Orders for a customer, Purchase Orders for a supplier):
	drafts (Sales Orders by their approval state), open orders, value still to deliver / receive and
	value delivered / received but not billed — values with tax, in company currency."""
	customer = party_type == "Customer"
	dt = "Sales Order" if customer else "Purchase Order"
	field = "customer" if customer else "supplier"
	done = "delivered_qty" if customer else "received_qty"
	args = {"party": party, "company": company}
	drafts = frappe.db.sql(f"""SELECT {"IFNULL(NULLIF(workflow_state, ''), 'Draft')" if customer else "'Draft'"} AS state,
			COUNT(*) AS n, SUM(base_grand_total) AS amt
		FROM `tab{dt}` WHERE {field} = %(party)s AND company = %(company)s AND docstatus = 0 GROUP BY state""", args, as_dict=1)
	open_ = frappe.db.sql(f"""SELECT status, COUNT(*) AS n, SUM(base_grand_total) AS amt FROM `tab{dt}`
		WHERE {field} = %(party)s AND company = %(company)s AND docstatus = 1
		AND status NOT IN ('Completed', 'Closed', 'Cancelled') GROUP BY status""", args, as_dict=1)
	# per item, scaled from the item's own value to the order's value with tax (grand / total)
	pend = frappe.db.sql(f"""SELECT
			SUM(GREATEST(i.qty - i.{done}, 0) * i.base_rate * o.base_grand_total / NULLIF(o.base_total, 0)) AS to_do,
			COUNT(DISTINCT IF(i.qty - i.{done} > 0.0001, o.name, NULL)) AS n_do,
			SUM(GREATEST(i.{done} * i.rate - i.billed_amt, 0) * o.conversion_rate * o.base_grand_total / NULLIF(o.base_total, 0)) AS to_bill,
			COUNT(DISTINCT IF(i.{done} * i.rate - i.billed_amt > 0.01, o.name, NULL)) AS n_bill
		FROM `tab{dt} Item` i JOIN `tab{dt}` o ON o.name = i.parent
		WHERE o.{field} = %(party)s AND o.company = %(company)s AND o.docstatus = 1
		AND o.status NOT IN ('Completed', 'Closed', 'Cancelled')""", args, as_dict=1)[0]
	completed = frappe.db.count(dt, {field: party, "company": company, "docstatus": 1, "status": ["in", ["Completed", "Closed"]]})
	return {
		"doctype": dt,
		"drafts": [{"state": d.state, "n": cint(d.n), "amount": flt(d.amt, 2)} for d in drafts],
		"draft_n": sum(cint(d.n) for d in drafts), "draft_amount": flt(sum(flt(d.amt) for d in drafts), 2),
		"open": [{"status": o.status, "n": cint(o.n), "amount": flt(o.amt, 2)} for o in open_],
		"open_n": sum(cint(o.n) for o in open_), "open_amount": flt(sum(flt(o.amt) for o in open_), 2),
		"to_do": flt(pend.to_do, 2), "to_do_n": cint(pend.n_do),
		"to_bill": flt(pend.to_bill, 2), "to_bill_n": cint(pend.n_bill),
		"completed_n": completed,
	}


# ── Adjust advances / credit notes against unpaid invoices (the Account Summary's "Adjust") ─────────
# ERPNext's own Payment Reconciliation does the work (the same as Accounting › Payment Reconciliation):
# its unreconciled entries are the credits (advances on Payment Entries, Journal Entries, credit /
# debit notes) and the invoices; the allocation rows are built the way its allocate_entries builds
# them, for the invoices and amounts the user chose; reconcile() posts them (Payment Ledger,
# references on the Payment Entry, outstanding on the invoice).

def _reconciliation(party_type, party, company):
	from erpnext.accounts.party import get_party_account

	if party_type not in INVOICE:
		frappe.throw(frappe._("Unknown party type."))
	if not can_see_balances() or not (frappe.has_permission(party_type, "read", party) and frappe.has_permission("Payment Reconciliation", "write")):
		frappe.throw(frappe._("You are not allowed to adjust advances (Payment Reconciliation)."), frappe.PermissionError)
	company = company or frappe.defaults.get_user_default("Company")
	pr = frappe.new_doc("Payment Reconciliation")
	pr.company, pr.party_type, pr.party = company, party_type, party
	pr.receivable_payable_account = get_party_account(party_type, party, company)
	if cint(frappe.get_cached_value("Company", company, "book_advance_payments_in_separate_party_account")):
		pr.default_advance_account = frappe.get_cached_value(
			"Company", company, "default_advance_received_account" if party_type == "Customer" else "default_advance_paid_account")
	pr.get_unreconciled_entries()
	return pr


def _credit_key(p):
	return f"{p.reference_type}|{p.reference_name}|{p.reference_row or ''}"


@frappe.whitelist()
def get_adjustable(party_type, party, company=None):
	"""The party's unused credits (oldest first) and unpaid invoices, as Payment Reconciliation sees them."""
	pr = _reconciliation(party_type, party, company)
	inv_dt, inv_field = INVOICE[party_type]
	due = {r.name: r.due_date for r in frappe.get_all(inv_dt, filters={inv_field: party, "docstatus": 1,
		"outstanding_amount": [">", 0.005]}, fields=["name", "due_date"])}
	return {
		"credits": [{"key": _credit_key(p), "type": p.reference_type, "name": p.reference_name, "date": p.posting_date,
					 "amount": flt(p.amount), "remarks": (p.remarks or "")[:120]} for p in pr.payments],
		"invoices": [{"type": i.invoice_type, "name": i.invoice_number, "date": i.invoice_date, "due_date": due.get(i.invoice_number),
					  "amount": flt(i.amount), "outstanding": flt(i.outstanding_amount)} for i in pr.invoices],
	}


@frappe.whitelist()
def adjust_advances(party_type, party, credits, invoices, company=None):
	"""Set the chosen credits (keys, used oldest first) against the chosen invoices ([{name, amount}], in
	the order given) — Payment Reconciliation's allocation + reconcile."""
	credits = json.loads(credits) if isinstance(credits, str) else credits
	invoices = json.loads(invoices) if isinstance(invoices, str) else invoices
	pr = _reconciliation(party_type, party, company)
	pays = [p for p in pr.payments if _credit_key(p) in set(credits or [])]
	inv_by = {i.invoice_number: i for i in pr.invoices}
	want = []
	for x in invoices or []:
		inv, amt = inv_by.get(x.get("name")), flt(x.get("amount"), 2)
		if amt <= 0:
			continue
		if not inv:
			frappe.throw(frappe._("{0} has nothing left to adjust.").format(x.get("name")))
		if amt - flt(inv.outstanding_amount) > 0.005:
			frappe.throw(frappe._("{0}: {1} is more than its outstanding {2}.").format(
				inv.invoice_number, frappe.format_value(amt, {"fieldtype": "Currency"}),
				frappe.format_value(inv.outstanding_amount, {"fieldtype": "Currency"})))
		want.append([inv, amt])
	if not pays or not want:
		frappe.throw(frappe._("Choose the advance / credit and the invoices to adjust."))
	if sum(a for _, a in want) - sum(flt(p.amount) for p in pays) > 0.005:
		frappe.throw(frappe._("The invoices chosen ({0}) are more than the advances / credits chosen ({1}).").format(
			frappe.format_value(sum(a for _, a in want), {"fieldtype": "Currency"}),
			frappe.format_value(sum(flt(p.amount) for p in pays), {"fieldtype": "Currency"})))

	inv_dicts = [i.as_dict() for i, _ in want]
	pay_dicts = [p.as_dict() for p in pays]
	exchange = pr.get_invoice_exchange_map(inv_dicts, pay_dicts)
	gain_loss_account = frappe.get_cached_value("Company", pr.company, "exchange_gain_loss_account")
	rows = []
	for pay in pay_dicts:
		pay["unreconciled_amount"] = flt(pay.amount)
		for item in want:
			inv, amt = item
			if pay.amount <= 0.005:
				break
			if amt <= 0.005:
				continue
			take = flt(min(flt(pay.amount), amt), 2)
			inv_d = inv.as_dict()
			inv_d["exchange_rate"] = exchange.get(inv.invoice_number)
			if pay.get("reference_type") in ("Sales Invoice", "Purchase Invoice"):
				pay["exchange_rate"] = exchange.get(pay.get("reference_name"))
			res = pr.get_allocated_entry(pay, inv_d, take)   # amount = what the credit still has, as ERPNext does
			res.difference_amount = pr.get_difference_amount(pay, inv_d, take)
			res.difference_account = gain_loss_account
			res.exchange_rate = inv_d.get("exchange_rate")
			res.gain_loss_posting_date = pay.get("posting_date")
			rows.append(res)
			pay["amount"] = flt(flt(pay.amount) - take, 2)
			item[1] = flt(amt - take, 2)
	pr.set("allocation", [])
	for r in rows:
		pr.append("allocation", r)
	pr.reconcile()
	return {"adjusted": flt(sum(flt(r.allocated_amount) for r in rows), 2), "rows": len(rows)}


# ── Pay back an advance / opening credit (the Account Summary's "Pay back") ─────────────────────────
# ERPNext's standard refund of an advance: a Payment Entry the other way (Pay to the customer — Dr Debtors,
# Cr Bank / Cash; Receive from the supplier — Dr Bank / Cash, Cr Creditors), then Payment Reconciliation
# matches it with the credit (adjust_advances above), so both close. A Payment Entry can't be linked to
# the Journal Entry directly: ERPNext reads a customer's credit Journal Entry as "already fully paid".
# Credit / Debit Notes keep their own Refund (dashboard_payment.record_refund, against the note).

PAY_BACK_TYPES = ("Payment Entry", "Journal Entry")


def _held(party_type, party, doctype, name, company):
	"""What is still held for the party on this credit (Payment Ledger), and the account it sits in."""
	from erp_dacsinc_custom.party_open_items import open_items

	it = next((i for i in open_items(party_type, [party], company).get(party, [])
			   if i["doctype"] == doctype and i["name"] == name), None)
	if not it or flt(it["outstanding"]) >= -0.005:
		frappe.throw(frappe._("{0} has nothing left to pay back.").format(name))
	account = frappe.db.get_value("Payment Ledger Entry", {"against_voucher_type": doctype, "against_voucher_no": name,
		"party_type": party_type, "party": party, "company": company, "delinked": 0}, "account")
	return flt(-it["outstanding"], 2), account


def _pay_back_guard(party_type, party, doctype):
	from erp_dacsinc_custom.dashboard_payment import can_record_payment

	if party_type not in INVOICE or doctype not in PAY_BACK_TYPES:
		frappe.throw(frappe._("Pay back is for an advance or an opening / journal credit."))
	if not can_see_balances() or not frappe.has_permission(party_type, "read", party) or not can_record_payment() \
			or not frappe.has_permission("Payment Reconciliation", "write"):
		frappe.throw(frappe._("You are not allowed to make and match payments."), frappe.PermissionError)


@frappe.whitelist()
def get_pay_back(party_type, party, doctype, name, company=None):
	"""What the Pay back prompt shows: the credit, what is held on it, the payment modes for the company."""
	from erp_dacsinc_custom.payment_modes import FLAG

	_pay_back_guard(party_type, party, doctype)
	company = company or frappe.defaults.get_user_default("Company")
	held, _account = _held(party_type, party, doctype, name, company)
	mode_filters = {"enabled": 1}
	if frappe.db.has_column("Mode of Payment", FLAG):
		mode_filters[FLAG] = 1
	modes = []
	for m in frappe.get_all("Mode of Payment", filters=mode_filters, fields=["name"], order_by="name"):
		acc = frappe.db.get_value("Mode of Payment Account", {"parent": m.name, "company": company}, "default_account")
		if acc:
			modes.append({"name": m.name, "account": acc, "account_type": frappe.get_cached_value("Account", acc, "account_type")})
	name_field = "customer_name" if party_type == "Customer" else "supplier_name"
	return {"party_type": party_type, "party": party, "party_name": frappe.db.get_value(party_type, party, name_field) or party,
			"doctype": doctype, "name": name, "posting_date": str(frappe.db.get_value(doctype, name, "posting_date")),
			"company": company, "currency": frappe.get_cached_value("Company", company, "default_currency"),
			"held": held, "modes": modes}


@frappe.whitelist()
def pay_back(party_type, party, doctype, name, amount, mode_of_payment, posting_date=None, reference_no=None,
			 reference_date=None, remarks=None, company=None):
	"""Pay the held credit back (all or part): the Payment Entry, then Payment Reconciliation against the credit.
	One transaction — if the matching fails, the payment is not kept either."""
	from erpnext.accounts.doctype.sales_invoice.sales_invoice import get_bank_cash_account
	from frappe.utils import getdate
	from erp_dacsinc_custom.payment_modes import shown

	_pay_back_guard(party_type, party, doctype)
	company = company or frappe.defaults.get_user_default("Company")
	held, party_account = _held(party_type, party, doctype, name, company)
	amount = flt(amount, 2)
	if amount <= 0:
		frappe.throw(frappe._("Enter the amount to pay back."))
	if amount - held > 0.005:
		frappe.throw(frappe._("{0} is more than the {1} held on {2}.").format(
			frappe.format_value(amount, {"fieldtype": "Currency"}), frappe.format_value(held, {"fieldtype": "Currency"}), name))
	if not shown(mode_of_payment):
		frappe.throw(frappe._("Mode of Payment {0} is not ticked \"Show in Payment Entry\".").format(mode_of_payment))
	bank = (get_bank_cash_account(mode_of_payment, company) or {}).get("account")
	if not bank:
		frappe.throw(frappe._("Mode of Payment {0} has no account for {1}.").format(mode_of_payment, company))
	is_bank = frappe.get_cached_value("Account", bank, "account_type") == "Bank"
	if is_bank and not (reference_no and reference_date):
		frappe.throw(frappe._("Reference No and Reference Date are required for {0} (UTR / cheque / transaction number).").format(mode_of_payment))

	customer = party_type == "Customer"
	pe = frappe.new_doc("Payment Entry")
	pe.update({
		"payment_type": "Pay" if customer else "Receive", "company": company, "party_type": party_type, "party": party,
		"posting_date": getdate(posting_date or nowdate()), "mode_of_payment": mode_of_payment,
		"paid_from": bank if customer else party_account, "paid_to": party_account if customer else bank,
		"paid_amount": amount, "received_amount": amount,
		"reference_no": reference_no or None,
		"reference_date": getdate(reference_date) if reference_date else (None if is_bank else getdate(posting_date or nowdate())),
	})
	pe.setup_party_account_field()
	pe.set_missing_values()
	pe.paid_amount = pe.received_amount = amount
	# the user's words, kept (without Custom Remarks ERPNext rewrites Remarks on validate)
	note = (remarks or "").strip()
	pe.remarks = (note + "\n" if note else "") + frappe._("Paid back: {0} {1}").format(doctype, name)
	pe.custom_remarks = 1
	pe.insert()
	pe.submit()

	# match it with the credit — the same Payment Reconciliation as Adjust
	pr = _reconciliation(party_type, party, company)
	keys = [_credit_key(p) for p in pr.payments if p.reference_type == doctype and p.reference_name == name]
	if not keys:
		frappe.throw(frappe._("{0} is not open for reconciliation.").format(name))
	res = adjust_advances(party_type, party, keys, [{"name": pe.name, "amount": amount}], company)
	return {"payment_entry": pe.name, "matched": res.get("adjusted")}
