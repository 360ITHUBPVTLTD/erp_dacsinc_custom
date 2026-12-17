"""Remove the old Bulk Production Plan approach.

Bulk / make-to-stock production was first built as a standalone Bulk Production Plan doctype; it was
replaced by the SO-under-the-hood approach (`bulk_order.py` — flagged Sales Orders reusing the SO Item
Stock & Action Plan widget). This drops the now-dead doctype, its records and the custom fields it added
to the procurement documents.

The "Bulk Reserved - IND" warehouse is NOT removed here — it can carry stock ledger history; leave it for
a human to retire. The Admin Settings `bulk_production_approval` list is KEPT — the new flow reuses it as
the Bulk Order Approver list.
"""
import frappe


def execute():
    # 1. Drop the doctypes. The code folder is already gone, so a per-RECORD delete_doc would fail loading the
    #    controller — dropping the DocType (force) removes the table and its rows without needing the controller.
    #    Child first, then parent.
    for dt in ("Bulk Production Plan Item", "Bulk Production Plan"):
        if frappe.db.exists("DocType", dt):
            frappe.delete_doc("DocType", dt, force=True, ignore_missing=True)

    # 2. Custom fields the old flow added to the procurement documents (never used by bulk_order.py).
    for cf in frappe.get_all(
        "Custom Field",
        filters={"fieldname": ["in", ["custom_internal_bulk_production", "custom_bulk_production_plan"]]},
        pluck="name",
    ):
        frappe.delete_doc("Custom Field", cf, ignore_missing=True, force=True)

    frappe.clear_cache()
