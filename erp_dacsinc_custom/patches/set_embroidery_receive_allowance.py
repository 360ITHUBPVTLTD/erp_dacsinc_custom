import frappe


def execute():
    """Default the Admin Settings 'Embroidery Receive Allowance (%)' to 30 when the code is deployed, if
    it has not been set — so Panel and Full Piece embroidery receiving start with the +30% allowance. A
    new field on an existing Single doctype does not pick up its JSON default, so set it here. Leaves any
    value already chosen (including 0) alone. Also removes the earlier split field values if present."""
    if not frappe.db.exists("DocType", "Admin Settings"):
        return
    # Retire the earlier per-type Singles values (the fields are gone from the doctype now).
    frappe.db.sql(
        "DELETE FROM tabSingles WHERE doctype='Admin Settings' "
        "AND field IN ('panel_receive_allowance_percent','full_piece_receive_allowance_percent')")
    if frappe.db.get_single_value("Admin Settings", "embroidery_receive_allowance_percent") is None:
        frappe.db.set_single_value("Admin Settings", "embroidery_receive_allowance_percent", 30)
