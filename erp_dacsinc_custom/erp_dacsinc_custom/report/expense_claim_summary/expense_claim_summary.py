# Copyright (c) 2026, Pankaj and contributors
# For license information, please see license.txt

# import frappe


import frappe
from frappe import _

def execute(filters=None):
    columns = get_columns()
    data = get_data(filters)
    return columns, data

def get_columns():
    return [
        {"label": _("Claim ID"), "fieldname": "name", "fieldtype": "Link", "options": "Expense Claim", "width": 120},
        {"label": _("Employee"), "fieldname": "employee", "fieldtype": "Link", "options": "Employee", "width": 150},
        {"label": _("Status"), "fieldname": "status", "fieldtype": "Data", "width": 100},
        {"label": _("Total Claimed"), "fieldname": "total_claimed_amount", "fieldtype": "Currency", "width": 120},
        {"label": _("Total Approved"), "fieldname": "total_sanctioned_amount", "fieldtype": "Currency", "width": 120},
        {"label": _("Paid Amount"), "fieldname": "total_amount_reimbursed", "fieldtype": "Currency", "width": 120},
        {"label": _("Unpaid Approved Amount"), "fieldname": "unpaid_balance", "fieldtype": "Currency", "width": 140},
        {"label": _("Expense Details (Type: Amount)"), "fieldname": "expense_csv", "fieldtype": "Small Text", "width": 300},
        {"label": _("Approval Status"), "fieldname": "approval_status", "fieldtype": "Data", "width": 100},
    ]

def get_data(filters):
    filters = frappe._dict(filters or {})
    # Fetch Parent data — Employee filter here; Status (blank = all) on the computed Approval Status below
    conds = {"docstatus": ["<", 2]}  # Exclude cancelled
    if filters.get("employee"):
        conds["employee"] = filters.employee
    claims = frappe.db.get_list("Expense Claim",
        fields=["name", "employee", "status", "approval_status", "total_claimed_amount",
                "total_sanctioned_amount", "total_amount_reimbursed", "docstatus"],
        filters=conds,
    )
    if not claims:
        return []

    # Fetch Child data for comma-separated formatting (only these claims' rows, one query)
    child_items = frappe.db.sql("""
        SELECT
            parent,
            CONCAT(expense_type, ': ', amount) as detail
        FROM `tabExpense Claim Detail`
        WHERE parenttype = 'Expense Claim' AND parent IN %(names)s
        ORDER BY parent, idx
    """, {"names": tuple(c.name for c in claims)}, as_dict=True)

    # Group child items by parent name
    items_by_parent = {}
    for item in child_items:
        if item.parent not in items_by_parent:
            items_by_parent[item.parent] = []
        items_by_parent[item.parent].append(item.detail)

    result = []
    for doc in claims:
        # Status Logic
        unpaid = flt(doc.total_sanctioned_amount) - flt(doc.total_amount_reimbursed)
        
        row = {
            "name": doc.name,
            "employee": doc.employee,
            "status": doc.status,
            "total_claimed_amount": doc.total_claimed_amount,
            "total_sanctioned_amount": doc.total_sanctioned_amount,
            "total_amount_reimbursed": doc.total_amount_reimbursed,
            "unpaid_balance": unpaid if doc.status != "Rejected" else 0,
            "expense_csv": ", ".join(items_by_parent.get(doc.name, [])),
        }

        # From the claim's own Approval Status (Draft / Approved / Rejected), then what was paid of the sanctioned
        # amount. A draft is pending whatever its sanctioned amount; an approved claim with nothing (left) to pay
        # is "Approved".
        if doc.status == "Rejected" or doc.approval_status == "Rejected":
            row["approval_status"] = "Rejected"
        elif doc.docstatus == 0 or doc.approval_status != "Approved":
            row["approval_status"] = "Pending Approval"
        elif doc.status == "Paid":
            row["approval_status"] = "Fully Paid"
        elif flt(doc.total_sanctioned_amount) > 0 and flt(doc.total_amount_reimbursed) == 0:
            row["approval_status"] = "Approved (Unpaid)"
        elif 0 < flt(doc.total_amount_reimbursed) < flt(doc.total_sanctioned_amount):
            row["approval_status"] = "Partially Paid"
        else:
            row["approval_status"] = "Approved"

        if filters.get("status") and row["approval_status"] != filters.status:
            continue
        result.append(row)

    return result

from frappe.utils import flt