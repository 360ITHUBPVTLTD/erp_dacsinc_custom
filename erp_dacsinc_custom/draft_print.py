"""Drafts of the forms ticked in Admin Settings › Printing can't be printed (docs/print-formats.md).

Hooked on before_print of every document, which Frappe runs for each print: the Print page, a PDF link, an email's PDF,
several at once. Nobody can skip it. Frappe itself refuses cancelled documents.
"""

import frappe
from frappe import _

FIELD = "draft_print_block"
START_WITH = ("Sales Order", "Sales Invoice", "Delivery Note", "Purchase Order", "Purchase Invoice", "Purchase Receipt", "Payment Entry")


def blocked_forms():
	return [r.document_type for r in (frappe.get_cached_doc("Admin Settings").get(FIELD) or []) if r.block and r.document_type]


def guard(doc, method=None, *args):
	if doc.docstatus == 0 and doc.meta.is_submittable and doc.doctype in blocked_forms():
		frappe.throw(_("{0} {1} is a draft. Please submit it before printing.").format(_(doc.doctype), frappe.bold(doc.name)),
			frappe.PermissionError, title=_("Draft can't be printed"))


def extend_bootinfo(bootinfo):
	"""print_submitted_only.js hides the Print icon and menu item on these forms' drafts."""
	bootinfo.dacs_no_draft_print = blocked_forms()


def validate_settings(settings):
	"""Admin Settings: only forms that are submitted, each once."""
	seen = set()
	for r in settings.get(FIELD) or []:
		if r.document_type in seen:
			frappe.throw(_("Printing, row {0}: {1} is already in the list.").format(r.idx, frappe.bold(_(r.document_type))))
		if not frappe.db.get_value("DocType", {"name": r.document_type, "istable": 0}, "is_submittable"):
			frappe.throw(_("Printing, row {0}: {1} has no Submit, so it is never a draft.").format(r.idx, frappe.bold(_(r.document_type))))
		seen.add(r.document_type)


def add_first_forms():
	"""Patch: the first seven forms, once. Rows changed later in Admin Settings are never put back."""
	if frappe.db.count("Draft Print Block", {"parent": "Admin Settings", "parentfield": FIELD}):
		return
	for i, form in enumerate(START_WITH, 1):
		frappe.get_doc({"doctype": "Draft Print Block", "parent": "Admin Settings", "parenttype": "Admin Settings",
			"parentfield": FIELD, "idx": i, "document_type": form, "block": 1}).db_insert()
	frappe.clear_document_cache("Admin Settings", "Admin Settings")
