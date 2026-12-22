"""Bulk / School make-to-stock orders — the SO-under-the-hood approach (Option A).

A bulk order IS a Sales Order, flagged `custom_is_bulk_order`, placed against the internal
"Bulk Production (Stock)" customer. Being a real Sales Order it gets the full Item Stock & Action Plan
widget for free — every production action, the RM table, incoming/stock — exactly as a Sales Order. The
sales side (Pick List / Delivery Note / Sales Invoice) is hidden for these flagged orders (public/js/
bulk_order_so.js + the Order Flow tracker/approvals exclusions) so they only ever produce into stock;
produced stock is then moved with Transfer.

Everything here is gated on the bulk flag — an ordinary Sales Order behaves byte-identically. Approval is a
one-step Draft → Approved workflow transition ("Bulk Approve") open to the Admin Settings › Bulk Production
Approval list (via the Bulk Order Approver bridge role).

See .scratch/bulk-production-plan/spec.md.
"""

import frappe
from frappe import _
from frappe.utils import flt, cint, nowdate, add_days
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

CUSTOMER_FLAG = "custom_is_bulk_production"
SO_FLAG = "custom_is_bulk_order"
BULK_CUSTOMER_NAME = "Bulk Production (Stock)"
BULK_WAREHOUSE = "VV Puram - IND"
APPROVER_ROLE = "Bulk Order Approver"
APPROVE_ACTION = "Bulk Approve"
APPROVER_LIST_FIELD = "bulk_production_approval"   # on Admin Settings


# --------------------------------------------------------------------------
# Setup (after_migrate + patch) — all idempotent
# --------------------------------------------------------------------------

def setup_fields():
	create_custom_fields({
		"Customer": [
			{"fieldname": CUSTOMER_FLAG, "label": "Bulk Production Customer", "fieldtype": "Check",
			 "insert_after": "customer_type", "default": "0", "read_only": 0,
			 "description": "Make-to-stock customer — Sales Orders placed here are produced into stock (Order "
			                "Flow › Bulk Production), never delivered or billed. Only Admin / Production "
			                "Manager can tick this."},
		],
		"Sales Order": [
			{"fieldname": SO_FLAG, "label": "Bulk / Make-to-Stock Order", "fieldtype": "Check",
			 "insert_after": "custom_order_category", "default": "0", "read_only": 1, "no_copy": 1,
			 "allow_on_submit": 1, "in_standard_filter": 1,
			 "description": "Produced into stock (Order Flow › Bulk Production); the sales side is hidden."},
			{"fieldname": "custom_bulk_produce_mode", "label": "Bulk Produce Mode", "fieldtype": "Select",
			 "options": "Full\nOnly Shortfall", "insert_after": SO_FLAG, "default": "Full", "read_only": 1,
			 "no_copy": 1, "allow_on_submit": 1, "hidden": 1,
			 "description": "Full = produce the whole quantity; Only Shortfall = produce only what is short of "
			                "current stock. Locked once production starts."},
		],
	}, update=True)


def ensure_bulk_customer():
	existing = frappe.db.get_value("Customer", {CUSTOMER_FLAG: 1}, "name")
	if existing:
		return existing
	customer_group = (frappe.db.get_single_value("Selling Settings", "customer_group")
	                  or frappe.db.get_value("Customer Group", {"is_group": 0}, "name") or "All Customer Groups")
	territory = (frappe.db.get_single_value("Selling Settings", "territory")
	             or frappe.db.get_value("Territory", {"is_group": 0}, "name") or "All Territories")
	cust = frappe.new_doc("Customer")
	cust.customer_name = BULK_CUSTOMER_NAME
	cust.customer_type = "Company"
	cust.customer_group = customer_group
	cust.territory = territory
	if frappe.db.has_column("Customer", "gst_category"):
		cust.gst_category = "Unregistered"
	cust.flags.ignore_permissions = True
	cust.insert(ignore_permissions=True)
	cust.db_set(CUSTOMER_FLAG, 1, update_modified=False)
	return cust.name


def ensure_approver_role():
	if not frappe.db.exists("Role", APPROVER_ROLE):
		r = frappe.new_doc("Role")
		r.role_name = APPROVER_ROLE
		r.desk_access = 1
		r.insert(ignore_permissions=True)


def ensure_bulk_workflow():
	"""Add the bulk pieces to the existing Sales Order Workflow — ADD ONLY, never a rebuild.

	setup_sales_order_workflow(force=True) empties and re-creates every state and transition, which would
	wipe the rows other patches added once on live (e.g. sales_team_approved_state_edit /
	sales_team_approved_all_edit add Approved-state edit roles the rebuild does not re-create). So here:
	  - the "Bulk Approve" Draft → Approved transition, one row per allowed role, if missing;
	  - the "not a bulk order" condition on Draft → Submit for Merchandiser Approval, only where that row
	    has no condition yet (a normal order — flag 0 / NULL — still matches, so it is unchanged).
	Every other state / transition is left exactly as it is. Saves only when something was added."""
	if not frappe.db.exists("Workflow", "Sales Order Workflow"):
		return   # a fresh site builds the whole workflow (bulk rows included) in setup_sales_order_workflow
	if not frappe.db.exists("Workflow Action Master", APPROVE_ACTION):
		frappe.get_doc({"doctype": "Workflow Action Master",
		                "workflow_action_name": APPROVE_ACTION}).insert(ignore_permissions=True)
	wf = frappe.get_doc("Workflow", "Sales Order Workflow")
	if not any(s.state == "Approved" for s in wf.states):
		return
	changed = False
	have = {(t.state, t.action, t.allowed) for t in wf.transitions}
	for role in ("System Manager", "Super Admin", APPROVER_ROLE):
		if ("Draft", APPROVE_ACTION, role) in have or not frappe.db.exists("Role", role):
			continue
		wf.append("transitions", {
			"state": "Draft", "action": APPROVE_ACTION, "next_state": "Approved", "allowed": role,
			"condition": f"doc.{SO_FLAG} == 1", "allow_self_approval": 1,
		})
		changed = True
	for t in wf.transitions:
		if t.state == "Draft" and t.action == "Submit for Merchandiser Approval" and not (t.condition or "").strip():
			t.condition = f"doc.{SO_FLAG} != 1"
			changed = True
	if changed:
		wf.flags.ignore_permissions = True
		wf.save()
		frappe.clear_cache(doctype="Sales Order")


def setup(*args, **kwargs):
	"""after_migrate — idempotent and additive. Creates the bulk fields (Customer "Bulk Production Customer",
	Sales Order bulk flag / produce mode), the approver role, adds the Bulk Approve transitions and syncs the
	approver role. The internal "Bulk Production (Stock)" customer is NOT created here — get_bulk_meta /
	create_bulk_so create it on first use (ensure_bulk_customer)."""
	setup_fields()
	ensure_approver_role()
	ensure_bulk_workflow()
	sync_approver_role()


