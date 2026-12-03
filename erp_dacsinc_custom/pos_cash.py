"""Cash in the POS drawer, from one shift to the next (docs/pos-store-scope.md › Cash in the drawer).

- **Closing:** every Closing Amount starts at its expected amount (pos_closing.make_closing_entry);
  the cashier changes it only where the cash counted / machine / app differs. Cash
  taken out of the drawer at closing is "Cash handed over"; what stays is "Cash left in
  drawer" = counted cash − handed over. A closing with any short / extra amount needs a
  reason before it is submitted.
- **Opening:** one open shift per store (POS Profile) at a time: a store has one drawer.
  Card / UPI open at 0 (only cash sits in a drawer). The cash opening starts
  from the store's last submitted closing ("left in drawer", carried forward); opening
  with a different amount needs a reason. The first shift of a store has nothing to carry.
- **Store Cash Book** (report): one line per shift with all of it, and the mismatches.

Cash = a Mode of Payment of type Cash. Rules run on the documents themselves
(validate / before_submit), so they hold however the entry is made.
"""

import frappe
from frappe import _
from frappe.utils import flt, fmt_money, format_datetime

# Above the payment table, as steps: the cashier types the cash counted here (copied into
# the cash row's Closing Amount), explains the short, and what is taken out. The reason is
# asked (in JS / closing_before_submit) only for genuine missing cash, extra, or a card/UPI mismatch.
CLOSING_FIELDS = [
	{"fieldname": "custom_cash_section", "fieldtype": "Section Break", "label": "Close the cash drawer",
	 "insert_after": "payment_reconciliation_details",
	 "description": "Fill in before submitting. Everything starts at the expected amount.<br>"
					"<b>Left:</b> count the cash — change <b>1. Cash counted</b> only if the total differs. "
					"<b>Short / extra</b> is the total gap (counted − expected).<br>"
					"<b>Middle — if the drawer is short, explain the gap:</b> how much was <b>spent on expenses</b> (with "
					"what it was for); the rest shows as <b>cash missing</b> — say why only if some cash is actually "
					"missing. If the whole short was an expense, no reason is needed.<br>"
					"<b>Right:</b> <b>3.</b> the cash you hand over to the office / bank (0 if none). Whatever is left "
					"stays in the drawer for the next shift. Then check card / UPI in Payment modes below."},
	{"fieldname": "custom_expected_cash", "fieldtype": "Currency", "label": "Cash expected in the drawer", "read_only": 1,
	 "insert_after": "custom_cash_section",
	 "description": "Opening cash + cash sales − change given back."},
	{"fieldname": "custom_cash_counted", "fieldtype": "Currency", "label": "1. Cash counted in the drawer", "bold": 1,
	 "insert_after": "custom_expected_cash",
	 "description": "Count the notes and coins; change only if the total differs."},
	{"fieldname": "custom_cash_short_extra", "fieldtype": "Currency", "label": "Short (−) / extra (+)", "read_only": 1,
	 "insert_after": "custom_cash_counted",
	 "description": "Total gap (counted − expected). If short, break it up in the middle."},
	# ---- column 2: explain the short (expense → what for → cash missing → reason for the missing) ----
	{"fieldname": "custom_cash_cb", "fieldtype": "Column Break", "insert_after": "custom_cash_short_extra",
	 "label": "Short breakdown (expense or cash missing)"},
	{"fieldname": "custom_cash_expense", "fieldtype": "Currency", "label": "Spent on expenses",
	 "insert_after": "custom_cash_cb", "depends_on": "eval:doc.custom_cash_short_extra < 0",
	 "description": "Part of the short that was an expense (≤ the short). Booked to the store's expense account."},
	{"fieldname": "custom_cash_expense_note", "fieldtype": "Data", "label": "What was the expense for",
	 "insert_after": "custom_cash_expense", "depends_on": "eval:doc.custom_cash_expense > 0",
	 "mandatory_depends_on": "eval:doc.custom_cash_expense > 0",
	 "description": "e.g. tea & snacks. Becomes the note on the expense entry."},
	{"fieldname": "custom_cash_shortage", "fieldtype": "Currency", "label": "Cash missing (the rest)",
	 "read_only": 1, "insert_after": "custom_cash_expense_note", "depends_on": "eval:doc.custom_cash_short_extra < 0",
	 "description": "The rest of the short (short − expense). Booked to Cash Short / Over."},
	# Shown / required ONLY by pos_closing_entry.js (need_reason = genuine missing cash, extra cash, or a
	# card/UPI mismatch) — never a short that was wholly an expense. depends_on / mandatory_depends_on are
	# kept blank on purpose: an earlier version left a stale "any payment row differs" rule on this field,
	# which fired on a cash short even when the whole short was an expense (so Save demanded a reason that
	# wasn't needed). The empty strings clear it via create_custom_fields(update=True); hidden by default
	# so it only appears when the JS unhides it.
	{"fieldname": "custom_difference_reason", "fieldtype": "Small Text", "label": "Why is the cash missing?",
	 "insert_after": "custom_cash_shortage", "hidden": 1, "depends_on": "", "mandatory_depends_on": "",
	 "description": "Only when cash is actually missing / extra / card-UPI differs. Not needed if the whole short was an expense."},
	# ---- column 3: take out & result ----
	{"fieldname": "custom_cash_cb2", "fieldtype": "Column Break", "insert_after": "custom_difference_reason",
	 "label": "Hand over & what's left"},
	{"fieldname": "custom_cash_handed_over", "fieldtype": "Currency", "label": "3. Cash taken out now (to office / bank)",
	 "insert_after": "custom_cash_cb2",
	 "description": "Cash you hand over to the office or bank at closing. 0 if none."},
	{"fieldname": "custom_cash_left_in_drawer", "fieldtype": "Currency", "label": "Cash left in drawer for the next shift",
	 "read_only": 1, "bold": 1, "insert_after": "custom_cash_handed_over",
	 "description": "Counted − taken out. The next shift opens with it."},
	{"fieldname": "custom_cash_journal_entry", "fieldtype": "Link", "options": "Journal Entry", "read_only": 1,
	 "label": "Cash movement Journal Entry", "insert_after": "custom_cash_left_in_drawer", "no_copy": 1, "allow_on_submit": 1,
	 "description": "Posted on submit: cash taken out → Cash - HO, the expense part of the shortfall → this store's "
					"expense account, any remaining shortfall → the cash short / over account, all out of the store's cash."},
]
POS_PROFILE_FIELDS = [
	{"fieldname": "custom_pos_expense_account", "fieldtype": "Link", "options": "Account",
	 "label": "Cash Expense Account", "insert_after": "expense_account",
	 "description": "The expense account for cash spent from this store's drawer (POS Closing Entry › step 4). "
					"Set it to this store's expense ledger, e.g. \"<Store> POS Expense\"."},
	{"fieldname": "custom_pos_cash_difference_account", "fieldtype": "Link", "options": "Account",
	 "label": "Cash Short / Over Account", "insert_after": "custom_pos_expense_account",
	 "description": "Where a genuine cash shortage or surplus at closing is posted (not an expense). "
					"Defaults to \"Cash Short / Over\"."},
]
OPENING_FIELDS = [
	{"fieldname": "custom_carry_section", "fieldtype": "Section Break", "label": "Carried from the last closing",
	 "insert_after": "balance_details"},
	{"fieldname": "custom_previous_closing", "fieldtype": "Link", "options": "POS Closing Entry", "read_only": 1,
	 "label": "Last closing of this store", "insert_after": "custom_carry_section"},
	{"fieldname": "custom_carried_forward", "fieldtype": "Currency", "label": "Cash left at that closing", "read_only": 1,
	 "insert_after": "custom_previous_closing"},
	{"fieldname": "custom_carry_cb", "fieldtype": "Column Break", "insert_after": "custom_carried_forward"},
	{"fieldname": "custom_opening_change_reason", "fieldtype": "Small Text", "label": "Reason the cash differs",
	 "insert_after": "custom_carry_cb",
	 "description": "Needed when the cash opening differs from the cash left at the last closing."},
]


