"""Customer / Supplier "Overview" tab (last tab on each form, public/js/party_overview.js).

A self-contained financial dashboard — kept apart from the rest of the app so it can be maintained on its own.
It READS party_balance.get_party_summary (balance, dues, overdue, ageing, credits, recent payments) and adds its
own period-aware figures, a billed-vs-paid chart, an open pipeline and a recent-transactions feed. Nothing here
writes, and no other module is modified.

Finance-role gated (get_party_summary returns {} to anyone else, and we bail out then).

The Overview Tab Break + HTML custom fields are created by setup_fields (after_migrate, idempotent) and shipped
as Custom Field fixtures (hooks.py) so every site gets them with the app.
"""

import frappe
from frappe.utils import flt, cint, getdate, add_months, add_days
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

# Overview tab = LAST tab. Anchored after each form's current last field (see setup_fields' comment).
OVERVIEW_FIELDS = {
	"Customer": [
		{"fieldname": "custom_overview_tab", "label": "Overview", "fieldtype": "Tab Break",
		 "insert_after": "portal_users"},
		{"fieldname": "custom_overview_html", "label": "Overview", "fieldtype": "HTML",
		 "insert_after": "custom_overview_tab"},
	],
	"Supplier": [
		{"fieldname": "custom_overview_tab", "label": "Overview", "fieldtype": "Tab Break",
		 "insert_after": "column_break_1mqv"},
		{"fieldname": "custom_overview_html", "label": "Overview", "fieldtype": "HTML",
		 "insert_after": "custom_overview_tab"},
	],
}

PERIODS = [["fy", "Current Fiscal Year"], ["prev_fy", "Previous Fiscal Year"],
           ["last12", "Last 12 Months"], ["all", "All Time"]]


def setup_fields():
	"""Add the Overview tab + HTML field to Customer and Supplier. Idempotent. The insert_after anchors
	(portal_users / column_break_1mqv) are each form's current LAST field, so the Tab Break lands last."""
	create_custom_fields(OVERVIEW_FIELDS, update=True)


@frappe.whitelist()
def get_party_overview(party_type, party, company=None, period="fy"):
	"""Everything the Overview tab shows. Period only scopes the headline figures, chart and 'recent' feed;
	outstanding / overdue / ageing are always as-of-now (an open bill is open whatever period you look at)."""
	from erp_dacsinc_custom.party_balance import get_party_summary, INVOICE

	if party_type not in INVOICE:
		return {}
	base = get_party_summary(party_type, party, company) or {}
	if not base:            # no access / no finance role
		return {}
	company = base.get("company")
	is_customer = party_type == "Customer"
	inv_dt, inv_field = INVOICE[party_type]
	pay_type = "Receive" if is_customer else "Pay"
	fr, to, plabel = _period_range(period, company)

	billed = flt(frappe.db.sql(
		f"""SELECT SUM(IF(base_rounded_total != 0, base_rounded_total, base_grand_total)) FROM `tab{inv_dt}`
		    WHERE {inv_field} = %s AND company = %s AND docstatus = 1 AND is_return = 0
		      AND posting_date BETWEEN %s AND %s""", (party, company, fr, to))[0][0], 2)
	bills_n = frappe.db.count(inv_dt, {inv_field: party, "company": company, "docstatus": 1,
	                                   "is_return": 0, "posting_date": ["between", [str(fr), str(to)]]})
	paid = flt(frappe.db.sql(
		"""SELECT SUM(paid_amount) FROM `tabPayment Entry` WHERE party_type = %s AND party = %s AND company = %s
		   AND docstatus = 1 AND payment_type = %s AND posting_date BETWEEN %s AND %s""",
		(party_type, party, company, pay_type, fr, to))[0][0], 2)

	base.update({
		"period": period, "period_label": plabel, "period_from": str(fr), "period_to": str(to),
		"periods": PERIODS, "billed_period": billed, "bills_n": bills_n, "paid_period": paid,
		"monthly": _monthly_series(inv_dt, inv_field, party_type, party, company, pay_type, fr, to),
		"pipeline": _pipeline(is_customer, party, company),
		"transactions": _transactions(is_customer, party, company, inv_dt, inv_field, fr, to),
	})
	return base


