"""Sales Invoice print: label the contact-person mobile clearly so it is not confused with the address
mobile (user, 03-12-2026). The line printed "Mob: <doc.contact_mobile>" — that number is the CONTACT
PERSON's mobile, but "Mob:" read like just another address number. Relabel it "Contact Person Mob:".
ONLY the label text changes — no other change to the format. Surgical format_data replace; idempotent.

The SI print is "Sales Invoice Multi Copy Master", which renders the base format "Sales invoice Print
format 4" once per copy, so the contact line lives in that base format.
"""
import frappe

FORMAT = "Sales invoice Print format 4"
OLD = "<strong>Mob:</strong> {{ doc.contact_mobile }}"
NEW = "<strong>Contact Person Mob:</strong> {{ doc.contact_mobile }}"


def execute():
    if not frappe.db.exists("Print Format", FORMAT):
        return
    data = frappe.db.get_value("Print Format", FORMAT, "format_data") or ""
    if OLD in data:
        frappe.db.set_value("Print Format", FORMAT, "format_data", data.replace(OLD, NEW))
    elif NEW not in data:
        frappe.log_error(
            title="print_contact_mobile_label",
            message=f"'{OLD}' not found in {FORMAT} format_data — contact-mobile label left unchanged.")
