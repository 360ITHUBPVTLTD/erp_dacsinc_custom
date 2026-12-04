"""Stock Entry: mark whether it was made by the SYSTEM (a backend command) or MANUALLY, and by which
command (user, 04-12-2026).

Two read-only fields — `custom_system_generated` (Check) and `custom_creation_source` (the command that
made it). The app's own server flows stamp them (`stamp()` before insert); a Stock Entry a user makes on
the form stays Manual (unchecked, blank source). `backfill()` sets them on existing entries from each
flow's own signals (reliable for Kit / Subcontracting extra FG / Embroidery transfers; best-effort
otherwise — anything it can't attribute is left Manual).
"""
import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

SYS_FIELD = "custom_system_generated"
SRC_FIELD = "custom_creation_source"

# the command labels — one place, reused by stamp() and backfill()
SRC_SCO_EXTRA_FG = "Subcontracting extra FG"
SRC_FP_RECEIPT = "Embroidery Full Piece receipt"
SRC_EMB_SENT = "Embroidery transfer (sent)"
SRC_EMB_RECV = "Embroidery transfer (received)"
SRC_KIT = "Kit (Make / Break)"
SRC_ADD_STOCK_WH = "Add Stock (warehouse)"
SRC_ADD_STOCK_ITEM = "Add Stock (item list)"


def setup_fields():
    create_custom_fields({"Stock Entry": [
        {"fieldname": SYS_FIELD, "fieldtype": "Check", "label": "System Generated", "read_only": 1,
         "insert_after": "custom_reference_id", "in_standard_filter": 1, "no_copy": 1, "allow_on_submit": 1,
         "description": "Ticked when a backend command made this entry; blank when a user made it on the form."},
        {"fieldname": SRC_FIELD, "fieldtype": "Data", "label": "Creation Source", "read_only": 1,
         "insert_after": SYS_FIELD, "no_copy": 1, "allow_on_submit": 1, "depends_on": f"eval:doc.{SYS_FIELD}",
         "description": "Which command created this entry (e.g. Subcontracting extra FG, Kit (Make / Break))."},
    ]}, update=True)


def stamp(se, source):
    """Flag a Stock Entry doc as system-made with its source, before it is inserted. The fields are
    read-only on the form, but set here programmatically (read-only never blocks a server write)."""
    se.custom_system_generated = 1
    se.custom_creation_source = source


def backfill():
    """Mark existing Stock Entries that a known backend command made. Manual ones are left as they are
    (the Check defaults to 0). Returns a per-source count. Idempotent."""
    counts = {}

    def mark(names, source):
        names = [n for n in dict.fromkeys(names) if n]
        for name in names:
            frappe.db.set_value("Stock Entry", name, {SYS_FIELD: 1, SRC_FIELD: source}, update_modified=False)
        if names:
            counts[source] = counts.get(source, 0) + len(names)

    # Kit — a distinct Stock Entry Type, so unambiguous
    mark(frappe.get_all("Stock Entry", filters={"stock_entry_type": ["in", ["Make Kit", "Break Kit"]]}, pluck="name"),
         SRC_KIT)
    # Subcontracting extra FG — its own flag on the entry
    if frappe.db.has_column("Stock Entry", "custom_extra_fg_collect_from_jobbers"):
        mark(frappe.get_all("Stock Entry", filters={"custom_extra_fg_collect_from_jobbers": 1}, pluck="name"),
             SRC_SCO_EXTRA_FG)
    # Embroidery transfers — the Embroidery Work Order points at the sending entry; each receipt row at its Repack
    mark(frappe.get_all("Embroidery Work Order", filters={"stock_entry_sent": ["!=", ""]}, pluck="stock_entry_sent"),
         SRC_EMB_SENT)
    mark(frappe.get_all("Embroidery Work Order Receipt", filters={"stock_entry": ["!=", ""], "parenttype": "Embroidery Work Order"},
                        pluck="stock_entry"), SRC_EMB_RECV)
    return counts