# --------------------------------------------------------------------------
# Flag helpers
# --------------------------------------------------------------------------

def set_bulk_flag(doc, method=None):
	"""before_validate on Sales Order: mirror the customer's bulk flag. Always 0 for a real customer, and
	nothing reads it there, so an ordinary order is untouched."""
	if doc.doctype != "Sales Order":
		return
	is_bulk = bool(doc.customer and frappe.db.get_value("Customer", doc.customer, CUSTOMER_FLAG))
	doc.set(SO_FLAG, 1 if is_bulk else 0)


def is_bulk_order(order):
	if isinstance(order, str):
		return bool(frappe.db.get_value("Sales Order", order, SO_FLAG))
	val = order.get(SO_FLAG) if hasattr(order, "get") else getattr(order, SO_FLAG, None)
	return bool(val)


def can_mark_bulk_customer(user=None):
	"""Only Admin (Administrator / System Manager / Super Admin / Admin) or a Production Manager may mark a
	customer as a Bulk Production Customer — same gate as creating a Material Receipt by hand."""
	from erp_dacsinc_custom.order_flow_permissions import is_admin
	user = user or frappe.session.user
	return is_admin(user) or "Production Manager" in frappe.get_roles(user)


def guard_bulk_customer_flag(doc, method=None):
	"""Customer validate: only Admin / Production Manager may turn ON the Bulk Production Customer flag. There
	can be many such customers. Clearing the flag, or any other change, is unrestricted. Backend saves
	(ignore_permissions — e.g. ensure_bulk_customer) are exempt."""
	if doc.doctype != "Customer" or getattr(doc.flags, "ignore_permissions", False):
		return
	if not cint(doc.get(CUSTOMER_FLAG)):
		return
	before = 0 if doc.is_new() else cint(frappe.db.get_value("Customer", doc.name, CUSTOMER_FLAG))
	if before:
		return   # already a bulk customer — not a new mark
	if not can_mark_bulk_customer():
		frappe.throw(_("Only Admin and Production Manager can mark a customer as a Bulk Production Customer."),
		             title=_("Not allowed"))


# --------------------------------------------------------------------------
# No sales-side documents for a bulk / make-to-stock order
# --------------------------------------------------------------------------

# Where each sales document records the Sales Order it is raised against.
_SO_LINK_FIELD = {
	"Pick List": ("locations", "sales_order"),
	"Delivery Note": ("items", "against_sales_order"),
	"Sales Invoice": ("items", "sales_order"),
}


def guard_no_sales_docs_for_bulk(doc, method=None):
	"""validate on Pick List / Delivery Note / Sales Invoice: a bulk / make-to-stock order is produced into
	stock — never picked, delivered or invoiced. Refuse any such document raised against a bulk order. The
	buttons are already hidden on the form; this is the server-side backstop. Gated on the bulk flag via a
	single query, so every ordinary document is untouched (no bulk line → returns at once)."""
	table, field = _SO_LINK_FIELD.get(doc.doctype, (None, None))
	if not table:
		return
	so_names = {r.get(field) for r in (doc.get(table) or []) if r.get(field)}
	if not so_names:
		return
	bulk = frappe.get_all("Sales Order", filters={"name": ("in", list(so_names)), SO_FLAG: 1}, pluck="name")
	if not bulk:
		return
	verb = {"Pick List": _("picked"), "Delivery Note": _("delivered"),
	        "Sales Invoice": _("invoiced")}.get(doc.doctype, _("used here"))
	frappe.throw(
		_("{0} is a Bulk / Make-to-Stock Production order — it is produced into stock and cannot be {1}. "
		  "Use Transfer Stock on the Bulk Production dashboard to move the produced goods.")
		.format(", ".join(sorted(bulk)), verb),
		title=_("Bulk Production Order"))


# --------------------------------------------------------------------------
# "This belongs to a bulk order" — a flag shown on every related document / row
# --------------------------------------------------------------------------

def bulk_so_names(names):
	"""Of the given Sales Order names, which are bulk orders (set). One cheap query, empty-safe."""
	names = [n for n in set(names) if n]
	if not names:
		return set()
	return set(frappe.get_all("Sales Order", filters={"name": ("in", names), SO_FLAG: 1}, pluck="name"))


@frappe.whitelist()
def all_bulk_so_names():
	"""Every bulk / make-to-stock Sales Order name — the dashboard uses this set to flag and filter the rows
	(MR / PO / PR / SCO / SO) that belong to a bulk order, without changing any of the per-tab queries."""
	return frappe.get_all("Sales Order", filters={SO_FLAG: 1}, pluck="name")


def _so_of_pos(pos):
	"""Sales Orders linked on the lines of these Purchase Orders."""
	pos = [p for p in pos if p]
	if not pos:
		return set()
	return {r.sales_order for r in frappe.get_all("Purchase Order Item",
	        filters={"parent": ("in", pos)}, fields=["sales_order"]) if r.sales_order}


def _so_names_for_doc(doctype, name):
	"""The Sales Order(s) a document traces back to — direct line links, or via its Purchase Order.
	Only fields ERPNext really has: Purchase Invoice Item and the Subcontracting Receipt header carry no
	sales_order / purchase_order, so those go through their lines' Purchase Order / Receipt / SCO."""
	if doctype == "Material Request":
		rows = frappe.get_all("Material Request Item", filters={"parent": name}, fields=["sales_order"])
		return {r.sales_order for r in rows if r.sales_order}
	if doctype == "Purchase Order":
		rows = frappe.get_all("Purchase Order Item", filters={"parent": name}, fields=["sales_order"])
		return {r.sales_order for r in rows if r.sales_order}
	if doctype == "Purchase Invoice":
		rows = frappe.get_all("Purchase Invoice Item", filters={"parent": name},
		                      fields=["purchase_order", "purchase_receipt"])
		so = _so_of_pos({r.purchase_order for r in rows})
		for pr in {r.purchase_receipt for r in rows if r.purchase_receipt}:
			so |= _so_names_for_doc("Purchase Receipt", pr)
		return so
	if doctype == "Delivery Note":
		rows = frappe.get_all("Delivery Note Item", filters={"parent": name}, fields=["against_sales_order"])
		return {r.against_sales_order for r in rows if r.against_sales_order}
	if doctype == "Sales Invoice":
		rows = frappe.get_all("Sales Invoice Item", filters={"parent": name}, fields=["sales_order"])
		return {r.sales_order for r in rows if r.sales_order}
	if doctype == "Purchase Receipt":
		rows = frappe.get_all("Purchase Receipt Item", filters={"parent": name}, fields=["sales_order", "purchase_order"])
		so = {r.sales_order for r in rows if r.sales_order}
		return so | _so_of_pos({r.purchase_order for r in rows})
	if doctype == "Subcontracting Order":
		return _so_of_pos([frappe.db.get_value(doctype, name, "purchase_order")])
	if doctype == "Subcontracting Receipt":
		rows = frappe.get_all("Subcontracting Receipt Item", filters={"parent": name},
		                      fields=["purchase_order", "subcontracting_order"])
		pos = {r.purchase_order for r in rows if r.purchase_order}
		for sco in {r.subcontracting_order for r in rows if r.subcontracting_order}:
			pos.add(frappe.db.get_value("Subcontracting Order", sco, "purchase_order"))
		return _so_of_pos(pos)
	return set()