# Form layout: what the cashier fills in first (cash drawer steps, then payment modes); the
# shift details (filled in automatically), totals and the bills after. Applied once
# (apply_closing_layout) and exported with the custom fields to custom/pos_closing_entry.json.
CLOSING_FIELD_ORDER = [
	"custom_cash_section", "custom_expected_cash", "custom_cash_counted", "custom_cash_short_extra", "custom_cash_cb",
	"custom_cash_expense", "custom_cash_expense_note", "custom_cash_shortage", "custom_difference_reason", "custom_cash_cb2",
	"custom_cash_handed_over", "custom_cash_left_in_drawer", "custom_cash_journal_entry",
	"section_break_11", "payment_reconciliation", "section_break_9", "payment_reconciliation_details",
	"period_details_section", "pos_opening_entry", "pos_profile", "user", "company", "column_break_3",
	"period_start_date", "period_end_date", "posting_date", "posting_time", "status",
	"section_break_5", "column_break_7",
	"section_break_13", "grand_total", "net_total", "total_quantity", "column_break_16", "taxes",
	"section_break_12", "pos_transactions",
	"failure_description_section", "error_message", "section_break_14", "amended_from",
]
CLOSING_FIELD_PROPS = [
	("section_break_11", "label", "Payment modes"),
	("section_break_11", "description", "Card / UPI: check each Closing Amount against the card machine / UPI app; "
										"change it only if it differs. The cash row follows step 1 above."),
	("period_details_section", "label", "Shift (filled in automatically)"),
	("section_break_13", "label", "Totals"),
	("section_break_12", "label", "Bills in this shift"),
	("section_break_12", "collapsible", "1"),
]


