"""Limited item view: what store logins may know about an item (docs/pos-item-view.md).

Roles in Admin Settings › POS › Limited Item View (POS Store Manager, POS User) see an item's selling side and their own
store's stock: never cost, buying price, suppliers, accounts, BOM, or stock of HO and the other stores. A second role
doesn't lift it; only POS Admin and the admins (order_flow_permissions.is_admin) are free of it. Empty list = nobody.

No role permission is changed. Everything here first asks `is_limited()` and does nothing for anyone else:
- before_request: cost fields can't be asked for, filtered or sorted by; Item can't be exported as "all fields";
- after_request: every JSON answer is cleaned — cost keys go wherever they are, an Item keeps only ITEM_KEEP;
- Bin / Stock Ledger Entry: their stores' warehouses only; Item Price: no buying prices; Item: no print / mail;
- stock look-ups for another warehouse answer nothing (STOCK_OF);
- reports: cost columns are dropped (pos_report_scope.py calls drop_cost_columns).
The Item form and lists hide the rest (public/js/pos_item_view.js) so no empty boxes are left.
"""

import json
import re

import frappe
from frappe import _
from frappe.utils import flt

ROLES_FIELD = "pos_limited_item_roles"
DEFAULT_ROLES = ("POS Store Manager", "POS User")

# cost, in any document, list or answer
COST = {
	"valuation_rate", "last_purchase_rate", "last_purchase_date", "incoming_rate", "outgoing_rate", "basic_rate", "basic_amount",
	"stock_value", "stock_value_difference", "stock_queue", "gross_profit", "total_incoming_value", "total_outgoing_value",
	"value_difference", "additional_cost", "landed_cost_voucher_amount", "custom_standard_buying_price", "standard_buying_price",
	"buying_price", "buying_rate", "purchase_rate", "avg_rate", "total_amount_cost", "bom_cost", "raw_material_cost", "operating_cost",
	"in_value", "out_value", "opening_val", "in_val", "out_val", "bal_val", "opening_value", "closing_value", "balance_value",
	"val_rate", "stock_and_account_value", "account_value", "cost_value", "stock_valuation", "valuation",
}
COST_WORD = re.compile(r"(?<![a-z0-9_])(" + "|".join(sorted(COST, key=len, reverse=True)) + r")(?![a-z0-9_])", re.I)
# report columns are often only labelled
COST_LABEL = re.compile(r"valuation|incoming rate|outgoing rate|buying|purchase rate|cost|gross profit|stock value|\bvalue\b|avg.*rate", re.I)

# an Item, for them
ITEM_KEEP = {
	"doctype", "name", "docstatus", "idx", "owner", "creation", "modified", "modified_by", "item_code", "item_name", "item_group", "brand",
	"description", "image", "stock_uom", "sales_uom", "uoms", "disabled", "gst_hsn_code", "custom_tax_rate", "custom_barcode", "barcodes",
	"custom_pos_price", "custom_item_type", "custom_product_category", "variant_of", "has_variants", "attributes", "is_stock_item",
	"is_sales_item", "has_batch_no", "has_serial_no", "is_fixed_asset", "max_discount", "taxes", "_user_tags", "_comments", "_assign",
	"_liked_by", "_seen",
}

# look-ups that give a warehouse's stock (or a cost) as the answer: command → the argument naming the warehouse
STOCK_OF = {
	"erpnext.stock.utils.get_stock_balance": "warehouse", "erpnext.stock.utils.get_latest_stock_qty": "warehouse",
	"erpnext.stock.get_item_details.get_bin_details": "warehouse", "erpnext.stock.get_item_details.get_projected_qty": "warehouse",
	"erpnext.accounts.doctype.pos_invoice.pos_invoice.get_stock_availability": "warehouse",
	"erpnext.stock.doctype.stock_reconciliation.stock_reconciliation.get_stock_balance_for": "warehouse",
	"erpnext.stock.doctype.quick_stock_balance.quick_stock_balance.get_stock_item_details": "warehouse",
	"erp_dacsinc_custom.uniform_transfer_api.get_item_stock_details": "warehouse", "erp_dacsinc_custom.kit_api.get_item_stock": "warehouse",
}
# answers that are a cost, a BOM or the whole company's stock: they come back empty
EMPTY = {
	"erpnext.stock.utils.get_incoming_rate", "erpnext.stock.get_item_details.get_valuation_rate",
	"erp_dacsinc_custom.custom_script.get_bom_data_for_item", "erp_dacsinc_custom.custom_script.get_custom_bom_data",
	"erp_dacsinc_custom.custom_script.get_item_stock_details", "erp_dacsinc_custom.custom_script.get_incoming_stock_details",
	"erp_dacsinc_custom.custom_script.get_item_stock_details_bulk", "erp_dacsinc_custom.custom_script.get_material_request_stock_html",
	"erp_dacsinc_custom.custom_script.get_stock_for_calculated_raw_materials", "erp_dacsinc_custom.bulk_order.get_item_stock",
	"erp_dacsinc_custom.purchase_order_custom.get_stock_for_calculated_raw_materials",
	"erpnext.stock.dashboard.warehouse_capacity_dashboard.get_data",
}
QTY = ("actual_qty", "projected_qty", "reserved_qty", "ordered_qty", "company_total_stock")