@frappe.whitelist()
def doc_is_bulk(doctype, name):
	"""True if a document belongs to a bulk / make-to-stock order — used by the shared form banner. A Sales
	Order reads its own flag; every other document traces back to its Sales Order(s)."""
	if not name:
		return False
	if doctype == "Sales Order":
		return bool(frappe.db.get_value("Sales Order", name, SO_FLAG))
	return bool(bulk_so_names(_so_names_for_doc(doctype, name)))


# --------------------------------------------------------------------------
# Approval — Admin Settings › Bulk Production Approval ↔ Bulk Order Approver role
# --------------------------------------------------------------------------

def get_bulk_approvers():
	try:
		settings = frappe.get_cached_doc("Admin Settings")
		return [d.user for d in (settings.get(APPROVER_LIST_FIELD) or []) if d.user]
	except Exception:
		return []


def user_can_approve(user=None):
	user = user or frappe.session.user
	return (user in get_bulk_approvers() or "System Manager" in frappe.get_roles(user) or user == "Administrator")


@frappe.whitelist()
def can_approve():
	return 1 if user_can_approve() else 0


def sync_approver_role(doc=None, method=None):
	"""Keep the Bulk Order Approver role assigned to exactly the Admin Settings › Bulk Production Approval
	users (same bridge mechanism, and Role-Profile caveat, as the Sales Order Final Approver sync)."""
	if not frappe.db.exists("Role", APPROVER_ROLE):
		return
	frappe.clear_document_cache("Admin Settings", "Admin Settings")
	wanted = {u for u in get_bulk_approvers() if frappe.db.exists("User", u)}
	has_role = set(frappe.get_all("Has Role", filters={"role": APPROVER_ROLE, "parenttype": "User"}, pluck="parent"))
	changed = False
	for user in wanted - has_role:
		u = frappe.get_doc("User", user)
		if u.role_profile_name:
			continue   # User.validate repopulates roles from the profile — a human decision, skip
		u.add_roles(APPROVER_ROLE)
		changed = True
	for user in has_role - wanted:
		frappe.db.delete("Has Role", {"role": APPROVER_ROLE, "parent": user, "parenttype": "User"})
		changed = True
	if changed:
		frappe.db.commit()
		frappe.clear_cache()


@frappe.whitelist()
def approve_bulk_so(sales_orders):
	"""One-step approval for bulk orders (Draft → Approved via the Bulk Approve transition). No merchandiser
	step, no GST / address check — the customer is the internal bulk one."""
	from erp_dacsinc_custom.order_flow_api import _guard, add_custom_workflow_comment
	_guard()
	if isinstance(sales_orders, str):
		try:
			sales_orders = frappe.parse_json(sales_orders)
		except Exception:
			pass
	if not isinstance(sales_orders, (list, tuple)):
		sales_orders = [sales_orders]
	if not user_can_approve():
		frappe.throw(_("You are not authorised to approve Bulk Orders. Ask an approver listed in "
		               "Admin Settings › Bulk Production Approval."))
	for name in sales_orders:
		doc = frappe.get_doc("Sales Order", name)
		if not is_bulk_order(doc):
			frappe.throw(_("{0} is not a Bulk Order.").format(name))
		if doc.docstatus == 1:
			continue
		frappe.model.workflow.apply_workflow(doc, APPROVE_ACTION)
		add_custom_workflow_comment(doc.doctype, doc.name, "Bulk Order Approved")


# --------------------------------------------------------------------------
# Creation — a flagged Sales Order
# --------------------------------------------------------------------------

@frappe.whitelist()
def create_bulk_so(items, order_category="School", delivery_date=None, approve=0, target_warehouse=None,
                   customer=None, produce_mode="full"):
	"""Create a bulk make-to-stock Sales Order against a Bulk Production customer. `items` is a JSON list of
	{item_code, qty, [bom]}; a default active BOM (or the chosen one) is attached so the item is produced via
	Subcontract PO, else it is a plain line bought via MR. Produced into `target_warehouse` (default VV Puram).
	`customer` lets the caller pick among several bulk customers; defaults to the first / internal one."""
	from erp_dacsinc_custom.order_flow_api import _guard
	_guard()
	if isinstance(items, str):
		items = frappe.parse_json(items)
	items = [i for i in (items or []) if i.get("item_code") and flt(i.get("qty")) > 0]
	if not items:
		frappe.throw(_("Add at least one item with a quantity."))
	if customer:
		if not frappe.db.get_value("Customer", customer, CUSTOMER_FLAG):
			frappe.throw(_("{0} is not a Bulk Production Customer.").format(customer))
		cust = customer
	else:
		cust = ensure_bulk_customer()
	due = delivery_date or add_days(nowdate(), 30)
	warehouse = target_warehouse if (target_warehouse and frappe.db.exists("Warehouse", target_warehouse)) else BULK_WAREHOUSE
	has_wh = bool(frappe.db.exists("Warehouse", warehouse))

	so = frappe.new_doc("Sales Order")
	so.customer = cust
	so.transaction_date = nowdate()
	so.delivery_date = due
	so.custom_order_category = order_category or "School"
	so.custom_bulk_produce_mode = "Only Shortfall" if produce_mode == "shortfall" else "Full"
	if has_wh:
		so.set_warehouse = warehouse
	for it in items:
		row = {"item_code": it["item_code"], "qty": flt(it["qty"]), "delivery_date": due}
		if has_wh:
			row["warehouse"] = warehouse
		bom = it.get("bom") or frappe.db.get_value(
			"BOM", {"item": it["item_code"], "is_default": 1, "is_active": 1, "docstatus": 1}, "name")
		if bom:
			row["bom_no"] = bom
		so.append("items", row)
	so.insert()
	so.add_comment("Comment", _("Bulk / make-to-stock order — produced into stock, not delivered or billed."))
	if cint(approve):
		approve_bulk_so([so.name])
	return {"name": so.name, "docstatus": frappe.db.get_value("Sales Order", so.name, "docstatus")}


