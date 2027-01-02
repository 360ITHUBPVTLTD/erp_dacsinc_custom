"""Sales Rate and POS Rate columns of the Item list's Report view (public/js/default_report_view.js, docs/default-report-view.md)."""

import frappe
from frappe.utils import flt, getdate, nowdate

MAX_ITEMS = 2500   # the largest page of a list
POS_PRICE_LIST = "POS Price"   # the stores' price list, without GST


@frappe.whitelist()
def get_rates(items):
	"""{item: [sales rate, POS rate]} for the items on the screen: the selling price list (Selling Settings) and the stores'
	POS Price; None where a list has no price. Only for a user who may read Item Price, and never the whole price list:
	that stays with the roles of docs/master-data-protection.md."""
	items = frappe.parse_json(items) or []
	if not items or not isinstance(items, list) or not frappe.has_permission("Item Price", "read"):
		return {}
	lists = [frappe.db.get_single_value("Selling Settings", "selling_price_list") or "Standard Selling", POS_PRICE_LIST]
	# the items too: a store login gets only the items of its brands
	allowed = frappe.get_list("Item", filters={"name": ["in", items[:MAX_ITEMS]]}, pluck="name", limit=0)
	if not allowed:
		return {}
	today, found = getdate(nowdate()), {}
	for p in frappe.get_all("Item Price", filters={"price_list": ["in", lists], "selling": 1, "item_code": ["in", allowed]},
			fields=["item_code", "price_list", "price_list_rate", "customer", "valid_from", "valid_upto"], order_by="valid_from desc, modified desc", limit=0):
		key = (p.item_code, p.price_list)
		if p.customer or key in found or (p.valid_from and getdate(p.valid_from) > today) or (p.valid_upto and getdate(p.valid_upto) < today):
			continue
		found[key] = flt(p.price_list_rate)
	return {item: [found.get((item, price_list)) for price_list in lists] for item in allowed}
