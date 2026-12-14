import frappe


def execute():
    """Default the Admin Settings 'Max Extra Raw Material to Jobber (%)' to 10 when the code is
    deployed, if it has not been set — so live always has the cap the Send Extra RM prompt uses."""
    if not frappe.db.exists("DocType", "Admin Settings"):
        return
    if not frappe.db.get_single_value("Admin Settings", "max_extra_rm_percent"):
        frappe.db.set_single_value("Admin Settings", "max_extra_rm_percent", 100)
