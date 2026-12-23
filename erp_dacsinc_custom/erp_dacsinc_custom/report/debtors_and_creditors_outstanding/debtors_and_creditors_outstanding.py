"""Debtors and Creditors Outstanding — each supplier's / customer's pending balance on the To date, in a Dr or a Cr
column: the layout of the client's old "Sundry Creditors" list (docs/debtors-creditors-outstanding.md)."""

import frappe
from frappe import _
from frappe.utils import cint, escape_html, flt, fmt_money, formatdate, getdate, today
from frappe.utils.nestedset import get_descendants_of

# Checked here as well as on the Report, because the access sheet adds roles to reports by document type.
ALLOWED_ROLES = {"System Manager", "Admin", "Accounts Manager", "Accounts User", "Accounts Executive",
                 "Finance Executive", "Auditor"}
MASTER = {"Supplier": ("supplier_name", "supplier_group", "Supplier Group"),
          "Customer": ("customer_name", "customer_group", "Customer Group")}
PENDING = {"Dr only": lambda r: r.closing > 0, "Cr only": lambda r: r.closing < 0}


def execute(filters=None):
	if not ALLOWED_ROLES & set(frappe.get_roles()):
		frappe.throw(_("Only Accounts and Admin can open this report."), frappe.PermissionError)
	f = clean_filters(filters)
	rows = balances(f)
	message = note(f, rows)
	if f.balance:
		rows = [r for r in rows if PENDING[f.balance](r)]
	return columns(f), rows, message, None, cards(f, rows)


def clean_filters(filters):
	f = frappe._dict(filters or {})
	dates = frappe.parse_json(f.date_range) or []
	party_type = f.party_type or "Supplier"
	if party_type not in MASTER:
		frappe.throw(_("Choose Supplier or Customer."))
	out = frappe._dict(
		company=f.company or frappe.defaults.get_user_default("Company")
			or frappe.db.get_single_value("Global Defaults", "default_company"),
		party_type=party_type,
		from_date=getdate(dates[0]) if dates and dates[0] else None,
		to_date=getdate(dates[1]) if len(dates) > 1 and dates[1] else getdate(today()),
		# only the shown side's filters count: the other side's keep their value while hidden
		parties=_list(f.get(party_type.lower())), group=f.get(f"{party_type.lower()}_group"),
		balance=f.balance if f.balance in PENDING else None, movement=cint(f.show_movement))
	return out


def _list(v):
	if isinstance(v, str):
		v = frappe.parse_json(v) if v.startswith("[") else [v]
	return [x for x in (v or []) if x]


def balances(f):
	"""One row per party, from the ledger up to the To date. closing = debit − credit: above zero is Dr."""
	name_field, group_field, group_doctype = MASTER[f.party_type]
	condition = "AND gl.party IN %(parties)s" if f.parties else ""
	rows = frappe.db.sql(f"""
		SELECT gl.party,
			SUM(IF({OPENING}, gl.debit - gl.credit, 0)) AS opening,
			SUM(IF({OPENING}, 0, gl.debit)) AS debit,
			SUM(IF({OPENING}, 0, gl.credit)) AS credit
		FROM `tabGL Entry` gl JOIN `tabAccount` a ON a.name = gl.account
		WHERE gl.is_cancelled = 0 AND gl.company = %(company)s AND gl.party_type = %(party_type)s
			AND a.account_type IN ('Receivable', 'Payable') AND gl.posting_date <= %(to_date)s {condition}
		GROUP BY gl.party
	""", {**f, "from_date": f.from_date or "1900-01-01"}, as_dict=True)

	masters = {m.name: m for m in frappe.get_all(f.party_type, fields=["name", name_field, group_field])}
	groups = _groups(f.group, group_doctype)
	out = []
	for r in rows:
		m = masters.get(r.party) or frappe._dict()
		r.party_type, r.party_name, r.party_group = f.party_type, (m.get(name_field) or r.party).strip(), m.get(group_field) or ""
		r.opening, r.debit, r.credit = flt(r.opening, 2), flt(r.debit, 2), flt(r.credit, 2)
		r.closing = flt(r.opening + r.debit - r.credit, 2)
		if groups is not None and r.party_group not in groups:
			continue
		if not r.closing and not (f.movement and (r.opening or r.debit or r.credit)):
			continue
		for k in ("opening", "closing"):
			r[f"{k}_dr"], r[f"{k}_cr"] = max(r[k], 0) or None, max(-r[k], 0) or None
		out.append(r)
	return sorted(out, key=lambda r: (r.party_name.lower(), r.party))


