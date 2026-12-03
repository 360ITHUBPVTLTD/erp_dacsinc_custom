"""Address secondary mobile + Address Title made to count, and existing blank titles backfilled
(user, 03-12-2026; address_fields.py). Idempotent; runs once."""
from erp_dacsinc_custom import address_fields


def execute():
    address_fields.setup_fields()  # also removes the dropped per-document mobile fields if present
    address_fields.backfill_titles()
    address_fields.refresh_draft_order_addresses()
