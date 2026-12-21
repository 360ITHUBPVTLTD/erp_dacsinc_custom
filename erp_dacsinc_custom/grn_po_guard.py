"""A GRN (Purchase Receipt) only against a Purchase Order (user, 21-12-2026; docs/grn-po-required.md).

Every stock item on a GRN must come from a Purchase Order line, so each receipt is tied to an approved PO and the
stock, its cost and the supplier's bill agree. No exception and no override.

Not checked: GRN returns (PRR), and non-stock lines — the Freight / Packing / Insurance charges ("Add charges",
docs/charges.md) and the job-work Stitching Charges service lines, which never carry a PO. A GRN built from a
Subcontracting Receipt already has the PO on every line.

ERPNext's own Buying Settings › "Purchase Order Required for Purchase Receipt" is not used: the same setting also
blocks every Purchase Invoice without a PO (rent, courier, PhonePe charges …) and every charge line.
"""

import frappe
from frappe import _


def guard_grn_without_po(doc, method=None):
	"""Purchase Receipt validate: refuse a stock line with no Purchase Order."""
	if doc.get("is_return"):
		return
	codes = list({d.item_code for d in doc.get("items") or [] if d.item_code})
	if not codes:
		return
	stock = set(frappe.get_all("Item", filters={"name": ["in", codes], "is_stock_item": 1}, pluck="name"))
	missing = [d for d in doc.items
	           if d.item_code in stock and not d.get("purchase_order") and not d.get("subcontracting_receipt_item")]
	if not missing:
		return
	rows = "".join(f"<li>{_('Row {0}').format(d.idx)}: {frappe.bold(d.item_code)}</li>" for d in missing)
	frappe.throw(
		_("A GRN can only be made from a Purchase Order. These items have no Purchase Order:") + f"<ul>{rows}</ul>"
		+ _("Make the GRN from its Purchase Order (Purchase Order › Create › Purchase Receipt, or Order Flow). "
		    "If there is no Purchase Order yet, create and approve it first."),
		title=_("Purchase Order required"))