def _period_range(period, company):
	from erpnext.accounts.utils import get_fiscal_year
	today = getdate()
	if period == "all":
		return getdate("2000-01-01"), today, "All Time"
	if period == "last12":
		return add_months(today, -12), today, "Last 12 Months"
	try:
		fy = get_fiscal_year(today, company=company, as_dict=True)
	except Exception:
		return getdate(f"{today.year}-01-01"), today, str(today.year)
	if period == "prev_fy":
		try:
			pfy = get_fiscal_year(add_days(fy.year_start_date, -1), company=company, as_dict=True)
			return pfy.year_start_date, pfy.year_end_date, pfy.name
		except Exception:
			pass
	return fy.year_start_date, fy.year_end_date, fy.name


def _monthly_series(inv_dt, inv_field, party_type, party, company, pay_type, from_date, to_date):
	"""Billed vs paid per month across the SELECTED period, so the chart lines up with the dropdown. Capped to
	~15 months for readability; a very long span (All Time) falls back to the last 12 calendar months."""
	fr = getdate(from_date).replace(day=1)
	to = getdate(to_date)
	n = (to.year - fr.year) * 12 + (to.month - fr.month) + 1
	if n < 1 or n > 15:
		fr = add_months(getdate().replace(day=1), -11)
		n = 12
	last = add_months(fr, n)   # first day AFTER the last bucket (half-open upper bound)
	billed = frappe.db.sql(
		f"""SELECT DATE_FORMAT(posting_date, '%%Y-%%m') m,
		       SUM(IF(base_rounded_total != 0, base_rounded_total, base_grand_total)) amt
		    FROM `tab{inv_dt}` WHERE {inv_field} = %s AND company = %s AND docstatus = 1 AND is_return = 0
		      AND posting_date >= %s AND posting_date < %s GROUP BY m""", (party, company, fr, last), as_dict=True)
	paid = frappe.db.sql(
		"""SELECT DATE_FORMAT(posting_date, '%%Y-%%m') m, SUM(paid_amount) amt FROM `tabPayment Entry`
		   WHERE party_type = %s AND party = %s AND company = %s AND docstatus = 1 AND payment_type = %s
		     AND posting_date >= %s AND posting_date < %s GROUP BY m""",
		(party_type, party, company, pay_type, fr, last), as_dict=True)
	bmap = {r.m: flt(r.amt) for r in billed}
	pmap = {r.m: flt(r.amt) for r in paid}
	labels, b_series, p_series = [], [], []
	for i in range(n):
		d = add_months(fr, i)
		k = d.strftime("%Y-%m")
		labels.append(d.strftime("%b %y"))
		b_series.append(flt(bmap.get(k, 0), 2))
		p_series.append(flt(pmap.get(k, 0), 2))
	return {"labels": labels, "billed": b_series, "paid": p_series}


def _agg(dt, cond, vals, amt="grand_total"):
	r = frappe.db.sql(f"SELECT COUNT(*), SUM({amt}) FROM `tab{dt}` WHERE {cond}", vals)[0]
	return {"count": cint(r[0]), "amount": flt(r[1])}


