"""POS day-close Sales Invoices get their own per-store naming series (user, 02-12-2026; naming.py).

A consolidated POS invoice (ERPNext merges each shift's POS bills into one Sales Invoice at closing) no
longer takes the Head-Office invoice number 36868/26-27 — it is numbered PJP / PRN / PVA / PVV /26-27/0001
by store (PS for an unmapped counter), and POS day-close returns PCN/26-27/0001, all apart from the HO
invoice and credit-note numbers so a POS invoice is never confused with a Head-Office one.

`naming.py` picks the series automatically (before_insert, on `is_consolidated`); this patch only adds the
new series to the Sales Invoice naming_series options (appended, existing ones kept so old invoices stay
valid), so the field shows and accepts them. The HO default (SI) is left as the default. Idempotent.
"""
import frappe
from frappe.custom.doctype.property_setter.property_setter import make_property_setter

from erp_dacsinc_custom.naming import all_series


def execute():
    dt = "Sales Invoice"
    field = frappe.get_meta(dt).get_field("naming_series")
    if not field:
        return
    new = all_series(dt)  # SI, CN, then PJP / PRN / PVA / PVV / PS / PCN
    old = [o for o in (field.options or "").split("\n") if o and o not in new]
    make_property_setter(dt, "naming_series", "options", "\n".join(new + old), "Text",
                         validate_fields_for_doctype=False)
    frappe.clear_cache()