# ------------------------------------------------------------------ who
def limited_roles():
	return {d.role for d in (frappe.get_cached_doc("Admin Settings").get(ROLES_FIELD) or []) if d.role}


def is_limited(user=None):
	from erp_dacsinc_custom.order_flow_permissions import is_admin

	user = user or frappe.session.user
	if user in ("Administrator", "Guest", None):
		return False
	cache = getattr(frappe.local, "pos_limited_view", None)
	if cache is None:
		cache = frappe.local.pos_limited_view = {}
	if user not in cache:
		roles = set(frappe.get_roles(user))
		cache[user] = bool(roles & limited_roles()) and "POS Admin" not in roles and not is_admin(user)
	return cache[user]


def own_warehouses(user=None):
	from erp_dacsinc_custom.pos_scope import _user_stores, store_warehouses

	return set(store_warehouses(_user_stores(user or frappe.session.user)))


def set_default_roles():
	"""Patch, once."""
	if limited_roles():
		return
	for idx, role in enumerate([r for r in DEFAULT_ROLES if frappe.db.exists("Role", r)], 1):
		frappe.get_doc({"doctype": "Order Flow Tab Role", "parent": "Admin Settings", "parenttype": "Admin Settings",
						"parentfield": ROLES_FIELD, "idx": idx, "role": role}).insert(ignore_permissions=True)
	frappe.clear_document_cache("Admin Settings", "Admin Settings")


def extend_bootinfo(bootinfo):
	bootinfo.pos_limited_item_view = is_limited()


# ------------------------------------------------------------------ what may be asked
def _command():
	path = getattr(getattr(frappe.local, "request", None), "path", "") or ""
	return frappe.local.form_dict.get("cmd") or (path.split("/api/method/", 1)[1].strip("/") if "/api/method/" in path else "")


def before_request():
	fd = getattr(frappe.local, "form_dict", None)
	if not fd or not is_limited():
		return
	_no_print(fd)
	for key in ("fields", "fieldname"):
		value = fd.get(key)
		if not value:
			continue
		parsed = frappe.parse_json(value) if isinstance(value, str) and value.strip()[:1] in "[{" else value
		many = isinstance(parsed, list)
		keep = [f for f in (parsed if many else str(parsed).split(",")) if not COST_WORD.search(json.dumps(f, default=str))]
		if len(keep) != len(parsed if many else str(parsed).split(",")):
			keep = keep or ["name"]
			fd[key] = (json.dumps(keep) if isinstance(value, str) else keep) if many else ",".join(keep)
		if _command().endswith("export_query") and any("*" in str(f) for f in keep):
			frappe.throw(_("Choose the columns to export."), frappe.PermissionError)
	for key in ("filters", "or_filters", "order_by", "group_by"):  # a filter would answer "is the cost above 100?"
		if fd.get(key) and COST_WORD.search(fd[key] if isinstance(fd[key], str) else json.dumps(fd[key], default=str)):
			frappe.throw(_("You can't search or sort by cost."), frappe.PermissionError, title=_("Not allowed"))


NO_PRINT = {"Item", "Item Price", "Bin", "Stock Ledger Entry"}


def _no_print(fd):
	"""A print is a page, not an answer that can be cleaned: none of these. (Frappe lets anyone who can read print.)"""
	path = getattr(getattr(frappe.local, "request", None), "path", "") or ""
	what = path + " " + _command()
	if re.search(r"printview|print_format|download_(multi_)?pdf|weasyprint|communication\.email\.make", what) and any(
			d in NO_PRINT for d in [fd.get("doctype")] + _doctypes(fd.get("doctype")) + _doctypes(fd.get("doc"))):
		frappe.throw(_("Items can't be printed or mailed from a store login."), frappe.PermissionError, title=_("Not allowed"))


def _doctypes(value):
	"""The doctype(s) in a print call's JSON: a document, or {doctype: [names]}."""
	try:
		value = json.loads(value) if isinstance(value, str) else value
	except ValueError:
		return []
	return ([value.get("doctype")] + list(value)) if isinstance(value, dict) else []


# ------------------------------------------------------------------ what goes out
def after_request(response=None, request=None):
	if not response or not is_limited() or "json" not in (response.content_type or ""):
		return
	try:
		data = json.loads(response.get_data(as_text=True) or "null")
		response.set_data(json.dumps(_clean_answer(data), separators=(",", ":"), default=str))
	except Exception:  # never let an uncleaned answer out
		frappe.log_error(title="Limited item view")
		response.set_data(json.dumps({"exc_type": "PermissionError"}))
		response.status_code = 403


