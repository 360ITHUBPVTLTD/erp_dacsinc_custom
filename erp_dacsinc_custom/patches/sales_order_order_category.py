"""Sales Order › Order Category (Corporate / School): create the mandatory field and set every
existing order (draft or submitted) to Corporate, so the new mandatory field doesn't block them
(user, 02-12-2026; so_order_category.py). Idempotent; runs once."""
from erp_dacsinc_custom import so_order_category


def execute():
	so_order_category.setup_fields()
	so_order_category.backfill()