def apply_closing_layout():
	"""Field order and section labels of POS Closing Entry (Property Setters)."""
	import json

	frappe.make_property_setter({"doctype": "POS Closing Entry", "doctype_or_field": "DocType", "property": "field_order",
								 "value": json.dumps(CLOSING_FIELD_ORDER), "property_type": "Data"},
								validate_fields_for_doctype=False)
	for field, prop, value in CLOSING_FIELD_PROPS:
		frappe.make_property_setter({"doctype": "POS Closing Entry", "doctype_or_field": "DocField", "fieldname": field,
									 "property": prop, "value": value,
									 "property_type": "Check" if prop == "collapsible" else "Text" if prop == "description" else "Data"},
									validate_fields_for_doctype=False)
	frappe.clear_cache(doctype="POS Closing Entry")


def create_fields():
	"""after_migrate (idempotent)."""
	from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

	create_custom_fields({"POS Closing Entry": CLOSING_FIELDS, "POS Opening Entry": OPENING_FIELDS,
						  "POS Profile": POS_PROFILE_FIELDS}, update=True)


def cash_modes(modes=None):
	filters = {"type": "Cash"}
	if modes is not None:
		filters["name"] = ["in", list(modes) or [""]]
	return set(frappe.get_all("Mode of Payment", filters=filters, pluck="name"))


@frappe.whitelist()
def which_are_cash(modes):
	"""The cash ones among these payment modes (the closing form, for any POS login)."""
	return sorted(cash_modes(frappe.parse_json(modes) if isinstance(modes, str) else modes))


def _m(v):
	return fmt_money(v, currency=frappe.db.get_default("currency") or "INR")


# ------------------------------------------------------------------ closing
def closing_cash(rows, handed_over=0):
	"""(counted cash, left in drawer) from a closing's payment rows.
	Left = counted − taken out (a shortfall is already out of the counted cash)."""
	cash = cash_modes(r.mode_of_payment for r in rows)
	counted = flt(sum(flt(r.closing_amount) for r in rows if r.mode_of_payment in cash), 2)
	return counted, flt(counted - flt(handed_over), 2)


def total_expenses(doc):
	"""Cash spent on expenses from the drawer at this closing (the expense part of the shortfall)."""
	return flt(doc.get("custom_cash_expense"), 2)


def expense_account(doc):
	"""This store's expense account for cash spent from the drawer (POS Profile)."""
	return doc.pos_profile and frappe.db.get_value("POS Profile", doc.pos_profile, "custom_pos_expense_account")


def difference_account(doc):
	"""Where a genuine cash shortage / surplus is posted — the store's Cash Short / Over account
	(POS Profile), or the company Write Off account."""
	return (doc.pos_profile and frappe.db.get_value("POS Profile", doc.pos_profile, "custom_pos_cash_difference_account")) \
		or frappe.db.get_value("Company", doc.company, "write_off_account")


def cash_breakdown(doc):
	"""How the expected cash is accounted for at this closing, all rounded to 2 dp:
	expected, counted, handed (to HO), expense (part of the shortfall), shortage (the rest of a
	shortfall), overage (extra), left (counted − handed). Shortage and overage never both > 0."""
	rows = doc.get("payment_reconciliation") or []
	cash = cash_modes(r.mode_of_payment for r in rows)
	expected = flt(sum(flt(r.expected_amount) for r in rows if r.mode_of_payment in cash), 2)
	counted, left = closing_cash(rows, flt(doc.get("custom_cash_handed_over"), 2))
	shortfall = flt(max(0.0, expected - counted), 2)
	overage = flt(max(0.0, counted - expected), 2)
	expense = min(flt(doc.get("custom_cash_expense"), 2), shortfall)
	return frappe._dict(expected=expected, counted=counted, handed=flt(doc.get("custom_cash_handed_over"), 2),
						expense=flt(expense, 2), shortage=flt(shortfall - expense, 2), overage=overage, left=left)


def _check_account(acc, company, label):
	info = acc and frappe.db.get_value("Account", acc, ["is_group", "disabled", "company"], as_dict=True)
	if not info or info.is_group or info.disabled or (info.company and info.company != company):
		frappe.throw(_("The {0} ({1}) can't take a posting — it must be an enabled ledger of {2}. "
					   "Ask an admin to fix it.").format(label, frappe.bold(acc or _("(not set)")), frappe.bold(company)),
					 title=_("Account not usable"))


