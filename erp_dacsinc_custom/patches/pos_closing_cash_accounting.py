"""POS Closing Entry: post the cash taken out / expenses / shortage to the ledgers (user, 30-11-2026;
docs/pos-store-scope.md › Cash in the drawer).

Add-only, idempotent:
1. Custom fields (POS Profile › Cash Expense Account + Cash Short / Over Account; POS Closing Entry ›
   expense amount, cash-movement Journal Entry) and the closing form layout — via
   pos_cash.create_fields / apply_closing_layout.
2. Ledgers under Indirect Expenses, created once if missing: a per-store "<store> Petty Expenses"
   (petty cash spent at that store's counter) and a company "Cash Short / Over" (genuine shortage /
   surplus). NOTE: the per-store "<store> POS Expense" ledgers are the stores' Cost of Goods Sold
   accounts (the POS sale posts item cost there), so petty cash expenses must NOT go to them.
3. Each POS Profile's Cash Expense Account defaulted to its own "<store> Petty Expenses", and its Cash
   Short / Over Account to "Cash Short / Over" — only where the field is still blank (admin's choice kept).

No accounting is posted here; posting happens when a closing is submitted.
"""
import frappe

PETTY = "Petty Expenses"       # per store: "<profile> Petty Expenses"
SHORT_OVER = "Cash Short / Over"  # one per company


def execute():
	from erp_dacsinc_custom import pos_cash

	pos_cash.create_fields()
	pos_cash.apply_closing_layout()
	ensure_short_over_accounts()
	set_profile_accounts()


def _ensure_account(account_name, company, abbr):
	"""A non-group Indirect-Expenses ledger '<account_name> - <abbr>', created only if missing."""
	full = f"{account_name} - {abbr}"
	if frappe.db.exists("Account", full):
		return full
	parent = frappe.db.get_value("Account", {"company": company, "account_name": "Indirect Expenses", "is_group": 1}) \
		or frappe.db.get_value("Account", {"company": company, "root_type": "Expense", "is_group": 1}, order_by="lft")
	if not parent:
		return None
	frappe.get_doc({"doctype": "Account", "account_name": account_name, "company": company, "parent_account": parent,
					"root_type": "Expense", "report_type": "Profit and Loss", "is_group": 0}).insert(ignore_permissions=True)
	return full


def ensure_short_over_accounts():
	for company in frappe.get_all("Company", pluck="name"):
		abbr = frappe.db.get_value("Company", company, "abbr")
		if abbr:
			_ensure_account(SHORT_OVER, company, abbr)


def set_profile_accounts():
	if not frappe.db.has_column("POS Profile", "custom_pos_expense_account"):
		return
	for p in frappe.get_all("POS Profile", fields=["name", "company", "custom_pos_expense_account",
													"custom_pos_cash_difference_account"]):
		abbr = frappe.db.get_value("Company", p.company, "abbr")
		if not abbr:
			continue
		if not p.custom_pos_expense_account:
			acc = _ensure_account(f"{p.name} {PETTY}", p.company, abbr)  # this store's own petty ledger
			if acc:
				frappe.db.set_value("POS Profile", p.name, "custom_pos_expense_account", acc, update_modified=False)
		if not p.custom_pos_cash_difference_account:
			acc = f"{SHORT_OVER} - {abbr}"
			if frappe.db.exists("Account", acc):
				frappe.db.set_value("POS Profile", p.name, "custom_pos_cash_difference_account", acc, update_modified=False)