# An opening entry (the balances loaded at go-live) is opening even when its date falls inside the range.
OPENING = "(gl.posting_date < %(from_date)s OR gl.is_opening = 'Yes')"


def _groups(group, doctype):
	"""The group and those under it; None (no filter) for blank or the top group, which also covers parties without one."""
	if not group or not frappe.db.get_value(doctype, group, f"parent_{frappe.scrub(doctype)}"):
		return None
	return {group, *get_descendants_of(doctype, group, ignore_permissions=True)}


def columns(f):
	money = lambda fieldname, label: {"fieldname": fieldname, "label": label, "fieldtype": "Currency", "width": 160}  # noqa: E731
	movement = [money("opening_dr", _("Opening Dr")), money("opening_cr", _("Opening Cr")),
		money("debit", _("Debit in Period")), money("credit", _("Credit in Period"))] if f.movement else []
	return [
		{"fieldname": "party_name", "label": _("Account Name"), "fieldtype": "Data", "width": 340},
		{"fieldname": "party", "label": _("{0} ID").format(_(f.party_type)), "fieldtype": "Link", "options": f.party_type, "width": 135},
		{"fieldname": "party_group", "label": _(MASTER[f.party_type][2]), "fieldtype": "Data", "width": 160},
		*movement,
		money("closing_dr", _("Closing Dr")), money("closing_cr", _("Closing Cr")),
	]


def cards(f, rows):
	dr = flt(sum(flt(r.closing_dr) for r in rows), 2)
	cr = flt(sum(flt(r.closing_cr) for r in rows), 2)
	net = flt(dr - cr, 2)
	card = lambda label, value, color: {"label": label, "value": value, "datatype": "Currency", "indicator": color}  # noqa: E731
	if f.party_type == "Supplier":
		out = [card(_("To Pay (Cr)"), cr, "Red"), card(_("Advance / To Get Back (Dr)"), dr, "Green")]
	else:
		out = [card(_("To Receive (Dr)"), dr, "Green"), card(_("Advance / To Give Back (Cr)"), cr, "Red")]
	return [*out, card(_("Net To Receive (Dr)") if net > 0 else _("Net To Pay (Cr)"), abs(net), "Blue")]


def note(f, rows):
	"""The date the balances are for and, with every party listed, whether they equal the ledger accounts' balance."""
	head = _("Pending balance of each {0} as on {1}").format(_(f.party_type).lower(), formatdate(f.to_date, "dd-MM-yyyy"))
	check, color = "", "#1f4e78"
	if not f.parties and not f.group:
		accounts = frappe.db.sql_list("""
			SELECT DISTINCT gl.account FROM `tabGL Entry` gl JOIN `tabAccount` a ON a.name = gl.account
			WHERE gl.is_cancelled = 0 AND gl.company = %(company)s AND gl.party_type = %(party_type)s
				AND a.account_type IN ('Receivable', 'Payable') AND gl.posting_date <= %(to_date)s""", f)
		if accounts:
			ledger = flt(frappe.db.sql("""SELECT SUM(debit - credit) FROM `tabGL Entry`
				WHERE is_cancelled = 0 AND account IN %s AND posting_date <= %s""", (accounts, f.to_date))[0][0], 2)
			diff = flt(ledger - sum(r.closing for r in rows), 2)
			names = ", ".join(accounts)
			if diff:
				color = "#b91c1c"
				check = _("{0} in the books is {1}: {2} more or less than this list, from entries without a {3}.").format(
					names, dr_cr(ledger), fmt_money(abs(diff), 2, "INR"), _(f.party_type).lower())
			else:
				check = _("Equals {0} in the books: {1}.").format(names, dr_cr(ledger))
	return (f'<div style="margin:4px 0 8px;"><b>{escape_html(head)}</b>'
		+ (f'<div style="color:{color};font-size:12px;">{escape_html(check)}</div>' if check else "") + "</div>")


def dr_cr(v):
	return f"{fmt_money(abs(v), 2, 'INR')} {'Dr' if v > 0 else 'Cr'}"