def closing_validate(doc, method=None):
	"""POS Closing Entry validate: differences, counted cash, handed over, expense split, left in drawer."""
	if doc.docstatus == 2:
		return
	rows = doc.get("payment_reconciliation") or []
	for r in rows:
		r.difference = flt(flt(r.closing_amount) - flt(r.expected_amount), 2)
	cash = cash_modes(r.mode_of_payment for r in rows)
	expected = flt(sum(flt(r.expected_amount) for r in rows if r.mode_of_payment in cash), 2)
	counted, left = closing_cash(rows, flt(doc.get("custom_cash_handed_over"), 2))
	handed = flt(doc.get("custom_cash_handed_over"), 2)
	expense = flt(doc.get("custom_cash_expense"), 2)
	shortfall = flt(max(0.0, expected - counted), 2)
	if handed < 0 or expense < 0:
		frappe.throw(_("Cash taken out and cash expenses can't be less than 0."))
	if handed > counted + 0.004:
		frappe.throw(_("Cash taken out ({0}) is more than the cash counted ({1}). Enter the cash counted first "
					   "(step 1).").format(_m(handed), _m(counted)))
	if expense > shortfall + 0.004:
		frappe.throw(_("The expense ({0}) can't be more than the shortfall ({1}). The shortfall is how much the "
					   "drawer is short of the expected cash.").format(_m(expense), _m(shortfall)),
					 title=_("Expense over the shortfall"))
	if expense > 0:
		_check_account(expense_account(doc), doc.company, _("Cash Expense Account on {0}'s POS Profile").format(doc.pos_profile))
	if flt(shortfall - expense, 2) > 0 or flt(counted - expected, 2) > 0:  # a genuine shortage or an overage is posted
		_check_account(difference_account(doc), doc.company, _("Cash Short / Over account"))
	doc.custom_expected_cash = expected
	doc.custom_cash_counted = counted
	doc.custom_cash_short_extra = flt(counted - expected, 2)
	doc.custom_cash_shortage = flt(max(0.0, shortfall - expense), 2)  # the rest of the shortfall (not an expense)
	doc.custom_cash_left_in_drawer = left


def closing_before_submit(doc, method=None):
	"""A cash expense needs its note; a genuine shortage / surplus or a card-UPI mismatch needs the reason —
	but a cash short that was wholly an expense needs no reason (the expense note explains it)."""
	if flt(doc.get("custom_cash_expense")) > 0 and not (doc.get("custom_cash_expense_note") or "").strip():
		frappe.throw(_("Type what the cash was spent on in <b>What was the expense for</b>."),
					 title=_("Expense note needed"))
	b = cash_breakdown(doc)
	cash = cash_modes(r.mode_of_payment for r in doc.get("payment_reconciliation") or [])
	non_cash_off = [r for r in doc.get("payment_reconciliation") or []
					if r.mode_of_payment not in cash and abs(flt(r.difference)) > 0.004]
	if (b.shortage > 0 or b.overage > 0 or non_cash_off) and not (doc.get("custom_difference_reason") or "").strip():
		what = []
		if b.shortage > 0:
			what.append(f"<li>{_('cash missing')}: {_m(b.shortage)}</li>")
		if b.overage > 0:
			what.append(f"<li>{_('cash surplus (extra)')}: {_m(b.overage)}</li>")
		for r in non_cash_off:
			what.append(f"<li>{frappe.bold(r.mode_of_payment)}: {_('counted')} {_m(r.closing_amount)}, "
						f"{_('expected')} {_m(r.expected_amount)}</li>")
		frappe.throw(_("Give the reason in <b>Why is the cash missing?</b>:") + f"<ul>{''.join(what)}</ul>",
					 title=_("Reason needed"))


# ------------------------------------------------------------------ cash movement Journal Entry
# On submit: everything the expected cash did, other than staying in the drawer, is posted out of
# the store's cash ledger — cash taken out → Cash - HO, the expense part of a shortfall → the
# store's expense account, a genuine shortage / surplus → the Cash Short / Over account — so the
# store's cash ledger ends at the cash left in the drawer. One combined Journal Entry (Cash Entry)
# per closing, cancelled with it.
def store_cash_account(doc):
	"""The cash ledger the store's cash sales land in — its cash Mode of Payment account
	for this company. Exactly one is expected."""
	rows = doc.get("payment_reconciliation") or []
	cash = cash_modes(r.mode_of_payment for r in rows)
	accounts = set()
	for m in cash:
		acc = frappe.db.get_value("Mode of Payment Account", {"parent": m, "company": doc.company}, "default_account")
		if acc:
			accounts.add(acc)
	if len(accounts) != 1:
		frappe.throw(_("Can't post the cash movement: {0} has {1} cash account(s) set for {2}. Set one cash "
					   "account on its cash Mode of Payment.").format(frappe.bold(doc.pos_profile), len(accounts) or _("no"),
																	  frappe.bold(doc.company)), title=_("Store cash account"))
	return accounts.pop()