@frappe.whitelist()
def set_produce_mode(sales_order, mode):
	"""Persist the Full / Only Shortfall produce mode on the bulk order so the basis is stable across reloads.
	The UI only calls this before production has started (it locks the toggle afterwards)."""
	from erp_dacsinc_custom.order_flow_api import _guard
	_guard()
	if not is_bulk_order(sales_order):
		frappe.throw(_("{0} is not a Bulk Order.").format(sales_order))
	label = "Only Shortfall" if mode == "shortfall" else "Full"
	frappe.db.set_value("Sales Order", sales_order, "custom_bulk_produce_mode", label, update_modified=False)
	return {"mode": label}


@frappe.whitelist()
def make_item_mr(sales_order, item_code):
	"""Material Request to buy one non-BOM finished good of a bulk order (its remaining produce qty). Returns
	the new MR name. BOM items are made, not bought — use Request Raw Material for those."""
	from erp_dacsinc_custom.order_flow_api import _guard
	from erp_dacsinc_custom.custom_script import create_material_request_custom
	_guard()
	so = frappe.get_doc("Sales Order", sales_order)
	row = next((i for i in so.items if (i.item_code or "").strip() == (item_code or "").strip()), None)
	if not row:
		frappe.throw(_("{0} is not on {1}.").format(item_code, sales_order))
	prod_map, oo_map = _production_by_item(sales_order)
	req = flt(row.qty)
	qty = max(0.0, req - min(req, flt(prod_map.get(item_code, 0))) - flt(oo_map.get(item_code, 0)))
	if qty <= 0.001:
		frappe.throw(_("Nothing to request for {0} — it is already covered.").format(item_code))
	items = [{"item_code": item_code, "qty": qty, "warehouse": row.warehouse or so.set_warehouse or BULK_WAREHOUSE,
	          "uom": row.uom or row.stock_uom, "sales_order_item": row.name}]
	return create_material_request_custom(items, so.company, sales_order)


@frappe.whitelist()
def make_all_rm_mr(sales_order):
	"""One Material Request for the short raw material of EVERY BOM item on a bulk order (the toolbar's
	'Raw Material MR · N'). Aggregates the shortfall per raw material across the order."""
	from erp_dacsinc_custom.order_flow_api import _guard
	from erp_dacsinc_custom.custom_script import create_material_request_custom
	_guard()
	plan = get_bulk_order_plan(sales_order)
	company = frappe.db.get_value("Sales Order", sales_order, "company")
	agg = {}
	for it in plan["items"]:
		if it.get("action") != "request_rm":
			continue
		rm = get_item_rm(sales_order, it["item_code"])
		for r in rm.get("rm", []):
			if flt(r.get("short")) <= 0.0005:
				continue
			e = agg.setdefault(r["rm_code"], {"item_code": r["rm_code"], "qty": 0.0,
			                                  "warehouse": plan["warehouse"], "uom": r.get("uom")})
			e["qty"] += flt(r["short"])
	if not agg:
		frappe.throw(_("No raw material is short on this order."))
	return create_material_request_custom(list(agg.values()), company, sales_order)


@frappe.whitelist()
def get_item_stock(item_code):
	"""Finished-good free stock of an item across every warehouse — for the 'View' pop-up in the Bulk
	Production list (same as the order's Item Plan stock view)."""
	rows = frappe.db.sql("""
		SELECT warehouse, actual_qty
		FROM `tabBin` WHERE item_code = %s AND actual_qty > 0 ORDER BY actual_qty DESC
	""", item_code, as_dict=1)
	out = []
	for r in rows:
		free = _free_stock(item_code, r.warehouse)
		if free > 0.0001:
			out.append({"warehouse": r.warehouse, "free": free})
	return {"item_code": item_code, "rows": out}


@frappe.whitelist()
def get_item_rm(sales_order, item_code):
	"""Raw-material breakdown for a BOM item on a bulk order — each RM's qty-per-unit, what the remaining
	produce qty needs, what is free in stock and what is short. Mirrors the form's RM table; lazy-loaded when
	a BOM row is expanded in the Bulk Production list."""
	so = frappe.get_doc("Sales Order", sales_order)
	so.check_permission("read")
	row = next((i for i in so.items if (i.item_code or "").strip() == (item_code or "").strip()), None)
	if not row or not row.bom_no:
		return {"is_bom": False, "rm": []}
	prod_map, oo_map = _production_by_item(sales_order)
	req = flt(row.qty)
	wh = row.warehouse or so.set_warehouse or BULK_WAREHOUSE
	if so.get("custom_bulk_produce_mode") == "Only Shortfall":
		produce = max(0.0, req - _free_stock(item_code, wh) - flt(oo_map.get(item_code, 0)))
	else:
		produce = max(0.0, req - min(req, flt(prod_map.get(item_code, 0))) - flt(oo_map.get(item_code, 0)))
	bom_qty = flt(frappe.db.get_value("BOM", row.bom_no, "quantity")) or 1.0
	rm = []
	for bi in frappe.db.sql("""SELECT item_code, item_name, uom, stock_qty FROM `tabBOM Item`
			WHERE parent = %s ORDER BY idx""", row.bom_no, as_dict=1):
		per_fg = flt(bi.stock_qty) / bom_qty
		needed = per_fg * produce
		avail = _free_stock(bi.item_code, BULK_WAREHOUSE)
		rm.append({"rm_code": bi.item_code, "rm_name": bi.item_name or bi.item_code, "uom": bi.uom,
		           "per_fg": per_fg, "required": needed, "available": avail, "short": max(0.0, needed - avail)})
	return {"is_bom": True, "bom_no": row.bom_no, "produce": produce, "rm": rm,
	        "item_name": row.item_name or item_code, "uom": row.uom or row.stock_uom,
	        "short_count": sum(1 for r in rm if r["short"] > 0.0005),
	        "company": so.company, "warehouse": BULK_WAREHOUSE}


@frappe.whitelist()
def get_bulk_meta():
	customers = frappe.get_all("Customer", filters={CUSTOMER_FLAG: 1, "disabled": 0},
	                           fields=["name", "customer_name"], order_by="customer_name")
	default = ensure_bulk_customer()
	if not any(c.name == default for c in customers):
		customers = frappe.get_all("Customer", filters={CUSTOMER_FLAG: 1},
		                           fields=["name", "customer_name"], order_by="customer_name")
	return {"customer": default,
	        "customers": customers,
	        "warehouse": BULK_WAREHOUSE if frappe.db.exists("Warehouse", BULK_WAREHOUSE) else "",
	        "can_approve": user_can_approve()}


