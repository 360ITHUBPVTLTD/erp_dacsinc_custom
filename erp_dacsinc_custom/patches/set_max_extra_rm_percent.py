import frappe


def execute():
    """Default the Admin Settings 'Max Extra Raw Material to Jobber (%)' to 100 when the code is
    deployed, if it has not been set — so live always has the cap the Send Extra RM prompt uses.
    Matches the field's own default (100). Only sets it when unset (None); a deliberate 0 ("no
    extra allowed") is left alone."""
    if not frappe.db.exists("DocType", "Admin Settings"):
        return
    if frappe.db.get_single_value("Admin Settings", "max_extra_rm_percent") is None:
        frappe.db.set_single_value("Admin Settings", "max_extra_rm_percent", 100)