def ho_cash_account(company):
	acc = frappe.db.get_value("Company", company, "default_cash_account")
	if not acc:
		frappe.throw(_("Set the Default Cash Account (Cash - HO) on {0}.").format(frappe.bold(company)))
	return acc


def _cost_center(doc):
	return (doc.pos_profile and frappe.db.get_value("POS Profile", doc.pos_profile, "cost_center")) \
		or frappe.db.get_value("Company", doc.company, "cost_center")


def post_cash_journal(doc, method=None):
	"""POS Closing Entry on_submit: move taken-out / expense / shortage out of the store's cash."""
	if getattr(doc.flags, "dacs_auto_closed", False):
		return  # stale-shift auto-close posts nothing
	linked = doc.get("custom_cash_journal_entry")
	if linked and frappe.db.get_value("Journal Entry", linked, "docstatus") == 1:
		return  # a live Journal Entry is already posted — never post twice
	if linked:
		# a stale link (e.g. carried onto an amended copy, or a cancelled entry): drop it and re-post
		doc.db_set("custom_cash_journal_entry", None, update_modified=False)
	b = cash_breakdown(doc)
	# Net reduction the store's cash ledger needs = handed + shortage − overage (expense is part of
	# the shortfall already in that reduction). Nothing to move → no entry.
	store_credit = flt(b.handed + b.expense + b.shortage - b.overage, 2)
	if b.handed <= 0 and b.expense <= 0 and b.shortage <= 0 and b.overage <= 0:
		return
	store_cash = store_cash_account(doc)
	cc = _cost_center(doc)
	reason = (doc.get("custom_difference_reason") or "").strip()
	lines = []
	if b.handed > 0:
		lines.append({"account": ho_cash_account(doc.company), "debit_in_account_currency": b.handed, "cost_center": cc,
					  "user_remark": _("Cash from {0} to HO").format(doc.pos_profile)})
	if b.expense > 0:
		note = (doc.get("custom_cash_expense_note") or "").strip() or reason or _("POS cash expense — {0}").format(doc.pos_profile)
		lines.append({"account": expense_account(doc), "debit_in_account_currency": b.expense, "cost_center": cc,
					  "user_remark": note})
	if b.shortage > 0:
		lines.append({"account": difference_account(doc), "debit_in_account_currency": b.shortage, "cost_center": cc,
					  "user_remark": _("Cash shortage at {0} — {1}").format(doc.pos_profile, reason or _("no reason given"))})
	if b.overage > 0:
		lines.append({"account": difference_account(doc), "credit_in_account_currency": b.overage, "cost_center": cc,
					  "user_remark": _("Cash surplus at {0} — {1}").format(doc.pos_profile, reason or _("no reason given"))})
	store_line = {"account": store_cash, "cost_center": cc, "user_remark": _("Cash out of {0}'s drawer").format(doc.pos_profile)}
	store_line["credit_in_account_currency" if store_credit >= 0 else "debit_in_account_currency"] = abs(store_credit)
	lines.append(store_line)
	# A clear narration on the entry itself: who made it (the system), from what, when and why.
	narration = _(
		"Created automatically by the system when POS Closing Entry {0} ({1}) was submitted on {2}. "
		"Purpose: move the closing's cash out of the store's cash ledger so it matches the drawer — "
		"cash taken out to Cash - HO {3}, the expense part of the shortfall {4}, cash shortage {5}, cash surplus {6}."
	).format(doc.name, doc.pos_profile, frappe.utils.formatdate(doc.posting_date, "dd-MM-yyyy"),
			 _m(b.handed), _m(b.expense), _m(b.shortage), _m(b.overage))
	je = frappe.get_doc({
		"doctype": "Journal Entry", "voucher_type": "Cash Entry", "company": doc.company,
		"posting_date": doc.posting_date, "cheque_no": doc.name, "cheque_date": doc.posting_date,
		"title": _("POS Closing {0} — {1}").format(doc.name, doc.pos_profile),
		"user_remark": narration,
		"accounts": lines,
	})
	je.flags.ignore_permissions = True
	je.insert()
	je.submit()
	# ERPNext overwrites the title with the first account; force a readable one for the JE list.
	frappe.db.set_value("Journal Entry", je.name, "title", _("POS Closing {0} — {1}").format(doc.name, doc.pos_profile),
						update_modified=False)
	# A system comment on the entry, and one on the closing, so the "why" is visible on both.
	je.add_comment("Comment", _(
		"System entry. Created automatically on submit of POS Closing Entry {0} ({1}), {2}, to post the closing's "
		"cash movement — taken out to Cash - HO {3}, expense {4} → {5}, shortage {6} / surplus {7} → {8} — out of "
		"{9}, so the store's cash ledger matches the cash left in the drawer.").format(
			doc.name, doc.pos_profile, frappe.utils.format_datetime(frappe.utils.now_datetime(), "dd-MM-yyyy HH:mm"),
			_m(b.handed), _m(b.expense), expense_account(doc) or "—", _m(b.shortage), _m(b.overage),
			difference_account(doc) or "—", store_cash))
	doc.db_set("custom_cash_journal_entry", je.name)
	doc.add_comment("Comment", _("Posted cash movement {0} automatically: taken out {1}, expense {2}, shortage {3}, "
								 "surplus {4}, out of {5}.").format(je.name, _m(b.handed), _m(b.expense), _m(b.shortage),
																   _m(b.overage), store_cash))