def _clean_answer(data):
	if not isinstance(data, dict):
		return clean(data)
	cmd = _command()
	if cmd in EMPTY and "message" in data:
		data["message"] = None
	elif cmd in STOCK_OF and frappe.local.form_dict.get(STOCK_OF[cmd]) not in own_warehouses() and "message" in data:
		data["message"] = None if not isinstance(data["message"], dict) else {k: 0 for k in data["message"]}
	elif cmd == "erpnext.stock.dashboard.item_dashboard.get_data":
		mine = own_warehouses()
		data["message"] = [r for r in data.get("message") or [] if r.get("warehouse") in mine]
	elif cmd == "erpnext.stock.get_item_details.get_item_details" and isinstance(data.get("message"), dict):
		if data["message"].get("warehouse") not in own_warehouses():
			for k in QTY:
				data["message"].pop(k, None)
	info = data.get("docinfo")
	if isinstance(info, dict) and info.get("doctype") == "Item":  # its history says what the cost was
		info.update({k: [] for k in ("versions", "comments", "communications", "automated_messages", "info_logs", "attachment_logs",
									 "additional_timeline_content") if k in info})
	return clean(data)


def clean(value):
	"""Without cost, and an Item without what isn't theirs — at any depth."""
	if isinstance(value, dict):
		if isinstance(value.get("keys"), list) and isinstance(value.get("values"), list):  # a list view's packed rows
			bad = {i for i, k in enumerate(value["keys"]) if COST_WORD.search(str(k))}
			if bad:
				value = {**value, "keys": [k for i, k in enumerate(value["keys"]) if i not in bad],
						 "values": [[v for i, v in enumerate(row) if i not in bad] if isinstance(row, list) else row for row in value["values"]]}
		item = value.get("doctype") == "Item" and "item_code" in value
		return {k: clean(v) for k, v in value.items() if k not in COST and (not item or k in ITEM_KEEP)}
	if isinstance(value, list):
		return [clean(v) for v in value]
	return value


# ------------------------------------------------------------------ lists and single records
def _own_only(table, user):
	if not is_limited(user):
		return ""
	mine = ", ".join(frappe.db.escape(w) for w in own_warehouses(user)) or "''"
	return f"`tab{table}`.`warehouse` in ({mine})"


def bin_query(user=None):
	return _own_only("Bin", user)


def ledger_query(user=None):
	return _own_only("Stock Ledger Entry", user)


def item_price_query(user=None):
	return "ifnull(`tabItem Price`.`buying`, 0) = 0" if is_limited(user) else ""


def has_warehouse_permission(doc, ptype=None, user=None, debug=False):
	"""Bin, Stock Ledger Entry."""
	return False if is_limited(user) and doc.get("warehouse") not in own_warehouses(user) else None


def has_item_price_permission(doc, ptype=None, user=None, debug=False):
	return False if is_limited(user) and doc.get("buying") else None


def has_item_permission(doc, ptype=None, user=None, debug=False):
	return False if ptype in ("print", "email", "share", "export") and is_limited(user) else None


# ------------------------------------------------------------------ reports (pos_report_scope.py)
# add up stock over warehouses, or are about buying: nothing in them is theirs
REPORTS_BLOCKED = ("Item Price Stock", "Total Stock Summary", "Itemwise Recommended Reorder Level", "Item-wise Price List Rate",
				   "Warehouse wise Item Balance Age and Value", "Item Shortage Report", "Stock Analytics", "Item Prices")


def drop_cost_columns(res, user):
	if not isinstance(res, dict) or not res.get("columns") or not is_limited(user):
		return res
	bad, names = set(), set()
	for i, c in enumerate(res["columns"]):
		label, field, kind = (c.get("label"), c.get("fieldname"), c.get("fieldtype")) if isinstance(c, dict) else (
			str(c).split(":")[0], frappe.scrub(str(c).split(":")[0]), "")
		if COST_WORD.search(str(field or "")) or (COST_LABEL.search(str(label or "")) and kind != "Link"):
			bad.add(i)
			names.add(field)
	if bad:
		res["columns"] = [c for i, c in enumerate(res["columns"]) if i not in bad]
		res["result"] = [{k: v for k, v in r.items() if k not in names} if isinstance(r, dict) else
						 [v for i, v in enumerate(r) if i not in bad] if isinstance(r, (list, tuple)) else r for r in res.get("result") or []]
		res["chart"] = res["report_summary"] = None
	return res


# ------------------------------------------------------------------ the Item form's own box
@frappe.whitelist()
def item_card(item_code):
	"""Selling price and the stock of the user's own store(s), for the limited Item form."""
	from erp_dacsinc_custom.pos_scope import all_store_warehouses
	from erp_dacsinc_custom.pos_transit import _label, available

	frappe.get_doc("Item", item_code).check_permission("read")
	price = frappe.get_all("Item Price", filters={"item_code": item_code, "price_list": "POS Price", "selling": 1},
						   fields=["price_list_rate", "currency"], order_by="valid_from desc", limit=1)
	return {"price": price[0] if price else None, "uom": frappe.db.get_value("Item", item_code, "stock_uom"),
			"stock": [{"store": _label(w), "qty": flt(available([item_code], w).get(item_code))}
					  for w in sorted(own_warehouses() & set(all_store_warehouses()))]}
