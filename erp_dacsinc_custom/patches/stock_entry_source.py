"""Stock Entry System Generated / Creation Source fields + backfill of existing entries (user,
04-12-2026; stock_entry_source.py). Idempotent; runs once."""
from erp_dacsinc_custom import stock_entry_source


def execute():
    stock_entry_source.setup_fields()
    stock_entry_source.backfill()
