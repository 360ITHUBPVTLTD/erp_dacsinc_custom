"""Index the hot filter/join columns the Order Flow dashboard leans on, so the
tracker / summary / billing queries and the per-tab merchandiser, Order Category and
Sales-Order-item joins stay fast as data grows and under concurrent use (perf analysis,
02-12-2026). None of these columns was indexed, so each was a full table scan that gets
slower with every new row and competes with other users' scans. Add-only, idempotent:
skips a column that is already the leading column of some index, and skips a column that
doesn't exist on this site."""
import frappe

# One single-column index each — the leading column of the joins/filters these
# tables are probed on. (table DocType, column).
INDEXES = [
    ("Pick List Item", "sales_order"),         # _rm_ready_for_sco, pick-list merch/category scope
    ("Pick List Item", "sales_order_item"),    # _has_bom_rm_shortage, RM-already-picked netting
    ("Customer", "custom_merchandiser_user"),  # merchandiser scope/filter on every SO tab
    ("Customer", "industry"),                  # Sales Tracker industry filter
    ("Subcontracting Order", "purchase_order"),  # _attach_tracker_insights consumption attribution
    ("Embroidery Work Order", "saels_order_id"),  # tracker EWO events (field name is misspelled in core data)
    ("Embroidery Work Order", "purchase_order"),  # jobwork / insights EWO lookups
    ("Material Request Item", "sales_order"),  # tracker MR subtab / billing MR joins
]


def execute():
    for doctype, column in INDEXES:
        _ensure_index(doctype, column)


def _ensure_index(doctype, column):
    table = f"tab{doctype}"
    if not frappe.db.has_column(doctype, column):
        return
    already_leading = frappe.db.sql(
        """SELECT 1 FROM information_schema.STATISTICS
           WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = %s
             AND COLUMN_NAME = %s AND SEQ_IN_INDEX = 1 LIMIT 1""",
        (table, column))
    if already_leading:
        return
    index_name = f"idx_of_{column}"[:64]
    frappe.db.sql_ddl(f"ALTER TABLE `{table}` ADD INDEX `{index_name}` (`{column}`)")
