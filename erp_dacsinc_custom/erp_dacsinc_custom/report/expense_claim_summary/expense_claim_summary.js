// Copyright (c) 2026, Pankaj and contributors
// For license information, please see license.txt

frappe.query_reports["Expense Claim Summary"] = {
	"filters": [
		{
			"fieldname": "employee",
			"label": __("Employee"),
			"fieldtype": "Link",
			"options": "Employee"
		},
		{
			// the values of the Approval Status column; blank = all
			"fieldname": "status",
			"label": __("Status"),
			"fieldtype": "Select",
			"options": [{ "value": "", "label": __("Status: All") }, "Pending Approval", "Approved (Unpaid)",
				"Partially Paid", "Approved", "Fully Paid", "Rejected"]
		}
	]
};