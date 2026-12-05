"""Which Stock Entry Types the Stock Entry form's Stock Entry Type list offers — by role.

Two rules:
- ROLE_TYPES names roles kept to some types. A user is offered every type when they hold ANY other role
  that may create or edit a Stock Entry (Admin, Production Manager, Stock Manager, …): the narrowest role
  never wins over a broader one. Users holding only restricted roles get the types of all their restricted
  roles together.
- PRIVILEGED_TYPES names "adjustment" types (Material Receipt / Material Issue — stock in/out of nowhere)
  shown ONLY to the admin set + the listed roles, and hidden from EVERY other user even a broad-role one.

Display only (public/js/stock_entry_type_filter.js): no permission is changed and a document already saved
with another type opens as before. The same restriction is ALSO enforced server-side with a clear alert
(pos_notify.guard_restricted_stock_entry_type) — keep the two in step. See docs/merchandiser-purchase.md
and docs/pos-store-scope.md › Stock Entry.
"""
import frappe

_SUBCON = ["Send to Subcontractor", "Material Transfer", "Repack"]  # merchandiser / ops work
_MANUFACTURING = ["Manufacture", "Material Consumption for Manufacture", "Material Transfer for Manufacture",
                  "Repack", "Make Kit", "Break Kit", "Disassemble", "Material Transfer"]

# role → the types it is kept to (a user holding ONLY restricted roles sees just these — plus any
# PRIVILEGED_TYPES their role is entitled to; a user who also holds a broader stock role not listed here
# sees everything except the PRIVILEGED_TYPES). Mapping agreed with the user, 04-12-2026.
ROLE_TYPES = {
	# jobber transfers of their orders; Uniform tab transfers
	"Merchandiser User": _SUBCON,
	"Operations Manager": _SUBCON,          # same work for every customer's orders (ops_manager.py)
	"Junior Merchandiser": _SUBCON,
	# store / warehouse staff only move stock — a transfer, nothing else
	# (POS Admin may also take stock in by hand with a Material Receipt — see PRIVILEGED_TYPES
	# and pos_notify.guard_restricted_stock_entry_type)
	"POS Admin": ["Material Transfer", "Material Receipt"],
	"POS Store Manager": ["Material Transfer"],
	"Store Manager": ["Material Transfer"],
	"Warehouse Incharge": ["Material Transfer"],
	"Warhouse Executive": ["Material Transfer"],   # role name is misspelled on this site
	"Inward Team": ["Material Transfer"],
	# production / manufacturing: the manufacturing + repack / kit types (Production Manager ALSO keeps the
	# privileged Material Receipt / Issue — added back in allowed_types)
	"Production Manager": _MANUFACTURING,
	"Manufacturing Manager": _MANUFACTURING,
	"Manufacturing User": _MANUFACTURING,
	"Production Team": _MANUFACTURING,
	"Production Assistant": _MANUFACTURING,
}
# "Adjustment" types that create / destroy stock out of nowhere — offered ONLY to the admin set (always)
# plus the roles listed here; hidden from every other user's list. Kept in step with
# pos_notify.guard_restricted_stock_entry_type, which refuses them server-side too (user, 04-12-2026).
PRIVILEGED_TYPES = {
	"Material Receipt": ("Production Manager", "POS Admin"),
	"Material Issue": ("Production Manager",),
}
# roles every login has; they decide nothing here
BASE_ROLES = {"All", "Guest", "Desk User", "Employee", "Employee Self Service"}


def _roles_that_make_stock_entries():
	rows = frappe.get_all("Custom DocPerm", filters={"parent": "Stock Entry", "permlevel": 0},
	                      or_filters={"create": 1, "write": 1}, pluck="role")
	if not rows:  # no customised permissions: the standard ones apply
		rows = frappe.get_all("DocPerm", filters={"parent": "Stock Entry", "permlevel": 0},
		                      or_filters={"create": 1, "write": 1}, pluck="role")
	return set(rows)


def _hidden_privileged_types(user, roles):
	"""The PRIVILEGED_TYPES this user may NOT pick — hidden from their list. Empty for the admin set."""
	from erp_dacsinc_custom.order_flow_permissions import is_admin

	if is_admin(user):
		return set()
	return {t for t, allowed in PRIVILEGED_TYPES.items() if not (roles & set(allowed))}


@frappe.whitelist()
def allowed_types(user=None):
	"""None = every type; else the list of Stock Entry Type names to offer."""
	user = user or frappe.session.user
	if user == "Administrator":
		return None
	roles = set(frappe.get_roles(user)) - BASE_ROLES
	# the role-based limit: a restricted-only user's types, else None (every type)
	restricted = roles & set(ROLE_TYPES)
	role_limit = None
	if restricted and not ((roles - restricted) & _roles_that_make_stock_entries()):
		role_limit = {t for r in restricted for t in ROLE_TYPES[r]}
	# the adjustment types this user isn't privileged for (hidden), and the ones they ARE (added back, so a
	# Production Manager on a limited role list still keeps Material Receipt / Issue)
	hidden = _hidden_privileged_types(user, roles)
	may_see_privileged = set(PRIVILEGED_TYPES) - hidden
	if role_limit is None and not hidden:
		return None  # truly every type
	base = role_limit if role_limit is not None else set(frappe.get_all("Stock Entry Type", pluck="name"))
	return sorted((base | may_see_privileged) - hidden)
