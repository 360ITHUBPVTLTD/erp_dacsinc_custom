"""Salary and bank details of an Employee: only HR Manager and Admin (docs/employee-salary-fields.md).

Frappe's own field level does it: the fields are at level 1 and only these roles have level 1 on Employee. Everybody else
opens the employee as before without these fields: form, list, report view, export, API and link fetch alike, and a save of
theirs leaves the values as they are. Code that reads the database (salary slip, reports) is not affected.

Three gaps of it are closed here (install, get_base_salary), without editing Frappe:
- a list request naming two of these fields side by side got the second one (Frappe skips a field after removing one),
  and one could filter or sort by them;
- the form's change history carried old and new values;
- get_base_salary of the mobile app gave anybody's salary.
"""

import json
import re

import frappe
from frappe import _

FIELDS = ("salary_mode", "salary_currency", "ctc", "bank_name", "bank_ac_no", "ifsc_code", "micr_code", "iban")
ROLES = ("HR Manager", "Admin")
LEVEL = 1
RIGHTS = ("read", "write", "report", "export", "print", "email")


def apply():
	"""Patch. Adds only: no existing permission row is changed. Safe to run again."""
	meta = frappe.get_meta("Employee")
	for field in FIELDS:
		df = meta.get_field(field)
		if df and not df.permlevel:   # a level set by hand in Customize Form stays
			frappe.make_property_setter({"doctype": "Employee", "doctype_or_field": "DocField", "fieldname": field,
				"property": "permlevel", "value": LEVEL, "property_type": "Int"}, validate_fields_for_doctype=False)

	frappe.flags.dacs_access_applying = True   # our own rows are not read back into the access sheet
	try:
		if not frappe.db.exists("Custom DocPerm", {"parent": "Employee"}):
			from frappe.permissions import setup_custom_perms
			setup_custom_perms("Employee")
		for role in ROLES:
			if frappe.db.exists("Role", role) and not frappe.db.exists("Custom DocPerm", {"parent": "Employee", "role": role, "permlevel": LEVEL}):
				frappe.get_doc({"doctype": "Custom DocPerm", "parent": "Employee", "parenttype": "DocType", "parentfield": "permissions",
					"role": role, "permlevel": LEVEL, "if_owner": 0, **{r: 1 for r in RIGHTS}}).insert(ignore_permissions=True)
	finally:
		frappe.flags.dacs_access_applying = False
	frappe.clear_cache(doctype="Employee")


# ------------------------------------------------------------------ gaps of Frappe's field level
def hidden_fields(user=None):
	"""The salary fields this user may not read (none before the patch has run)."""
	meta = frappe.get_meta("Employee")
	levels = meta.get_permlevel_access("read", user=user)
	return {f for f in FIELDS if meta.get_field(f) and meta.get_field(f).permlevel and meta.get_field(f).permlevel not in levels}


def _named(text, fields, on_employee):
	"""Does a field / condition of a query name one of these columns of Employee?"""
	table = "" if on_employee else r"tabEmployee(?:_\d+)?`?\s*\.\s*`?"
	text = re.sub(r"'(?:[^'\\]|\\.|'')*'", "''", text or "")   # not what is searched for, only column names
	return bool(re.search(table + r"(?<![A-Za-z0-9_])(?:" + "|".join(fields) + r")(?![A-Za-z0-9_])", text))


def install(*args, **kwargs):
	"""before_request."""
	from frappe.desk.form import load
	from frappe.model.db_query import DatabaseQuery

	if getattr(DatabaseQuery.apply_fieldlevel_read_permissions, "_dacs_salary", False):
		return
	original, versions = DatabaseQuery.apply_fieldlevel_read_permissions, load.get_versions

	def apply_fieldlevel_read_permissions(self):
		if not self.flags.ignore_permissions and (self.doctype == "Employee" or any(t.doctype == "Employee" for t in self.link_tables)):
			fields, own = hidden_fields(self.user), self.doctype == "Employee"
			if fields:
				if any(_named(str(c), fields, own) for c in [*self.conditions, *self.or_conditions, *self.grouped_or_conditions, self.order_by or "", self.group_by or ""]):
					frappe.throw(_("You may not filter or sort by salary or bank details of an employee."), frappe.PermissionError)
				if not self.as_list:   # as_list keeps the places of the fields and skips none
					self.fields = [f for f in self.fields if not _named(str(f), fields, own)]
		return original(self)

	def get_versions(doc):
		rows = versions(doc)
		fields = hidden_fields() if doc.doctype == "Employee" else None
		if fields:
			for r in rows:
				data = json.loads(r.data or "{}")
				if data.get("changed"):
					data["changed"] = [c for c in data["changed"] if c[0] not in fields]
					r.data = json.dumps(data)
		return rows

	apply_fieldlevel_read_permissions._dacs_salary = True
	DatabaseQuery.apply_fieldlevel_read_permissions = apply_fieldlevel_read_permissions
	load.get_versions = get_versions


@frappe.whitelist()
def get_base_salary(employee):
	"""mobile_app_360ithub.custom_employee.get_base_salary, for those who may see the salary."""
	if "ctc" in hidden_fields() or not frappe.has_permission("Employee", "read", doc=employee):
		raise frappe.PermissionError
	from mobile_app_360ithub.custom_employee import get_base_salary as original

	return original(employee)
