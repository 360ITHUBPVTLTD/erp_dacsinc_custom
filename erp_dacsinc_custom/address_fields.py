"""Address: a secondary mobile number, and the Address Title made to count (user, 03-12-2026).

- **Secondary mobile** (`custom_secondary_mobile_no`) on the Address itself, so it is available on any
  address — billing or shipping — alongside the standard Phone. Two numbers on one address.
- **Address Title shown when selecting.** Address is named `<title>-<type>`, but a user picking an
  address should see the *title*, so the DocType's `title_field` is set to `address_title` and
  `show_title_field_in_link` turns it on — the Link dropdown and the form header now read the title.
- **Title + secondary mobile in the quick-add prompt** (`allow_in_quick_entry`), so both appear when an
  address is created inline from a Customer or a sales / purchase document.
- `backfill_titles` gives every *existing* address with a blank title a valid one — the name of the
  Customer / Supplier it belongs to — so old addresses read meaningfully too. It sets the field only;
  the Address is never renamed (a rename would rewrite every link that points at it).

Print output (showing the second number / contact on SO / Quotation / SI / DN / PO / PR / PI) is a
separate, later step — see .scratch/address-contact-fields/.
"""
import re

import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

SECONDARY_MOBILE = "custom_secondary_mobile_no"
# DAC's coded party IDs — Customers DAC-CID-####, Suppliers DAC-SID-###. A title matching this is an
# auto/stale ID (even one whose party was since merged away), never something a person would type.
_PARTY_ID_RE = re.compile(r"^DAC-[CS]ID-\d+$")

# Address block shown by get_address_display — on the SO / SI forms, the SO-approval Verify dialog and
# every print. The Address Title is NOT printed here: the print formats already print the party name
# as their own heading ("M/S. …" / "Delivery At : …"), so repeating it as the title duplicated the name.
# The title still shows when *selecting* an address (title_field) and in the new-address prompt. The two
# mobile numbers stay in the box until the print formats are switched to the per-document mobile fields.
ADDRESS_TEMPLATE = (
    "{{ address_line1 }}<br>\n"
    "{% if address_line2 %}{{ address_line2 }}<br>{% endif -%}\n"
    "{{ city }}<br>\n"
    "{% if state %}{{ state }}<br>{% endif -%}\n"
    "{% if pincode %}{{ pincode }}<br>{% endif -%}\n"
    "{{ country }}<br>\n"
    "{% if phone %}{{ _(\"Mobile\") }}: {{ phone }}<br>{% endif -%}\n"
    "{% if custom_secondary_mobile_no %}{{ _(\"Mobile 2\") }}: {{ custom_secondary_mobile_no }}<br>{% endif -%}\n"
    "{% if fax %}{{ _(\"Fax\") }}: {{ fax }}<br>{% endif -%}\n"
    "{% if email_id %}{{ _(\"Email\") }}: {{ email_id }}<br>{% endif -%}\n"
)


def setup_fields():
    create_custom_fields({"Address": [
        {"fieldname": SECONDARY_MOBILE, "fieldtype": "Data", "label": "Secondary Mobile No.",
         "options": "Phone", "insert_after": "phone", "allow_in_quick_entry": 1,
         "description": "An alternate mobile number for this address, besides Phone. Shown on both "
                        "billing and shipping addresses."},
    ]}, update=True)
    # Show the Address Title as the record's title — form header AND, the point of it, the Link-field
    # dropdown when picking an address (so a blank/auto name doesn't hide which address it is).
    _ps_doctype("title_field", "address_title", "Data")
    _ps_doctype("show_title_field_in_link", "1", "Check")
    # Surface the Title in the inline "new Address" prompt. (The secondary mobile carries
    # allow_in_quick_entry on the Custom Field itself, above — a Property Setter can't set it there.)
    _ps_field("address_title", "allow_in_quick_entry", "1", "Check")
    # Two mobile numbers in the prompt: the standard Phone becomes "Mobile No." and joins the quick
    # entry, next to the Secondary Mobile. Property Setter (label only) — no core file / flow change.
    _ps_field("phone", "label", "Mobile No.", "Data")
    _ps_field("phone", "allow_in_quick_entry", "1", "Check")
    # Address block (no title now — the print prints the name itself) via the one default template.
    setup_address_template()
    # The per-document billing/shipping mobile fields were dropped (not useful) — remove any that exist.
    remove_doc_mobile_fields()