@frappe.whitelist()
def get_item_availability(items, warehouse=None):
	"""For the create prompt: each item's default active BOM (so BOM items go via Subcontract PO) and its
	free stock in the produce-into warehouse."""
	if isinstance(items, str):
		items = frappe.parse_json(items)
	warehouse = warehouse or BULK_WAREHOUSE
	out = {}
	for code in (items or []):
		if not code or code in out:
			continue
		bom = frappe.db.get_value(
			"BOM", {"item": code, "is_default": 1, "is_active": 1, "docstatus": 1}, "name") or \
			frappe.db.get_value("BOM", {"item": code, "is_active": 1, "docstatus": 1}, "name")
		out[code] = {"bom": bom, "in_stock": _free_stock(code, warehouse)}
	return out


# --------------------------------------------------------------------------
# Per-item enrichment — THE single source of truth for the bulk Item Plan, used by BOTH the order form's
# widget and the Order Flow dashboard so the two render from identical data (one shared code path).
# --------------------------------------------------------------------------

def _rm_requested(rm_codes):
	"""True if any of these raw materials is already on an open Material Request (requested, not yet fully
	ordered) or an open Purchase Order — i.e. 'requested / on the way', not 'needs requesting'."""
	if not rm_codes:
		return False
	codes = tuple(rm_codes)
	mr = frappe.db.sql("""
		SELECT 1 FROM `tabMaterial Request Item` mri JOIN `tabMaterial Request` mr ON mr.name = mri.parent
		WHERE mri.item_code IN %(c)s AND mr.docstatus < 2 AND IFNULL(mri.ordered_qty, 0) < mri.qty LIMIT 1
	""", {"c": codes})
	if mr:
		return True
	po = frappe.db.sql("""
		SELECT 1 FROM `tabPurchase Order Item` poi JOIN `tabPurchase Order` po ON po.name = poi.parent
		WHERE poi.item_code IN %(c)s AND po.docstatus = 1 AND IFNULL(poi.received_qty, 0) < poi.qty LIMIT 1
	""", {"c": codes})
	return bool(po)


def _incoming_docs_by_item(so_name):
	"""Open (not-yet-received) Purchase / Subcontract POs for this order's items — the Incoming detail shown
	like the form: PO, pending qty, supplier, due date, and whether the Subcontracting Order is made yet."""
	rows = frappe.db.sql("""
		SELECT CASE WHEN po.is_subcontracted = 1 THEN poi.fg_item ELSE poi.item_code END AS item,
		       po.name AS po, po.is_subcontracted AS is_sub, po.schedule_date AS due,
		       (CASE WHEN po.is_subcontracted = 1 THEN poi.fg_item_qty ELSE poi.qty END - poi.received_qty) AS pending,
		       sup.supplier_name AS supplier
		FROM `tabPurchase Order Item` poi JOIN `tabPurchase Order` po ON po.name = poi.parent
		LEFT JOIN `tabSupplier` sup ON sup.name = po.supplier
		WHERE po.docstatus = 1 AND poi.sales_order = %(so)s
		  AND (CASE WHEN po.is_subcontracted = 1 THEN poi.fg_item_qty ELSE poi.qty END - poi.received_qty) > 0
	""", {"so": so_name}, as_dict=1)
	sub_pos = list({r.po for r in rows if r.is_sub})
	sco_made = set(frappe.get_all("Subcontracting Order",
		filters={"purchase_order": ["in", sub_pos], "docstatus": ["<", 2]}, pluck="purchase_order")) if sub_pos else set()
	out = {}
	for r in rows:
		out.setdefault(r.item, []).append({
			"po": r.po, "is_sub": bool(r.is_sub), "pending": flt(r.pending),
			"supplier": r.supplier or "", "due": str(r.due) if r.due else "",
			"sco_made": (r.po in sco_made) if r.is_sub else True,
		})
	return out


def _enrich_bulk_items(so_name, items, produce_mode, wh, check_bom):
	"""Fill each SO item with produced / available / incoming / remaining / stage / next-action for the bulk
	Item Plan. `produce_mode` = the order's custom_bulk_produce_mode. Mutates `items` in place."""
	prod_map, oo_map = _production_by_item(so_name)
	inc_map = _incoming_docs_by_item(so_name)
	done_map = _transferred_out(so_name)
	mode_shortfall = (produce_mode == "Only Shortfall")
	for it in items:
		req = flt(it.get("qty"))
		it["produced"] = min(req, flt(prod_map.get(it.get("item_code"), 0)))
		it["transferred"] = flt(done_map.get(it.get("item_code"), 0))
		it["on_order"] = flt(oo_map.get(it.get("item_code"), 0))
		it["available"] = _free_stock(it.get("item_code"), wh)
		it["transferable"] = max(0.0, min(it["available"], max(0.0, it["produced"] - it["transferred"])))
		it["warehouse"] = wh
		it["incoming_docs"] = inc_map.get(it.get("item_code"), [])
		it["other_wh_count"] = frappe.db.count("Bin", {"item_code": it.get("item_code"), "actual_qty": [">", 0],
		                                               "warehouse": ["!=", wh]})
		it["is_bom_item"] = bool(it.get("bom_no"))
		it["rm_short_names"] = []
		# Full = required − produced − on order; Only Shortfall = (required − stock) − on order.
		if mode_shortfall:
			target = max(0.0, req - it["available"])
			remaining = max(0.0, target - it["on_order"])
		else:
			target = req
			remaining = max(0.0, req - it["produced"] - it["on_order"])
		# Available-stock split shown like the form: how much of the free stock was produced FOR THIS order vs
		# general stock.
		it["received_for_so"] = min(it["available"], it["produced"])
		it["general_stock"] = max(0.0, it["available"] - it["received_for_so"])
		it["remaining"] = remaining
		it["rm_short"] = False
		if remaining > 0.001:
			if it["is_bom_item"]:
				# A BOM item is MADE via a Subcontract PO, which needs its raw material physically in stock —
				# so its status advances through the RM stages, same as the Sales Order's own produce flow.
				try:
					ok, _short = check_bom(it.get("bom_no"), remaining, sales_order=so_name)
				except Exception:
					ok, _short = True, []
				if ok:
					it["stage"] = "{0} ({1})".format(_("Ready — Subcontract PO"), _fmt_qty(remaining))
					it["stage_key"], it["action"] = "ready", "subcontract"
				else:
					short_codes = [s.get("item_code") for s in (_short or []) if s.get("item_code")]
					if _rm_requested(short_codes):
						it["stage"], it["stage_key"], it["action"] = _("RM requested — waiting for stock"), "wait", "track"
					else:
						it["rm_short"] = True
						it["rm_short_names"] = short_codes
						it["stage"], it["stage_key"], it["action"] = _("RM Needed"), "blocked", "request_rm"
			else:
				it["stage"] = "{0} ({1})".format(_("To Produce"), _fmt_qty(remaining))
				it["stage_key"], it["action"] = "todo", "po"
		elif it["on_order"] > 0.001:
			it["stage"], it["stage_key"], it["action"] = _("In Production"), "wait", "track"
		elif mode_shortfall and target <= 0.001:
			it["stage"], it["stage_key"] = _("In stock"), "done"
			it["action"] = "transfer" if it["transferable"] > 0.001 else ""
		else:
			it["stage"], it["stage_key"] = _("Produced"), "done"
			it["action"] = "transfer" if it["transferable"] > 0.001 else ""
	return items