def _pipeline(is_customer, party, company):
	"""Open commitments — quotations out, orders waiting to be received/delivered, waiting to be billed, overdue."""
	today = getdate()
	if is_customer:
		return [
			dict(label="Open Quotations", empty="None open", **_agg("Quotation",
				"quotation_to='Customer' AND party_name=%s AND company=%s AND docstatus=1 AND status NOT IN ('Lost','Ordered','Expired')", (party, company))),
			dict(label="Pending Delivery", empty="Nothing to deliver", **_agg("Sales Order",
				"customer=%s AND company=%s AND docstatus=1 AND status IN ('To Deliver and Bill','To Deliver')", (party, company))),
			dict(label="Pending Billing", empty="Nothing to bill", **_agg("Sales Order",
				"customer=%s AND company=%s AND docstatus=1 AND status IN ('To Deliver and Bill','To Bill')", (party, company))),
			dict(label="Overdue Deliveries", empty="Nothing overdue", **_agg("Sales Order",
				"customer=%s AND company=%s AND docstatus=1 AND delivery_date<%s AND per_delivered<100 AND status NOT IN ('Completed','Closed','Cancelled')", (party, company, today))),
		]
	return [
		dict(label="Open Supplier Quotations", empty="None open", **_agg("Supplier Quotation",
			"supplier=%s AND company=%s AND docstatus=1 AND status NOT IN ('Expired','Lost','Stopped')", (party, company))),
		dict(label="Pending Receipt", empty="Nothing to receive", **_agg("Purchase Order",
			"supplier=%s AND company=%s AND docstatus=1 AND status IN ('To Receive and Bill','To Receive')", (party, company))),
		dict(label="Pending Billing", empty="Nothing to bill", **_agg("Purchase Order",
			"supplier=%s AND company=%s AND docstatus=1 AND status IN ('To Receive and Bill','To Bill')", (party, company))),
		dict(label="Overdue Deliveries", empty="Nothing overdue", **_agg("Purchase Order",
			"supplier=%s AND company=%s AND docstatus=1 AND schedule_date<%s AND per_received<100 AND status NOT IN ('Completed','Closed','Cancelled')", (party, company, today))),
	]


def _transactions(is_customer, party, company, inv_dt, inv_field, from_date, to_date, limit=15):
	"""Invoices, payments and orders WITHIN the selected period, newest first — so the feed matches the period
	dropdown (All Time → everything). The UI's type dropdown filters it further client-side."""
	party_type = "Customer" if is_customer else "Supplier"
	odt = "Sales Order" if is_customer else "Purchase Order"
	ofield = inv_field
	rng = ["between", [str(from_date), str(to_date)]]
	rows = []
	for r in frappe.get_all(inv_dt, filters={inv_field: party, "company": company, "docstatus": 1, "posting_date": rng},
	                        fields=["name", "posting_date as date", "status", "is_return",
	                                "grand_total as amount", "outstanding_amount as outstanding"],
	                        order_by="posting_date desc, creation desc", limit=limit):
		rows.append({"doctype": inv_dt, "name": r.name, "date": str(r.date),
		             "type": "Credit Note" if (is_customer and r.is_return) else "Debit Note" if r.is_return else inv_dt,
		             "status": r.status, "amount": flt(r.amount), "outstanding": flt(r.outstanding)})
	for r in frappe.get_all("Payment Entry", filters={"party_type": party_type, "party": party, "company": company, "docstatus": 1, "posting_date": rng},
	                        fields=["name", "posting_date as date", "paid_amount as amount", "payment_type", "mode_of_payment"],
	                        order_by="posting_date desc, creation desc", limit=limit):
		rows.append({"doctype": "Payment Entry", "name": r.name, "date": str(r.date), "type": "Payment Entry",
		             "status": r.payment_type, "amount": flt(r.amount), "outstanding": 0.0})
	for r in frappe.get_all(odt, filters={ofield: party, "company": company, "docstatus": 1, "transaction_date": rng},
	                        fields=["name", "transaction_date as date", "status", "grand_total as amount"],
	                        order_by="transaction_date desc, creation desc", limit=limit):
		rows.append({"doctype": odt, "name": r.name, "date": str(r.date), "type": odt,
		             "status": r.status, "amount": flt(r.amount), "outstanding": 0.0})
	rows.sort(key=lambda x: x["date"], reverse=True)
	return rows[:limit]