def _ps_doctype(prop, value, prop_type):
    frappe.make_property_setter(
        {"doctype": "Address", "doctype_or_field": "DocType", "property": prop,
         "value": value, "property_type": prop_type}, validate_fields_for_doctype=False)


def _ps_field(fieldname, prop, value, prop_type):
    frappe.make_property_setter(
        {"doctype": "Address", "doctype_or_field": "DocField", "fieldname": fieldname,
         "property": prop, "value": value, "property_type": prop_type}, validate_fields_for_doctype=False)


def _first_party_link(links):
    """First Customer / Supplier (doctype, id) in an address's links table."""
    for l in links or []:
        dt = l.get("link_doctype") if isinstance(l, dict) else getattr(l, "link_doctype", None)
        nm = l.get("link_name") if isinstance(l, dict) else getattr(l, "link_name", None)
        if dt in ("Customer", "Supplier") and nm:
            return dt, nm
    return None, None


def set_title_from_party(doc, method=None):
    """Address before_validate: default the Address Title to the party's NAME, not its coded ID. With
    DAC's coded Customer / Supplier naming ERPNext fills the title with the ID (DAC-CID-…); replace it
    with the real name on a new or re-saved address. A genuinely typed title (not blank, not a party
    ID) is left exactly as the user set it."""
    dt, nm = _first_party_link(doc.get("links"))
    if not nm:
        return
    name_field = "customer_name" if dt == "Customer" else "supplier_name"
    party_name = (frappe.db.get_value(dt, nm, name_field) or "").strip()
    if not party_name:
        return
    cur = (doc.get("address_title") or "").strip()
    is_auto = ((not cur) or cur == nm or bool(_PARTY_ID_RE.match(cur))
               or bool(frappe.db.exists("Customer", cur)) or bool(frappe.db.exists("Supplier", cur)))
    if is_auto and cur != party_name:
        doc.address_title = party_name


def backfill_titles():
    """Existing addresses: a title that is blank or just the party's ID (even a stale ID) → the
    Customer / Supplier NAME. A human-typed title is left alone. Field only — no rename. Returns count."""
    cust_name = {c.name: (c.customer_name or "").strip()
                 for c in frappe.get_all("Customer", fields=["name", "customer_name"])}
    supp_name = {s.name: (s.supplier_name or "").strip()
                 for s in frappe.get_all("Supplier", fields=["name", "supplier_name"])}
    party_ids = set(cust_name) | set(supp_name)

    first_link, title_of = {}, {}
    for r in frappe.db.sql("""
        SELECT a.name, a.address_title, dl.link_doctype, dl.link_name
        FROM `tabAddress` a
        LEFT JOIN `tabDynamic Link` dl ON dl.parent = a.name AND dl.parenttype = 'Address'
            AND dl.link_doctype IN ('Customer', 'Supplier')
        ORDER BY a.name, dl.idx
    """, as_dict=True):
        title_of[r.name] = r.address_title
        if r.name not in first_link and r.link_name:
            first_link[r.name] = (r.link_doctype, r.link_name)

    count = 0
    for name, cur_title in title_of.items():
        cur = (cur_title or "").strip()
        link = first_link.get(name)
        if link:
            dt, pid = link
            party_name = cust_name.get(pid, "") if dt == "Customer" else supp_name.get(pid, "")
            if not party_name:
                continue
            is_auto = (not cur) or cur == pid or cur in party_ids or bool(_PARTY_ID_RE.match(cur))
            if is_auto and cur != party_name:
                frappe.db.set_value("Address", name, "address_title", party_name, update_modified=False)
                count += 1
        elif not cur:
            # no party link and no title — fall back to the docname (the party name on old addresses)
            frappe.db.set_value("Address", name, "address_title", name, update_modified=False)
            count += 1
    return count


