import frappe


def execute():
    """Default the Admin Settings 'Panel Embroidery Receive Allowance (%)' to 30 when the code is
    deployed, if it has not been set — so Panel embroidery receiving always starts with the +30%
    allowance. A new field on an existing Single doctype does not pick up its JSON default, so set it
    here. Leaves any value already chosen (including 0) alone."""
    if not frappe.db.exists("DocType", "Admin Settings"):
        return
    if frappe.db.get_single_value("Admin Settings", "panel_receive_allowance_percent") is None:
        frappe.db.set_single_value("Admin Settings", "panel_receive_allowance_percent", 30)
