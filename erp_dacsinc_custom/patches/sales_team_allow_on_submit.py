"""
Allow all roles that can access Sales Order to edit the Sales Team child table
on submitted documents.

Two fixes:
1. commission_rate was the only Sales Team field missing allow_on_submit.
2. Roles like Production Manager and Sales Order Final Approver have read on
   Sales Order but no write on submitted docs — add write on docstatus=1 for
   every role that has any read access, so the sales_team table is editable
   by all users who can open the SO.
"""

import frappe

# Every role that should be able to edit sales_team on a submitted SO.
# Includes roles with draft-write AND roles that only have read (e.g.
# Production Manager, Sales Order Final Approver).
EXTRA_ROLES = ["Production Manager", "Sales Order Final Approver"]


def execute():
    # 1. Set allow_on_submit on the one missing field
    frappe.db.set_value(
        "DocField",
        {"parent": "Sales Team", "fieldname": "commission_rate"},
        "allow_on_submit",
        1,
    )

    # 2. Collect roles: all with draft read OR write, plus the extra roles above
    read_roles = frappe.db.get_all(
        "DocPerm",
        filters={"parent": "Sales Order", "permlevel": 0, "docstatus": 0, "read": 1},
        fields=["role"],
        pluck="role",
    )
    all_roles = list(set(read_roles + EXTRA_ROLES))

    # 3. Add submitted (docstatus=1) read+write for each role if not already there
    for role in all_roles:
        exists = frappe.db.exists(
            "DocPerm",
            {"parent": "Sales Order", "permlevel": 0, "docstatus": 1, "role": role},
        )
        if not exists:
            frappe.get_doc({
                "doctype": "DocPerm",
                "parent": "Sales Order",
                "parenttype": "DocType",
                "parentfield": "permissions",
                "permlevel": 0,
                "docstatus": 1,
                "role": role,
                "read": 1,
                "write": 1,
            }).insert(ignore_permissions=True)
        else:
            # Ensure write=1 even if the row existed with write=0
            frappe.db.set_value(
                "DocPerm",
                {"parent": "Sales Order", "permlevel": 0, "docstatus": 1, "role": role},
                "write",
                1,
            )

    frappe.clear_cache(doctype="Sales Order")
    frappe.clear_cache(doctype="Sales Team")
