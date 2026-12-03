"""Sales Order › Order Category (Corporate / School) — mandatory, no default so the user must choose,
editable after submit (user, 02-12-2026; blank default + allow_on_submit 03-12-2026).

A business segment on every Sales Order, shown on the form (where the standard Order Type used to be)
and the list, and filterable on the Order Flow › Sales Tracker. ERPNext's own "Order Type"
(Sales / Maintenance / Shopping Cart) is a different field; the business doesn't use it, so it is
hidden (its value is left at the "Sales" default) and Order Category takes its place on the form.

- The field is **mandatory with no default**, so a *new* order forces the user to pick Corporate or
  School (never a silent Corporate). It is **allow_on_submit**, so it can be corrected on an order that
  is already submitted without amending.
- `setup_fields` (after_migrate + the patch) creates the field and hides the standard Order Type,
  idempotent. The options begin with a **blank line** (`"\nCorporate\nSchool"`) so a new order is
  genuinely blank: Frappe's new-document defaults set a Select field to its *first option*
  (`create_new.get_static_default_value`), so without the leading blank a new order silently starts
  at "Corporate" even with `"default": ""`. `"default": ""` is kept explicit as well.
- `backfill` (the patch) sets every *existing* Sales Order with no category — draft or submitted — to
  Corporate, so the new mandatory field never blocks saving / amending an old order. Only new orders
  start blank; the blank default never reaches the already-loaded ones.
"""
import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

FIELD = "custom_order_category"
OPTIONS = ("Corporate", "School")
DEFAULT = "Corporate"


def setup_fields():
	create_custom_fields({"Sales Order": [
		{"fieldname": FIELD, "label": "Order Category", "fieldtype": "Select",
		 "options": "\n" + "\n".join(OPTIONS), "default": "", "reqd": 1, "allow_on_submit": 1,
		 "insert_after": "order_type", "in_standard_filter": 1, "in_list_view": 1, "search_index": 1,
		 "description": "Corporate or School. Mandatory — choose one; blank by default and editable after submit."},
	]}, update=True)
	# The business doesn't use ERPNext's own Order Type (Sales / Maintenance / Shopping Cart) — Order
	# Category replaces it on the form. Hide it rather than delete it: it keeps its "Sales" default and
	# nothing downstream that reads order_type breaks. Property Setter so it's app-managed, not a manual
	# Customize Form tweak that a migrate could wipe.
	frappe.make_property_setter(
		{"doctype": "Sales Order", "doctype_or_field": "DocField", "fieldname": "order_type",
		 "property": "hidden", "value": "1", "property_type": "Check"},
		validate_fields_for_doctype=False)


def backfill(default=DEFAULT):
	"""Set Order Category on every Sales Order that has none (any docstatus), so the new mandatory
	field doesn't block old orders. Returns how many were set."""
	if not frappe.db.has_column("Sales Order", FIELD):
		return 0
	names = frappe.get_all("Sales Order", filters={FIELD: ["in", ["", None]]}, pluck="name")
	for n in names:
		frappe.db.set_value("Sales Order", n, FIELD, default, update_modified=False)
	return len(names)
