import frappe


def execute():
    """Admin Settings › Letter Head on Exports (docs/export-letter-head.md): start with the letter head
    'DAC Letter Header' (accounts@ contact, agreed for reports), if the site has it and nothing is chosen
    yet. Add-only: a value already chosen is left alone; a site without that letter head keeps the field
    empty, so exports use the company's / site's default letter head."""
    if not frappe.db.exists("DocType", "Admin Settings"):
        return
    if not frappe.get_meta("Admin Settings").has_field("export_letter_head"):
        return
    if frappe.db.get_single_value("Admin Settings", "export_letter_head"):
        return
    if frappe.db.exists("Letter Head", {"name": "DAC Letter Header", "disabled": 0}):
        frappe.db.set_single_value("Admin Settings", "export_letter_head", "DAC Letter Header")