def reverse_cash_journal(doc, method=None):
	"""POS Closing Entry on_cancel: cancel the cash movement Journal Entry."""
	je = doc.get("custom_cash_journal_entry")
	if je and frappe.db.get_value("Journal Entry", je, "docstatus") == 1:
		j = frappe.get_doc("Journal Entry", je)
		j.flags.ignore_permissions = True
		j.cancel()
		doc.add_comment("Comment", _("Cancelled the cash movement Journal Entry {0}.").format(je))


# ------------------------------------------------------------------ opening
def last_closing(pos_profile, before=None, exclude_opening=None):
	"""The store's last submitted closing (optionally ending before a time): its cash left
	in the drawer. Older closings (before these fields) count their cash rows, nothing handed over."""
	filters = {"pos_profile": pos_profile, "docstatus": 1}
	if before:
		filters["period_end_date"] = ["<=", before]
	if exclude_opening:
		filters["pos_opening_entry"] = ["!=", exclude_opening]
	name = frappe.db.get_value("POS Closing Entry", filters, "name", order_by="period_end_date desc, creation desc")
	if not name:
		return None
	c = frappe.get_doc("POS Closing Entry", name)
	handed = flt(c.get("custom_cash_handed_over"), 2)
	counted, left = closing_cash(c.payment_reconciliation, handed)
	return frappe._dict(name=c.name, period_end_date=c.period_end_date, user=c.user,
						user_name=frappe.utils.get_fullname(c.user), counted=counted, handed_over=handed,
						expenses=total_expenses(c), left=left)


def opening_validate(doc, method=None):
	"""POS Opening Entry validate (a draft, and on submit): card / UPI open at 0; the cash
	opening is the last closing's cash left in the drawer, or comes with a reason."""
	if doc.docstatus == 2:
		return
	# One drawer per store (POS Profile): one open shift at a time, so the cash is counted once
	# and the next shift carries the right amount.
	other = frappe.db.get_value("POS Opening Entry", {"pos_profile": doc.pos_profile, "docstatus": 1, "status": "Open",
			"name": ["!=", doc.name or ""]}, ["name", "user", "period_start_date"], as_dict=True) if doc.pos_profile else None
	if other:
		frappe.throw(_("{0} already has an open shift ({1}, opened by {2} on {3}). A store has one cash drawer: "
					   "close that shift first.").format(frappe.bold(doc.pos_profile), other.name,
						frappe.utils.get_fullname(other.user), format_datetime(other.period_start_date, "dd-MM-yyyy HH:mm")),
					 title=_("Shift already open"))
	rows = doc.get("balance_details") or []
	cash = cash_modes(r.mode_of_payment for r in rows)
	bad = [r for r in rows if r.mode_of_payment not in cash and abs(flt(r.opening_amount)) > 0.004]
	if bad:
		frappe.throw(_("Only cash has an opening amount; card and UPI start each shift at 0. Set these to 0: {0}").format(
			", ".join(frappe.bold(r.mode_of_payment) for r in bad)))
	if any(flt(r.opening_amount) < 0 for r in rows):
		frappe.throw(_("An opening amount can't be less than 0."))
	prev = last_closing(doc.pos_profile, before=doc.period_start_date) if doc.pos_profile else None
	doc.custom_previous_closing = prev.name if prev else None
	doc.custom_carried_forward = prev.left if prev else 0
	opening_cash = flt(sum(flt(r.opening_amount) for r in rows if r.mode_of_payment in cash), 2)
	if prev and abs(opening_cash - prev.left) > 0.004 and not (doc.get("custom_opening_change_reason") or "").strip():
		frappe.throw(
			_("The cash opening ({0}) differs from the cash left in the drawer at the last closing of {1}: {2} "
			  "({3}, {4}, {5}). Open with {2}, or give the reason the cash differs.").format(
				_m(opening_cash), frappe.bold(doc.pos_profile), frappe.bold(_m(prev.left)), prev.name,
				format_datetime(prev.period_end_date, "dd-MM-yyyy HH:mm"), prev.user_name),
			title=_("Cash opening differs"))


