"""One-time cleanup: move the cost of goods sold that a POS sale posted to each store's
'<store> POS Expense' ledger into 'Cost of Goods Sold' (user, 01-12-2026).

The per-store '<store> POS Expense' accounts sit under Indirect Expenses and are NOT meant
for COGS; new POS sales already post their cost to the company's Cost of Goods Sold account
(POS Profile › Expense Account). This clears the historical COGS still sitting in those
accounts — the account's current balance, once, per site:

- a store already cleared (balance 0) is skipped;
- an account that also holds non-Sales-Invoice debits (something unexpected) is skipped and
  logged, never guessed;
- each store runs in its own savepoint, so one failure (e.g. a frozen period) is logged and
  the rest still run.

Runs once (patch log). After it, the '<store> POS Expense' accounts hold only COGS that has
already been moved, i.e. zero.
"""
import frappe
from frappe.utils import flt

SUFFIX = "POS Expense"  # the per-store COGS ledger: "<store> POS Expense - <abbr>"


def execute():
	for p in frappe.get_all("POS Profile", fields=["name", "company"]):
		abbr = frappe.db.get_value("Company", p.company, "abbr")
		if not abbr:
			continue
		acc = f"{p.name} {SUFFIX} - {abbr}"
		cogs = frappe.db.get_value("Company", p.company, "default_expense_account") or f"Cost of Goods Sold - {abbr}"
		if not frappe.db.exists("Account", acc) or not frappe.db.exists("Account", cogs) or acc == cogs:
			continue
		frappe.db.savepoint("dacs_cogs_reclass")
		try:
			_reclass(acc, cogs, p.company, abbr, p.name)
		except Exception:
			frappe.db.rollback(save_point="dacs_cogs_reclass")
			frappe.log_error(title=f"POS COGS reclass failed: {acc}")


def _reclass(acc, cogs, company, abbr, store):
	rows = frappe.get_all("GL Entry", filters={"account": acc, "is_cancelled": 0},
						  fields=["voucher_type", "debit", "credit", "posting_date"])
	bal = flt(sum(flt(r.debit) - flt(r.credit) for r in rows), 2)
	if bal <= 0.004:
		return  # already cleared, or no debit COGS balance to move
	# Safety: the balance must be pure COGS (from Sales Invoices). If anything else debited this
	# account, don't guess — skip and log so a human looks.
	non_si_debit = flt(sum(flt(r.debit) for r in rows if r.voucher_type != "Sales Invoice"), 2)
	if non_si_debit > 0.004:
		frappe.log_error(title=f"POS COGS reclass skipped — non-Sales-Invoice debits on {acc}")
		return
	date = max(r.posting_date for r in rows)
	cc = frappe.db.get_value("Company", company, "cost_center") or f"Main - {abbr}"
	je = frappe.get_doc({
		"doctype": "Journal Entry", "voucher_type": "Journal Entry", "company": company, "posting_date": date,
		"user_remark": (f"Reclassify POS cost of goods sold out of {acc} (an Indirect Expense account) into {cogs}. "
						f"These per-store 'POS Expense' accounts are not for COGS; new POS sales already post COGS to "
						f"Cost of Goods Sold. One-time cleanup by patch."),
		"accounts": [
			{"account": cogs, "debit_in_account_currency": bal, "cost_center": cc,
			 "user_remark": f"COGS reclassified from {acc}"},
			{"account": acc, "credit_in_account_currency": bal, "cost_center": cc,
			 "user_remark": f"Clear misposted COGS ({store})"},
		],
	})
	je.flags.ignore_permissions = True
	je.insert()
	je.submit()
	frappe.db.set_value("Journal Entry", je.name, "title", f"Reclassify POS COGS — {store}", update_modified=False)
	je.add_comment("Comment", f"System patch: moved {bal} POS cost of goods sold from '{acc}' (Indirect Expenses) "
							  f"to '{cogs}', dated {date}. One-time cleanup — the account is not meant for COGS.")