@frappe.whitelist()
def get_bulk_order_plan(sales_order):
	"""THE bulk Item Stock & Action Plan for one order — items (enriched) + toolbar counts + mode + meta.
	Both the order form's widget and the dashboard render from this, so they are the same code / same data."""
	from erp_dacsinc_custom.custom_script import check_bom_raw_materials_in_stock
	so = frappe.db.get_value("Sales Order", sales_order,
		["name", "customer", "customer_name", "status", "workflow_state", "docstatus", "set_warehouse",
		 "custom_bulk_produce_mode", "custom_order_category", SO_FLAG], as_dict=True)
	if not so or not so.get(SO_FLAG):
		frappe.throw(_("{0} is not a Bulk Order.").format(sales_order))
	items = frappe.get_all("Sales Order Item", filters={"parent": sales_order},
	                       fields=["item_code", "item_name", "qty", "delivered_qty", "bom_no", "uom", "stock_uom"],
	                       order_by="idx")
	wh = so.set_warehouse or BULK_WAREHOUSE
	_enrich_bulk_items(sales_order, items, so.custom_bulk_produce_mode, wh, check_bom_raw_materials_in_stock)
	return {
		"name": so.name, "customer": so.customer, "customer_name": so.customer_name,
		"status": so.status, "docstatus": so.docstatus, "warehouse": wh,
		"order_category": so.custom_order_category,
		"produce_mode": so.custom_bulk_produce_mode or "Full",
		"can_approve": 1 if user_can_approve() else 0,
		"items": items,
		"po_count": sum(1 for i in items if i.get("action") == "po"),
		"spo_count": sum(1 for i in items if i.get("action") == "subcontract"),
		"rm_count": sum(1 for i in items if i.get("action") == "request_rm"),
		"transfer_count": sum(1 for i in items if i.get("action") == "transfer"),
		"shortfall": sum(flt(i.get("remaining")) for i in items),
	}


# --------------------------------------------------------------------------
# Dashboard list — the flagged Sales Orders
# --------------------------------------------------------------------------

@frappe.whitelist()
def get_bulk_orders(days=120, search=None, scope="open", include_closed=0, **kwargs):
	"""Rows for the Order Flow › Bulk Production tab: the flagged Sales Orders with their stage, produced
	quantity and item summary. Opening one shows the real SO's full Item Stock & Action Plan.

	`include_closed`: also return Closed / Completed orders (flagged `is_closed`) even when `scope` is "open"
	— the tab's own Status filter (Open / Closed / All) picks among them. `total` still counts only the
	rows `scope` asks for, so the Bulk Production count card is unchanged."""
	from erp_dacsinc_custom.custom_script import check_bom_raw_materials_in_stock
	conds = [f"so.`{SO_FLAG}` = 1", "so.docstatus < 2"]
	vals = {}
	if scope == "open" and not cint(include_closed):
		conds.append("so.status NOT IN ('Closed', 'Completed', 'Cancelled')")
	if days:
		conds.append("so.transaction_date >= %(fr)s")
		vals["fr"] = add_days(nowdate(), -int(days))
	if search:
		conds.append("(so.name LIKE %(q)s OR so.custom_order_category LIKE %(q)s)")
		vals["q"] = f"%{search}%"
	orders = frappe.db.sql(f"""
		SELECT so.name, so.customer, so.customer_name, so.transaction_date, so.delivery_date, so.status,
		       so.workflow_state, so.custom_order_category, so.docstatus, so.set_warehouse, so.modified,
		       so.custom_bulk_produce_mode
		FROM `tabSales Order` so
		WHERE {' AND '.join(conds)}
		ORDER BY so.transaction_date DESC, so.modified DESC
		LIMIT 200
	""", vals, as_dict=1)
	can_appr = 1 if user_can_approve() else 0
	rows = []
	for o in orders:
		items = frappe.get_all("Sales Order Item", filters={"parent": o.name},
		                       fields=["item_code", "item_name", "qty", "delivered_qty", "bom_no", "uom", "stock_uom"],
		                       order_by="idx")
		wh = o.set_warehouse or BULK_WAREHOUSE
		_enrich_bulk_items(o.name, items, o.get("custom_bulk_produce_mode"), wh, check_bom_raw_materials_in_stock)
		ordered = sum(flt(i.qty) for i in items)
		received = sum(flt(i.get("produced")) for i in items)
		on_order = sum(flt(i.get("on_order")) for i in items)
		o["items"] = items
		o["item_count"] = len(items)
		o["ordered_qty"] = ordered
		o["received"] = received
		o["on_order"] = on_order
		o["transferable_qty"] = sum(flt(i.get("transferable")) for i in items)
		o["progress"] = round(received / ordered * 100) if ordered else 0
		o["can_approve"] = can_appr
		# Order-level production stage (the Item Plan on the order has the precise per-line picture).
		if o.docstatus == 0:
			stage, key = _("Draft — Awaiting Approval"), "draft"
		elif o.status in ("Closed", "Completed") and not (ordered and received >= ordered - 0.001):
			# Closed by hand before every line was produced (auto-close only fires once fully produced).
			stage, key = _("Closed"), "closed"
		elif ordered and received >= ordered - 0.001:
			stage, key = _("Produced"), "done"
		elif on_order > 0.001:
			stage, key = _("In Production"), "wait"
		elif received > 0.001:
			stage, key = _("Partly Produced"), "wait"
		else:
			stage, key = _("To Produce"), "todo"
		o["stage"] = stage
		o["stage_key"] = key
		o["is_closed"] = 1 if o.status in ("Closed", "Completed") else 0
		rows.append(o)
	in_scope = [o for o in rows if not (scope == "open" and o.is_closed)]
	return {"rows": rows, "total": len(in_scope),
	        "open_count": sum(1 for o in rows if not o.is_closed),
	        "closed_count": sum(1 for o in rows if o.is_closed)}


# --------------------------------------------------------------------------
# Produced-into-stock + auto-close
# --------------------------------------------------------------------------