def _check_profile(pos_profile):
	"""Opening / continuing a store's shift: only users listed on that store's POS Profile
	(Applicable for Users) — admins too. That list is where you decide which stores each
	admin may open."""
	if not frappe.db.exists("POS Profile User", {"parent": pos_profile, "user": frappe.session.user}):
		frappe.throw(_("You aren't listed on {0}'s POS Profile (Applicable for Users), so you can't open its POS. "
					   "Ask an admin to add you there.").format(frappe.bold(pos_profile)), frappe.PermissionError,
					 title=_("Not your store"))


@frappe.whitelist()
def opening_defaults(pos_profile):
	"""For the opening dialog: the store's payment modes (cash first) and what the last
	closing left in the drawer."""
	_check_profile(pos_profile)
	modes = [p.mode_of_payment for p in frappe.get_all("POS Payment Method", filters={"parent": pos_profile,
			"parenttype": "POS Profile"}, fields=["mode_of_payment"], order_by="idx")]
	cash = cash_modes(modes)
	prev = last_closing(pos_profile)
	shift = open_store_shift(pos_profile)  # already open: the dialog continues it, no cash to enter
	return {"cash": [m for m in modes if m in cash], "other": [m for m in modes if m not in cash],
			"last": dict(prev, period_end=format_datetime(prev.period_end_date, "dd-MM-yyyy HH:mm")) if prev else None,
			"open_shift": {"name": shift.name, "user_name": frappe.utils.get_fullname(shift.user),
						   "opened": format_datetime(shift.period_start_date, "dd-MM-yyyy HH:mm")} if shift else None}


# ------------------------------------------------------------------ one shared shift per store
# A store has one cash drawer, so one open shift, shared by everyone who works there: whoever
# opens it (a store user, POS Admin, an admin), the store's POS users continue in it instead
# of being asked to open another, and anyone may close it. Closing counts every bill of the
# store made during the shift, whoever made it (pos_closing.py). Store users see only their
# own stores' shifts (pos_scope, by POS Profile).
def open_store_shift(pos_profile):
	return frappe.db.get_value("POS Opening Entry", {"pos_profile": pos_profile, "docstatus": 1, "status": "Open"},
							   ["name", "company", "pos_profile", "period_start_date", "user"], as_dict=True,
							   order_by="period_start_date desc") if pos_profile else None


@frappe.whitelist()
def get_shift(name):
	"""POS "Switch Store": the chosen open shift, for a user listed on its store."""
	shift = frappe.db.get_value("POS Opening Entry", {"name": name, "docstatus": 1, "status": "Open"},
								["name", "company", "pos_profile", "period_start_date", "user"], as_dict=True)
	if not shift:
		return None
	_check_profile(shift.pos_profile)
	return shift


@frappe.whitelist()
def check_opening_entry(user=None):
	"""Point of Sale's "is there an open shift for me?" (replaces ERPNext's, which looks only at
	shifts this user opened). Own open shift first; otherwise, for a user who works at one store,
	that store's open shift — they continue in it. A user on several stores picks the store in
	the opening dialog, and an open shift there is continued (create_opening)."""
	user = frappe.session.user
	fields = ["name", "company", "pos_profile", "period_start_date", "user"]
	own = frappe.get_all("POS Opening Entry", filters={"user": user, "pos_closing_entry": ["in", ["", None]], "docstatus": 1},
						 fields=fields, order_by="period_start_date desc")
	if own:
		return own
	from erp_dacsinc_custom.pos_scope import my_pos_profiles

	stores = my_pos_profiles()
	if len(stores) != 1:
		return []
	shift = open_store_shift(stores[0])
	return [shift] if shift else []


@frappe.whitelist(methods=["POST"])
def create_opening(pos_profile, company, balance_details, reason=None):
	"""The opening dialog's Submit: ERPNext's create_opening_voucher, plus the reason. When the
	store already has an open shift, it is continued instead (one drawer, one shift)."""
	_check_profile(pos_profile)
	shift = open_store_shift(pos_profile)
	if shift:
		return frappe.get_doc("POS Opening Entry", shift.name).as_dict()
	doc = frappe.get_doc({
		"doctype": "POS Opening Entry", "period_start_date": frappe.utils.get_datetime(),
		"posting_date": frappe.utils.getdate(), "user": frappe.session.user, "pos_profile": pos_profile,
		"company": company, "custom_opening_change_reason": (reason or "").strip() or None,
	})
	doc.set("balance_details", frappe.parse_json(balance_details))
	doc.submit()
	return doc.as_dict()


