import frappe


def execute():
    """Default the Admin Settings 'Embroidery Send Allowance (%)' to 30, like the receive allowance: a new field on
    an existing Single doctype does not pick up its JSON default. A value already chosen (including 0) is kept."""
    if not frappe.db.exists("DocType", "Admin Settings"):
        return
    if not frappe.db.sql("""SELECT 1 FROM tabSingles WHERE doctype='Admin Settings'
            AND field='embroidery_send_allowance_percent' AND IFNULL(value, '') != ''"""):
        frappe.db.set_single_value("Admin Settings", "embroidery_send_allowance_percent", 30)