def _produced(sales_order):
	"""FG received against this SO's own Purchase / Subcontract POs, by item (poi.received_qty is updated by
	both Purchase and Subcontracting Receipts)."""
	out = {}
	for r in frappe.db.sql("""
		SELECT poi.item_code, SUM(poi.received_qty) AS recv
		FROM `tabPurchase Order Item` poi JOIN `tabPurchase Order` po ON po.name = poi.parent
		WHERE po.docstatus = 1 AND poi.sales_order = %(so)s
		GROUP BY poi.item_code
	""", {"so": sales_order}, as_dict=1):
		out[r.item_code] = flt(r.recv)
	return out


def _fmt_qty(q):
	q = flt(q)
	return str(int(q)) if q == int(q) else str(q)


def _production_by_item(sales_order):
	"""Per-item produced (FG received) and still-on-order for this SO's own POs, attributing subcontract
	quantities to the finished-good item (poi.fg_item) rather than the service line."""
	prod, oo = {}, {}
	for r in frappe.db.sql("""
		SELECT CASE WHEN po.is_subcontracted = 1 THEN poi.fg_item ELSE poi.item_code END AS fg,
		       SUM(poi.received_qty) AS recv,
		       SUM(CASE WHEN po.is_subcontracted = 1 THEN poi.fg_item_qty ELSE poi.qty END - poi.received_qty) AS oo
		FROM `tabPurchase Order Item` poi JOIN `tabPurchase Order` po ON po.name = poi.parent
		WHERE po.docstatus = 1 AND poi.sales_order = %(so)s
		GROUP BY CASE WHEN po.is_subcontracted = 1 THEN poi.fg_item ELSE poi.item_code END
	""", {"so": sales_order}, as_dict=1):
		if not r.fg:
			continue
		prod[r.fg] = flt(r.recv)
		oo[r.fg] = max(0.0, flt(r.oo))
	return prod, oo


def _on_order(sales_order):
	"""Open (not-yet-received) FG quantity on this order's own Purchase / Subcontract POs."""
	val = frappe.db.sql("""
		SELECT SUM(CASE WHEN po.is_subcontracted = 1 THEN poi.fg_item_qty ELSE poi.qty END - poi.received_qty)
		FROM `tabPurchase Order Item` poi JOIN `tabPurchase Order` po ON po.name = poi.parent
		WHERE po.docstatus = 1 AND poi.sales_order = %(so)s
		  AND (CASE WHEN po.is_subcontracted = 1 THEN poi.fg_item_qty ELSE poi.qty END - poi.received_qty) > 0
	""", {"so": sales_order})
	return flt(val[0][0]) if val and val[0][0] else 0.0


def _fully_produced(sales_order):
	rows = frappe.db.sql("""
		SELECT soi.name AS soi, soi.item_code, soi.qty,
		       IFNULL((SELECT SUM(poi.received_qty) FROM `tabPurchase Order Item` poi
		               JOIN `tabPurchase Order` po ON po.name = poi.parent
		               WHERE po.docstatus = 1 AND poi.sales_order_item = soi.name), 0) AS recv
		FROM `tabSales Order Item` soi WHERE soi.parent = %(so)s
	""", {"so": sales_order}, as_dict=1)
	any_recv = any(flt(r.recv) > 0 for r in rows)
	return bool(rows) and any_recv and all(flt(r.recv) >= flt(r.qty) - 0.001 for r in rows if flt(r.qty) > 0)


def maybe_autoclose(doc, method=None):
	"""On any Purchase / Subcontracting Receipt submit: Close every open bulk order that is now fully
	produced. Bulk orders are few, so re-checking them all is cheap and link-agnostic. Ordinary receipts
	touch nothing here (no bulk order matches)."""
	for so in frappe.get_all("Sales Order",
			filters={SO_FLAG: 1, "docstatus": 1, "status": ["not in", ["Closed", "Completed", "Cancelled"]]},
			pluck="name"):
		if _fully_produced(so):
			d = frappe.get_doc("Sales Order", so)
			d.update_status("Closed")
			d.add_comment("Comment", _("Bulk Order auto-Closed — every line fully produced into stock."))


def reopen_on_cancel(doc, method=None):
	for so in frappe.get_all("Sales Order", filters={SO_FLAG: 1, "docstatus": 1, "status": "Closed"}, pluck="name"):
		if not _fully_produced(so):
			d = frappe.get_doc("Sales Order", so)
			d.update_status("Draft")
			d.add_comment("Comment", _("Bulk Order re-opened — production is no longer complete."))


# --------------------------------------------------------------------------
# Transfer produced stock to another warehouse
# --------------------------------------------------------------------------

def _free_stock_detail(item_code, warehouse):
	"""Real free stock in `warehouse`: Bin.actual_qty minus stock_hold holds (Pick Lists, embroidery, RM
	earmarks in VV Puram - IND) — never ERPNext's Bin.reserved_qty, which stays set on open Sales Orders."""
	from erp_dacsinc_custom.uniform_transfer_api import _free_stock as _real_free_stock
	return _real_free_stock(item_code, warehouse)


def _free_stock(item_code, warehouse):
	_actual, _held, free, _holds = _free_stock_detail(item_code, warehouse)
	return free


def _bulk_transfer_entries(sales_order):
	"""The submitted Material Transfers this feature raised for a bulk order (custom_creation_source =
	'Bulk Production Transfer', tagged on custom_bulk_sales_order when the field exists, else matched by the
	remark we stamp on every transfer). Returns the Stock Entry names."""
	if not frappe.db.has_column("Stock Entry", "custom_creation_source"):
		return []
	has_tag = frappe.db.has_column("Stock Entry", "custom_bulk_sales_order")
	if has_tag:
		ses = frappe.get_all("Stock Entry", filters={
			"docstatus": 1,
			"custom_creation_source": "Bulk Production Transfer",
			"custom_bulk_sales_order": sales_order,
		}, pluck="name")
		if ses:
			return ses
	return frappe.get_all("Stock Entry", filters={
		"docstatus": 1,
		"custom_creation_source": "Bulk Production Transfer",
		"remarks": ("like", f"%Bulk Order {sales_order} %"),
	}, pluck="name")


def _transferred_out(sales_order):
	"""How much produced stock has already been moved out of a bulk order's warehouse, per item."""
	ses = _bulk_transfer_entries(sales_order)
	if not ses:
		return {}
	out = {}
	for d in frappe.get_all("Stock Entry Detail", filters={"parent": ("in", ses)},
	                        fields=["item_code", "qty"]):
		out[d.item_code] = out.get(d.item_code, 0.0) + flt(d.qty)
	return out