# ------------------------------------------------------------------ one-time clean-up
# Live had shifts left open for months and setup-time test bills that never reached the
# accounts (patch close_stale_pos_shifts, 2026-10-02, the user's choice: cancel the test bills).
TEST_BILLS_BEFORE = "2026-09-01"  # real store sales start in September 2026


def close_stale_shifts(dry_run=False):
	"""1. Cancel submitted POS bills dated before TEST_BILLS_BEFORE that never reached the
	accounts (no consolidated Sales Invoice) — setup-time tests.
	2. Close every shift still open from before today: a closing entry with closing amounts =
	expected (not counted; a comment says so), no closing email. A real bill in such a shift
	is posted as usual. Today's shifts (in use) are left alone. Each step on its own: one
	failure is logged and the rest go on. Returns what was (or would be) done."""
	from frappe.utils import nowdate

	from erp_dacsinc_custom.pos_closing import make_closing_entry

	out = {"cancelled_bills": [], "closed_shifts": [], "failed": [], "bills_outside_any_shift": []}
	bills = frappe.get_all("POS Invoice", filters={"docstatus": 1, "posting_date": ["<", TEST_BILLS_BEFORE],
			"consolidated_invoice": ["in", ["", None]]}, fields=["name", "pos_profile", "posting_date", "grand_total"],
			order_by="is_return desc, posting_date")  # returns first: a return blocks cancelling its bill
	for b in bills:
		out["cancelled_bills"].append(f"{b.name} ({b.pos_profile}, {b.posting_date}, {flt(b.grand_total):.2f})")
		if dry_run:
			continue
		frappe.db.savepoint("dacs_bill")
		try:
			inv = frappe.get_doc("POS Invoice", b.name)
			inv.flags.ignore_permissions = True
			inv.cancel()
			inv.add_comment("Comment", "Cancelled automatically: a setup-time test bill (before "
							f"{TEST_BILLS_BEFORE}) that never reached the accounts.")
		except Exception:
			frappe.db.rollback(save_point="dacs_bill")
			out["failed"].append(f"cancel {b.name}: {frappe.get_traceback().strip().splitlines()[-1]}")
			frappe.log_error(title=f"POS clean-up: cancel {b.name}")

	today = nowdate()
	shifts = frappe.get_all("POS Opening Entry", filters={"docstatus": 1, "status": "Open",
			"period_start_date": ["<", today]}, fields=["name", "pos_profile", "user", "period_start_date"],
			order_by="period_start_date")
	for o in shifts:
		label = f"{o.name} ({o.pos_profile}, {frappe.utils.get_fullname(o.user)}, opened {o.period_start_date:%d-%m-%Y})"
		if dry_run:
			out["closed_shifts"].append(label)
			continue
		frappe.db.savepoint("dacs_shift")
		try:
			c = make_closing_entry(o.name)
			c.flags.ignore_permissions = True
			c.flags.dacs_auto_closed = True
			c.insert()
			c.submit()
			c.add_comment("Comment", "Closed automatically when the cash-drawer rules were installed: the shift had been "
							"left open. Closing amounts are the expected amounts; the cash was not counted.")
			out["closed_shifts"].append(f"{label} → {c.name}, {len(c.pos_transactions)} bills")
		except Exception:
			frappe.db.rollback(save_point="dacs_shift")
			out["failed"].append(f"close {o.name}: {frappe.get_traceback().strip().splitlines()[-1]}")
			frappe.log_error(title=f"POS clean-up: close {o.name}")
	# Listed only: bills that no shift will ever close (made without an open shift of that
	# cashier and store), so they never reach the accounts.
	out["bills_outside_any_shift"] = [f"{r[0]} ({r[1]}, {r[2]}, {r[3]})" for r in frappe.db.sql("""
		select i.name, i.pos_profile, i.owner, i.posting_date from `tabPOS Invoice` i
		where i.docstatus = 1 and ifnull(i.consolidated_invoice, '') = '' and i.posting_date >= %s
		  and not exists (select 1 from `tabPOS Opening Entry` o where o.docstatus = 1 and o.status = 'Open'
			and o.pos_profile = i.pos_profile
			and o.period_start_date <= timestamp(i.posting_date, i.posting_time))
		  and not exists (select 1 from `tabPOS Invoice Reference` r join `tabPOS Closing Entry` c
			on c.name = r.parent and c.docstatus = 1 where r.pos_invoice = i.name)""", TEST_BILLS_BEFORE)]
	return out
