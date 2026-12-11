"""Sales Order Workflow › Approved: add the 'All' role to allow_edit.

Every Frappe user holds the 'All' role.  Adding it to the Approved state means
frappe.workflow.is_read_only() returns false for every user who opens an Approved SO,
so set_read_only() is not called and p.write stays in the client perm.

The companion client-side code in sales_order.js (refresh hook) locks every field that
carries allow_on_submit=1 except sales_team, so the net result is:
  - sales_team child table: editable for all roles on submitted/approved SOs
  - every other allow_on_submit field: locked back to read-only

The earlier PM + SOFA rows added by sales_team_approved_state_edit are now redundant
but harmless.
"""

import frappe


def execute():
    if not frappe.db.exists("Workflow", "Sales Order Workflow"):
        return
    wf = frappe.get_doc("Workflow", "Sales Order Workflow")
    have = {(s.state, s.allow_edit) for s in wf.states}
    if ("Approved", "All") in have:
        return
    row = next((s for s in wf.states if s.state == "Approved"), None)
    if not row:
        return
    wf.append("states", {"state": "Approved", "doc_status": row.doc_status, "allow_edit": "All"})
    wf.flags.ignore_permissions = True
    wf.save()
    frappe.clear_cache(doctype="Sales Order")
