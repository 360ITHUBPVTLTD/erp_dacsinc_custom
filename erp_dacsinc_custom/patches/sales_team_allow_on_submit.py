"""Set allow_on_submit on the Sales Team commission_rate field.

commission_rate was the only field in the Sales Team child table missing
allow_on_submit=1.  All other Sales Team fields already had it.

Workflow-state editing (PM + SOFA added to Approved allow_edit) is handled
by the companion patch sales_team_approved_state_edit.
"""

import frappe


def execute():
    frappe.db.set_value(
        "DocField",
        {"parent": "Sales Team", "fieldname": "commission_rate"},
        "allow_on_submit",
        1,
    )
    frappe.clear_cache(doctype="Sales Team")