# ---- Address block across every document, via the default template ----
def setup_address_template():
    """Keep the default (India) Address Template as ADDRESS_TEMPLATE above, so get_address_display renders
    the same block everywhere (SO / SI forms, the SO-approval Verify dialog, prints). Applied by this app
    — it edits a DB Address Template record, not any frappe / erpnext file, and GST e-invoice / e-way bill
    read the structured address fields, not this display HTML, so they are untouched. Idempotent: only
    writes when the template differs from ours."""
    name = frappe.db.get_value("Address Template", {"is_default": 1})
    if not name:
        return
    current = (frappe.db.get_value("Address Template", name, "template") or "").strip()
    if current != ADDRESS_TEMPLATE.strip():
        frappe.db.set_value("Address Template", name, "template", ADDRESS_TEMPLATE)


# Every main document's stored address HTML and the Address link field it comes from. Billing is
# `address_display` on all of them; sales docs also carry a shipping block.
_REFRESH = [
    ("Quotation", [("customer_address", "address_display"), ("shipping_address_name", "shipping_address")]),
    ("Sales Order", [("customer_address", "address_display"), ("shipping_address_name", "shipping_address")]),
    ("Delivery Note", [("customer_address", "address_display"), ("shipping_address_name", "shipping_address")]),
    ("Sales Invoice", [("customer_address", "address_display"), ("shipping_address_name", "shipping_address")]),
    ("Purchase Order", [("supplier_address", "address_display")]),
    ("Purchase Invoice", [("supplier_address", "address_display")]),
    ("Purchase Receipt", [("supplier_address", "address_display")]),
]


def refresh_draft_order_addresses():
    """Re-render the stored billing / shipping address HTML on DRAFT documents (Quotation, SO, DN, SI,
    PO, PI, PR), so existing drafts pick up the backfilled titles + the extended template. SUBMITTED
    documents are left exactly as printed (a historical record). Only the display field is updated —
    never the document's modified stamp or docstatus. Returns a per-doctype count."""
    from frappe.contacts.doctype.address.address import get_address_display

    cache = {}

    def disp(addr):
        if not addr:
            return None
        if addr not in cache:
            try:
                cache[addr] = get_address_display(addr)
            except Exception:
                cache[addr] = None
        return cache[addr]

    totals = {}
    for dt, pairs in _REFRESH:
        meta = frappe.get_meta(dt)
        pairs = [(lf, df) for lf, df in pairs if meta.has_field(lf) and meta.has_field(df)]
        if not pairs:
            continue
        count = 0
        for row in frappe.get_all(dt, filters={"docstatus": 0}, fields=["name"] + [lf for lf, _ in pairs]):
            updates = {}
            for lf, df in pairs:
                html = disp(row.get(lf))
                if html is not None:
                    updates[df] = html
            if updates:
                frappe.db.set_value(dt, row.name, updates, update_modified=False)
                count += 1
        totals[dt] = count
    return totals


# ---- Cleanup: the per-document billing/shipping mobile fields were dropped (not useful) ----
_DOC_MOBILE_DOCTYPES = ("Quotation", "Sales Order", "Delivery Note", "Sales Invoice",
                        "Purchase Order", "Purchase Invoice", "Purchase Receipt")
_DOC_MOBILE_FIELDS = ("custom_billing_mobile", "custom_billing_mobile_2",
                      "custom_shipping_mobile", "custom_shipping_mobile_2")


def remove_doc_mobile_fields():
    """Delete the per-document billing / shipping mobile fields from every main document — they were not
    useful (user, 03-12-2026). Idempotent: skips any already gone. Returns how many were removed."""
    removed = 0
    for dt in _DOC_MOBILE_DOCTYPES:
        for fn in _DOC_MOBILE_FIELDS:
            name = frappe.db.get_value("Custom Field", {"dt": dt, "fieldname": fn})
            if name:
                frappe.delete_doc("Custom Field", name, ignore_permissions=True, force=True)
                removed += 1
    if removed:
        frappe.clear_cache()
    return removed