@frappe.whitelist()
def get_transfers(sales_order):
	"""The full 'what was transferred' history for a bulk order: every Material Transfer, newest first, with
	its items, quantities, destination and date — shown under the transfer prompt and the Item Plan."""
	ses = _bulk_transfer_entries(sales_order)
	if not ses:
		return []
	heads = {h.name: h for h in frappe.get_all("Stock Entry", filters={"name": ("in", ses)},
	         fields=["name", "posting_date", "posting_time"])}
	by_se = {}
	for d in frappe.get_all("Stock Entry Detail", filters={"parent": ("in", ses)},
	                        fields=["parent", "item_code", "item_name", "qty", "s_warehouse", "t_warehouse"]):
		by_se.setdefault(d.parent, []).append(d)
	out = []
	for se, items in by_se.items():
		h = heads.get(se) or frappe._dict()
		out.append({
			"stock_entry": se,
			"posting_date": str(h.get("posting_date") or ""),
			"posting_time": str(h.get("posting_time") or ""),
			"from_warehouse": items[0].s_warehouse if items else None,
			"to_warehouse": items[0].t_warehouse if items else None,
			"total_qty": sum(flt(i.qty) for i in items),
			"items": [{"item_code": i.item_code, "item_name": i.item_name or i.item_code, "qty": flt(i.qty)}
			          for i in items],
		})
	out.sort(key=lambda r: (r["posting_date"], r["posting_time"]), reverse=True)
	return out


def _transferred_detail(sales_order):
	"""Per-item transfer entries: {item_code: [{stock_entry, qty}, …]} — which Stock Entry moved how much."""
	ses = _bulk_transfer_entries(sales_order)
	if not ses:
		return {}
	out = {}
	for d in frappe.get_all("Stock Entry Detail", filters={"parent": ("in", ses)},
	                        fields=["parent", "item_code", "qty"], order_by="parent desc"):
		out.setdefault(d.item_code, []).append({"stock_entry": d.parent, "qty": flt(d.qty)})
	return out


def _grouped_transfer_lines(so):
	"""One entry per (item_code, source_warehouse) on `so.items`, preserving order."""
	groups = {}
	for row in so.items:
		src = row.warehouse or so.set_warehouse or BULK_WAREHOUSE
		key = (row.item_code, src)
		if key not in groups:
			groups[key] = {
				"item_code": row.item_code,
				"item_name": row.item_name or row.item_code,
				"qty": 0.0,
				"uom": row.uom or row.stock_uom,
				"warehouse": src,
			}
		groups[key]["qty"] += flt(row.qty)
	return list(groups.values())


def _transfer_status_rows(so):
	"""Per-(item_code, source_warehouse) transfer status for `so`, capped strictly to what was produced for
	this order (not yet transferred) and is free in stock — never unrelated general available stock."""
	done = _transferred_out(so.name)
	detail = _transferred_detail(so.name)
	produced, _oo = _production_by_item(so.name)
	rem_moved = {k: flt(v) for k, v in done.items()}
	out = []
	for row in _grouped_transfer_lines(so):
		ic, src = row["item_code"], row["warehouse"]
		actual, held, free, holds = _free_stock_detail(ic, src)
		prod = flt(produced.get(ic, 0.0))
		entitled = min(flt(row["qty"]), prod)
		used_moved = min(entitled, rem_moved.get(ic, 0.0))
		rem_moved[ic] = max(0.0, rem_moved.get(ic, 0.0) - used_moved)
		remaining = max(0.0, entitled - used_moved)
		max_tx = max(0.0, min(free, remaining))
		entries = detail.get(ic, [])
		out.append({
			"item_code": ic, "item_name": row["item_name"],
			"qty": flt(row["qty"]), "uom": row["uom"], "warehouse": src,
			"actual": actual, "held": held, "holds": holds,
			"free": free, "transferred": flt(done.get(ic, 0.0)), "produced": prod,
			"remaining": remaining, "max_transferable": max_tx, "suggest": max_tx,
			"transfer_count": len(entries), "entries": entries,
		})
	return out


@frappe.whitelist()
def get_transfer_status(sales_order):
	so = frappe.get_doc("Sales Order", sales_order)
	return {"items": _transfer_status_rows(so), "source_warehouse": so.set_warehouse or BULK_WAREHOUSE}


@frappe.whitelist()
def transfer_stock(sales_order, to_warehouse, item_code=None, items=None):
	"""Move produced stock out of the order's warehouse to another warehouse (a Material Transfer). Each line is
	clamped to both the order's remaining required quantity and the free stock on hand. `items` (JSON list of
	{item_code, qty}) moves exactly the chosen items/quantities; otherwise one `item_code`, or every item."""
	so = frappe.get_doc("Sales Order", sales_order)
	if not to_warehouse or not frappe.db.exists("Warehouse", to_warehouse):
		frappe.throw(_("Pick a destination warehouse."))
	chosen = {}
	if items:
		if isinstance(items, str):
			items = frappe.parse_json(items)
		for sel in (items or []):
			ic = sel.get("item_code")
			if ic:
				chosen[ic] = chosen.get(ic, 0.0) + flt(sel.get("qty"))
	lines, moved = [], []
	for row in _transfer_status_rows(so):
		ic, src = row["item_code"], row["warehouse"]
		if item_code and ic != item_code:
			continue
		if chosen and ic not in chosen:
			continue
		if src == to_warehouse:
			continue
		max_tx = flt(row["max_transferable"])
		want = chosen.get(ic, max_tx) if chosen else max_tx
		take = min(max_tx, want) if want > 0 else 0.0
		if take <= 0.0001:
			continue
		lines.append({"item_code": ic, "qty": take, "s_warehouse": src, "t_warehouse": to_warehouse})
		moved.append({"item": ic, "qty": take})
	if not lines:
		frappe.throw(_("Nothing to transfer — no remaining required free stock in the order's warehouse."))
	se = frappe.new_doc("Stock Entry")
	se.stock_entry_type = "Material Transfer"
	se.company = (frappe.db.get_value("Warehouse", lines[0]["s_warehouse"], "company")
	              or frappe.defaults.get_global_default("company"))
	if frappe.db.has_column("Stock Entry", "custom_system_generated"):
		se.custom_system_generated = 1
	if frappe.db.has_column("Stock Entry", "custom_creation_source"):
		se.custom_creation_source = "Bulk Production Transfer"
	if frappe.db.has_column("Stock Entry", "custom_bulk_sales_order"):
		se.custom_bulk_sales_order = sales_order
	se.remarks = _("Bulk Order {0} — transfer to {1}").format(sales_order, to_warehouse)
	for ln in lines:
		se.append("items", ln)
	se.flags.ignore_permissions = True
	se.insert(ignore_permissions=True)
	se.submit()
	se.add_comment("Comment", _("Bulk Order {0} — transfer to {1}").format(sales_order, to_warehouse))
	return {"stock_entry": se.name, "transferred": moved}
