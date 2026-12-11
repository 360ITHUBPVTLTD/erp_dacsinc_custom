"""Sales Order Workflow › Approved: add Production Manager + SOFA to allow_edit.

The "Approved" workflow state only allowed System Manager to edit.  On submitted SOs any field with
allow_on_submit=1 (including the Sales Team child table) should be editable by roles that also have
write + submit permission.  But Frappe's client form calls set_read_only() when is_read_only() is
true — which happens when the user's roles don't appear in the state's allow_edit list.  set_read_only()
strips 'write' from the client perm, so the allow_on_submit check (requires p.write) fails and the
grid shows no pencil / no delete button even though the server would accept the save.

Each role is appended as an extra state row (same technique as so_pending_states_edit_rows):
frappe.workflow.get_document_state_roles collects all rows, so a second row for the same state adds
a role without touching the existing "System Manager" row.

Note: Sales Order Final Approver has no Custom DocPerm entry for Sales Order (write=0 alone).
Users who hold Production Manager in addition to SOFA are covered by PM's Custom DocPerm
(write=1, submit=1 via any()-aggregation).
"""

import frappe

ADD = (
    ("Approved", "Production Manager"),
    ("Approved", "Sales Order Final Approver"),
)


def execute():
    if not frappe.db.exists("Workflow", "Sales Order Workflow"):
        return
    wf = frappe.get_doc("Workflow", "Sales Order Workflow")
    have = {(s.state, s.allow_edit) for s in wf.states}
    added = False
    for state, role in ADD:
        if (state, role) in have or not frappe.db.exists("Role", role):
            continue
        row = next((s for s in wf.states if s.state == state), None)
        if not row:
            continue
        wf.append("states", {"state": state, "doc_status": row.doc_status, "allow_edit": role})
        added = True
    if added:
        wf.flags.ignore_permissions = True
        wf.save()
        frappe.clear_cache(doctype="Sales Order")
