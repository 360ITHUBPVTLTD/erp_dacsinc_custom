"""Sales Order from a Quotation raised 'to Lead' — reuse the Lead's existing customer.

ERPNext's ``_make_customer`` (erpnext/selling/doctype/quotation/quotation.py) only
matches an existing Customer by ``Customer.lead_name == the lead``. When a Quotation is
raised 'to Lead' for a Lead that already belongs to a customer we know — recorded on the
Lead as ``custom_lead_customer`` (a new enquiry from an existing client; see
docs/lead-quotation.md) — ERPNext does NOT consult that field, so making the Sales Order
silently creates a brand-new, duplicate Customer.

This override keeps every bit of the stock mapping and, only for that one case, points the
Sales Order at the Customer the Lead already belongs to instead of creating a duplicate.
"""

import frappe
import erpnext.selling.doctype.quotation.quotation as _quotation


def resolved_existing_customer(source_name):
    """Return the existing, active Customer a 'to Lead' Quotation should use, or None.

    None means "behave exactly like stock ERPNext": the Quotation isn't to a Lead, the
    Lead has no ``custom_lead_customer``, that customer is missing/disabled, or ERPNext
    would already find a Customer for the Lead on its own (``Customer.lead_name``).
    """
    q = frappe.db.get_value(
        "Quotation", source_name, ["quotation_to", "party_name"], as_dict=True
    )
    if not q or q.quotation_to != "Lead" or not q.party_name:
        return None

    customer = frappe.db.get_value("Lead", q.party_name, "custom_lead_customer")
    if not customer:
        return None

    row = frappe.db.get_value("Customer", customer, ["name", "disabled"], as_dict=True)
    if not row or row.disabled:
        return None

    # If ERPNext would already reuse a Customer for this Lead, don't interfere.
    if frappe.db.get_value("Customer", {"lead_name": q.party_name}):
        return None

    return row.name


@frappe.whitelist()
def make_sales_order(source_name, target_doc=None, args=None):
    """Override of ``erpnext.selling.doctype.quotation.quotation.make_sales_order``.

    Behaves identically to stock, except a Quotation raised 'to Lead' for a Lead that
    already has an existing active Customer (``custom_lead_customer``) uses THAT Customer
    for the Sales Order rather than creating a duplicate.
    """
    customer = resolved_existing_customer(source_name)
    if not customer:
        return _quotation.make_sales_order(source_name, target_doc, args)

    # ``_make_sales_order`` resolves ``_make_customer`` as a module global, so swapping it
    # on the module for the span of this one call — and restoring it in ``finally`` — is
    # enough to make the mapped Sales Order reuse the existing Customer. The replacement
    # window is this request alone.
    original_make_customer = _quotation._make_customer

    def _reuse_existing_customer(inner_source_name, ignore_permissions=False):
        # Only override the lookup for THIS quotation; anything else that reaches
        # _make_customer during the swap window falls straight through to stock, so a
        # concurrent conversion of a different quotation is never handed this customer.
        if inner_source_name == source_name:
            return frappe.get_doc("Customer", customer)
        return original_make_customer(inner_source_name, ignore_permissions)

    _quotation._make_customer = _reuse_existing_customer
    try:
        return _quotation.make_sales_order(source_name, target_doc, args)
    finally:
        _quotation._make_customer = original_make_customer
