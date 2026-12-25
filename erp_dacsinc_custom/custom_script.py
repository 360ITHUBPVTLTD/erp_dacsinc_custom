import frappe

# The one stock warehouse this company actually fulfils and produces from.
# Availability, coverage and every "can this go out now" check are counted
# here only — stock in other locations (POS counters, other stores) is real
# but not usable for an order. Named once so the widget's own per-item loop
# and the raw-material pool lookup it feeds can never drift apart.
MAIN_WAREHOUSE = "VV Puram - IND"

# A Material Request Item row that asks for RAW MATERIAL (for a BOM on its
# Sales Order), as opposed to a request for a line the order SELLS — the same
# test _rm_stock_pools applies to Purchase Receipt rows: Procurement Purpose
# when it's set, otherwise "not tied to a sold line of this same item". An
# item can be both on one order (fabric red is sold outright AND consumed by
# Item 2 with BOM), and a request for the sold line covers nothing the BOM
# needs. Expects the Material Request Item aliased as `mri`.
_RM_MR_ROW_SQL = """(
    mri.custom_procurement_purpose = 'Raw Material'
    OR (IFNULL(mri.custom_procurement_purpose, '') = ''
        AND NOT EXISTS (SELECT 1 FROM `tabSales Order Item` soi_rm
                        WHERE soi_rm.name = mri.sales_order_item
                          AND soi_rm.item_code = mri.item_code))
)"""


def copy_custom_fields(doc, method):
    if doc.custom_tax_rate:
        update_tax_child(doc)





# def item_after_insert(doc, method):
#     doc.description = ''
#     if doc.custom_tax_rate:
#         update_tax_child(doc)

# def item_after_insert(doc, method):
#     # Set description safely
#     if not doc.description:
#         doc.db_set("description", doc.item_name)

#     # Update children
#     update_tax_child(doc)
#     update_barcode_child(doc)

#     # Create prices ONLY if valid
#     if doc.custom_standard_selling_price is not None:
#         create_or_update_item_price(doc, "Selling", doc.custom_standard_selling_price)

#     if doc.custom_standard_buying_price is not None:
#         create_or_update_item_price(doc, "Buying", doc.custom_standard_buying_price)

# def item_on_update(doc, method):
#     update_barcode_child(doc)

#     doc_before = doc.get_doc_before_save()
#     if not doc_before:
#         return

#     if doc.custom_standard_selling_price != doc_before.custom_standard_selling_price:
#         if doc.custom_standard_selling_price is not None:
#             create_or_update_item_price(
#                 doc, "Selling", doc.custom_standard_selling_price
#             )

#     if doc.custom_standard_buying_price != doc_before.custom_standard_buying_price:
#         if doc.custom_standard_buying_price is not None:
#             create_or_update_item_price(
#                 doc, "Buying", doc.custom_standard_buying_price
#             )
# def create_or_update_item_price(doc, price_type, rate):
#     if rate is None:
#         return

#     price_list_name = f"Standard {price_type}"

#     item_price = frappe.db.get_value(
#         "Item Price",
#         {"item_code": doc.name, "price_list": price_list_name},
#         "name"
#     )

#     if item_price:
#         frappe.db.set_value(
#             "Item Price",
#             item_price,
#             "price_list_rate",
#             rate
#         )
#     else:
#         ip = frappe.new_doc("Item Price")
#         ip.item_code = doc.name
#         ip.price_list = price_list_name
#         ip.price_list_rate = rate
#         ip.insert(ignore_permissions=True)

# def item_before_save(doc, method):
#     if doc.custom_tax_rate:
#         update_tax_child(doc)


import frappe
import re
from frappe.utils import flt
from erp_dacsinc_custom import merchant_export
def item_before_save(doc, method):
    doc_before = doc.get_doc_before_save()

    # Imported items carry the GST as text ("0.18", "GST 18% - IND%"), which is
    # not an Item Tax Template: the Taxes table built from it would not save.
    for field in ("custom_tax_rate", "custom_alternative_gst_"):
        doc.set(field, normalize_gst_template(doc.get(field)))

    # 1. Check if any tax-related field has changed
    tax_fields = ["custom_tax_rate", "custom_alternative_gst_", "custom_alternative_amount", "custom_charge_item"]
    tax_changed = False

    if not doc_before:
        tax_changed = True # New record
    else:
        for field in tax_fields:
            if doc.get(field) != doc_before.get(field):
                tax_changed = True
                break

    # An item saved before the Exempted rows existed gets them on its next save.
    if not tax_changed and doc.custom_tax_rate and doc.custom_tax_rate != "Non-GST - IND":
        taxes = doc.get("taxes") or []
        tax_changed = (not any(t.item_tax_template == EXEMPTED_TAX_TEMPLATE for t in taxes)
            or any(not t.valid_from for t in taxes)
            # an item saved before the GST 0.1% rows existed gets them too (merchant_export.py)
            or (bool(merchant_export.item_rows(doc))
                and not any(t.item_tax_template == merchant_export.TEMPLATE for t in taxes)))

    # 2. Update Tax Table ONLY if fields changed
    if tax_changed:
        update_tax_child(doc)

    # 3. Calculate POS Price (based on the applicable slab rate)
    if tax_changed or (doc_before and flt(doc.custom_standard_selling_price) != flt(doc_before.custom_standard_selling_price)):
        calculate_and_set_pos_price(doc)

# def item_after_insert(doc, method):
#     # Set description if empty
#     if not doc.description:
#         doc.db_set("description", doc.item_name)
    
    # Sync prices to Item Price List records after creation
#     sync_all_item_prices(doc)

# def item_on_update(doc, method):
#     # Sync prices on every update/save
#     sync_all_item_prices(doc)

# --- Internal Logic ---

def extract_rate_from_string(tax_string):
    if not tax_string: return 0.0
    match = re.search(r"(\d+\.?\d*)", str(tax_string))
    return flt(match.group(1)) if match else 0.0
def calculate_and_set_pos_price(doc):
    """Calculates POS price based on applicable tax slab"""
    selling_price = flt(doc.custom_standard_selling_price)
    threshold = flt(doc.get("custom_alternative_amount"))
    
    # Determine which tax template applies to the current selling price
    applicable_template = doc.custom_tax_rate
    if threshold > 0 and selling_price >= threshold:
        applicable_template = doc.get("custom_alternative_gst_") or doc.custom_tax_rate

    # Extract numeric rate (e.g., 5 from 'GST 5%')
    tax_percent = extract_rate_from_string(applicable_template)
    
    if selling_price > 0:
        doc.custom_pos_price = flt(selling_price / (1 + (tax_percent / 100)), 2)
    else:
        doc.custom_pos_price = 0

# def update_tax_child(doc):
#     """Updates the Item Tax child table (field name 'taxes')"""
#     # Clear existing rows to prevent duplicates on every save
#     doc.set("taxes", [])
    
#     # Add the template selected in the custom_tax_rate field
#     doc.append("taxes", {
#         "item_tax_template": doc.custom_tax_rate
#     })

def sync_all_item_prices(doc):
    """Syncs the prices to Item Price list"""
    prices = [
        ("Standard Selling", doc.custom_standard_selling_price),
        ("Standard Buying", doc.custom_standard_buying_price),
        ("POS Price", doc.custom_pos_price)
    ]
    for price_list, rate in prices:
        if rate is not None:
            sync_price_record(doc.name, price_list, rate)

def sync_price_record(item_code, price_list, rate):
    name = frappe.db.get_value("Item Price", {"item_code": item_code, "price_list": price_list})
    if name:
        frappe.db.set_value("Item Price", name, "price_list_rate", flt(rate), update_modified=True)
    else:
        ip = frappe.new_doc("Item Price")
        ip.item_code = item_code
        ip.price_list = price_list
        ip.price_list_rate = flt(rate)
        ip.insert(ignore_permissions=True)

# --- Standard Hooks ---

# The Barcode field → Barcodes table sync is item_barcode.before_validate (it used to be
# update_barcode_child here, on after_insert / on_update — too late: the row was never saved).
def item_after_insert(doc, method):
    if not doc.description: doc.db_set("description", doc.item_name)
    sync_all_item_prices(doc)
def item_on_update(doc, method):
    sync_all_item_prices(doc)
# --- Reverse Sync (Price List -> Item Master) ---

def item_price_on_update(doc, method):
    """If a user manually changes an Item Price record, update the Item Master field"""
    field_map = {
        "Standard Selling": "custom_standard_selling_price",
        "Standard Buying": "custom_standard_buying_price",
        "POS Price": "custom_pos_price"
    }

    if doc.price_list in field_map:
        target_field = field_map[doc.price_list]
        current_val = frappe.db.get_value("Item", doc.item_code, target_field)

        # Update Item field if different
        if flt(current_val) != flt(doc.price_list_rate):
            frappe.db.set_value("Item", doc.item_code, target_field, flt(doc.price_list_rate))

            # Trigger POS Price recalculation if Standard Selling was the one changed
            if doc.price_list == "Standard Selling":
                tax_rate_str = frappe.db.get_value("Item", doc.item_code, "custom_tax_rate")
                tax_percent = extract_rate_from_string(tax_rate_str)
                new_pos = flt(flt(doc.price_list_rate) / (1 + (tax_percent / 100)), 2)
                
                # Update both the Item Field and the POS Price list record
                frappe.db.set_value("Item", doc.item_code, "custom_pos_price", new_pos)
                sync_price_record(doc.item_code, "POS Price", new_pos)





import frappe

@frappe.whitelist()
def get_bom_data_for_item(item_code):
    """
    Fetches raw BOM data for a given item_code, including child items with extended details,
    and returns it as a list of dictionaries.
    """
    boms = frappe.get_all(
        "BOM",
        filters={"item": item_code, "docstatus": ["in", [0, 1]]},
        fields=["name", "docstatus", "is_active", "is_default"],
        order_by="docstatus desc, modified desc"
    )

    if not boms:
        return []

    for bom in boms:
        # --- MODIFICATION ---
        # Added 'item_name', 'rate', and 'amount' to the fields list.
        bom['items'] = frappe.get_all(
            "BOM Item", 
            filters={"parent": bom.name},
            fields=["item_code", "item_name", "qty", "uom", "rate", "amount"]
        )
        # --- END MODIFICATION ---

    return boms

# def update_tax_child(doc):
#     try:
#         # Clear existing taxes
#         doc.taxes = []

#         # Fetch tax_rate
#         tax_rate = doc.custom_tax_rate  # Assuming this stores your tax template

#         if tax_rate and tax_rate != 'Non-GST - IND':
#             # Add In-State entry
#             doc.append('taxes', {
#                 "tax_category": "In-State",
#                 "item_tax_template": tax_rate
#             })

#             # Add Out-State entry
#             doc.append('taxes', {
#                 "tax_category": "Out-State",
#                 "item_tax_template": tax_rate
#             })

#         # # Always add Non-GST entry
#         # doc.append('taxes', {
#         #     # "tax_category": "Non-GST",
#         #     "item_tax_template": "Non-GST - IND"
#         # })
#         doc.save()
#     except Exception as e:
#         frappe.log_error(f"Error in updating taxes: {str(e)}")


# def update_tax_child(doc):
#     try:
#         # Clear existing taxes
#         doc.taxes = []

#         tax_rate = doc.custom_tax_rate  # Primary GST template
#         alt_tax = doc.get("custom_alternative_gst_") # Slab GST template
#         alt_amount = flt(doc.get("custom_alternative_amount")) # Threshold Amount

#         if tax_rate:
#             if alt_tax and alt_amount > 0:
#                 # SLAB 1: For rates less than custom_alternative_amount
#                 # We set maximum_net_rate to (threshold - 1)
#                 for category in ["In-State", "Out-State"]:
#                     doc.append('taxes', {
#                         "tax_category": category,
#                         "item_tax_template": tax_rate,
#                         "maximum_net_rate": alt_amount - 1
#                     })

#                 # SLAB 2: For rates greater than or equal to custom_alternative_amount
#                 # We set minimum_net_rate to threshold and maximum to 99999
#                 for category in ["In-State", "Out-State"]:
#                     doc.append('taxes', {
#                         "tax_category": category,
#                         "item_tax_template": alt_tax,
#                         "minimum_net_rate": alt_amount,
#                         "maximum_net_rate": 99999
#                     })
#             else:
#                 # Fallback: Normal logic if alternative amount/gst is not provided
#                 if tax_rate != 'Non-GST - IND':
#                     for category in ["In-State", "Out-State"]:
#                         doc.append('taxes', {
#                             "tax_category": category,
#                             "item_tax_template": tax_rate
#                         })

#     except Exception as e:
#         frappe.log_error(f"Error in updating taxes for {doc.name}: {str(e)}")



# A line sold without GST: the user changes that line's Item Tax Template to
# "Exempted - IND" (0%). ERPNext only accepts a template listed on the item for
# the document's Tax Category, so every taxed item carries an Exempted row for
# In-State and Out-State — always AFTER the GST rows, because ERPNext fills a
# line with the first row that fits, and GST must stay the automatic choice.
# ERPNext ignores rows without a price range whenever a ranged row fits the
# line, so on a slab item the Exempted rows and the upper GST rows carry a range
# up to SLAB_UPPER_LIMIT (an upper limit of 0 counts as "no range", and the
# Item form rejects a minimum above the maximum).
EXEMPTED_TAX_TEMPLATE = "Exempted - IND"
CHARGE_TAX_TEMPLATES = ("GST 5% - IND", "GST 12% - IND", "GST 18% - IND", "GST 28% - IND", EXEMPTED_TAX_TEMPLATE)
SLAB_UPPER_LIMIT = 9999999
# ERPNext reads a row with a price range but no Valid From as valid from TODAY, so a
# back-dated Quotation / Order / Invoice found no template. Every row carries this date.
TAX_VALID_FROM = "2023-01-01"


def normalize_gst_template(value):
    """'0.18' / '18' / 'GST 18% - IND%' -> 'GST 18% - IND' when that template exists."""
    if not value or frappe.db.exists("Item Tax Template", value):
        return value
    match = re.search(r"(\d+(?:\.\d+)?)", str(value))
    if not match:
        return value
    rate = flt(match.group(1))
    if 0 < rate < 1:
        rate *= 100
    name = f"GST {flt(rate, 2):g}% - IND"
    return name if frappe.db.exists("Item Tax Template", name) else value


def update_tax_child(doc):
    """Your provided logic with protection"""
    try:
        # Clear existing taxes
        doc.set("taxes", [])

        if doc.get("custom_charge_item"):
            # freight / packing / insurance billed with goods take the goods' rate (docs/charges.md):
            # every GST rate is listed, so the line keeps whichever one is chosen; 5% first (the default)
            for template in CHARGE_TAX_TEMPLATES:
                if frappe.db.exists("Item Tax Template", template):
                    for category in ["In-State", "Out-State"]:
                        doc.append("taxes", {"tax_category": category, "item_tax_template": template})
            for row in merchant_export.item_rows(doc):
                doc.append("taxes", row)
            for row in doc.get("taxes"):
                row.valid_from = TAX_VALID_FROM
            return

        tax_rate = doc.custom_tax_rate  # Primary GST template
        alt_tax = doc.get("custom_alternative_gst_") # Slab GST template
        alt_amount = flt(doc.get("custom_alternative_amount")) # Threshold Amount
        # an item that is itself Exempted already has those rows (a template twice per category is refused)
        exempted = EXEMPTED_TAX_TEMPLATE not in (tax_rate, alt_tax) and frappe.db.exists(
            "Item Tax Template", EXEMPTED_TAX_TEMPLATE)

        if tax_rate:
            # alternate GST equal to the GST rate is no slab (the same template twice per category is refused)
            if alt_tax and alt_tax != tax_rate and alt_amount > 0:
                # SLAB 1: Below threshold
                for category in ["In-State", "Out-State"]:
                    doc.append('taxes', {
                        "tax_category": category,
                        "item_tax_template": tax_rate,
                        "maximum_net_rate": alt_amount - 0.01
                    })

                # SLAB 2: Above or equal to threshold
                for category in ["In-State", "Out-State"]:
                    doc.append('taxes', {
                        "tax_category": category,
                        "item_tax_template": alt_tax,
                        "minimum_net_rate": alt_amount,
                        "maximum_net_rate": SLAB_UPPER_LIMIT
                    })

                if exempted:
                    for category in ["In-State", "Out-State"]:
                        doc.append("taxes", {"tax_category": category,
                            "item_tax_template": EXEMPTED_TAX_TEMPLATE, "maximum_net_rate": SLAB_UPPER_LIMIT})
            else:
                # Fallback: Normal logic
                if tax_rate != 'Non-GST - IND':
                    for category in ["In-State", "Out-State"]:
                        doc.append('taxes', {
                            "tax_category": category,
                            "item_tax_template": tax_rate
                        })
                    if exempted:
                        for category in ["In-State", "Out-State"]:
                            doc.append("taxes", {"tax_category": category,
                                "item_tax_template": EXEMPTED_TAX_TEMPLATE})

        # GST 0.1% (merchant export) last: listed, never picked by itself (merchant_export.py)
        for row in merchant_export.item_rows(doc):
            doc.append("taxes", row)

        for row in doc.get("taxes"):
            row.valid_from = TAX_VALID_FROM

    except Exception as e:
        frappe.log_error(title="Error in update_tax_child", message=frappe.get_traceback())


import frappe

@frappe.whitelist()
def get_customer_contacts(customer):
    """Return all contacts linked to a given customer with phone and email details"""
    return frappe.db.sql("""
        SELECT 
            c.name, 
            c.first_name,
            c.last_name,
            -- Most contacts carry their number as primary *mobile* only (is_primary_phone=0),
            -- so fall back mobile -> phone -> any phone row instead of primary phone alone.
            COALESCE(
                NULLIF(c.mobile_no, ''),
                NULLIF(c.phone, ''),
                (SELECT phone FROM `tabContact Phone` WHERE parent=c.name
                 ORDER BY is_primary_mobile_no DESC, is_primary_phone DESC, idx LIMIT 1)
            ) AS phone,
            COALESCE(
                NULLIF(c.email_id, ''),
                (SELECT email_id FROM `tabContact Email` WHERE parent=c.name
                 ORDER BY is_primary DESC, idx LIMIT 1)
            ) AS email
        FROM `tabContact` c
        INNER JOIN `tabDynamic Link` dl ON dl.parent = c.name
        WHERE dl.link_doctype = 'Customer' AND dl.link_name = %s
    """, (customer,), as_dict=1)




########### warehouse stock and last prices ###########
import frappe

# This is your existing function - no changes needed
@frappe.whitelist()
def get_item_details(item_code, sales_order=None):
    """
    Get available stock, last selling price, sales order info,
    total picked qty (for this SO), picked_qty (actual picked from Pick List Item),
    and open overall picked qty (all Pick Lists).
    """
    warehouse_data = []

    # Get stock balance by warehouse
    stock_entries = frappe.db.sql("""
        SELECT
            sle.warehouse,
            SUM(sle.actual_qty) AS available_qty
        FROM `tabStock Ledger Entry` sle
        WHERE sle.item_code = %s
        GROUP BY sle.warehouse
        HAVING SUM(sle.actual_qty) > 0
    """, (item_code,), as_dict=True)

    total_available_stock = sum([d.available_qty for d in stock_entries]) if stock_entries else 0

    # Get last selling price
    last_price = frappe.db.sql("""
        SELECT
            si_item.base_rate AS last_selling_price
        FROM `tabSales Invoice Item` si_item
        JOIN `tabSales Invoice` si ON si.name = si_item.parent
        WHERE si_item.item_code = %s AND si.docstatus = 1
        ORDER BY si.posting_date DESC
        LIMIT 1
    """, (item_code,), as_dict=True)

    total_qty, delivered_qty, pending_qty = 0, 0, 0
    total_picked, total_picked_qty, open_overall_picked_qty = 0, 0, 0

    if sales_order:
        so_item = frappe.db.get_value("Sales Order Item", {"parent": sales_order, "item_code": item_code}, ["qty", "delivered_qty"], as_dict=True)
        if so_item:
            total_qty = so_item.qty or 0
            delivered_qty = so_item.delivered_qty or 0
            pending_qty = max(total_qty - delivered_qty, 0)

        picked = frappe.db.sql("""
            SELECT SUM(pli.qty) AS total_picked, SUM(pli.picked_qty) AS total_picked_qty
            FROM `tabPick List Item` pli
            JOIN `tabPick List` pl ON pli.parent = pl.name
            WHERE pli.item_code = %s AND pli.sales_order = %s AND pl.docstatus IN (0, 1)
        """, (item_code, sales_order), as_dict=True)
        if picked:
            total_picked = picked[0].total_picked or 0
            total_picked_qty = picked[0].total_picked_qty or 0

    open_pick = frappe.db.sql("""
        SELECT SUM(pli.picked_qty) AS open_picked_qty
        FROM `tabPick List Item` pli
        JOIN `tabPick List` pl ON pli.parent = pl.name
        WHERE pli.item_code = %s AND pl.docstatus IN (0, 1)
    """, (item_code,), as_dict=True)
    if open_pick:
        open_overall_picked_qty = open_pick[0].open_picked_qty or 0

    return {
        "warehouse_data": stock_entries,
        "last_selling_price": last_price[0].last_selling_price if last_price else "N/A",
        "total_available_stock": total_available_stock,
        "total_qty": total_qty,
        "delivered_qty": delivered_qty,
        "pending_qty": pending_qty,
        "total_picked": total_picked,
        "total_picked_qty": total_picked_qty,
        "open_overall_picked_qty": open_overall_picked_qty
    }


# NEW function to get the detailed picklist data for the modal view
@frappe.whitelist()
def get_overall_picklist_details(item_code):
    """
    Get detailed information for all open/submitted pick lists for a given item,
    including Sales Order and Customer details.
    """
    if not item_code:
        return []

    picklist_details = frappe.db.sql("""
        SELECT
            pl.name as pick_list,
            pl.docstatus,
            pli.sales_order,
            so.customer,
            pli.qty,
            pli.picked_qty
        FROM `tabPick List Item` AS pli
        JOIN `tabPick List` AS pl ON pli.parent = pl.name
        LEFT JOIN `tabSales Order` AS so ON pli.sales_order = so.name
        WHERE pli.item_code = %s
          AND pl.docstatus IN (0, 1)  -- Consider only Draft and Submitted Pick Lists
        ORDER BY pl.modified DESC
    """, (item_code,), as_dict=True)

    return picklist_details



import frappe
from frappe import _
from frappe.utils import flt

# ==============================================================================
# 1. MAIN FUNCTION: Gathers all stock, allocation, and incoming PO data.
# ==============================================================================
@frappe.whitelist()
def get_item_stock_details(item_code, sales_order_name):
    """
    Enhanced version. Fetches all data needed for the enhanced UI,
    including details on incoming stock from purchase orders.
    """
    so_item_details = frappe.db.get_value("Sales Order Item", {"parent": sales_order_name, "item_code": item_code}, ["delivered_qty", "qty"], as_dict=True)
    delivered_qty = flt(so_item_details.get('delivered_qty')) if so_item_details else 0
    required_qty = flt(so_item_details.get('qty')) if so_item_details else 0

    # Get available physical stock
    warehouse_stock = frappe.db.sql("""
        SELECT warehouse, actual_qty FROM `tabBin` WHERE item_code = %s AND actual_qty > 0
    """, (item_code,), as_dict=True)
    total_available_stock = sum(flt(w.get('actual_qty')) for w in warehouse_stock)

    # Get quantities picked for the current Sales Order (Submitted and Draft)
    picked_for_current_so = frappe.db.sql("""
        SELECT
            SUM(CASE WHEN pl.docstatus = 1 THEN pli.picked_qty ELSE 0 END) as picked_submitted_qty,
            SUM(CASE WHEN pl.docstatus = 0 THEN pli.qty ELSE 0 END) as picked_draft_qty
        FROM `tabPick List Item` pli JOIN `tabPick List` pl ON pli.parent = pl.name
        WHERE pli.item_code = %s AND pli.sales_order = %s
    """, (item_code, sales_order_name), as_dict=True)
    
    picked_submitted_qty_so = flt(picked_for_current_so[0].get('picked_submitted_qty')) if picked_for_current_so else 0
    picked_draft_qty_so = flt(picked_for_current_so[0].get('picked_draft_qty')) if picked_for_current_so else 0

    # Get stock reserved for other open Sales Orders
    reserved_for_others_qty = frappe.db.sql("""
        SELECT SUM(pli.qty)
        FROM `tabPick List Item` pli
        JOIN `tabPick List` pl ON pli.parent = pl.name
        JOIN `tabSales Order Item` so_item ON pli.sales_order = so_item.parent AND pli.item_code = so_item.item_code
        WHERE pli.item_code = %(item_code)s
          AND pli.sales_order != %(sales_order_name)s
          AND pl.docstatus = 1
          AND so_item.delivered_qty < so_item.qty
    """, {"item_code": item_code, "sales_order_name": sales_order_name}, as_list=True)
    
    reserved_for_others_qty = flt(reserved_for_others_qty[0][0]) if reserved_for_others_qty and reserved_for_others_qty[0] else 0

    # NEW: Get incoming stock from open Purchase Orders
    incoming_stock_details = get_incoming_stock_details(item_code)
    total_incoming_qty = sum(flt(po.get('pending_qty')) for po in incoming_stock_details)

    return {
        "delivered_qty": delivered_qty,
        "required_qty": required_qty,
        "warehouse_stock": warehouse_stock,
        "total_available_stock": total_available_stock,
        "picked_submitted_qty_so": picked_submitted_qty_so,
        "picked_draft_qty_so": picked_draft_qty_so,
        "reserved_for_others_qty": reserved_for_others_qty,
        "incoming_stock": incoming_stock_details, # List of POs
        "total_incoming_qty": total_incoming_qty,   # Sum of pending PO quantities
    }

# ==============================================================================
# 2. NEW HELPER FUNCTION: Gets details of incoming stock from open POs.
# ==============================================================================
@frappe.whitelist()
def get_incoming_stock_details(item_code):
    """
    Returns a list of submitted, non-closed Purchase Orders for a given item.
    """
    return frappe.db.sql("""
        SELECT
            po.name as po_name,
            po.supplier,
            po_item.qty as ordered_qty,
            po_item.received_qty,
            (po_item.qty - po_item.received_qty) as pending_qty,
            po_item.schedule_date
        FROM `tabPurchase Order Item` as po_item
        JOIN `tabPurchase Order` as po ON po_item.parent = po.name
        WHERE
            po_item.item_code = %(item_code)s
            AND po.docstatus = 1 -- Submitted
            AND po.status NOT IN ('Closed', 'Cancelled', 'Completed')
        ORDER BY
            po_item.schedule_date ASC
    """, {"item_code": item_code}, as_dict=True)

# ==============================================================================
# 3. HELPER FUNCTION: Gets details for the "Manage Allocation" dialog.
# ==============================================================================
@frappe.whitelist()
def get_conflicting_picklists(item_code, current_sales_order):
    """
    Returns the list of Pick Lists reserving stock for other orders.
    """
    return frappe.db.sql("""
        SELECT
            pl.name as pick_list_name,
            pli.sales_order,
            so.customer,
            pli.qty
        FROM `tabPick List Item` AS pli
        JOIN `tabPick List` AS pl ON pli.parent = pl.name
        JOIN `tabSales Order` AS so ON pli.sales_order = so.name
        JOIN `tabSales Order Item` AS soi ON pli.sales_order = soi.parent AND pli.item_code = soi.item_code
        WHERE
            pli.item_code = %(item_code)s
            AND pli.sales_order != %(current_sales_order)s
            AND pl.docstatus = 1
            AND soi.delivered_qty < soi.qty
        ORDER BY
            so.transaction_date ASC
    """, {"item_code": item_code, "current_sales_order": current_sales_order}, as_dict=True)

# ==============================================================================
# 4. ACTION FUNCTION: Cancels a Pick List to release stock.
# ==============================================================================
@frappe.whitelist()
def release_stock_from_picklist(picklist_name):
    """
    Cancels the specified pick list to free up reserved stock.
    """
    try:
        picklist_doc = frappe.get_doc("Pick List", picklist_name)
        picklist_doc.check_permission("cancel")
        if picklist_doc.docstatus != 1:
            frappe.throw(_(f"Pick List {picklist_name} is not in a 'Submitted' state."))
        
        picklist_doc.cancel()
        frappe.db.commit() # Important to commit the change
        return {"status": "success", "message": _(f"Successfully cancelled Pick List <strong>{picklist_name}</strong>. Stock released.")}
    except Exception as e:
        frappe.log_error(message=frappe.get_traceback(), title="Pick List Cancellation Error")
        return {"status": "error", "message": _(f"Could not cancel Pick List: {str(e)}")}




@frappe.whitelist()
def get_stock_reservations(sales_order, item_code=None):
    """
    Fetch stock reservations for a given Sales Order.
    If item_code is provided, filter reservations for that item only.
    Includes item_name from the Item doctype.
    """
    try:
        # Base SQL and args
        sql = """
            SELECT 
                sre.creation AS date, 
                sre.warehouse, 
                sre.reserved_qty, 
                sre.voucher_qty, 
                sre.status, 
                sre.item_code,
                i.item_name
            FROM `tabStock Reservation Entry` sre
            LEFT JOIN `tabItem` i ON i.name = sre.item_code
            WHERE sre.voucher_no = %s
            AND sre.status != 'Cancelled'
        """
        args = [sales_order]

        # Add item_code filter if provided
        if item_code:
            sql += " AND sre.item_code = %s"
            args.append(item_code)

        # Order by creation descending
        sql += " ORDER BY sre.creation DESC"

        reservations = frappe.db.sql(sql, tuple(args), as_dict=True)
    except Exception:
        # fallback if table doesn't exist
        reservations = []

    return reservations

import frappe
import json
from frappe.utils import flt


# @frappe.whitelist()
# def get_item_stock_details_bulk(item_codes, sales_order_name):
#     """
#     FINAL MERGED VERSION
#     Aggregated stock details for a list of items in the context of a Sales Order.
    
#     Includes:
#     1. Global Warehouse Stock
#     2. SO-Specific Stock Reservation (Received vs Delivered logic)
#     3. Pick List Status (Reserved for This SO vs Conflicts/Others)
#     4. Incoming Stock (Purchase Orders + Embroidery Work Orders)
#     5. RM Procurement Status (BOM breakdown linked to specific SO-POs)
#     """

#     if isinstance(item_codes, str):
#         item_codes = json.loads(item_codes)
#     if not isinstance(item_codes, list):
#         frappe.throw("Invalid item_codes format. Expected a list.")

#     # 1. Fetch Context
#     try:
#         so_doc = frappe.get_doc("Sales Order", sales_order_name) if sales_order_name else None
#     except frappe.DoesNotExistError:
#         so_doc = None

#     so_items_list = so_doc.items if so_doc else []
#     so_items_map = {i.item_code: i for i in so_items_list}
#     results = {}

#     for item_code in item_codes:
#         so_item = so_items_map.get(item_code, frappe._dict())

#         # =========================================================
#         # 2. BASIC METRICS
#         # =========================================================
#         required_qty = flt(so_item.qty or 0)
#         delivered_qty = flt(so_item.delivered_qty or 0)
#         warehouse = so_item.warehouse or (so_doc.set_warehouse if so_doc else None)
#         bom_no = so_item.bom_no if so_item else None
#         stock_uom = so_item.stock_uom or frappe.db.get_value("Item", item_code, "stock_uom")

#         # =========================================================
#         # 3. PHYSICAL WAREHOUSE STOCK
#         # =========================================================
#         warehouse_stock = frappe.db.sql("""
#             SELECT warehouse, actual_qty 
#             FROM `tabBin` 
#             WHERE item_code = %s AND actual_qty > 0
#             ORDER BY actual_qty DESC
#         """, item_code, as_dict=1)

#         total_available_stock = sum(flt(w.actual_qty) for w in warehouse_stock)

#         # =========================================================
#         # 4. COMPLETED RECEIPTS (Standard PR + Subcontracting Receipt)
#         # =========================================================
#         # Determine how much stock currently in the warehouse was specifically 
#         # "Received" for this Sales Order history.
#         completed_receipt_docs = frappe.db.sql("""
#             (
#                 -- 1. STANDARD PURCHASE RECEIPT
#                 SELECT 
#                     pr.name AS pr_name, '' AS sr_name,
#                     pri.purchase_order AS po_name, pri.sales_order AS so_name,
#                     pr.posting_date, pri.received_qty, pr.is_subcontracted
#                 FROM `tabPurchase Receipt Item` pri
#                 JOIN `tabPurchase Receipt` pr ON pri.parent = pr.name
#                 WHERE pri.item_code = %(item)s AND pri.sales_order = %(so_name)s
#                 AND pr.docstatus = 1 AND pr.is_subcontracted = 0
#             )
#             UNION
#             (
#                 -- 2. SUBCONTRACTING RECEIPT
#                 SELECT 
#                     '' AS pr_name, scr.name AS sr_name,
#                     scri.purchase_order AS po_name, poi.sales_order AS so_name,
#                     scr.posting_date, scri.qty AS received_qty, 1 AS is_subcontracted
#                 FROM `tabSubcontracting Receipt Item` scri
#                 JOIN `tabSubcontracting Receipt` scr ON scri.parent = scr.name
#                 JOIN `tabPurchase Order Item` poi ON scri.purchase_order_item = poi.name
#                 WHERE scri.item_code = %(item)s AND scr.docstatus = 1 AND poi.sales_order = %(so_name)s
#             )
#             ORDER BY posting_date DESC
#         """, {"so_name": sales_order_name, "item": item_code}, as_dict=1)

#         total_historical_received_for_so = sum(flt(r.received_qty) for r in completed_receipt_docs)
        
#         # Calculate Net "Remaining" Stock specifically for this SO
#         total_delivered_from_this_so = sum(flt(i.delivered_qty) for i in so_items_list if i.item_code == item_code)
#         remaining_so_specific_stock = max(0, total_historical_received_for_so - total_delivered_from_this_so)
        
#         # Partition logic:
#         # If we have 10 available globally, and 2 are specifically remaining for this SO,
#         # Then Received_For_SO = 2, General_Stock = 8.
#         received_for_so_qty = min(remaining_so_specific_stock, total_available_stock)
#         general_stock_qty = max(0, total_available_stock - received_for_so_qty)

#         # =========================================================
#         # 5. PICK LIST STATUS
#         # =========================================================
#         # A. For THIS Sales Order
#         picked_for_this_so_details = frappe.db.sql("""
#             SELECT 
#                 pl.name AS pick_list_name, pl.docstatus, pl.per_delivered, 
#                 pl.delivery_status, pli.qty, pli.picked_qty
#             FROM `tabPick List Item` pli
#             JOIN `tabPick List` pl ON pli.parent = pl.name
#             WHERE pli.sales_order = %s AND pli.item_code = %s AND pl.docstatus < 2
#         """, (sales_order_name, item_code), as_dict=1)

#         picked_draft_qty_so = sum(flt(p.qty) for p in picked_for_this_so_details if p.docstatus == 0)
#         picked_submitted_qty_so_actual = sum(flt(p.picked_qty) for p in picked_for_this_so_details if p.docstatus == 1)
#         picked_submitted_undelivered_qty = sum(
#             flt(p.picked_qty) * (1 - flt(p.per_delivered or 0) / 100)
#             for p in picked_for_this_so_details if p.docstatus == 1
#         )

#         # B. For OTHERS (Conflicts)
#         if sales_order_name:
#             picked_for_others_details = frappe.db.sql("""
#                 SELECT pl.name AS pick_list_name, pl.customer, pli.sales_order, 'Submitted' AS status,
#                        (pli.picked_qty * (100 - IFNULL(pl.per_delivered, 0)) / 100) AS qty
#                 FROM `tabPick List` pl JOIN `tabPick List Item` pli ON pl.name = pli.parent
#                 WHERE pl.docstatus = 1 AND pl.status NOT IN ('Completed', 'Cancelled')
#                   AND pli.item_code = %s AND pli.sales_order != %s
#             """, (item_code, sales_order_name), as_dict=1)
            
#             draft_for_others_details = frappe.db.sql("""
#                 SELECT pl.name AS pick_list_name, pl.customer, pli.sales_order, 'Draft' AS status, pli.qty
#                 FROM `tabPick List Item` pli JOIN `tabPick List` pl ON pli.parent = pl.name
#                 WHERE pl.docstatus = 0 AND pli.item_code = %s AND pli.sales_order != %s
#             """, (item_code, sales_order_name), as_dict=1)
#         else:
#              picked_for_others_details = frappe.db.sql("""
#                 SELECT pl.name AS pick_list_name, pl.customer, pli.sales_order, 'Submitted' AS status,
#                        (pli.picked_qty * (100 - IFNULL(pl.per_delivered, 0)) / 100) AS qty
#                 FROM `tabPick List` pl JOIN `tabPick List Item` pli ON pl.name = pli.parent
#                 WHERE pl.docstatus = 1 AND pl.status NOT IN ('Completed', 'Cancelled') AND pli.item_code = %s
#             """, (item_code,), as_dict=1)
             
#              draft_for_others_details = frappe.db.sql("""
#                 SELECT pl.name AS pick_list_name, pl.customer, pli.sales_order, 'Draft' AS status, pli.qty
#                 FROM `tabPick List Item` pli JOIN `tabPick List` pl ON pli.parent = pl.name
#                 WHERE pl.docstatus = 0 AND pli.item_code = %s
#             """, (item_code,), as_dict=1)

#         picked_for_others_qty = sum(flt(r.qty) for r in picked_for_others_details)
#         draft_qty_for_others = sum(flt(r.qty) for r in draft_for_others_details)
#         conflict_details = picked_for_others_details + draft_for_others_details

#         # =========================================================
#         # 6. INCOMING STOCK
#         # =========================================================
#         incoming_stock = []
#         total_incoming_qty = 0
#         total_incoming_po_count = 0
#         total_incoming_ewo_count = 0

#         # 6A. PURCHASE ORDERS
#         # Merged logic: Checks standard PO Items vs Subcontracted FG Items
#         po_data = frappe.db.sql("""
#             SELECT 
#                 po.name, po.supplier, po.schedule_date, po.is_subcontracted, 
#                 poi.warehouse,
#                 CASE 
#                     WHEN po.is_subcontracted = 1 THEN (poi.fg_item_qty - poi.received_qty) 
#                     ELSE (poi.qty - poi.received_qty) 
#                 END AS pending_qty
#             FROM `tabPurchase Order Item` poi 
#             JOIN `tabPurchase Order` po ON poi.parent = po.name
#             WHERE 
#                 poi.sales_order = %(so)s 
#                 AND po.docstatus = 1
#                 AND (
#                     (po.is_subcontracted=0 AND poi.item_code=%(item)s AND (poi.qty-poi.received_qty)>0)
#                     OR 
#                     (po.is_subcontracted=1 AND poi.fg_item=%(item)s AND (poi.fg_item_qty-poi.received_qty)>0)
#                 )
#         """, {"so": sales_order_name, "item": item_code}, as_dict=1)

#         for row in po_data:
#             pending = flt(row.pending_qty)
#             incoming_stock.append({
#                 "doc_type": "Purchase Order",
#                 "name": row.name,
#                 "info": row.supplier,
#                 "pending_qty": pending,
#                 "warehouse": row.warehouse,
#                 "is_ewo": 0,
#                 "is_subcontracted": row.is_subcontracted
#             })
#             total_incoming_qty += pending
#             total_incoming_po_count += 1

#         # 6B. EMBROIDERY WORK ORDERS
#         # Merged logic: Uses robust joining for SO validation + Extended selection for UI
#         ewo_data = frappe.db.sql("""
#             SELECT 
#                 parent.name, 
#                 parent.date,
#                 parent.purchase_order,
#                 parent.subcontracting_order,
#                 parent.work_type,
#                 /* Detailed Display Info */
#                 parent.panel_jobber, 
#                 parent.panel_stage,
#                 parent.full_piece_jobber, 
#                 parent.full_piece_stage,
                
#                 child.ordered_qty, 
#                 child.received_qty,
#                 child.pending_qty
#             FROM `tabEmbroidery Work Order` parent
#             JOIN `tabEmbroidery Work Order Item` child ON child.parent = parent.name
#             /* Enforce valid SO link via Parent PO Item */
#             JOIN `tabPurchase Order Item` poi ON poi.parent = parent.purchase_order
#             WHERE 
#                 child.item_code = %(item)s 
#                 AND parent.docstatus = 1
#                 AND poi.sales_order = %(so)s
#                 /* Check Standard or Subcontract (FG) Item match */
#                 AND (poi.item_code = child.item_code OR poi.fg_item = child.item_code)
#                 /* Validation: Pending must exist either in column or via calc */
#                 AND (IFNULL(child.pending_qty, 0) > 0 OR (child.ordered_qty - IFNULL(child.received_qty, 0)) > 0)
#         """, {"so": sales_order_name, "item": item_code}, as_dict=1)
        
#         for row in ewo_data:
#             # Check explicit pending_qty first (robust), else calculate
#             if flt(row.pending_qty) > 0:
#                 qty = flt(row.pending_qty)
#             else:
#                 qty = max(0, flt(row.ordered_qty) - flt(row.received_qty))

#             # UI Field mapping
#             if row.work_type == "Full Piece Job Work":
#                 jobber_display = row.full_piece_jobber
#                 stage_display = row.full_piece_stage
#             else:
#                 jobber_display = row.panel_jobber
#                 stage_display = row.panel_stage
            
#             # Combine UI properties
#             incoming_stock.append({
#                 "doc_type": "Embroidery Work Order",
#                 "name": row.name,
#                 "date": row.date,
#                 "work_type": row.work_type,
#                 "info": jobber_display or "Job Work", 
#                 "stage": stage_display,
#                 "po_ref": row.purchase_order,
                
#                 "pending_qty": qty,
#                 "ordered_qty": flt(row.ordered_qty),
#                 "received_qty": flt(row.received_qty),
                
#                 "warehouse": "",
#                 "is_ewo": 1
#             })
#             total_incoming_qty += qty
#             total_incoming_ewo_count += 1

#         # =========================================================
#         # 7. RM PROCUREMENT (BOM ITEMS) - UPDATED
#         # =========================================================
#         rm_procurement_status = {
#             "rm_shortfall_exists": False, 
#             "rm_items_status": [],
#             "fg_shortfall": 0
#         }

#         # CALCULATE FG SHORTFALL (Match the UI Logic: Required - Delivered - Available - Picked)
#         # In your example: (7 - 0) - 1 available = 6 units needing production/material
#         all_res = (picked_submitted_undelivered_qty + picked_draft_qty_so + picked_for_others_qty + draft_qty_for_others)
#         truly_available_fg = max(0, total_available_stock - all_res)
#         fg_remaining_to_plan = (required_qty - delivered_qty) - (picked_submitted_undelivered_qty + picked_draft_qty_so)
#         fg_shortfall = max(0, fg_remaining_to_plan - truly_available_fg)
        
#         rm_procurement_status["fg_shortfall"] = fg_shortfall

#         # Only proceed if we have an actual FG shortfall needing raw materials
#         if bom_no and fg_shortfall > 0:
#             try:
#                 bom_doc = frappe.get_doc("BOM", bom_no)
#                 rm_codes = [i.item_code for i in bom_doc.items]
#                 rm_map = {}
                
#                 for bi in bom_doc.items:
#                     rm_code = bi.item_code
#                     qty_per_fg = flt(bi.stock_qty) if bi.stock_qty else flt(bi.qty)
                    
#                     rm_map[rm_code] = {
#                         "rm_code": rm_code,
#                         "rm_uom": bi.uom or bi.stock_uom,
#                         "rm_needed_for_shortfall": fg_shortfall * qty_per_fg,  # The 6 units x Qty
#                         "rm_required_total": (required_qty - delivered_qty) * qty_per_fg, # The total order qty x Qty
#                         "rm_available_stock": 0,         
#                         "rm_pending_so_linked_total": 0,
#                         "rm_shortfall_total": 0,
#                         "po_documents": []
#                     }

#                 if rm_codes:
#                     # B. Get Global Warehouse Stock
#                     stock_data = frappe.db.sql("""
#                         SELECT item_code, SUM(actual_qty) as qty
#                         FROM `tabBin`
#                         WHERE item_code IN %s AND actual_qty > 0
#                         GROUP BY item_code
#                     """, (tuple(rm_codes),), as_dict=1) # Search globally or specify warehouse
                    
#                     for s in stock_data:
#                         if s.item_code in rm_map:
#                             rm_map[s.item_code]["rm_available_stock"] = flt(s.qty)

#                     # C. SO Specific Procurement Source Check
#                     so_procurement_data = frappe.db.sql("""
#                         SELECT 
#                             source.raw_material_item,
#                             SUM(poi.qty) as total_ordered,
#                             SUM(poi.received_qty) as total_received,
#                             GROUP_CONCAT(DISTINCT source.parent) as po_list
#                         FROM `tabPurchase Order Raw Material Source` source
#                         JOIN `tabPurchase Order Item` poi 
#                             ON poi.parent = source.parent 
#                             AND poi.item_code = source.raw_material_item 
#                         WHERE source.source_sales_order = %s
#                           AND source.raw_material_item IN %s
#                           AND poi.docstatus = 1  
#                         GROUP BY source.raw_material_item
#                     """, (sales_order_name, tuple(rm_codes)), as_dict=1)

#                     for d in so_procurement_data:
#                         rm = rm_map.get(d.raw_material_item)
#                         if rm:
#                             rm["rm_ordered_so_total"] = flt(d.total_ordered)
#                             rm["rm_received_so_total"] = flt(d.total_received)
#                             rm["rm_pending_so_linked_total"] = max(0, flt(d.total_ordered) - flt(d.total_received))
#                             if d.po_list:
#                                 rm["po_documents"] = d.po_list.split(",")

#                 # D. Updated Shortfall Calculation Logic
#                 for rm in rm_map.values():
#                     # Gap = Needed for production - (what we have + what's already on PO)
#                     coverage = rm["rm_available_stock"] + rm["rm_pending_so_linked_total"]
#                     shortfall = max(0, rm["rm_needed_for_shortfall"] - coverage)
#                     rm["rm_shortfall_total"] = shortfall
                    
#                     if shortfall > 0:
#                         rm_procurement_status["rm_shortfall_exists"] = True
#                         rm["status"] = "Shortage"
#                     else:
#                         rm["status"] = "Covered"

#                     rm_procurement_status["rm_items_status"].append(rm)

#             except Exception as e:
#                 frappe.log_error(f"RM Error {item_code}", str(e))
        
#         # =========================================================
#         # 8. FINAL DATA PACKAGING
#         # =========================================================
#         results[item_code] = {
#             # Metrics
#             "required_qty": required_qty,
#             "delivered_qty": delivered_qty,
#             "total_available_stock": total_available_stock,
#             "received_for_so_qty": received_for_so_qty,
#             "general_stock_qty": general_stock_qty,
#             "warehouse_stock": warehouse_stock,
#             "completed_receipt_docs": completed_receipt_docs,

#             # Pick Lists
#             "picked_for_this_so_details": picked_for_this_so_details,
#             "picked_draft_qty_so": picked_draft_qty_so,
#             "picked_submitted_qty_so_actual": picked_submitted_qty_so_actual,
#             "picked_submitted_undelivered_qty": picked_submitted_undelivered_qty,
#             "picked_for_others_qty": picked_for_others_qty,
#             "draft_qty_for_others": draft_qty_for_others,
#             "conflict_details": conflict_details,

#             # Incoming
#             "incoming_stock": incoming_stock,
#             "total_incoming_qty": total_incoming_qty,
#             "total_incoming_po_count": total_incoming_po_count,
#             "total_incoming_ewo_count": total_incoming_ewo_count,
#             "total_incoming_se_count": 0,

#             # RM / BOM
#             "rm_procurement_status": rm_procurement_status,
#             "is_bom_item": bool(bom_no),
            
#             # Context
#             "customer": so_doc.customer if so_doc else None,
#             "warehouse": warehouse,
#             "stock_uom": stock_uom
#         }

#     return results






# @frappe.whitelist()
# def get_item_stock_details_bulk(item_codes, sales_order_name):
#     """
#     FINAL MERGED VERSION
#     Aggregated stock details for a list of items in the context of a Sales Order.
    
#     Includes:
#     1. Global Warehouse Stock
#     2. SO-Specific Stock Reservation (Received vs Delivered logic)
#     3. Pick List Status (Reserved for This SO vs Conflicts/Others)
#     4. Incoming Stock (Purchase Orders + Embroidery Work Orders)
#     5. RM Procurement Status (BOM breakdown linked to specific SO-POs)
#     """

#     if isinstance(item_codes, str):
#         item_codes = json.loads(item_codes)
#     if not isinstance(item_codes, list):
#         frappe.throw("Invalid item_codes format. Expected a list.")

#     # 1. Fetch Context
#     try:
#         so_doc = frappe.get_doc("Sales Order", sales_order_name) if sales_order_name else None
#     except frappe.DoesNotExistError:
#         so_doc = None

#     so_items_list = so_doc.items if so_doc else []
#     from collections import defaultdict

#     so_items_map = defaultdict(list)
#     for i in so_items_list:
#         so_items_map[i.item_code].append(i)
#     results = {}

#     for item_code in item_codes:
#         so_items = so_items_map.get(item_code, [])

#         required_qty = sum(flt(i.qty) for i in so_items)
#         delivered_qty = sum(flt(i.delivered_qty) for i in so_items)

#         # pick BOM & warehouse safely
#         bom_no = next((i.bom_no for i in so_items if i.bom_no), None)
#         warehouse = next((i.warehouse for i in so_items if i.warehouse), None)
#         stock_uom = so_items[0].stock_uom if so_items else frappe.db.get_value("Item", item_code, "stock_uom")


#         # =========================================================
#         # 3. PHYSICAL WAREHOUSE STOCK
#         # =========================================================
#         warehouse_stock = frappe.db.sql("""
#             SELECT warehouse, actual_qty 
#             FROM `tabBin` 
#             WHERE item_code = %s AND actual_qty > 0
#             ORDER BY actual_qty DESC
#         """, item_code, as_dict=1)

#         total_available_stock = sum(flt(w.actual_qty) for w in warehouse_stock)

#         # =========================================================
#         # 4. COMPLETED RECEIPTS (Standard PR + Subcontracting Receipt)
#         # =========================================================
#         # Determine how much stock currently in the warehouse was specifically 
#         # "Received" for this Sales Order history.
#         completed_receipt_docs = frappe.db.sql("""
#             (
#                 -- 1. STANDARD PURCHASE RECEIPT
#                 SELECT 
#                     pr.name AS pr_name, '' AS sr_name,
#                     pri.purchase_order AS po_name, pri.sales_order AS so_name,
#                     pr.posting_date, pri.received_qty, pr.is_subcontracted
#                 FROM `tabPurchase Receipt Item` pri
#                 JOIN `tabPurchase Receipt` pr ON pri.parent = pr.name
#                 WHERE pri.item_code = %(item)s AND pri.sales_order = %(so_name)s
#                 AND pr.docstatus = 1 AND pr.is_subcontracted = 0
#             )
#             UNION
#             (
#                 -- 2. SUBCONTRACTING RECEIPT
#                 SELECT 
#                     '' AS pr_name, scr.name AS sr_name,
#                     scri.purchase_order AS po_name, poi.sales_order AS so_name,
#                     scr.posting_date, scri.qty AS received_qty, 1 AS is_subcontracted
#                 FROM `tabSubcontracting Receipt Item` scri
#                 JOIN `tabSubcontracting Receipt` scr ON scri.parent = scr.name
#                 JOIN `tabPurchase Order Item` poi ON scri.purchase_order_item = poi.name
#                 WHERE scri.item_code = %(item)s AND scr.docstatus = 1 AND poi.sales_order = %(so_name)s
#             )
#             ORDER BY posting_date DESC
#         """, {"so_name": sales_order_name, "item": item_code}, as_dict=1)

#         total_historical_received_for_so = sum(flt(r.received_qty) for r in completed_receipt_docs)
        
#         # Calculate Net "Remaining" Stock specifically for this SO
#         total_delivered_from_this_so = sum(flt(i.delivered_qty) for i in so_items_list if i.item_code == item_code)
#         remaining_so_specific_stock = max(0, total_historical_received_for_so - total_delivered_from_this_so)
        
#         # Partition logic:
#         # If we have 10 available globally, and 2 are specifically remaining for this SO,
#         # Then Received_For_SO = 2, General_Stock = 8.
#         received_for_so_qty = min(remaining_so_specific_stock, total_available_stock)
#         general_stock_qty = max(0, total_available_stock - received_for_so_qty)

#         # =========================================================
#         # 5. PICK LIST STATUS
#         # =========================================================
#         # A. For THIS Sales Order
#         picked_for_this_so_details = frappe.db.sql("""
#             SELECT 
#                 pl.name AS pick_list_name, pl.docstatus, pl.per_delivered, 
#                 pl.delivery_status, pli.qty, pli.picked_qty
#             FROM `tabPick List Item` pli
#             JOIN `tabPick List` pl ON pli.parent = pl.name
#             WHERE pli.sales_order = %s AND pli.item_code = %s AND pl.docstatus < 2
#         """, (sales_order_name, item_code), as_dict=1)

#         picked_draft_qty_so = sum(flt(p.qty) for p in picked_for_this_so_details if p.docstatus == 0)
#         picked_submitted_qty_so_actual = sum(flt(p.picked_qty) for p in picked_for_this_so_details if p.docstatus == 1)
#         picked_submitted_undelivered_qty = sum(
#             flt(p.picked_qty) * (1 - flt(p.per_delivered or 0) / 100)
#             for p in picked_for_this_so_details if p.docstatus == 1
#         )

#         # B. For OTHERS (Conflicts)
#         if sales_order_name:
#             picked_for_others_details = frappe.db.sql("""
#                 SELECT pl.name AS pick_list_name, pl.customer, pli.sales_order, 'Submitted' AS status,
#                        (pli.picked_qty * (100 - IFNULL(pl.per_delivered, 0)) / 100) AS qty
#                 FROM `tabPick List` pl JOIN `tabPick List Item` pli ON pl.name = pli.parent
#                 WHERE pl.docstatus = 1 AND pl.status NOT IN ('Completed', 'Cancelled')
#                   AND pli.item_code = %s AND pli.sales_order != %s
#             """, (item_code, sales_order_name), as_dict=1)
            
#             draft_for_others_details = frappe.db.sql("""
#                 SELECT pl.name AS pick_list_name, pl.customer, pli.sales_order, 'Draft' AS status, pli.qty
#                 FROM `tabPick List Item` pli JOIN `tabPick List` pl ON pli.parent = pl.name
#                 WHERE pl.docstatus = 0 AND pli.item_code = %s AND pli.sales_order != %s
#             """, (item_code, sales_order_name), as_dict=1)
#         else:
#              picked_for_others_details = frappe.db.sql("""
#                 SELECT pl.name AS pick_list_name, pl.customer, pli.sales_order, 'Submitted' AS status,
#                        (pli.picked_qty * (100 - IFNULL(pl.per_delivered, 0)) / 100) AS qty
#                 FROM `tabPick List` pl JOIN `tabPick List Item` pli ON pl.name = pli.parent
#                 WHERE pl.docstatus = 1 AND pl.status NOT IN ('Completed', 'Cancelled') AND pli.item_code = %s
#             """, (item_code,), as_dict=1)
             
#              draft_for_others_details = frappe.db.sql("""
#                 SELECT pl.name AS pick_list_name, pl.customer, pli.sales_order, 'Draft' AS status, pli.qty
#                 FROM `tabPick List Item` pli JOIN `tabPick List` pl ON pli.parent = pl.name
#                 WHERE pl.docstatus = 0 AND pli.item_code = %s
#             """, (item_code,), as_dict=1)

#         picked_for_others_qty = sum(flt(r.qty) for r in picked_for_others_details)
#         draft_qty_for_others = sum(flt(r.qty) for r in draft_for_others_details)
#         conflict_details = picked_for_others_details + draft_for_others_details

#         # =========================================================
#         # 6. INCOMING STOCK
#         # =========================================================
#         incoming_stock = []
#         total_incoming_qty = 0
#         total_incoming_po_count = 0
#         total_incoming_ewo_count = 0

#         # 6A. PURCHASE ORDERS
#         # Merged logic: Checks standard PO Items vs Subcontracted FG Items
#         po_data = frappe.db.sql("""
#             SELECT 
#                 po.name, po.supplier, po.schedule_date, po.is_subcontracted, 
#                 poi.warehouse,
#                 CASE 
#                     WHEN po.is_subcontracted = 1 THEN (poi.fg_item_qty - poi.received_qty) 
#                     ELSE (poi.qty - poi.received_qty) 
#                 END AS pending_qty
#             FROM `tabPurchase Order Item` poi 
#             JOIN `tabPurchase Order` po ON poi.parent = po.name
#             WHERE 
#                 poi.sales_order = %(so)s 
#                 AND po.docstatus = 1
#                 AND (
#                     (po.is_subcontracted=0 AND poi.item_code=%(item)s AND (poi.qty-poi.received_qty)>0)
#                     OR 
#                     (po.is_subcontracted=1 AND poi.fg_item=%(item)s AND (poi.fg_item_qty-poi.received_qty)>0)
#                 )
#         """, {"so": sales_order_name, "item": item_code}, as_dict=1)

#         for row in po_data:
#             pending = flt(row.pending_qty)
#             incoming_stock.append({
#                 "doc_type": "Purchase Order",
#                 "name": row.name,
#                 "info": row.supplier,
#                 "pending_qty": pending,
#                 "warehouse": row.warehouse,
#                 "is_ewo": 0,
#                 "is_subcontracted": row.is_subcontracted
#             })
#             total_incoming_qty += pending
#             total_incoming_po_count += 1

#         # 6B. EMBROIDERY WORK ORDERS
#         # Merged logic: Uses robust joining for SO validation + Extended selection for UI
#         ewo_data = frappe.db.sql("""
#             SELECT 
#                 parent.name, 
#                 parent.date,
#                 parent.purchase_order,
#                 parent.subcontracting_order,
#                 parent.work_type,
#                 /* Detailed Display Info */
#                 parent.panel_jobber, 
#                 parent.panel_stage,
#                 parent.full_piece_jobber, 
#                 parent.full_piece_stage,
                
#                 child.ordered_qty, 
#                 child.received_qty,
#                 child.pending_qty
#             FROM `tabEmbroidery Work Order` parent
#             JOIN `tabEmbroidery Work Order Item` child ON child.parent = parent.name
#             /* Enforce valid SO link via Parent PO Item */
#             JOIN `tabPurchase Order Item` poi ON poi.parent = parent.purchase_order
#             WHERE 
#                 child.item_code = %(item)s 
#                 AND parent.docstatus = 1
#                 AND poi.sales_order = %(so)s
#                 /* Check Standard or Subcontract (FG) Item match */
#                 AND (poi.item_code = child.item_code OR poi.fg_item = child.item_code)
#                 /* Validation: Pending must exist either in column or via calc */
#                 AND (IFNULL(child.pending_qty, 0) > 0 OR (child.ordered_qty - IFNULL(child.received_qty, 0)) > 0)
#         """, {"so": sales_order_name, "item": item_code}, as_dict=1)
        
#         for row in ewo_data:
#             # Check explicit pending_qty first (robust), else calculate
#             if flt(row.pending_qty) > 0:
#                 qty = flt(row.pending_qty)
#             else:
#                 qty = max(0, flt(row.ordered_qty) - flt(row.received_qty))

#             # UI Field mapping
#             if row.work_type == "Full Piece Job Work":
#                 jobber_display = row.full_piece_jobber
#                 stage_display = row.full_piece_stage
#             else:
#                 jobber_display = row.panel_jobber
#                 stage_display = row.panel_stage
            
#             # Combine UI properties
#             incoming_stock.append({
#                 "doc_type": "Embroidery Work Order",
#                 "name": row.name,
#                 "date": row.date,
#                 "work_type": row.work_type,
#                 "info": jobber_display or "Job Work", 
#                 "stage": stage_display,
#                 "po_ref": row.purchase_order,
                
#                 "pending_qty": qty,
#                 "ordered_qty": flt(row.ordered_qty),
#                 "received_qty": flt(row.received_qty),
                
#                 "warehouse": "",
#                 "is_ewo": 1
#             })
#             total_incoming_qty += qty
#             total_incoming_ewo_count += 1

#         # =========================================================
#         # 7. RM PROCUREMENT (BOM ITEMS) - UPDATED
#         # =========================================================
#         rm_procurement_status = {
#             "rm_shortfall_exists": False, 
#             "rm_items_status": [],
#             "fg_shortfall": 0
#         }

#         # CALCULATE FG SHORTFALL (Match the UI Logic: Required - Delivered - Available - Picked)
#         # In your example: (7 - 0) - 1 available = 6 units needing production/material
#         # TOTAL pick impact for this item (already merged-safe)
#         # =========================================================
#         # TRULY AVAILABLE FG (merge-safe)
#         # =========================================================
#         truly_available_fg = max(
#             0,
#             received_for_so_qty
#             + general_stock_qty
#             - picked_for_others_qty
#             - draft_qty_for_others
#         )

        
#         total_picked_for_this_so = picked_submitted_undelivered_qty + picked_draft_qty_so

#         fg_remaining_to_plan = max(
#             0,
#             (required_qty - delivered_qty) - total_picked_for_this_so
#         )

#         fg_shortfall = max(
#             0,
#             fg_remaining_to_plan - truly_available_fg
#         )

#         rm_procurement_status["fg_shortfall"] = fg_shortfall



#         # Only proceed if we have an actual FG shortfall needing raw materials
#         rm_procurement_status = None

#         if bom_no:
#             rm_procurement_status = {
#                 "rm_shortfall_exists": False,
#                 "rm_items_status": [],
#                 "fg_shortfall": fg_shortfall
#             }

#             if fg_shortfall > 0:
                
#                 try:
#                     bom_doc = frappe.get_doc("BOM", bom_no)
#                     rm_codes = [i.item_code for i in bom_doc.items]
#                     rm_map = {}
                    
#                     for bi in bom_doc.items:
#                         rm_code = bi.item_code
#                         qty_per_fg = flt(bi.stock_qty) if bi.stock_qty else flt(bi.qty)
                        
#                         rm_map[rm_code] = {
#                             "rm_code": rm_code,
#                             "rm_uom": bi.uom or bi.stock_uom,
#                             "rm_needed_for_shortfall": fg_shortfall * qty_per_fg,  # The 6 units x Qty
#                             "rm_required_total": required_qty * qty_per_fg,
#                             "rm_available_stock": 0,         
#                             "rm_pending_so_linked_total": 0,
#                             "rm_shortfall_total": 0,
#                             "po_documents": []
#                         }

#                     if rm_codes:
#                         # B. Get Global Warehouse Stock
#                         stock_data = frappe.db.sql("""
#                             SELECT item_code, SUM(actual_qty) as qty
#                             FROM `tabBin`
#                             WHERE item_code IN %s AND actual_qty > 0
#                             GROUP BY item_code
#                         """, (tuple(rm_codes),), as_dict=1) # Search globally or specify warehouse
                        
#                         for s in stock_data:
#                             if s.item_code in rm_map:
#                                 rm_map[s.item_code]["rm_available_stock"] = flt(s.qty)

#                         # C. SO Specific Procurement Source Check
#                         so_procurement_data = frappe.db.sql("""
#                             SELECT 
#                                 source.raw_material_item,
#                                 SUM(poi.qty) as total_ordered,
#                                 SUM(poi.received_qty) as total_received,
#                                 GROUP_CONCAT(DISTINCT source.parent) as po_list
#                             FROM `tabPurchase Order Raw Material Source` source
#                             JOIN `tabPurchase Order Item` poi 
#                                 ON poi.parent = source.parent 
#                                 AND poi.item_code = source.raw_material_item 
#                             WHERE source.source_sales_order = %s
#                             AND source.raw_material_item IN %s
#                             AND poi.docstatus = 1  
#                             GROUP BY source.raw_material_item
#                         """, (sales_order_name, tuple(rm_codes)), as_dict=1)

#                         for d in so_procurement_data:
#                             rm = rm_map.get(d.raw_material_item)
#                             if rm:
#                                 rm["rm_ordered_so_total"] = flt(d.total_ordered)
#                                 rm["rm_received_so_total"] = flt(d.total_received)
#                                 rm["rm_pending_so_linked_total"] = max(0, flt(d.total_ordered) - flt(d.total_received))
#                                 if d.po_list:
#                                     rm["po_documents"] = d.po_list.split(",")

#                     # D. Updated Shortfall Calculation Logic
#                     for rm in rm_map.values():
#                         # Gap = Needed for production - (what we have + what's already on PO)
#                         coverage = rm["rm_available_stock"] + rm["rm_pending_so_linked_total"]
#                         shortfall = max(0, rm["rm_needed_for_shortfall"] - coverage)
#                         rm["rm_shortfall_total"] = shortfall
                        
#                         if shortfall > 0:
#                             rm_procurement_status["rm_shortfall_exists"] = True
#                             rm["status"] = "Shortage"
#                         else:
#                             rm["status"] = "Covered"

#                         rm_procurement_status["rm_items_status"].append(rm)

#                 except Exception as e:
#                     frappe.log_error(f"RM Error {item_code}", str(e))
        
#         # =========================================================
#         # 8. FINAL DATA PACKAGING
#         # =========================================================
#         results[item_code] = {
#             # Metrics
#             "required_qty": required_qty,
#             "delivered_qty": delivered_qty,
#             "total_available_stock": total_available_stock,
#             "received_for_so_qty": received_for_so_qty,
#             "general_stock_qty": general_stock_qty,
#             "warehouse_stock": warehouse_stock,
#             "completed_receipt_docs": completed_receipt_docs,

#             # Pick Lists
#             "picked_for_this_so_details": picked_for_this_so_details,
#             "picked_draft_qty_so": picked_draft_qty_so,
#             "picked_submitted_qty_so_actual": picked_submitted_qty_so_actual,
#             "picked_submitted_undelivered_qty": picked_submitted_undelivered_qty,
#             "picked_for_others_qty": picked_for_others_qty,
#             "draft_qty_for_others": draft_qty_for_others,
#             "conflict_details": conflict_details,

#             # Incoming
#             "incoming_stock": incoming_stock,
#             "total_incoming_qty": total_incoming_qty,
#             "total_incoming_po_count": total_incoming_po_count,
#             "total_incoming_ewo_count": total_incoming_ewo_count,
#             "total_incoming_se_count": 0,

#             # RM / BOM
#             # "rm_procurement_status": rm_procurement_status,
#             # "is_bom_item": bool(bom_no),
#             "is_bom_item": bool(bom_no),
#             "rm_procurement_status": rm_procurement_status if bom_no else None,

            
#             # Context
#             "customer": so_doc.customer if so_doc else None,
#             "warehouse": warehouse,
#             "stock_uom": stock_uom
#         }

#     return results


# import json
# import frappe
# from frappe.utils import flt
# from collections import defaultdict

# @frappe.whitelist()
# def get_item_stock_details_bulk(item_bom_pairs, sales_order_name):
#     if isinstance(item_bom_pairs, str):
#         item_bom_pairs = json.loads(item_bom_pairs)
#     if not isinstance(item_bom_pairs, list):
#         frappe.throw("Invalid item_bom_pairs format. Expected a list.")
        
#     try:
#         so_doc = frappe.get_doc("Sales Order", sales_order_name) if sales_order_name else None
#     except frappe.DoesNotExistError:
#         so_doc = None
    
#     so_items_list = so_doc.items if so_doc else []
    
#     # Group SO items by Item Code and BOM strictly (with trimming)
#     so_groups = defaultdict(list)
#     for i in so_items_list:
#         item_key = (i.item_code or "").strip()
#         bom_key = (i.bom_no or "").strip() or 'no_bom'
#         so_groups[(item_key, bom_key)].append(i)

#     results = {}
#     for pair in item_bom_pairs:
#         # 1. INITIALIZE ALL VARIABLES
#         parts = pair.split('||', 1)
#         item_code = parts[0].strip()
#         bom_key = parts[1].strip()
#         bom_no = bom_key if bom_key != 'no_bom' else None
        
#         total_other_po_qty = 0
#         total_other_po_count = 0
#         other_po_list = []
#         incoming_stock = []
#         total_incoming_qty = 0
#         total_incoming_po_count = 0
#         total_incoming_ewo_count = 0
        
#         # 2. Get Grouped SO Item details
#         so_items = so_groups.get((item_code, bom_key), [])
#         required_qty = sum(flt(i.qty) for i in so_items)
#         delivered_qty = sum(flt(i.delivered_qty) for i in so_items)
#         warehouse = next((i.warehouse for i in so_items if i.warehouse), None)
#         stock_uom = so_items[0].stock_uom if so_items else frappe.db.get_value("Item", item_code, "stock_uom")
        
#         # 3. Physical Stock (tabBin)
#         warehouse_stock = frappe.db.sql("""
#             SELECT warehouse, actual_qty 
#             FROM `tabBin` 
#             WHERE item_code = %s AND actual_qty > 0
#             ORDER BY actual_qty DESC
#         """, item_code, as_dict=1)
#         total_available_stock = sum(flt(w.actual_qty) for w in warehouse_stock)

#         # 4. Receipt History
#         completed_receipt_docs = frappe.db.sql("""
#             (SELECT pr.name AS pr_name, '' AS sr_name, pri.purchase_order AS po_name, pri.sales_order AS so_name, pr.posting_date, pri.received_qty, pr.is_subcontracted FROM `tabPurchase Receipt Item` pri JOIN `tabPurchase Receipt` pr ON pri.parent = pr.name WHERE pri.item_code = %(item)s AND pri.sales_order = %(so_name)s AND pr.docstatus = 1 AND pr.is_subcontracted = 0)
#             UNION
#             (SELECT '' AS pr_name, scr.name AS sr_name, scri.purchase_order AS po_name, poi.sales_order AS so_name, scr.posting_date, scri.qty AS received_qty, 1 AS is_subcontracted FROM `tabSubcontracting Receipt Item` scri JOIN `tabSubcontracting Receipt` scr ON scri.parent = scr.name JOIN `tabPurchase Order Item` poi ON scri.purchase_order_item = poi.name WHERE scri.item_code = %(item)s AND scr.docstatus = 1 AND poi.sales_order = %(so_name)s)
#             ORDER BY posting_date DESC
#         """, {"so_name": sales_order_name, "item": item_code}, as_dict=1)
        
#         total_hist_recv = sum(flt(r.received_qty) for r in completed_receipt_docs)
#         recv_for_so_qty = min(max(0, total_hist_recv - delivered_qty), total_available_stock)
#         general_stock_qty = max(0, total_available_stock - recv_for_so_qty)
        
#         # 5. Pick List Details (Current SO)
#         picked_for_this_so_details = frappe.db.sql("""
#             SELECT
#                 pl.name AS pick_list_name, pl.docstatus, pl.per_delivered,
#                 pl.delivery_status, pli.qty, pli.picked_qty, soi.bom_no
#             FROM `tabPick List Item` pli
#             JOIN `tabPick List` pl ON pli.parent = pl.name
#             JOIN `tabSales Order Item` soi ON pli.sales_order_item = soi.name
#             WHERE pli.sales_order = %s 
#               AND pli.item_code = %s 
#               AND pl.docstatus < 2
#         """, (sales_order_name, item_code), as_dict=1)
#         current_picks = [
#             p for p in picked_for_this_so_details 
#             if (p.bom_no or "").strip() == (bom_no or "").strip()
#         ]

#         picked_draft_qty_so = sum(flt(p.qty) for p in current_picks if p.docstatus == 0)
#         picked_sub_qty_so = sum(flt(p.picked_qty) for p in current_picks if p.docstatus == 1)
#         picked_sub_undelivered = sum(
#             flt(p.picked_qty) * (1 - flt(p.per_delivered or 0) / 100) 
#             for p in current_picks if p.docstatus == 1
#         )
#         # picked_for_this_so_details = frappe.db.sql("""
#         #     SELECT pl.name AS pick_list_name, pl.docstatus, pl.per_delivered, pli.qty, pli.picked_qty
#         #     FROM `tabPick List Item` pli JOIN `tabPick List` pl ON pli.parent = pl.name
#         #     WHERE pli.sales_order = %s AND pli.item_code = %s AND pl.docstatus < 2
#         # """, (sales_order_name, item_code), as_dict=1)

#         picked_draft_qty_so = sum(flt(p.qty) for p in picked_for_this_so_details if p.docstatus == 0)
#         picked_sub_qty_so = sum(flt(p.picked_qty) for p in picked_for_this_so_details if p.docstatus == 1)
#         picked_sub_undelivered = sum(flt(p.picked_qty) * (1 - flt(p.per_delivered or 0) / 100) for p in picked_for_this_so_details if p.docstatus == 1)

#         # 6. Conflicts (Picks for OTHER orders)
#         conflict_details = []
#         if sales_order_name:
#             conflict_sql = """
#                 SELECT pl.name AS pick_list_name, pl.customer, pli.sales_order, pli.sales_order_item AS so_item, 
#                        pl.docstatus, CASE WHEN pl.docstatus=1 THEN 'Submitted' ELSE 'Draft' END AS status, 
#                        pli.qty, pli.picked_qty
#                 FROM `tabPick List Item` pli JOIN `tabPick List` pl ON pl.name = pli.parent
#                 WHERE pli.item_code = %s AND pli.sales_order != %s AND pl.docstatus < 2 
#                 AND pl.status NOT IN ('Completed', 'Cancelled')
#             """
#             conflict_details = frappe.db.sql(conflict_sql, (item_code, sales_order_name), as_dict=1)

#         picked_for_others_qty = sum(flt(r.picked_qty) for r in conflict_details if r.docstatus == 1)
#         draft_qty_for_others = sum(flt(r.qty) for r in conflict_details if r.docstatus == 0)

#         # 7. Incoming Pipeline (POs and EWOs for Current SO)
#         po_data = frappe.db.sql("""
#             SELECT po.name, po.supplier, po.is_subcontracted, MAX(poi.warehouse) AS warehouse,
#                 SUM(CASE WHEN po.is_subcontracted = 1 THEN (poi.fg_item_qty - poi.received_qty) ELSE (poi.qty - poi.received_qty) END) AS pending_qty
#             FROM `tabPurchase Order Item` poi JOIN `tabPurchase Order` po ON poi.parent = po.name
#             WHERE poi.sales_order = %(so)s AND po.docstatus = 1 
#             AND ((po.is_subcontracted=0 AND poi.item_code=%(item)s) OR (po.is_subcontracted=1 AND poi.fg_item=%(item)s))
#             GROUP BY po.name, po.supplier, po.is_subcontracted HAVING pending_qty > 0
#         """, {"so": sales_order_name, "item": item_code}, as_dict=1)

#         for row in po_data:
#             qty = flt(row.pending_qty)
#             incoming_stock.append({"doc_type": "Purchase Order", "name": row.name, "info": row.supplier, "pending_qty": qty, "warehouse": row.warehouse, "is_ewo": 0, "is_subcontracted": row.is_subcontracted})
#             total_incoming_qty += qty
#             total_incoming_po_count += 1
        
#         ewo_data = frappe.db.sql("""
#              SELECT parent.name, parent.date, parent.purchase_order, parent.work_type, parent.panel_jobber, parent.panel_stage, parent.full_piece_jobber, parent.full_piece_stage,
#                 SUM(child.ordered_qty) AS ordered_qty, SUM(child.received_qty) AS received_qty, SUM(IFNULL(child.pending_qty, 0)) AS pending_qty
#             FROM `tabEmbroidery Work Order Item` child JOIN `tabEmbroidery Work Order` parent ON child.parent = parent.name
#             WHERE child.item_code = %(item)s AND parent.docstatus = 1 
#             AND EXISTS (SELECT 1 FROM `tabPurchase Order Item` poi WHERE poi.parent = parent.purchase_order AND poi.sales_order = %(so)s)
#             GROUP BY parent.name, parent.date, parent.purchase_order, parent.work_type, parent.panel_jobber, parent.panel_stage, parent.full_piece_jobber, parent.full_piece_stage
#             HAVING (SUM(IFNULL(child.pending_qty, 0)) > 0 OR SUM(child.ordered_qty - IFNULL(child.received_qty, 0)) > 0)
#         """, {"so": sales_order_name, "item": item_code}, as_dict=1)

#         unique_ewos = set()
#         for row in ewo_data:
#             qty = flt(row.pending_qty) or max(0, flt(row.ordered_qty) - flt(row.received_qty))
#             if qty <= 0: continue
#             jobber = row.full_piece_jobber if row.work_type == "Full Piece Job Work" else row.panel_jobber
#             stage = row.full_piece_stage if row.work_type == "Full Piece Job Work" else row.panel_stage
#             incoming_stock.append({"doc_type": "Embroidery Work Order", "name": row.name, "date": row.date, "work_type": row.work_type, "info": jobber or "Job Work", "stage": stage, "po_ref": row.purchase_order, "pending_qty": qty, "is_ewo": 1})
#             total_incoming_qty += qty
#             unique_ewos.add(row.name)
#         total_incoming_ewo_count = len(unique_ewos)

#         # 8. Incoming Pipeline (POs for OTHER SOs)
#         other_po_data = frappe.db.sql("""
#             SELECT po.name, po.supplier, poi.sales_order, SUM(poi.qty - poi.received_qty) AS pending_qty
#             FROM `tabPurchase Order Item` poi JOIN `tabPurchase Order` po ON poi.parent = po.name
#             WHERE poi.item_code = %(item)s AND po.docstatus = 1 AND (poi.sales_order != %(so)s OR poi.sales_order IS NULL)
#             AND (poi.qty - poi.received_qty) > 0 GROUP BY po.name, po.supplier, poi.sales_order
#         """, {"so": sales_order_name, "item": item_code}, as_dict=1)

#         for row in other_po_data:
#             qty = flt(row.pending_qty)
#             total_other_po_qty += qty
#             other_po_list.append({"name": row.name, "info": row.supplier, "sales_order": row.sales_order or "General Stock", "pending_qty": qty})
#         total_other_po_count = len(other_po_data)

#         # 9. Shortfall & RM Procurement Logic
#         truly_available_fg = max(0, recv_for_so_qty + general_stock_qty - picked_for_others_qty - draft_qty_for_others)
#         fg_remaining_to_plan = max(0, (required_qty - delivered_qty) - picked_sub_undelivered - picked_draft_qty_so)
#         fg_shortfall = max(0, (required_qty - delivered_qty) - truly_available_fg)
        
#         rm_procurement_status = {
#             "rm_shortfall_exists": False,
#             "rm_items_status": [],
#             "fg_shortfall": fg_shortfall
#         }

#         # CALCULATE RAW MATERIALS (If BOM exists)
#         if bom_no and fg_shortfall > 0:
#             try:
#                 bom_doc = frappe.get_doc("BOM", bom_no)
#                 rm_codes = [i.item_code for i in bom_doc.items]
#                 rm_map = {}
#                 for bi in bom_doc.items:
#                     rm_code = bi.item_code
#                     qty_per_fg = flt(bi.stock_qty) if bi.stock_qty else flt(bi.qty)
#                     rm_map[rm_code] = {
#                         "rm_code": rm_code,
#                         "rm_uom": bi.uom or bi.stock_uom,
#                         "rm_needed_for_shortfall": fg_shortfall * qty_per_fg,
#                         "rm_required_total": required_qty * qty_per_fg,
#                         "rm_available_stock": 0,
#                         "rm_pending_so_linked_total": 0,
#                         "rm_shortfall_total": 0,
#                         "po_documents": []
#                     }
                
#                 if rm_codes:
#                     # RM Physical Stock
#                     stock_data = frappe.db.sql("""
#                         SELECT item_code, SUM(actual_qty) as qty
#                         FROM `tabBin`
#                         WHERE item_code IN %s AND actual_qty > 0
#                         GROUP BY item_code
#                     """, (tuple(rm_codes),), as_dict=1)
#                     for s in stock_data:
#                         if s.item_code in rm_map:
#                             rm_map[s.item_code]["rm_available_stock"] = flt(s.qty)
                    
#                     # RM Linked POs (via RM Source table)
#                     so_procurement_data = frappe.db.sql("""
#                         SELECT
#                             source.raw_material_item,
#                             SUM(poi.qty - poi.received_qty) as pending_ordered,
#                             GROUP_CONCAT(DISTINCT source.parent) as po_list
#                         FROM `tabPurchase Order Raw Material Source` source
#                         JOIN `tabPurchase Order Item` poi
#                             ON poi.parent = source.parent
#                             AND poi.item_code = source.raw_material_item
#                         WHERE source.source_sales_order = %s
#                         AND source.raw_material_item IN %s
#                         AND poi.docstatus = 1
#                         GROUP BY source.raw_material_item
#                     """, (sales_order_name, tuple(rm_codes)), as_dict=1)
                    
#                     for d in so_procurement_data:
#                         rm = rm_map.get(d.raw_material_item)
#                         if rm:
#                             rm["rm_pending_so_linked_total"] = max(0, flt(d.pending_ordered))
#                             if d.po_list:
#                                 rm["po_documents"] = d.po_list.split(",")

#                 # Final calculation for each RM item
#                 for rm in rm_map.values():
#                     coverage = rm["rm_available_stock"] + rm["rm_pending_so_linked_total"]
#                     shortfall = max(0, rm["rm_needed_for_shortfall"] - coverage)
#                     rm["rm_shortfall_total"] = shortfall
#                     rm["status"] = "Shortage" if shortfall > 0 else "Covered"
#                     if shortfall > 0:
#                         rm_procurement_status["rm_shortfall_exists"] = True
#                     rm_procurement_status["rm_items_status"].append(rm)
                    
#             except Exception as e:
#                 frappe.log_error(f"RM Breakdown Error {item_code}", str(e))

#         results[pair] = {
#             "item_code": item_code, "required_qty": required_qty, "delivered_qty": delivered_qty,
#             "total_available_stock": total_available_stock, "received_for_so_qty": recv_for_so_qty, "general_stock_qty": general_stock_qty,
#             "warehouse_stock": warehouse_stock, "completed_receipt_docs": completed_receipt_docs,
#             "picked_for_this_so_details": picked_for_this_so_details, "picked_draft_qty_so": picked_draft_qty_so, "picked_submitted_qty_so_actual": picked_sub_qty_so, "picked_submitted_undelivered_qty": picked_sub_undelivered,
#             "picked_for_others_qty": picked_for_others_qty, "draft_qty_for_others": draft_qty_for_others, "conflict_details": conflict_details,
#             "incoming_stock": incoming_stock, "total_incoming_qty": total_incoming_qty, "total_incoming_po_count": total_incoming_po_count, "total_incoming_ewo_count": total_incoming_ewo_count,
#             "total_other_po_qty": total_other_po_qty, "total_other_po_count": total_other_po_count, "other_po_list": other_po_list,
#             "is_bom_item": bool(bom_no), "rm_procurement_status": rm_procurement_status, 
#             "customer": so_doc.customer if so_doc else None, "warehouse": warehouse, "stock_uom": stock_uom
#         }

#     return results

# import json
# import frappe
# from frappe.utils import flt
# from collections import defaultdict

# @frappe.whitelist()
# def get_item_stock_details_bulk(item_bom_pairs, sales_order_name):
#     if isinstance(item_bom_pairs, str):
#         item_bom_pairs = json.loads(item_bom_pairs)
#     if not isinstance(item_bom_pairs, list):
#         frappe.throw("Invalid item_bom_pairs format. Expected a list.")
        
#     try:
#         so_doc = frappe.get_doc("Sales Order", sales_order_name) if sales_order_name else None
#     except frappe.DoesNotExistError:
#         so_doc = None
    
#     so_items_list = so_doc.items if so_doc else []
    
#     # Group SO items by Item Code and BOM strictly (with trimming)
#     so_groups = defaultdict(list)
#     for i in so_items_list:
#         item_key = (i.item_code or "").strip()
#         bom_key = (i.bom_no or "").strip() or 'no_bom'
#         so_groups[(item_key, bom_key)].append(i)

#     results = {}
#     for pair in item_bom_pairs:
#         # 1. INITIALIZE ALL VARIABLES
#         parts = pair.split('||', 1)
#         item_code = parts[0].strip()
#         bom_key = parts[1].strip()
#         bom_no = bom_key if bom_key != 'no_bom' else None
        
#         total_other_po_qty = 0
#         total_other_po_count = 0
#         other_po_list = []
#         incoming_stock = []
#         total_incoming_qty = 0
#         total_incoming_po_count = 0
#         total_incoming_ewo_count = 0
        
#         # 2. Get Grouped SO Item details
#         so_items = so_groups.get((item_code, bom_key), [])
#         required_qty = sum(flt(i.qty) for i in so_items)
#         delivered_qty = sum(flt(i.delivered_qty) for i in so_items)
#         warehouse = next((i.warehouse for i in so_items if i.warehouse), None)
#         stock_uom = so_items[0].stock_uom if so_items else frappe.db.get_value("Item", item_code, "stock_uom")
        
#         # 3. Physical Stock (tabBin)
#         warehouse_stock = frappe.db.sql("""
#             SELECT warehouse, actual_qty 
#             FROM `tabBin` 
#             WHERE item_code = %s AND actual_qty > 0
#             ORDER BY actual_qty DESC
#         """, item_code, as_dict=1)
#         total_available_stock = sum(flt(w.actual_qty) for w in warehouse_stock)

#         # 4. Receipt History
#         completed_receipt_docs = frappe.db.sql("""
#             (SELECT
#                 pr.name AS pr_name,
#                 '' AS sr_name,
#                 pri.purchase_order AS po_name,
#                 pri.sales_order AS so_name,
#                 pr.posting_date,
#                 pri.received_qty,
#                 pr.is_subcontracted,
#                 -- For Purchase Receipts: Fetch supplier from linked Purchase Order
#                 (SELECT po.supplier FROM `tabPurchase Order` po WHERE po.name = pri.purchase_order) AS supplier_name
#             FROM `tabPurchase Receipt Item` pri
#             JOIN `tabPurchase Receipt` pr ON pri.parent = pr.name
#             WHERE pri.item_code = %(item)s
#               AND pri.sales_order = %(so_name)s
#               AND pr.docstatus = 1
#               AND pr.is_subcontracted = 0)

#             UNION ALL -- Use UNION ALL instead of UNION to preserve all matching rows

#             (SELECT
#                 '' AS pr_name,
#                 scr.name AS sr_name,
#                 scri.purchase_order AS po_name,
#                 poi.sales_order AS so_name,
#                 scr.posting_date,
#                 scri.qty AS received_qty,
#                 1 AS is_subcontracted,
#                 -- For Subcontracting Receipts: Fetch supplier from the Subcontracting Receipt itself (which is the jobber)
#                 scr.supplier AS supplier_name
#             FROM `tabSubcontracting Receipt Item` scri
#             JOIN `tabSubcontracting Receipt` scr ON scri.parent = scr.name
#             JOIN `tabPurchase Order Item` poi ON scri.purchase_order_item = poi.name
#             WHERE scri.item_code = %(item)s
#               AND scr.docstatus = 1
#               AND poi.sales_order = %(so_name)s)

#             ORDER BY posting_date DESC
#         """, {"so_name": sales_order_name, "item": item_code}, as_dict=1)
#         total_hist_recv = sum(flt(r.received_qty) for r in completed_receipt_docs)
#         recv_for_so_qty = min(max(0, total_hist_recv - delivered_qty), total_available_stock)
#         general_stock_qty = max(0, total_available_stock - recv_for_so_qty)
        
#         # 5. Pick List Details (Match specifically by BOM to prevent leakage)
#         raw_picks = frappe.db.sql("""
#             SELECT
#                 pl.name AS pick_list_name, pl.docstatus, pl.per_delivered,
#                 pl.delivery_status, pli.qty, pli.picked_qty, soi.bom_no
#             FROM `tabPick List Item` pli
#             JOIN `tabPick List` pl ON pli.parent = pl.name
#             JOIN `tabSales Order Item` soi ON pli.sales_order_item = soi.name
#             WHERE pli.sales_order = %s 
#               AND pli.item_code = %s 
#               AND pl.docstatus < 2
#         """, (sales_order_name, item_code), as_dict=1)
        
#         # Filter: Only picks that match this row's BOM
#         current_picks = [
#             p for p in raw_picks 
#             if (p.bom_no or "").strip() == (bom_key if bom_key != 'no_bom' else "").strip()
#         ]

#         picked_draft_qty_so = sum(flt(p.qty) for p in current_picks if p.docstatus == 0)
#         picked_sub_qty_so_actual = sum(flt(p.picked_qty) for p in current_picks if p.docstatus == 1)
#         picked_sub_undelivered = sum(
#             flt(p.picked_qty) * (1 - flt(p.per_delivered or 0) / 100) 
#             for p in current_picks if p.docstatus == 1
#         )

#         # 6. Conflicts (Picks for OTHER orders)
#         conflict_details = []
#         if sales_order_name:
#             conflict_sql = """
#                 SELECT pl.name AS pick_list_name, pl.customer, pli.sales_order, pli.sales_order_item AS so_item, 
#                        pl.docstatus, CASE WHEN pl.docstatus=1 THEN 'Submitted' ELSE 'Draft' END AS status, 
#                        pli.qty, pli.picked_qty
#                 FROM `tabPick List Item` pli JOIN `tabPick List` pl ON pl.name = pli.parent
#                 WHERE pli.item_code = %s AND pli.sales_order != %s AND pl.docstatus < 2 
#                 AND pl.status NOT IN ('Completed', 'Cancelled')
#             """
#             conflict_details = frappe.db.sql(conflict_sql, (item_code, sales_order_name), as_dict=1)

#         picked_for_others_qty = sum(flt(r.picked_qty) for r in conflict_details if r.docstatus == 1)
#         draft_qty_for_others = sum(flt(r.qty) for r in conflict_details if r.docstatus == 0)

#         # 7. Incoming Pipeline (Current SO POs/EWOs)
#         po_data = frappe.db.sql("""
#             SELECT po.name, po.supplier, po.is_subcontracted, MAX(poi.warehouse) AS warehouse,
#                 SUM(CASE WHEN po.is_subcontracted = 1 THEN (poi.fg_item_qty - poi.received_qty) ELSE (poi.qty - poi.received_qty) END) AS pending_qty
#             FROM `tabPurchase Order Item` poi JOIN `tabPurchase Order` po ON poi.parent = po.name
#             WHERE poi.sales_order = %(so)s AND po.docstatus = 1 
#             AND ((po.is_subcontracted=0 AND poi.item_code=%(item)s) OR (po.is_subcontracted=1 AND poi.fg_item=%(item)s))
#             GROUP BY po.name, po.supplier, po.is_subcontracted HAVING pending_qty > 0
#         """, {"so": sales_order_name, "item": item_code}, as_dict=1)

#         for row in po_data:
#             qty = flt(row.pending_qty)
#             incoming_stock.append({"doc_type": "Purchase Order", "name": row.name, "info": row.supplier, "pending_qty": qty, "warehouse": row.warehouse, "is_ewo": 0, "is_subcontracted": row.is_subcontracted})
#             total_incoming_qty += qty
#             total_incoming_po_count += 1
        
#         ewo_data = frappe.db.sql("""
#              SELECT parent.name, parent.date, parent.purchase_order, parent.work_type, parent.panel_jobber, parent.panel_stage, parent.full_piece_jobber, parent.full_piece_stage,
#                 SUM(child.ordered_qty) AS ordered_qty, SUM(child.received_qty) AS received_qty, SUM(IFNULL(child.pending_qty, 0)) AS pending_qty
#             FROM `tabEmbroidery Work Order Item` child JOIN `tabEmbroidery Work Order` parent ON child.parent = parent.name
#             WHERE child.item_code = %(item)s AND parent.docstatus = 1 
#             AND EXISTS (SELECT 1 FROM `tabPurchase Order Item` poi WHERE poi.parent = parent.purchase_order AND poi.sales_order = %(so)s)
#             GROUP BY parent.name, parent.date, parent.purchase_order, parent.work_type, parent.panel_jobber, parent.panel_stage, parent.full_piece_jobber, parent.full_piece_stage
#             HAVING (SUM(IFNULL(child.pending_qty, 0)) > 0 OR SUM(child.ordered_qty - IFNULL(child.received_qty, 0)) > 0)
#         """, {"so": sales_order_name, "item": item_code}, as_dict=1)

#         unique_ewos = set()
#         for row in ewo_data:
#             qty = flt(row.pending_qty) or max(0, flt(row.ordered_qty) - flt(row.received_qty))
#             if qty <= 0: continue
#             jobber = row.full_piece_jobber if row.work_type == "Full Piece Job Work" else row.panel_jobber
#             stage = row.full_piece_stage if row.work_type == "Full Piece Job Work" else row.panel_stage
#             incoming_stock.append({"doc_type": "Embroidery Work Order", "name": row.name, "date": row.date, "work_type": row.work_type, "info": jobber or "Job Work", "stage": stage, "po_ref": row.purchase_order, "pending_qty": qty, "is_ewo": 1})
#             total_incoming_qty += qty
#             unique_ewos.add(row.name)
#         total_incoming_ewo_count = len(unique_ewos)

#         # 8. Incoming Pipeline (Other SO POs)
#         # other_po_data = frappe.db.sql("""
#         #     SELECT po.name, po.supplier, poi.sales_order, SUM(poi.qty - poi.received_qty) AS pending_qty
#         #     FROM `tabPurchase Order Item` poi JOIN `tabPurchase Order` po ON poi.parent = po.name
#         #     WHERE poi.item_code = %(item)s AND po.docstatus = 1 AND (poi.sales_order != %(so)s OR poi.sales_order IS NULL)
#         #     AND (poi.qty - poi.received_qty) > 0 GROUP BY po.name, po.supplier, poi.sales_order
#         # """, {"so": sales_order_name, "item": item_code}, as_dict=1)

#         # for row in other_po_data:
#         #     qty = flt(row.pending_qty)
#         #     total_other_po_qty += qty
#         #     other_po_list.append({"name": row.name, "info": row.supplier, "sales_order": row.sales_order or "General Stock", "pending_qty": qty})
#         # total_other_po_count = len(other_po_data)

#         # 8. Incoming Pipeline (Other SO POs)
#         other_po_data = frappe.db.sql("""
#             SELECT 
#                 po.name, 
#                 po.supplier, 
#                 poi.sales_order, 
#                 SUM(poi.qty - poi.received_qty) AS pending_qty
#             FROM `tabPurchase Order Item` poi 
#             JOIN `tabPurchase Order` po ON poi.parent = po.name
#             WHERE 
#                 poi.item_code = %(item)s 
#                 AND po.docstatus = 1 
#                 -- CRITICAL FIX: Ensure strictly NOT this Sales Order
#                 AND (poi.sales_order != %(so)s OR poi.sales_order IS NULL OR poi.sales_order = '')
#                 AND (poi.qty - poi.received_qty) > 0 
#             GROUP BY po.name, po.supplier, poi.sales_order
#         """, {"so": sales_order_name, "item": item_code}, as_dict=1)

#         for row in other_po_data:
#             qty = flt(row.pending_qty)
#             total_other_po_qty += qty
#             other_po_list.append({
#                 "name": row.name, 
#                 "info": row.supplier, 
#                 "sales_order": row.sales_order or "General Stock", 
#                 "pending_qty": qty
#             })
#         total_other_po_count = len(other_po_data)

#         # 9. Shortfall & RM Logic
#         # truly_available is what is physically there MINUS what others have already claimed
#         # truly_available_fg = max(0, recv_for_so_qty + general_stock_qty - picked_for_others_qty - draft_qty_for_others)
#         truly_available_fg = max(0, total_available_stock - picked_for_others_qty - draft_qty_for_others)
#         # Shortfall for RM = (Requirement) - (Delivered) - (Physical Stock available to us)
#         pending_fg_for_so = max(0, required_qty - delivered_qty)

#         # `fg_shortfall` is the quantity we must produce after consuming all available stock.
#         fg_shortfall = max(0, pending_fg_for_so - truly_available_fg)
#         # fg_shortfall = max(0, (required_qty - delivered_qty) - truly_available_fg)
        
#         rm_procurement_status = {
#             "rm_shortfall_exists": False,
#             "rm_items_status": [],
#             "fg_shortfall": fg_shortfall
#         }

#         if bom_no:
#             rm_procurement_status = {
#                 "rm_shortfall_exists": False,
#                 "rm_items_status": [],
#                 "fg_shortfall": fg_shortfall
#             }
#             try:
#                 bom_doc = frappe.get_doc("BOM", bom_no)
#                 rm_codes = [i.item_code for i in bom_doc.items]
#                 rm_map = {}
#                 for bi in bom_doc.items:
#                     rm_code = bi.item_code
#                     qty_per_fg = flt(bi.stock_qty) if bi.stock_qty else flt(bi.qty)
#                     rm_map[rm_code] = {
#                         "rm_code": rm_code,
#                         "rm_uom": bi.uom or bi.stock_uom,
#                         "rm_needed_for_shortfall": fg_shortfall * qty_per_fg, # Will be 0 if no shortfall
#                         "rm_required_total": required_qty * qty_per_fg, # For full SO qty
#                         "rm_available_stock": 0,
#                         "rm_pending_so_linked_total": 0,
#                         "rm_shortfall_total": 0,
#                         "po_documents": []
#                     }
                
#                 if rm_codes:
#                     stock_data = frappe.db.sql("""SELECT item_code, SUM(actual_qty) as qty FROM `tabBin` WHERE item_code IN %s AND actual_qty > 0 GROUP BY item_code""", (tuple(rm_codes),), as_dict=1)
#                     for s in stock_data:
#                         if s.item_code in rm_map: rm_map[s.item_code]["rm_available_stock"] = flt(s.qty)
                    
#                     so_procurement_data = frappe.db.sql("""
#                         SELECT source.raw_material_item, SUM(poi.qty - poi.received_qty) as pending_ordered, GROUP_CONCAT(DISTINCT source.parent) as po_list
#                         FROM `tabPurchase Order Raw Material Source` source JOIN `tabPurchase Order Item` poi ON poi.parent = source.parent AND poi.item_code = source.raw_material_item
#                         WHERE source.source_sales_order = %s AND source.raw_material_item IN %s AND poi.docstatus = 1 GROUP BY source.raw_material_item
#                     """, (sales_order_name, tuple(rm_codes)), as_dict=1)
                    
#                     for d in so_procurement_data:
#                         rm = rm_map.get(d.raw_material_item)
#                         if rm:
#                             rm["rm_pending_so_linked_total"] = max(0, flt(d.pending_ordered))
#                             if d.po_list: rm["po_documents"] = d.po_list.split(",")

#                 for rm in rm_map.values():
#                     coverage = rm["rm_available_stock"] + rm["rm_pending_so_linked_total"]
#                     shortfall = max(0, rm["rm_needed_for_shortfall"] - coverage)
#                     rm["rm_shortfall_total"] = shortfall
#                     rm["status"] = "Shortage" if shortfall > 0 else "Covered"
#                     if shortfall > 0: rm_procurement_status["rm_shortfall_exists"] = True
#                     rm_procurement_status["rm_items_status"].append(rm)

#             except Exception as e:
#                 frappe.log_error(f"RM Breakdown Error for {item_code}", str(e))

#         results[pair] = {
#             "item_code": item_code, "required_qty": required_qty, "delivered_qty": delivered_qty,
#             "total_available_stock": total_available_stock, "received_for_so_qty": recv_for_so_qty, "general_stock_qty": general_stock_qty,
#             "warehouse_stock": warehouse_stock, "completed_receipt_docs": completed_receipt_docs,
#             "picked_for_this_so_details": current_picks, # RETURN ONLY MATCHING PICKS
#             "picked_draft_qty_so": picked_draft_qty_so, 
#             "picked_submitted_qty_so_actual": picked_sub_qty_so_actual, 
#             "picked_submitted_undelivered_qty": picked_sub_undelivered,
#             "picked_for_others_qty": picked_for_others_qty, "draft_qty_for_others": draft_qty_for_others, "conflict_details": conflict_details,
#             "incoming_stock": incoming_stock, "total_incoming_qty": total_incoming_qty, "total_incoming_po_count": total_incoming_po_count, "total_incoming_ewo_count": total_incoming_ewo_count,
#             "total_other_po_qty": total_other_po_qty, "total_other_po_count": total_other_po_count, "other_po_list": other_po_list,
#             "is_bom_item": bool(bom_no), "rm_procurement_status": rm_procurement_status, 
#             "customer": so_doc.customer if so_doc else None, "warehouse": warehouse, "stock_uom": stock_uom
#         }

#     return results



# import json
# import frappe
# from frappe.utils import flt
# from collections import defaultdict

# @frappe.whitelist()
# def get_item_stock_details_bulk(item_bom_pairs, sales_order_name):
#     if isinstance(item_bom_pairs, str):
#         item_bom_pairs = json.loads(item_bom_pairs)
#     if not isinstance(item_bom_pairs, list):
#         frappe.throw("Invalid item_bom_pairs format. Expected a list.")
        
#     try:
#         so_doc = frappe.get_doc("Sales Order", sales_order_name) if sales_order_name else None
#     except frappe.DoesNotExistError:
#         so_doc = None
    
#     so_items_list = so_doc.items if so_doc else []
    
#     # Group SO items by Item Code and BOM strictly (with trimming)
#     so_groups = defaultdict(list)
#     for i in so_items_list:
#         item_key = (i.item_code or "").strip()
#         bom_key = (i.bom_no or "").strip() or 'no_bom'
#         so_groups[(item_key, bom_key)].append(i)

#     results = {}
#     for pair in item_bom_pairs:
#         # 1. INITIALIZE ALL VARIABLES
#         parts = pair.split('||', 1)
#         item_code = parts[0].strip()
#         bom_key = parts[1].strip()
#         bom_no = bom_key if bom_key != 'no_bom' else None
        
#         total_other_po_qty = 0
#         total_other_po_count = 0
#         other_po_list = []
#         incoming_stock = []
#         total_incoming_qty = 0
#         total_incoming_po_count = 0
#         total_incoming_ewo_count = 0
        
#         # 2. Get Grouped SO Item details
#         so_items = so_groups.get((item_code, bom_key), [])
#         required_qty = sum(flt(i.qty) for i in so_items)
#         delivered_qty = sum(flt(i.delivered_qty) for i in so_items)
#         warehouse = next((i.warehouse for i in so_items if i.warehouse), None)
#         stock_uom = so_items[0].stock_uom if so_items else frappe.db.get_value("Item", item_code, "stock_uom")
        
#         # 3. Physical Stock (tabBin)
#         warehouse_stock = frappe.db.sql("""
#             SELECT warehouse, actual_qty 
#             FROM `tabBin` 
#             WHERE item_code = %s AND actual_qty > 0
#             ORDER BY actual_qty DESC
#         """, item_code, as_dict=1)
#         total_available_stock = sum(flt(w.actual_qty) for w in warehouse_stock)

#         # 4. Receipt History
#         completed_receipt_docs = frappe.db.sql("""
#             (SELECT
#                 pr.name AS pr_name,
#                 '' AS sr_name,
#                 pri.purchase_order AS po_name,
#                 pri.sales_order AS so_name,
#                 pr.posting_date,
#                 pri.received_qty,
#                 pr.is_subcontracted,
#                 -- For Purchase Receipts: Fetch supplier from linked Purchase Order
#                 (SELECT po.supplier FROM `tabPurchase Order` po WHERE po.name = pri.purchase_order) AS supplier_name
#             FROM `tabPurchase Receipt Item` pri
#             JOIN `tabPurchase Receipt` pr ON pri.parent = pr.name
#             WHERE pri.item_code = %(item)s
#               AND pri.sales_order = %(so_name)s
#               AND pr.docstatus = 1
#               AND pr.is_subcontracted = 0)

#             UNION ALL -- Use UNION ALL instead of UNION to preserve all matching rows

#             (SELECT
#                 '' AS pr_name,
#                 scr.name AS sr_name,
#                 scri.purchase_order AS po_name,
#                 poi.sales_order AS so_name,
#                 scr.posting_date,
#                 scri.qty AS received_qty,
#                 1 AS is_subcontracted,
#                 -- For Subcontracting Receipts: Fetch supplier from the Subcontracting Receipt itself (which is the jobber)
#                 scr.supplier AS supplier_name
#             FROM `tabSubcontracting Receipt Item` scri
#             JOIN `tabSubcontracting Receipt` scr ON scri.parent = scr.name
#             JOIN `tabPurchase Order Item` poi ON scri.purchase_order_item = poi.name
#             WHERE scri.item_code = %(item)s
#               AND scr.docstatus = 1
#               AND poi.sales_order = %(so_name)s)

#             ORDER BY posting_date DESC
#         """, {"so_name": sales_order_name, "item": item_code}, as_dict=1)
#         total_hist_recv = sum(flt(r.received_qty) for r in completed_receipt_docs)
#         recv_for_so_qty = min(max(0, total_hist_recv - delivered_qty), total_available_stock)
#         general_stock_qty = max(0, total_available_stock - recv_for_so_qty)
        
#         # 5. Pick List Details (Match specifically by BOM to prevent leakage)
#         raw_picks = frappe.db.sql("""
#             SELECT
#                 pl.name AS pick_list_name, pl.docstatus, pl.per_delivered,
#                 pl.delivery_status, pli.qty, pli.picked_qty, soi.bom_no
#             FROM `tabPick List Item` pli
#             JOIN `tabPick List` pl ON pli.parent = pl.name
#             JOIN `tabSales Order Item` soi ON pli.sales_order_item = soi.name
#             WHERE pli.sales_order = %s 
#               AND pli.item_code = %s 
#               AND pl.docstatus < 2
#         """, (sales_order_name, item_code), as_dict=1)
        
#         # Filter: Only picks that match this row's BOM
#         current_picks = [
#             p for p in raw_picks 
#             if (p.bom_no or "").strip() == (bom_key if bom_key != 'no_bom' else "").strip()
#         ]

#         picked_draft_qty_so = sum(flt(p.qty) for p in current_picks if p.docstatus == 0)
#         picked_sub_qty_so_actual = sum(flt(p.picked_qty) for p in current_picks if p.docstatus == 1)
#         picked_sub_undelivered = sum(
#             flt(p.picked_qty) * (1 - flt(p.per_delivered or 0) / 100) 
#             for p in current_picks if p.docstatus == 1
#         )

#         # 6. Conflicts (Picks for OTHER orders)
#         conflict_details = []
#         if sales_order_name:
#             conflict_sql = """
#                 SELECT pl.name AS pick_list_name, pl.customer, pli.sales_order, pli.sales_order_item AS so_item, 
#                        pl.docstatus, CASE WHEN pl.docstatus=1 THEN 'Submitted' ELSE 'Draft' END AS status, 
#                        pli.qty, pli.picked_qty
#                 FROM `tabPick List Item` pli JOIN `tabPick List` pl ON pl.name = pli.parent
#                 WHERE pli.item_code = %s AND pli.sales_order != %s AND pl.docstatus < 2 
#                 AND pl.status NOT IN ('Completed', 'Cancelled')
#             """
#             conflict_details = frappe.db.sql(conflict_sql, (item_code, sales_order_name), as_dict=1)

#         picked_for_others_qty = sum(flt(r.picked_qty) for r in conflict_details if r.docstatus == 1)
#         draft_qty_for_others = sum(flt(r.qty) for r in conflict_details if r.docstatus == 0)

#         # 7. Incoming Pipeline (Current SO POs/EWOs)
#         po_data = frappe.db.sql("""
#             SELECT po.name, po.supplier, po.is_subcontracted, MAX(poi.warehouse) AS warehouse,
#                 SUM(CASE WHEN po.is_subcontracted = 1 THEN (poi.fg_item_qty - poi.received_qty) ELSE (poi.qty - poi.received_qty) END) AS pending_qty
#             FROM `tabPurchase Order Item` poi JOIN `tabPurchase Order` po ON poi.parent = po.name
#             WHERE poi.sales_order = %(so)s AND po.docstatus = 1 
#             AND ((po.is_subcontracted=0 AND poi.item_code=%(item)s) OR (po.is_subcontracted=1 AND poi.fg_item=%(item)s))
#             GROUP BY po.name, po.supplier, po.is_subcontracted HAVING pending_qty > 0
#         """, {"so": sales_order_name, "item": item_code}, as_dict=1)

#         for row in po_data:
#             qty = flt(row.pending_qty)
#             incoming_stock.append({"doc_type": "Purchase Order", "name": row.name, "info": row.supplier, "pending_qty": qty, "warehouse": row.warehouse, "is_ewo": 0, "is_subcontracted": row.is_subcontracted})
#             total_incoming_qty += qty
#             total_incoming_po_count += 1
        
#         # ------------- MODIFICATION STARTS HERE ------------------
#         # Modified the query to JOIN with tabSupplier to fetch the supplier_name for the jobber
#         ewo_data = frappe.db.sql("""
#              SELECT
#                 parent.name, parent.date, parent.purchase_order, parent.work_type,
#                 parent.panel_jobber, parent.panel_stage, parent.full_piece_jobber, parent.full_piece_stage,
#                 COALESCE(fp_sup.supplier_name, panel_sup.supplier_name) AS jobber_name,
#                 SUM(child.ordered_qty) AS ordered_qty,
#                 SUM(child.received_qty) AS received_qty,
#                 SUM(IFNULL(child.pending_qty, 0)) AS pending_qty
#             FROM `tabEmbroidery Work Order Item` child
#             JOIN `tabEmbroidery Work Order` parent ON child.parent = parent.name
#             LEFT JOIN `tabSupplier` fp_sup ON parent.full_piece_jobber = fp_sup.name
#             LEFT JOIN `tabSupplier` panel_sup ON parent.panel_jobber = panel_sup.name
#             WHERE
#                 child.item_code = %(item)s AND parent.docstatus = 1
#                 AND EXISTS (SELECT 1 FROM `tabPurchase Order Item` poi WHERE poi.parent = parent.purchase_order AND poi.sales_order = %(so)s)
#             GROUP BY
#                 parent.name, parent.date, parent.purchase_order, parent.work_type,
#                 parent.panel_jobber, parent.panel_stage, parent.full_piece_jobber, parent.full_piece_stage,
#                 jobber_name
#             HAVING (SUM(IFNULL(child.pending_qty, 0)) > 0 OR SUM(child.ordered_qty - IFNULL(child.received_qty, 0)) > 0)
#         """, {"so": sales_order_name, "item": item_code}, as_dict=1)

#         unique_ewos = set()
#         for row in ewo_data:
#             qty = flt(row.pending_qty) or max(0, flt(row.ordered_qty) - flt(row.received_qty))
#             if qty <= 0: continue

#             jobber_id = row.full_piece_jobber if row.work_type == "Full Piece Job Work" else row.panel_jobber
#             jobber_name = row.jobber_name  # Fetched directly from the SQL query
            
#             # Use the fetched name, fallback to the ID if the name is missing
#             info_text = jobber_name if jobber_name else (jobber_id or "Job Work")
            
#             stage = row.full_piece_stage if row.work_type == "Full Piece Job Work" else row.panel_stage
            
#             incoming_stock.append({
#                 "doc_type": "Embroidery Work Order",
#                 "name": row.name,
#                 "date": row.date,
#                 "work_type": row.work_type,
#                 "info": info_text,
#                 "jobber_id": jobber_id, # Keep the original ID as well
#                 "stage": stage,
#                 "po_ref": row.purchase_order,
#                 "pending_qty": qty,
#                 "is_ewo": 1
#             })
#             total_incoming_qty += qty
#             unique_ewos.add(row.name)
#         total_incoming_ewo_count = len(unique_ewos)
#         # ------------- MODIFICATION ENDS HERE --------------------

#         # 8. Incoming Pipeline (Other SO POs)
#         other_po_data = frappe.db.sql("""
#             SELECT 
#                 po.name, 
#                 po.supplier, 
#                 poi.sales_order, 
#                 SUM(poi.qty - poi.received_qty) AS pending_qty
#             FROM `tabPurchase Order Item` poi 
#             JOIN `tabPurchase Order` po ON poi.parent = po.name
#             WHERE 
#                 poi.item_code = %(item)s 
#                 AND po.docstatus = 1 
#                 -- CRITICAL FIX: Ensure strictly NOT this Sales Order
#                 AND (poi.sales_order != %(so)s OR poi.sales_order IS NULL OR poi.sales_order = '')
#                 AND (poi.qty - poi.received_qty) > 0 
#             GROUP BY po.name, po.supplier, poi.sales_order
#         """, {"so": sales_order_name, "item": item_code}, as_dict=1)

#         for row in other_po_data:
#             qty = flt(row.pending_qty)
#             total_other_po_qty += qty
#             other_po_list.append({
#                 "name": row.name, 
#                 "info": row.supplier, 
#                 "sales_order": row.sales_order or "General Stock", 
#                 "pending_qty": qty
#             })
#         total_other_po_count = len(other_po_data)

#         # 9. Shortfall & RM Logic
#         # truly_available is what is physically there MINUS what others have already claimed
#         truly_available_fg = max(0, total_available_stock - picked_for_others_qty - draft_qty_for_others)
#         # Shortfall for RM = (Requirement) - (Delivered) - (Physical Stock available to us)
#         pending_fg_for_so = max(0, required_qty - delivered_qty)

#         # `fg_shortfall` is the quantity we must produce after consuming all available stock.
#         fg_shortfall = max(0, pending_fg_for_so - truly_available_fg)
        
#         rm_procurement_status = {
#             "rm_shortfall_exists": False,
#             "rm_items_status": [],
#             "fg_shortfall": fg_shortfall
#         }

#         if bom_no:
#             rm_procurement_status = {
#                 "rm_shortfall_exists": False,
#                 "rm_items_status": [],
#                 "fg_shortfall": fg_shortfall
#             }
#             try:
#                 bom_doc = frappe.get_doc("BOM", bom_no)
#                 rm_codes = [i.item_code for i in bom_doc.items]
#                 rm_map = {}
#                 for bi in bom_doc.items:
#                     rm_code = bi.item_code
#                     qty_per_fg = flt(bi.stock_qty) if bi.stock_qty else flt(bi.qty)
#                     rm_map[rm_code] = {
#                         "rm_code": rm_code,
#                         "rm_uom": bi.uom or bi.stock_uom,
#                         "rm_needed_for_shortfall": fg_shortfall * qty_per_fg, # Will be 0 if no shortfall
#                         "rm_required_total": required_qty * qty_per_fg, # For full SO qty
#                         "rm_available_stock": 0,
#                         "rm_pending_so_linked_total": 0,
#                         "rm_shortfall_total": 0,
#                         "po_documents": []
#                     }
                
#                 if rm_codes:
#                     stock_data = frappe.db.sql("""SELECT item_code, SUM(actual_qty) as qty FROM `tabBin` WHERE item_code IN %s AND actual_qty > 0 GROUP BY item_code""", (tuple(rm_codes),), as_dict=1)
#                     for s in stock_data:
#                         if s.item_code in rm_map: rm_map[s.item_code]["rm_available_stock"] = flt(s.qty)
                    
#                     so_procurement_data = frappe.db.sql("""
#                         SELECT source.raw_material_item, SUM(poi.qty - poi.received_qty) as pending_ordered, GROUP_CONCAT(DISTINCT source.parent) as po_list
#                         FROM `tabPurchase Order Raw Material Source` source JOIN `tabPurchase Order Item` poi ON poi.parent = source.parent AND poi.item_code = source.raw_material_item
#                         WHERE source.source_sales_order = %s AND source.raw_material_item IN %s AND poi.docstatus = 1 GROUP BY source.raw_material_item
#                     """, (sales_order_name, tuple(rm_codes)), as_dict=1)
                    
#                     for d in so_procurement_data:
#                         rm = rm_map.get(d.raw_material_item)
#                         if rm:
#                             rm["rm_pending_so_linked_total"] = max(0, flt(d.pending_ordered))
#                             if d.po_list: rm["po_documents"] = d.po_list.split(",")

#                 for rm in rm_map.values():
#                     coverage = rm["rm_available_stock"] + rm["rm_pending_so_linked_total"]
#                     shortfall = max(0, rm["rm_needed_for_shortfall"] - coverage)
#                     rm["rm_shortfall_total"] = shortfall
#                     rm["status"] = "Shortage" if shortfall > 0 else "Covered"
#                     if shortfall > 0: rm_procurement_status["rm_shortfall_exists"] = True
#                     rm_procurement_status["rm_items_status"].append(rm)

#             except Exception as e:
#                 frappe.log_error(f"RM Breakdown Error for {item_code}", str(e))

#         results[pair] = {
#             "item_code": item_code, "required_qty": required_qty, "delivered_qty": delivered_qty,
#             "total_available_stock": total_available_stock, "received_for_so_qty": recv_for_so_qty, "general_stock_qty": general_stock_qty,
#             "warehouse_stock": warehouse_stock, "completed_receipt_docs": completed_receipt_docs,
#             "picked_for_this_so_details": current_picks, # RETURN ONLY MATCHING PICKS
#             "picked_draft_qty_so": picked_draft_qty_so, 
#             "picked_submitted_qty_so_actual": picked_sub_qty_so_actual, 
#             "picked_submitted_undelivered_qty": picked_sub_undelivered,
#             "picked_for_others_qty": picked_for_others_qty, "draft_qty_for_others": draft_qty_for_others, "conflict_details": conflict_details,
#             "incoming_stock": incoming_stock, "total_incoming_qty": total_incoming_qty, "total_incoming_po_count": total_incoming_po_count, "total_incoming_ewo_count": total_incoming_ewo_count,
#             "total_other_po_qty": total_other_po_qty, "total_other_po_count": total_other_po_count, "other_po_list": other_po_list,
#             "is_bom_item": bool(bom_no), "rm_procurement_status": rm_procurement_status, 
#             "customer": so_doc.customer if so_doc else None, "warehouse": warehouse, "stock_uom": stock_uom
#         }

#     return results


import json
import frappe
from frappe.utils import flt
from collections import defaultdict

# Where a Subcontract PO's goods are, read from its Subcontracting Order(s) — for display only
# (the Incoming column / View dialog); no quantity or coverage uses it. Most advanced SCO wins.
_SCO_STAGE = {  # SCO status: (rank, text)
    "Open": (2, "SCO made · material not sent"),
    "Partial Material Transferred": (3, "Part material sent to jobber"),
    "Material Transferred": (4, "In production (material with jobber)"),
    "Partially Received": (5, "In production · part received"),
    "Completed": (6, "SCO completed"),
    "Closed": (6, "SCO closed"),
}


def _production_stage_by_po(po_names):
    po_names = tuple({p for p in po_names if p})
    if not po_names:
        return {}
    out = {p: {"stage": "SCO not made yet", "rank": 0, "scos": []} for p in po_names}
    for r in frappe.db.sql("""
        SELECT name, purchase_order, status, docstatus FROM `tabSubcontracting Order`
        WHERE purchase_order IN %(pos)s AND docstatus < 2 ORDER BY creation
    """, {"pos": po_names}, as_dict=1):
        o = out[r.purchase_order]
        o["scos"].append(r.name)
        rank, text = (1, "SCO in draft") if r.docstatus == 0 else _SCO_STAGE.get(r.status, (2, r.status))
        if rank > o["rank"]:
            o["rank"], o["stage"] = rank, text
    return out

def _other_so_demand_by_item(item_codes, sales_order_name):
    """Other open Sales Orders still needing each item — for planning, display only (the Incoming
    Documents dialog). Per order: ordered, delivered, on a Pick List (submitted: picked and not yet
    delivered; draft: its qty) and what is still to pick. Submitted orders not Closed / Completed /
    disabled; lines with nothing left to deliver are left out."""
    item_codes = tuple(i for i in item_codes if i)
    if not item_codes:
        return {}
    out = defaultdict(list)
    for r in frappe.db.sql("""
        SELECT soi.item_code, so.name AS sales_order, so.customer, so.customer_name, so.status,
               so.transaction_date, MIN(IFNULL(soi.delivery_date, so.delivery_date)) AS delivery_date,
               SUM(soi.qty) AS ordered, SUM(soi.delivered_qty) AS delivered,
               SUM(IFNULL(pk.picked, 0)) AS picked, SUM(IFNULL(pk.picked_draft, 0)) AS picked_draft
        FROM `tabSales Order Item` soi
        JOIN `tabSales Order` so ON so.name = soi.parent
        LEFT JOIN (
            SELECT pli.sales_order_item,
                   SUM(CASE WHEN pl.docstatus = 1 THEN GREATEST(IFNULL(pli.picked_qty, 0) - IFNULL(pli.delivered_qty, 0), 0) ELSE 0 END) AS picked,
                   SUM(CASE WHEN pl.docstatus = 0 THEN IFNULL(pli.qty, 0) ELSE 0 END) AS picked_draft
            FROM `tabPick List Item` pli
            JOIN `tabPick List` pl ON pl.name = pli.parent
            WHERE pli.item_code IN %(items)s AND pl.docstatus < 2 AND pl.status NOT IN ('Completed', 'Cancelled')
            GROUP BY pli.sales_order_item
        ) pk ON pk.sales_order_item = soi.name
        WHERE soi.item_code IN %(items)s AND so.docstatus = 1 AND so.name != %(so)s
          AND so.status NOT IN ('Closed', 'Completed')
          AND IFNULL(so.custom_old_record_item_is_disabled, 0) = 0
          AND soi.qty - IFNULL(soi.delivered_qty, 0) > 0
        GROUP BY soi.item_code, so.name, so.customer, so.customer_name, so.status, so.transaction_date
        ORDER BY delivery_date, so.name
    """, {"items": item_codes, "so": sales_order_name or ""}, as_dict=1):
        pending = max(0, flt(r.ordered) - flt(r.delivered))
        r["to_pick"] = max(0, pending - flt(r.picked) - flt(r.picked_draft))
        r["pending"] = pending
        out[r.item_code].append(r)
    # whose Pick Lists hold it and which merchandiser looks after each order (pick_people.py)
    from erp_dacsinc_custom import pick_people
    all_rows = [r for rows in out.values() for r in rows]
    pls = pick_people.open_pick_lists(item_codes, [r.sales_order for r in all_rows])
    pick_people.attach_merchandiser(all_rows)
    for r in all_rows:
        r["pick_lists"] = pls.get((r.sales_order, r.item_code), [])
    return out


def _so_line_time_rank(line, so_doc=None):
    """Time order of a Sales Order's lines: earliest delivery date first, then row order.
    (docs/so-rm-po-subcontracting-flow.md, "Same item on more than one line")"""
    from frappe.utils import cint, getdate
    d = line.get("delivery_date") or (so_doc.get("delivery_date") if so_doc else None)
    return (getdate(d) if d else getdate("2999-12-31"), cint(line.get("idx")))


def _split_picks_by_line(picks, lines, ewo_qty_line=None, ewo_qty=0):
    """Which line of a split item each Pick List row belongs to, and what each line still needs
    from free stock after its own picks. A row linked to a line (sales_order_item) is that line's;
    an unlinked one (old Pick Lists) fills the lines in time order (`lines` comes sorted),
    oldest Pick List first, the last line taking any excess. Same caps as the widget's own
    picked_sub_undelivered / picked_draft_qty_so."""
    names = [l.name for l in lines]
    outstanding = {l.name: max(0.0, flt(l.qty) - flt(l.delivered_qty)) for l in lines}
    room = dict(outstanding)
    sub, draft, line_of = defaultdict(float), defaultdict(float), {}
    linked = [p for p in picks if p.get("so_line") in room]
    unlinked = sorted((p for p in picks if p.get("so_line") not in room),
                      key=lambda p: (str(p.get("pl_creation") or ""), p.get("pick_list_item") or ""))
    for p in linked + unlinked:
        ln = p.so_line if p.get("so_line") in room else next((n for n in names if room[n] > 0.0005), names[-1])
        line_of[p.pick_list_item] = ln
        if p.docstatus == 1:
            held = max(0.0, flt(p.picked_qty) - flt(p.delivered_qty))
            sub[ln] += held
        else:
            held = flt(p.qty)
            draft[ln] += held
        room[ln] -= held
    pending = {}
    for n in names:
        o = outstanding[n]
        s_ = min(sub[n], o)
        d_ = min(draft[n], max(0.0, o - s_))
        pending[n] = max(0.0, o - s_ - d_ - (flt(ewo_qty) if n == ewo_qty_line else 0))
    return {"line_of": line_of, "pending": pending}


def _split_line_owns(so_item, line_name, group_lines, takes_unlinked):
    """A document row for one line of a split item: its own line's, or — not tied to any of the
    item's lines — the earliest line's (takes_unlinked)."""
    if so_item == line_name:
        return True
    if so_item and so_item in {l.name for l in group_lines}:
        return False
    return takes_unlinked


@frappe.whitelist()
def get_item_stock_details_bulk(item_bom_pairs, sales_order_name):
    if isinstance(item_bom_pairs, str):
        item_bom_pairs = json.loads(item_bom_pairs)
    if not isinstance(item_bom_pairs, list):
        frappe.throw("Invalid item_bom_pairs format. Expected a list.")
        
    try:
        so_doc = frappe.get_doc("Sales Order", sales_order_name) if sales_order_name else None
    except frappe.DoesNotExistError:
        so_doc = None
    
    so_items_list = so_doc.items if so_doc else []

    # Whether this order is already locked to the Delivery Note route or the
    # direct-billing (Sales Invoice + Update Stock) route by an earlier line
    # — used client-side to pre-hide the blocked option in the "Waiting for
    # DN / SI" prompt rather than only failing at submit time (the real
    # enforcement is server-side, see guard_so_fulfillment_route_lock).
    so_route_lock = ""
    if so_doc:
        if _so_has_submitted_dn(so_doc.name):
            so_route_lock = "dn"
        elif _so_has_submitted_stock_si(so_doc.name):
            so_route_lock = "si"

    # Group SO items by Item Code and BOM strictly (with trimming)
    so_groups = defaultdict(list)
    for i in so_items_list:
        item_key = (i.item_code or "").strip()
        bom_key = (i.bom_no or "").strip() or 'no_bom'
        so_groups[(item_key, bom_key)].append(i)

    dn_items = []
    si_items = []
    if so_doc:
        # per_billed / billed_amt come along so the "which Delivery Notes do I
        # invoice" step can offer only what is still billable. Without them a
        # fully-invoiced Delivery Note was offered again and ERPNext rejected
        # the whole attempt with "All these items have already been
        # Invoiced/Returned" — one already-billed document blocking the
        # genuinely unbilled ones selected alongside it.
        dn_items = frappe.db.sql("""
            SELECT dni.name, dni.parent, dn.docstatus, dni.qty, dni.warehouse,
                   dni.so_detail AS sales_order_item,
                   dn.per_billed, dn.status AS dn_status,
                   dni.billed_amt, dni.amount
            FROM `tabDelivery Note Item` dni
            JOIN `tabDelivery Note` dn ON dn.name = dni.parent
            WHERE dni.against_sales_order = %s AND dn.docstatus < 2
        """, so_doc.name, as_dict=True)

        # Qty still to invoice on each Delivery Note row. billed_amt is an
        # AMOUNT, so it is converted back to a qty against the row's own
        # amount — that is what makes a PARTIALLY billed row report the right
        # remainder instead of all-or-nothing.
        for d in dn_items:
            qty = flt(d.qty)
            amount = flt(d.amount)
            billed = flt(d.billed_amt)
            if amount > 0:
                unbilled = qty * max(0.0, (amount - billed)) / amount
            else:
                # No amount to prorate against (a zero-value line): fall back
                # to the parent's own billing percentage.
                unbilled = qty if flt(d.per_billed) < 100 else 0.0
            d["unbilled_qty"] = flt(unbilled, 3)

        si_items = frappe.db.sql("""
            SELECT sii.name, sii.parent, si.docstatus, sii.qty, sii.warehouse, sii.so_detail AS sales_order_item
            FROM `tabSales Invoice Item` sii
            JOIN `tabSales Invoice` si ON si.name = sii.parent
            WHERE sii.sales_order = %s AND si.docstatus < 2
        """, so_doc.name, as_dict=True)

    # Bulk lookups computed once for the whole call, instead of once per
    # pair (or, for the BOM raw-material item_name fallback, once per BOM
    # line) — a Sales Order with many line items used to mean many repeated
    # single-row `Item`/`BOM` fetches for facts that don't change per pair.
    # A key may carry a third part — "ITEM||BOM||<SO Item row>" — to ask for ONE line of an item that is on
    # several lines (see "Same item on more than one line" below); the item / BOM parts are read the same way.
    parsed_pairs = [(p.split('||')[0].strip(), p.split('||')[1].strip()) for p in item_bom_pairs]

    all_pair_item_codes = tuple({ic for ic, _ in parsed_pairs}) or ("",)
    item_master_map = {
        d.name: d for d in frappe.get_all(
            "Item", filters={"name": ["in", all_pair_item_codes]},
            fields=["name", "stock_uom", "item_name", "is_sub_contracted_item", "default_bom"])
    }

    all_bom_nos = tuple({bk for _, bk in parsed_pairs if bk and bk != 'no_bom'})
    bom_items_map = defaultdict(list)
    if all_bom_nos:
        for bi in frappe.get_all(
            "BOM Item", filters={"parent": ["in", all_bom_nos]},
            fields=["parent", "item_code", "item_name", "stock_qty", "qty", "uom", "stock_uom"],
        ):
            bom_items_map[bi.parent].append(bi)

    all_rm_codes = tuple({bi.item_code for rows in bom_items_map.values() for bi in rows})
    rm_item_name_map = {}
    if all_rm_codes:
        rm_item_name_map = {
            d.name: d.item_name for d in frappe.get_all(
                "Item", filters={"name": ["in", all_rm_codes]}, fields=["name", "item_name"])
        }

    # How much of each SOLD item's own stock is actually raw material bought
    # for a BOM. An item can be both — sold directly on one line and consumed
    # by another line's BOM — and that stock cannot serve both. Without this
    # the direct-sale line offered "Pick N more" against the very fabric a
    # Subcontract PO was waiting on, and whichever got picked first starved
    # the other. Same pool the RM Pipeline itself reads (_rm_stock_pools), so
    # the two surfaces can never disagree about who owns a unit.
    from erp_dacsinc_custom.order_flow_api import _rm_stock_pools
    sold_item_rm_pools = (
        _rm_stock_pools(set(all_pair_item_codes), MAIN_WAREHOUSE)
        if all_pair_item_codes != ("",) else {}
    )

    all_pick_blockers = _get_pick_blockers(list(all_pair_item_codes)) if all_pair_item_codes != ("",) else []
    pick_blockers_by_item = defaultdict(list)
    for b in all_pick_blockers:
        pick_blockers_by_item[b.item_code].append(b)

    # Stock sent to a Full Piece jobber straight from a Sales Order (see
    # so_embroidery). No Stock Entry moves it, so it is still in Bin and in
    # total_available_stock: embroidery_held_qty takes it back out, for
    # every order, like a pick reservation. This order's own share is
    # committed to this order the way a submitted pick is, so it also
    # comes off what the line still needs (embroidery_this_so_qty). EWOs are
    # keyed by item, not SO line, so when the same item sits on two lines
    # (with and without a BOM) only the first pair carries it.
    from erp_dacsinc_custom.so_embroidery import held_at_jobber_by_item
    embroidery_held_by_item = (
        held_at_jobber_by_item(all_pair_item_codes) if all_pair_item_codes != ("",) else {}
    )
    so_direct_ewos_by_item = defaultdict(list)
    if so_doc:
        for r in frappe.db.sql("""
            SELECT ewo.name, ewo.date, ewo.status, ewo.full_piece_jobber, ewo.full_piece_stage,
                   sup.supplier_name AS jobber_name, c.item_code, c.item_name,
                   c.ordered_qty, IFNULL(c.received_qty, 0) AS received_qty
            FROM `tabEmbroidery Work Order Item` c
            JOIN `tabEmbroidery Work Order` ewo ON ewo.name = c.parent
            LEFT JOIN `tabSupplier` sup ON sup.name = ewo.full_piece_jobber
            WHERE ewo.docstatus = 1 AND IFNULL(ewo.purchase_order, '') = ''
              AND ewo.saels_order_id = %s
        """, so_doc.name, as_dict=1):
            so_direct_ewos_by_item[r.item_code].append(r)
    so_direct_ewo_claimed = set()
    # Every embroidery trip of this order per item — sent AND received — so
    # the row keeps its history after the goods come back.
    from erp_dacsinc_custom.so_embroidery import embroidery_history_by_item
    so_emb_history = embroidery_history_by_item(so_doc.name) if so_doc else {}

    # Raw material this order may draw is ONE amount per material, but
    # several of the order's BOM lines can need the same material (SO-00144:
    # Item 2 with BOM and Beige T Shirt both use Fabric blue). Comparing each
    # line against the full amount counted the same metres once per line, so
    # both lines read "Covered" off stock that covers one. Lines draw in row
    # order instead — the same order _rm_ready_for_sco tie-breaks lines of
    # one order in — and each shows only what is left after the lines above
    # it. {rm_code: {source: qty already taken}}.
    rm_alloc_used = defaultdict(lambda: defaultdict(float))
    # {rm_code: [(item_code, qty of this order's stock it took)]} — so a later line can
    # name which earlier line used the stock ("20 m used by BBQ Shirt 36 of this order").
    rm_alloc_lines = defaultdict(list)
    # Other open orders still needing each item (planning view in the Incoming dialog; display only).
    other_so_demand = _other_so_demand_by_item(all_pair_item_codes, sales_order_name)

    # Same item on more than one line (same BOM, e.g. two rates). A plain "ITEM||BOM" key answers for
    # all those lines together, as always. "ITEM||BOM||<SO Item row>" answers for that ONE line: its
    # own qty, delivered, Delivery Notes / Invoices and Pick Lists, and the free stock shared out
    # between the lines in time order — earliest delivery date first, then row order. Only the
    # Sales Order page asks this way, and only when an item + BOM is on several lines.
    line_by_name = {i.name: i for i in so_items_list}
    split_groups = {}  # (item, bom_key) -> its lines in time order
    for p in item_bom_pairs:
        bits = p.split('||')
        if len(bits) > 2 and bits[2].strip() in line_by_name:
            gk = (bits[0].strip(), bits[1].strip())
            if gk not in split_groups:
                split_groups[gk] = sorted(so_groups.get(gk, []), key=lambda i: _so_line_time_rank(i, so_doc))
    split_pick_cache = {}  # (item, bom_key) -> {"line_of": {pick_list_item: line}, "pending": {line: qty}}
    # Who shows the order's own Full Piece embroidery (EWOs are per item, not per line): the first key
    # of the item, as before — for a line-split item, its earliest line.
    ewo_claimant = {}
    for p in item_bom_pairs:
        bits = p.split('||')
        ic, gk = bits[0].strip(), (bits[0].strip(), bits[1].strip())
        if ic not in ewo_claimant:
            ewo_claimant[ic] = (split_groups[gk][0].name
                                if len(bits) > 2 and bits[2].strip() in line_by_name and split_groups.get(gk) else p)

    results = {}
    for pair in item_bom_pairs:
        # 1. INITIALIZE ALL VARIABLES
        parts = pair.split('||')
        item_code = parts[0].strip()
        bom_key = parts[1].strip()
        bom_no = bom_key if bom_key != 'no_bom' else None
        line_name = parts[2].strip() if len(parts) > 2 and parts[2].strip() in line_by_name else None
        group_lines = split_groups.get((item_code, bom_key)) if line_name else None
        # Documents not tied to a line (no Sales Order Item link) belong to the item: on a split item
        # they go to its earliest line only, so two lines never both count them.
        takes_unlinked = not line_name or group_lines[0].name == line_name
        
        total_other_po_qty = 0
        total_other_po_qty_draft = 0
        total_other_po_count = 0
        other_po_list = []
        incoming_stock = []
        total_incoming_qty = 0
        total_incoming_po_count = 0
        total_incoming_ewo_count = 0
        
        # 2. Get Grouped SO Item details
        so_items = [line_by_name[line_name]] if line_name else so_groups.get((item_code, bom_key), [])
        required_qty = sum(flt(i.qty) for i in so_items)
        delivered_qty = sum(flt(i.delivered_qty) for i in so_items)
        warehouse = next((i.warehouse for i in so_items if i.warehouse), None)
        stock_uom = so_items[0].stock_uom if so_items else item_master_map.get(item_code, {}).get("stock_uom")
        so_item_names = tuple(i.name for i in so_items) or ("",)
        row_dns = [d for d in dn_items if d.sales_order_item in so_item_names]
        row_sis = [s for s in si_items if s.sales_order_item in so_item_names]
        # Goods delivered then RETURNED come in as negative-qty rows on the Sales Return (an is_return
        # Delivery Note, in dn_items with dn.docstatus < 2). ERPNext nets them out of delivered_qty, so
        # the line would read as still-pending / to-make for the returned qty — but those goods WERE
        # delivered. Add them back so the whole computation below treats the item as delivered; the
        # return is surfaced on its own as `returned_qty` (a count), never deducted from delivered
        # (user, 04-12-2026).
        returned_qty = sum(-flt(d.qty) for d in row_dns if flt(d.qty) < 0)
        delivered_qty = flt(delivered_qty + returned_qty)
        
        # 3. Physical Stock (tabBin)
        # "Available Stock" — and everything it feeds (fg_shortfall, the RM
        # Pipeline's "Needed"/Coverage/Status) — counts only the main stock
        # warehouse: stock sitting in other locations (POS counters, other
        # stores) isn't actually available to fulfill or produce this order.
        # warehouse_stock itself still carries every warehouse, unfiltered,
        # so the UI's "View" breakdown can keep showing where else it sits.
        main_warehouse = MAIN_WAREHOUSE
        warehouse_stock = frappe.db.sql("""
            SELECT warehouse, actual_qty
            FROM `tabBin`
            WHERE item_code = %s AND actual_qty > 0
            ORDER BY actual_qty DESC
        """, item_code, as_dict=1)
        # Rounded to 2dp — the precision this figure is displayed at — so a
        # raw UOM-conversion remainder (e.g. 2.999 instead of a physical
        # 3.000) doesn't silently survive into fg_shortfall and read as a
        # fractional-unit shortage that isn't really there.
        total_available_stock = flt(sum(flt(w.actual_qty) for w in warehouse_stock if w.warehouse == main_warehouse), 2)

        # 4. Receipt History
        # ------------- MODIFICATION STARTS HERE (Receipt History) ------------------
        # Modified both parts of the UNION to fetch supplier_name instead of the ID,
        # along with sales_order_item and bom for filtering.
        raw_completed_receipts = frappe.db.sql("""
            (SELECT
                pr.name AS pr_name,
                '' AS sr_name,
                pri.purchase_order AS po_name,
                pri.sales_order AS so_name,
                pr.posting_date,
                pri.received_qty,
                pr.is_subcontracted,
                pri.warehouse,
                pri.item_name,
                pri.sales_order_item,
                pri.bom,
                pri.custom_procurement_purpose AS procurement_purpose,
                # Fetch supplier NAME from linked Purchase Order
                (SELECT sup.supplier_name
                 FROM `tabPurchase Order` po
                 LEFT JOIN `tabSupplier` sup ON po.supplier = sup.name
                 WHERE po.name = pri.purchase_order) AS supplier
            FROM `tabPurchase Receipt Item` pri
            JOIN `tabPurchase Receipt` pr ON pri.parent = pr.name
            WHERE pri.item_code = %(item)s
              AND pri.sales_order = %(so_name)s
              AND pr.docstatus = 1
              AND pr.is_subcontracted = 0)

            UNION ALL

            (SELECT
                '' AS pr_name,
                scr.name AS sr_name,
                scri.purchase_order AS po_name,
                poi.sales_order AS so_name,
                scr.posting_date,
                scri.qty AS received_qty,
                1 AS is_subcontracted,
                scri.warehouse,
                scri.item_name,
                poi.sales_order_item,
                scri.bom,
                # Fetch supplier NAME from the Subcontracting Receipt
                NULL AS procurement_purpose,
                (SELECT sup.supplier_name FROM `tabSupplier` sup WHERE sup.name = scr.supplier) AS supplier
            FROM `tabSubcontracting Receipt Item` scri
            JOIN `tabSubcontracting Receipt` scr ON scri.parent = scr.name
            JOIN `tabPurchase Order Item` poi ON scri.purchase_order_item = poi.name
            WHERE scri.item_code = %(item)s
              AND scr.docstatus = 1
              AND poi.sales_order = %(so_name)s)

            ORDER BY posting_date DESC
        """, {"so_name": sales_order_name, "item": item_code}, as_dict=1)

        completed_receipt_docs = []
        # Raw material received against this order is NOT supply for the line
        # that SELLS this item. Both look identical from the receipt alone —
        # no sales_order_item, no bom — so a sold line with no BOM counted
        # every RM purchase as its own incoming stock (confirmed live on
        # SAL-ORD-2026-00137: Fabric blue bought as raw material showed as
        # "20 For This SO / 20 Received" against the 33 Meter sold line).
        # Procurement Purpose settles it where it is set; where it is blank
        # (rows predating the field) fall back to the same test the RM
        # allocation uses — is this item a BOM component on this order.
        for r in raw_completed_receipts:
            if (r.get("procurement_purpose") or "") == "Raw Material":
                continue
            if not r.get("procurement_purpose") and not r.sales_order_item and not bom_no:
                if frappe.db.sql("""
                    SELECT 1 FROM `tabSales Order Item` soi
                    JOIN `tabBOM Item` bi ON bi.parent = soi.bom_no
                    WHERE soi.parent = %s AND bi.item_code = %s
                      AND IFNULL(soi.bom_no, '') != '' LIMIT 1
                """, (sales_order_name, item_code)):
                    continue
            if r.sales_order_item:
                if r.sales_order_item in so_item_names:
                    completed_receipt_docs.append(r)
            elif takes_unlinked:
                if bom_no:
                    if r.bom == bom_no:
                        completed_receipt_docs.append(r)
                else:
                    if not r.bom:
                        completed_receipt_docs.append(r)

        # Draft receipts — goods physically noted but the Receipt itself is not
        # submitted, so nothing has posted to the stock ledger yet. Kept out of
        # completed_receipt_docs/total_available_stock (that would overstate
        # real stock) and shown separately, for reference, in the Incoming cell.
        raw_draft_receipts = frappe.db.sql("""
            (SELECT
                pr.name AS pr_name, '' AS sr_name,
                pri.purchase_order AS po_name, pr.posting_date, pri.qty,
                pri.sales_order_item, pri.bom,
                (SELECT sup.supplier_name FROM `tabPurchase Order` po
                 LEFT JOIN `tabSupplier` sup ON po.supplier = sup.name
                 WHERE po.name = pri.purchase_order) AS supplier
            FROM `tabPurchase Receipt Item` pri
            JOIN `tabPurchase Receipt` pr ON pri.parent = pr.name
            WHERE pri.item_code = %(item)s AND pri.sales_order = %(so_name)s
              AND pr.docstatus = 0 AND pr.is_subcontracted = 0)

            UNION ALL

            (SELECT
                '' AS pr_name, scr.name AS sr_name,
                scri.purchase_order AS po_name, scr.posting_date, scri.qty,
                poi.sales_order_item, scri.bom,
                (SELECT sup.supplier_name FROM `tabSupplier` sup WHERE sup.name = scr.supplier) AS supplier
            FROM `tabSubcontracting Receipt Item` scri
            JOIN `tabSubcontracting Receipt` scr ON scri.parent = scr.name
            JOIN `tabPurchase Order Item` poi ON scri.purchase_order_item = poi.name
            WHERE scri.item_code = %(item)s AND scr.docstatus = 0
              AND poi.sales_order = %(so_name)s)

            ORDER BY posting_date DESC
        """, {"so_name": sales_order_name, "item": item_code}, as_dict=1)

        draft_receipt_docs = []
        for r in raw_draft_receipts:
            if r.sales_order_item:
                if r.sales_order_item in so_item_names:
                    draft_receipt_docs.append(r)
            elif takes_unlinked:
                if bom_no:
                    if r.bom == bom_no:
                        draft_receipt_docs.append(r)
                else:
                    if not r.bom:
                        draft_receipt_docs.append(r)
        # ------------- MODIFICATION ENDS HERE (Receipt History) --------------------

        # 5. Pick List Details (Match specifically by BOM to prevent leakage)
        raw_picks = frappe.db.sql("""
            SELECT
                pl.name AS pick_list_name, pl.docstatus, pl.per_delivered,
                pl.delivery_status, pl.status AS pick_status,
                pl.customer, pl.customer_name,
                pli.name AS pick_list_item,
                pli.qty, pli.picked_qty, IFNULL(pli.delivered_qty, 0) AS delivered_qty,
                pli.stock_qty, pli.conversion_factor, pli.uom,
                pli.warehouse, pli.item_name,
                pli.stock_uom, pl.purpose, soi.bom_no,
                pli.sales_order_item AS so_line, pl.creation AS pl_creation
            FROM `tabPick List Item` pli
            JOIN `tabPick List` pl ON pli.parent = pl.name
            LEFT JOIN `tabSales Order Item` soi ON pli.sales_order_item = soi.name
            WHERE pli.sales_order = %s
              AND pli.item_code = %s
              AND pl.docstatus < 2
        """, (sales_order_name, item_code), as_dict=1)

        for p in raw_picks:
            if p.pick_status == "Completed":
                p.delivered_qty = p.picked_qty

        # The BOM filter exists only to separate two lines of the SAME item that use
        # DIFFERENT BOMs. Applied unconditionally it hid real Pick Lists whenever the
        # row's Sales Order Item link was missing, so a pick against the order showed
        # up as "Picked (This SO) = 0". Narrow by BOM only when the order is actually
        # ambiguous, and never drop a row we cannot classify.
        so_boms_for_item = {
            (i.bom_no or "").strip()
            for i in so_items_list
            if (i.item_code or "").strip() == item_code
        }
        want_bom = (bom_key if bom_key != 'no_bom' else "").strip()

        if len(so_boms_for_item) > 1:
            current_picks = [
                p for p in raw_picks
                if p.bom_no is None or (p.bom_no or "").strip() == want_bom
            ]
        else:
            current_picks = list(raw_picks)

        # One line of a split item: only the Pick Lists that are this line's. Linked ones by their
        # Sales Order Item; an unlinked one fills the lines in time order, oldest Pick List first.
        # The other lines' picks stay in other_picks_this_so below, so they still hold their stock.
        if line_name:
            gk = (item_code, bom_key)
            if gk not in split_pick_cache:
                split_pick_cache[gk] = _split_picks_by_line(
                    current_picks, group_lines,
                    ewo_qty_line=ewo_claimant.get(item_code),
                    ewo_qty=sum(max(0, flt(e.ordered_qty) - flt(e.received_qty))
                                for e in so_direct_ewos_by_item.get(item_code, [])))
            line_of = split_pick_cache[gk]["line_of"]
            current_picks = [p for p in current_picks if line_of.get(p.pick_list_item) == line_name]

        # Per Pick List: can a SUBMITTED one still go back to draft (no DN made
        # from it, nothing delivered), which DNs lock it, and how much of a
        # draft one is out at a Full Piece embroidery jobber — for the
        # Picked (This SO) popup's Revert to Draft / AT JOBBER labels.
        if current_picks:
            from erp_dacsinc_custom.so_embroidery import pick_list_revert_state, PL_HOLD_QTY_FIELD, PL_HOLD_EWO_FIELD
            pl_names = list({p.pick_list_name for p in current_picks})
            st = {x["name"]: x for x in pick_list_revert_state([
                {"name": n,
                 "docstatus": next(p.docstatus for p in current_picks if p.pick_list_name == n),
                 "status": next(p.pick_status for p in current_picks if p.pick_list_name == n),
                 "delivered_qty": sum(flt(p.delivered_qty) for p in current_picks if p.pick_list_name == n
                                      and p.pick_status != "Completed")}
                for n in pl_names])}
            holds = {r.name: r for r in frappe.get_all("Pick List", filters={"name": ["in", pl_names]},
                                                     fields=["name", f"{PL_HOLD_QTY_FIELD} as hold_qty", f"{PL_HOLD_EWO_FIELD} as hold_ewo"])}
            for p in current_picks:
                p["revertable"] = st[p.pick_list_name]["revertable"]
                p["delivery_notes"] = st[p.pick_list_name]["delivery_notes"]
                p["embroidery_hold_qty"] = flt((holds.get(p.pick_list_name) or {}).get("hold_qty"))
                p["embroidery_ewo"] = (holds.get(p.pick_list_name) or {}).get("hold_ewo")

        # Calculate Pick Lists for other rows of the same Sales Order and item code.
        # Only the UNDELIVERED remainder of a submitted sibling pick still competes
        # for physical stock — once it's gone out on a DN/SI, that stock has already
        # left the warehouse (and total_available_stock below already reflects that),
        # so counting the full picked_qty here double-subtracted stock that was never
        # actually still on hand, making an item with real spare stock read as
        # "Out of Stock" once a sibling BOM/no-BOM line for the same item had already
        # been fully delivered.
        other_picks_this_so = [p for p in raw_picks if p not in current_picks]
        picked_submitted_other_rows = sum(
            max(0, flt(p.picked_qty) - flt(p.delivered_qty)) for p in other_picks_this_so if p.docstatus == 1
        )
        picked_draft_other_rows = sum(flt(p.qty) for p in other_picks_this_so if p.docstatus == 0)

        total_hist_recv = sum(flt(r.received_qty) for r in completed_receipt_docs)
        recv_for_so_qty = min(max(0, total_hist_recv - delivered_qty), total_available_stock)
        general_stock_qty = max(0, total_available_stock - recv_for_so_qty - picked_submitted_other_rows - picked_draft_other_rows)

        # A Pick List is one document across possibly several items — Submit
        # acts on the whole thing, not just this item's row. Attach every
        # OTHER item on the same Pick List so the per-item modal never lets
        # someone submit without seeing what else goes with it.
        pick_list_names = list({p.pick_list_name for p in current_picks})
        other_items_by_pl = {}
        if pick_list_names:
            other_item_rows = frappe.db.sql("""
                SELECT parent AS pick_list_name, name AS pick_list_item,
                       item_code, item_name, qty, picked_qty, warehouse
                FROM `tabPick List Item`
                WHERE parent IN %(pls)s AND item_code != %(item)s
                ORDER BY idx
            """, {"pls": tuple(pick_list_names), "item": item_code}, as_dict=1)
            for row in other_item_rows:
                other_items_by_pl.setdefault(row.pick_list_name, []).append({
                    "item_code": row.item_code, "item_name": row.item_name,
                    "pick_list_item": row.pick_list_item,
                    "qty": flt(row.qty), "picked_qty": flt(row.picked_qty),
                    "warehouse": row.warehouse,
                })
        for p in current_picks:
            p["other_items"] = other_items_by_pl.get(p.pick_list_name, [])

        picked_draft_qty_raw = sum(flt(p.qty) for p in current_picks if p.docstatus == 0)
        picked_sub_qty_so_actual = sum(flt(p.picked_qty) for p in current_picks if p.docstatus == 1)

        # Row-level delivered_qty is the honest figure; per_delivered only moves when the
        # Delivery Note was raised FROM the Pick List.
        raw_sub_undelivered = sum(
            max(0, flt(p.picked_qty) - flt(p.delivered_qty))
            for p in current_picks if p.docstatus == 1
        )

        # Edge case: a Delivery Note raised directly off the Sales Order bumps
        # soi.delivered_qty but leaves the Pick List open and its delivered_qty at 0,
        # so delivered + picked would double-count. Cap the pipeline at what the line
        # still owes, and keep the difference as "stale" so the UI can flag it.
        outstanding_line_qty  = max(0, required_qty - delivered_qty)
        picked_sub_undelivered = min(raw_sub_undelivered, outstanding_line_qty)
        picked_draft_qty_so   = min(picked_draft_qty_raw,
                                    max(0, outstanding_line_qty - picked_sub_undelivered))
        stale_pick_qty        = (raw_sub_undelivered - picked_sub_undelivered) \
                                + (picked_draft_qty_raw - picked_draft_qty_so)

        # Pick Lists still open on a line that has already been delivered elsewhere.
        stale_pick_lists = []
        if stale_pick_qty > 0:
            stale_pick_lists = [
                {"pick_list_name": p.pick_list_name, "docstatus": p.docstatus,
                 "qty": flt(p.qty), "picked_qty": flt(p.picked_qty),
                 "delivered_qty": flt(p.delivered_qty), "pick_status": p.pick_status}
                for p in current_picks
                if (p.docstatus == 0 and flt(p.qty) > 0)
                or (p.docstatus == 1 and max(0, flt(p.picked_qty) - flt(p.delivered_qty)) > 0)
            ]

        # 6. Conflicts (Picks for OTHER orders)
        conflict_details = []
        if sales_order_name:
            # A pick only conflicts while it is still HOLDING stock. Once the other
            # order has been delivered — whether through the Pick List or by a
            # Delivery Note raised straight off that Sales Order — the stock is gone
            # and the row must not be reported as a live conflict.
            conflict_sql = """
                SELECT * FROM (
                    SELECT pl.name AS pick_list_name, pl.customer, pl.customer_name,
                           pli.sales_order, pli.sales_order_item AS so_item,
                           so.customer AS so_customer, so.customer_name AS so_customer_name,
                           so.transaction_date AS so_date, so.delivery_date AS so_delivery_date,
                           so.status AS so_status,
                           pl.docstatus, CASE WHEN pl.docstatus=1 THEN 'Submitted' ELSE 'Draft' END AS status,
                           pl.status AS pick_status, pli.qty, pli.picked_qty,
                           IFNULL(pli.delivered_qty, 0) AS delivered_qty,
                           pli.warehouse, pli.item_name,
                           LEAST(
                               CASE WHEN pl.docstatus = 1
                                    THEN GREATEST(IFNULL(pli.picked_qty, 0) - IFNULL(pli.delivered_qty, 0), 0)
                                    ELSE IFNULL(pli.qty, 0) END,
                               CASE WHEN soi.name IS NULL THEN 999999999
                                    ELSE GREATEST(IFNULL(soi.qty, 0) - IFNULL(soi.delivered_qty, 0), 0) END
                           ) AS held_qty
                    FROM `tabPick List Item` pli
                    JOIN `tabPick List` pl ON pl.name = pli.parent
                    LEFT JOIN `tabSales Order` so ON so.name = pli.sales_order
                    LEFT JOIN `tabSales Order Item` soi ON soi.name = pli.sales_order_item
                    WHERE pli.item_code = %s AND pli.sales_order != %s AND pl.docstatus < 2
                      AND pl.status NOT IN ('Completed', 'Cancelled')
                      AND IFNULL(so.status, '') NOT IN ('Closed', 'Completed', 'Cancelled')
                      AND IFNULL(so.docstatus, 0) < 2
                ) x
                WHERE x.held_qty > 0
            """
            conflict_details = frappe.db.sql(conflict_sql, (item_code, sales_order_name), as_dict=1)
            # who made each Pick List and which merchandiser looks after that order (pick_people.py)
            from erp_dacsinc_custom import pick_people
            pick_people.attach(conflict_details)

        picked_for_others_qty = sum(flt(r.held_qty) for r in conflict_details if r.docstatus == 1)
        draft_qty_for_others = sum(flt(r.held_qty) for r in conflict_details if r.docstatus == 0)

        # 7. Incoming Pipeline (Current SO POs/EWOs)
        # ------------- MODIFICATION STARTS HERE (Current SO POs) ------------------
        # Matching by sales_order + item_code alone conflates two different SO
        # lines that share the same item_code but differ by bom_no (one with a
        # BOM meant for subcontract, one without meant for plain purchase) —
        # a PO raised against only one of those lines would show as "incoming"
        # on both. We retrieve all PO items for this sales_order and item_code,
        # then filter Python-side: if sales_order_item is set, match strictly on it;
        # if not set, match based on BOM.
        # A BOM/manufactured item can only ever legitimately arrive via a
        # Subcontract PO — a plain direct PO for it (is_subcontracted=0) is
        # exactly the kind of erroneous order validate_and_get_items_for_po /
        # get_pending_so_with_material_stock now refuse to create, but an
        # older one already in the system must not count as trustworthy
        # incoming supply here either, or "Incoming" reports stock that can
        # never actually arrive as a manufactured good.
        po_kind_match = (
            "(po.is_subcontracted=1 AND poi.fg_item=%(item)s)" if bom_no
            else "((po.is_subcontracted=0 AND poi.item_code=%(item)s) OR (po.is_subcontracted=1 AND poi.fg_item=%(item)s))"
        )
        raw_po_data = frappe.db.sql(f"""
            SELECT
                po.name, po.supplier, sup.supplier_name, po.is_subcontracted,
                po.status AS po_status, po.transaction_date AS po_date,
                poi.warehouse AS warehouse,
                poi.item_name AS item_name,
                poi.sales_order_item, poi.bom,
                COALESCE(poi.expected_delivery_date, poi.schedule_date, po.schedule_date) AS expected_delivery_date,
                CASE WHEN po.is_subcontracted = 1 THEN (poi.fg_item_qty - poi.received_qty) ELSE (poi.qty - poi.received_qty) END AS pending_qty,
                CASE WHEN po.is_subcontracted = 1 THEN poi.fg_item_qty ELSE poi.qty END AS ordered_qty,
                poi.received_qty AS received_qty
            FROM `tabPurchase Order Item` poi
            JOIN `tabPurchase Order` po ON poi.parent = po.name
            LEFT JOIN `tabSupplier` sup ON po.supplier = sup.name
            WHERE poi.sales_order = %(so)s AND po.docstatus = 1
            AND {po_kind_match}
        """, {"so": sales_order_name, "item": item_code}, as_dict=1)

        filtered_po_items = []
        for r in raw_po_data:
            if r.sales_order_item:
                if r.sales_order_item in so_item_names:
                    filtered_po_items.append(r)
            elif takes_unlinked:
                if bom_no:
                    if r.bom == bom_no:
                        filtered_po_items.append(r)
                else:
                    if not r.bom:
                        filtered_po_items.append(r)

        unique_pos = {}
        for r in filtered_po_items:
            qty = flt(r.pending_qty)
            if qty <= 0: continue

            entry = unique_pos.setdefault(r.name, {
                "doc_type": "Purchase Order", "name": r.name, "info": r.supplier_name or r.supplier,
                "supplier": r.supplier, "supplier_name": r.supplier_name,
                "item_name": r.item_name, "status": r.po_status, "date": r.po_date,
                "expected_delivery_date": r.expected_delivery_date,
                "warehouse": r.warehouse, "is_ewo": 0, "is_subcontracted": r.is_subcontracted,
                "pending_qty": 0.0, "ordered_qty": 0.0, "received_qty": 0.0
            })
            entry["pending_qty"] += qty
            entry["ordered_qty"] += flt(r.ordered_qty)
            entry["received_qty"] += flt(r.received_qty)

        sc_stage = _production_stage_by_po([n for n, e in unique_pos.items() if e["is_subcontracted"]])
        for entry in unique_pos.values():
            if entry["name"] in sc_stage:  # display only
                entry["production_stage"] = sc_stage[entry["name"]]["stage"]
                entry["scos"] = sc_stage[entry["name"]]["scos"]
            incoming_stock.append(entry)
            total_incoming_qty += entry["pending_qty"]
            total_incoming_po_count += 1

        # 7a. Draft Purchase Orders for this item/SO — not yet submitted, so they
        # commit nothing and are excluded from incoming_stock/total_incoming_qty.
        # Shown separately, for reference only, so a Draft PO someone already
        # raised isn't invisible while it waits to be submitted.
        raw_draft_po_data = frappe.db.sql(f"""
            SELECT
                po.name, po.supplier, sup.supplier_name, po.is_subcontracted,
                po.transaction_date AS po_date,
                poi.warehouse AS warehouse,
                poi.sales_order_item, poi.bom,
                COALESCE(poi.expected_delivery_date, poi.schedule_date, po.schedule_date) AS expected_delivery_date,
                CASE WHEN po.is_subcontracted = 1 THEN poi.fg_item_qty ELSE poi.qty END AS qty
            FROM `tabPurchase Order Item` poi
            JOIN `tabPurchase Order` po ON poi.parent = po.name
            LEFT JOIN `tabSupplier` sup ON po.supplier = sup.name
            WHERE poi.sales_order = %(so)s AND po.docstatus = 0
            AND {po_kind_match}
        """, {"so": sales_order_name, "item": item_code}, as_dict=1)

        filtered_draft_po_items = []
        for r in raw_draft_po_data:
            if r.sales_order_item:
                if r.sales_order_item in so_item_names:
                    filtered_draft_po_items.append(r)
            elif takes_unlinked:
                if bom_no:
                    if r.bom == bom_no:
                        filtered_draft_po_items.append(r)
                else:
                    if not r.bom:
                        filtered_draft_po_items.append(r)

        unique_draft_pos = {}
        for r in filtered_draft_po_items:
            qty = flt(r.qty)
            if qty <= 0: continue
            
            entry = unique_draft_pos.setdefault(r.name, {
                "name": r.name, "info": r.supplier_name or r.supplier,
                "supplier": r.supplier, "supplier_name": r.supplier_name,
                "date": r.po_date, "expected_delivery_date": r.expected_delivery_date,
                "warehouse": r.warehouse,
                "qty": 0.0, "is_subcontracted": r.is_subcontracted,
            })
            entry["qty"] += qty

        draft_purchase_orders = list(unique_draft_pos.values())

        # 7b. Embroidery Work Orders (EWOs)
        # Fetch EWO items matching the item code and the linked Purchase Order Item,
        # filtering in Python using the same SO Item / BOM matching logic.
        raw_ewo_data = frappe.db.sql("""
             SELECT
                parent.name, parent.date, parent.purchase_order, parent.work_type,
                parent.panel_jobber, parent.panel_stage, parent.full_piece_jobber, parent.full_piece_stage,
                COALESCE(fp_sup.supplier_name, panel_sup.supplier_name) AS jobber_name,
                parent.status AS ewo_status, parent.completed_on,
                poi.sales_order_item, poi.bom AS po_bom,
                child.item_name AS item_name,
                child.ordered_qty AS ordered_qty,
                child.received_qty AS received_qty,
                IFNULL(child.pending_qty, 0) AS pending_qty
            FROM `tabEmbroidery Work Order Item` child
            JOIN `tabEmbroidery Work Order` parent ON child.parent = parent.name
            LEFT JOIN `tabSupplier` fp_sup ON parent.full_piece_jobber = fp_sup.name
            LEFT JOIN `tabSupplier` panel_sup ON parent.panel_jobber = panel_sup.name
            JOIN `tabPurchase Order Item` poi ON poi.parent = parent.purchase_order
            WHERE
                child.item_code = %(item)s AND parent.docstatus = 1
                AND poi.sales_order = %(so)s
        """, {"so": sales_order_name, "item": item_code}, as_dict=1)

        filtered_ewos = []
        for r in raw_ewo_data:
            if r.sales_order_item:
                if r.sales_order_item in so_item_names:
                    filtered_ewos.append(r)
            elif takes_unlinked:
                if bom_no:
                    if r.po_bom == bom_no:
                        filtered_ewos.append(r)
                else:
                    if not r.po_bom:
                        filtered_ewos.append(r)

        unique_ewos = {}
        for row in filtered_ewos:
            qty = flt(row.pending_qty) or max(0, flt(row.ordered_qty) - flt(row.received_qty))
            if qty <= 0: continue
            
            jobber_id = row.full_piece_jobber if row.work_type == "Full Piece Job Work" else row.panel_jobber
            info_text = row.jobber_name if row.jobber_name else (jobber_id or "Job Work")
            stage = row.full_piece_stage if row.work_type == "Full Piece Job Work" else row.panel_stage
            
            entry = unique_ewos.setdefault(row.name, {
                "doc_type": "Embroidery Work Order", "name": row.name, "date": row.date,
                "work_type": row.work_type, "info": info_text, "jobber_id": jobber_id,
                "jobber_name": row.jobber_name, "item_name": row.item_name,
                "status": row.ewo_status, "stage": stage,
                "expected_delivery_date": row.completed_on or row.date,
                "po_ref": row.purchase_order, "pending_qty": 0.0,
                "ordered_qty": flt(row.ordered_qty), "received_qty": flt(row.received_qty),
                "is_ewo": 1
            })
            entry["pending_qty"] += qty

        for entry in unique_ewos.values():
            incoming_stock.append(entry)
            total_incoming_qty += entry["pending_qty"]
        total_incoming_ewo_count = len(unique_ewos)
        # ------------- MODIFICATION ENDS HERE (Current SO POs) ------------------

        # 8. Incoming Pipeline (Other SO POs)
        # ------------- MODIFICATION STARTS HERE (Other SO POs) ------------------
        # Drafts included (docstatus IN (0,1)) so a Draft PO for other demand is
        # visible here too, not just invisible until submitted — po.status is
        # already literally "Draft" for those rows, so so_doc_status() on the
        # client shows the same indication it uses everywhere else. Totals
        # below stay submitted-only: a draft commits nothing.
        # Same rule as the current-SO query above: a plain direct PO
        # (is_subcontracted=0) can never actually deliver a BOM/manufactured
        # item, so it must not count as "Other PO" incoming supply for one —
        # this is precisely how PUR-ORD-2026-00064 (a direct PO wrongly
        # raised for "Item 2 with BOM" via a duplicate bom_no-less Sales
        # Order Item row) kept showing as legitimate incoming stock here.
        # On a Subcontract PO the line's item_code is the SERVICE item; the good being
        # made is fg_item (qty fg_item_qty). Matching item_code alone never found the
        # production of a BOM item for other orders / stock. Both kinds are listed for
        # every line, with or without a BOM — a normal PO buying the item ready-made and a
        # Subcontract PO making it (user, 06-11). Display only: no shortfall / coverage uses
        # these totals, so the BOM-line rule of po_kind_match (this order's own incoming) stays.
        other_kind_match = ("((po.is_subcontracted = 0 AND poi.item_code = %(item)s) "
                            "OR (po.is_subcontracted = 1 AND poi.fg_item = %(item)s))")
        other_po_data = frappe.db.sql(f"""
            SELECT
                po.name, po.supplier, sup.supplier_name, poi.sales_order,
                so.customer_name AS so_customer_name,
                po.status AS po_status, po.docstatus AS po_docstatus, po.is_subcontracted,
                MIN(COALESCE(poi.expected_delivery_date, poi.schedule_date, po.schedule_date)) AS expected_delivery_date,
                MAX(poi.warehouse) AS warehouse,
                SUM(CASE WHEN po.is_subcontracted = 1 THEN poi.fg_item_qty ELSE poi.qty END - poi.received_qty) AS pending_qty,
                SUM(CASE WHEN po.is_subcontracted = 1 THEN poi.fg_item_qty ELSE poi.qty END) AS ordered_qty,
                SUM(poi.received_qty) AS received_qty
            FROM `tabPurchase Order Item` poi
            JOIN `tabPurchase Order` po ON poi.parent = po.name
            LEFT JOIN `tabSupplier` sup ON po.supplier = sup.name
            LEFT JOIN `tabSales Order` so ON so.name = poi.sales_order
            WHERE
                {other_kind_match} AND po.docstatus IN (0, 1)
                AND (poi.sales_order != %(so)s OR poi.sales_order IS NULL OR poi.sales_order = '')
                AND (CASE WHEN po.is_subcontracted = 1 THEN poi.fg_item_qty ELSE poi.qty END - poi.received_qty) > 0
            GROUP BY po.name, po.supplier, sup.supplier_name, poi.sales_order, so.customer_name, po.status, po.docstatus, po.is_subcontracted
        """, {"so": sales_order_name, "item": item_code}, as_dict=1)
        other_sc_stage = _production_stage_by_po([r.name for r in other_po_data if r.is_subcontracted and r.po_docstatus == 1])

        for row in other_po_data:
            qty = flt(row.pending_qty)
            is_draft = row.po_docstatus == 0
            if is_draft:
                total_other_po_qty_draft += qty
            else:
                total_other_po_qty += qty
            info_text = row.supplier_name or row.supplier # Use name, fallback to ID
            other_po_list.append({
                "name": row.name, "info": info_text,
                "supplier": row.supplier, "supplier_name": row.supplier_name,
                "sales_order": row.sales_order or None,
                "so_customer_name": row.so_customer_name,
                "status": row.po_status, "warehouse": row.warehouse,
                "expected_delivery_date": row.expected_delivery_date,
                "pending_qty": qty, "is_draft": is_draft,
                "ordered_qty": flt(row.ordered_qty), "received_qty": flt(row.received_qty),
                "is_subcontracted": row.is_subcontracted,
                "production_stage": (other_sc_stage.get(row.name) or {}).get("stage"),
                "scos": (other_sc_stage.get(row.name) or {}).get("scos") or [],
            })
        total_other_po_count = sum(1 for row in other_po_data if row.po_docstatus == 1)
        # ------------- MODIFICATION ENDS HERE (Other SO POs) ------------------

        # 8a. Material Requests raised for THIS item against THIS Sales Order.
        # An MR is a request, not stock in transit, so it is tracked separately from
        # incoming_stock. "Pending" is qty - ordered_qty: the part not yet turned into
        # a Purchase Order. Once a PO is raised, ordered_qty rises and this falls, so
        # the MR and the PO can never both count the same units.
        mr_data = frappe.db.sql("""
            SELECT
                mr.name, mr.material_request_type, mr.status, mr.transaction_date,
                mr.per_ordered, mr.per_received,
                mri.name AS mr_item, mri.qty, mri.ordered_qty, mri.received_qty,
                mri.stock_qty, mri.uom, mri.stock_uom, mri.warehouse, mri.schedule_date,
                mri.sales_order_item,
                GREATEST(IFNULL(mri.qty, 0) - IFNULL(mri.ordered_qty, 0), 0) AS pending_qty,
                GREATEST(IFNULL(mri.qty, 0) - IFNULL(mri.received_qty, 0), 0) AS awaiting_receipt_qty
            FROM `tabMaterial Request Item` mri
            JOIN `tabMaterial Request` mr ON mr.name = mri.parent
            WHERE mri.item_code = %(item)s
              AND mri.sales_order = %(so)s
              AND mr.docstatus = 1
              AND mr.status NOT IN ('Stopped', 'Cancelled')
            ORDER BY mr.transaction_date DESC
        """, {"item": item_code, "so": sales_order_name}, as_dict=1)
        if line_name:
            mr_data = [r for r in mr_data if _split_line_owns(r.sales_order_item, line_name, group_lines, takes_unlinked)]

        material_requests = []
        total_mr_qty = 0
        total_mr_pending_qty = 0
        for row in mr_data:
            total_mr_qty += flt(row.qty)
            total_mr_pending_qty += flt(row.pending_qty)
            material_requests.append({
                "name": row.name, "mr_item": row.mr_item,
                "material_request_type": row.material_request_type,
                "status": row.status, "date": row.transaction_date,
                "schedule_date": row.schedule_date,
                "qty": flt(row.qty), "ordered_qty": flt(row.ordered_qty),
                "received_qty": flt(row.received_qty),
                "pending_qty": flt(row.pending_qty),
                "awaiting_receipt_qty": flt(row.awaiting_receipt_qty),
                "uom": row.uom or row.stock_uom, "warehouse": row.warehouse,
                "per_ordered": flt(row.per_ordered),
            })

        # How much of this item is already asked for ON PAPER for this order —
        # an open (unordered) Material Request, or a Purchase Order still in
        # draft. Neither is in total_incoming_qty, which only counts SUBMITTED
        # POs/EWOs, so without this a line whose whole qty was already on an MR
        # still looked completely unrequested.
        #
        # The two overlap and must not simply be added: a draft PO raised FROM
        # an MR leaves that MR's ordered_qty at 0 (ERPNext only moves it on
        # submit), so the same qty appears as both "open MR" and "draft PO" —
        # summing them double-counted it. The draft PO's own qty is netted off
        # against the MR row it came from, exactly as get_so_item_commitment
        # does for the over-order cap.
        draft_po_from_mr = {}
        mr_item_names = [m["mr_item"] for m in material_requests if m.get("mr_item")]
        if mr_item_names:
            for r in frappe.db.sql("""
                SELECT poi.material_request_item AS mri, SUM(poi.qty) AS qty
                FROM `tabPurchase Order Item` poi
                JOIN `tabPurchase Order` po ON po.name = poi.parent
                WHERE po.docstatus = 0 AND poi.material_request_item IN %(rows)s
                GROUP BY poi.material_request_item
            """, {"rows": tuple(mr_item_names)}, as_dict=1):
                draft_po_from_mr[r.mri] = flt(r.qty)

        open_mr_qty = 0.0
        for m in material_requests:
            open_mr_qty += max(0.0, flt(m["pending_qty"]) - flt(draft_po_from_mr.get(m.get("mr_item"), 0)))
        draft_po_qty = sum(flt(p["qty"]) for p in draft_purchase_orders)
        total_paper_coverage_qty = flt(open_mr_qty + draft_po_qty, 3)

        # 8a-draft. Draft Material Requests for this item/SO — not yet submitted,
        # so they are not a real commitment and are excluded from
        # total_mr_pending_qty. Shown separately, for reference only.
        draft_mr_data = frappe.db.sql("""
            SELECT mr.name, mr.material_request_type, mr.transaction_date,
                   mri.qty, mri.uom, mri.stock_uom, mri.schedule_date, mri.sales_order_item
            FROM `tabMaterial Request Item` mri
            JOIN `tabMaterial Request` mr ON mr.name = mri.parent
            WHERE mri.item_code = %(item)s AND mri.sales_order = %(so)s AND mr.docstatus = 0
            ORDER BY mr.transaction_date DESC
        """, {"item": item_code, "so": sales_order_name}, as_dict=1)
        if line_name:
            draft_mr_data = [r for r in draft_mr_data
                             if _split_line_owns(r.sales_order_item, line_name, group_lines, takes_unlinked)]

        draft_material_requests = [{
            "name": row.name, "material_request_type": row.material_request_type,
            "date": row.transaction_date, "schedule_date": row.schedule_date,
            "qty": flt(row.qty), "uom": row.uom or row.stock_uom,
        } for row in draft_mr_data]

        # 8b. Subcontracting defaults — this shop buys finished goods as job work:
        # a Purchase Order with is_subcontracted = 1, a service item on the row, and
        # the FG in fg_item. Read the pattern from history instead of hard-coding it.
        item_meta = item_master_map.get(item_code, {})

        sc_defaults = {}
        if item_meta.get("is_sub_contracted_item") or bom_no:
            sc_defaults = frappe.db.sql("""
                SELECT poi.item_code AS service_item, po.supplier, sup.supplier_name
                FROM `tabPurchase Order Item` poi
                JOIN `tabPurchase Order` po ON po.name = poi.parent
                LEFT JOIN `tabSupplier` sup ON sup.name = po.supplier
                WHERE po.is_subcontracted = 1 AND poi.fg_item = %s AND po.docstatus < 2
                ORDER BY po.creation DESC LIMIT 1
            """, item_code, as_dict=1)
            sc_defaults = sc_defaults[0] if sc_defaults else {}

            if not sc_defaults.get("service_item"):
                # No history for this item — fall back to the service item most
                # recently used on any subcontracted PO.
                last_service = frappe.db.sql("""
                    SELECT poi.item_code AS service_item
                    FROM `tabPurchase Order Item` poi
                    JOIN `tabPurchase Order` po ON po.name = poi.parent
                    WHERE po.is_subcontracted = 1 AND po.docstatus < 2
                    ORDER BY po.creation DESC LIMIT 1
                """, as_dict=1)
                if last_service:
                    sc_defaults["service_item"] = last_service[0].service_item

        # 8c. Pick Lists that ERPNext still counts as holding this item's stock.
        # If any of them is stale (its Sales Order LINE is already fully delivered) it
        # will silently block every new Pick List for this item, so report it up front.
        #
        # "Stale" is keyed off the whole Sales Order line being delivered
        # (so_delivered >= so_line_qty), NOT off this one Pick List's quantity. On a
        # line still partly open, an open Pick List is the genuine remaining pick
        # balance (ready to ship), not a stale blocker — the same cap the main pick
        # pipeline uses (picked_sub_undelivered). Comparing against the Pick List's own
        # qty used to flag that balance as "Held by a Closed Order" on partly-delivered
        # lines, especially when the same item sits on several lines of one order.
        blockers = [b for b in pick_blockers_by_item.get(item_code, []) if flt(b.held_qty) > 0]
        stale_blockers = [
            {"pick_list": b.pick_list, "pick_status": b.pick_status, "held_qty": flt(b.held_qty),
             "sales_order": b.sales_order, "qty": flt(b.qty), "so_delivered": flt(b.so_delivered),
             "so_line_qty": flt(b.so_line_qty)}
            for b in blockers if flt(b.so_line_qty) > 0 and flt(b.so_delivered) >= flt(b.so_line_qty)
        ]
        if stale_blockers:
            from erp_dacsinc_custom import pick_people
            pick_people.attach(stale_blockers, pl_key="pick_list")
        blocked_qty = sum(flt(b.held_qty) for b in blockers)
        stale_blocked_qty = sum(b["held_qty"] for b in stale_blockers)

        # 9. Shortfall & RM Logic
        #
        # Stock of THIS item that was bought as raw material for a BOM — on
        # any order, including this one. It is physically on the shelf and
        # counts in total_available_stock, but it is spoken for by a
        # Subcontract PO that has not gone out yet, so it can no more be
        # picked for a direct sale than stock already picked for another
        # order can. Treated exactly like those other reservations here; the
        # UI shows it alongside them with its own RM flag.
        _rm_pool = sold_item_rm_pools.get(item_code) or {}
        rm_earmarked_by = {so: flt(q, 3) for so, q in (_rm_pool.get("earmarked") or {}).items()
                           if flt(q) > 0.001}
        rm_earmarked_qty = flt(sum(rm_earmarked_by.values()), 3)
        rm_earmarked_this_so = flt(rm_earmarked_by.get(so_doc.name, 0), 3)

        embroidery_held_qty = flt(embroidery_held_by_item.get(item_code, 0), 3)
        so_direct_ewos = []
        if item_code not in so_direct_ewo_claimed and ewo_claimant.get(item_code) == (line_name or pair):
            so_direct_ewo_claimed.add(item_code)
            so_direct_ewos = so_direct_ewos_by_item.get(item_code, [])
        embroidery_this_so_qty = flt(sum(max(0, flt(e.ordered_qty) - flt(e.received_qty))
                                         for e in so_direct_ewos), 3)

        # A submitted Pick List does NOT move stock — Bin only drops on the
        # Delivery Note — so this order's own submitted picks (this line's,
        # and other rows of the same order for the same item) are still in
        # total_available_stock. They come off what the line needs below
        # (pending_fg_for_so); leaving them in "available" as well counted the
        # same units twice. Confirmed live on SO-00141 Beige T Shirt: 149 in
        # stock, 143 picked for other orders, 6 picked for this one — 0 free,
        # 34 still to make; the RM table said 28. The same holds for a DRAFT
        # pick of this line: pending_fg_for_so below subtracts it too, so it
        # comes off here as well. Leaving it in counted those units twice —
        # SO-00148 Beige Apron: 10 ordered, 9 in stock all on this line's draft
        # Pick List → still to cover 1, "free" 9, To Make 0 / "Not Needed",
        # while the row said Shortfall 1 / RM Short.
        truly_available_fg = max(0, total_available_stock - picked_for_others_qty
                                 - draft_qty_for_others - rm_earmarked_qty - embroidery_held_qty
                                 - picked_sub_undelivered - picked_draft_qty_so
                                 - picked_submitted_other_rows - picked_draft_other_rows)
        # Qty already picked for THIS order (draft or submitted Pick List) counts as produced/staged:
        # any quantity for which a Pick List is created should not have raw material calculated for it
        # or be demanded for production/subcontracting.
        # One line of a split item: the free stock goes to the earlier lines (time order) first.
        taken_by_earlier_lines, earlier_line_takes = 0.0, []
        if line_name:
            pending = split_pick_cache[(item_code, bom_key)]["pending"]
            left = truly_available_fg
            for l in group_lines:
                if l.name == line_name:
                    break
                take = min(pending.get(l.name, 0), left)
                left -= take
                if take > 0.0005:
                    earlier_line_takes.append({"line": l.name, "idx": l.idx, "qty": flt(take, 3),
                                               "rate": flt(l.rate), "delivery_date": l.delivery_date})
            taken_by_earlier_lines = flt(truly_available_fg - left, 3)
            truly_available_fg = max(0, left)
        total_picked_this_so = picked_sub_undelivered + picked_draft_qty_so
        pending_fg_for_so = max(0, required_qty - delivered_qty - total_picked_this_so - embroidery_this_so_qty)
        fg_shortfall = max(0, pending_fg_for_so - truly_available_fg)

        # Listed under Incoming so the row shows where those goods are, but
        # not added to total_incoming_qty: embroidery_this_so_qty has already
        # come off what the line needs, and counting it as incoming too would
        # cover the same shortfall twice.
        for e in so_direct_ewos:
            pending = max(0, flt(e.ordered_qty) - flt(e.received_qty))
            if pending <= 0:
                continue
            incoming_stock.append({
                "doc_type": "Embroidery Work Order", "name": e.name, "date": e.date,
                "work_type": "Full Piece Job Work", "info": e.jobber_name or e.full_piece_jobber or "Job Work",
                "jobber_id": e.full_piece_jobber, "jobber_name": e.jobber_name, "item_name": e.item_name,
                "status": e.status, "stage": e.full_piece_stage,
                "expected_delivery_date": e.date, "po_ref": None,
                "pending_qty": pending, "ordered_qty": flt(e.ordered_qty), "received_qty": flt(e.received_qty),
                "is_ewo": 1, "is_so_direct": 1,
            })
        
        rm_procurement_status = {
            "rm_shortfall_exists": False, "rm_items_status": [], "fg_shortfall": fg_shortfall,
            # The two numbers fg_shortfall is made of, for the RM table's FG card:
            # still to cover (after this line's picks / embroidery) and the
            # finished-good stock genuinely free for it.
            "fg_pending_to_cover": flt(pending_fg_for_so, 3),
            "fg_free_stock": flt(truly_available_fg, 3),
            # True when at least one RM is only covered on paper (a pending MR/PO),
            # with nothing physically arrived yet — see the per-row "Requested"
            # status below. Kept distinct from rm_shortfall_exists so the header
            # pill never claims "Materials Covered" while stock is still 0.
            "rm_pending_arrival_exists": False,
            # True when at least one RM's coverage comes from material already
            # SENT to the jobber (rm_transferred_to_sc_total) — a materially
            # different state from "Requested": that raw material has already
            # left the shelf and job work has physically started on however
            # much of it went. Calling that "Requested — Awaiting Arrival" (the
            # same wording used for a plain pending MR/PO nothing has moved on
            # yet) understated real, already-in-progress work.
            "rm_in_process_exists": False,
            # True when at least one RM is only covered by a Material Request
            # still in DRAFT — see the "MR in Draft" per-row status.
            "rm_draft_mr_exists": False,
        }

        if bom_no:
            try:
                bom_rm_rows = bom_items_map.get(bom_no, [])
                rm_codes = [i.item_code for i in bom_rm_rows]
                rm_map = {}
                for bi in bom_rm_rows:
                    rm_code = bi.item_code
                    qty_per_fg = flt(bi.stock_qty) if bi.stock_qty else flt(bi.qty)
                    rm_map[rm_code] = {
                        "rm_code": rm_code,
                        # Show the readable description next to the item ID in the UI
                        "rm_name": bi.item_name or rm_item_name_map.get(rm_code) or rm_code,
                        "rm_uom": bi.uom or bi.stock_uom,
                        "rm_qty_per_fg": qty_per_fg,
                        # Two different questions, two different fields — do not let one
                        # answer both:
                        #   rm_required_total drives the UI's "Needed" column: the RM this
                        #   order consumes in total, for reference/counting. Always the full
                        #   BOM-scaled quantity, regardless of whether the FG is covered.
                        #
                        #   rm_needed_for_shortfall drives rm_shortfall_total / Status below:
                        #   whether RAW MATERIAL ACTION is actually needed right now. It is
                        #   scaled to fg_shortfall on purpose — if the finished good already
                        #   has enough stock (or is already picked, ready for DN — anything
                        #   that makes fg_shortfall 0), nothing new is being produced, so no
                        #   raw material is needed either, no matter how little of it is in
                        #   stock. Using rm_required_total here instead would flag a
                        #   "Shortage" on an order that is already fulfilled and about to
                        #   ship — exactly the wrong signal.
                        "rm_needed_for_shortfall": fg_shortfall * qty_per_fg,
                        "rm_required_total": required_qty * qty_per_fg, "rm_available_stock": 0,
                        # Allocation breakdown, filled in below — see the
                        # _rm_stock_pools call. rm_available_stock is what THIS
                        # order may draw; these say where that number came from.
                        "rm_total_stock": 0, "rm_own_earmark": 0, "rm_free_stock": 0,
                        # Bought against this order on paper, before being cut to
                        # what is physically on the shelf (see _rm_stock_pools).
                        "rm_own_earmark_on_paper": 0,
                        # Usable stock / coverage already taken by an EARLIER BOM
                        # line of this same order that needs the same material.
                        "rm_used_by_other_lines": 0,
                        "rm_draft_mr_total": 0,
                        "rm_picked_elsewhere": 0, "rm_sell_committed": 0, "rm_held_by": {},
                        "rm_stock_breakdown": [],
                        "rm_pending_so_linked_total": 0, "rm_pending_mr_total": 0,
                        "rm_transferred_to_sc_total": 0, "rm_transferred_to_other_so_total": 0,
                        "rm_shortfall_total": 0,
                        "po_documents": [], "mr_documents": [], "sourced_mr_documents": [], "transfer_documents": []
                    }
                
                # if rm_codes:
                #     stock_data = frappe.db.sql("""SELECT item_code, SUM(actual_qty) as qty FROM `tabBin` WHERE item_code IN %s AND actual_qty > 0 GROUP BY item_code""", (tuple(rm_codes),), as_dict=1)
                #     for s in stock_data:
                #         if s.item_code in rm_map: rm_map[s.item_code]["rm_available_stock"] = flt(s.qty)
                    
                #     so_procurement_data = frappe.db.sql("""
                #         SELECT source.raw_material_item, SUM(poi.qty - poi.received_qty) as pending_ordered, GROUP_CONCAT(DISTINCT source.parent) as po_list
                #         FROM `tabPurchase Order Raw Material Source` source JOIN `tabPurchase Order Item` poi ON poi.parent = source.parent AND poi.item_code = source.raw_material_item
                #         WHERE source.source_sales_order = %s AND source.raw_material_item IN %s AND poi.docstatus = 1 GROUP BY source.raw_material_item
                #     """, (sales_order_name, tuple(rm_codes)), as_dict=1)
                    
                #     for d in so_procurement_data:
                #         rm = rm_map.get(d.raw_material_item)
                #         if rm:
                #             rm["rm_pending_so_linked_total"] = max(0, flt(d.pending_ordered))
                #             if d.po_list: rm["po_documents"] = d.po_list.split(",")

                # for rm in rm_map.values():
                #     coverage = rm["rm_available_stock"] + rm["rm_pending_so_linked_total"]
                #     shortfall = max(0, rm["rm_needed_for_shortfall"] - coverage)
                #     rm["rm_shortfall_total"] = shortfall
                #     rm["status"] = "Shortage" if shortfall > 0 else "Covered"
                #     if shortfall > 0: rm_procurement_status["rm_shortfall_exists"] = True
                #     rm_procurement_status["rm_items_status"].append(rm)
                # ... (previous code in the bom_no block)
                if rm_codes:
                    # 1. Physical Stock (Bin) — same main-warehouse scoping as
                    # the FG stock above (see main_warehouse note there); the
                    # unfiltered per-warehouse rows are kept as rm_stock_breakdown
                    # so the UI can still show where else an RM sits.
                    # What this order may actually DRAW, not the warehouse
                    # total. Reading the Bin total here is what made this table
                    # say "Materials Covered" on an order whose Subcontract PO
                    # prompt was, at the same moment, refusing the same item for
                    # lack of material — the stock was real but belonged to
                    # other orders (confirmed live on SAL-ORD-2026-00133:
                    # 20 Fabric blue in the warehouse, 4 of it actually this
                    # order's to use). Same _rm_stock_pools the readiness check
                    # and the prompt use, so all three now agree by construction.
                    from erp_dacsinc_custom.order_flow_api import (
                        _rm_stock_pools, _rm_available_for, _rm_borrowable_from)
                    rm_pools = _rm_stock_pools(set(rm_codes), main_warehouse)
                    for code in rm_codes:
                        if code not in rm_map:
                            continue
                        pool = rm_pools.get(code) or {}
                        # Rounded to 2dp for the same reason as total_available_stock
                        # above — a raw conversion remainder (13.999 against a
                        # needed 14.0) must not read as a real shortfall.
                        rm_map[code]["rm_available_stock"] = flt(
                            _rm_available_for(pool, sales_order_name), 3)
                        # Kept alongside so the UI can show the whole picture
                        # rather than one number with no explanation: what is
                        # physically there, which part is this order's own, and
                        # who is holding the rest.
                        rm_map[code]["rm_total_stock"] = flt(pool.get("physical", 0), 2)
                        rm_map[code]["rm_own_earmark"] = flt(
                            (pool.get("earmarked") or {}).get(sales_order_name, 0), 2)
                        rm_map[code]["rm_own_earmark_on_paper"] = flt(
                            (pool.get("earmarked_on_paper") or {}).get(sales_order_name, 0), 2)
                        rm_map[code]["rm_free_stock"] = flt(max(0.0, pool.get("free", 0)), 2)
                        rm_map[code]["rm_picked_elsewhere"] = flt(pool.get("picked", 0), 2)
                        rm_map[code]["rm_picked_docs"] = pool.get("picked_docs") or {}
                        rm_map[code]["rm_sell_committed"] = flt(pool.get("sell_committed", 0), 2)
                        rm_map[code]["rm_held_by"] = {
                            so: flt(q, 2) for so, q in
                            (_rm_borrowable_from(pool, sales_order_name) or {}).items()
                        }

                    all_wh_stock_data = frappe.db.sql("""SELECT item_code, warehouse, actual_qty FROM `tabBin` WHERE item_code IN %s AND actual_qty > 0 ORDER BY actual_qty DESC""", (tuple(rm_codes),), as_dict=1)
                    for s in all_wh_stock_data:
                        if s.item_code in rm_map:
                            rm_map[s.item_code]["rm_stock_breakdown"].append({"warehouse": s.warehouse, "actual_qty": flt(s.actual_qty)})
                    
                    # 2. Material Requests (MR) linked to this SO
                    mr_data = frappe.db.sql("""
                        SELECT 
                            mri.item_code, 
                            SUM(mri.qty - mri.ordered_qty) as pending_mr, 
                            GROUP_CONCAT(DISTINCT mri.parent) as mr_list
                        FROM `tabMaterial Request Item` mri
                        JOIN `tabMaterial Request` mr ON mri.parent = mr.name
                        WHERE mri.sales_order = %(so)s 
                          AND mri.item_code IN %(items)s 
                          AND mr.docstatus = 1 
                          AND mr.status != 'Stopped'
                          AND {_RM_MR_ROW}
                        GROUP BY mri.item_code
                    """.format(_RM_MR_ROW=_RM_MR_ROW_SQL), {"so": sales_order_name, "items": tuple(rm_codes)}, as_dict=1)

                    for d in mr_data:
                        if d.item_code in rm_map:
                            pending_mr = max(0, flt(d.pending_mr))
                            rm_map[d.item_code]["rm_pending_mr_total"] = pending_mr
                            # Only list this MR as a live reference while it still has
                            # something outstanding — one that's already fully ordered
                            # (pending_mr <= 0) is resolved history, not an active
                            # request against this SO, and showing it next to
                            # "Pending MR: 0.00" read as "there IS still a request out
                            # there" when there wasn't one anymore. Rounded to the same
                            # 3-decimal precision the qty fields are stored at, so a
                            # sub-thousandth rounding remainder (e.g. requested
                            # 0.444444, ordered 0.444) doesn't count as "still pending".
                            if flt(pending_mr, 3) > 0:
                                rm_map[d.item_code]["mr_documents"] = d.mr_list.split(",") if d.mr_list else []
                            # Kept regardless of whether anything is still pending, as
                            # the trace of WHERE this material was requested from. Shown
                            # muted and separately from the live references above, so a
                            # fully-ordered MR reads as history ("via MAT-MR-…") rather
                            # than as an outstanding request.
                            rm_map[d.item_code]["sourced_mr_documents"] = (
                                d.mr_list.split(",") if d.mr_list else [])

                    # Draft MRs commit nothing yet (mirrors draft_purchase_orders
                    # for finished goods below) — but the "Material Request"
                    # button just creates one and opens it for review/submit, so
                    # without this a click here shows no trace at all in the
                    # table until someone remembers to go submit it.
                    #
                    # It IS counted as coverage, though (rm_draft_mr_total): the
                    # request exists, someone just hasn't submitted it. Leaving it
                    # out kept the full shortfall showing after an MR was raised,
                    # so the same "Request N" / "Raw Material MR" action was
                    # offered again and again — one duplicate MR per click. The
                    # row reads "MR in Draft" instead of "Covered" or "Requested",
                    # so it's clear the draft still needs submitting.
                    draft_mr_data = frappe.db.sql("""
                        SELECT mri.item_code, GROUP_CONCAT(DISTINCT mri.parent) as mr_list,
                               SUM(GREATEST(mri.qty - IFNULL(mri.ordered_qty, 0), 0)) AS draft_qty
                        FROM `tabMaterial Request Item` mri
                        JOIN `tabMaterial Request` mr ON mri.parent = mr.name
                        WHERE mri.sales_order = %(so)s
                          AND mri.item_code IN %(items)s
                          AND mr.docstatus = 0
                          AND {_RM_MR_ROW}
                        GROUP BY mri.item_code
                    """.format(_RM_MR_ROW=_RM_MR_ROW_SQL), {"so": sales_order_name, "items": tuple(rm_codes)}, as_dict=1)

                    for d in draft_mr_data:
                        if d.item_code in rm_map:
                            rm_map[d.item_code]["draft_mr_documents"] = d.mr_list.split(",") if d.mr_list else []
                            rm_map[d.item_code]["rm_draft_mr_total"] = flt(d.draft_qty, 3)

                    # 3. Purchase Orders (PO) linked to this SO (Subcontracting + Direct)
                    # Two independent sourcing paths for the same raw material can both
                    # have pending quantity at once — bought directly (poi.sales_order)
                    # AND allocated as subcontract raw material (Purchase Order Raw
                    # Material Source) — so this must be UNION ALL and the two branches'
                    # quantities must be ADDED per item, never one replacing the other.
                    # A plain UNION would have silently collapsed two distinct POs into
                    # one row whenever their aggregates happened to coincide, and the old
                    # `=` assignment below discarded whichever branch's row wasn't last
                    # in the result set — both would quietly undercount "Pending PO".
                    so_procurement_data = frappe.db.sql("""
                        SELECT
                            poi.item_code,
                            SUM(poi.qty - poi.received_qty) as pending_ordered,
                            GROUP_CONCAT(DISTINCT poi.parent) as po_list
                        FROM `tabPurchase Order Item` poi
                        JOIN `tabPurchase Order` po ON poi.parent = po.name
                        WHERE poi.sales_order = %(so)s
                          AND poi.item_code IN %(items)s
                          AND po.docstatus = 1
                        GROUP BY poi.item_code

                        UNION ALL

                        SELECT
                            source.raw_material_item as item_code,
                            SUM(poi.qty - poi.received_qty) as pending_ordered,
                            GROUP_CONCAT(DISTINCT source.parent) as po_list
                        FROM `tabPurchase Order Raw Material Source` source
                        JOIN `tabPurchase Order Item` poi ON poi.parent = source.parent AND poi.item_code = source.raw_material_item
                        WHERE source.source_sales_order = %(so)s
                          AND source.raw_material_item IN %(items)s
                          AND poi.docstatus = 1
                        GROUP BY source.raw_material_item
                    """, {"so": sales_order_name, "items": tuple(rm_codes)}, as_dict=1)

                    for d in so_procurement_data:
                        rm = rm_map.get(d.item_code)
                        if rm:
                            pending_ordered = max(0, flt(d.pending_ordered))
                            rm["rm_pending_so_linked_total"] = rm.get("rm_pending_so_linked_total", 0) + pending_ordered
                            # Same reasoning as the MR reference above: a PO that
                            # already fully received this SO's allocation (pending
                            # <= 0) is a closed request, not something still being
                            # asked for — listing it as a reference next to
                            # "Pending PO: 0.00" implied it was still live. Same
                            # 3-decimal rounding as the MR check, for the same reason.
                            if flt(pending_ordered, 3) > 0:
                                rm["po_documents"] = list(set(rm.get("po_documents", []) + (d.po_list.split(",") if d.po_list else [])))

                    # Draft POs against this RM, same reference-only treatment as
                    # draft_purchase_orders for finished goods — commits nothing
                    # yet, but shows a freshly-raised draft rather than nothing.
                    draft_po_data = frappe.db.sql("""
                        SELECT poi.item_code, GROUP_CONCAT(DISTINCT poi.parent) as po_list
                        FROM `tabPurchase Order Item` poi
                        JOIN `tabPurchase Order` po ON poi.parent = po.name
                        WHERE poi.sales_order = %(so)s AND poi.item_code IN %(items)s AND po.docstatus = 0
                        GROUP BY poi.item_code

                        UNION ALL

                        SELECT source.raw_material_item as item_code, GROUP_CONCAT(DISTINCT source.parent) as po_list
                        FROM `tabPurchase Order Raw Material Source` source
                        JOIN `tabPurchase Order Item` poi ON poi.parent = source.parent AND poi.item_code = source.raw_material_item
                        WHERE source.source_sales_order = %(so)s AND source.raw_material_item IN %(items)s
                          AND poi.docstatus = 0
                        GROUP BY source.raw_material_item
                    """, {"so": sales_order_name, "items": tuple(rm_codes)}, as_dict=1)

                    for d in draft_po_data:
                        rm = rm_map.get(d.item_code)
                        if rm:
                            rm["draft_po_documents"] = list(set(
                                rm.get("draft_po_documents", []) + (d.po_list.split(",") if d.po_list else [])
                            ))

                    # 4. Raw material already sent to a subcontractor for THIS SO
                    # AND still sitting there unconsumed. Once material physically
                    # leaves VV Puram for the jobber, it no longer shows up in
                    # rm_available_stock there — but it hasn't been wasted, it's
                    # been committed to producing this exact order, so it must
                    # still count as coverage RIGHT UP UNTIL a Subcontracting
                    # Receipt actually consumes it. Once consumed, it has already
                    # turned into finished-good stock (which is what shrinks
                    # fg_shortfall itself) — counting it here TOO would be
                    # crediting the same material twice: once as reduced
                    # fg_shortfall, again as RM coverage for whatever NEW
                    # production is still needed beyond that. Subcontracting
                    # Order Supplied Item is ERPNext's own running ledger of
                    # this — supplied_qty minus consumed_qty minus returned_qty
                    # is exactly what's still outstanding at the jobber, whereas
                    # summing Stock Entry Detail (the raw transfer amount, ever
                    # sent) doesn't know a Subcontracting Receipt happened since.
                    #
                    # A subcontracted PO links back to a Sales Order on its own
                    # service-item row (Purchase Order Item.sales_order) — there
                    # is no `Purchase Order Raw Material Source` row for these
                    # (that child table is only populated by the separate
                    # plain-purchase RM flow). And a single subcontracted PO can
                    # combine service-item rows for SEVERAL different Sales
                    # Orders against the same finished good (each its own row,
                    # its own fg_item_qty), all sharing ONE Subcontracting Order
                    # — the outstanding-supplied figure has no per-SO breakdown.
                    # So this SO's credit is its own fg_item_qty's share of the
                    # PO's total fg_item_qty for this finished good, applied to
                    # that outstanding quantity — both subqueries pre-aggregate
                    # to one row per PO first, so a PO with more than one row for
                    # the same SO+finished-good is never fanned out and
                    # double-counted.
                    transfer_data = frappe.db.sql("""
                        SELECT
                            sosi.rm_item_code as item_code,
                            SUM(
                                (sosi.supplied_qty - sosi.consumed_qty - sosi.returned_qty)
                                * this_so.so_fg_qty / po_fg_totals.total_fg_qty
                            ) as outstanding_qty,
                            GROUP_CONCAT(DISTINCT sosi.parent) as sco_list,
                            GROUP_CONCAT(DISTINCT sco.purchase_order) as po_list
                        FROM `tabSubcontracting Order Supplied Item` sosi
                        JOIN `tabSubcontracting Order` sco ON sco.name = sosi.parent AND sco.docstatus = 1
                        JOIN (
                            SELECT parent, SUM(fg_item_qty) as so_fg_qty
                            FROM `tabPurchase Order Item`
                            WHERE sales_order = %(so)s AND fg_item = %(fg_item)s AND fg_item_qty > 0
                            GROUP BY parent
                        ) this_so ON this_so.parent = sco.purchase_order
                        JOIN (
                            SELECT parent, SUM(fg_item_qty) as total_fg_qty
                            FROM `tabPurchase Order Item`
                            WHERE fg_item = %(fg_item)s AND fg_item_qty > 0
                              AND sales_order IS NOT NULL AND sales_order != ''
                            GROUP BY parent
                        ) po_fg_totals ON po_fg_totals.parent = sco.purchase_order
                        WHERE sosi.rm_item_code IN %(items)s
                        GROUP BY sosi.rm_item_code
                    """, {"so": sales_order_name, "fg_item": item_code, "items": tuple(rm_codes)}, as_dict=1)

                    for d in transfer_data:
                        rm = rm_map.get(d.item_code)
                        if rm:
                            transferred_qty = max(0, flt(d.outstanding_qty, 2))
                            rm["rm_transferred_to_sc_total"] = transferred_qty
                            if transferred_qty > 0:
                                rm["transfer_documents"] = d.sco_list.split(",") if d.sco_list else []
                                # The user manages this whole flow from the Purchase
                                # Order, not the Subcontracting Order directly — a
                                # reference naming only the SCO leaves them with no
                                # way back to the document they actually work from.
                                rm["transfer_po_documents"] = d.po_list.split(",") if d.po_list else []

                    # 5. Where the rest of a bulk RM purchase actually went — a raw
                    # material bought in one large batch (one PO covering many
                    # orders' worth) is a SHARED pool: once part of it has been
                    # sent to a subcontractor for a DIFFERENT Sales Order and NOT
                    # YET consumed there, it's gone from that shelf same as if it
                    # were sent for THIS one, and "Stock: 13.00" alone doesn't
                    # explain why that's lower than the full purchase would
                    # suggest. Same outstanding-only rule as this SO's own share
                    # above (supplied minus consumed minus returned) — once a
                    # Subcontracting Receipt consumes it, it has already turned
                    # into THAT order's finished-good stock and stopped being
                    # "elsewhere with your raw material", it's just a completed,
                    # unrelated transaction.
                    total_transfer_data = frappe.db.sql("""
                        SELECT sosi.rm_item_code as item_code,
                               SUM(sosi.supplied_qty - sosi.consumed_qty - sosi.returned_qty) as outstanding_qty
                        FROM `tabSubcontracting Order Supplied Item` sosi
                        JOIN `tabSubcontracting Order` sco ON sco.name = sosi.parent AND sco.docstatus = 1
                        WHERE sosi.rm_item_code IN %(items)s
                        GROUP BY sosi.rm_item_code
                    """, {"items": tuple(rm_codes)}, as_dict=1)
                    for d in total_transfer_data:
                        rm = rm_map.get(d.item_code)
                        if rm:
                            rm["rm_transferred_to_other_so_total"] = max(
                                0, flt(flt(d.outstanding_qty, 2) - rm.get("rm_transferred_to_sc_total", 0), 2))

                for rm in rm_map.values():
                    # Item-level totals, before this line's share is worked out —
                    # what the MR guard (get_so_rm_allowances) and the bulk MR
                    # dialog reason about for the order as a whole.
                    rm["rm_coverage_item_total"] = flt(
                        rm["rm_available_stock"] + rm["rm_pending_so_linked_total"]
                        + rm.get("rm_pending_mr_total", 0) + rm.get("rm_draft_mr_total", 0)
                        + rm.get("rm_transferred_to_sc_total", 0), 3)
                    rm["rm_available_stock_item_total"] = flt(rm["rm_available_stock"], 3)

                    # This line's share: each source as it stands after the
                    # order's earlier lines took theirs (see rm_alloc_used). Stock
                    # first, then what is already at the jobber for this order,
                    # then on order, then requested — the order a line would
                    # actually consume them in.
                    used = rm_alloc_used[rm["rm_code"]]
                    rm["rm_used_by_lines"] = [{"item_code": ic, "qty": flt(q, 3)}
                                              for ic, q in rm_alloc_lines[rm["rm_code"]] if q > 0.0005]
                    need_left = flt(rm["rm_needed_for_shortfall"], 3)
                    for field in ("rm_available_stock", "rm_transferred_to_sc_total",
                                  "rm_pending_so_linked_total", "rm_pending_mr_total",
                                  "rm_draft_mr_total"):
                        total = flt(rm.get(field, 0), 3)
                        left = max(0.0, flt(total - used[field], 3))
                        rm[field] = left
                        take = min(need_left, left)
                        used[field] = flt(used[field] + take, 3)
                        need_left = flt(need_left - take, 3)
                        if field == "rm_available_stock" and take > 0.0005:
                            rm_alloc_lines[rm["rm_code"]].append((item_code, take))
                    rm["rm_used_by_other_lines"] = flt(
                        rm["rm_available_stock_item_total"] - rm["rm_available_stock"], 3)

                    # Physically on the shelf and not picked, whoever it belongs
                    # to — shared across this order's lines the same way. The
                    # part beyond this line's own share is stock held for another
                    # order (or owed to a customer): not this order's, but real,
                    # and what every Subcontract PO path now allows after a
                    # confirm (see check_bom_rm_for_so's RM_HELD).
                    real_item = max(0.0, flt(rm.get("rm_total_stock", 0)) - flt(rm.get("rm_picked_elsewhere", 0)))
                    real_left = max(0.0, flt(real_item - used["real"], 3))
                    used["real"] = flt(used["real"] + min(flt(rm["rm_needed_for_shortfall"]), real_left), 3)
                    rm["rm_on_shelf_held"] = flt(max(0.0, real_left - rm["rm_available_stock"]), 3)

                    # Coverage = Physical + PO + MR (submitted or draft) + already
                    # sent to a subcontractor. Measured against
                    # rm_needed_for_shortfall — NOT rm_required_total (the "Needed"
                    # column) — because Status/Shortfall answer "is raw material
                    # action needed right now", and that is 0 whenever the finished good
                    # itself needs no new production (already in stock, already picked and
                    # ready for DN, etc.). Comparing against rm_required_total instead would
                    # flag "Shortage" on an order that is already fulfilled and about to
                    # ship — the exact wrong signal a real case surfaced.
                    coverage = (
                        rm["rm_available_stock"]
                        + rm["rm_pending_so_linked_total"]
                        + rm.get("rm_pending_mr_total", 0)
                        + rm.get("rm_draft_mr_total", 0)
                        + rm.get("rm_transferred_to_sc_total", 0)
                    )
                    # Compare at the same 2-decimal precision the table itself
                    # displays (Needed/Stock/Shortfall are all shown rounded
                    # to 2dp). A raw floating-point remainder — e.g. 13.999 in
                    # stock against a needed 14.0, a UOM conversion artifact
                    # rather than a genuine gram of missing material — used to
                    # read as a real "Shortage"/"Requested" even though the
                    # displayed numbers show an exact match and a 0.00
                    # shortfall right next to it.
                    # At the Stock Entry's qty precision (3), the same as "Create SCO &
                    # Material Transfer" and the PO submit check (purchase_order.rm_sendable):
                    # at 2 decimals 23.996 against 24 read "In Stock — ready", and the SCO
                    # dialog then stopped it. 3 decimals still absorbs float residue
                    # (13.9999999 → 14.000).
                    needed_r = flt(rm["rm_needed_for_shortfall"], 3)
                    coverage_r = flt(coverage, 3)
                    available_r = flt(rm["rm_available_stock"], 3)
                    shortfall = flt(max(0, needed_r - coverage_r), 3)
                    rm["rm_shortfall_total"] = shortfall
                    # "Covered" must mean stock actually in hand, not "a PO/MR
                    # was raised for it". A pending MR/PO still legitimately
                    # closes the shortfall (nothing new needs to be raised),
                    # but calling that "Covered" reads as "the stock is here"
                    # when it isn't yet — confirmed confusing in practice: an
                    # MR just raised for the full need immediately flipped
                    # this to "Covered" with zero stock on hand. "Requested"
                    # is the honest middle state.
                    transferred_r = flt(rm.get("rm_transferred_to_sc_total", 0), 3)
                    if needed_r <= 0:
                        # Nothing is being drawn on this RM right now (e.g. the
                        # finished good already has enough stock, so fg_shortfall
                        # is 0) — 0 needed is trivially "covered" by any stock
                        # level, including zero, so this must never read as
                        # "Covered" and imply real stock is sitting there.
                        rm["status"] = "Not Required"
                    elif shortfall > 0 and flt(rm["rm_on_shelf_held"], 3) >= flt(shortfall, 3):
                        # Short of its OWN material, but the shelf holds enough —
                        # it belongs to another order. The amber middle state:
                        # an SCO can still go ahead after a confirm naming the
                        # holder; or request its own with the MR button.
                        rm["status"] = "On Shelf — Held by Other Order"
                    elif shortfall > 0:
                        rm["status"] = "Shortage"
                    elif available_r >= needed_r:
                        rm["status"] = "Covered"
                    elif (flt(rm.get("rm_draft_mr_total", 0), 3) > 0
                          and flt(coverage - rm.get("rm_draft_mr_total", 0), 3) < needed_r):
                        # Only closed by an MR that is still a draft: nothing is
                        # requested for real until it's submitted, and the
                        # purchasing side never sees it. Its own state so the
                        # row says so, rather than "Requested" as if it were done.
                        rm["status"] = "MR in Draft"
                    elif transferred_r > 0:
                        # Coverage closes without a genuine shortfall, and at
                        # least some of it is material already sent to the
                        # jobber — job work has physically started on that
                        # much, a materially further-along state than a plain
                        # pending MR/PO nothing has moved on yet. Still true
                        # even when it's a MIX (partly at the jobber, partly
                        # still just a pending MR/PO) — the client renders the
                        # actual split (see rm_transferred_to_sc_total vs
                        # rm_pending_mr_total/rm_pending_so_linked_total on
                        # this same row) rather than collapsing it to one word.
                        rm["status"] = "In Process at Jobber"
                    else:
                        rm["status"] = "Requested"
                    if shortfall > 0:
                        rm_procurement_status["rm_shortfall_exists"] = True
                    if rm["status"] == "Requested":
                        rm_procurement_status["rm_pending_arrival_exists"] = True
                    if rm["status"] == "In Process at Jobber":
                        rm_procurement_status["rm_in_process_exists"] = True
                    if rm["status"] == "MR in Draft":
                        rm_procurement_status["rm_draft_mr_exists"] = True
                    if rm["status"] == "On Shelf — Held by Other Order":
                        rm_procurement_status["rm_held_exists"] = True
                    elif shortfall > 0:
                        rm_procurement_status["rm_truly_short_exists"] = True
                    rm_procurement_status["rm_items_status"].append(rm)

            except Exception as e:
                frappe.log_error(f"RM Breakdown Error for {item_code}", str(e))

        # Delivered is not the same thing as done: a Delivery Note only
        # ships the goods, it never bills them — so a line fully covered by
        # a DN still owes a Sales Invoice before it's actually finished.
        # Sales Order Item's own billed_amt (native ERPNext, kept in sync by
        # SI submit/cancel on both the DN-then-SI and direct SI-with-
        # Update-Stock routes) is the one source that already answers "how
        # much of this line has actually been invoiced" regardless of route.
        total_line_amount = sum(flt(i.amount) for i in so_items)
        total_billed_amt = sum(flt(i.billed_amt) for i in so_items)
        is_fully_billed = total_line_amount <= 0 or total_billed_amt >= total_line_amount - 0.01

        results[pair] = {
            "item_code": item_code, "required_qty": required_qty, "delivered_qty": delivered_qty,
            # Goods delivered then returned (already added back into delivered_qty above): the count, and
            # the Sales Return / Credit Note documents, so the row can show a plain "↩ N returned" marker.
            "returned_qty": returned_qty,
            "return_docs": sorted({d.parent for d in row_dns if flt(d.qty) < 0}),
            "is_fully_billed": is_fully_billed,
            "row_dns": row_dns, "row_sis": row_sis,
            "total_available_stock": total_available_stock, "received_for_so_qty": recv_for_so_qty, "general_stock_qty": general_stock_qty,
            "warehouse_stock": warehouse_stock, "completed_receipt_docs": completed_receipt_docs,
            "draft_receipt_docs": draft_receipt_docs,
            "picked_for_this_so_details": current_picks,
            "picked_draft_qty_so": picked_draft_qty_so,
            "picked_draft_qty_raw": picked_draft_qty_raw,
            "picked_submitted_qty_so_actual": picked_sub_qty_so_actual,
            "picked_submitted_undelivered_qty": picked_sub_undelivered,
            "stale_pick_qty": stale_pick_qty, "stale_pick_lists": stale_pick_lists,
            "blocked_qty": blocked_qty, "stale_blocked_qty": stale_blocked_qty,
            "stale_blockers": stale_blockers,
            "material_requests": material_requests, "total_mr_qty": total_mr_qty,
            "total_mr_pending_qty": total_mr_pending_qty, "total_mr_count": len(material_requests),
            "total_paper_coverage_qty": total_paper_coverage_qty,
            "picked_for_others_qty": picked_for_others_qty, "draft_qty_for_others": draft_qty_for_others, "conflict_details": conflict_details,
            # Bought as raw material, so not pickable for a direct sale of
            # the same item — shown flagged beside the other reservations.
            "rm_earmarked_qty": rm_earmarked_qty,
            "rm_earmarked_this_so": rm_earmarked_this_so,
            "rm_earmarked_by": rm_earmarked_by,
            # Out at a Full Piece jobber on Sales-Order-raised EWOs: every
            # order's (not pickable here), and this order's own share.
            "embroidery_held_qty": embroidery_held_qty,
            "embroidery_this_so_qty": embroidery_this_so_qty,
            "picked_submitted_other_rows": picked_submitted_other_rows, "picked_draft_other_rows": picked_draft_other_rows,
            "incoming_stock": incoming_stock, "total_incoming_qty": total_incoming_qty, "total_incoming_po_count": total_incoming_po_count, "total_incoming_ewo_count": total_incoming_ewo_count,
            "draft_purchase_orders": draft_purchase_orders, "draft_material_requests": draft_material_requests,
            "total_other_po_qty": total_other_po_qty, "total_other_po_qty_draft": total_other_po_qty_draft,
            "total_other_po_count": total_other_po_count, "other_po_list": other_po_list,
            "other_so_demand": other_so_demand.get(item_code, []),
            "is_bom_item": bool(bom_no), "bom_no": bom_no,
            "is_sub_contracted_item": bool(item_meta.get("is_sub_contracted_item")),
            "subcontract_service_item": sc_defaults.get("service_item"),
            "subcontract_supplier": sc_defaults.get("supplier"),
            "subcontract_supplier_name": sc_defaults.get("supplier_name"),
            "rm_procurement_status": rm_procurement_status,
            "customer": so_doc.customer if so_doc else None,
            "customer_name": (so_doc.customer_name or so_doc.customer) if so_doc else None,
            "item_name": (so_items[0].item_name if so_items else item_master_map.get(item_code, {}).get("item_name")),
            "warehouse": warehouse, "stock_uom": stock_uom, "fg_shortfall_for_ewO": fg_shortfall,
            "embroidery_history": so_emb_history.get(item_code, []) if takes_unlinked else [],
            # Set only for one line of a split item (see "Same item on more than one line").
            "line_name": line_name,
            "taken_by_earlier_lines": taken_by_earlier_lines,
            "earlier_line_takes": earlier_line_takes,
            "so_route_lock": so_route_lock,

        }

    return results

import frappe
from frappe.utils import flt

@frappe.whitelist()
def get_full_piece_dashboard_data(po_name=None, doc_name=None):
    """
    Data provider for Full Piece Dashboard. 
    """
    target_id = doc_name or po_name
    
    if not target_id:
        frappe.throw("Document ID is required")

    doctype = "Purchase Order"
    
    if target_id.startswith("SAL-ORD") or frappe.db.exists("Sales Order", target_id):
        doctype = "Sales Order"
    elif not frappe.db.exists("Purchase Order", target_id):
         frappe.throw(f"Document {target_id} not found.")

    parent_doc = frappe.get_doc(doctype, target_id)
    sco_name = None
    
    # 3. CONFIGURE FILTERS
    ewo_filters = {"docstatus": 1}
    
    if doctype == "Purchase Order":
        sco_name = frappe.db.get_value("Subcontracting Order", {"purchase_order": target_id, "docstatus": 1}, "name")
        ewo_filters["purchase_order"] = target_id
    else:
        # Verify link field exists, else fallback logic might be needed
        if frappe.get_meta("Embroidery Work Order").has_field("sales_order_ref"):
            ewo_filters["sales_order_ref"] = target_id

    # 4. GET LINKED WORK ORDERS (Jobs)
    ewos = frappe.get_all("Embroidery Work Order", 
        filters=ewo_filters,
        fields=["name", "date", "full_piece_jobber", "full_piece_stage", "work_type", "panel_stage"],
        order_by="creation desc"
    )

    full_piece_processes = []
    qty_assigned_to_fp = {}      

    if ewos:
        ewo_names = [e.name for e in ewos]
        ewo_items = frappe.get_all("Embroidery Work Order Item", 
            filters={"parent": ["in", ewo_names]}, 
            fields=["parent", "item_code", "item_name", "ordered_qty", "received_qty"]
        )
        
        for i in ewo_items:
            parent_ewo = next((e for e in ewos if e.name == i.parent), None)
            if not parent_ewo: continue

            if parent_ewo.work_type == 'Full Piece Job Work':
                qty_assigned_to_fp[i.item_code] = qty_assigned_to_fp.get(i.item_code, 0) + i.ordered_qty

        for e in ewos:
            if e.work_type == 'Full Piece Job Work':
                items = [i for i in ewo_items if i.parent == e.name]
                html = "<div style='font-size:11px;'>"
                for itm in items:
                    bal = flt(itm.ordered_qty) - flt(itm.received_qty)
                    clr = "#28a745" if bal <= 0 else "#e67e22"
                    html += f"<div><b>{itm.item_name}</b>: {int(itm.ordered_qty)} | <span style='color:{clr}; font-weight:700;'>{ 'Done' if bal <=0 else f'Bal {int(bal)}'}</span></div>"
                html += "</div>"
                e["details_html"] = html
                full_piece_processes.append(e)

    # 5. SOURCE ITEMS & AVAILABILITY
    available_items = []
    
    for item in parent_doc.items:
        # Total Amount currently sitting in Job Cards/Work Orders
        already_sent = flt(qty_assigned_to_fp.get(item.item_code, 0))
        
        stock_qty = 0      # Physical Stock
        balance_avail = 0  # Physical Stock
        required_qty = 0   # How much the dashboard suggests sending
        
        if doctype == "Purchase Order":
            # [LEGACY PO LOGIC]
            total_basis = flt(item.qty) if parent_doc.is_subcontracted == 0 else flt(item.received_qty) 
            stock_qty = total_basis
            balance_avail = total_basis - already_sent # For PO, stock implies "Recvd vs Sent"
            required_qty = balance_avail
        else:
            # [SALES ORDER LOGIC - CORRECTION]
            
            # A. Get Physical Stock from Warehouse (The 'Green' Badge)
            bin_qty = frappe.db.get_value("Bin", 
                {"item_code": item.item_code, "warehouse": item.warehouse}, 
                "actual_qty"
            ) or 0
            
            stock_qty = flt(bin_qty)
            balance_avail = stock_qty
            
            # B. Calculate "Required" (The 'Yellow' Badge)
            # Sales Order Qty - Already Delivered - Already Sent to Jobber (Work in Progress)
            total_needed = flt(item.qty) - flt(item.delivered_qty)
            net_needed = max(0, total_needed - already_sent)
            
            required_qty = net_needed

        available_items.append({
            "item_code": item.item_code,
            "item_name": item.item_name,
            "warehouse": item.warehouse,  # Must return warehouse for frontend to read
            "stock_in_factory": flt(stock_qty), 
            "already_assigned": flt(already_sent),
            "balance_avail": flt(balance_avail) if balance_avail > 0 else 0, # Physical Unpicked Stock
            "required_qty": flt(required_qty) if required_qty > 0 else 0     # Needed Logic
        })

    return {
        "available_items": available_items,
        "active_processes": full_piece_processes,
        "sco_name": sco_name
    }
import frappe
import json
from frappe.utils import flt
from collections import defaultdict # Added for get_item_stock_details_bulk

@frappe.whitelist()
def create_full_piece_receipt(ewo_name, items_data):
    """
    Updates the Embroidery Work Order with received quantities and creates
    a Stock Entry linked to the original Sales Order.
    """
    if isinstance(items_data, str):
        items_data = json.loads(items_data)

    if not items_data:
        frappe.throw("No item data received")

    # 1. Get the Work Order Document and the linked Sales Order
    doc = frappe.get_doc("Embroidery Work Order", ewo_name)
    sales_order_ref = doc.sales_order_ref  # Get the Sales Order ID from the EWO

    if not sales_order_ref:
        # We can still receive stock but it won't be linked. Let's inform the user.
        frappe.msgprint(f"Warning: Sales Order reference not found on {ewo_name}. Stock Entry will be created without a Sales Order link.")

    received_items = []
    # 2. Iterate through incoming data and update EWO rows
    for entry in items_data:
        row_name = entry.get("name") # Child Table Row ID
        qty_received_now = flt(entry.get("qty"))

        for item in doc.items:
            if item.name == row_name:
                current_bal = flt(item.ordered_qty) - flt(item.received_qty)
                if qty_received_now > current_bal:
                    frappe.throw(f"Cannot receive {qty_received_now} for {item.item_code}. Max allowed is {current_bal}.")
                
                item.received_qty = flt(item.received_qty) + qty_received_now
                item.pending_qty = flt(item.ordered_qty) - item.received_qty
                
                if qty_received_now > 0:
                    received_items.append({
                        'item_code': item.item_code,
                        'qty': qty_received_now,
                        'warehouse': item.warehouse
                    })
                break

    doc.save()

    # 3. Create a Stock Entry linked to the Sales Order if items were received
    if received_items:
        se = frappe.new_doc("Stock Entry")
        se.stock_entry_type = "Material Receipt"
        se.posting_date = frappe.utils.nowdate()
        from erp_dacsinc_custom import stock_entry_source
        stock_entry_source.stamp(se, stock_entry_source.SRC_FP_RECEIPT)
        
        # You can add a link to the EWO itself if you have a custom field on Stock Entry
        # e.g., se.custom_ewo_reference = doc.name
        
        for ri in received_items:
            item_row = {
                'item_code': ri['item_code'],
                't_warehouse': ri['warehouse'],
                'qty': ri['qty'],
                'from_bom': 1  # Standard practice for receiving finished goods
            }
            # THIS IS THE KEY CHANGE: Add the sales order link to each item
            if sales_order_ref:
                item_row['sales_order'] = sales_order_ref
            
            se.append("items", item_row)
        
        se.insert()
        se.submit()

    # 4. Check for Global Completion of the EWO
    all_complete = all(flt(item.received_qty) >= flt(item.ordered_qty) for item in doc.items)
    
    if all_complete:
        doc.full_piece_stage = "Received from Full Piece Jobber"
        doc.save()
    
    frappe.msgprint(f"Stock received successfully against {doc.name}")
    return "Success"


@frappe.whitelist()
def bulk_add_stock(item_codes, qty, warehouse):
    """
    Item list view's "Add Stock" bulk action. Creates and submits ONE
    Material Receipt Stock Entry — same stock_entry_type this app already
    uses for programmatic stock receipts (see create_full_piece_receipt
    above) — with one row per selected item, all at the same qty and into
    the same warehouse. Non-stock and disabled items are skipped (reported
    back, not silently dropped); everything else lands in a single
    document so a bad item (e.g. one requiring a batch/serial number)
    fails the whole entry rather than leaving some items updated and
    others not.

    System Manager only — matches the "Add Stock" button itself, which the
    Item list view only shows to that role.
    """
    if "System Manager" not in frappe.get_roles():
        frappe.throw("Only a System Manager can add stock this way.", frappe.PermissionError)

    if isinstance(item_codes, str):
        item_codes = frappe.parse_json(item_codes)
    if not item_codes:
        frappe.throw("Select at least one item.")

    qty = flt(qty)
    if qty <= 0:
        frappe.throw("Quantity must be greater than zero.")
    if not frappe.db.exists("Warehouse", warehouse):
        frappe.throw(f"Warehouse {warehouse} does not exist.")

    item_rows = frappe.get_all(
        "Item", filters={"name": ["in", item_codes]},
        fields=["name", "is_stock_item", "disabled"],
    )
    by_code = {d.name: d for d in item_rows}

    skipped = []
    valid = []
    for code in item_codes:
        item = by_code.get(code)
        if not item:
            skipped.append({"item_code": code, "reason": "Item not found"})
        elif item.disabled:
            skipped.append({"item_code": code, "reason": "Item is disabled"})
        elif not item.is_stock_item:
            skipped.append({"item_code": code, "reason": "Not a stock item"})
        else:
            valid.append(code)

    if not valid:
        return {"added": 0, "skipped": skipped, "stock_entry": None}

    se = frappe.new_doc("Stock Entry")
    se.stock_entry_type = "Material Receipt"
    se.posting_date = frappe.utils.nowdate()
    for code in valid:
        se.append("items", {"item_code": code, "t_warehouse": warehouse, "qty": qty})
    from erp_dacsinc_custom import stock_entry_source
    stock_entry_source.stamp(se, stock_entry_source.SRC_ADD_STOCK_ITEM)
    se.insert()
    se.submit()

    return {"added": len(valid), "skipped": skipped, "stock_entry": se.name}


@frappe.whitelist()
def bulk_assign_merchandiser(customers, merchandiser_user):
    """
    Customer list view's "Assign Merchandiser" bulk action — sets
    Customer.custom_merchandiser_user for every selected Customer. This is
    the exact field Merchandiser User's "own customers only" scoping keys
    off (see get_sales_order_permission_query_conditions /
    get_customer_permission_query_conditions below), so this directly
    controls which Sales Orders and Customers a Merchandiser can see.

    Super Admin only — matches the "Assign Merchandiser" button itself,
    which the Customer list view only shows to that role.
    """
    from erp_dacsinc_custom.custom_customer import can_edit_protected_customer_fields

    # Merchandiser User is a protected customer field (custom_customer.py): Super Admin, or
    # the roles in Admin Settings › Customer.
    if "Super Admin" not in frappe.get_roles() and not can_edit_protected_customer_fields():
        frappe.throw("You can't assign a Merchandiser (Admin Settings › Customer).", frappe.PermissionError)

    if isinstance(customers, str):
        customers = frappe.parse_json(customers)
    if not customers:
        frappe.throw("Select at least one customer.")
    if not merchandiser_user or not frappe.db.exists("User", merchandiser_user):
        frappe.throw(f"User {merchandiser_user} does not exist.")

    updated = []
    for customer in customers:
        if not frappe.db.exists("Customer", customer):
            continue
        frappe.db.set_value("Customer", customer, "custom_merchandiser_user", merchandiser_user)
        updated.append(customer)

    return {"updated": len(updated)}


@frappe.whitelist()
def get_linked_delivery_notes(sales_order_name):
    if not sales_order_name: return []
    dn_names = frappe.db.get_all("Delivery Note Item", filters={"against_sales_order": sales_order_name, "docstatus": 1}, pluck="parent", distinct=True)
    if not dn_names: return []
    return frappe.db.get_all(
        "Delivery Note",
        filters={"name": ["in", dn_names]},
        fields=["name", "customer", "customer_name", "posting_date", "status",
                "grand_total", "currency", "per_billed", "lr_no"],
        order_by="posting_date desc"
    )
    
@frappe.whitelist()
def get_linked_sales_invoices(sales_order_name):
    if not sales_order_name: return []
    si_names = frappe.db.get_all("Sales Invoice Item", filters={"sales_order": sales_order_name, "docstatus": 1}, pluck="parent", distinct=True)
    if not si_names: return []
    return frappe.db.get_all(
        "Sales Invoice",
        filters={"name": ["in", si_names]},
        fields=["name", "customer", "customer_name", "posting_date", "due_date",
                "status", "grand_total", "outstanding_amount", "currency"],
        order_by="posting_date desc"
    )


def _get_pick_blockers(item_codes):
    """
    Pick Lists that ERPNext still counts as HOLDING stock of these items.

    Mirrors PickList._get_pick_list_items(): anything not Completed/Cancelled keeps
    its picked (or planned) quantity reserved, which is subtracted from Bin stock
    when locations are worked out. A Pick List left Open after the goods were
    delivered straight off the Sales Order therefore blocks all further picking.

    `so_delivered` is read from Delivery Note Item.so_detail, which is populated
    whether or not the Delivery Note came from the Pick List — that is how a stale
    row is detected.
    """
    if not item_codes:
        return []

    return frappe.db.sql("""
        SELECT
            pl.name AS pick_list, pl.status AS pick_status, pl.per_delivered,
            pli.item_code, pli.warehouse, pli.sales_order, pli.sales_order_item,
            pli.qty, pli.picked_qty, IFNULL(pli.delivered_qty, 0) AS delivered_qty,
            CASE WHEN pli.picked_qty > 0 AND pli.docstatus = 1
                 THEN pli.picked_qty - IFNULL(pli.delivered_qty, 0)
                 ELSE pli.stock_qty END AS held_qty,
            ((SELECT IFNULL(SUM(dni.qty), 0) FROM `tabDelivery Note Item` dni
               WHERE dni.so_detail = pli.sales_order_item AND dni.docstatus = 1)
             +
             (SELECT IFNULL(SUM(sii.qty), 0) FROM `tabSales Invoice Item` sii
               JOIN `tabSales Invoice` si ON si.name = sii.parent
               WHERE sii.so_detail = pli.sales_order_item AND si.docstatus = 1 AND IFNULL(si.update_stock, 0) = 1)
            ) AS so_delivered,
            (SELECT IFNULL(soi.qty, 0) FROM `tabSales Order Item` soi
               WHERE soi.name = pli.sales_order_item) AS so_line_qty
        FROM `tabPick List Item` pli
        JOIN `tabPick List` pl ON pl.name = pli.parent
        WHERE pli.item_code IN %(items)s
          AND (pli.picked_qty > 0 OR pli.stock_qty > 0)
          AND pl.status NOT IN ('Completed', 'Cancelled')
          AND pli.docstatus != 2
    """, {"items": tuple(item_codes)}, as_dict=1)


@frappe.whitelist()
def reconcile_pick_lists(pick_lists=None, sales_order=None, item_code=None):
    """
    (Called from the Sales Order stock widget → "Fix stale Pick Lists")

    Re-runs the delivery calculation on submitted Pick Lists and writes the result.
    A Pick List whose Sales Order line was delivered by another route keeps
    per_delivered = 0 and status "Open" forever, and while it is Open ERPNext keeps
    its quantity reserved — which silently blocks every future pick of that item.

    This is the same computation the Delivery Note hook performs; running it on
    demand repairs rows whose Delivery Note was submitted before the hook existed
    or whose hook run failed.
    """
    if isinstance(pick_lists, str):
        try:
            pick_lists = json.loads(pick_lists)
        except ValueError:
            pick_lists = [pick_lists]

    names = list(pick_lists or [])

    if not names and (sales_order or item_code):
        filters = {"docstatus": 1}
        if sales_order:
            filters["sales_order"] = sales_order
        if item_code:
            filters["item_code"] = item_code
        names = frappe.db.get_all("Pick List Item", filters=filters, pluck="parent", distinct=True)

    if not names:
        return {"updated": [], "unchanged": [], "message": _("No Pick Lists to reconcile.")}

    updated, unchanged = [], []
    for name in names:
        try:
            pl_doc = frappe.get_doc("Pick List", name)
            if pl_doc.docstatus != 1:
                continue

            new_status = _calculate_pick_list_delivery_status(pl_doc)
            changed = (
                flt(pl_doc.per_delivered) != flt(new_status.get("per_delivered"))
                or pl_doc.status != new_status.get("status")
                or pl_doc.get("delivery_status") != new_status.get("delivery_status")
            )
            if changed:
                frappe.db.set_value("Pick List", name, new_status)
                updated.append({"pick_list": name, **new_status})
            else:
                unchanged.append(name)
        except Exception:
            frappe.log_error(title=f"Reconcile failed for Pick List {name}",
                             message=frappe.get_traceback())

    return {
        "updated": updated,
        "unchanged": unchanged,
        "message": _("{0} Pick List(s) updated.").format(len(updated)) if updated
                   else _("Nothing needed changing.")
    }


@frappe.whitelist()
def get_linked_procurement_docs(sales_order_name):
    """
    (Called from the Sales Order stock widget)

    The buying side of a Sales Order in one place: what was requested (Material
    Request), what was ordered (Purchase Order) and what actually arrived
    (Purchase Receipt / Subcontracting Receipt).

    Quantities are aggregated over the rows that belong to THIS Sales Order, so a
    Purchase Order covering several orders reports only this order's share.
    """
    if not sales_order_name:
        return {"material_requests": [], "purchase_orders": [], "purchase_receipts": []}

    material_requests = frappe.db.sql("""
        SELECT
            mr.name, mr.transaction_date, mr.schedule_date, mr.material_request_type,
            mr.status, mr.docstatus, mr.per_ordered, mr.per_received,
            COUNT(DISTINCT mri.item_code) AS item_count,
            SUM(mri.qty) AS qty,
            SUM(mri.ordered_qty) AS ordered_qty,
            SUM(mri.received_qty) AS received_qty
        FROM `tabMaterial Request Item` mri
        JOIN `tabMaterial Request` mr ON mr.name = mri.parent
        WHERE mri.sales_order = %(so)s AND mr.docstatus < 2
        GROUP BY mr.name, mr.transaction_date, mr.schedule_date, mr.material_request_type,
                 mr.status, mr.docstatus, mr.per_ordered, mr.per_received
        ORDER BY mr.transaction_date DESC
    """, {"so": sales_order_name}, as_dict=1)

    purchase_orders = frappe.db.sql("""
        SELECT
            po.name, po.transaction_date, po.schedule_date, po.status, po.docstatus,
            po.supplier, sup.supplier_name, po.is_subcontracted,
            po.currency, po.per_received, po.per_billed,
            COUNT(DISTINCT poi.item_code) AS item_count,
            SUM(CASE WHEN po.is_subcontracted = 1 THEN poi.fg_item_qty ELSE poi.qty END) AS qty,
            SUM(poi.received_qty) AS received_qty,
            SUM(poi.amount) AS amount
        FROM `tabPurchase Order Item` poi
        JOIN `tabPurchase Order` po ON po.name = poi.parent
        LEFT JOIN `tabSupplier` sup ON sup.name = po.supplier
        WHERE poi.sales_order = %(so)s AND po.docstatus < 2
        GROUP BY po.name, po.transaction_date, po.schedule_date, po.status, po.docstatus,
                 po.supplier, sup.supplier_name, po.is_subcontracted, po.currency,
                 po.per_received, po.per_billed
        ORDER BY po.transaction_date DESC
    """, {"so": sales_order_name}, as_dict=1)

    # Purchase Receipts link to the order directly; Subcontracting Receipts only
    # through the Purchase Order Item they were raised against.
    purchase_receipts = frappe.db.sql("""
        (SELECT
            'Purchase Receipt' AS doctype, pr.name, pr.posting_date, pr.status, pr.docstatus,
            pr.supplier, sup.supplier_name, pr.is_subcontracted, pr.currency,
            COUNT(DISTINCT pri.item_code) AS item_count,
            SUM(pri.received_qty) AS qty, SUM(pri.amount) AS amount
         FROM `tabPurchase Receipt Item` pri
         JOIN `tabPurchase Receipt` pr ON pr.name = pri.parent
         LEFT JOIN `tabSupplier` sup ON sup.name = pr.supplier
         WHERE pri.sales_order = %(so)s AND pr.docstatus < 2
         GROUP BY pr.name, pr.posting_date, pr.status, pr.docstatus, pr.supplier,
                  sup.supplier_name, pr.is_subcontracted, pr.currency)

        UNION ALL

        (SELECT
            'Subcontracting Receipt' AS doctype, scr.name, scr.posting_date, scr.status, scr.docstatus,
            scr.supplier, sup.supplier_name, 1 AS is_subcontracted,
            NULL AS currency,   -- Subcontracting Receipt has no currency field
            COUNT(DISTINCT scri.item_code) AS item_count,
            SUM(scri.qty) AS qty, SUM(scri.amount) AS amount
         FROM `tabSubcontracting Receipt Item` scri
         JOIN `tabSubcontracting Receipt` scr ON scr.name = scri.parent
         JOIN `tabPurchase Order Item` poi ON poi.name = scri.purchase_order_item
         LEFT JOIN `tabSupplier` sup ON sup.name = scr.supplier
         WHERE poi.sales_order = %(so)s AND scr.docstatus < 2
         GROUP BY scr.name, scr.posting_date, scr.status, scr.docstatus, scr.supplier,
                  sup.supplier_name)

        ORDER BY posting_date DESC
    """, {"so": sales_order_name}, as_dict=1)

    return {
        "material_requests": material_requests,
        "purchase_orders": purchase_orders,
        "purchase_receipts": purchase_receipts,
    }


def _share_same_item_lines_in_time_order(doc, want_stock_by_line):
    """ERPNext's Pick List mapper shares the stock it finds between a Sales Order's lines in ROW
    order (a line it has nothing left for gets no row at all). When the same item is on several of
    the lines in want_stock_by_line, share that same total out in TIME order instead — earliest
    delivery date first, then row order — each line up to its want (stock units); a line ERPNext
    left out gets a row copied from its sibling. Only when the item's rows are one per line in one
    warehouse; anything else stays as ERPNext made it. Rows left with nothing get _time_drop.
    (docs/so-rm-po-subcontracting-flow.md, "Same item on more than one line")"""
    wanted = {k: flt(v) for k, v in (want_stock_by_line or {}).items() if flt(v) > 0.0005}
    if not wanted:
        return
    rows = {r.name: r for r in frappe.get_all(
        "Sales Order Item", filters={"name": ["in", list(wanted)]},
        fields=["name", "item_code", "delivery_date", "idx", "parent", "uom", "conversion_factor"])}
    so_dates = {r.name: r.delivery_date for r in frappe.get_all(
        "Sales Order", filters={"name": ["in", list({r.parent for r in rows.values()}) or [""]]},
        fields=["name", "delivery_date"])}
    rank = lambda n: _so_line_time_rank(rows[n], frappe._dict(delivery_date=so_dates.get(rows[n].parent)))
    by_item = defaultdict(list)
    for n, r in rows.items():
        by_item[r.item_code].append(n)
    for item_code, lines in by_item.items():
        # The pool is what ERPNext found free for ALL of the item's lines here — also a line not
        # asked for (the caller drops that row), so a lone later-dated line can't keep it.
        item_locs = [l for l in doc.locations if l.item_code == item_code and l.get("sales_order_item")]
        if not item_locs or len({l.sales_order_item for l in item_locs} | set(lines)) < 2:
            continue  # the item is on one line only: nothing to share
        if len({l.sales_order_item for l in item_locs}) != len(item_locs) \
                or len({l.get("warehouse") for l in item_locs}) != 1 or not item_locs[0].get("warehouse"):
            continue
        pool = sum(flt(l.stock_qty) for l in item_locs)
        have = {l.sales_order_item: l for l in item_locs}
        for n in lines:
            if n not in have:
                row = {k: v for k, v in item_locs[0].as_dict().items()
                       if k not in ("name", "idx", "parent", "parentfield", "parenttype", "creation", "modified")}
                row.update({"sales_order_item": n, "uom": rows[n].uom or row.get("uom"),
                            "conversion_factor": flt(rows[n].conversion_factor) or 1,
                            "qty": 0, "stock_qty": 0, "picked_qty": 0})
                have[n] = doc.append("locations", row)
        for n, loc in have.items():
            if n not in wanted:
                loc._time_drop = True
        left = pool
        for n in sorted(lines, key=rank):
            loc = have[n]
            take = flt(min(wanted[n], left), 3)
            left = flt(left - take, 3)
            loc.stock_qty = take
            loc.qty = flt(take / (flt(loc.get("conversion_factor")) or 1), 3)
            loc._time_drop = take <= 0.0005


@frappe.whitelist()
def create_pick_list_for_items(sales_order, items=None):
    """
    (Called from the Sales Order stock widget)

    ERPNext only ships a whole-order mapper
    (erpnext.selling.doctype.sales_order.sales_order.create_pick_list), which maps
    every pending line. This reuses that mapper for correct field mapping and
    then trims the result to the requested rows and quantities.

    Always one Pick List per Sales Order line — never combines more than one
    line into a single Pick List, matching sales_order_on_submit's automatic
    behaviour (see _create_pick_lists_one_per_item). The per-row "Pick"
    button only ever requests one line, so that case still returns an
    UNSAVED Pick List for the user to review and save themselves. The bulk
    "Create Pick List" button can request several lines at once — those are
    inserted immediately, one Pick List per line, and their names are
    returned under "created" for the caller to open the review modal on
    (see get_pick_lists_for_so / show_so_picklists_modal in sales_order.js).

    items: [{"sales_order_item": "<SO Item row>", "item_code": "...", "qty": n}, ...]
           Pass nothing to keep every pending line.
    """
    from erpnext.selling.doctype.sales_order.sales_order import (
        create_pick_list as erpnext_create_pick_list,
    )

    if isinstance(items, str):
        items = json.loads(items or "[]")

    doc = erpnext_create_pick_list(sales_order)

    if not doc.get("locations"):
        # "Nothing pending" is rarely the real reason. The usual cause is another
        # Pick List still holding the stock — explain which one, and whether it is
        # stale, instead of leaving the user guessing.
        wanted_items = [r.get("item_code") for r in (items or []) if r.get("item_code")]
        if not wanted_items:
            wanted_items = list({i.item_code for i in frappe.get_doc("Sales Order", sales_order).items})

        blockers = _get_pick_blockers(wanted_items)
        blocking = [b for b in blockers if flt(b.held_qty) > 0]

        if blocking:
            stale = [b for b in blocking if flt(b.so_delivered) >= flt(b.qty) > 0]
            lines = []
            for b in blocking:
                tag = _(" — already delivered on {0}, so this Pick List is stale").format(b.sales_order) \
                      if b in stale else ""
                lines.append("• {0} ({1}) is holding {2} of {3}{4}".format(
                    b.pick_list, b.pick_status, flt(b.held_qty), b.item_code, tag))

            msg = _("Cannot build a Pick List — the stock is held by other Pick Lists:") \
                + "<br><br>" + "<br>".join(lines)

            if stale:
                msg += "<br><br>" + _(
                    "Those Sales Orders were delivered without going through the Pick List, "
                    "so it never closed. Use <b>Fix stale Pick Lists</b> on the stock table to "
                    "release the reservation, then create the Pick List again."
                )
            frappe.throw(msg, title=_("Stock is reserved elsewhere"))

        frappe.throw(_(
            "Nothing is pending to pick on {0} — every line is already delivered or fully picked."
        ).format(sales_order))

    if items:
        wanted_by_row, wanted_by_item = {}, {}
        for r in items:
            qty = flt(r.get("qty")) or None
            # A request naming its line is for that line only. Falling back to the item as well
            # made a pick for one line also pick every other line of the same item on the order.
            if r.get("sales_order_item"):
                wanted_by_row[r["sales_order_item"]] = qty
            elif r.get("item_code"):
                wanted_by_item[r["item_code"]] = qty

        # Same item on several of the requested lines: ERPNext shared the stock in row order —
        # share it in time order, each line up to what was asked for it.
        # A line asked for without a qty wants what it still has open.
        _so_open = {r.name: (r, max(0.0, flt(r.stock_qty) - flt(r.picked_qty))) for r in frappe.get_all(
            "Sales Order Item", filters={"parent": sales_order, "name": ["in", list(wanted_by_row) or [""]]},
            fields=["name", "stock_qty", "picked_qty", "conversion_factor"])}
        _share_same_item_lines_in_time_order(doc, {
            n: (flt(q) * (flt(_so_open[n][0].conversion_factor) or 1) if q else _so_open[n][1])
            for n, q in wanted_by_row.items() if n in _so_open})

        keep = []
        for loc in doc.locations:
            if loc.get("_time_drop"):
                continue
            if loc.sales_order_item in wanted_by_row:
                new_qty = wanted_by_row[loc.sales_order_item]
            elif loc.item_code in wanted_by_item:
                new_qty = wanted_by_item[loc.item_code]
            else:
                continue

            # Never pick more than the mapper says is still outstanding.
            if new_qty and new_qty < flt(loc.qty):
                loc.qty = new_qty
                loc.stock_qty = new_qty * flt(loc.conversion_factor or 1)
                if loc.get("picked_qty"):
                    loc.picked_qty = 0
            keep.append(loc)

        if not keep:
            frappe.throw(_(
                "Nothing pending to pick for the selected item on {0}. "
                "It may already be delivered or fully picked."
            ).format(sales_order))

        doc.locations = keep

    distinct_lines = {loc.sales_order_item or loc.item_code for loc in doc.locations}

    if len(distinct_lines) <= 1:
        for idx, loc in enumerate(doc.locations, start=1):
            loc.idx = idx
        doc.insert(ignore_permissions=True)
        return {"created": [doc.name]}

    created = _split_and_insert_pick_lists(doc)
    if not created:
        frappe.throw(_("Could not create any Pick List for {0} — see the Error Log.").format(sales_order))
    return {"created": created}


def _request_bom_cache():
    """A dict scoped to the current request, so BOM explosions and their Bin
    stock snapshots are computed once per page load and shared across every
    check_bom_raw_materials_in_stock call in it (the tracker checks many Sales
    Orders against the same BOMs). frappe.local is torn down when the request
    ends, so nothing leaks between requests or users."""
    cache = getattr(frappe.local, "_of_bom_rm_cache", None)
    if cache is None:
        cache = frappe.local._of_bom_rm_cache = {}
    return cache


def _bom_rm_lines(bom_nos):
    """{bom_no: [raw material line]} for check_bom_raw_materials_in_stock: qty for ONE finished good and what is on
    the shelf. A BOM that doesn't exist (no quantity) has no lines, which reads as fulfilled."""
    out = {b: [] for b in bom_nos}
    if not out:
        return out
    p = {"boms": tuple(out)}
    batch_qty = {n: q for n, q in frappe.db.sql("SELECT name, quantity FROM `tabBOM` WHERE name IN %(boms)s", p) if q is not None}
    bom_items = frappe.db.sql("""
        SELECT parent, item_code, item_name, uom, stock_uom, stock_qty, qty
        FROM `tabBOM Item` WHERE parent IN %(boms)s ORDER BY parent, idx
    """, p, as_dict=True)
    stock_map = {}
    if bom_items:
        for s in frappe.db.sql("""
            SELECT item_code, SUM(actual_qty) as qty FROM `tabBin`
            WHERE item_code IN %s AND actual_qty > 0 AND warehouse = %s GROUP BY item_code
        """, (tuple({bi.item_code for bi in bom_items}), "VV Puram - IND"), as_dict=1):
            stock_map[s.item_code] = flt(s.qty)
    for bi in bom_items:
        if bi.parent not in batch_qty:
            continue
        # BOM Item.stock_qty is the qty needed for the BOM's OWN reference
        # quantity (BOM.quantity — usually 1, but not always), not
        # automatically "per 1 finished good" — normalizing by it here is
        # what makes `qty_per_fg` actually mean that, for any BOM whose own
        # Quantity isn't 1 (same normalization get_pending_so_with_raw_materials_summary
        # and _explode_rm_requirements apply to this same BOM data).
        qty_per_fg = (flt(bi.stock_qty) if bi.stock_qty else flt(bi.qty)) / (flt(batch_qty[bi.parent]) or 1.0)
        out[bi.parent].append({
            "item_code": bi.item_code,
            "item_name": bi.item_name or frappe.db.get_value("Item", bi.item_code, "item_name") or bi.item_code,
            "uom": bi.uom or bi.stock_uom,
            "qty_per_fg": qty_per_fg,
            "available_qty": stock_map.get(bi.item_code, 0.0),
        })
    return out


def prime_bom_cache(bom_nos):
    """Read these BOMs in one go for the checks that follow in this request (the Sales Tracker's)."""
    cache = _request_bom_cache()
    cache.update(_bom_rm_lines([b for b in bom_nos if b and b not in cache]))


def check_bom_raw_materials_in_stock(bom_no, qty_needed, bom_cache=None, sales_order=None):
    """
    True only if every raw material in `bom_no` has enough qty physically in
    tabBin at the main stock warehouse (VV Puram - IND — same scoping, and
    the same measure, as rm_available_stock in get_item_stock_details_bulk)
    to cover `qty_needed` units of the finished good. A pending Material
    Request or Purchase Order for the shortfall does NOT count as fulfilled
    here — only stock actually on hand right now. This is the one place the
    "physically in stock" rule lives; every PO-creation guard for a BOM item
    reuses it so the same Sales Order Item reads the same way everywhere.

    Returns (is_fulfilled, shortages) where shortages is a list of
    {"item_code", "item_name", "uom", "required_qty", "available_qty"} for
    every raw material that falls short — empty when is_fulfilled is True.

    `bom_cache` is an optional dict a caller can pass in and reuse across
    several calls in the same request, so the same BOM is never exploded
    (and its stock re-queried) more than once. Deliberately does not net
    stock consumption across multiple calls sharing one cache — each call is
    a snapshot against current Bin quantities, same as elsewhere in this file.
    """
    qty_needed = flt(qty_needed)
    if not bom_no or qty_needed <= 0:
        return True, []

    # One request-level cache shared across every call (see _request_bom_cache):
    # the same BOM is exploded, and its stock snapshotted, once per page load
    # instead of once per Sales Order. A snapshot against current Bin quantities
    # is exactly the existing contract (the docstring above), so sharing it is
    # value-identical — the DB doesn't change mid-request.
    cache = bom_cache if bom_cache is not None else _request_bom_cache()
    rm_lines = cache.get(bom_no)
    if rm_lines is None:
        rm_lines = _bom_rm_lines([bom_no])[bom_no]
        cache[bom_no] = rm_lines

    # With a Sales Order in hand, "available" means what THAT order may draw —
    # its own earmarked material plus genuinely free stock — not the warehouse
    # total. Reading the Bin total is what let the Sales Tracker offer "Create
    # Subcontract PO" on an order whose own Raw Material Pipeline said
    # Shortage on the same screen (confirmed on SAL-ORD-2026-00130: 20 fabric
    # red on hand, 0 of it this order's to use). Callers with no Sales Order
    # keep the old warehouse-total behaviour.
    pools = {}
    if sales_order:
        from erp_dacsinc_custom.order_flow_api import _rm_stock_pools, _rm_available_for
        codes = {rm["item_code"] for rm in rm_lines}
        # Set only while the Sales Tracker works out its stages (order_flow_api._rm_ready_for_sco) or the Bulk Production list;
        # everything that checks before writing still reads the stock afresh.
        shared = getattr(frappe.local, "_of_rm_pools", None)
        pools = shared if shared is not None and codes <= shared.keys() else _rm_stock_pools(codes, "VV Puram - IND")

    shortages = []
    for rm in rm_lines:
        required_qty = flt(rm["qty_per_fg"]) * qty_needed
        if required_qty <= 0:
            continue
        if sales_order:
            available = _rm_available_for(pools.get(rm["item_code"]), sales_order)
        else:
            available = flt(rm["available_qty"])
        # Round to the same 2dp the RM Pipeline widget displays before
        # comparing — otherwise a UOM-conversion remainder (13.999 in stock
        # against a required 14.0) blocks the Subcontract PO here even when
        # the widget's own numbers, and this same check re-run on the exact
        # 2dp-rounded figures, agree it's fully covered.
        if flt(available, 2) < flt(required_qty, 2):
            shortages.append({
                "item_code": rm["item_code"], "item_name": rm["item_name"], "uom": rm["uom"],
                "required_qty": required_qty, "available_qty": flt(available),
            })

    return (len(shortages) == 0), shortages


# The three states every raw-material check shares — the SO widget's RM
# Pipeline, the PO form's "Fetch Pending Sales Orders" dialog, the
# Subcontract PO buttons, and "Create Subcontracting Docs" (the actual
# transfer). Worst line wins for a whole BOM.
RM_COVERED = "covered"   # this order's own share covers it
RM_HELD = "held"         # physically on the shelf, but reserved for another order / owed to a customer — BLOCKED like short
RM_SHORT = "short"       # not physically on the shelf at all
_RM_STATE_RANK = {RM_COVERED: 0, RM_HELD: 1, RM_SHORT: 2}


def rm_line_state(pool, sales_orders, required):
    """
    One raw material, `required` of it, for `sales_orders` (one order, or
    every order a Purchase Order carries). Returns
    {"state", "own", "on_shelf", "held_by", "owed_to_customers"}:

      own        what these orders may draw as their own — their earmarks
                 (already fitted to real stock, see _rm_stock_pools) plus
                 unclaimed stock
      on_shelf   physically at the main warehouse and not already picked
                 for a delivery — what ERPNext itself will let a transfer take
      held_by    {other_so: qty} holding the difference, so the warning can
                 name who the material belongs to

    `held` is the case the two sides of this app used to disagree on: the SO
    said "no stock" (none of it is this order's), while the PO side read the
    warehouse total and let the SCO go ahead on another order's material —
    which then failed later, for THAT order, with "insufficient stock".
    """
    from erp_dacsinc_custom.order_flow_api import _rm_available_for, _rm_borrowable_from
    pool = pool or {}
    orders = [so for so in (sales_orders or []) if so]
    free = max(0.0, flt(pool.get("free", 0)))
    own = sum(flt((pool.get("earmarked") or {}).get(so, 0)) for so in orders) + free if orders \
        else max(0.0, flt(pool.get("physical", 0)) - flt(pool.get("picked", 0)))
    on_shelf = max(0.0, flt(pool.get("physical", 0)) - flt(pool.get("picked", 0)))
    own = min(own, on_shelf)
    required = flt(required)
    if flt(own, 2) >= flt(required, 2):
        state = RM_COVERED
    elif flt(on_shelf, 2) >= flt(required, 2):
        state = RM_HELD
    else:
        state = RM_SHORT
    held_by = {}
    for so in orders[:1]:
        held_by = {k: v for k, v in (_rm_borrowable_from(pool, so) or {}).items() if k not in orders}
    return {
        "state": state,
        "own": flt(own, 3),
        "on_shelf": flt(on_shelf, 3),
        "held_by": {k: flt(v, 3) for k, v in held_by.items()},
        "owed_to_customers": flt(pool.get("sell_committed", 0), 3),
    }


def check_bom_rm_for_so(bom_no, qty_needed, sales_order, bom_cache=None):
    """
    check_bom_raw_materials_in_stock, answered in the three shared states
    for `qty_needed` finished units of `bom_no` on `sales_order`.

    Returns {"state", "lines": [{"item_code", "item_name", "uom", "required",
    "own", "on_shelf", "held_by", "owed_to_customers", "state"}, ...]} —
    `state` is the worst line. Callers block both RM_SHORT and RM_HELD —
    RM_HELD only exists so the message can name which order the stock is
    reserved for (and tell the user to Request RM), never as an override.
    """
    from erp_dacsinc_custom.order_flow_api import _rm_stock_pools
    qty_needed = flt(qty_needed)
    if not bom_no or qty_needed <= 0:
        return {"state": RM_COVERED, "lines": []}
    cache = bom_cache if bom_cache is not None else {}
    # Fills cache[bom_no] with the BOM's per-unit lines (qty_per_fg already
    # normalised by the BOM's own quantity) — the one BOM explosion every
    # raw-material check shares.
    check_bom_raw_materials_in_stock(bom_no, qty_needed, cache)
    rm_lines = cache.get(bom_no) or []
    pools = _rm_stock_pools({rm["item_code"] for rm in rm_lines}, MAIN_WAREHOUSE) if rm_lines else {}

    lines, worst = [], RM_COVERED
    for rm in rm_lines:
        required = flt(flt(rm["qty_per_fg"]) * qty_needed, 3)
        if required <= 0:
            continue
        info = rm_line_state(pools.get(rm["item_code"]), [sales_order], required)
        lines.append({"item_code": rm["item_code"], "item_name": rm["item_name"], "uom": rm["uom"],
                      "required": required, **info})
        if _RM_STATE_RANK[info["state"]] > _RM_STATE_RANK[worst]:
            worst = info["state"]
    return {"state": worst, "lines": lines}


def rm_held_warning(lines, sales_order=None):
    """One line per material blocked because the stock on the shelf was bought for another order — for the error messages."""
    parts = []
    for l in lines or []:
        if l.get("state") != RM_HELD:
            continue
        holders = ", ".join(f"{so} ({flt(q, 2)})" for so, q in (l.get("held_by") or {}).items())
        if not holders and flt(l.get("owed_to_customers")) > 0:
            holders = _("customers' undelivered orders")
        parts.append(_("{0}: {1} {2} short — the stock on the shelf was bought for {3} and stays with that order").format(
            l["item_code"], flt(flt(l["required"]) - flt(l["own"]), 2), l.get("uom") or "", holders or _("another order")))
    return parts


def rm_not_available_text(lines):
    """
    "Fabric blue needs 60 Meter, this order has 0 (the rest on the shelf was bought for
    SAL-ORD-2026-00147 and stays with that order)" for every line that is not covered —
    the one wording every blocked-RM message uses (PO dialogs, SCO transfer, bulk SPO);
    the screens say the same ("bought for … — stays with that order").
    """
    parts = []
    for l in lines or []:
        if l.get("state") == RM_COVERED:
            continue
        txt = _("{0} needs {1} {2}, this order has {3}").format(
            l["item_code"], flt(l["required"], 2), l.get("uom") or "", flt(l.get("own"), 2))
        holders = ", ".join(so for so in (l.get("held_by") or {}))
        if l.get("state") == RM_HELD:
            txt += _(" (the rest on the shelf was bought for {0} and stays with that order)").format(
                holders or _("customers' undelivered orders"))
        parts.append(txt)
    return "; ".join(parts)


def _resolve_subcontract_service_and_supplier(item_code):
    """
    Service item + supplier for a subcontract PO line covering `item_code`.

    The service item is looked up from Subcontracting BOM first — ERPNext's own
    finished-good -> service-item mapping (Subcontracting BOM list), which needs
    no prior Purchase Order to exist at all. Only if this finished good has no
    Subcontracting BOM configured does it fall back to mining the most recent
    subcontracted PO for this finished good, then the last one used anywhere.
    Throws if no service item can be resolved at all — a subcontract PO line
    with no service item is not a valid document to hand back to the caller.

    Factored out of make_subcontract_purchase_order so
    make_subcontract_purchase_orders_bulk (several finished goods, possibly
    several different suppliers, in one action) resolves each line exactly
    the same way as the single-item path always has.
    """
    service_item = None
    supplier = None

    try:
        from erpnext.subcontracting.doctype.subcontracting_bom.subcontracting_bom import (
            get_subcontracting_boms_for_finished_goods,
        )
        sc_bom = get_subcontracting_boms_for_finished_goods([item_code]).get(item_code)
        if sc_bom:
            service_item = sc_bom.get("service_item")
    except Exception:
        frappe.log_error(title=f"Subcontracting BOM lookup failed for {item_code}",
                          message=frappe.get_traceback())

    defaults = frappe.db.sql("""
        SELECT poi.item_code AS service_item, po.supplier
        FROM `tabPurchase Order Item` poi
        JOIN `tabPurchase Order` po ON po.name = poi.parent
        LEFT JOIN `tabSupplier` sup ON sup.name = po.supplier
        WHERE po.is_subcontracted = 1 AND poi.fg_item = %s AND po.docstatus < 2
        ORDER BY po.creation DESC LIMIT 1
    """, item_code, as_dict=1)

    if defaults:
        service_item = service_item or defaults[0].service_item
        supplier = defaults[0].supplier

    if not service_item:
        fallback = frappe.db.sql("""
            SELECT poi.item_code AS service_item
            FROM `tabPurchase Order Item` poi
            JOIN `tabPurchase Order` po ON po.name = poi.parent
            WHERE po.is_subcontracted = 1 AND po.docstatus < 2
            ORDER BY po.creation DESC LIMIT 1
        """, as_dict=1)
        service_item = fallback[0].service_item if fallback else None

    if not service_item:
        frappe.throw(_(
            "No subcontracting service item is configured for {0}. Add a Subcontracting "
            "BOM mapping this finished good to a service item, or create one subcontracted "
            "Purchase Order manually first — either way, this button will reuse it next time."
        ).format(item_code))

    return service_item, supplier


def _build_subcontract_po_line(item_code, fg_qty, schedule_date, sales_order, so_item, warehouse):
    """One Purchase Order Item row for a subcontract PO covering `item_code`,
    with its own resolved service item — shared shape between the single-item
    and bulk creation paths."""
    service_item, supplier = _resolve_subcontract_service_and_supplier(item_code)
    svc = frappe.db.get_value("Item", service_item, ["stock_uom", "purchase_uom"], as_dict=True) or {}
    uom = svc.get("purchase_uom") or svc.get("stock_uom") or "Nos"
    return supplier, {
        "item_code": service_item,
        "fg_item": item_code,
        "fg_item_qty": fg_qty,
        "qty": fg_qty,
        "uom": uom,
        "stock_uom": svc.get("stock_uom") or uom,
        "conversion_factor": 1,
        "schedule_date": schedule_date,
        "sales_order": sales_order,
        "sales_order_item": so_item,
        "warehouse": warehouse,
    }


@frappe.whitelist()
def make_subcontract_purchase_order(sales_order, item_code, qty=None):
    """
    (Called from the Sales Order stock widget → Next Action → "Subcontract PO")

    Builds — but does NOT save — a subcontracting Purchase Order in the shape this
    company already uses: is_subcontracted = 1, a service item on the row, the
    finished good in fg_item, and the Sales Order carried through so the widget can
    track it as incoming stock. See make_subcontract_purchase_orders_bulk for the
    Sales Tracker's multi-item variant of this same action.
    """
    so = frappe.get_doc("Sales Order", sales_order)
    so.check_permission("read")

    so_row = next((i for i in so.items if (i.item_code or "").strip() == (item_code or "").strip()), None)
    if not so_row:
        frappe.throw(_("{0} is not on Sales Order {1}.").format(item_code, sales_order))

    qty = flt(qty) or max(0, flt(so_row.qty) - flt(so_row.delivered_qty)) or flt(so_row.qty)

    # Hard block, no override: raw materials must be physically in stock
    # before a Subcontract PO can be raised for this item — a pending MR/PO
    # for the shortfall is not enough (see check_bom_raw_materials_in_stock).
    is_fulfilled, shortages = check_bom_raw_materials_in_stock(so_row.bom_no, qty, sales_order=sales_order)
    if not is_fulfilled:
        shortage_lines = "<br>".join(
            _("{0} — needs {1:.2f} {2}, only {3:.2f} in stock").format(
                s["item_code"], s["required_qty"], s["uom"], s["available_qty"])
            for s in shortages
        )
        frappe.throw(_(
            "Cannot create a Subcontract PO for {0}: raw materials are not physically in stock yet.<br>{1}"
        ).format(item_code, shortage_lines))

    po = frappe.new_doc("Purchase Order")
    po.company = so.company
    po.is_subcontracted = 1
    po.transaction_date = frappe.utils.nowdate()
    po.schedule_date = so.delivery_date or frappe.utils.add_days(frappe.utils.nowdate(), 7)
    if getattr(so, "currency", None):
        po.currency = so.currency

    supplier, line = _build_subcontract_po_line(
        item_code, qty, po.schedule_date, sales_order, so_row.name, so_row.warehouse or so.set_warehouse)
    if supplier:
        po.supplier = supplier
    po.append("items", line)

    po.run_method("set_missing_values")
    return po.as_dict()


@frappe.whitelist()
def make_subcontract_purchase_orders_bulk(sales_order, items):
    """
    (Called from the Sales Tracker → Action Required → "Create Subcontract PO",
    when more than one of this Sales Order's own BOM items has its raw
    material ready — see get_rm_ready_bom_items in order_flow_api.py.)

    Builds — but does NOT save — ONE subcontracting Purchase Order carrying
    a line per selected finished good, in the same document shape
    make_subcontract_purchase_order builds for a single item.

    The supplier is deliberately left BLANK for the user to choose on the
    draft. The single-item path guesses one from the most recent
    subcontracted PO for that finished good, which is a reasonable guess for
    one item but a misleading one here: several items can each have a
    different "last supplier", and silently picking one of them (or splitting
    the selection across several POs to honour all of them) decides for the
    user something they are about to set anyway. Only the service item is
    resolved per line, since a subcontract PO row is not valid without one.

    `items` is [{"item_code": str, "qty": float}, ...]. A qty BELOW the
    ready cap is fine and expected — raising a Subcontract PO for part of
    what is currently possible is a normal thing to want, and the remainder
    stays claimable later because _rm_ready_for_sco nets off whatever an
    earlier partial PO already committed (`already`). A qty ABOVE the cap is
    refused: less raw material than that is on the shelf, and the cap is
    already net of what other lines and other orders have claimed.

    Every entry is re-checked here against a FRESH call to
    get_rm_ready_bom_items, never trusted as still valid from whenever the
    prompt was opened — stock (or another user's PO) can move in between,
    and this is the same allocation-aware check the prompt's own item list
    came from, not a second independent one that could disagree with it.
    """
    import json
    from erp_dacsinc_custom.order_flow_api import get_rm_ready_bom_items

    if isinstance(items, str):
        items = json.loads(items)
    if not items:
        frappe.throw(_("Select at least one item."))

    so = frappe.get_doc("Sales Order", sales_order)
    so.check_permission("read")

    ready_by_code = {i["item_code"]: i for i in get_rm_ready_bom_items(sales_order)}

    chosen = []
    for row in items:
        item_code = row.get("item_code")
        info = ready_by_code.get(item_code)
        if not info:
            frappe.throw(_(
                "No raw material is available for {0} right now — refresh and try again."
            ).format(item_code))

        # `ready_qty` is the cap, NOT `qty`: `qty` is everything still
        # outstanding on the line, which the material on hand may only
        # partly cover (see _rm_ready_for_sco). Raising a PO for the
        # coverable part is expected and fine — the remainder stays
        # claimable later, because that function nets off whatever an
        # earlier partial PO already committed (`already`).
        # Only this order's OWN raw material counts. Stock reserved for
        # another order is never usable here, confirmed or not — the same
        # rule the SO RM table, the PO dialogs and the transfer all apply.
        cap = flt(info.get("ready_qty"))
        # An omitted qty means "all that's possible"; an explicitly-sent 0 is
        # an error. `flt(x) or cap` would silently turn that 0 into a full PO.
        raw_qty = row.get("qty")
        qty = cap if raw_qty in (None, "") else flt(raw_qty)
        if qty <= 0:
            frappe.throw(_("Row for {0}: qty must be greater than zero.").format(item_code))
        # Compared at 3dp, the same precision get_rm_ready_bom_items rounds
        # its cap to — otherwise re-sending the exact cap the prompt just
        # displayed could fail on a float remainder.
        if flt(qty, 3) > flt(cap, 3):
            frappe.throw(_(
                "{0}: this order's own raw material covers only {1}, not {2}. "
                "Request RM (Material Request) for the rest first."
            ).format(item_code, flt(cap, 3), flt(qty, 3)))

        chosen.append((info, qty))

    schedule_date = so.delivery_date or frappe.utils.add_days(frappe.utils.nowdate(), 7)

    po = frappe.new_doc("Purchase Order")
    po.company = so.company
    po.is_subcontracted = 1
    po.transaction_date = frappe.utils.nowdate()
    po.schedule_date = schedule_date
    if getattr(so, "currency", None):
        po.currency = so.currency

    for info, qty in chosen:
        _supplier, line = _build_subcontract_po_line(
            info["item_code"], qty, schedule_date, sales_order,
            info["so_item"], info.get("warehouse"))
        po.append("items", line)

    # Still required even with no supplier set — it does not throw, and
    # without it each row's `rate` stays None rather than 0.0, which makes
    # the draft unsaveable ("Rate cannot be zero") even after the user picks
    # a supplier. With it, ERPNext's own pricing resolves the rate on save.
    po.run_method("set_missing_values")
    return po.as_dict()


def _log_pick_list_qty_reduction(pick_list_name, reductions):
    """
    Leaves a visible, timestamped record whenever a Pick List line was
    allocated for more than what actually got picked (e.g. created for 5,
    only 2 picked and submitted) — on the Pick List's own timeline, and on
    every Sales Order it touched so it also surfaces in the Order Flow
    dashboard's activity stream, which only reads comments on Sales Order.
    Never allowed to block the actual save/submit if logging itself fails.
    """
    if not reductions:
        return
    try:
        pl_lines = "<br>".join(
            _("{0}: reduced from {1} to {2} — {3} left unpicked on this line.").format(
                r["item_code"], r["original_qty"], r["new_qty"],
                flt(r["original_qty"]) - flt(r["new_qty"])
            ) for r in reductions
        )
        frappe.get_doc("Pick List", pick_list_name).add_comment("Info", pl_lines)

        by_so = {}
        for r in reductions:
            if r.get("sales_order"):
                by_so.setdefault(r["sales_order"], []).append(r)

        for so_name, so_reductions in by_so.items():
            so_lines = "<br>".join(
                _("Pick List {0} — {1}: reduced from {2} to {3} ({4} left unpicked, still needs picking).").format(
                    pick_list_name, r["item_code"], r["original_qty"], r["new_qty"],
                    flt(r["original_qty"]) - flt(r["new_qty"])
                ) for r in so_reductions
            )
            frappe.get_doc("Sales Order", so_name).add_comment("Info", so_lines)
    except Exception:
        frappe.log_error(title=f"Could not log Pick List qty reduction for {pick_list_name}",
                          message=frappe.get_traceback())


@frappe.whitelist()
def update_and_submit_pick_list(pick_list, rows=None, submit=1, qty_means="picked"):
    """
    Record what was actually picked on a DRAFT Pick List and submit it in one
    step, instead of opening the Pick List form.

    rows: [{"pick_list_item": "<Pick List Item row name>", "qty": <qty>}, ...]
    Only the rows passed in are touched; everything else is left alone.

    `qty_means` decides WHICH field that qty lands on, because these are two
    genuinely different actions:

    * "picked" (default) — the qty is what was physically picked. The line's
      own `qty`/`stock_qty` (what was allocated) is left ALONE and `picked_qty`
      is set. Picking 80 of an 88 line therefore records "88 allocated, 80
      picked" — the shortfall stays visible on the Pick List itself.
      Overwriting `qty` down to 80 instead (which this used to do) destroyed
      the fact that 88 was ever asked for, and made the app auto-raise a
      second Pick List for the 8 "missing" from the allocation.
    * "allocated" — the qty replaces the allocation itself (`qty`/`stock_qty`),
      leaving picked_qty for ERPNext to fill. For correcting a draft that was
      built for the wrong quantity in the first place.

    Either way the qty can only be REDUCED, never raised: the qty a line was
    created with is the most that was actually available/allocated for it, so
    asking for more is rejected up front with a clear error naming the item
    and the ceiling — not left for ERPNext's own stock check to reject later
    with a more generic message.

    ERPNext fills picked_qty from stock_qty at submit ONLY when it is still 0
    (Pick List.validate_picked_items), so an explicitly-set short pick is
    preserved without touching `scan_mode` — and `scan_mode` must NOT be set
    here, since it makes ERPNext THROW on a pick that is short of stock_qty.
    """
    if isinstance(rows, str):
        rows = json.loads(rows or "[]")
    rows = rows or []
    submit = int(submit or 0)

    doc = frappe.get_doc("Pick List", pick_list)

    if doc.docstatus != 0:
        frappe.throw(_("Pick List {0} is no longer a draft.").format(pick_list))

    doc.check_permission("write")

    requested = {}
    for r in rows:
        row_name = r.get("pick_list_item")
        if row_name:
            requested[row_name] = flt(r.get("qty"))

    changed = 0
    reductions = []  # audit trail: every line whose qty was actually reduced
    for loc in doc.locations:
        if loc.name not in requested:
            continue

        new_qty = requested[loc.name]
        if new_qty <= 0:
            frappe.throw(_("Quantity for {0} must be greater than zero.").format(loc.item_code))

        original_qty = flt(loc.qty)
        if new_qty > original_qty:
            frappe.throw(_(
                "Quantity for {0} cannot be increased to {1} — {2} was already picked/"
                "allocated for this line. You can only reduce it, down to {2} or less."
            ).format(loc.item_code, new_qty, original_qty))

        conversion = flt(loc.conversion_factor or 1)

        if qty_means == "allocated":
            if original_qty == new_qty:
                continue
            reductions.append({
                "item_code": loc.item_code,
                "sales_order": loc.sales_order,
                "original_qty": original_qty,
                "new_qty": new_qty,
            })
            loc.qty = new_qty
            loc.stock_qty = new_qty * conversion
            # Leave picked_qty at 0 — validate_picked_items fills it from stock_qty.
            loc.picked_qty = 0
            changed += 1
            continue

        # qty_means == "picked": keep the allocation, record the pick.
        # picked_qty is held in STOCK uom (the field is labelled "Picked Qty
        # (in Stock UOM)"), so a line bought in one uom and stocked in another
        # must be converted or the pick would be recorded at the wrong scale.
        new_picked = new_qty * conversion
        if flt(loc.picked_qty) == new_picked:
            continue
        if new_picked < flt(loc.stock_qty):
            reductions.append({
                "item_code": loc.item_code,
                "sales_order": loc.sales_order,
                "original_qty": original_qty,
                "new_qty": new_qty,
            })
        loc.picked_qty = new_picked
        changed += 1

    if changed:
        doc.save()
        _log_pick_list_qty_reduction(doc.name, reductions)

    if submit:
        doc.reload()
        doc.submit()

    return {
        "name": doc.name,
        "docstatus": doc.docstatus,
        "changed": changed,
        "message": _("Pick List {0} updated.").format(doc.name)
    }


@frappe.whitelist()
def release_stock_from_picklist(picklist_name):
    try:
        picklist = frappe.get_doc("Pick List", picklist_name)
        if picklist.docstatus == 1:
            picklist.cancel()
            frappe.db.commit()
            return {"status": "success", "message": _("Pick List {0} cancelled.").format(picklist_name)}
        else:
            return {"status": "fail", "message": _("Pick List {0} is not submitted.").format(picklist_name)}
    except Exception as e:
        frappe.log_error(frappe.get_traceback(), "Release Stock Error")
        return {"status": "fail", "message": str(e)}
def _resync_pick_list_row_delivered(pl_doc):
    """
    Set each Pick List row's delivered_qty to what SUBMITTED Delivery Notes
    actually took from it (Delivery Note Item.pick_list_item). Recomputed from
    scratch every time so submit and cancel share one code path.

    Rows fulfilled through a stock-updating Sales Invoice are left untouched:
    Sales Invoice Item has no pick-list link, so there is nothing to attribute
    and zeroing them would be inventing a fact. See
    _calculate_pick_list_delivery_status for how that route is accounted for.
    """
    rows = [i for i in pl_doc.get("locations") if i.name]
    if not rows:
        return

    delivered_by_row = {}
    for r in frappe.db.sql("""
        SELECT dni.pick_list_item AS row_name, SUM(dni.qty) AS qty
        FROM `tabDelivery Note Item` dni
        JOIN `tabDelivery Note` dn ON dn.name = dni.parent
        WHERE dn.docstatus = 1 AND dni.pick_list_item IN %(rows)s
        GROUP BY dni.pick_list_item
    """, {"rows": tuple(i.name for i in rows)}, as_dict=True):
        delivered_by_row[r.row_name] = flt(r.qty)

    for row in rows:
        # Never touch a row no Delivery Note has ever referenced — that is the
        # Sales Invoice route, where 0 here is expected and correct.
        ever_linked = frappe.db.exists("Delivery Note Item", {"pick_list_item": row.name})
        if not ever_linked:
            continue
        new_val = flt(delivered_by_row.get(row.name, 0))
        if flt(row.delivered_qty) != new_val:
            frappe.db.set_value("Pick List Item", row.name, "delivered_qty", new_val,
                                update_modified=False)


def _calculate_pick_list_delivery_status(pl_doc, allow_downgrade_from_completed=False):
    # ... (code to calculate total_qty and total_delivered_qty as before) ...
    total_qty = 0
    total_delivered_qty_raw = 0

    # 1. Loop through each item in the Pick List to calculate totals
    #
    # Sales Order Item.delivered_qty is the SALES ORDER LINE's cumulative
    # total across every Pick List, so crediting it to THIS Pick List (then
    # capping at this Pick List's own qty) marked every Pick List on the order
    # fully delivered the moment the line's total reached their size —
    # confirmed live: shipping ONE 10-unit Pick List took the order to 100 of
    # 110 delivered, and a sibling 10-unit Pick List that had shipped nothing
    # (its own rows still at delivered_qty 0) was flipped to Completed / 100%
    # alongside it, taking its 10 out of the "still to ship" figures entirely.
    #
    # Delivery Note Item carries pick_list_item, so the DN route CAN be
    # attributed to the exact Pick List that fed it. A Sales Invoice with
    # Update Stock carries no such link (there is no pick-list field on Sales
    # Invoice Item at all) — that route is why the Sales Order total is still
    # consulted, but only for delivery no Delivery Note accounts for.
    row_names = [i.name for i in pl_doc.get("locations") if i.name]
    so_item_names = list({i.sales_order_item for i in pl_doc.get("locations") if i.sales_order_item})

    # Exactly what THIS Pick List's rows fed into submitted Delivery Notes.
    dn_for_this_pl = 0.0
    if row_names:
        dn_for_this_pl = flt(frappe.db.sql("""
            SELECT SUM(dni.qty) FROM `tabDelivery Note Item` dni
            JOIN `tabDelivery Note` dn ON dn.name = dni.parent
            WHERE dn.docstatus = 1 AND dni.pick_list_item IN %(rows)s
        """, {"rows": tuple(row_names)})[0][0] or 0)

    # Delivery on these Sales Order lines that NO Delivery Note attributes to
    # a Pick List — i.e. shipped through a stock-updating Sales Invoice (or a
    # Delivery Note raised straight off the order). That much is genuinely
    # unattributable, so this Pick List may absorb as much of it as its own
    # remaining size allows.
    so_total_delivered = 0.0
    dn_attributed_total = 0.0
    if so_item_names:
        so_total_delivered = flt(frappe.db.sql("""
            SELECT SUM(delivered_qty) FROM `tabSales Order Item` WHERE name IN %(names)s
        """, {"names": tuple(so_item_names)})[0][0] or 0)
        dn_attributed_total = flt(frappe.db.sql("""
            SELECT SUM(dni.qty) FROM `tabDelivery Note Item` dni
            JOIN `tabDelivery Note` dn ON dn.name = dni.parent
            WHERE dn.docstatus = 1 AND dni.so_detail IN %(names)s
              AND IFNULL(dni.pick_list_item, '') != ''
        """, {"names": tuple(so_item_names)})[0][0] or 0)

    unattributed = max(0.0, so_total_delivered - dn_attributed_total)

    for item in pl_doc.get("locations"):
        # What this Pick List actually COMMITTED, which is what delivery is
        # measured against — not what was originally allocated to it. A short
        # pick (88 allocated, 80 picked) can only ever deliver 80, so keeping
        # 88 as the denominator would cap it at 90.9% and leave the Pick List
        # permanently "Partly Delivered" with 8 forever "awaiting DN/SI".
        # A draft has picked nothing yet, so its allocation is the best
        # available measure there — same rule as get_pick_list_flow's
        # effective_qty.
        picked = flt(item.picked_qty)
        total_qty += picked if (cint(pl_doc.docstatus) == 1 and picked > 0) else flt(item.qty)

    # This Pick List's own share: what it demonstrably shipped, plus as much
    # of the unattributable remainder as it can still hold.
    total_delivered_qty_raw = dn_for_this_pl + min(
        unattributed, max(0.0, flt(total_qty) - dn_for_this_pl))


    # 2. CAP the effective delivered quantity at the Pick List's total requested quantity
    # This prevents the percentage from ever exceeding 100%.
    total_delivered_qty = min(total_delivered_qty_raw, total_qty)

    # Calculate the percentage
    per_delivered = (total_delivered_qty * 100) / total_qty if total_qty else 0
    # Set it as a maximum of 100 for display safety, although 'min' handles this already
    per_delivered = min(100, per_delivered)

    # 3. Determine the custom delivery_status and the primary 'status'
    # Both fields are plain Select fields with a fixed options list — Pick
    # List.status is core ERPNext's own (Draft / Open / Partly Delivered /
    # Completed / Cancelled) and delivery_status is this app's own (Not
    # Delivered / Partly Delivered / Fully Delivered). Neither has a
    # "Submitted" or "Partially Delivered" option; writing those strings
    # here silently "succeeds" only because _reconcile_pick_lists_for_
    # sales_orders applies this via frappe.db.set_value (a raw DB write
    # that skips Select-option validation), leaving every reader of these
    # fields checking for values that were never actually valid.
    delivery_status = "Not Delivered"
    new_doc_status = "Open" # Nothing delivered yet is ERPNext's own post-submit default for this doctype

    # Only change the status if the percentage has progressed.
    if per_delivered > 0 and per_delivered < 100:
        delivery_status = "Partly Delivered"
        new_doc_status = "Partly Delivered"

    elif per_delivered >= 100:
        delivery_status = "Fully Delivered"
        new_doc_status = "Completed"

    # If status is currently Completed, do not revert to Open/Partly Delivered (Status Lock)
    # — UNLESS the caller explicitly allows it. This lock exists for the
    # SUBMIT path (DN/stock-SI submit only ever adds delivered_qty, so a
    # lower recompute there would mean something is "slightly off" and
    # Completed should win) — but a DN or stock-updating Sales Invoice that
    # had pushed this Pick List to Completed can later be CANCELLED, which
    # is exactly the case where delivered_qty legitimately goes back down
    # and Completed must be allowed to un-stick. See
    # update_pick_lists_on_dn_cancel / update_pick_lists_on_stock_si_cancel,
    # the only callers that pass allow_downgrade_from_completed=True.
    if pl_doc.status == "Completed" and new_doc_status != "Completed" and not allow_downgrade_from_completed:
        # Keep it completed, something might be slightly off with delivery quantity tracking
        new_doc_status = "Completed"
        
    # 4. Return the results
    return {
        "per_delivered": per_delivered,
        "delivery_status": delivery_status,
        "status": new_doc_status # THIS IS THE PRIMARY STATUS UPDATE
    }

def _reconcile_pick_lists_for_sales_orders(related_sales_orders, source_doc_name, allow_downgrade_from_completed=False):
    """
    Shared body behind update_pick_lists_on_dn_submit/_cancel and
    update_pick_lists_on_stock_si_submit/_cancel: recompute status/
    per_delivered on every submitted Pick List tied to any of
    `related_sales_orders`. `allow_downgrade_from_completed` must only be
    True from a *_cancel caller — see _calculate_pick_list_delivery_status.
    """
    try:
        if not related_sales_orders:
            return

        # Find *submitted* Pick Lists related to these SOs
        related_pick_lists = frappe.db.get_all("Pick List Item",
            filters={"sales_order": ["in", related_sales_orders], "docstatus": 1},
            pluck="parent",
            distinct=True
        )
        if not related_pick_lists:
            return

        for pl_name in related_pick_lists:
            try:
                # We need a copy of the original doc (especially its initial status)
                pl_doc = frappe.get_doc("Pick List", pl_name)

                # Step 1: Call the new helper function to get all calculated status data
                new_status_data = _calculate_pick_list_delivery_status(pl_doc, allow_downgrade_from_completed)

                # Step 2: Save the new data to the database (including 'status')
                frappe.db.set_value("Pick List", pl_name, new_status_data)

                # Step 3: Re-derive each ROW's delivered_qty from the Delivery
                # Notes that are still submitted. Cancelling a Delivery Note
                # leaves the row's own delivered_qty behind at its old value —
                # confirmed live: a cancelled DN left its Pick List row reading
                # delivered 10 of 10, so the widget saw nothing left to ship
                # and offered no way to re-deliver it. Recomputing (rather than
                # decrementing) means submit and cancel need no separate
                # arithmetic and repeated runs cannot drift.
                #
                # Only the Delivery Note route is attributable per row — a
                # stock-updating Sales Invoice carries no pick-list link, and
                # for that route these rows legitimately stay 0 while the
                # parent's per_delivered carries the truth.
                _resync_pick_list_row_delivered(pl_doc)

            except Exception as e:
                frappe.log_error(title=f"Hook failed for PL {pl_name}", message=f"Source: {source_doc_name}, Error: {e}")

    except Exception as e:
        frappe.log_error(title="General Pick List Hook Failed", message=frappe.get_traceback())


def update_pick_lists_on_dn_submit(doc, method):
    """
    Finds related Pick Lists and uses the helper function to update their status and delivery status fields.
    """
    related_sales_orders = list({
        item.against_sales_order for item in doc.items if item.against_sales_order
    })
    # A Sales Return brings goods back — like a cancel, it may take a "Completed" Pick List's
    # delivered qty back below 100%.
    _reconcile_pick_lists_for_sales_orders(related_sales_orders, doc.name,
                                           allow_downgrade_from_completed=bool(frappe.utils.cint(doc.get("is_return"))))


def update_pick_lists_on_dn_cancel(doc, method):
    """
    Mirror of update_pick_lists_on_dn_submit for the cancel side — a
    Delivery Note being cancelled can take a Pick List's delivered_qty back
    down below 100%, and without this the Pick List stayed permanently
    "Completed" (see the downgrade lock in _calculate_pick_list_delivery_status)
    even though nothing has actually been delivered against it any more,
    silently blocking every future pick of that item.
    """
    related_sales_orders = list({
        item.against_sales_order for item in doc.items if item.against_sales_order
    })
    _reconcile_pick_lists_for_sales_orders(related_sales_orders, doc.name, allow_downgrade_from_completed=True)


def update_pick_lists_on_stock_si_submit(doc, method):
    """
    Same reconciliation as update_pick_lists_on_dn_submit, but for a Sales
    Invoice submitted with Update Stock — the other route that can deliver a
    Sales Order line without ever raising a Delivery Note.
    """
    if not doc.update_stock:
        return
    related_sales_orders = list({
        item.sales_order for item in doc.items if item.sales_order
    })
    _reconcile_pick_lists_for_sales_orders(related_sales_orders, doc.name)


def update_pick_lists_on_stock_si_cancel(doc, method):
    """
    Mirror of update_pick_lists_on_stock_si_submit for the cancel side — see
    update_pick_lists_on_dn_cancel's docstring for why this is needed.
    """
    if not doc.update_stock:
        return
    related_sales_orders = list({
        item.sales_order for item in doc.items if item.sales_order
    })
    _reconcile_pick_lists_for_sales_orders(related_sales_orders, doc.name, allow_downgrade_from_completed=True)


def _so_has_submitted_dn(sales_order):
    # a Sales Return (is_return DN) is not a delivery
    return bool(frappe.db.sql("""
        SELECT 1 FROM `tabDelivery Note Item` dni JOIN `tabDelivery Note` dn ON dn.name = dni.parent
        WHERE dni.against_sales_order = %s AND dni.docstatus = 1 AND IFNULL(dn.is_return, 0) = 0 LIMIT 1""", sales_order))


def _so_draft_delivery_notes(sales_order):
    """Saved-but-unsubmitted Delivery Challans for this order, newest first.

    A draft DC means the goods are already mapped and packed for this order;
    the only thing left is to submit it and dispatch. Offering "Create
    Delivery Note" in that state sends the user into a dialog whose whole
    content is "you already have one of these" — so the caller uses this to
    offer the existing document instead.
    """
    rows = frappe.db.sql("""
        SELECT DISTINCT dni.parent, dn.modified
        FROM `tabDelivery Note Item` dni
        JOIN `tabDelivery Note` dn ON dn.name = dni.parent
        WHERE dni.against_sales_order = %s AND dn.docstatus = 0 AND IFNULL(dn.is_return, 0) = 0
        ORDER BY dn.modified DESC
    """, sales_order, as_dict=True)
    return [r.parent for r in rows]


def _so_has_submitted_stock_si(sales_order):
    return bool(frappe.db.sql("""
        SELECT 1 FROM `tabSales Invoice Item` sii
        JOIN `tabSales Invoice` si ON si.name = sii.parent
        WHERE sii.sales_order=%s AND si.docstatus=1 AND si.update_stock=1 LIMIT 1
    """, sales_order))


def lock_item_rate_to_sales_order_early(doc, method):
    """
    Cheap, early half of the rate lock — see lock_item_rate_to_sales_order
    (registered on "validate") for why a second pass after that is also
    required. Fixing it here first means AccountsController.validate()'s own
    calculate_taxes_and_totals() (which runs as part of the native validate()
    call, before any of this app's own doc_events fire) computes totals from
    the correct rate on the common path where nothing later disturbs it.
    """
    _reset_item_rates_to_sales_order(doc)


def lock_item_rate_to_sales_order(doc, method):
    """
    An item row that traces back to a Sales Order Item (via so_detail — the
    same field name on both Delivery Note Item and Sales Invoice Item) must
    ship/bill at the rate that Sales Order actually negotiated, never a rate
    a Pricing Rule or Price List re-derives later. This app's own
    create_dn_or_si_from_pick_lists (dashboard "Create DN/SI" actions)
    reduces a mapped row's qty down to the picked quantity, which is exactly
    the kind of change that can retrigger a quantity-tiered Pricing Rule to
    a different rate than the Sales Order was actually sold at — and a
    manual edit in the desk UI must not be able to change it either.

    Registered on "validate" (in addition to the cheaper before_validate
    pass above) because the corruption this guards against — ERPNext's own
    AccountsController.validate() -> set_missing_item_details() ->
    apply_pricing_rule_on_items() — runs INSIDE the native validate() method
    itself, which always executes before any doc_events hooks for the same
    event name (Document.hook's compose() runs the class's own bound method
    first, then the hooks.py-registered list) — so a before_validate-only
    fix would already be overwritten by the time this runs. Recalculates
    totals afterward since a rate correction this late happens after
    calculate_taxes_and_totals() already ran once against the wrong rate.
    """
    if _reset_item_rates_to_sales_order(doc):
        doc.calculate_taxes_and_totals()


def _reset_item_rates_to_sales_order(doc):
    changed = False
    for item in doc.items:
        so_detail = item.get("so_detail")
        if not so_detail:
            continue
        so_rate = frappe.db.get_value("Sales Order Item", so_detail, "rate")
        if so_rate is not None and flt(item.rate) != flt(so_rate):
            item.rate = so_rate
            item.price_list_rate = so_rate
            item.discount_percentage = 0
            item.discount_amount = 0
            changed = True
    return changed


# Fields where a Pick List's own reservation is the one source of truth for
# a row built from it — a Delivery Note Item's own pick_list_item (set only
# by our create_dn_or_si_from_pick_lists / the standard Pick-List-to-DN
# mapper) means that exact qty/item/warehouse is what the Pick List already
# physically reserved. Sales Invoice Item has no such reference field, but
# in this company's flow the ONLY way to reach an Update Stock invoice
# against a Sales Order is the same create_dn_or_si_from_pick_lists action
# (guard_so_fulfillment_route_lock already establishes an order can't mix
# routes), so update_stock + so_detail is the equivalent signal there.
_PICK_LIST_LOCKED_FIELDS = ("qty", "item_code", "warehouse")


# Every link that makes a row DERIVED from another document rather than
# free-standing. Kept in step with DN_LINK_FIELDS / SI_LINK_FIELDS in
# public/js/delivery_note.js and sales_invoice.js — the client greys these rows
# out, this is what actually enforces it.
_DN_LINK_FIELDS = ("so_detail", "against_sales_order", "pick_list_item", "against_pick_list", "dn_detail")
_SI_LINK_FIELDS = ("so_detail", "sales_order", "dn_detail", "delivery_note")


def guard_dn_items_locked_to_pick_list(doc, method=None):
    """
    A Delivery Note row derived from a Sales Order, Pick List or another
    Delivery Note keeps the qty/item/warehouse it was created with.

    Widened from "pick_list_item only": a Delivery Note mapped straight off a
    Sales Order (no Pick List) was left fully editable, so the one route that
    bypasses the Pick List was also the one route with no protection.
    """
    _revert_pick_list_locked_fields(
        doc, lambda item: any(item.get(f) for f in _DN_LINK_FIELDS))


def guard_si_items_locked_to_pick_list(doc, method=None):
    """
    Same for a Sales Invoice row derived from a Sales Order or Delivery Note.

    No longer scoped to update_stock invoices: a plain invoice raised against a
    Delivery Note must not silently bill a different qty than was delivered,
    which is precisely the mismatch the dashboard's delivered-vs-billed figures
    are read from. (rate is protected separately and unconditionally by
    lock_item_rate_to_sales_order.)
    """
    _revert_pick_list_locked_fields(
        doc, lambda item: any(item.get(f) for f in _SI_LINK_FIELDS))


def _revert_pick_list_locked_fields(doc, is_locked_row):
    """
    Backs the client-side read_only_depends_on lock (public/js/delivery_note.js
    / sales_invoice.js) with a real guarantee — a client-side read-only can be
    bypassed via the API or a disabled script, and this is exactly the kind of
    mismatch (a DN/SI row silently ending up different from what its Pick List
    actually reserved) that quietly breaks picked_qty vs delivered_qty
    reconciliation everywhere the Order Flow dashboard depends on it. Only
    matters for a row that already existed on a PRIOR save — freshly mapped
    row being saved for the first time has no earlier value to protect, and
    IS the value the Pick List's reservation should take on.
    """
    if doc.is_new():
        return
    before = doc.get_doc_before_save()
    if not before:
        return
    before_by_name = {d.name: d for d in (before.items or [])}
    reverted_items = []
    for item in doc.items:
        if not is_locked_row(item):
            continue
        prior = before_by_name.get(item.name)
        if not prior:
            continue
        changed = False
        for fieldname in _PICK_LIST_LOCKED_FIELDS:
            # A return (Credit Note / Sales Return) keeps its lines linked to what it reverses,
            # but the quantity returned is the user's to set — only that stays editable.
            if fieldname == "qty" and frappe.utils.cint(doc.get("is_return")):
                continue
            if flt(item.get(fieldname)) != flt(prior.get(fieldname)) if fieldname == "qty" \
                    else item.get(fieldname) != prior.get(fieldname):
                item.set(fieldname, prior.get(fieldname))
                changed = True
        if changed:
            item.stock_qty = flt(item.qty) * flt(item.get("conversion_factor") or 1)
            reverted_items.append(item.item_code)

    if reverted_items:
        doc.calculate_taxes_and_totals()
        frappe.msgprint(
            _(
                "Qty/Item/Warehouse reverted for: {0}. These rows came from a "
                "submitted Pick List, which already reserved this exact "
                "amount — edit the Pick List instead if it needs to change."
            ).format(", ".join(reverted_items)),
            title=_("Locked to Pick List"),
            indicator="orange",
        )


def guard_so_fulfillment_route_lock(doc, method):
    """
    A Sales Order must ship consistently: once any line has gone out on a
    Delivery Note, every other line must also go through a Delivery Note —
    and once any line has gone out on a Sales Invoice with Update Stock, the
    rest must follow that route too. Mixing the two on one order leaves its
    delivery/billing reporting inconsistent. Enforced at before_submit (not
    validate) so this only blocks the actual submit action, never an
    ordinary draft save.
    """
    if doc.doctype == "Sales Invoice" and not doc.update_stock:
        return
    # A return brings goods / money back — the one-route rule is about shipping, not returns
    # (a Credit Note against a Direct Bill order's invoice carries Update Stock).
    if frappe.utils.cint(doc.get("is_return")):
        return

    # One route only: Sales Order → Pick List → Delivery Note → Sales Invoice
    # (made from the DN). A Sales Invoice with Update Stock for a Sales Order
    # is refused outright; the two-route lock below is kept for reference.
    if doc.doctype == "Sales Invoice" and any((getattr(i, "sales_order", None) or "") for i in doc.items):
        frappe.throw(_(
            "Sales Invoices with Update Stock are not used for Sales Orders. Submit the Pick List, "
            "create and submit the Delivery Note, then make the Sales Invoice from that Delivery Note "
            "(untick Update Stock)."
        ), title=_("Use a Delivery Note"))
    if doc.doctype == "Delivery Note":
        return

    field = "against_sales_order" if doc.doctype == "Delivery Note" else "sales_order"
    so_names = {getattr(item, field, None) for item in doc.items} - {None, ""}

    for so in so_names:
        if doc.doctype == "Delivery Note" and _so_has_submitted_stock_si(so):
            frappe.throw(_(
                "Sales Order {0} already has a Sales Invoice with Update Stock. "
                "This order is locked to the direct-billing route — a Delivery Note "
                "cannot be submitted for it."
            ).format(so))
        if doc.doctype == "Sales Invoice" and _so_has_submitted_dn(so):
            frappe.throw(_(
                "Sales Order {0} already has a submitted Delivery Note. "
                "This order is locked to the Delivery Note route — a Sales Invoice "
                "with Update Stock cannot be submitted for it."
            ).format(so))


@frappe.whitelist()
def create_sales_invoice_for_item_with_stock(sales_order, sales_order_item, item_code, qty):
    """
    (Called from the Sales Order stock widget's "Waiting for DN / SI" prompt)

    Mirrors create_pick_list_for_items' "map the whole order, then trim to
    the requested line" pattern: maps the standard Sales Order -> Sales
    Invoice mapper, keeps only the requested line, caps its qty at whatever
    was actually picked (never raises it), and forces Update Stock — the
    direct-billing alternative to Delivery Note for this one line.

    Returns an UNSAVED Sales Invoice for the user to review — nothing is
    written here.
    """
    from erpnext.selling.doctype.sales_order.sales_order import make_sales_invoice

    doc = make_sales_invoice(sales_order)
    qty = flt(qty)

    keep = []
    for row in doc.items:
        if row.so_detail == sales_order_item:
            if qty and qty < flt(row.qty):
                row.qty = qty
            keep.append(row)

    if not keep:
        frappe.throw(_(
            "Nothing pending to invoice for this item on {0}. It may already be "
            "delivered, invoiced, or not yet picked."
        ).format(sales_order))

    doc.items = keep
    for idx, row in enumerate(doc.items, start=1):
        row.idx = idx
    doc.update_stock = 1

    return doc.as_dict()


@frappe.whitelist()
def make_sales_invoice_from_multiple_delivery_notes(source_name, target_doc=None):
    """
    Creates a single Sales Invoice from a list of Delivery Notes.
    source_name can be a JSON array, a comma-separated string, or a single DN name.
    """
    import json
    if not source_name:
        frappe.throw(_("No Delivery Notes specified."))

    if isinstance(source_name, (list, tuple)):
        dn_names = source_name
    elif isinstance(source_name, str):
        trimmed = source_name.strip()
        if trimmed.startswith("[") and trimmed.endswith("]"):
            try:
                dn_names = json.loads(trimmed)
            except Exception:
                dn_names = [x.strip() for x in trimmed[1:-1].split(",") if x.strip()]
        else:
            dn_names = [x.strip() for x in trimmed.split(",") if x.strip()]
    else:
        dn_names = [source_name]

    # Strip quotes
    dn_names = [x.replace('"', '').replace("'", "").strip() for x in dn_names]

    if not dn_names:
        frappe.throw(_("No Delivery Notes specified."))

    from erpnext.stock.doctype.delivery_note.delivery_note import make_sales_invoice

    invoice = None
    for dn in dn_names:
        invoice = make_sales_invoice(dn, invoice)

    return invoice.as_dict()


@frappe.whitelist()
def make_sales_invoice_from_dn_items(dn_item_names):
    """
    (Called from the Sales Order stock widget's per-LINE "Create Sales
    Invoice" action — see so_make_sales_invoice_from_dn in sales_order.js)

    Creates a Sales Invoice covering ONLY the given Delivery Note Item
    row(s) — never every other item that happens to share the same
    Delivery Note. The per-line button knows which Sales Order Item it
    belongs to and looks up the matching Delivery Note Item row(s) for
    just that line (d.row_dns, already scoped server-side by so_detail),
    but erpnext.stock.doctype.delivery_note.delivery_note.make_sales_invoice
    maps a WHOLE Delivery Note when called through the generic
    frappe.model.mapper.make_mapped_doc wrapper (it never forwards the
    `args` kwarg its own `filtered_children` filter depends on) — so a
    click on one line's button silently invoiced every other item the
    Delivery Note happened to also carry. Calling the mapper directly with
    `args={"filtered_children": [...]}` per source Delivery Note is what
    actually restricts it; looping (and accumulating into one invoice, same
    as make_sales_invoice_from_multiple_delivery_notes above) covers the
    case where one line was delivered across more than one Delivery Note.
    """
    if isinstance(dn_item_names, str):
        dn_item_names = json.loads(dn_item_names)
    if not dn_item_names:
        frappe.throw(_("No Delivery Note line specified."))

    rows = frappe.db.sql("""
        SELECT name, parent FROM `tabDelivery Note Item` WHERE name IN %(names)s
    """, {"names": tuple(dn_item_names)}, as_dict=True)
    if not rows:
        frappe.throw(_("Delivery Note line(s) not found."))

    item_names_by_dn = defaultdict(list)
    for r in rows:
        item_names_by_dn[r.parent].append(r.name)

    from erpnext.stock.doctype.delivery_note.delivery_note import make_sales_invoice

    invoice = None
    for dn_name, item_names in item_names_by_dn.items():
        invoice = make_sales_invoice(dn_name, invoice, args={"filtered_children": item_names})

    return invoice.as_dict()


@frappe.whitelist()
def get_linked_sales_invoices(sales_order_name):
    """
    (Called from Sales Order JavaScript)
    Fetches Sales Invoices that are linked to the given Sales Order for the
    'Related Sales Invoices' custom table.
    """
    if not sales_order_name:
        return []

    # Find all unique Sales Invoice names that reference this Sales Order
    si_names = frappe.db.get_all(
        "Sales Invoice Item",
        filters={
            "sales_order": sales_order_name,
            "docstatus": ["!=", 2]
        },
        pluck="parent",
        distinct=True
    )

    if not si_names:
        return []

    # Get the details for those Sales Invoices
    if not frappe.has_permission("Sales Invoice", "read"):
        # No Sales Invoice access (e.g. Merchandiser User): that an invoice exists is shown,
        # never its amount, due date, outstanding or paid / unpaid / overdue (invoice_money.py).
        from erp_dacsinc_custom.invoice_money import neutral_invoice_status
        rows = frappe.db.get_all(
            "Sales Invoice",
            filters={"name": ["in", si_names]},
            fields=["name", "customer", "customer_name", "posting_date", "status"],
            order_by="posting_date desc"
        )
        for r in rows:
            r["status"] = neutral_invoice_status(r.status)
        return rows
    return frappe.db.get_all(
        "Sales Invoice",
        filters={"name": ["in", si_names]},
        fields=["name", "customer", "customer_name", "posting_date", "due_date",
                "status", "grand_total", "outstanding_amount", "currency"],
        order_by="posting_date desc"
    )



################### material request #####################
import frappe
from frappe.model.mapper import get_mapped_doc
import frappe
from frappe.model.mapper import get_mapped_doc

@frappe.whitelist()
def make_purchase_order(source_name, supplier=None):
    """
    Create a Subcontracted Purchase Order from Material Request (in memory only).
    - Sets is_subcontracted = 1
    - Copies sales_order from Material Request Item to Purchase Order Item
    - Clears item_code for display (cannot save without valid item)
    """

    mr = frappe.get_doc("Material Request", source_name)

    # Prevent duplicate PO creation for same MR
    existing_po = frappe.get_all(
        "Purchase Order",
        filters={"material_request": mr.name, "is_subcontracted": 1, "docstatus": ("<", 2)},
        limit=1
    )
    if existing_po:
        frappe.throw(f"A Subcontracted Purchase Order already exists for this Material Request: {existing_po[0].name}")

    def update_item(source, target, source_parent):
        # For display, clear item_code (cannot save)
        target.item_code = ""  

        target.qty = source.qty
        target.schedule_date = source.schedule_date or source.required_by

        if getattr(source, "sales_order", None):
            target.sales_order = source.sales_order

        if getattr(source, "bom_no", None):
            target.fg_item = source.item_code
            target.fg_item_qty = source.qty

    po = get_mapped_doc(
        "Material Request",
        source_name,
        {
            "Material Request": {
                "doctype": "Purchase Order",
                "field_map": {},
                "postprocess": lambda source, target, source_parent=None: target.update({
                    "is_subcontracted": 1,
                    "supplier": supplier or mr.supplier
                }),
            },
            "Material Request Item": {
                "doctype": "Purchase Order Item",
                "field_map": {
                    "name": "material_request_item",
                    "parent": "material_request",
                    "uom": "stock_uom",
                    "stock_uom": "stock_uom",
                },
                "postprocess": update_item,
                "condition": lambda doc: doc.qty > 0
            }
        },
        ignore_permissions=True
    )

    # Do NOT insert/save
    return po
import frappe, json
from frappe.utils import flt

@frappe.whitelist()
def get_material_request_stock_html(items):
    if isinstance(items, str):
        items = json.loads(items)

    html = """<style>
    table.custom-stock-table {
        width: 100%;
        border-collapse: collapse;
        margin-top: 10px;
        font-size: 13px;
    }
    .custom-stock-table th, .custom-stock-table td {
        border: 1px solid #ddd;
        padding: 6px;
        vertical-align: top;
    }
    .custom-stock-table th {
        background-color: #3498DB;
        color: white;
        font-weight: bold;
        text-align: left;
    }
    .inner-table {
        width: 95%;
        margin: 5px;
        border-collapse: collapse;
        font-size: 12px;
    }
    .inner-table th, .inner-table td {
        border: 1px solid #ccc;
        padding: 4px;
        text-align: left;
    }
    .inner-table th {
        font-weight: bold;
        text-align: center;
    }
    .no-bom {
        color: #888;
        font-style: italic;
    }
</style>
<table class="custom-stock-table">
    <thead>
        <tr>
            <th>Item</th>
            <th>BOM No</th>
            <th>Finished Good Stock</th>
            <th style="text-align:center;">Raw Materials</th>
        </tr>
    </thead>
    <tbody>"""


    for row in items:
        item_code = row.get("item_code")
        bom_no = row.get("bom_no")
        sales_order = row.get("sales_order")

        if not item_code:
            continue

        item_name = frappe.db.get_value("Item", item_code, "item_name") or ''
        item_link = f'<a href="/app/item/{item_code}" target="_blank">{item_code} - {item_name}</a>'

        # ---- Finished Good Stock ----
        fg_bins = frappe.get_all("Bin", filters={"item_code": item_code}, fields=["warehouse", "actual_qty"])
        fg_total = sum(b.actual_qty for b in fg_bins)

        reserved_qty = frappe.db.get_value(
            "Sales Order Item",
            {"parent": sales_order, "item_code": item_code},
            "stock_reserved_qty"
        ) or 0

        total_text = f"{flt(fg_total, 2)}"
        if reserved_qty:
            total_text += f" ({flt(reserved_qty, 2)} Reserved)"

        fg_stock_html = f"<b>Total:</b> {total_text}<br><table class='inner-table'><tr><th>Warehouse (Available Qty)</th></tr>"
        for b in fg_bins:
            fg_stock_html += f"<tr><td>{b.warehouse} ({flt(b.actual_qty, 2)})</td></tr>"
        fg_stock_html += "</table>" if fg_bins else "<i>No Stock Data</i>"

        # ---- Raw Materials ----
        rm_stock_html = "<i class='no-bom'>No BOM Linked</i>"
        if bom_no and sales_order:
            # Get sales order item quantity for this finished good
            so_item_qty = frappe.db.get_value(
                "Sales Order Item",
                {"parent": sales_order, "item_code": item_code},
                "qty"
            ) or 0

            bom_items = frappe.get_all("BOM Item", filters={"parent": bom_no}, fields=["item_code", "qty"])
            if bom_items:
                rm_stock_html = "<table class='inner-table'><tr><th>Item</th><th>Needed Qty</th><th>Total Qty</th><th>Balance Needed</th><th>Warehouse (Available Qty)</th></tr>"
                for bi in bom_items:
                    raw_name = frappe.db.get_value("Item", bi.item_code, "item_name") or ''
                    raw_link = f'<a href="/app/item/{bi.item_code}" target="_blank">{bi.item_code} - {raw_name}</a>'
                    raw_bins = frappe.get_all("Bin", filters={"item_code": bi.item_code}, fields=["warehouse", "actual_qty"])

                    # Total available stock for this raw material
                    total_rm_qty = sum(r.actual_qty for r in raw_bins)

                    # Needed qty = BOM qty * Sales Order Item qty
                    needed_qty = flt(bi.qty) * flt(so_item_qty)

                    # Balance needed
                    balance_needed = max(needed_qty - total_rm_qty, 0)

                    # Warehouse text with available qty
                    warehouse_text = ", ".join([f"{r.warehouse} ({flt(r.actual_qty, 2)})" for r in raw_bins]) or "-"

                    rm_stock_html += f"""
                        <tr>
                            <td>{raw_link}</td>
                            <td>{flt(needed_qty,2)}</td>
                            <td>{flt(total_rm_qty,2)}</td>
                            <td>{flt(balance_needed,2)}</td>
                            <td>{warehouse_text}</td>
                        </tr>
                    """
                rm_stock_html += "</table>"


        # ---- Row HTML ----
        html += f"""
        <tr>
            <td>{item_link}</td>
            <td>{bom_no or '-'}</td>
            <td>{fg_stock_html}</td>
            <td>{rm_stock_html}</td>
        </tr>
        """

    html += "</tbody></table>"
    return html


def before_insert(doc, method):
    # ✅ 1. Auto-fetch terms
    if doc.tc_name and not doc.terms:
        doc.terms = frappe.db.get_value("Terms and Conditions", doc.tc_name, "terms")

    # ✅ 2. Handle tax category for Lead-based quotations
    if doc.quotation_to == "Lead" and doc.party_name:
        lead_state = frappe.db.get_value("Lead", doc.party_name, "state")

        # If Lead state not found or empty, default to In-State
        if not lead_state:
            doc.tax_category = "In-State"
        else:
            # ✅ Get the primary company address
            company_address = frappe.db.get_value(
                "Dynamic Link",
                {
                    "link_doctype": "Company",
                    "link_name": doc.company,
                    "parenttype": "Address"
                },
                "parent"
            )

            company_state = frappe.db.get_value("Address", company_address, "state") if company_address else None

            # Compare Lead and Company states
            if company_state and lead_state.strip().lower() == company_state.strip().lower():
                doc.tax_category = "In-State"
            else:
                doc.tax_category = "Out-State"



# def quotation_on_cancel(doc, method):
#     """If the last quotation of a lead is cancelled, revert Lead.custom_lead_category"""
#     if doc.quotation_to == "Lead" and doc.party_name:
#         # ✅ Get last active (non-cancelled) quotation for this lead
#         latest_quotation = frappe.db.sql("""
#             SELECT name FROM `tabQuotation`
#             WHERE quotation_to='Lead' AND party_name=%s AND docstatus=1
#             ORDER BY creation DESC LIMIT 1
#         """, (doc.party_name,), as_dict=True)

#         # ✅ If the cancelled one is the latest, revert category
#         if not latest_quotation or latest_quotation[0].name == doc.name:
#             lead = frappe.get_doc("Lead", doc.party_name)
#             lead.custom_lead_category = "Enquiry"
#             lead.save(ignore_permissions=True)
import frappe

def quotation_on_submit(doc, method):
    """When Quotation submitted → if linked Lead is 'Enquiry', change to 'Pipeline', and update Expected Revenue."""
    if doc.custom_lead_id:
        lead = frappe.get_doc("Lead", doc.custom_lead_id)
        if lead.custom_lead_category == "Enquiry":
            lead.custom_lead_category = "Pipeline"
            # The submitter may not be able to read this Lead (a DAC CRM user submitting a
            # quotation shared with them); see custom_lead.validate_lead / quotation_sharing.py.
            lead.flags.system_update = True
            lead.save(ignore_permissions=True)
        if hasattr(lead, "lead_owner"):
            doc.custom_lead_owner = lead.lead_owner
            frappe.db.set_value("Quotation", doc.name, "custom_lead_owner", lead.lead_owner)
        
        # Update Expected Revenue from the submitted quotation
        frappe.db.set_value("Lead", doc.custom_lead_id, "custom_expected_revenue", flt(doc.grand_total))
       
# def sales_order_on_submit(doc, method):
#     """When Sales Order is submitted:
#     - If created from a Quotation linked to a Lead → update Lead to 'Order' & custom_po_value
#     """
#     lead_name = None

#     # ✅ CASE: Sales Order created from Quotation linked to a Lead
#     if doc.items and doc.items[0].prevdoc_docname:
#         quotation_name = doc.items[0].prevdoc_docname
#         quotation_to, party_name = frappe.db.get_value(
#             "Quotation", quotation_name, ["quotation_to", "party_name"]
#         ) or (None, None)

#         if quotation_to == "Lead" and party_name:
#             lead_name = party_name

#     # ✅ Only proceed if Lead found via Quotation
#     if lead_name:
#         lead = frappe.get_doc("Lead", lead_name)

#         # Update lead category
#         if lead.custom_lead_category == "Pipeline":
#             lead.custom_lead_category = "Order"

#         # Update custom_po_value with the latest SO amount for this lead (from any quotation-based SO)
#         latest_so = frappe.db.sql("""
#             SELECT so.grand_total
#             FROM `tabSales Order Item` soi
#             INNER JOIN `tabSales Order` so ON soi.parent = so.name
#             INNER JOIN `tabQuotation` q ON soi.prevdoc_docname = q.name
#             WHERE q.quotation_to = 'Lead'
#               AND q.party_name = %s
#               AND so.docstatus = 1
#             ORDER BY so.creation DESC
#             LIMIT 1
#         """, (lead_name,), as_dict=True)

#         if latest_so:
#             lead.custom_po_value = latest_so[0].grand_total

#         # ✅ Update Lead Owner into Sales Order
#         if hasattr(lead, "lead_owner"):
#             frappe.db.set_value("Sales Order", doc.name, "custom_lead_owner", lead.lead_owner)


#         lead.save(ignore_permissions=True)

#     try:
#         from erpnext.selling.doctype.sales_order.sales_order import create_pick_list

#         # Create pick list using the official method
#         pick_list = create_pick_list(doc.name)

#         # --- CRITICAL CHANGE START ---
#         # Only proceed if the Pick List has actual line items (i.e., stock was reserved)
#         if pick_list.locations:
#             # Insert in draft mode
#             pick_list.insert(ignore_permissions=True)

#             frappe.msgprint(f"Pick List <b>{pick_list.name}</b> created in Draft.", alert=True)
#         else:
#             # Optionally show a message that Pick List creation was skipped due to no available stock
#             frappe.msgprint("Stock allocation not possible at this time. Pick List creation skipped.", indicator="orange", alert=True)
#         # --- CRITICAL CHANGE END ---

#     except Exception as e:
#         frappe.log_error(
#             f"Error creating Pick List for Sales Order {doc.name}: {str(e)}",
#             "Pick List Creation Error"
#         )

        

# import frappe

# def validate_quotation(doc, method=None):
#     """
#     Server-side validation hook for Quotation.
#     Keeps custom_lead_id and custom_lead_owner updated.
#     """
#     if doc.quotation_to == "Lead" and doc.party_name:
#         # Sync custom_lead_id with party_name
#         doc.custom_lead_id = doc.party_name

#         # If custom_lead_owner is empty, fetch lead_owner from the Lead document
#         if not doc.custom_lead_owner:
#             doc.custom_lead_owner = frappe.db.get_value("Lead", doc.party_name, "lead_owner")
            
#     else:
#         # Clear custom_lead_id if quotation_to is not "Lead" or party_name is removed
#         doc.custom_lead_id = None




import frappe
from frappe import _

def validate_quotation(doc, method=None):
    """
    Server-side validation hook for Quotation.
    Blocks selection of Leads with category "Order".
    """
    # Prevent changing custom_lead_owner after submission
    if doc.docstatus == 1:
        doc_before = doc.get_doc_before_save()
        if doc_before and doc.custom_lead_owner != doc_before.custom_lead_owner:
            frappe.throw(_("Cannot change Lead Owner once Quotation is submitted."))

    if doc.quotation_to == "Lead" and doc.party_name:
        lead_data = frappe.db.get_value(
            "Lead", 
            doc.party_name, 
            ["custom_lead_category", "custom_lead_customer"], 
            as_dict=True
        )
        
        # Throw error if Lead Category is "Order"
        if lead_data and lead_data.get("custom_lead_category") == "Order":
            cust_id = lead_data.get("custom_lead_customer") or "N/A"
            cust_name = frappe.db.get_value("Customer", cust_id, "customer_name") if cust_id != "N/A" else ""
            
            cust_info = f"Customer Name: {cust_name} | Customer ID: {cust_id}" if cust_name else f"Customer ID: {cust_id}"

            frappe.throw(
                _("This Lead (<b>{0}</b>) has already been converted to an <b>Order</b>.<br><br>"
                  "Please create the Quotation against the <b>Customer</b> instead.<br><br>"
                  "<small style='color: #64748b;'>{1}</small>")
                .format(doc.party_name, cust_info)
            )

        # Sync custom_lead_id with party_name
        doc.custom_lead_id = doc.party_name

        # Sync custom_lead_owner if missing
        if not doc.custom_lead_owner:
            doc.custom_lead_owner = frappe.db.get_value("Lead", doc.party_name, "lead_owner")

    elif doc.quotation_to == "Customer" and doc.custom_lead_id:
        # A Quotation made from a DUPLICATE lead: make_quotation_custom switches it to the lead's
        # Customer but keeps custom_lead_id pointing at that lead, so it must behave like a normal
        # lead quotation (status moves Enquiry → Pipeline on submit, lists under the lead). Keep the
        # link only when the lead really belongs to this customer; sync the owner the same way.
        lead_cust, lead_owner = frappe.db.get_value(
            "Lead", doc.custom_lead_id, ["custom_lead_customer", "lead_owner"]
        ) or (None, None)
        if lead_cust != doc.party_name:
            doc.custom_lead_id = None
        elif not doc.custom_lead_owner:
            doc.custom_lead_owner = lead_owner

    else:
        # Clear custom_lead_id if quotation_to is not "Lead" or party_name is empty
        doc.custom_lead_id = None



# def sales_order_on_cancel(doc, method):
#     """When Sales Order is cancelled:
#     - If it was created from a Quotation linked to a Lead → revert or update PO value
#     """
#     lead_name = None

#     # ✅ CASE: Cancelled SO created from Quotation linked to a Lead
#     if doc.items and doc.items[0].prevdoc_docname:
#         quotation_name = doc.items[0].prevdoc_docname
#         quotation_to, party_name = frappe.db.get_value(
#             "Quotation", quotation_name, ["quotation_to", "party_name"]
#         ) or (None, None)

#         if quotation_to == "Lead" and party_name:
#             lead_name = party_name

#     # ✅ Only proceed if Lead found via Quotation
#     if lead_name:
#         lead = frappe.get_doc("Lead", lead_name)

#         # Check if there are other active Sales Orders created from Quotations for this Lead
#         active_so = frappe.db.sql("""
#             SELECT so.name, so.grand_total
#             FROM `tabSales Order Item` soi
#             INNER JOIN `tabSales Order` so ON soi.parent = so.name
#             INNER JOIN `tabQuotation` q ON soi.prevdoc_docname = q.name
#             WHERE q.quotation_to = 'Lead'
#               AND q.party_name = %s
#               AND so.docstatus = 1
#             ORDER BY so.creation DESC
#             LIMIT 1
#         """, (lead_name,), as_dict=True)

#         if active_so:
#             # ✅ Update latest active SO value
#             lead.custom_po_value = active_so[0].grand_total
#         else:
#             # ✅ No active SO → revert Lead category & clear PO value
#             lead.custom_lead_category = "Pipeline"
#             lead.custom_po_value = 0

#         lead.save(ignore_permissions=True)

import frappe
from frappe.utils import flt
from erpnext.selling.doctype.sales_order.sales_order import create_pick_list

def get_lead_from_so_items(doc):
    """
    Finds the Lead ID by checking the custom_lead_id field in the 
    Quotation linked to the Sales Order items.
    """
    if not doc.get("items"):
        return None

    for item in doc.items:
        prev_doc = item.get("prevdoc_docname")
        if prev_doc:
            # We fetch the custom_lead_id from the Quotation linked to this item
            lead_id = frappe.db.get_value("Quotation", prev_doc, "custom_lead_id")
            if lead_id:
                return lead_id
    return None

# def sync_lead_data(lead_name, exclude_so_name=None):
#     """
#     Synchronizes Lead data. 
#     PRIORITY: Latest Submitted Sales Order (docstatus 1) > Latest Draft (docstatus 0).
#     """
#     if not lead_name:
#         return

#     # Prepare SQL filters and arguments
#     query_filters = "AND so.docstatus < 2"  # Exclude Cancelled
#     args = [lead_name]
    
#     if exclude_so_name:
#         query_filters += " AND so.name != %s"
#         args.append(exclude_so_name)

#     # SQL logic: 
#     # 1. 'ORDER BY so.docstatus DESC' ensures Submitted (1) comes before Draft (0).
#     # 2. 'ORDER BY so.creation DESC' ensures the newest record within that status is picked.
#     latest_so = frappe.db.sql(f"""
#         SELECT so.grand_total, so.customer, so.name, so.docstatus
#         FROM `tabSales Order` so
#         WHERE EXISTS (
#             SELECT 1 FROM `tabSales Order Item` soi
#             INNER JOIN `tabQuotation` q ON soi.prevdoc_docname = q.name
#             WHERE soi.parent = so.name AND q.custom_lead_id = %s
#         )
#         {query_filters}
#         ORDER BY so.docstatus DESC, so.creation DESC
#         LIMIT 1
#     """, tuple(args), as_dict=True)

#     if latest_so:
#         data = latest_so[0]
#         # Valid SO exists: Update Lead
#         frappe.db.set_value("Lead", lead_name, {
#             "custom_po_value": flt(data.grand_total),
#             "custom_lead_category": "Order",
#             "custom_lead_type": "WON",
#             "custom_lead_customer": data.customer or ""
#         }, update_modified=True)
#     else:
#         # No valid Sales Orders remain: Revert Lead
#         frappe.db.set_value("Lead", lead_name, {
#             "custom_po_value": 0,
#             "custom_lead_category": "Pipeline",
#             "custom_lead_type": "WARM"
#         }, update_modified=True)




import frappe
from frappe.utils import flt

def sync_lead_data(lead_name, exclude_so_name=None):
    """
    Synchronizes Lead data. 
    PRIORITY: Latest Submitted Sales Order (docstatus 1) > Latest Draft (docstatus 0).
    """
    # Safety Check: Return if lead_name is empty or doesn't exist
    if not lead_name or not frappe.db.exists("Lead", lead_name):
        return

    # Prepare SQL filters and arguments
    query_filters = "AND so.docstatus < 2"  # Exclude Cancelled
    args = [lead_name]
    
    if exclude_so_name:
        query_filters += " AND so.name != %s"
        args.append(exclude_so_name)

    # SQL logic: 
    # 1. 'ORDER BY so.docstatus DESC' ensures Submitted (1) comes before Draft (0).
    # 2. 'ORDER BY so.creation DESC' ensures the newest record within that status is picked.
    latest_so = frappe.db.sql(f"""
        SELECT so.grand_total, so.customer, so.name, so.docstatus
        FROM `tabSales Order` so
        WHERE EXISTS (
            SELECT 1 FROM `tabSales Order Item` soi
            INNER JOIN `tabQuotation` q ON soi.prevdoc_docname = q.name
            WHERE soi.parent = so.name AND q.custom_lead_id = %s
        )
        {query_filters}
        ORDER BY so.docstatus DESC, so.creation DESC
        LIMIT 1
    """, tuple(args), as_dict=True)

    # Load the document using ORM so hooks (validate_lead) will execute
    lead_doc = frappe.get_doc("Lead", lead_name)

    if latest_so:
        data = latest_so[0]
        # Valid SO exists: Update Lead fields
        lead_doc.custom_po_value = flt(data.grand_total)
        lead_doc.custom_lead_category = "Order"
        lead_doc.custom_lead_type = "WON"
        lead_doc.custom_lead_customer = data.customer or ""
    else:
        # No valid Sales Orders remain: Revert Lead fields
        lead_doc.custom_po_value = 0
        lead_doc.custom_lead_category = "Pipeline"
        lead_doc.custom_lead_type = "WARM"

    # CRITICAL: .save() triggers validate_lead() and appends rows to `custom_lead_status_change_history`
    lead_doc.save(ignore_permissions=True)

# -------------------------------------------------------------------------
# EVENT HOOKS (Sales Order)
# -------------------------------------------------------------------------

def sales_order_on_update(doc, method):
    """Draft Save: Updates Lead with Draft total (unless a Submitted SO already exists)."""
    lead_name = get_lead_from_so_items(doc)
    if lead_name:
        # Sync Lead Owner to Sales Order for Drafts
        if doc.docstatus == 0:
            lead_owner = frappe.db.get_value("Lead", lead_name, "lead_owner")
            if lead_owner and doc.get("custom_lead_owner") != lead_owner:
                frappe.db.set_value("Sales Order", doc.name, "custom_lead_owner", lead_owner, update_modified=False)
        
        sync_lead_data(lead_name)
    
    # Merchandiser user assignment: a merchandiser who moves an order to final
    # approval takes ownership of the customer. An admin doing the same must not
    # — see claim_customer_merchandiser for why that would be harmful.
    if doc.workflow_state == "Pending Final Approval":
        from erp_dacsinc_custom.order_flow_api import claim_customer_merchandiser
        claim_customer_merchandiser(doc.customer)


def _split_and_insert_pick_lists(merged_doc):
    """
    Insert one Pick List per Sales Order line from an already-built merged
    Pick List doc (e.g. from ERPNext's create_pick_list mapper). Never
    combines more than one line into a single Pick List. Pick
    List.before_save() re-derives allocation from live stock for whichever
    doc it's called on, and excludes stock already claimed by Pick Lists
    inserted earlier in this same loop, so sequential per-line inserts never
    double-allocate. Returns the list of inserted Pick List names.
    """
    header = merged_doc.as_dict()
    header.pop("name", None)
    header.pop("locations", None)

    by_line = {}
    for loc in merged_doc.locations:
        by_line.setdefault(loc.sales_order_item or loc.item_code, []).append(loc.as_dict())

    sales_order_name = (merged_doc.locations[0].sales_order
                         if merged_doc.locations and merged_doc.locations[0].get("sales_order") else "?")

    # Each insert takes the free stock left by the ones before it (fit_pick_list_to_free), so when the
    # same item is on several lines, insert those lines in time order — earliest delivery date, then
    # row order — in the slots they already had. Other lines keep their order.
    keys = list(by_line)
    line_rows = {r.name: r for r in frappe.get_all(
        "Sales Order Item", filters={"name": ["in", keys or [""]]},
        fields=["name", "item_code", "delivery_date", "idx", "parent"])}
    so_dates = {r.name: r.delivery_date for r in frappe.get_all(
        "Sales Order", filters={"name": ["in", list({r.parent for r in line_rows.values()}) or [""]]},
        fields=["name", "delivery_date"])}
    slots_by_item = defaultdict(list)
    for pos, key in enumerate(keys):
        if key in line_rows:
            slots_by_item[line_rows[key].item_code].append(pos)
    for slots in slots_by_item.values():
        if len(slots) > 1:
            ranked = sorted((keys[i] for i in slots), key=lambda k: _so_line_time_rank(
                line_rows[k], frappe._dict(delivery_date=so_dates.get(line_rows[k].parent))))
            for i, k in zip(slots, ranked):
                keys[i] = k

    created = []
    for key in keys:
        locs = by_line[key]
        try:
            pl = frappe.get_doc({**header, "doctype": "Pick List", "locations": locs})
            for idx, loc in enumerate(pl.locations, start=1):
                loc.idx = idx
            pl.insert(ignore_permissions=True)
            created.append(pl.name)
        except Exception:
            frappe.log_error(title=f"Pick List creation failed for {sales_order_name} / {key}",
                              message=frappe.get_traceback())
    return created


def _create_pick_lists_one_per_item(sales_order_name):
    """
    One Pick List per Sales Order line, instead of ERPNext's default single
    Pick List with every stocked line bundled into its child table — so each
    line can be picked, reviewed and submitted independently. Calls the
    standard mapper once (correct field mapping/allocation across the whole
    order), then hands off to _split_and_insert_pick_lists.
    """
    merged = create_pick_list(sales_order_name)
    if not merged.get("locations"):
        return []
    # Same item on several lines: the stock ERPNext found goes to them by delivery date, each up to
    # what the line still has open (stock units).
    open_by_line = {r.name: max(0.0, flt(r.stock_qty) - flt(r.picked_qty)) for r in frappe.get_all(
        "Sales Order Item", filters={"parent": sales_order_name}, fields=["name", "stock_qty", "picked_qty"])}
    _share_same_item_lines_in_time_order(merged, open_by_line)
    merged.set("locations", [l for l in merged.locations if not l.get("_time_drop")])
    if not merged.get("locations"):
        return []
    return _split_and_insert_pick_lists(merged)


def sales_order_on_submit(doc, method):
    """Submit: Prioritizes this SO's total for the Lead PO Value."""
    lead_name = get_lead_from_so_items(doc)
    if lead_name:
        sync_lead_data(lead_name)

    # Bulk / make-to-stock orders (customer custom_is_bulk_production) are produced into stock and never picked
    # or delivered — skip the auto Pick List creation (it fails with "not available in any warehouse" and is
    # meaningless for production). Pick List is also blocked server-side for bulk (bulk_order guard).
    if doc.get("custom_is_bulk_order"):
        return
    try:
        _create_pick_lists_one_per_item(doc.name)
    except Exception:
        frappe.log_error(title=f"Pick List creation failed for {doc.name}", message=frappe.get_traceback())

def sales_order_on_cancel(doc, method):
    """Cancel: Automatically finds the next most recent Submitted/Draft SO."""
    lead_name = get_lead_from_so_items(doc)
    sync_lead_data(lead_name)
    _cleanup_pick_lists_for_cancelled_so(doc.name)

def sales_order_on_trash(doc, method):
    """Delete: Manually excludes this doc to find the next valid record."""
    lead_name = get_lead_from_so_items(doc)
    sync_lead_data(lead_name, exclude_so_name=doc.name)
    _cancel_pick_lists_before_so_delete(doc.name)


def _cleanup_pick_lists_for_cancelled_so(sales_order_name):
    """
    A cancelled Sales Order can still have Pick Lists pointing at it — the
    cancel itself does nothing to them, ERPNext or otherwise. Left alone this
    reads as pure confusion in the "Item Stock & Action Plan" widget's
    Picked (Others) column: it lists a Pick List as a live stock conflict
    holding qty for "Customer X, Sales Order Y" when SO Y is actually
    Cancelled and will never be delivered.

    A still-DRAFT Pick List against a cancelled SO has never picked or
    reserved anything real (no submitted commitment exists), so it's deleted
    outright rather than cancelled — there's nothing to "un-submit" and
    nothing worth keeping as an audit record. A SUBMITTED one has actually
    reserved/picked stock, so it's cancelled instead (same treatment as
    _cancel_pick_lists_before_so_delete below), preserving it as a record
    while releasing the stock it was holding.

    A Pick List can legitimately span SEVERAL Sales Orders (ERPNext supports
    picking for multiple orders on one document), so "this SO is cancelled"
    is never on its own a reason to destroy the whole document — that would
    take the other, still-live orders' picking down with it. Only a Pick List
    belonging ENTIRELY to this Sales Order is deleted or cancelled outright;
    a mixed one has just this order's rows dropped (draft), or is left intact
    and logged (submitted, where rows can't be edited) — the widget's own
    conflict query filters cancelled orders out per row either way, so a
    mixed submitted Pick List never shows this order as a live conflict.
    """
    pick_list_names = frappe.db.get_all(
        "Pick List Item",
        filters={"sales_order": sales_order_name},
        pluck="parent",
        distinct=True,
    )
    for pl_name in set(pick_list_names):
        docstatus = frappe.db.get_value("Pick List", pl_name, "docstatus")
        if docstatus is None or docstatus == 2:
            continue
        try:
            other_so_rows = frappe.db.count("Pick List Item", {
                "parent": pl_name,
                "sales_order": ("!=", sales_order_name),
            })

            if docstatus == 0:
                if not other_so_rows:
                    frappe.delete_doc("Pick List", pl_name, ignore_permissions=True, force=True)
                else:
                    pl_doc = frappe.get_doc("Pick List", pl_name)
                    pl_doc.locations = [r for r in pl_doc.locations if r.sales_order != sales_order_name]
                    pl_doc.add_comment(
                        "Info",
                        f"Rows for Sales Order {sales_order_name} were removed automatically: that order was cancelled."
                    )
                    pl_doc.save(ignore_permissions=True)
            elif not other_so_rows:
                pl_doc = frappe.get_doc("Pick List", pl_name)
                pl_doc.add_comment(
                    "Info",
                    f"Auto-cancelled: Sales Order {sales_order_name} was cancelled while this Pick List still referenced it."
                )
                pl_doc.cancel()
            else:
                frappe.log_error(
                    title=f"Pick List {pl_name} left as-is after cancelling {sales_order_name}",
                    message=(
                        f"{pl_name} is submitted and also picks for other Sales Orders, "
                        f"so it was not cancelled. Review it manually if the picked stock "
                        f"for {sales_order_name} needs releasing."
                    ))
        except Exception:
            frappe.log_error(
                title=f"Could not auto-clean Pick List {pl_name} after cancelling {sales_order_name}",
                message=frappe.get_traceback())


def _cancel_pick_lists_before_so_delete(sales_order_name):
    """
    A Sales Order about to be permanently deleted (normally an admin's
    "Force Delete" override on a document Frappe would otherwise refuse to
    remove because it's linked) can still have Pick List Items pointing at
    it. Left alone, that dangling reference makes the Pick List itself
    uncancellable later: ERPNext's own Pick List.on_cancel() reloads the
    Sales Order to update its picking status, and throws "Sales Order ...
    not found" the moment it's actually gone — confirmed from this site's own
    Error Log (SAL-ORD-2026-00074, SAL-ORD-2026-00069), surfacing to the user
    as a confusing 404 far later, whenever anyone next tries to cancel that
    Pick List (directly, in bulk, or via delete_putaway_picklist on an
    unrelated Purchase Receipt).

    Cancel it now instead, while the Sales Order can still be loaded (this
    hook runs before the delete transaction actually removes it), so nothing
    ever attempts to cancel it again against a Sales Order that's gone.
    A submitted Pick List is deliberately cancel-only, not deleted — it stays
    as an audit record of what was picked, just no longer live, same as any
    other cancelled document in this system. A still-DRAFT one has never
    picked or reserved anything real, so it is deleted outright: keeping it
    would leave a live-looking draft permanently pointing at a Sales Order
    that no longer exists.
    """
    pick_list_names = frappe.db.get_all(
        "Pick List Item",
        filters={"sales_order": sales_order_name},
        pluck="parent",
        distinct=True,
    )
    for pl_name in set(pick_list_names):
        docstatus = frappe.db.get_value("Pick List", pl_name, "docstatus")
        if docstatus is None or docstatus == 2:
            continue
        try:
            if docstatus == 0:
                frappe.delete_doc("Pick List", pl_name, ignore_permissions=True, force=True)
            else:
                pl_doc = frappe.get_doc("Pick List", pl_name)
                pl_doc.add_comment(
                    "Info",
                    f"Auto-cancelled: Sales Order {sales_order_name} was deleted while this Pick List still referenced it."
                )
                pl_doc.cancel()
        except Exception:
            frappe.log_error(
                title=f"Could not auto-clean Pick List {pl_name} before deleting {sales_order_name}",
                message=frappe.get_traceback())












# import frappe

# @frappe.whitelist()
# def get_pending_sales_orders(is_subcontracted=False):
#     print("Fetching pending Sales sssssssssssssssssssssOrders. is_subcontracted =", is_subcontracted)
#     """
#     Fetch pending Sales Orders and their items.
#     - If is_subcontracted = 1 → only include items WITH BOM
#     - If is_subcontracted = 0 → only include items WITHOUT BOM
#     """
#     is_subcontracted = frappe.utils.cint(is_subcontracted)

#     # ✅ This condition is the key
#     if is_subcontracted:
#         condition = "AND soi.bom_no IS NOT NULL AND soi.bom_no != ''"
#     else:
#         condition = "AND (soi.bom_no IS NULL OR soi.bom_no = '')"

#     query = f"""
#         SELECT 
#             so.name AS sales_order,
#             soi.item_code,
#             soi.item_name,
#             soi.qty,
#             soi.bom_no,
#             (soi.qty - IFNULL(soi.delivered_qty, 0)) AS pending_qty
#         FROM `tabSales Order` so
#         INNER JOIN `tabSales Order Item` soi ON soi.parent = so.name
#         WHERE so.docstatus = 1
#             AND so.status NOT IN ('Closed', 'Completed', 'Cancelled')
#             AND (soi.qty - IFNULL(soi.delivered_qty, 0)) > 0
#             {condition}
#         ORDER BY so.transaction_date DESC
#     """

#     return frappe.db.sql(query, as_dict=True)
from collections import defaultdict
import frappe
from frappe.utils import cint, flt
from collections import defaultdict

# --- Mock-up of the required Helper Function ---
def _get_pick_list_reserved_qty(sales_order_name, item_code):
    """
    Calculates the total quantity for a specific SO Item that is linked to 
    a Pick List that is NOT yet Delivered (i.e., submitted, pending transfer, or draft).
    This value is the committed quantity to be excluded from further picking/procurement need.
    """
    
    # 1. Quantity on Submitted/In-progress Pick Lists (uses picked_qty for submitted, assuming the
    # document links ensure it's not fully delivered/invoiced)
    # Using parentlink_field for better accuracy, which should link to SO Name or SO Item Name. 
    # Since the input is SO Name, linking to Sales Order in Pick List is safest.
    total_committed_submitted = frappe.db.sql("""
        SELECT SUM(pli.picked_qty) FROM `tabPick List Item` pli 
        JOIN `tabPick List` pl ON pl.name = pli.parent
        WHERE pl.sales_order = %(so_name)s 
        AND pli.item_code = %(item_code)s 
        AND pl.docstatus = 1 AND pl.status NOT IN ('Completed', 'Cancelled')
    """, {"so_name": sales_order_name, "item_code": item_code})[0][0] or 0.0

    # 2. Quantity on Draft Pick Lists (uses qty)
    total_committed_draft = frappe.db.sql("""
        SELECT SUM(pli.qty) FROM `tabPick List Item` pli 
        JOIN `tabPick List` pl ON pl.name = pli.parent
        WHERE pl.sales_order = %(so_name)s 
        AND pli.item_code = %(item_code)s 
        AND pl.docstatus = 0
    """, {"so_name": sales_order_name, "item_code": item_code})[0][0] or 0.0

    return flt(total_committed_submitted) + flt(total_committed_draft)
# --- END Mock-up of Helper Function ---
import frappe
from frappe.utils import flt, cint
from collections import defaultdict
from erpnext.stock.stock_ledger import get_stock_balance

# Assuming these are existing/standard ERPNext-style helper functions
# These helper functions must be implemented elsewhere in your custom script (or they already exist).
# For the purpose of this solution, I'm providing placeholder logic in a note:
"""
# Assuming these helper functions are implemented elsewhere (e.g., at the top of the file):

def _get_pl_picked_qty_for_so_item(sales_order, item_code):
    # Sum of pli.picked_qty where pl.docstatus = 1 (Submitted) and pl.status NOT IN ('Completed', 'Cancelled')
    return frappe.db.sql('''
        SELECT SUM(pli.picked_qty) FROM `tabPick List Item` pli
        JOIN `tabPick List` pl ON pl.name = pli.parent
        WHERE pli.sales_order = %s AND pli.item_code = %s AND pl.docstatus = 1 AND pl.status NOT IN ('Completed', 'Cancelled')
    ''', (sales_order, item_code))[0][0] or 0

def _get_pl_yet_to_pick_qty_for_so_item(sales_order, item_code):
    # Sum of pli.qty where pl.docstatus = 0 (Draft)
    return frappe.db.sql('''
        SELECT SUM(pli.qty) FROM `tabPick List Item` pli
        JOIN `tabPick List` pl ON pl.name = pli.parent
        WHERE pli.sales_order = %s AND pli.item_code = %s AND pl.docstatus = 0
    ''', (sales_order, item_code))[0][0] or 0

# And using an *assumed* single function that is the sum of both if that is simpler.
# We'll use this placeholder to get the *total* commitment for that item.
# def _get_pick_list_total_committed_qty(sales_order, item_code): 
#     return _get_pl_picked_qty_for_so_item(sales_order, item_code) + _get_pl_yet_to_pick_qty_for_so_item(sales_order, item_code)
"""
# --- Place this code in your custom app's server-side script file ---

import frappe
from frappe import _
from frappe.utils import flt, cint
from collections import defaultdict

# @frappe.whitelist()
# def get_pending_so_with_material_stock(is_subcontracted=False):
#     """
#     Fetches pending Sales Order items, calculates their stock and procurement status,
#     and returns a consolidated summary and a detailed list.

#     This function now correctly identifies the GROSS procurement need and the NET
#     quantity to purchase by accounting for quantities already on open Purchase Orders.
#     """
#     is_subcontracted = cint(is_subcontracted)
#     item_code_field = "fg_item" if is_subcontracted else "item_code"
    
#     condition = "AND soi.bom_no IS NOT NULL AND soi.bom_no != ''" if is_subcontracted else "AND (soi.bom_no IS NULL OR soi.bom_no = '')"

#     pending_orders_raw = frappe.db.sql(f"""
#         SELECT
#             soi.name AS so_item_name, soi.parent AS sales_order, so.customer AS customer,
#             soi.item_code, soi.item_name, soi.qty, soi.bom_no AS bom,
#             soi.delivered_qty
#         FROM `tabSales Order Item` AS soi JOIN `tabSales Order` AS so ON so.name = soi.parent
#         WHERE so.docstatus = 1 AND so.status NOT IN ('On Hold', 'Completed', 'Cancelled')
#         AND soi.qty > soi.delivered_qty {condition}
#         ORDER BY so.transaction_date ASC, soi.item_code ASC
#     """, as_dict=True)

#     if not pending_orders_raw:
#         return {}

#     final_pending_orders = []
#     for so_item in pending_orders_raw:
        
#         # 1. Find existing open Purchase Orders for this specific Sales Order Item.
#         existing_po_items = frappe.db.sql("""
#             SELECT poi.parent, poi.qty
#             FROM `tabPurchase Order Item` AS poi
#             JOIN `tabPurchase Order` AS po ON po.name = poi.parent
#             WHERE po.docstatus = 1 AND po.status NOT IN ('Closed', 'Cancelled', 'Completed')
#             AND poi.sales_order = %(sales_order)s AND poi.{field} = %(item_code)s
#         """.format(field=item_code_field), {'sales_order': so_item.sales_order, 'item_code': so_item.item_code}, as_dict=True)

#         ordered_on_pos_qty = sum(flt(item.qty) for item in existing_po_items)
#         existing_po_info_list = [f"{item.parent} (Qty: {flt(item.qty)})" for item in existing_po_items]
#         existing_pos_info = ", ".join(existing_po_info_list)

#         # 2. Calculate quantities committed via Pick Lists for this Sales Order item.
#         pl_picked_qty = flt(frappe.db.sql("""
#             SELECT SUM(pli.picked_qty) FROM `tabPick List Item` pli 
#             JOIN `tabPick List` pl ON pl.name = pli.parent
#             WHERE pli.sales_order = %s AND pli.item_code = %s AND pl.docstatus = 1 
#             AND pl.status NOT IN ('Completed', 'Cancelled')
#         """, (so_item.sales_order, so_item.item_code))[0][0])
        
#         pl_yet_to_pick_qty = flt(frappe.db.sql("""
#             SELECT SUM(pli.qty) FROM `tabPick List Item` pli 
#             JOIN `tabPick List` pl ON pl.name = pli.parent
#             WHERE pli.sales_order = %s AND pli.item_code = %s AND pl.docstatus = 0
#         """, (so_item.sales_order, so_item.item_code))[0][0])
        
#         total_pl_committed = pl_picked_qty + pl_yet_to_pick_qty

#         # 3. Calculate the GROSS uncommitted quantity.
#         qty_uncommitted = so_item.qty - so_item.delivered_qty - total_pl_committed

#         if qty_uncommitted > 0.001:
#             so_item['gross_pending_qty'] = max(0, flt(qty_uncommitted))
#             so_item['already_ordered_qty'] = ordered_on_pos_qty
#             so_item['existing_pos_info'] = existing_pos_info
            
#             # 4. Calculate the NET quantity to purchase.
#             qty_pending_purchase = qty_uncommitted - ordered_on_pos_qty
#             so_item['pending_qty'] = max(0, flt(qty_pending_purchase)) 
            
#             # Add detailed breakdown for the frontend UI.
#             so_item['pl_picked_qty'] = pl_picked_qty
#             so_item['pl_yet_to_pick_qty'] = pl_yet_to_pick_qty
#             so_item['fg_reserved_for_so_qty'] = total_pl_committed
            
#             final_pending_orders.append(so_item)

#     if not final_pending_orders:
#         return {}

#     # --- Build the summary and propagate overall item status ---
#     item_summary_dict = defaultdict(lambda: {"total_qty": 0, "order_count": 0, "boms": set(), "item_name": ""})
#     for so in final_pending_orders:
#         item_code = so.item_code
#         item_summary_dict[item_code]["total_qty"] += so.pending_qty
#         item_summary_dict[item_code]["order_count"] += 1
#         item_summary_dict[item_code]["item_name"] = so.item_name
#         if so.bom: item_summary_dict[item_code]["boms"].add(so.bom)
    
#     item_summary = []
#     for item_code, data in item_summary_dict.items():
#         fg_actual_res = frappe.db.sql("SELECT SUM(actual_qty) FROM `tabBin` WHERE item_code = %s", item_code)
#         fg_actual = flt(fg_actual_res[0][0])
        
#         total_reserved_res = frappe.db.sql("SELECT SUM(reserved_qty) FROM `tabStock Reservation Entry` WHERE item_code = %s AND docstatus = 1", item_code)
#         total_reserved = flt(total_reserved_res[0][0])
        
#         fg_available = fg_actual - total_reserved
        
#         total_picked_submitted = flt(frappe.db.sql("""
#             SELECT SUM(pli.picked_qty) FROM `tabPick List Item` pli 
#             JOIN `tabPick List` pl ON pl.name = pli.parent
#             WHERE pli.item_code = %s AND pl.docstatus = 1 AND pl.status NOT IN ('Completed', 'Cancelled')
#         """, (item_code))[0][0])

#         total_picked_draft = flt(frappe.db.sql("""
#             SELECT SUM(pli.qty) FROM `tabPick List Item` pli 
#             JOIN `tabPick List` pl ON pl.name = pli.parent
#             WHERE pli.item_code = %s AND pl.docstatus = 0
#         """, (item_code))[0][0])
        
#         bom = next(iter(data["boms"]), None)
#         materials = []
#         # NOTE: You may need to implement a helper function like _get_bom_stock_details
#         # if you need to show raw material availability in the summary view.
#         # For now, it's an empty list.

#         item_summary.append({
#             "item_code": item_code, 
#             "item_name": data["item_name"],
#             "fg_total_stock": flt(fg_actual), 
#             "fg_available_qty": flt(fg_available),
#             "fg_picked_submitted": flt(total_picked_submitted),
#             "fg_picked_draft": flt(total_picked_draft),
#             "total_pending_qty": data["total_qty"],
#             "order_count": data["order_count"],
#             "total_reserved_qty": flt(total_reserved),
#             "raw_materials": materials
#         })
        
#     # Final loop to propagate summary data to each individual SO item line
#     for so_item in final_pending_orders:
#         summary = next((i for i in item_summary if i['item_code'] == so_item.item_code), None)
#         if summary:
#             so_item['fg_total_stock'] = summary['fg_total_stock']
#             so_item['fg_total_reserved_qty'] = summary['total_reserved_qty']
#             so_item['fg_available_qty'] = summary['fg_available_qty'] 
#             so_item['fg_picked_submitted'] = summary['fg_picked_submitted']
#             so_item['fg_picked_draft'] = summary['fg_picked_draft']
    
#     return {
#         "item_summary": sorted(item_summary, key=lambda x: x['total_pending_qty'], reverse=True),
#         "sales_orders": final_pending_orders
#     }


# import frappe
# from frappe import _
# from frappe.utils import flt, cint
# from collections import defaultdict

# @frappe.whitelist()
# def get_pending_so_with_material_stock(is_subcontracted=False):
#     """
#     Fetches pending Sales Order items, calculates stock and procurement status,
#     and correctly handles cases where the same FG item appears in multiple rows
#     (with and without BOM) within the same Sales Order.

#     Key improvement: picked/committed qty is aggregated per (SO + Item),
#     so all rows of the same item show consistent pending/shortfall qty.
#     """
#     is_subcontracted = cint(is_subcontracted)
#     item_code_field = "fg_item" if is_subcontracted else "item_code"

#     condition = "AND soi.bom_no IS NOT NULL AND soi.bom_no != ''" if is_subcontracted else "AND (soi.bom_no IS NULL OR soi.bom_no = '')"

#     # ── 1. Fetch all pending SO items ──
#     pending_orders_raw = frappe.db.sql(f"""
#         SELECT
#             soi.name            AS so_item_name,
#             soi.parent          AS sales_order,
#             so.customer         AS customer,
#             soi.item_code,
#             soi.item_name,
#             soi.qty,
#             soi.bom_no          AS bom,
#             soi.delivered_qty,
#             soi.warehouse
#         FROM `tabSales Order Item` soi
#         JOIN `tabSales Order` so ON so.name = soi.parent
#         WHERE so.docstatus = 1
#           AND so.status NOT IN ('On Hold', 'Completed', 'Cancelled')
#           AND soi.qty > soi.delivered_qty
#           {condition}
#         ORDER BY so.transaction_date ASC, soi.item_code ASC
#     """, as_dict=True)

#     if not pending_orders_raw:
#         return {"item_summary": [], "sales_orders": []}

#     # ── 2. Aggregate picked qty PER SALES ORDER + ITEM (not per row) ──
#     picked_qty_data = frappe.db.sql("""
#         SELECT
#             pli.sales_order,
#             pli.item_code,
#             SUM(CASE WHEN pl.docstatus = 1 AND pl.status NOT IN ('Completed', 'Cancelled') THEN pli.picked_qty ELSE 0 END) AS pl_picked_qty,
#             SUM(CASE WHEN pl.docstatus = 0 THEN pli.qty ELSE 0 END) AS pl_yet_to_pick_qty
#         FROM `tabPick List Item` pli
#         JOIN `tabPick List` pl ON pl.name = pli.parent
#         WHERE pli.sales_order IN (%s)
#           AND pli.item_code IN (%s)
#         GROUP BY pli.sales_order, pli.item_code
#     """, (
#         tuple({row['sales_order'] for row in pending_orders_raw}),
#         tuple({row['item_code'] for row in pending_orders_raw})
#     ), as_dict=True)

#     picked_lookup = {
#         (row['sales_order'], row['item_code']): row
#         for row in picked_qty_data
#     }

#     # ── 3. Aggregate existing PO qty PER SALES ORDER + ITEM ──
#     po_qty_data = frappe.db.sql("""
#         SELECT
#             poi.sales_order,
#             poi.{field} AS item_code,
#             SUM(poi.qty) AS ordered_qty,
#             GROUP_CONCAT(CONCAT(poi.parent, ' (Qty: ', poi.qty, ')') SEPARATOR ', ') AS po_info
#         FROM `tabPurchase Order Item` poi
#         JOIN `tabPurchase Order` po ON po.name = poi.parent
#         WHERE po.docstatus = 1
#           AND po.status NOT IN ('Closed', 'Cancelled', 'Completed')
#           AND poi.sales_order IN (%s)
#           AND poi.{field} IN (%s)
#         GROUP BY poi.sales_order, poi.{field}
#     """.format(field=item_code_field), (
#         tuple({row['sales_order'] for row in pending_orders_raw}),
#         tuple({row['item_code'] for row in pending_orders_raw})
#     ), as_dict=True)

#     po_lookup = {
#         (row['sales_order'], row['item_code']): row
#         for row in po_qty_data
#     }

#     # ── 4. Process rows — use aggregated values for all rows of same item ──
#     final_pending_orders = []
#     item_total_pending = defaultdict(float)  # for summary

#     for row in pending_orders_raw:
#         so = row['sales_order']
#         item = row['item_code']

#         # Get aggregated picked qty for this item in this SO
#         picked = picked_lookup.get((so, item), {'pl_picked_qty': 0, 'pl_yet_to_pick_qty': 0})
#         total_pl_committed = flt(picked['pl_picked_qty']) + flt(picked['pl_yet_to_pick_qty'])

#         # Get aggregated PO qty
#         po = po_lookup.get((so, item), {'ordered_qty': 0, 'po_info': ''})

#         # Calculate item-level pending (same for all rows of this item)
#         gross_pending = row['qty'] - row['delivered_qty'] - total_pl_committed
#         if gross_pending <= 0.001:
#             continue

#         net_pending_purchase = max(0, gross_pending - flt(po['ordered_qty']))

#         # Update row with aggregated values (same for all rows of same item)
#         row.update({
#             'gross_pending_qty': flt(gross_pending),
#             'already_ordered_qty': flt(po['ordered_qty']),
#             'existing_pos_info': po['po_info'],
#             'pending_qty': flt(net_pending_purchase),  # this will be same for all rows of the item
#             'pl_picked_qty': flt(picked['pl_picked_qty']),
#             'pl_yet_to_pick_qty': flt(picked['pl_yet_to_pick_qty']),
#             'total_pl_committed': total_pl_committed,
#             'fg_reserved_for_so_qty': total_pl_committed,
#             'fg_picked_submitted': flt(picked['pl_picked_qty']),
#             'fg_picked_draft': flt(picked['pl_yet_to_pick_qty'])
#         })

#         final_pending_orders.append(row)
#         item_total_pending[item] += net_pending_purchase

#     if not final_pending_orders:
#         return {"item_summary": [], "sales_orders": []}

#     # ── 5. Build item-level summary ──
#     item_summary_dict = defaultdict(lambda: {
#         "total_pending_qty": 0,
#         "order_count": 0,
#         "item_name": "",
#         "boms": set()
#     })

#     for row in final_pending_orders:
#         item = row['item_code']
#         item_summary_dict[item]["total_pending_qty"] += row['pending_qty']
#         item_summary_dict[item]["order_count"] += 1
#         item_summary_dict[item]["item_name"] = row['item_name']
#         if row['bom']:
#             item_summary_dict[item]["boms"].add(row['bom'])

#     item_summary = []
#     for item_code, data in item_summary_dict.items():
#         fg_actual = flt(frappe.db.sql(
#             "SELECT SUM(actual_qty) FROM `tabBin` WHERE item_code = %s",
#             item_code
#         )[0][0] or 0)

#         total_reserved = flt(frappe.db.sql(
#             "SELECT SUM(reserved_qty) FROM `tabStock Reservation Entry` WHERE item_code = %s AND docstatus = 1",
#             item_code
#         )[0][0] or 0)

#         fg_available = fg_actual - total_reserved

#         total_picked_submitted = flt(frappe.db.sql("""
#             SELECT SUM(pli.picked_qty)
#             FROM `tabPick List Item` pli
#             JOIN `tabPick List` pl ON pl.name = pli.parent
#             WHERE pli.item_code = %s
#               AND pl.docstatus = 1
#               AND pl.status NOT IN ('Completed', 'Cancelled')
#         """, item_code)[0][0] or 0)

#         total_picked_draft = flt(frappe.db.sql("""
#             SELECT SUM(pli.qty)
#             FROM `tabPick List Item` pli
#             JOIN `tabPick List` pl ON pl.name = pli.parent
#             WHERE pli.item_code = %s
#               AND pl.docstatus = 0
#         """, item_code)[0][0] or 0)

#         item_summary.append({
#             "item_code": item_code,
#             "item_name": data["item_name"],
#             "fg_total_stock": fg_actual,
#             "fg_available_qty": fg_available,
#             "fg_picked_submitted": total_picked_submitted,
#             "fg_picked_draft": total_picked_draft,
#             "total_pending_qty": data["total_pending_qty"],
#             "order_count": data["order_count"],
#             "total_reserved_qty": total_reserved,
#             "raw_materials": []  # populate if needed
#         })

#     # ── Return ──
#     return {
#         "item_summary": sorted(item_summary, key=lambda x: x['total_pending_qty'], reverse=True),
#         "sales_orders": final_pending_orders
#     }


import frappe
from frappe.utils import flt, cint
from collections import defaultdict

@frappe.whitelist()
def get_raw_materials_for_selected_so_items(selected_items, is_subcontracted=False):
    """
    Get aggregated raw materials required for the selected Sales Order items (Finished Goods).
    Returns a list of raw materials with required_qty, available_qty, etc.
    """
    is_subcontracted = cint(is_subcontracted)
    selected_items = frappe.parse_json(selected_items) if isinstance(selected_items, str) else selected_items
    
    if not selected_items:
        return {"materials": []}
    
    # Aggregate required raw materials from BOMs
    raw_materials_req = defaultdict(float)  # item_code -> required_qty
    raw_materials_details = {}  # item_code -> details dict
    
    for item in selected_items:
        fg_item_code = item.get('itemCode')
        qty = flt(item.get('pendingQty', 0))
        bom = item.get('bom')
        
        if not bom or qty <= 0:
            continue
        
        # Get BOM items for this BOM
        bom_items = frappe.db.sql("""
            SELECT bii.item_code, bii.item_name, bii.stock_uom, SUM(bii.stock_qty) as bom_qty
            FROM `tabBOM Item` bii
            WHERE bii.parent = %s AND bii.parenttype = 'BOM'
            GROUP BY bii.item_code, bii.item_name, bii.stock_uom
        """, (bom,), as_dict=True)
        
        # Scale by the pending qty for this FG
        for bim in bom_items:
            rm_code = bim.item_code
            required_for_this = flt(bim.bom_qty) * qty
            raw_materials_req[rm_code] += required_for_this
            
            if rm_code not in raw_materials_details:
                raw_materials_details[rm_code] = {
                    'item_name': bim.item_name,
                    'stock_uom': bim.stock_uom
                }
    
    # Now, for each unique raw material, calculate availability
    materials = []
    for rm_code, required_qty in raw_materials_req.items():
        if required_qty <= 0:
            continue
        
        details = raw_materials_details.get(rm_code, {})
        
        # 1. Actual Stock
        actual_qty_res = frappe.db.sql("SELECT SUM(actual_qty) FROM `tabBin` WHERE item_code = %s", (rm_code,))
        actual_qty = flt(actual_qty_res[0][0] if actual_qty_res else 0)
        
        # 2. Reserved (from Stock Reservation Entry)
        reserved_res = frappe.db.sql("SELECT SUM(reserved_qty) FROM `tabStock Reservation Entry` WHERE item_code = %s AND docstatus = 1", (rm_code,))
        reserved_qty = flt(reserved_res[0][0] if reserved_res else 0)
        
        # Available
        available_qty = actual_qty - reserved_qty
        
        materials.append({
            'item_code': rm_code,
            'item_name': details.get('item_name', ''),
            'required_qty': required_qty,
            'available_qty': available_qty,
            'actual_qty': actual_qty,
            'reserved_qty': reserved_qty,
            'stock_uom': details.get('stock_uom', ''),
            'shortage': max(0, required_qty - available_qty)
        })
    
    # Sort by shortage descending
    materials.sort(key=lambda x: x['shortage'], reverse=True)
    
    return {
        "materials": materials,
        "total_required_items": len([m for m in materials if m['required_qty'] > 0]),
        "shortage_items": len([m for m in materials if m['shortage'] > 0])
    }
    
def _get_bom_stock_details(bom, fg_qty):
    """
    Helper function to get raw materials with stock details for a single BOM and quantity.
    Used in the main get_pending_so_with_material_stock.
    """
    if not bom or fg_qty <= 0:
        return []
    
    # Similar logic as above, but for single BOM
    raw_materials_req = defaultdict(float)
    raw_materials_details = {}
    
    bom_items = frappe.db.sql("""
        SELECT bii.item_code, bii.item_name, bii.stock_uom, SUM(bii.stock_qty) as bom_qty
        FROM `tabBOM Item` bii
        WHERE bii.parent = %s AND bii.parenttype = 'BOM'
        GROUP BY bii.item_code, bii.item_name, bii.stock_uom
    """, (bom,), as_dict=True)
    
    for bim in bom_items:
        rm_code = bim.item_code
        required = flt(bim.bom_qty) * fg_qty
        raw_materials_req[rm_code] += required
        
        if rm_code not in raw_materials_details:
            raw_materials_details[rm_code] = {
                'item_name': bim.item_name,
                'stock_uom': bim.stock_uom
            }
    
    materials = []
    for rm_code, required_qty in raw_materials_req.items():
        details = raw_materials_details.get(rm_code, {})
        
        actual_qty_res = frappe.db.sql("SELECT SUM(actual_qty) FROM `tabBin` WHERE item_code = %s", (rm_code,))
        actual_qty = flt(actual_qty_res[0][0] if actual_qty_res else 0)
        
        reserved_res = frappe.db.sql("SELECT SUM(reserved_qty) FROM `tabStock Reservation Entry` WHERE item_code = %s AND docstatus = 1", (rm_code,))
        reserved_qty = flt(reserved_res[0][0] if reserved_res else 0)
        
        available_qty = actual_qty - reserved_qty
        
        materials.append({
            'item_code': rm_code,
            'item_name': details.get('item_name', ''),
            'required_qty': required_qty,
            'available_qty': available_qty,
            'actual_qty': actual_qty,
            'reserved_qty': reserved_qty,
            'stock_uom': details.get('stock_uom', '')
        })
    
    return materials
import frappe
import json
from frappe import _
from frappe.utils import flt, getdate

@frappe.whitelist()
def get_pending_so_with_raw_materials_summary():
    """
    MODIFIED V8.1 (CORRECTED & FINAL):
    - This is the full, unabbreviated version of the script.
    - All SQL queries are complete, resolving the TypeError from the traceback.
    - Contains all features: FG "In-Production" calculation, BOM-only SO item filtering,
      and advanced raw material availability logic.
    """
    pending_sos = []
    company = frappe.defaults.get_user_default("Company") or frappe.get_doc("Global Defaults").default_company

    # Step 1: Get pending Sales Order Items that have a BOM.
    so_items = frappe.db.sql("""
        SELECT
            si.parent as sales_order, si.item_code, si.item_name, si.qty,
            COALESCE(si.delivered_qty, 0) as delivered_qty,
            (si.qty - COALESCE(si.delivered_qty, 0)) as pending_qty,
            so.customer, si.bom_no as bom, si.uom
        FROM `tabSales Order Item` si JOIN `tabSales Order` so ON si.parent = so.name
        WHERE so.docstatus = 1 AND so.status NOT IN ('Closed', 'Cancelled', 'On Hold')
          AND (si.qty - COALESCE(si.delivered_qty, 0)) > 0.001
          AND si.bom_no IS NOT NULL AND si.bom_no != ''
        ORDER BY so.transaction_date DESC, so.name
    """, as_dict=1)

    if not so_items:
        return {"sales_orders": []}

    # Step 2: Collect all unique item codes and BOMs.
    all_bom_item_codes = set()
    all_finished_good_codes = {item['item_code'] for item in so_items}
    boms_to_fetch = {item['bom'] for item in so_items}

    all_bom_items = {}
    if boms_to_fetch:
        db_bom_items = frappe.get_all("BOM Item", filters={"parent": ("in", list(boms_to_fetch))}, fields=["parent", "item_code", "item_name", "stock_uom", "stock_qty"])
        for bom_item in db_bom_items:
            all_bom_items.setdefault(bom_item.parent, []).append(bom_item)
            all_bom_item_codes.add(bom_item.item_code)

    stock_info = {}
    unallocated_ordered_map = {}
    so_rm_ordered_map = {}
    existing_pos_map = {}
    in_production_fg_map = {}

    # Step 3: Get physical stock for ALL items (RMs and FGs).
    all_items_to_check = tuple(all_bom_item_codes.union(all_finished_good_codes))
    if all_items_to_check:
        bin_data = frappe.db.sql("""
            SELECT b.item_code, SUM(COALESCE(b.actual_qty, 0) - COALESCE(b.reserved_qty, 0)) as available_qty
            FROM `tabBin` b JOIN `tabWarehouse` w ON b.warehouse = w.name
            WHERE b.item_code IN %s AND w.company = %s GROUP BY b.item_code
        """, (all_items_to_check, company), as_dict=True)
        stock_info = {row['item_code']: max(0, row.get('available_qty', 0)) for row in bin_data}

    # Step 4: Calculate "In-Production" quantity for Finished Goods.
    if all_finished_good_codes:
        fg_codes = tuple(all_finished_good_codes)
        in_production_data = frappe.db.sql("""
            SELECT fg_item, SUM(fg_qty) as total_in_production FROM (
                SELECT DISTINCT rmb.source_finished_good as fg_item, rmb.order_for_fg as fg_qty,
                                rmb.parent, rmb.source_sales_order
                FROM `tabPurchase Order Raw Material Source` rmb
                JOIN `tabPurchase Order` po ON rmb.parent = po.name
                WHERE po.docstatus = 1 AND po.status NOT IN ('Closed', 'Cancelled')
                  AND rmb.source_finished_good IN %s
            ) as distinct_production_runs
            GROUP BY fg_item
        """, (fg_codes,), as_dict=1)
        in_production_fg_map = {row['fg_item']: row['total_in_production'] for row in in_production_data}

    # Step 5: Get all PO-related data for Raw Materials.
    if all_bom_item_codes:
        rm_item_codes = tuple(all_bom_item_codes)
        
        total_ordered_items = frappe.db.sql("""
            SELECT poi.item_code, SUM(poi.qty - COALESCE(poi.received_qty, 0)) AS total_ordered
            FROM `tabPurchase Order Item` poi JOIN `tabPurchase Order` po ON poi.parent = po.name
            WHERE poi.item_code IN %s AND po.docstatus = 1 AND po.status NOT IN ('Closed', 'Cancelled') AND po.company = %s
            GROUP BY poi.item_code
        """, (rm_item_codes, company), as_dict=True)
        total_ordered_map = {row['item_code']: flt(row.get('total_ordered', 0)) for row in total_ordered_items}

        linked_quantities = frappe.db.sql("""
            SELECT rmb.raw_material_item, SUM(rmb.order_for_rm) as total_linked_qty
            FROM `tabPurchase Order Raw Material Source` rmb JOIN `tabPurchase Order` po ON rmb.parent = po.name
            WHERE rmb.raw_material_item IN %s AND po.docstatus = 1 AND po.status NOT IN ('Closed', 'Cancelled') AND po.company = %s
            GROUP BY rmb.raw_material_item
        """, (rm_item_codes, company), as_dict=1)
        linked_map = {item['raw_material_item']: item['total_linked_qty'] for item in linked_quantities}

        for item_code, total_ordered in total_ordered_map.items():
            unallocated_ordered_map[item_code] = max(0, total_ordered - linked_map.get(item_code, 0))

        sales_order_names = tuple(so['sales_order'] for so in so_items)
        if sales_order_names:
            so_rm_links = frappe.db.sql("""
                SELECT rmb.source_sales_order, rmb.raw_material_item, SUM(rmb.order_for_rm) as ordered_qty
                FROM `tabPurchase Order Raw Material Source` rmb JOIN `tabPurchase Order` po ON rmb.parent = po.name
                WHERE rmb.source_sales_order IN %s AND po.docstatus = 1 AND po.status NOT IN ('Closed', 'Cancelled')
                GROUP BY rmb.source_sales_order, rmb.raw_material_item
            """, (sales_order_names,), as_dict=1)
            so_rm_ordered_map = {(link['source_sales_order'], link['raw_material_item']): link['ordered_qty'] for link in so_rm_links}

        pos_data = frappe.db.sql("""
            SELECT po.name, po.supplier, poi.item_code FROM `tabPurchase Order Item` poi
            JOIN `tabPurchase Order` po ON poi.parent = po.name
            WHERE poi.item_code IN %s AND po.docstatus = 1 AND po.status NOT IN ('Closed', 'Cancelled') AND po.company = %s
        """, (rm_item_codes, company), as_dict=True)
        for pos in pos_data:
            po_link_text = f"{pos['name']} ({pos['supplier'] or 'N/A'})"
            existing_pos_map.setdefault(pos['item_code'], []).append(po_link_text)

    # Step 6: Process each SO item and package the final data for the UI.
    for so_item in so_items:
        sales_order, item_code = so_item['sales_order'], so_item['item_code']
        
        picked_submitted_query = frappe.db.sql("""
            SELECT COALESCE(SUM(pli.picked_qty), 0) as total FROM `tabPick List Item` pli
            JOIN `tabPick List` pl ON pli.parent = pl.name
            WHERE pli.sales_order = %s AND pli.item_code = %s AND pl.docstatus = 1
        """, (sales_order, item_code), as_dict=True)
        picked_submitted = picked_submitted_query[0].get('total', 0) if picked_submitted_query else 0

        picked_draft_query = frappe.db.sql("""
            SELECT COALESCE(SUM(pli.qty), 0) as total FROM `tabPick List Item` pli
            JOIN `tabPick List` pl ON pli.parent = pl.name
            WHERE pli.sales_order = %s AND pli.item_code = %s AND pl.docstatus = 0
        """, (sales_order, item_code), as_dict=True)
        picked_draft = picked_draft_query[0].get('total', 0) if picked_draft_query else 0
        
        qty_awaiting_pick = max(0, so_item['pending_qty'] - picked_submitted - picked_draft)
        
        if qty_awaiting_pick <= 0.001: 
            continue
        
        physical_stock = flt(stock_info.get(item_code, 0))
        in_production_qty = flt(in_production_fg_map.get(item_code, 0))

        so_item.update({
            'picked_submitted': picked_submitted,
            'picked_draft': picked_draft,
            'qty_awaiting_pick': qty_awaiting_pick,
            'available_fg_qty': physical_stock + in_production_qty
        })

        raw_materials = []
        for bom_item in all_bom_items.get(so_item['bom'], []):
            rm_code = bom_item['item_code']
            raw_materials.append({
                "item_code": rm_code,
                "item_name": bom_item['item_name'],
                "uom": bom_item['stock_uom'],
                "base_stock_qty": flt(bom_item['stock_qty']),
                "available_qty": flt(stock_info.get(rm_code, 0)),
                "unallocated_ordered_qty": flt(unallocated_ordered_map.get(rm_code, 0)),
                "ordered_for_this_so": flt(so_rm_ordered_map.get((sales_order, rm_code), 0)),
                "existing_pos": ', '.join(existing_pos_map.get(rm_code, []))
            })
        
        so_item["raw_materials"] = raw_materials
        pending_sos.append(so_item)
    
    return {"sales_orders": pending_sos}
@frappe.whitelist()
def calculate_raw_materials_from_selected_sos(selected_sos):
    """
    Calculate consolidated raw materials required from selected Sales Orders and their fulfill quantities.
    Returns a list of dicts with consolidated RM data: item_code, item_name, uom, required_qty, sales_orders, customers.
    NEW: Include material_requests aggregated from linked MRs for each RM across selected SOs.
    """
    selected_sos = json.loads(selected_sos)
    if not selected_sos:
        return []
    # Dictionary to consolidate raw materials: key=item_code, value=dict with sums and lists
    rm_consolidated = {}
   
    for so_data in selected_sos:
        sales_order = so_data.get('sales_order')
        item_code = so_data.get('item_code')
        bom = so_data.get('bom')
        qty_to_fulfill = flt(so_data.get('qty_to_fulfill', 0))
       
        if qty_to_fulfill <= 0 or not bom:
            continue
       
        # Get customer from SO
        customer = frappe.db.get_value("Sales Order", sales_order, "customer")
       
        # Get BOM items
        bom_items = frappe.get_all(
            "BOM Item",
            filters={"parent": bom},
            fields=["item_code", "item_name", "stock_uom", "stock_qty"],
            order_by="idx"
        )
       
        # Explode BOM for this qty
        for bom_item in bom_items:
            rm_item_code = bom_item.item_code
            required_for_this = flt(bom_item.stock_qty) * qty_to_fulfill
           
            if rm_item_code not in rm_consolidated:
                rm_consolidated[rm_item_code] = {
                    'item_code': rm_item_code,
                    'item_name': bom_item.item_name,
                    'uom': bom_item.stock_uom,
                    'required_qty': 0,
                    'sales_orders': [],
                    'customers': [],
                    'material_requests': []
                }
           
            cons = rm_consolidated[rm_item_code]
            cons['required_qty'] += required_for_this
           
            # Add SO if not already
            if sales_order not in cons['sales_orders']:
                cons['sales_orders'].append(sales_order)
           
            # Add customer if not already
            if customer and customer not in cons['customers']:
                cons['customers'].append(customer)
           
            # NEW: Aggregate MR refs for this RM from this SO
            material_requests = frappe.db.sql("""
                SELECT GROUP_CONCAT(DISTINCT mri.parent SEPARATOR ', ')
                FROM `tabMaterial Request Item` mri
                INNER JOIN `tabMaterial Request` mr ON mri.parent = mr.name
                WHERE mri.item_code = %s AND mri.reference_sales_order = %s AND mr.docstatus = 1 AND mr.status != 'Stopped'
            """, (rm_item_code, sales_order))
            mr_list = material_requests[0][0].split(', ') if material_requests and material_requests[0][0] else []
            for mr in mr_list:
                if mr and mr not in cons['material_requests']:
                    cons['material_requests'].append(mr)
   
    # Convert to list and format strings
    result = []
    for code, data in rm_consolidated.items():
        result.append({
            'item_code': data['item_code'],
            'item_name': data['item_name'],
            'uom': data['uom'],
            'required_qty': data['required_qty'],
            'sales_orders': ', '.join(data['sales_orders']),
            'customers': ', '.join(data['customers']),
            'material_requests': ', '.join(data['material_requests'])
        })
   
    # Sort by required_qty descending
    result.sort(key=lambda x: x['required_qty'], reverse=True)
   
    return result

@frappe.whitelist()
def get_stock_for_calculated_raw_materials(raw_materials):
    import json
    from frappe.utils import flt
    import frappe
   
    raw_materials_list = json.loads(raw_materials)
    if not raw_materials_list:
        return []
    # Get the current default company
    company = frappe.defaults.get_user_default("Company") or frappe.get_doc("Global Defaults").default_company
   
    # Pre-fetch ALL stock info for the items to minimize DB hits (more performant)
    item_codes = [rm.get('item_code') for rm in raw_materials_list if rm.get('item_code')]
    if not item_codes:
        return raw_materials_list
       
    stock_info = {}
   
    # 1. Fetch current total physical stock and committed/reserved quantities across all relevant bins/warehouses
    # FIX: Joined with tabWarehouse to correctly filter by company, as tabBin does not have a company field.
    # Available: actual_qty - reserved_qty (uncommitted warehouse stock only)
    bin_data = frappe.db.sql("""
        SELECT
            b.item_code,
            SUM(b.actual_qty) as actual_qty,
            SUM(b.reserved_qty) as reserved_qty,
            SUM(b.projected_qty) as projected_qty
        FROM `tabBin` b
        JOIN `tabWarehouse` w ON b.warehouse = w.name
        WHERE
            b.item_code IN %s
            AND w.company = %s
        GROUP BY b.item_code
    """, (item_codes, company), as_dict=True)
    for row in bin_data:
        # available_qty: the amount that is uncommitted in actual stock (actual_qty - reserved_qty).
        row['uncommitted_stock'] = row['actual_qty'] - row['reserved_qty']
        stock_info[row['item_code']] = row
    # 2. Fetch already ordered qty from open POs (to subtract from procurement need)
    already_ordered_map = {}
   
    # SQL query for sum of (qty - received_qty) in submitted POs that are NOT 'Closed' or 'Cancelled'
    ordered_items = frappe.db.sql("""
        SELECT poi.item_code, SUM(poi.qty - COALESCE(poi.received_qty, 0)) AS already_ordered
        FROM `tabPurchase Order Item` poi
        INNER JOIN `tabPurchase Order` po ON poi.parent = po.name
        WHERE poi.item_code IN %s
            AND po.docstatus = 1
            AND po.status NOT IN ('Closed', 'Cancelled')
            AND po.company = %s /* Filtering POs by the context company */
        GROUP BY poi.item_code
    """, (item_codes, company), as_dict=True)
    for row in ordered_items:
        already_ordered_map[row['item_code']] = flt(row['already_ordered'])
   
   
    # 3. Fetch existing PO names (similarly filtering by company)
    existing_pos_data = frappe.db.sql("""
        SELECT po.name, po.supplier, poi.item_code
        FROM `tabPurchase Order Item` poi
        INNER JOIN `tabPurchase Order` po ON poi.parent = po.name
        WHERE poi.item_code IN %s
            AND po.docstatus = 1
            AND po.status NOT IN ('Closed', 'Cancelled')
            AND po.company = %s /* Filtering POs by the context company */
        ORDER BY po.creation DESC
    """, (item_codes, company), as_dict=True)
   
    existing_pos_map = {}
    for pos in existing_pos_data:
        key = pos['item_code']
        # Concatenate PO name and supplier for client side display
        po_link_text = f"{pos['name']} ({pos['supplier'] or ''})"
        existing_pos_map.setdefault(key, []).append(po_link_text)
    # 4. Enrich raw materials list
    final_materials = []
    for rm in raw_materials_list:
        item_code = rm.get('item_code')
        info = stock_info.get(item_code, {'uncommitted_stock': 0})
       
        # New Stock values based on conservative (Actual - Reserved) method:
        rm['available_qty'] = flt(info.get('uncommitted_stock', 0))
        rm['already_ordered_qty'] = flt(already_ordered_map.get(item_code, 0))
        # FIX CALCULATION: max(0, Required - Uncommitted Stock - Already Ordered/Unreceived PO)
        required = flt(rm.get('required_qty', 0))
        rm['qty_to_purchase'] = max(0, required - rm['available_qty'] - rm['already_ordered_qty'])
        # Set existing PO string (not used in merged dialog, but retained)
        rm['existing_pos'] = ', '.join(existing_pos_map.get(item_code, []))
       
        final_materials.append(rm)
    # Sort by qty_to_purchase descending for prioritization
    final_materials.sort(key=lambda x: x.get('qty_to_purchase', 0), reverse=True)
   
    return final_materials

# NEW: Server method to create MR with SO references (call this in secondary action if needed, or extend create_material_request_for_shortage)
@frappe.whitelist()
def create_material_request_with_so_references(items_data, selected_sos):
    """
    Create MR for raw materials with reference_sales_order set in MR Items.
    items_data: list of RM needing MR
    selected_sos: list of selected SOs for reference linking.
    """
    # Logic to create MR: aggregate items, set reference_sales_order = ', '.join(selected SO names) for traceability.
    # Implementation similar to existing create_material_request_for_shortage, but add:
    # In MR Item: frappe.db.set_value("Material Request Item", child.name, "reference_sales_order", ', '.join([so['sales_order'] for so in selected_sos]))
    # Return MR name.
    pass  # Placeholder - extend as per existing MR creation logic

import frappe
import json
from frappe.utils import flt

@frappe.whitelist()
def get_unified_procurement_data():
    """
    Fetches:
    1. Pending Sales Orders (Master).
    2. Exploded BOM Items for those SOs (Detail).
    3. Current Stock Levels for those BOM Items (Stock).
    4. Existing Open PO logic.
    """
    company = frappe.defaults.get_user_default("Company") or frappe.get_doc("Global Defaults").default_company
    
    # 1. Get Pending Sales Orders
    pending_sos = frappe.db.sql("""
        SELECT 
            si.parent as sales_order, si.item_code, si.item_name, si.qty,
            COALESCE(si.delivered_qty, 0) as delivered_qty,
            so.customer, si.bom_no
        FROM `tabSales Order Item` si
        INNER JOIN `tabSales Order` so ON si.parent = so.name
        WHERE so.docstatus = 1 AND so.status NOT IN ('Closed', 'Cancelled')
            AND (si.qty - COALESCE(si.delivered_qty, 0)) > 0
        ORDER BY so.transaction_date DESC
    """, as_dict=1)

    # List of distinct FG items and SOs to process
    fg_list = []
    for row in pending_sos:
        # Picked Logic (Simplified for speed: Check Pick List Item)
        picked = frappe.db.sql("""
            SELECT COALESCE(SUM(picked_qty), 0) FROM `tabPick List Item` 
            WHERE sales_order=%s AND item_code=%s AND docstatus=1
        """, (row.sales_order, row.item_code))[0][0]
        
        balance_qty = max(0, flt(row.qty) - flt(row.delivered_qty) - flt(picked))
        
        if balance_qty > 0:
            # Find BOM
            if not row.bom_no:
                row.bom_no = frappe.db.get_value("BOM", {"item": row.item_code, "is_default": 1}, "name")

            if row.bom_no:
                row.balance_qty = balance_qty
                fg_list.append(row)

    if not fg_list:
        return {"sales_orders": [], "bom_map": {}, "stock_map": {}}

    # 2. Build BOM Map (Unique BOMs)
    unique_boms = set([x.bom_no for x in fg_list])
    bom_map = {} # Key: BOM Name, Value: List of Items
    all_rm_codes = set()

    for bom in unique_boms:
        items = frappe.get_all("BOM Item", filters={"parent": bom}, 
                               fields=["item_code", "item_name", "stock_uom", "stock_qty"])
        bom_map[bom] = items
        for i in items:
            all_rm_codes.add(i.item_code)

    # 3. Get Stock & Open POs for RMs
    stock_map = {}
    if all_rm_codes:
        # Real Available = Actual - Reserved (per Company ideally via Warehouse)
        bin_data = frappe.db.sql("""
            SELECT b.item_code, 
                   SUM(b.actual_qty) as total_actual, 
                   SUM(b.reserved_qty) as total_reserved 
            FROM `tabBin` b 
            JOIN `tabWarehouse` w ON b.warehouse = w.name
            WHERE b.item_code IN %s AND w.company = %s
            GROUP BY b.item_code
        """, (list(all_rm_codes), company), as_dict=1)

        # Open POs (Ordered but not Received)
        open_po_data = frappe.db.sql("""
            SELECT poi.item_code, SUM(poi.qty - COALESCE(poi.received_qty,0)) as on_order
            FROM `tabPurchase Order Item` poi
            JOIN `tabPurchase Order` po ON poi.parent = po.name
            WHERE poi.item_code IN %s AND po.docstatus=1 AND po.status NOT IN ('Closed','Cancelled')
            GROUP BY poi.item_code
        """, (list(all_rm_codes),), as_dict=1)

        # Initialize Map
        for c in all_rm_codes:
            stock_map[c] = {"actual": 0, "reserved": 0, "available": 0, "on_order": 0}
        
        for b in bin_data:
            stock_map[b.item_code]["actual"] = flt(b.total_actual)
            stock_map[b.item_code]["reserved"] = flt(b.total_reserved)
            stock_map[b.item_code]["available"] = flt(b.total_actual) - flt(b.total_reserved)
        
        for p in open_po_data:
             stock_map[p.item_code]["on_order"] = flt(p.on_order)

    return {
        "sales_orders": fg_list,
        "bom_map": bom_map, # { bom_id: [ {item_code, qty...} ] }
        "stock_map": stock_map # { item_code: { available: 10, on_order: 5 } }
    }


# The validation function is updated with the exact same logic for consistency.
@frappe.whitelist()
def validate_and_get_items_for_po(selected_items, is_subcontracted=False):
    selected_items = frappe.parse_json(selected_items)
    is_subcontracted = cint(is_subcontracted)
    item_code_field = 'fg_item' if is_subcontracted else 'item_code'
    
    valid_items = []
    rejected_items = []
    
    for item in selected_items:
        # pendingQty is the Quantity to Purchase/Manufacture as entered by the user
        qty_to_add = item.get('pendingQty', 0)

        # Get original SO details.
        so_item_details = frappe.db.get_value("Sales Order Item", 
            {'parent': item.get('salesOrder'), 'item_code': item.get('itemCode')}, 
            ['qty', 'delivered_qty'], 
            as_dict=True
        )
        if not so_item_details:
            rejected_items.append({"sales_order": item.get('salesOrder'), "item_name": item.get('itemName'), "reason": "Sales Order Item not found."})
            continue

        # 1. Calculate quantity already on other Purchase Orders.
        ordered_on_pos_raw = frappe.db.sql("""
            SELECT SUM(poi.qty) FROM `tabPurchase Order Item` AS poi
            JOIN `tabPurchase Order` AS po ON po.name = poi.parent
            WHERE po.docstatus = 1 AND poi.sales_order = %(sales_order)s AND poi.{field} = %(item_code)s
        """.format(field=item_code_field), {'sales_order': item.get('salesOrder'),'item_code': item.get('itemCode')})
        ordered_on_pos = (ordered_on_pos_raw[0][0] or 0) if ordered_on_pos_raw else 0

        # 2. FIXED: Calculate the quantity reserved via Pick Lists for this Sales Order.
        reserved_via_pick_list = _get_pick_list_reserved_qty(item.get('salesOrder'), item.get('itemCode'))
        
        # 3. The true maximum allowable quantity for a new PO.
        max_allowable_qty = so_item_details.qty - so_item_details.delivered_qty - ordered_on_pos - reserved_via_pick_list
        
        # The Core Validation.
        if qty_to_add > (max_allowable_qty + 0.001) or max_allowable_qty <= 0:
            # We reject if quantity exceeds the max, or if max is effectively 0
             rejected_items.append({
                "sales_order": item.get('salesOrder'),
                "item_name": item.get('itemName'),
                "reason": f"Cannot add {qty_to_add} units. {max_allowable_qty:.2f} pending procurement."
            })
        else:
            # Item is valid, add it to the list.
            item_details_data = {}
            if is_subcontracted:
                # print("is_subcontracted",is_subcontracted)
                # print("item",item)
                # print("qty_to_add",qty_to_add)
                # print("max_allowable_qty",max_allowable_qty)
                # print("so_item_details",so_item_details)
                # print("ordered_on_pos",ordered_on_pos)
                # print("reserved_via_pick_list",reserved_via_pick_list)
                service_item_code = "Order Charges" # Placeholder for service item logic
                
                # Fetch details for the Service Item
                item_details_data = get_item_details_for_po(service_item_code) or {}
                
                # Set Purchase Order Item standard fields (The Service Item):
                item_details_data['item_code'] = service_item_code
                
                # ----------------- QTY is SYNCHRONIZED WITH fg_item_qty -----------------
                # Service Item Qty
                item_details_data['qty'] = qty_to_add 

                # Set Subcontracting specific fields:
                # fg_item is set to BOM ID per previous request
                item_details_data['fg_item'] = item.get('itemCode')           
                # Finished Good QTY is set to user input Qty
                item_details_data['fg_item_qty'] = qty_to_add            
                # -----------------------------------------------------------------------

                item_details_data['sales_order'] = item.get('salesOrder') 
                item_details_data['bom'] = item.get('bom')                

            
            else:
                # Standard procurement (remains unchanged)
                item_details_data = get_item_details_for_po(item.get('itemCode')) or {}
                
                item_details_data['item_code'] = item.get('itemCode')
                item_details_data['qty'] = item.get('pendingQty')
                item_details_data['sales_order'] = item.get('salesOrder')
                
            valid_items.append(item_details_data)

    return {
        "valid_items": valid_items,
        "rejected_items": rejected_items
    }
# --- HELPER FUNCTIONS (No changes below) ---

# def get_stock_reservations_other(sales_order, item_code):
#     if not sales_order or not item_code: return []
#     return frappe.db.get_all("Stock Reservation Entry", filters={"voucher_no": sales_order, "item_code": item_code, "docstatus": 1}, fields=["name", "reserved_qty"])

# def _get_bom_stock_details(bom_name, required_fg_qty):
#     if not bom_name or not required_fg_qty: return []
#     bom_items = frappe.db.get_all("BOM Item", filters={"parent": bom_name}, fields=["item_code", "item_name", "qty", "stock_uom"])
#     results = []
#     for item in bom_items:
#         required_qty = item.qty * required_fg_qty
#         stock_data = frappe.db.sql("SELECT SUM(actual_qty), SUM(reserved_qty) FROM `tabBin` WHERE item_code = %s", (item.item_code), as_list=True)
#         actual_qty = (stock_data[0][0] or 0)
#         reserved_qty = (stock_data[0][1] or 0)
#         results.append({ "item_code": item.item_code, "item_name": item.item_name, "required_qty": required_qty, "actual_qty": actual_qty, "reserved_qty": reserved_qty, "available_qty": actual_qty - reserved_qty, "stock_uom": item.stock_uom })
#     return results


def _get_pick_list_reserved_qty(sales_order_name, item_code):
    """
    Calculates the quantity already covered by Pick Lists (Draft/Submitted & Undelivered)
    for a specific Sales Order Item.
    """
    if not sales_order_name or not item_code:
        return 0

    # 1. Sum up Draft quantity for this SO
    draft_qty = frappe.db.sql("""
        SELECT SUM(pli.qty) 
        FROM `tabPick List Item` pli 
        JOIN `tabPick List` pl ON pl.name = pli.parent
        WHERE pli.sales_order = %(so_name)s 
          AND pli.item_code = %(item_code)s 
          AND pl.docstatus = 0
    """, {"so_name": sales_order_name, "item_code": item_code})
    draft_qty = flt(draft_qty[0][0]) if draft_qty and draft_qty[0] else 0

    # 2. Sum up Submitted & Undelivered quantity (100% - per_delivered)
    submitted_undelivered_qty = frappe.db.sql("""
        SELECT SUM(
            pli.picked_qty * (100 - IFNULL(pl.per_delivered, 0)) / 100
        )
        FROM `tabPick List Item` pli 
        JOIN `tabPick List` pl ON pl.name = pli.parent
        WHERE pli.sales_order = %(so_name)s 
          AND pli.item_code = %(item_code)s 
          AND pl.docstatus = 1
          AND pl.status != 'Completed'
    """, {"so_name": sales_order_name, "item_code": item_code})
    submitted_undelivered_qty = flt(submitted_undelivered_qty[0][0]) if submitted_undelivered_qty and submitted_undelivered_qty[0] else 0

    return draft_qty + submitted_undelivered_qty



from frappe.utils import nowdate

@frappe.whitelist()
# @frappe.db.transaction
def create_material_request_for_shortage(purchase_order_name):
    """
    Creates a Material Request of type 'Purchase' for raw materials that have a stock shortfall
    for a given subcontracting Purchase Order.
    """
    po = frappe.get_doc("Purchase Order", purchase_order_name)

    # Get the list of all required materials and their availability
    all_materials = get_required_raw_materials_for_po(purchase_order_name)

    # Filter for only the materials with a shortage
    shortage_materials = [
        item for item in all_materials if flt(item.get("available_qty")) < flt(item.get("required_qty"))
    ]

    if not shortage_materials:
        frappe.msgprint(_("No material shortage found. Material Request not created."))
        return None

    # Create the Material Request document
    mr = frappe.new_doc("Material Request")
    mr.material_request_type = "Purchase"
    mr.company = po.company
    mr.schedule_date = nowdate() # Or set based on your lead times
    # Optional: Set a warehouse where the material is required
    mr.set_warehouse = frappe.get_cached_value('Company', po.company, 'default_inventory_wh')

    # Add items that are short to the Material Request
    for item in shortage_materials:
        required_qty = flt(item.get("required_qty"))
        available_qty = flt(item.get("available_qty"))
        shortage_qty = required_qty - available_qty

        if shortage_qty > 0:
            mr.append("items", {
                "item_code": item.get("item_code"),
                "qty": shortage_qty,
                "uom": item.get("uom"),
                "warehouse": mr.set_warehouse,
                # Unambiguous here: this request exists to cover a BOM
                # shortage for a subcontract PO. Set explicitly because these
                # rows carry no sales_order, so set_procurement_purpose has
                # nothing to infer from.
                "custom_procurement_purpose": "Raw Material"
                # Add a reference back to the original PO
                # You might need a custom field in 'Material Request Item' for this.
                # 'custom_purchase_order_ref': po.name 
            })

    if not mr.items:
        frappe.msgprint(_("Calculated shortage quantity is zero. Material Request not created."))
        return None

    try:
        mr.insert(ignore_permissions=True)
        mr.submit()
        po.add_comment("Comment", _("Created Material Request for shortage: {0}").format(mr.name))
        return { "mr_name": mr.name }
    except Exception as e:
        frappe.log_error(frappe.get_traceback(), "Material Request Creation Failed")
        frappe.throw(_("Failed to create Material Request: {0}").format(e))


# --- NEW FUNCTION TO GET REQUIRED MATERIALS ---
@frappe.whitelist()
def get_required_raw_materials_for_po(purchase_order_name):
    """
    Aggregates all required raw materials for a subcontracting Purchase Order.
    Fetches FG Items from PO, finds their default BOMs, and calculates total RM requirements.
    """
    po = frappe.get_doc("Purchase Order", purchase_order_name)
    if not po.is_subcontracted:
        frappe.throw(_("This action is only available for Subcontracting Purchase Orders."))

    # Aggregate required FG quantities from the PO
    fg_requirements = defaultdict(float)
    for item in po.items:
        if item.fg_item and item.fg_item_qty > 0:
            fg_requirements[item.fg_item] += flt(item.fg_item_qty)
    
    if not fg_requirements:
        return []

    # Aggregate raw material requirements based on the BOM of each FG
    rm_requirements = defaultdict(float)
    for fg_item_code, total_fg_qty in fg_requirements.items():
        # Get the default BOM for the finished good
        default_bom = frappe.db.get_value("Item", fg_item_code, "default_bom")
        if not default_bom:
            frappe.throw(_("Please set a default BOM for Finished Good: {0}").format(fg_item_code))
        
        # Get BOM items (raw materials)
        bom_items = frappe.get_all("BOM Item", filters={"parent": default_bom}, fields=["item_code", "qty"])
        for bom_item in bom_items:
            required_qty = flt(bom_item.qty) * flt(total_fg_qty)
            rm_requirements[bom_item.item_code] += required_qty
            
    # Get stock levels for each required raw material
    results = []
    for rm_code, req_qty in rm_requirements.items():
        item_details = frappe.db.get_value("Item", rm_code, ["item_name", "stock_uom"], as_dict=1)
        
        # Get available quantity from Bin
        # Get available quantity from Bin
        stock_data = frappe.db.sql("""
            SELECT SUM(actual_qty), SUM(reserved_qty)
            FROM `tabBin` WHERE item_code = %s
        """, (rm_code), as_list=True)

        actual_qty = flt(stock_data[0][0])
        reserved_qty = flt(stock_data[0][1])

        # Prevent negative available qty
        available_qty = max(actual_qty - reserved_qty, 0)

        # print(f"DEBUG: RM {rm_code} - Actual: {actual_qty}, Reserved: {reserved_qty}, Available: {available_qty}")
        results.append({
            "item_code": rm_code,
            "item_name": item_details.item_name,
            "uom": item_details.stock_uom,
            "required_qty": req_qty,
            "available_qty": actual_qty
        })
        
    return sorted(results, key=lambda x: x['item_name'])


@frappe.whitelist()
def check_for_existing_subcontracting_order(purchase_order_name):
    """
    Checks if a non-cancelled Subcontracting Order already exists for the given Purchase Order.
    Returns True if an active SCO exists, False otherwise.
    """
    exists = frappe.db.exists(
        "Subcontracting Order",
        {
            "purchase_order": purchase_order_name,
            "docstatus": ["!=", 2]  # Checks for Submitted (1) or Draft (0)
        }
    )
    return bool(exists)





from erpnext.subcontracting.doctype.subcontracting_order.subcontracting_order import make_subcontracting_receipt
from erpnext.subcontracting.doctype.subcontracting_receipt.subcontracting_receipt import make_purchase_receipt as make_purchase_receipt_from_scr
from erpnext.stock.doctype.purchase_receipt.purchase_receipt import make_purchase_invoice



@frappe.whitelist()
def get_linked_subcontracting_docs(purchase_order_name):
    """
    Finds all subcontracting documents linked to a Purchase Order and returns
    a dictionary of lists, where each item in the list is a dictionary of details.
    This version ensures that each document appears only once.
    """
    docs = {"sco": [], "ste": [], "scr": [], "pr": [], "pi": []}

    # 1. Get unique Subcontracting Order (SCO) names first, then their details
    sco_names = frappe.db.get_all(
        "Subcontracting Order",
        filters={"purchase_order": purchase_order_name, "docstatus": 1},
        pluck="name",
        distinct=True
    )
    if sco_names:
        docs["sco"] = frappe.db.get_all(
            "Subcontracting Order",
            filters={"name": ["in", sco_names]},
            fields=["name", "transaction_date", "total", "status"],
        )

        # 2. Get unique Material Transfer (STE) names, then their details
        ste_names = frappe.db.get_all(
            "Stock Entry",
            filters={"subcontracting_order": ["in", sco_names], "docstatus": 1},
            pluck="name",
            distinct=True
        )
        if ste_names:
            docs["ste"] = frappe.db.get_all(
                "Stock Entry",
                filters={"name": ["in", ste_names]},
                fields=["name", "posting_date", "stock_entry_type"],
            )

        # 3. Get unique Subcontracting Receipt (SCR) names, then their details
        scr_names = frappe.db.get_all(
            "Subcontracting Receipt",
            filters={"subcontracting_order": ["in", sco_names], "docstatus": 1},
            pluck="name",
            distinct=True
        )
        if scr_names:
            docs["scr"] = frappe.db.get_all(
                "Subcontracting Receipt",
                filters={"name": ["in", scr_names]},
                fields=["name", "posting_date", "status"],
            )

    # 4. Get unique Purchase Receipt (PR) names, then their details
    pr_names = frappe.db.get_all(
        "Purchase Receipt Item", filters={"purchase_order": purchase_order_name},
        pluck="parent", distinct=True
    )
    if pr_names:
        pr_names = frappe.db.get_all(
            "Purchase Receipt", filters={"name": ["in", pr_names], "docstatus": 1},
            pluck="name", distinct=True
        )
        if pr_names:
            docs["pr"] = frappe.db.get_all(
                "Purchase Receipt",
                filters={"name": ["in", pr_names]},
                fields=["name", "posting_date", "rounded_total", "status"],
            )

    # 5. Get unique Purchase Invoice (PI) names, then their details
    pi_names = frappe.db.get_all(
        "Purchase Invoice Item", filters={"purchase_order": purchase_order_name},
        pluck="parent", distinct=True
    )
    if pi_names:
        pi_names = frappe.db.get_all(
            "Purchase Invoice", filters={"name": ["in", pi_names], "docstatus": 1},
            pluck="name", distinct=True
        )
        if pi_names:
            docs["pi"] = frappe.db.get_all(
                "Purchase Invoice",
                filters={"name": ["in", pi_names]},
                fields=["name", "posting_date", "rounded_total", "due_date", "status"],
            )

    return docs




@frappe.whitelist()
def get_pending_so_with_raw_materials(selected_so_items_json=None): # MODIFIED: Added selected_so_items_json argument
    """
    Fetches, aggregates, and validates raw materials required for pending sales order items.
    Now filters based on selected_so_items_json if provided.
    """
    
    # NEW: Handle filtering based on selected SO items if provided
    selected_so_items = []
    if selected_so_items_json:
        import json
        selected_so_items = json.loads(selected_so_items_json)
        # Create a map for quick lookup: { (so_name, item_code): {pending_qty, bom} }
        selected_map = { 
            (item["sales_order"], item["item_code"]): {
                "pending_qty": flt(item["pending_qty"]),
                "bom": item.get("bom")
            }
            for item in selected_so_items 
        }
        so_names = list(set(item["sales_order"] for item in selected_so_items))
    
    aggregated_materials = defaultdict(lambda: {
        "required_qty": 0,
        "sales_orders": set(),
        "customers": set(),
    })

    # Get submitted Sales Orders that are not yet completed
    so_filters = {"status": ["not in", ["Completed", "Closed", "Cancelled"]], "docstatus": 1}
    if selected_so_items_json:
        so_filters["name"] = ["in", so_names] # Filter by selected SOs

    pending_sales_orders = frappe.get_all("Sales Order",
        filters=so_filters,
        fields=["name", "customer"]
    )
    if not pending_sales_orders:
        return []

    so_customer_map = {so.name: so.customer for so in pending_sales_orders}
    
    # Get Sales Order Items that are not fully delivered
    so_item_filters = {
        "parent": ["in", list(so_customer_map.keys())],
        "qty": [">", 0]
    }

    sales_order_items = frappe.get_all("Sales Order Item",
        filters=so_item_filters,
        fields=["parent", "item_code", "item_name", "qty", "delivered_qty", "bom_no"]
    )
    
    # NEW: Filter sales_order_items to only include selected ones if selected_map exists
    if selected_so_items_json:
        sales_order_items = [
            item for item in sales_order_items 
            if (item.parent, item.item_code) in selected_map
        ]
        
    if not sales_order_items:
        return []

    # Pre-fetch default BOMs to reduce DB calls
    fg_item_codes = list(set(item.item_code for item in sales_order_items))
    default_bom_map = {
        item.name: item.default_bom 
        for item in frappe.get_all("Item", filters={"name": ["in", fg_item_codes]}, fields=["name", "default_bom"]) 
        if item.default_bom
    }
    
    # Collect all BOMs we need to check
    boms_to_check = list(set(
        item.bom_no or default_bom_map.get(item.item_code)
        for item in sales_order_items
        if item.bom_no or default_bom_map.get(item.item_code)
    ))
    
    # Pre-fetch all BOM materials in a single query for efficiency
    bom_item_map = get_bom_materials_map(boms_to_check)

    # Process each sales order item and aggregate its raw materials
    for item in sales_order_items:
        # Determine the quantity for calculation and the correct BOM
        if selected_so_items_json:
            # If selected, use the pending_qty from the client selection
            selected_item_info = selected_map.get((item.parent, item.item_code))
            pending_fg_qty = selected_item_info["pending_qty"]
            # Use the BOM from selection (if set) or fall back to item.bom_no / default_bom
            bom_name = selected_item_info["bom"] or item.bom_no or default_bom_map.get(item.item_code)
        else:
            # Original flow: calculate pending_qty from the item document
            pending_fg_qty = flt(item.qty) - flt(item.delivered_qty)
            bom_name = item.bom_no or default_bom_map.get(item.item_code)

        if not bom_name:
            continue
            
        if pending_fg_qty <= 0:
            continue

        for material in bom_item_map.get(bom_name, []):
            required_qty = flt(material.qty_per_unit) * pending_fg_qty
            if required_qty <= 0:
                continue

            agg_data = aggregated_materials[material.item_code]

            if "item_name" not in agg_data: # Set static data on first encounter
                agg_data["item_name"] = material.item_name
                agg_data["uom"] = material.uom
            
            agg_data["required_qty"] += required_qty
            agg_data["sales_orders"].add(item.parent)
            agg_data["customers"].add(so_customer_map.get(item.parent))
    
    if not aggregated_materials:
        return []

    # --- NEW: Check for quantities in open Purchase Orders ---
    all_raw_material_codes = list(aggregated_materials.keys())
    stock_levels = get_stock_levels(all_raw_material_codes)
    open_po_data = get_open_po_quantities(all_raw_material_codes)

    # Final formatting of the response list
    final_list = []
    for item_code, data in aggregated_materials.items():
        available_qty = stock_levels.get(item_code, 0.0)
        already_ordered = open_po_data.get(item_code, {}).get("total_ordered", 0.0)
        po_details = open_po_data.get(item_code, {}).get("po_details", [])

        # The core calculation: Required - Available - Already Ordered
        qty_to_purchase = max(0, flt(data["required_qty"]) - flt(available_qty) - flt(already_ordered))
        
        final_list.append({
            "item_code": item_code,
            "item_name": data["item_name"],
            "uom": data["uom"],
            "required_qty": round(data["required_qty"], 2),
            "available_qty": available_qty,
            # NEW fields to be sent to the client
            "already_ordered_qty": round(already_ordered, 2), 
            "existing_pos": ", ".join(po_details), 
            "qty_to_purchase": round(qty_to_purchase, 2),
            "sales_orders": ", ".join(sorted(list(data["sales_orders"]))),
            "customers": ", ".join(sorted(list(filter(None, data["customers"]))))
        })
    
    return sorted(final_list, key=lambda x: x['item_name'])

# --- HELPER FUNCTIONS ---

def get_bom_materials_map(bom_names):
    """Fetches all BOM items and returns them mapped by parent BOM name."""
    if not bom_names:
        return {}
    bom_items = frappe.get_all("BOM Item",
        filters={"parent": ["in", bom_names]},
        fields=["parent", "item_code", "item_name", "qty as qty_per_unit", "uom"]
    )
    bom_map = defaultdict(list)
    for item in bom_items:
        bom_map[item.parent].append(item)
    return bom_map

def get_stock_levels(item_codes):
    """Fetch total actual quantity for a list of items."""
    if not item_codes:
        return {}
    stock_data = frappe.get_all("Bin",
        filters={"item_code": ["in", item_codes]},
        fields=["item_code", "actual_qty"]
    )
    stock_dict = defaultdict(float)
    for entry in stock_data:
        stock_dict[entry.item_code] += flt(entry.actual_qty)
    return stock_dict

def get_open_po_quantities(item_codes):
    """
    For a list of item codes, finds the total pending quantity 
    in submitted, non-received Purchase Orders.
    """
    if not item_codes:
        return {}

    open_po_items = frappe.db.sql("""
        SELECT
            poi.item_code,
            poi.parent, -- PO Name
            (poi.qty - poi.received_qty) as pending_qty,
            po.supplier
        FROM
            `tabPurchase Order Item` as poi
        JOIN
            `tabPurchase Order` as po ON poi.parent = po.name
        WHERE
            poi.item_code IN %(item_codes)s
            AND po.docstatus = 1
            AND po.per_received < 100
    """, {"item_codes": item_codes}, as_dict=1)

    po_data = defaultdict(lambda: {"total_ordered": 0, "po_details": set()})
    for item in open_po_items:
        if item.pending_qty > 0.001:
            po_data[item.item_code]["total_ordered"] += item.pending_qty
            # Add both PO name and Supplier for better context
            po_data[item.item_code]["po_details"].add(f"{item.parent} ({item.supplier or 'N/A'})")
    
    for item_code in po_data:
        po_data[item_code]["po_details"] = sorted(list(po_data[item_code]["po_details"]))
        
    return po_data
















################# delivery note#####################




import frappe
from frappe import _

@frappe.whitelist()
def get_eligible_pick_lists_for_so(sales_order):
    """
    Retrieves all Pick Lists linked to a Sales Order that are submitted 
    and have an unfulfilled quantity, using only Pick List Item fields.
    """
    
    # 1. Fetch relevant Pick Lists (Header Data - only non-quantity fields)
    pick_lists = frappe.get_all(
        'Pick List',
        filters={'sales_order': sales_order, 'docstatus': ('in', [0, 1])}, # Draft or Submitted
        # IMPORTANT: Remove 'picked_qty' and 'delivered_qty' from the header query!
        fields=['name', 'docstatus'], 
        order_by='docstatus desc, name desc',
        as_list=0
    )

    eligible_pick_lists = []

    for pl_header in pick_lists:
        pl_name = pl_header.get('name')
        
        # 2. Fetch Pick List Items and all necessary quantities
        pl_items = frappe.get_all(
            'Pick List Item',
            filters={
                'parent': pl_name,
                # Filter only by status (docstatus on the Pick List) if not delivered 
                # Docstatus is handled by the parent loop for visibility.
                'qty': ['>', 'delivered_qty'] # Crucially, filter for QTY > delivered_qty (still pending)
            },
            fields=[
                'name', 'item_code', 'item_name', 'warehouse', 
                'qty as picked_qty',           # Qty column in PL Item holds the quantity to be picked/reserved
                'delivered_qty', 
                'uom', 
                'parent as pick_list_name', 
                'parenttype', 
                'docstatus as pl_item_docstatus', # This field doesn't exist but serves as a reminder to link if it did
                'sales_order_item'               # The SO child row name
            ],
            as_list=0
        )
        
        pl_header['items'] = []
        pl_header['total_picked_qty'] = 0.0 # Renamed for clarity vs. header fields
        pl_header['total_delivered_qty'] = 0.0
        pl_header['total_pending_qty'] = 0.0
        
        has_submitted_pending = False
        
        for pl_item in pl_items:
            pl_item_picked_qty = pl_item['picked_qty'] or 0.0
            pl_item_delivered_qty = pl_item['delivered_qty'] or 0.0
            
            pl_item['pending_qty'] = pl_item_picked_qty - pl_item_delivered_qty
            
            # NOTE: We can't query parent docstatus inside a child query easily. 
            # We rely on the parent docstatus fetched in step 1: pl_header['docstatus']

            # If it's a Submitted PL (docstatus = 1) and there's a quantity pending
            if pl_header['docstatus'] == 1 and pl_item['pending_qty'] > 0: 
                 pl_header['items'].append(pl_item)
                 pl_header['total_picked_qty'] += pl_item_picked_qty
                 pl_header['total_delivered_qty'] += pl_item_delivered_qty
                 pl_header['total_pending_qty'] += pl_item['pending_qty']
                 has_submitted_pending = True
            
            # For Draft PLs (docstatus = 0), include the item for transparency 
            # but mark pending QTY as effectively 0 on the client side display/checkbox
            elif pl_header['docstatus'] == 0:
                 # NOTE: Client will filter these items if checkbox logic relies on total_pending_qty
                 pl_item['pending_qty'] = pl_item['picked_qty'] # Set to 'picked' for disabled list total visual
                 pl_header['items'].append(pl_item)
            # Cancelled PLs are automatically filtered out by 'qty > delivered_qty' check or header docstatus != 2


        # 3. Only keep the PL header if it is submitted and has at least one pending item.
        if has_submitted_pending:
            # Transfer aggregated totals back to top level for client consumption
            pl_header['picked_qty'] = pl_header.pop('total_picked_qty')
            pl_header['delivered_qty'] = pl_header.pop('total_delivered_qty')
            pl_header['pending_qty'] = pl_header.pop('total_pending_qty')
            
            eligible_pick_lists.append(pl_header)
            
    # 4. Fetch necessary header data for the Delivery Note
    # Assuming 'default_shipping_address' covers 'customer_address' in this version
    customer_data = frappe.db.get_value(
        "Sales Order", 
        sales_order, 
        ["customer_name",  "company", "currency", "conversion_rate",  "party_account_currency", "default_billing_address", "default_shipping_address"],
        as_dict=True
    )

    return {"pick_lists": eligible_pick_lists, "customer_data": customer_data}





    
# @frappe.whitelist(allow_guest=True)
# def biomentric_login(employee_code=None,employee_name=None, log_datetime=None,log_date=None, log_time=None, downloaded_at=None, device_sn=None,device_name=None,device_no=None):
#     import json

#     # ---------------------------------
#     # 1. Read JSON body (POST body)
#     # ---------------------------------
#     try:
#         body_data = json.loads(frappe.request.data) if frappe.request.data else {}
#     except:
#         body_data = {}

#     # ---------------------------------
#     # 2. Read Query String parameters
#     # ---------------------------------
#     query_data = {
#         "employee_code": employee_code,
#         "log_datetime": log_datetime,
#         "log_time": log_time,
#         "downloaded_at": downloaded_at,
#         "device_sn": device_sn
#     }

#     # ---------------------------------
#     # 3. Merge both sources
#     # Body has higher priority
#     # ---------------------------------
#     final_data = {**query_data, **body_data}

#     # Clean empty keys
#     final_data = {k: v for k, v in final_data.items() if v not in [None, "", "null"]}

#     # ---------------------------------
#     # 4. Log everything for debugging
#     # ---------------------------------
#     frappe.log_error(
#         title="Biometric Login Received",
#         message=frappe.as_json(final_data)
#     )

#     # ---------------------------------
#     # 5. Return back clean response
#     # ---------------------------------
#     return {
#         "status": "success",
#         "message": "Biometric data received",
#         "data": final_data
#     }


@frappe.whitelist(allow_guest=True)
def biomentric_login(employee_code=None, employee_name=None, log_datetime=None,
                     log_date=None, log_time=None, downloaded_at=None,
                     device_sn=None, device_name=None, device_no=None):
    import json
    import frappe
    from frappe.utils import now_datetime

    # -------------------------------
    # 1. Parse JSON Body
    # -------------------------------
    try:
        body_data = json.loads(frappe.request.data) if frappe.request.data else {}
    except Exception as e:
        frappe.log_error("Biometric Error - Invalid JSON", frappe.get_traceback())
        body_data = {}

    # -------------------------------
    # 2. Query Params
    # -------------------------------
    query_data = {
        "employee_code": employee_code,
        "log_datetime": log_datetime,
        "log_time": log_time,
        "downloaded_at": downloaded_at,
        "device_sn": device_sn,
        "device_no": device_no,
        "device_name": device_name,
    }

    # Merge body + query (body wins)
    final_data = {**query_data, **body_data}
    final_data = {k: v for k, v in final_data.items() if v not in [None, "", "null"]}

    frappe.log_error("Biometric Login Received", frappe.as_json(final_data))

    # =====================================================
    # NEGATIVE CASE 1: employee_code missing
    # =====================================================
    if not final_data.get("employee_code"):
        frappe.log_error(
            "Biometric Error - Missing Employee Code",
            frappe.as_json(final_data)
        )
        return {"status": "failed", "message": "Employee code missing"}

    # =====================================================
    # 3. Find Employee by attendance_device_id
    # =====================================================
    emp, status = frappe.db.get_value(
        "Employee",
        {"attendance_device_id": final_data.get("employee_code")},
        ["name", "status"],
        as_dict=False,
    ) or (None, None)

    # NEGATIVE CASE 2: No employee found
    if not emp:
        frappe.log_error(
            "Biometric Error - Employee Not Found",
            f"Employee Code: {final_data.get('employee_code')}"
        )
        return {"status": "failed", "message": "Employee not found"}

    # NEGATIVE CASE 3: Employee not Active
    if status != "Active":
        frappe.log_error(
            "Biometric Error - Employee Not Active",
            f"Employee: {emp}, Status: {status}"
        )
        return {"status": "failed", "message": "Employee is not active"}

    # =====================================================
    # 4. Determine Log Datetime
    # =====================================================
    log_dt = final_data.get("log_datetime") or now_datetime()

    # =====================================================
    # 5. Get Last Checkin → Determine IN/OUT
    # =====================================================
    last_log_type = frappe.db.get_value(
        "Employee Checkin",
        {"employee": emp},
        "log_type",
        order_by="time DESC"
    )

    new_log_type = "OUT" if last_log_type == "IN" else "IN"

    # =====================================================
    # 6. Create Employee Checkin
    # =====================================================
    try:
        checkin = frappe.get_doc({
            "doctype": "Employee Checkin",
            "employee": emp,
            "log_type": new_log_type,
            "time": log_dt,
            "device_id": final_data.get("device_no")
        })
        checkin.insert(ignore_permissions=True)
        frappe.db.commit()

        return {
            "status": "success",
            "message": f"Check-in created ({new_log_type})",
            "employee": emp,
            "log_type": new_log_type,
            "time": log_dt
        }

    except Exception as e:
        frappe.log_error(
            "Biometric Checkin Error - Insert Failed",
            frappe.get_traceback()
        )
        return {"status": "error", "message": "Failed to create check-in"}




import frappe
from frappe.utils import add_days, flt, getdate

def sales_order_before_insert(doc, method):
    """
    This runs BEFORE the ERPNext validation. 
    It wipes the 'Quotation' dates and replaces them with 'Sales Order' dates.
    """
    if doc.payment_terms_template:
        # 1. Fetch the template details manually
        template_terms = frappe.get_all(
            "Payment Terms Template Detail", 
            filters={"parent": doc.payment_terms_template},
            fields=["payment_term", "description", "invoice_portion", "credit_days", "discount_type", "discount"]
        )

        if not template_terms:
            return

        # 2. COMPLETELY CLEAR the table copied from the Quotation
        doc.set("payment_schedule", [])

        # 3. Re-calculate everything based on the Sales Order Date (doc.transaction_date)
        total_amount = flt(doc.grand_total)
        
        for term in template_terms:
            # Calculate new due date relative to the Sales Order
            new_due_date = add_days(doc.transaction_date, term.credit_days)
            
            # Calculate payment amount for this row
            amt = total_amount * (flt(term.invoice_portion) / 100.0)
            
            # Append the fresh row
            doc.append("payment_schedule", {
                "payment_term": term.payment_term,
                "description": term.description,
                "invoice_portion": term.invoice_portion,
                "credit_days": term.credit_days,
                "due_date": new_due_date,
                "payment_amount": amt,
                "base_payment_amount": amt * flt(doc.conversion_rate or 1),
                "discount_type": term.discount_type,
                "discount": term.discount
            })

        # 4. Rounding adjustment to make sure total matches exactly
        fix_rounding(doc)

def fix_rounding(doc):
    if not doc.payment_schedule:
        return
    scheduled_total = sum(flt(d.payment_amount) for d in doc.payment_schedule)
    diff = flt(doc.grand_total) - scheduled_total
    if diff != 0:
        doc.payment_schedule[-1].payment_amount += diff
        doc.payment_schedule[-1].base_payment_amount = doc.payment_schedule[-1].payment_amount * flt(doc.conversion_rate or 1)

import frappe
from frappe import _
import json
from frappe.utils import flt

@frappe.whitelist()
def get_job_work_dashboard_data(sales_order_name, supplier=None):
    sales_order = frappe.get_doc("Sales Order", sales_order_name)
    warehouse = sales_order.set_warehouse or "Finished Goods - D" 
    
    # 1. CONSOLIDATE SO ITEMS (Group by Item Code)
    # This prevents the same item from appearing twice if it was added in two SO rows
    so_items_consolidated = {}
    for item in sales_order.items:
        ic = item.item_code
        if ic not in so_items_consolidated:
            so_items_consolidated[ic] = {
                "item_code": ic,
                "item_name": item.item_name,
                "ordered_qty": 0.0
            }
        so_items_consolidated[ic]["ordered_qty"] += flt(item.qty)

    item_codes = list(so_items_consolidated.keys())
    
    # 2. Get Live Stock (Bin)
    stock_dict = {}
    if item_codes:
        stock_map = frappe.get_all("Bin", 
            filters={"item_code": ["in", item_codes], "warehouse": warehouse}, 
            fields=["item_code", "actual_qty"])
        stock_dict = {d.item_code: flt(d.actual_qty) for d in stock_map}

    # 3. Get History from EWOs
    sql_history = """
        SELECT child.item_code, child.pending_qty, child.received_qty, parent.full_piece_jobber
        FROM `tabEmbroidery Work Order Item` child
        INNER JOIN `tabEmbroidery Work Order` parent ON parent.name = child.parent
        WHERE parent.saels_order_id = %s
            AND parent.work_type = 'Full Piece Job Work'
            AND parent.docstatus = 1
    """
    history_logs = frappe.db.sql(sql_history, (sales_order_name), as_dict=True)

    history_tracking = {}
    for log in history_logs:
        ic = log.item_code
        if ic not in history_tracking:
            history_tracking[ic] = {"total_sent": 0.0, "total_received": 0.0, "total_pending": 0.0, "locations": []}
        
        # Historical metrics
        history_tracking[ic]["total_sent"] += (flt(log.pending_qty) + flt(log.received_qty))
        history_tracking[ic]["total_received"] += flt(log.received_qty)
        
        qty_pending = flt(log.pending_qty)
        if qty_pending > 0:
            history_tracking[ic]["total_pending"] += qty_pending
            j_name = frappe.db.get_value("Supplier", log.full_piece_jobber, "supplier_name") or log.full_piece_jobber
            
            existing_loc = next((l for l in history_tracking[ic]["locations"] if l['id'] == log.full_piece_jobber), None)
            if existing_loc:
                existing_loc['qty'] += qty_pending
            else:
                history_tracking[ic]["locations"].append({"id": log.full_piece_jobber, "name": j_name, "qty": qty_pending})

    # 4. Final Data Assembly (Unique Rows)
    result_data = []
    for ic, row in so_items_consolidated.items():
        hist = history_tracking.get(ic, {"total_sent": 0.0, "total_received": 0.0, "total_pending": 0.0, "locations": []})
        ordered_qty = row["ordered_qty"]
        stock_avail = stock_dict.get(ic, 0.0)
        
        # Status Logic
        can_still_send = max(0, ordered_qty - hist["total_sent"])
        
        status = "Available"
        if hist["total_received"] >= ordered_qty:
            status = "Completed"
        elif can_still_send <= 0 and hist["total_pending"] > 0:
            status = "Process Active"
        elif stock_avail <= 0 and can_still_send > 0:
            status = "Out of Stock"

        result_data.append({
            "item_code": ic,
            "item_name": row["item_name"],
            "ordered_qty": ordered_qty,
            "stock_avail": stock_avail,
            "locations_display": "<br>".join([f"{l['name']} ({int(l['qty'])})" for l in hist["locations"]]), 
            "jobbers_search_text": ", ".join([l['name'] for l in hist["locations"]]),
            "max_sendable": min(can_still_send, stock_avail),
            "max_receivable": hist["total_pending"],
            "status": status
        })
        
    return result_data
import frappe
from frappe import _
import json
from frappe.utils import flt, now_datetime, format_datetime

@frappe.whitelist()
def process_job_work_action(sales_order_name, items_json, supplier=None, notes=None, attachment=None):
    items = json.loads(items_json)
    timestamp = format_datetime(now_datetime(), "dd-MM-yyyy HH:mm")
    formatted_new_note = f"[{timestamp}] {notes}" if notes else ""
    
    touched_work_orders = []

    # 1. SEND ACTION (Create NEW EWO)
    send_rows = [r for r in items if flt(r.get('send_qty')) > 0]
    if send_rows:
        if not supplier:
            frappe.throw(_("Destination Jobber is required when Sending stock."))
            
        doc = frappe.new_doc("Embroidery Work Order")
        doc.update({
            "saels_order_id": sales_order_name,
            "full_piece_jobber": supplier, 
            "work_type": "Full Piece Job Work",
            "full_piece_stage": "Sent to Full Piece Jobber",
            "notes": formatted_new_note,
            "items": []
        })

        for r in send_rows:
            # FIX: We use 'send_qty' for EVERYTHING in this row
            # so the EWO strictly reflects the amount you just entered
            qty_to_send = flt(r['send_qty'])
            doc.append("items", {
                "item_code": r['item_code'],
                "ordered_qty": qty_to_send, # Quantity entered in box
                "pending_qty": qty_to_send, # Same amount
                "received_qty": 0
            })

        doc.insert().submit()
        touched_work_orders.append(doc.name)

    # 2. RECEIVE ACTION (FIFO FIFO)
    recv_rows = [r for r in items if flt(r.get('receive_qty')) > 0]
    for r in recv_rows:
        qty_rem = flt(r.get('receive_qty'))
        p_data = frappe.db.sql("""
            SELECT child.name, child.parent, child.pending_qty FROM `tabEmbroidery Work Order Item` child
            INNER JOIN `tabEmbroidery Work Order` parent ON child.parent = parent.name
            WHERE parent.saels_order_id = %s AND child.item_code = %s AND child.pending_qty > 0 AND parent.docstatus = 1
            ORDER BY parent.creation ASC""", (sales_order_name, r['item_code']), as_dict=True)

        for p in p_data:
            if qty_rem <= 0: break
            take = min(qty_rem, flt(p.pending_qty))
            
            # Using db_set logic to avoid loading complex docs unnecessarily
            new_recv = flt(frappe.db.get_value("Embroidery Work Order Item", p.name, "received_qty")) + take
            new_pend = flt(p.pending_qty) - take
            
            frappe.db.set_value("Embroidery Work Order Item", p.name, {
                "received_qty": new_recv,
                "pending_qty": new_pend
            }, update_modified=False)
            # set_value keeps no history: write it, so the weekly report knows when it came back (weekly_report.py)
            frappe.get_doc({"doctype": "Version", "ref_doctype": "Embroidery Work Order", "docname": p.parent,
                "data": json.dumps({"changed": [], "added": [], "removed": [],
                    "row_changed": [["items", 0, p.name, [["received_qty", new_recv - take, new_recv]]]]})}).insert(ignore_permissions=True)

            # Update EWO Parent State
            if new_pend == 0:
                frappe.db.set_value("Embroidery Work Order", p.parent, "full_piece_stage", "Received")
            
            if p.parent not in touched_work_orders:
                touched_work_orders.append(p.parent)
                if notes:
                    orig = frappe.db.get_value("Embroidery Work Order", p.parent, "notes") or ""
                    new_n = (orig + "\n" + formatted_new_note) if orig else formatted_new_note
                    frappe.db.set_value("Embroidery Work Order", p.parent, "notes", new_n)
            
            qty_rem -= take

    # 3. ATTACHMENT
    if attachment and touched_work_orders:
        for ewo in touched_work_orders:
            if not frappe.db.exists("File", {"file_url": attachment, "attached_to_name": ewo}):
                frappe.get_doc({
                    "doctype": "File", "file_url": attachment, 
                    "attached_to_doctype": "Embroidery Work Order",
                    "attached_to_name": ewo, "is_private": 1
                }).insert(ignore_permissions=True)

    return True




def validate_non_zero_rate(doc, method):
    """
    Central validation hook to prevent 0 rate items.
    Attached to: Sales Order, Sales Invoice, Purchase Order, Purchase Invoice, etc.
    """
    # 1. Check if the document has an 'items' table
    if not hasattr(doc, "items"):
        return

    # Bulk / make-to-stock Sales Orders carry no selling price (produced into stock, never billed), so the
    # non-zero-rate rule doesn't apply to them (bulk_order.py). Every normal order still hits the check below.
    if doc.doctype == "Sales Order" and doc.get("custom_is_bulk_order"):
        return

    # 2. Iterate through the items
    for row in doc.items:
        # We check strictly if rate is 0 or negative. 
        # We use (row.rate or 0.0) to handle cases where rate might be None
        if (row.rate or 0.0) <= 0.0:

 
            # 3. Throw the blocker
            frappe.throw(
                msg=_(f"Row #{row.idx}: Rate cannot be zero for Item <b>{row.item_code}</b>."),
                title=_("Validation Error")
            )


@frappe.whitelist()
def get_so_item_commitment(sales_order_item, exclude_doctype=None, exclude_name=None):
    """
    How much of a Sales Order line is already spoken for, and how much is
    still free to request/order.

    Committed = every Purchase Order raised against the line + every Material
    Request against it that has NOT yet become a Purchase Order
    (`qty - ordered_qty`). Counting an MR's full qty as well as the PO it
    turned into would double-count the same requirement — `ordered_qty` is
    exactly what ERPNext moves as an MR is converted, so netting it off is
    what keeps the two documents from both claiming the same need.

    Used by the PO/MR forms to warn while the qty is being typed, and by the
    guards below which are the actual enforcement.
    """
    so_item = frappe.db.get_value(
        "Sales Order Item", sales_order_item, ["qty", "item_code", "parent"], as_dict=True)
    if not so_item:
        return None

    po_qty = flt(frappe.db.sql("""
        SELECT SUM(CASE WHEN po.is_subcontracted = 1 THEN poi.fg_item_qty ELSE poi.qty END)
        FROM `tabPurchase Order Item` poi
        JOIN `tabPurchase Order` po ON po.name = poi.parent
        WHERE poi.sales_order_item = %(soi)s AND po.docstatus IN (0, 1)
          AND po.name != %(excl)s
    """, {"soi": sales_order_item,
          "excl": exclude_name if exclude_doctype == "Purchase Order" else ""})[0][0])

    # `ordered_qty` is only bumped when a Purchase Order is SUBMITTED, so a
    # draft PO raised from an MR leaves that MR still reading as fully open
    # while its own qty is already counted in po_qty above — the same
    # requirement counted twice, which then blocks edits to a line that is
    # not actually over-committed. Netting draft PO rows off against the MR
    # row they came from (Purchase Order Item.material_request_item) closes
    # that window; a submitted PO needs no such treatment because
    # ordered_qty has by then moved on its own.
    mr_open_qty = flt(frappe.db.sql("""
        SELECT SUM(GREATEST(mri.qty - IFNULL(mri.ordered_qty, 0) - IFNULL(draft_po.qty, 0), 0))
        FROM `tabMaterial Request Item` mri
        JOIN `tabMaterial Request` mr ON mr.name = mri.parent
        LEFT JOIN (
            SELECT poi.material_request_item AS mri_name, SUM(poi.qty) AS qty
            FROM `tabPurchase Order Item` poi
            JOIN `tabPurchase Order` po ON po.name = poi.parent
            WHERE po.docstatus = 0 AND IFNULL(poi.material_request_item, '') != ''
            GROUP BY poi.material_request_item
        ) draft_po ON draft_po.mri_name = mri.name
        WHERE mri.sales_order_item = %(soi)s AND mr.docstatus IN (0, 1)
          AND mr.name != %(excl)s
    """, {"soi": sales_order_item,
          "excl": exclude_name if exclude_doctype == "Material Request" else ""})[0][0])

    # WHICH documents hold it. A total alone reads as unexplained when it
    # blocks something — naming them turns "8 more than the line needs" into
    # "there is already a draft PO for the full qty", which points straight at
    # what to do about it.
    docs = []
    for r in frappe.db.sql("""
        SELECT poi.parent AS name, po.docstatus,
               CASE WHEN po.is_subcontracted = 1 THEN poi.fg_item_qty ELSE poi.qty END AS qty
        FROM `tabPurchase Order Item` poi
        JOIN `tabPurchase Order` po ON po.name = poi.parent
        WHERE poi.sales_order_item = %(soi)s AND po.docstatus IN (0, 1)
          AND po.name != %(excl)s
    """, {"soi": sales_order_item,
          "excl": exclude_name if exclude_doctype == "Purchase Order" else ""}, as_dict=True):
        docs.append({"doctype": "Purchase Order", "name": r.name, "qty": flt(r.qty),
                     "status": _("Draft") if cint(r.docstatus) == 0 else _("Submitted")})

    for r in frappe.db.sql("""
        SELECT mri.parent AS name, mr.docstatus,
               GREATEST(mri.qty - IFNULL(mri.ordered_qty, 0) - IFNULL(draft_po.qty, 0), 0) AS qty
        FROM `tabMaterial Request Item` mri
        JOIN `tabMaterial Request` mr ON mr.name = mri.parent
        LEFT JOIN (
            SELECT poi.material_request_item AS mri_name, SUM(poi.qty) AS qty
            FROM `tabPurchase Order Item` poi
            JOIN `tabPurchase Order` po ON po.name = poi.parent
            WHERE po.docstatus = 0 AND IFNULL(poi.material_request_item, '') != ''
            GROUP BY poi.material_request_item
        ) draft_po ON draft_po.mri_name = mri.name
        WHERE mri.sales_order_item = %(soi)s AND mr.docstatus IN (0, 1)
          AND mr.name != %(excl)s
    """, {"soi": sales_order_item,
          "excl": exclude_name if exclude_doctype == "Material Request" else ""}, as_dict=True):
        if flt(r.qty) <= 0.001:
            continue
        docs.append({"doctype": "Material Request", "name": r.name, "qty": flt(r.qty),
                     "status": _("Draft") if cint(r.docstatus) == 0 else _("Submitted")})

    committed = po_qty + mr_open_qty
    return {
        "sales_order": so_item.parent,
        "item_code": so_item.item_code,
        "so_qty": flt(so_item.qty),
        "on_po": po_qty,
        "on_open_mr": mr_open_qty,
        "committed": committed,
        "remaining": max(0.0, flt(so_item.qty) - committed),
        "docs": docs,
    }


def po_room_by_so_item(sales_order_items, exclude_po=None, this_doc=None):
    """{Sales Order Item: (room, [PO docs])} — how much more a Purchase Order row linked to
    that line may still order, by the SAME count guard_po_item_not_over_so_need enforces:
    the line's qty minus every other draft / submitted PO row linked to it (any status —
    a Completed or Closed PO still ordered it; fg_item_qty on a subcontracted PO). The
    fetch dialogs cap what they offer with this, so they never offer what saving refuses.
    exclude_po: the PO being edited (its saved rows); this_doc: {line: qty} its rows on screen."""
    if isinstance(this_doc, str):
        this_doc = json.loads(this_doc or "{}")
    this_doc = this_doc or {}
    names = [n for n in set(sales_order_items or []) if n]
    if not names:
        return {}
    qty = dict(frappe.db.sql("SELECT name, qty FROM `tabSales Order Item` WHERE name IN %(n)s", {"n": names}))
    used, docs = {}, {}
    for r in frappe.db.sql("""
        SELECT poi.sales_order_item AS soi, poi.parent AS name, po.docstatus, po.status,
               CASE WHEN po.is_subcontracted = 1 THEN poi.fg_item_qty ELSE poi.qty END AS qty
        FROM `tabPurchase Order Item` poi
        JOIN `tabPurchase Order` po ON po.name = poi.parent
        WHERE poi.sales_order_item IN %(n)s AND po.docstatus IN (0, 1) AND po.name != %(excl)s
    """, {"n": names, "excl": exclude_po or ""}, as_dict=True):
        used[r.soi] = used.get(r.soi, 0) + flt(r.qty)
        docs.setdefault(r.soi, []).append({"id": r.name, "qty": flt(r.qty),
                                           "status": _("Draft") if cint(r.docstatus) == 0 else r.status})
    for n, q in this_doc.items():
        if flt(q) > 0:
            used[n] = used.get(n, 0) + flt(q)
            docs.setdefault(n, []).append({"id": _("this Purchase Order"), "qty": flt(q), "status": _("on screen")})
    return {n: (max(0.0, flt(qty.get(n)) - used.get(n, 0)), docs.get(n, [])) for n in names if n in qty}


def _commitment_doc_list(info):
    """"PUR-ORD-… (Draft, 10)" for every document holding part of a line."""
    return ", ".join(
        "{0} ({1}, {2})".format(frappe.bold(d["name"]), d["status"], flt(d["qty"]))
        for d in (info.get("docs") or [])
    ) or _("nothing")


@frappe.whitelist()
def get_so_item_commitments(sales_order_items, exclude_doctype=None, exclude_name=None):
    """
    get_so_item_commitment for several Sales Order lines at once, keyed by
    line — so a form can state the actual remaining allowance for every linked
    row it holds without one round trip per row.
    """
    if isinstance(sales_order_items, str):
        sales_order_items = json.loads(sales_order_items or "[]")
    out = {}
    for soi in (sales_order_items or []):
        if not soi or soi in out:
            continue
        info = get_so_item_commitment(soi, exclude_doctype, exclude_name)
        if info:
            out[soi] = info
    return out


def guard_mr_item_not_over_so_need(doc, method=None):
    """
    Same rule as guard_po_item_not_over_so_need, for Material Requests: a row
    linked to a Sales Order line must not push that line's total commitment
    (POs + still-unordered MRs) past what the line actually needs.

    Without this the cap could simply be walked around by requesting the
    excess on an MR instead of ordering it on a PO — and that MR then becomes
    a PO through "Get Items from MR", arriving with the over-order already
    baked in.

    Rows with no `sales_order_item` link are unrestricted, exactly as on the
    PO side: they were never counted as serving this line by any of the
    coverage math, which keys off the link and never a bare item_code match.
    """
    by_so_item = {}
    for item in doc.items:
        so_item_id = item.get("sales_order_item")
        if not so_item_id:
            continue
        by_so_item[so_item_id] = by_so_item.get(so_item_id, 0) + flt(item.get("qty"))

    for so_item_id, this_doc_qty in by_so_item.items():
        info = get_so_item_commitment(so_item_id, "Material Request", doc.name or "")
        if not info:
            continue
        total = flt(info["committed"]) + this_doc_qty
        if total > flt(info["so_qty"]) + 0.01:
            frappe.throw(
                _(
                    "{0} on Sales Order {1} needs {2}, and {3} is already covered by:<br>{4}<br><br>"
                    "Requesting {5} here takes the total to {6} — {7} more than the line needs.<br><br>"
                    "Either work on the document above instead, {8}, or — to request the extra "
                    "anyway — add the <b>same item again in a new row</b> and leave that row's Sales "
                    "Order field blank; a row not tied to the order is unrestricted."
                ).format(
                    frappe.bold(info["item_code"]), frappe.bold(info["sales_order"]),
                    flt(info["so_qty"]), flt(info["committed"]), _commitment_doc_list(info),
                    flt(this_doc_qty), flt(total), flt(total - info["so_qty"]),
                    _("reduce this row to {0} or less").format(flt(info["remaining"]))
                    if flt(info["remaining"]) > 0.01
                    else _("remove this row — the line has nothing left for a linked row"),
                ),
                title=_("Over the Sales Order's Own Need"),
            )


@frappe.whitelist()
def get_so_rm_allowances(rows, exclude_name=None):
    """
    How much RAW MATERIAL a Material Request may still ask for against each
    Sales Order — the order's own raw-material shortfall, the same figure its
    Item Stock & Action Plan offers to request.

    `rows` is [{"sales_order", "item_code"}, ...]. Returns
    {"<sales_order>||<item_code>": {"sales_order", "item_code", "uom",
    "need", "covered", "allowed"}} for every pair where the item is actually
    a raw material of one of that order's BOM lines; anything else is left
    out (and so unrestricted — the same "not counted by any coverage math,
    so not capped" rule guard_mr_item_not_over_so_need applies).

    need      raw material the order's BOM lines still need, summed across
              every line that uses it (fg_shortfall × per-unit qty)
    covered   what already meets that need — usable stock, pending PO,
              submitted AND draft MRs, material at the jobber — EXCLUDING
              `exclude_name`, so a draft being re-saved isn't counted against
              itself
    allowed   need − covered, never negative

    Why a cap is needed at all: a raw-material row has no Sales Order Item
    (the material isn't a line the order sells), so the sold-line cap never
    applied, and nothing stopped a second, third, fourth MR for the same
    shortfall — the widget kept offering it, and the MR form accepted it.
    """
    if isinstance(rows, str):
        rows = json.loads(rows or "[]")
    wanted = defaultdict(set)
    for r in rows or []:
        if r.get("sales_order") and r.get("item_code"):
            wanted[r["sales_order"]].add(r["item_code"])

    out = {}
    for so_name, item_codes in wanted.items():
        so_items = frappe.get_all("Sales Order Item", filters={"parent": so_name},
                                  fields=["item_code", "bom_no"], order_by="idx asc")
        pairs = []
        for it in so_items:
            if it.bom_no:
                key = f"{it.item_code}||{it.bom_no}"
                if key not in pairs:
                    pairs.append(key)
        if not pairs:
            continue
        details = get_item_stock_details_bulk(pairs, so_name) or {}

        own_stored = {}
        if exclude_name and frappe.db.exists("Material Request", exclude_name):
            for r in frappe.db.sql(f"""
                SELECT mri.item_code, SUM(GREATEST(mri.qty - IFNULL(mri.ordered_qty, 0), 0)) AS qty
                FROM `tabMaterial Request Item` mri
                JOIN `tabMaterial Request` mr ON mr.name = mri.parent
                WHERE mri.parent = %(mr)s AND mri.sales_order = %(so)s AND mr.docstatus < 2
                  AND {_RM_MR_ROW_SQL}
                GROUP BY mri.item_code
            """, {"mr": exclude_name, "so": so_name}, as_dict=True):
                own_stored[r.item_code] = flt(r.qty)

        for item_code in item_codes:
            need = 0.0
            covered = None
            uom = ""
            for d in details.values():
                for rm in ((d.get("rm_procurement_status") or {}).get("rm_items_status") or []):
                    if rm.get("rm_code") != item_code:
                        continue
                    need += flt(rm.get("rm_needed_for_shortfall"))
                    if covered is None:
                        covered = flt(rm.get("rm_coverage_item_total"))
                        uom = rm.get("rm_uom") or ""
            if covered is None:
                continue  # not a raw material of any BOM line on this order
            covered = max(0.0, covered - flt(own_stored.get(item_code, 0)))
            out[f"{so_name}||{item_code}"] = {
                "sales_order": so_name,
                "item_code": item_code,
                "uom": uom,
                "need": flt(need, 3),
                "covered": flt(covered, 3),
                "allowed": flt(max(0.0, need - covered), 3),
            }
    return out


def guard_mr_rm_not_over_so_shortfall(doc, method=None):
    """
    Raw-material counterpart of guard_mr_item_not_over_so_need: a Material
    Request row asking for raw material against a Sales Order may not take
    that order's raw-material requests past its actual shortfall (see
    get_so_rm_allowances). Runs after set_procurement_purpose, so every row
    already says whether it is Raw Material.

    The same escape hatch as the sold-line guard: a row with the Sales Order
    left blank is not tied to any order's need and is unrestricted.
    """
    if doc.docstatus == 2:
        return
    this_doc = defaultdict(float)
    for row in doc.get("items") or []:
        if row.get("sales_order") and row.get("custom_procurement_purpose") == "Raw Material":
            this_doc[(row.sales_order, row.item_code)] += flt(row.get("qty"))
    if not this_doc:
        return

    allow = get_so_rm_allowances(
        [{"sales_order": so, "item_code": ic} for so, ic in this_doc], doc.name or "")
    problems = []
    for (so, ic), qty in this_doc.items():
        info = allow.get(f"{so}||{ic}")
        if not info or qty <= flt(info["allowed"]) + 0.01:
            continue
        problems.append(_(
            "{0} for {1}: the order's BOM lines still need {2} {3}, {4} of it is already covered "
            "(usable stock, open Purchase Orders, other Material Requests — drafts included — and "
            "material at the jobber). This request asks for {5}; at most {6} can go on it."
        ).format(frappe.bold(ic), frappe.bold(so), flt(info["need"], 3), info["uom"],
                 flt(info["covered"], 3), flt(qty, 3), frappe.bold(flt(info["allowed"], 3))))
    if problems:
        frappe.throw(
            "<br><br>".join(problems)
            + "<br><br>" + _(
                "Reduce the qty, or submit / edit the Material Request already raised for it. To request "
                "extra anyway, add the item on a row with the Sales Order left blank — a row not tied to "
                "an order is unrestricted."),
            title=_("More Raw Material Than the Order Needs"),
        )


def guard_po_item_not_over_so_need(doc, method=None):
    """
    A Purchase Order row fetched from (or manually linked to) a Sales Order
    line must never total more than that line's own required qty, across
    EVERY Purchase Order raised against it — not just this one. Over-
    ordering here is exactly what forces the downstream defenses this app
    already has to carry (create_putaway_picklist's own allocation cap, the
    Item Stock & Action Plan widget's "shortfall vs already-on-order"
    reconciliation) — better to block it at the source than reconcile it
    after the fact every place it could resurface.

    Scoped strictly to rows that actually carry a `sales_order_item` link —
    a row for the very same item added to the very same PO WITHOUT that
    link (general stock, a different customer's need, anything not
    claiming to serve this SO line) is entirely unrestricted; it was never
    counted as fulfilling this SO's need in the first place, by any of the
    RM/coverage math elsewhere in this app (all of it keys off
    sales_order/sales_order_item, never a bare item_code match).
    """
    so_item_qty = {}
    for item in doc.items:
        so_item_id = item.get("sales_order_item")
        if not so_item_id:
            continue
        row_qty = flt(item.get("fg_item_qty")) if doc.get("is_subcontracted") else flt(item.get("qty"))
        so_item_qty[so_item_id] = so_item_qty.get(so_item_id, 0) + row_qty

    if not so_item_qty:
        return

    for so_item_id, this_doc_qty in so_item_qty.items():
        so_item = frappe.db.get_value(
            "Sales Order Item", so_item_id, ["qty", "item_code", "parent"], as_dict=True
        )
        if not so_item:
            continue

        # Counts other PURCHASE ORDERS only, deliberately: an open Material
        # Request has not ordered anything yet, and during "Get Items from MR"
        # the MR is not decremented until the PO is submitted — including it
        # here would refuse the very conversion the MR exists for.
        info = get_so_item_commitment(so_item_id, "Purchase Order", doc.name or "")
        if not info:
            continue
        other_ordered = flt(info["on_po"])

        total_ordered = other_ordered + this_doc_qty
        if total_ordered > flt(so_item.qty) + 0.01:
            po_docs = [d for d in (info.get("docs") or []) if d["doctype"] == "Purchase Order"]
            listed = ", ".join(
                "{0} ({1}, {2})".format(frappe.bold(d["name"]), d["status"], flt(d["qty"]))
                for d in po_docs) or _("nothing")
            frappe.throw(
                _(
                    "{0} on Sales Order {1} needs {2}, and {3} is already on:<br>{4}<br><br>"
                    "Ordering {5} here takes the total to {6} — {7} more than the line needs.<br><br>"
                    "Either work on the Purchase Order above instead, {8}, or — to order the extra "
                    "anyway — add the <b>same item again in a new row</b> and leave that row's Sales "
                    "Order field blank; a row not tied to the order is unrestricted."
                ).format(
                    frappe.bold(so_item.item_code), frappe.bold(so_item.parent),
                    flt(so_item.qty), other_ordered, listed,
                    flt(this_doc_qty), flt(total_ordered), flt(total_ordered - so_item.qty),
                    _("reduce this row to {0} or less").format(
                        flt(so_item.qty) - other_ordered)
                    if (flt(so_item.qty) - other_ordered) > 0.01
                    else _("remove this row — the line has nothing left for a linked row"),
                ),
                title=_("Over the Sales Order's Own Need"),
            )


def validate_material_request_no_bom_items(doc, method):
    """
    A Material Request procures raw material / bought-out stock — an item
    that is being produced (or subcontracted) under a BOM has no business on
    an MR. Without this, an MR raised for a BOM item silently shows up as
    "pending" on that item's own Item Stock & Action Plan row, which reads
    as the raw material pipeline being satisfied when nothing was actually
    ordered for production.

    Deliberately checks the SOURCE Sales Order Item's bom_no — not the MR
    row's own bom_no, and not the Item master's default_bom — because a
    Sales Order line's bom_no can be cleared per-order to treat that item as
    bought-out for THAT order alone, even though the Item generally has a
    default BOM for other orders. The MR row's own bom_no can't be trusted
    for this: ERPNext's get_item_details() (erpnext/stock/get_item_details.py)
    re-populates bom_no from the Item's default_bom as a matter of course
    while building the row, which would silently overwrite a "cleared for
    this order" decision back to "has a BOM" before this validation ever
    runs. Only a standalone MR with no Sales Order behind it falls back to
    the Item master, for lack of any more specific answer.

    Not for a POS store request (Created by POS User, pos_request.py) that is against no
    Sales Order: it moves finished stock from the supply warehouse to a store — nothing is
    bought or produced, so whether the item has a BOM doesn't matter.
    """
    if frappe.utils.cint(doc.get("custom_is_pos_request")) and not any(
            row.get("sales_order") or row.get("sales_order_item") for row in doc.items):
        return
    for row in doc.items:
        if row.sales_order_item:
            so_bom_no = frappe.db.get_value("Sales Order Item", row.sales_order_item, "bom_no")
        elif row.sales_order:
            so_bom_no = frappe.db.get_value(
                "Sales Order Item", {"parent": row.sales_order, "item_code": row.item_code}, "bom_no"
            )
        else:
            so_bom_no = frappe.db.get_value("Item", row.item_code, "default_bom")

        if so_bom_no:
            frappe.throw(
                _("Row #{0}: {1} has a BOM ({2}) and is produced or subcontracted, not requested via Material Request.").format(
                    row.idx, row.item_code, so_bom_no
                ),
                title=_("Validation Error"),
            )


def _subcontract_transfer_sales_order(doc):
    """The Sales Order a 'Send to Subcontractor' transfer is working for,
    via Subcontracting Order -> Purchase Order -> sales_order. None when the
    chain is missing or the PO spans several orders (attributing it to one of
    them would silently move another order's raw material)."""
    if not doc.get("subcontracting_order"):
        return None
    po = frappe.db.get_value("Subcontracting Order", doc.subcontracting_order, "purchase_order")
    if not po:
        return None
    orders = frappe.db.sql_list("""
        SELECT DISTINCT sales_order FROM `tabPurchase Order Item`
        WHERE parent = %s AND IFNULL(sales_order, '') != ''
    """, po)
    return orders[0] if len(orders) == 1 else None


def block_subcontract_transfer_of_picked_stock(doc, method=None):
    """
    before_submit on Stock Entry — HARD block, every route: a raw-material
    transfer to a jobber may never take stock a Pick List (draft or
    submitted) holds for a delivery. Runs on the Stock Entry itself, so it
    covers not just this app's "Create SCO & Material Transfer" dialog
    (which already caps there) but ERPNext's own Transfer button on the
    Subcontracting Order and any Stock Entry typed by hand.

    Confirmed live why: STO-PICK-2026-00101 had 10 fabric red allocated for
    SO-00141's sold line while still a draft; a Send to Subcontractor took
    that stock, and the Pick List could no longer be submitted.

    Uses the same `picked` rule as _rm_stock_pools (submitted: picked −
    delivered; draft: stock_qty; Completed/Cancelled hold nothing), read
    before the transfer moves anything.
    """
    if doc.get("purpose") != "Send to Subcontractor":
        return
    from erp_dacsinc_custom.order_flow_api import _rm_stock_pools

    wanted = defaultdict(float)  # (item_code, source warehouse) -> qty
    for d in doc.get("items") or []:
        if d.get("item_code") and d.get("s_warehouse") and flt(d.get("transfer_qty") or d.get("qty")) > 0:
            wanted[(d.item_code, d.s_warehouse)] += flt(d.get("transfer_qty") or d.get("qty"))
    if not wanted:
        return

    problems = []
    for wh in {w for _, w in wanted}:
        codes = {ic for ic, w in wanted if w == wh}
        pools = _rm_stock_pools(codes, wh)
        for ic in codes:
            pool = pools.get(ic) or {}
            picked = flt(pool.get("picked"))
            if picked <= 0.001:
                continue
            free_of_picks = max(0.0, flt(pool.get("physical")) - picked)
            qty = flt(wanted[(ic, wh)], 3)
            if qty > free_of_picks + 0.001:
                pls = ", ".join(f"{pl} ({flt(q, 2)})" for pl, q in (pool.get("picked_docs") or {}).items())
                problems.append(_("{0}: sending {1}, but only {2} is free in {3}. {4} is picked for delivery on {5}.").format(
                    frappe.bold(ic), qty, flt(free_of_picks, 3), wh, flt(picked, 3), pls))
    if problems:
        frappe.throw("<br>".join(problems) + "<br><br>"
                     + _("Stock on a Pick List can't be sent to a jobber. Reduce the qty, or cancel that Pick List first."),
                     title=_("Picked for Delivery"))


def flag_subcontract_rm_borrowing(doc, method=None):
    """
    before_submit on Stock Entry ("Send to Subcontractor"): BLOCK a transfer
    that would take raw material reserved for a DIFFERENT Sales Order.

    This is the last net under every route (the PO transfer dialog, ERPNext's
    own "Transfer Material" button on the SCO, a hand-made Stock Entry) — the
    same one rule the SO RM table, the PO dialogs and the Sales Tracker apply:
    stock reserved for another order is not this order's, confirmed or not.
    The fix for "our order needs it" is a Material Request, not borrowing.

    Runs before_submit so the pools still reflect the pre-transfer position.
    (Name kept for hooks.py compatibility; record_subcontract_rm_borrowing
    now only ever sees an empty list.)
    """
    doc._rm_borrowed = []
    if doc.get("purpose") != "Send to Subcontractor":
        return

    from erp_dacsinc_custom.order_flow_api import (
        _rm_stock_pools, _rm_available_for, _rm_borrowable_from)

    sales_order = _subcontract_transfer_sales_order(doc)
    if not sales_order:
        return

    rows = [d for d in doc.get("items") or [] if d.get("item_code") and flt(d.get("qty")) > 0]
    if not rows:
        return

    warehouse = rows[0].get("s_warehouse") or "VV Puram - IND"
    pools = _rm_stock_pools({d.item_code for d in rows}, warehouse)

    # Several rows of the same raw material draw on one share.
    sending = defaultdict(float)
    for d in rows:
        sending[d.item_code] += flt(d.qty)

    blocked = []
    for code, qty in sending.items():
        pool = pools.get(code)
        own = _rm_available_for(pool, sales_order)
        if qty - own <= 0.001:
            continue
        lenders = _rm_borrowable_from(pool, sales_order) or {}
        blocked.append(_("{0}: sending {1}, but {2}'s own raw material is only {3} — {4}").format(
            code, flt(qty, 3), sales_order, flt(own, 3),
            _("the rest on the shelf was bought for {0} and stays with that order").format(", ".join(sorted(lenders))) if lenders
            else _("there is no more of it for this order")))

    if blocked:
        frappe.throw(
            _("This transfer sends more raw material than this Sales Order owns:<br>{0}<br><br>"
              "Reduce the qty to this order's own stock, or raise a Material Request (Request RM) "
              "for the rest.").format("<br>".join(blocked)),
            title=_("Raw Material Short for This Order"))


def record_subcontract_rm_borrowing(doc, method=None):
    """
    on_submit on Stock Entry: leave the borrow on the record — on the order
    that took the material and on each order it came from, so the shortfall
    surfaces at re-order time instead of at the jobber's door. Never allowed
    to fail the submit; the stock has already moved by this point and losing
    the transfer over a comment would be worse than losing the note.
    """
    borrowed = getattr(doc, "_rm_borrowed", None)
    if not borrowed:
        return

    sales_order = _subcontract_transfer_sales_order(doc)
    if not sales_order:
        return

    try:
        taken = "<br>".join(
            _("{0}: {1} borrowed (own share {2}) on {3}").format(
                b["item_code"], b["short"], b["own"], doc.name)
            for b in borrowed
        )
        frappe.get_doc("Sales Order", sales_order).add_comment("Info", taken)

        by_lender = {}
        for b in borrowed:
            for lender in b["lenders"]:
                by_lender.setdefault(lender, []).append(b)
        for lender, items in by_lender.items():
            lines = "<br>".join(
                _("{0}: lent to {1} on {2} — re-order to cover it").format(
                    b["item_code"], sales_order, doc.name)
                for b in items
            )
            frappe.get_doc("Sales Order", lender).add_comment("Info", lines)
    except Exception:
        frappe.log_error(title=f"Could not record RM borrowing for {doc.name}",
                          message=frappe.get_traceback())


def clear_po_from_warehouse_when_same_as_target(doc, method=None):
    """
    Drop a Purchase Order row's Source Warehouse (`from_warehouse`) when it
    is the same as that row's target warehouse, before ERPNext validates it.

    `buying_controller.validate_from_warehouse` throws "Row #N: Accepted
    Warehouse and Supplier Warehouse cannot be same" for exactly that
    combination — and rightly so, since moving stock from a warehouse to
    itself means nothing. The problem is where the value comes from: an MR
    carrying a stale, invisible `from_warehouse` (see
    clear_mr_from_warehouse_unless_transfer) hands it straight to the PO via
    get_mapped_doc, so a Purchase Order that the user never typed a source
    warehouse into refuses to save.

    Clearing it on the MR only helps MRs saved from then on — a Material
    Request that is already submitted is never re-saved, so every one
    already in the database would still block PO creation. This is the
    safety net that makes those work, and it is safe precisely because the
    only case it touches is the meaningless one ERPNext was about to reject
    anyway. A genuine source warehouse, different from the target, is left
    completely alone.

    Runs as before_validate so it lands before the controller's own
    validate() gets to validate_from_warehouse.
    """
    for row in doc.get("items") or []:
        if row.get("from_warehouse") and row.get("from_warehouse") == row.get("warehouse"):
            row.from_warehouse = None


def clear_mr_from_warehouse_unless_transfer(doc, method=None):
    """
    A Source Warehouse (`from_warehouse`) only means anything on a Material
    Transfer. On every other request type the field is merely HIDDEN — its
    `depends_on` is eval:parent.material_request_type == "Material Transfer",
    and depends_on hides a field without ever clearing what is stored in it.

    So an MR that was a Material Transfer for even a moment (or had the type
    switched after rows were added) keeps a `from_warehouse` nobody can see
    on the form. make_purchase_order then copies it onto the Purchase Order
    Item — get_mapped_doc carries same-named fields across by default, and
    `from_warehouse` is not in the explicit field_map precisely because
    nobody expected it to be set — where buying_controller's
    validate_from_warehouse throws "Row #N: Accepted Warehouse and Supplier
    Warehouse cannot be same" as soon as it equals the row's target
    warehouse. The PO is then impossible to create from an MR that looks
    completely normal on screen.

    Clearing it here, at the source, keeps what is stored equal to what the
    form actually shows, so the invisible value can never reach a PO.
    """
    if doc.material_request_type == "Material Transfer":
        return

    for row in doc.items:
        if row.get("from_warehouse"):
            row.from_warehouse = None


import frappe

@frappe.whitelist()
def get_order_stock_analysis(sales_order_name):
    so = frappe.get_doc('Sales Order', sales_order_name)
    
    # ---------------------------------------------
    # 1. FETCH MR DATA
    # ---------------------------------------------
    mr_dict = {}
    mri_db_links = frappe.db.sql("""
        SELECT 
            child.parent as name, child.item_code, child.warehouse,
            child.qty, child.ordered_qty, parent.docstatus, parent.status
        FROM `tabMaterial Request Item` child
        INNER JOIN `tabMaterial Request` parent ON child.parent = parent.name
        WHERE child.sales_order = %s AND parent.docstatus < 2
    """, (so.name,), as_dict=True)
    
    for mr in mri_db_links:
        mr_key = (mr.item_code, mr.warehouse)
        if mr_key not in mr_dict:
            mr_dict[mr_key] = {'qty_pending_math': 0.0, 'docs': {}}
        pending_val = max(float(mr.qty) - float(mr.ordered_qty), 0)
        mr_dict[mr_key]['qty_pending_math'] += pending_val
        mr_dict[mr_key]['docs'][mr.name] = {'docstatus': mr.docstatus, 'status': mr.status}

    # ---------------------------------------------
    # 2. FINISHED GOODS AGGREGATION (Grouping by BOM)
    # ---------------------------------------------
    aggregated_finished = {}

    for item in so.items:
        # We group by Item, Warehouse, AND the specific BOM selected in the SO row
        key = (item.item_code, item.warehouse, item.bom_no or "")
        
        if key not in aggregated_finished:
            # Check Pick Lists
            picks = frappe.db.sql("""
                SELECT pl.docstatus, SUM(pli.qty) as qty
                FROM `tabPick List Item` pli
                INNER JOIN `tabPick List` pl ON pli.parent = pl.name
                WHERE pli.sales_order = %s AND pli.item_code = %s 
                  AND pli.warehouse = %s AND pl.docstatus < 2
                GROUP BY pl.docstatus
            """, (so.name, item.item_code, item.warehouse), as_dict=True)

            p_draft = sum(float(p.qty) for p in picks if p.docstatus == 0)
            p_sub = sum(float(p.qty) for p in picks if p.docstatus == 1)
            actual_qty = frappe.db.get_value('Bin', {'item_code': item.item_code, 'warehouse': item.warehouse}, 'actual_qty') or 0.0
            
            aggregated_finished[key] = {
                'item_code': item.item_code,
                'warehouse': item.warehouse,
                'bom_no': item.bom_no, # Taken directly from SO line
                'has_bom': True if item.bom_no else False, # Logical check based on SO line
                'qty_order': 0.0,
                'picked_draft': p_draft,
                'picked_submitted': p_sub,
                'available': actual_qty,
                'uom': item.uom,
                'row_count': 0 
            }
        
        aggregated_finished[key]['qty_order'] += item.qty
        aggregated_finished[key]['row_count'] += 1

    finished_items_list = []
    total_raw_demand = {}

    for key, val in aggregated_finished.items():
        mr_lookup_key = (val['item_code'], val['warehouse'])
        mr_metadata = mr_dict.get(mr_lookup_key, {'qty_pending_math': 0.0, 'docs': {}})
        
        bom_base_demand = max(val['qty_order'] - val['picked_draft'] - val['picked_submitted'], 0)
        fg_display_shortage = max(bom_base_demand - mr_metadata['qty_pending_math'], 0)
        mr_link_data = [{'name': n, 'docstatus': i['docstatus'], 'status': i['status']} for n, i in mr_metadata['docs'].items()]

        val.update({
            'mr_qty_display': mr_metadata['qty_pending_math'],
            'mr_links': mr_link_data,
            'shortage': fg_display_shortage,
            'is_combined': val['row_count'] > 1
        })
        finished_items_list.append(val)

        # EXPLOSION ONLY IF item.bom_no WAS IN SALES ORDER
        if bom_base_demand > 0 and val['bom_no']:
            bom_doc = frappe.get_doc('BOM', val['bom_no'])
            factor = float(bom_base_demand) / float(bom_doc.quantity)
            exploded = frappe.get_all('BOM Explosion Item', 
                filters={'parent': val['bom_no']}, 
                fields=['item_code', 'stock_qty', 'stock_uom', 'source_warehouse'])

            for exp in exploded:
                rm_wh = exp.source_warehouse or val['warehouse']
                rm_key = f"{exp.item_code}%%{rm_wh}"
                if rm_key not in total_raw_demand:
                    total_raw_demand[rm_key] = {'item_code': exp.item_code, 'qty_needed': 0, 'warehouse': rm_wh, 'uom': exp.stock_uom}
                total_raw_demand[rm_key]['qty_needed'] += (exp.stock_qty * factor)

    # 3. Final Raw Materials Compilation
    final_raw_materials = []
    for rm_key_str, data in total_raw_demand.items():
        rm_actual = frappe.db.get_value('Bin', {'item_code': data['item_code'], 'warehouse': data['warehouse']}, 'actual_qty') or 0.0
        mr_lookup_key = (data['item_code'], data['warehouse'])
        rm_mr_tracking = mr_dict.get(mr_lookup_key, {'qty_pending_math': 0.0, 'docs': {}})
        
        final_raw_materials.append({
            'item_code': data['item_code'], 'warehouse': data['warehouse'], 'uom': data['uom'],
            'available': rm_actual, 'mr_qty_display': rm_mr_tracking['qty_pending_math'],
            'mr_links': [{'name': n, 'docstatus': i['docstatus'], 'status': i['status']} for n, i in rm_mr_tracking['docs'].items()],
            'qty_needed': data['qty_needed'],
            'shortage': max(data['qty_needed'] - rm_actual - rm_mr_tracking['qty_pending_math'], 0)
        })

    return {'finished': finished_items_list, 'raw': final_raw_materials}
import frappe
from frappe.utils import flt

# @frappe.whitelist()
# def fetch_multi_order_requirements():
#     # 1. Fetch pending Sales Order items
#     so_items_raw = frappe.db.sql("""
#         SELECT 
#             so.name as so_id, so.customer, so.customer_name, 
#             so_item.item_code, so_item.warehouse, so_item.qty, 
#             so_item.bom_no, so_item.uom, so.delivery_date
#         FROM `tabSales Order` so
#         INNER JOIN `tabSales Order Item` so_item ON so_item.parent = so.name
#         WHERE so.docstatus = 1 
#           AND so.status NOT IN ('Completed', 'Closed', 'Cancelled')
#           AND so_item.qty > so_item.delivered_qty
#     """, as_dict=True)

#     # 2. Pre-fetch Open MR Supply (Any unfulfilled Material Request items in the system)
#     # This covers both Purchase and Manufacture MRs that haven't turned into POs or Work Orders yet
#     mr_supply_query = frappe.db.sql("""
#         SELECT child.item_code, child.warehouse, SUM(child.qty - child.ordered_qty) as open_qty
#         FROM `tabMaterial Request Item` child
#         INNER JOIN `tabMaterial Request` parent ON child.parent = parent.name
#         WHERE parent.docstatus < 2
#         GROUP BY child.item_code, child.warehouse
#     """, as_dict=True)
    
#     mr_supply_map = {(d.item_code, d.warehouse): flt(d.open_qty) for d in mr_supply_query}

#     aggregated_so_data = {}
#     rm_aggregation = {}

#     for row in so_items_raw:
#         key = (row.so_id, row.item_code, row.warehouse, row.bom_no or "")

#         if key not in aggregated_so_data:
#             actual_stock = frappe.db.get_value("Bin", {"item_code": row.item_code, "warehouse": row.warehouse}, "actual_qty") or 0.0
            
#             picked_qty = flt(frappe.db.sql("""
#                 SELECT SUM(pli.qty) FROM `tabPick List Item` pli
#                 INNER JOIN `tabPick List` pl ON pli.parent = pl.name
#                 WHERE pli.sales_order = %s AND pli.item_code = %s AND pli.warehouse = %s AND pl.docstatus < 2
#             """, (row.so_id, row.item_code, row.warehouse))[0][0])

#             # Individual SO level MR links
#             mr_rows = frappe.db.sql("""
#                 SELECT child.parent as name, parent.status, parent.docstatus, child.qty, child.ordered_qty
#                 FROM `tabMaterial Request Item` child
#                 INNER JOIN `tabMaterial Request` parent ON child.parent = parent.name
#                 WHERE child.sales_order = %s AND child.item_code = %s AND parent.docstatus < 2
#             """, (row.so_id, row.item_code), as_dict=True)

#             pending_on_mr = sum(max(flt(m.qty) - flt(m.ordered_qty), 0) for m in mr_rows)

#             aggregated_so_data[key] = {
#                 "so_id": row.so_id, "customer": row.customer, "customer_name": row.customer_name,
#                 "item_code": row.item_code, "warehouse": row.warehouse, "uom": row.uom,
#                 "order_qty": 0.0, "picked": picked_qty, "on_request_pending": pending_on_mr,
#                 "mr_links": [{"name": m.name, "status": m.status, "docstatus": m.docstatus} for m in mr_rows],
#                 "available": actual_stock, "line_count": 0, "bom_no": row.bom_no
#             }
        
#         aggregated_so_data[key]["order_qty"] += flt(row.qty)
#         aggregated_so_data[key]["line_count"] += 1

#     standard_results = []
#     for k, val in aggregated_so_data.items():
#         val["shortage"] = max(flt(val["order_qty"]) - flt(val["picked"]) - flt(val["on_request_pending"]), 0)

#         if not val["bom_no"]:
#             standard_results.append(val)
#         else:
#             if val["shortage"] > 0:
#                 bom_doc = frappe.get_doc("BOM", val["bom_no"])
#                 factor = val["shortage"] / flt(bom_doc.quantity)
#                 exploded = frappe.get_all("BOM Explosion Item", filters={"parent": val["bom_no"]}, fields=["item_code", "stock_qty", "stock_uom", "source_warehouse"])
#                 for exp in exploded:
#                     rm_wh = exp.source_warehouse or val['warehouse']
#                     rm_key = (exp.item_code, rm_wh)
#                     if rm_key not in rm_aggregation:
#                         rm_agg_stock = frappe.db.get_value("Bin", {"item_code": exp.item_code, "warehouse": rm_wh}, "actual_qty") or 0.0
#                         rm_aggregation[rm_key] = {
#                             "item_code": exp.item_code, "warehouse": rm_wh, "uom": exp.stock_uom, 
#                             "available": rm_agg_stock, "qty_needed": 0.0, "linked_orders": [],
#                             "open_supply": mr_supply_map.get(rm_key, 0.0) # OPEN MR QUANTITIES ALREADY RAISED
#                         }
                    
#                     rm_aggregation[rm_key]["qty_needed"] += (flt(exp.stock_qty) * factor)
#                     if val["so_id"] not in [o['name'] for o in rm_aggregation[rm_key]["linked_orders"]]:
#                         rm_aggregation[rm_key]["linked_orders"].append({"name": val['so_id'], "customer_name": val['customer_name']})

#     # Final Filter for RMs: Subtract Open MRs
#     final_raw_list = []
#     for rm in rm_aggregation.values():
#         # LOGIC: (Need - Existing Supply)
#         rm["final_shortage"] = max(rm["qty_needed"] - rm["open_supply"], 0)
#         # If the final shortage is 0 or less (supply covers need), we still show it so user can see it's fulfilled by an MR
#         final_raw_list.append(rm)

#     return {"standard": standard_results, "raw": final_raw_list}




import frappe
from frappe.utils import flt

@frappe.whitelist()
def fetch_multi_order_requirements(exclude_mr=None):
    # 1. Fetch pending Sales Order items
    so_items_raw = frappe.db.sql("""
        SELECT
            so.name as so_id, so.customer, so.customer_name,
            so_item.name as so_item_name,
            so_item.item_code, so_item.warehouse, so_item.qty,
            so_item.delivered_qty,
            so_item.bom_no, so_item.uom, so.delivery_date
        FROM `tabSales Order` so
        INNER JOIN `tabSales Order Item` so_item ON so_item.parent = so.name
        WHERE so.docstatus = 1
          AND so.status NOT IN ('Completed', 'Closed', 'Cancelled')
          AND so_item.qty > so_item.delivered_qty
          AND IFNULL(so.custom_old_record_item_is_disabled, 0) = 0
    """, as_dict=True)

    # 2. FETCH OPEN MR SUPPLY (with Links)
    # We find all MRs that aren't fully ordered yet for EVERY component in the system
    mr_supply_args = []
    mr_exclude_cond = ""
    if exclude_mr:
        mr_exclude_cond = " AND parent.name != %s"
        mr_supply_args.append(exclude_mr)

    # Keyed by (item_code, warehouse, sales_order) — sales_order is None for
    # genuinely general supply (no SO tag at all), the only kind shared
    # across every order's need. An MR raised FOR one specific Sales Order
    # (child.sales_order set) must only ever offset THAT order's own
    # shortage — same reasoning, same bug class, as po_supply_map below: a
    # Material Request created for SAL-ORD-B was silently also netted
    # against SAL-ORD-A's need for the same raw material, understating
    # SAL-ORD-A's real shortage whenever the two happened to share a BOM
    # component.
    mr_supply_data = frappe.db.sql(f"""
        SELECT
            child.item_code, child.warehouse, child.sales_order, child.parent as mr_id,
            parent.status, parent.docstatus, (child.qty - child.ordered_qty) as open_qty
        FROM `tabMaterial Request Item` child
        INNER JOIN `tabMaterial Request` parent ON child.parent = parent.name
        WHERE parent.docstatus < 2 AND (child.qty - child.ordered_qty) > 0{mr_exclude_cond}
    """, mr_supply_args, as_dict=True)

    mr_supply_map = {}
    # (item_code, warehouse) -> combined qty/links across every SO-specific
    # bucket, kept in sync as rows are added so the "which orders in total"
    # lookup below (used once per raw material, not once per SO) is an O(1)
    # dict read instead of a full scan of every MR/PO row in the system.
    mr_supply_any_so = {}

    def _add_mr_supply(item_code, warehouse, sales_order, qty, mr_name, status, docstatus):
        key = (item_code, warehouse, sales_order or None)
        entry = mr_supply_map.setdefault(key, {"total_qty": 0.0, "links": []})
        entry["total_qty"] += flt(qty)
        entry["links"].append({"name": mr_name, "status": status, "docstatus": docstatus})
        if sales_order:
            any_entry = mr_supply_any_so.setdefault((item_code, warehouse), {"total_qty": 0.0, "links": []})
            any_entry["total_qty"] += flt(qty)
            any_entry["links"].append({"name": mr_name, "status": status, "docstatus": docstatus})

    for d in mr_supply_data:
        _add_mr_supply(d.item_code, d.warehouse, d.sales_order, d.open_qty, d.mr_id, d.status, d.docstatus)

    def _mr_supply_for(item_code, warehouse, sales_order=None):
        """Same contract as _po_supply_for below — see its docstring."""
        result = {"qty": 0.0, "links": []}
        general = mr_supply_map.get((item_code, warehouse, None))
        if general:
            result["qty"] += general["total_qty"]
            result["links"] += general["links"]
        if sales_order:
            scoped = mr_supply_map.get((item_code, warehouse, sales_order))
            if scoped:
                result["qty"] += scoped["total_qty"]
                result["links"] += scoped["links"]
        else:
            any_so = mr_supply_any_so.get((item_code, warehouse))
            if any_so:
                result["qty"] += any_so["total_qty"]
                result["links"] += any_so["links"]
        return result

    # 2b. FETCH OPEN PO SUPPLY — a Purchase Order raised directly (bypassing
    # MR entirely) also already covers part of the need. Without this,
    # "Demand" kept asking for the full shortfall even after a PO was
    # already placed for it. Two independent sourcing paths, same as the
    # Item Stock & Action Plan's own RM tracking
    # (get_item_stock_details_bulk): a direct-buy Purchase Order Item, or raw
    # material already allocated to a subcontracting PO via the custom
    # Purchase Order Raw Material Source table — both add, never replace
    # each other, and both are netted against what's already been received.
    # Same {"total_qty", "links"} shape as mr_supply_map, so the dialog can
    # show WHICH Purchase Order already covers the qty being netted off —
    # not just a smaller number with no way to verify or trace it.
    # Keyed by (item_code, warehouse, sales_order) — sales_order is None for
    # genuinely general supply (no SO tag at all), which is the only kind
    # shared across every order's need. A PO/MR raised FOR one specific
    # Sales Order must only ever offset THAT order's own shortage — without
    # this third key, a PO covering SAL-ORD-A's need for an item was
    # silently also treated as covering SAL-ORD-B's need for the same item
    # in the same warehouse, understating both orders' real, separate
    # shortages the moment they happened to want the same thing.
    po_supply_map = {}
    # Same O(1)-lookup index as mr_supply_any_so above, for the PO side.
    po_supply_any_so = {}

    def _add_po_supply(item_code, warehouse, sales_order, qty, po_name, docstatus, is_subcontracted):
        key = (item_code, warehouse, sales_order or None)
        entry = po_supply_map.setdefault(key, {"total_qty": 0.0, "links": []})
        entry["total_qty"] += flt(qty)
        entry["links"].append({"name": po_name, "docstatus": docstatus, "is_subcontracted": is_subcontracted})
        if sales_order:
            any_entry = po_supply_any_so.setdefault((item_code, warehouse), {"total_qty": 0.0, "links": []})
            any_entry["total_qty"] += flt(qty)
            any_entry["links"].append({"name": po_name, "docstatus": docstatus, "is_subcontracted": is_subcontracted})

    direct_po_data = frappe.db.sql("""
        SELECT poi.item_code, poi.warehouse, poi.sales_order, po.name as po_name, po.docstatus,
               SUM(poi.qty - poi.received_qty) as open_qty
        FROM `tabPurchase Order Item` poi
        JOIN `tabPurchase Order` po ON po.name = poi.parent
        WHERE po.docstatus < 2 AND IFNULL(po.is_subcontracted, 0) = 0
          AND (poi.qty - poi.received_qty) > 0
        GROUP BY poi.item_code, poi.warehouse, poi.sales_order, po.name, po.docstatus
    """, as_dict=True)
    for d in direct_po_data:
        _add_po_supply(d.item_code, d.warehouse, d.sales_order, d.open_qty, d.po_name, d.docstatus, False)

    subcontract_po_data = frappe.db.sql("""
        SELECT source.raw_material_item as item_code, po.name as po_name, po.docstatus, po.is_subcontracted,
               SUM(source.order_for_rm * IF(poi.qty > 0, (poi.qty - poi.received_qty) / poi.qty, 0)) as open_qty
        FROM `tabPurchase Order Raw Material Source` source
        JOIN `tabPurchase Order Item` poi ON poi.parent = source.parent AND poi.item_code = source.raw_material_item
        JOIN `tabPurchase Order` po ON po.name = source.parent
        WHERE po.docstatus < 2
        GROUP BY source.raw_material_item, po.name, po.docstatus, po.is_subcontracted
        HAVING open_qty > 0
    """, as_dict=True)
    for d in subcontract_po_data:
        # This table's own name suggests "always a subcontract PO", but a
        # plain direct-buy PO can carry these earmarking rows too — trust the
        # Purchase Order's own is_subcontracted field, not the table it came
        # from, or a fully-received direct RM purchase shows the "SC" badge
        # and reads as "raw material for a subcontract job" when it's really
        # just a normal purchase that already arrived. HAVING open_qty > 0
        # above also drops any allocation that's already fully received —
        # same "don't list what's already resolved" rule as the direct-PO
        # and MR supply queries above, which already filter on this. No
        # single sales_order here by design — this feeds only the RM
        # consolidated view below, which already aggregates demand across
        # every order that needs the raw material, not one order at a time.
        _add_po_supply(d.item_code, None, None, d.open_qty, d.po_name, d.docstatus, bool(d.is_subcontracted))

    # NOTE: a finished good already ordered on an existing subcontracted PO
    # is NOT, by itself, proof that nothing further needs sourcing for this
    # line — the resulting FG can still fall short of the line's full qty
    # (e.g. some of it sent on again for embroidery finishing), and "was a
    # PO raised" has no way to see that, only live stock does. val["shortage"]
    # below is already stock-based (val["available"], from bin_map, nets out
    # reservations and this order's own picks) so it already reflects
    # whatever a subcontract PO actually produced — no separate
    # "already subcontracted" carve-out needed on top of that.

    def _po_supply_for(item_code, warehouse, sales_order=None, include_general=True):
        """
        Supply already committed toward `item_code` in `warehouse` that may
        be netted off a shortage calculation. When `sales_order` is given
        (the per-order "Individual Purchase Requirements" case), only that
        order's own SO-specific POs plus — when include_general is True —
        genuinely general (untagged) ones count; never a different order's
        earmarked PO. When `sales_order` is omitted (the RM consolidated
        view, which already sums demand across every pending order), every
        SO-specific bucket is summed too, matching what qty_needed itself
        already aggregates.

        include_general=False is used for "Individual Purchase
        Requirements": a general PO isn't committed to any one order, so two
        different order rows both quietly counting the same untagged PO as
        their own coverage is exactly the ambiguity that caused confusion —
        it's surfaced as a separate reference instead (see general_po_qty /
        general_po_links on each standard row) rather than silently reducing
        Net Need.
        """
        result = {"qty": 0.0, "links": []}
        general = po_supply_map.get((item_code, warehouse, None)) if include_general else None
        if general:
            result["qty"] += general["total_qty"]
            result["links"] += general["links"]
        if sales_order:
            scoped = po_supply_map.get((item_code, warehouse, sales_order))
            if scoped:
                result["qty"] += scoped["total_qty"]
                result["links"] += scoped["links"]
        else:
            any_so = po_supply_any_so.get((item_code, warehouse))
            if any_so:
                result["qty"] += any_so["total_qty"]
                result["links"] += any_so["links"]
        return result

    aggregated_so_data = {}
    rm_aggregation = {}

    for row in so_items_raw:
        key = (row.so_id, row.item_code, row.warehouse, row.bom_no or "")

        if key not in aggregated_so_data:
            aggregated_so_data[key] = {
                "so_id": row.so_id, "customer": row.customer, "customer_name": row.customer_name,
                "item_code": row.item_code, "warehouse": row.warehouse, "uom": row.uom,
                "order_qty": 0.0, "delivered": 0.0, "line_count": 0,
                "bom_no": row.bom_no, "so_item_names": [],
            }

        aggregated_so_data[key]["order_qty"] += flt(row.qty)
        aggregated_so_data[key]["delivered"] += flt(row.delivered_qty)
        aggregated_so_data[key]["line_count"] += 1
        aggregated_so_data[key]["so_item_names"].append(row.so_item_name)

    # Picked qty and pending-MR are computed in a second pass, once every
    # line belonging to each (SO, item, warehouse, bom_no) group is known.
    # The same item_code can appear twice on one Sales Order — once with a
    # BOM (built via production), once without (a plain stock line) — and
    # matching by item_code + warehouse alone would credit a Pick List or MR
    # raised for one line's shortage against the other, silently shrinking
    # (or hiding) the BOM line's real raw-material need. Scoping by the
    # exact sales_order_item this group's lines are (falling back to bom_no
    # equality for older rows that predate that link being set) keeps the
    # two lines' figures from bleeding into each other.
    # Bulk-fetch everything the per-row shortage math below needs, instead of
    # running 4 separate queries (picked qty, pending MR, other-order
    # reservations, Bin lookup) for EVERY (SO, item, warehouse) group — with
    # many pending Sales Orders that turned into thousands of individual
    # round-trips for one dialog open. The matching rules (so_item_names /
    # bom_no fallback, docstatus, status exclusions) are unchanged from the
    # per-row queries below; they're just evaluated in Python against one
    # bulk result per table instead of a fresh SQL query per row.
    all_item_codes = tuple({v["item_code"] for v in aggregated_so_data.values()}) or ("",)

    bin_rows = frappe.db.sql("""
        SELECT item_code, warehouse, actual_qty FROM `tabBin` WHERE item_code IN %(items)s
    """, {"items": all_item_codes}, as_dict=True)
    bin_map = {(r.item_code, r.warehouse): flt(r.actual_qty) for r in bin_rows}

    # Which of these sold items' stock is actually raw material bought for a
    # BOM — the same pool the Item Stock & Action Plan and the RM Pipeline
    # read, so all three surfaces agree about who owns a unit. Looked up once
    # for the whole dialog rather than per row.
    from erp_dacsinc_custom.order_flow_api import _rm_stock_pools
    fg_rm_pools = _rm_stock_pools(set(all_item_codes), MAIN_WAREHOUSE) if all_item_codes != ("",) else {}

    pick_rows_all = frappe.db.sql("""
        SELECT pli.sales_order, pli.item_code, pli.warehouse, pli.sales_order_item,
               pli.qty, pli.picked_qty, pli.delivered_qty, pl.docstatus AS pl_docstatus,
               pl.status AS pl_status, so2.status AS so_status
        FROM `tabPick List Item` pli
        INNER JOIN `tabPick List` pl ON pli.parent = pl.name
        LEFT JOIN `tabSales Order` so2 ON so2.name = pli.sales_order
        WHERE pli.item_code IN %(items)s AND pl.docstatus < 2
    """, {"items": all_item_codes}, as_dict=True)
    pick_by_item_wh = {}
    for r in pick_rows_all:
        pick_by_item_wh.setdefault((r.item_code, r.warehouse), []).append(r)

    mr_rows_bulk_args = {"items": all_item_codes}
    mr_rows_bulk_exclude = ""
    if exclude_mr:
        mr_rows_bulk_exclude = " AND parent.name != %(exclude)s"
        mr_rows_bulk_args["exclude"] = exclude_mr

    mr_rows_all = frappe.db.sql(f"""
        SELECT child.parent as name, child.item_code, child.sales_order, child.sales_order_item,
               child.bom_no, parent.status, parent.docstatus, child.qty, child.ordered_qty
        FROM `tabMaterial Request Item` child
        INNER JOIN `tabMaterial Request` parent ON child.parent = parent.name
        WHERE child.item_code IN %(items)s AND parent.docstatus < 2
        {mr_rows_bulk_exclude}
    """, mr_rows_bulk_args, as_dict=True)
    mr_rows_by_item = {}
    for r in mr_rows_all:
        mr_rows_by_item.setdefault(r.item_code, []).append(r)

    for val in aggregated_so_data.values():
        so_item_names = set(val["so_item_names"]) or {""}
        bom_no = val["bom_no"] or ""
        item_wh_key = (val["item_code"], val["warehouse"])

        picked_qty = 0.0
        # Stock already held by a Pick List for a DIFFERENT Sales Order isn't
        # actually free for this one — same "truly available" concept
        # get_item_stock_details_bulk already applies (picked_for_others_qty
        # / draft_qty_for_others) via its own conflict_details query. Without
        # this, a unit sitting in Bin but already reserved for someone else's
        # order (submitted-but-undelivered pick, or a draft pick) understated
        # this order's real shortage — exactly how SAL-ORD-2026-00105 showed
        # 21 needed instead of the correct 22 while 1 unit was held in a
        # draft Pick List for SAL-ORD-2026-00104.
        reserved_for_others = 0.0
        for r in pick_by_item_wh.get(item_wh_key, []):
            if r.sales_order == val["so_id"]:
                if (r.sales_order_item in so_item_names) or (not r.sales_order_item):
                    picked_qty += flt(r.qty)
            elif (r.pl_status or "") not in ("Completed", "Cancelled") \
                    and (r.so_status or "") not in ("Closed", "Completed"):
                if r.pl_docstatus == 1:
                    reserved_for_others += max(flt(r.picked_qty) - flt(r.delivered_qty), 0)
                else:
                    reserved_for_others += flt(r.qty)

        mr_rows = [
            m for m in mr_rows_by_item.get(val["item_code"], [])
            if m.sales_order == val["so_id"] and (
                (m.sales_order_item in so_item_names)
                or (not m.sales_order_item and (m.bom_no or "") == bom_no)
            )
        ]
        pending_on_mr = sum(max(flt(m.qty) - flt(m.ordered_qty), 0) for m in mr_rows)

        val["picked"] = picked_qty
        val["on_request_pending"] = pending_on_mr
        val["mr_links"] = [{"name": m.name, "status": m.status, "docstatus": m.docstatus} for m in mr_rows]
        raw_available = bin_map.get(item_wh_key, 0.0)

        # Also exclude THIS order's own picked_qty — a Pick List (draft or
        # submitted-but-undelivered) never decrements Bin.actual_qty, so a
        # unit already reserved for this exact order via `picked` is STILL
        # sitting in raw_available too. Without this, the same physical unit
        # got subtracted twice — once as "picked", once as "available stock"
        # — understating the real shortage by however much was picked (here,
        # SAL-ORD-2026-00104 showed 18 needed instead of the correct 19,
        # matching get_item_stock_details_bulk's fg_shortfall, which only
        # ever subtracts stock once).
        # Stock of this same item bought as RAW MATERIAL for a BOM is on the
        # shelf but spoken for by a Subcontract PO, so it cannot also satisfy
        # a sold line of that item — exactly the reservation
        # get_item_stock_details_bulk applies for the Item Stock & Action Plan
        # (rm_earmarked_qty). Counting it as available here made this dialog
        # under-request: it netted material off the demand that the BOM was
        # already waiting to consume, so the shortage it showed was smaller
        # than the real one and the order stayed short after the MR was raised.
        val["rm_earmarked"] = flt(sum(
            q for q in (((fg_rm_pools.get(val["item_code"]) or {}).get("earmarked") or {}).values())
            if flt(q) > 0.001), 3)
        val["available"] = max(0, raw_available - reserved_for_others - flt(picked_qty)
                               - val["rm_earmarked"])

    standard_results = []
    bom_vals_with_shortage = []
    for val in aggregated_so_data.values():
        # Available stock already covers part of the need (it should be
        # picked, not re-requested) — feeds directly into the BOM explosion
        # factor too, so a BOM item partly covered by its own finished-good
        # stock now correctly explodes RM demand for only what still needs
        # producing. Pending PO supply matters here too: a Purchase Order
        # raised directly for this item (bypassing MR) already covers part
        # of it, same as on_request_pending already does for MRs — but ONLY
        # when it's actually earmarked for THIS order (include_general=False):
        # a general/untagged PO isn't committed to any one order, so Net Need
        # must not be silently reduced by it here. It's still surfaced
        # separately (general_po_qty/general_po_links) so the user knows it
        # exists without the dialog assuming it's theirs to use.
        po_supply = _po_supply_for(val["item_code"], val["warehouse"], val["so_id"], include_general=False)
        val["po_pending"] = po_supply["qty"]
        val["po_links"] = po_supply["links"]

        general_po = po_supply_map.get((val["item_code"], val["warehouse"], None), {"total_qty": 0.0, "links": []})
        val["general_po_qty"] = flt(general_po["total_qty"])
        val["general_po_links"] = general_po["links"]

        val["shortage"] = max(
            flt(val["order_qty"]) - flt(val["picked"]) - flt(val["on_request_pending"])
            - flt(val["available"]) - val["po_pending"], 0)

        # This dialog lists work to DO: only a line that still needs
        # requesting belongs here. Once stock, picks, an outstanding MR and
        # any PO already cover it, a row with a Net Need of 0 is nothing but
        # noise — the coverage that closed it is visible on the Sales Order's
        # own Item Stock & Action Plan, which is where "where did the
        # outstanding qty go" is answered.
        if not val["bom_no"]:
            if val["shortage"] > 0:
                standard_results.append(val)
        elif val["shortage"] > 0:
            bom_vals_with_shortage.append(val)

    # Bulk-fetch BOM reference qty + exploded RM lines for every BOM that
    # actually needs producing, instead of one frappe.get_doc/get_all pair
    # per Sales Order row — many rows across many orders often share the
    # same handful of BOMs, so this turns O(pending SO rows) fetches into
    # O(distinct BOMs). RM Bin availability is batched the same way: every
    # distinct (item_code, warehouse) an exploded line can land in is looked
    # up once, not once per first SO row that happens to reach it.
    bom_nos_needed = tuple({v["bom_no"] for v in bom_vals_with_shortage}) or ("",)
    bom_qty_map = {
        b.name: flt(b.quantity) for b in frappe.get_all(
            "BOM", filters={"name": ["in", bom_nos_needed]}, fields=["name", "quantity"])
    }
    bom_explosion_map = {}
    for exp in frappe.get_all(
        "BOM Explosion Item", filters={"parent": ["in", bom_nos_needed]},
        fields=["parent", "item_code", "stock_qty", "stock_uom", "source_warehouse"],
    ):
        bom_explosion_map.setdefault(exp.parent, []).append(exp)

    rm_bin_keys = set()
    for val in bom_vals_with_shortage:
        for exp in bom_explosion_map.get(val["bom_no"], []):
            rm_bin_keys.add((exp.item_code, exp.source_warehouse or val["warehouse"]))
    rm_bin_item_codes = tuple({k[0] for k in rm_bin_keys}) or ("",)
    rm_bin_rows = frappe.db.sql("""
        SELECT item_code, warehouse, actual_qty FROM `tabBin` WHERE item_code IN %(items)s
    """, {"items": rm_bin_item_codes}, as_dict=True)
    rm_bin_map = {(r.item_code, r.warehouse): flt(r.actual_qty) for r in rm_bin_rows}

    # Raw material already SENT to a jobber for an order's finished good and
    # not consumed yet — covers that order's need, exactly as the SO RM
    # table's "In Process at Jobber" does. Same apportioning as
    # get_item_stock_details_bulk (this order's share of the PO's fg qty),
    # batched for every order at once: {(so, fg_item, rm): qty}.
    rm_jobber_map = {}
    if bom_vals_with_shortage:
        for d in frappe.db.sql("""
            SELECT sosi.rm_item_code AS rm, this_so.sales_order AS so, this_so.fg_item AS fg,
                   SUM((sosi.supplied_qty - sosi.consumed_qty - sosi.returned_qty)
                       * this_so.so_fg_qty / po_fg_totals.total_fg_qty) AS qty
            FROM `tabSubcontracting Order Supplied Item` sosi
            JOIN `tabSubcontracting Order` sco ON sco.name = sosi.parent AND sco.docstatus = 1
            JOIN (
                SELECT parent, sales_order, fg_item, SUM(fg_item_qty) AS so_fg_qty
                FROM `tabPurchase Order Item`
                WHERE fg_item_qty > 0 AND IFNULL(sales_order, '') != ''
                GROUP BY parent, sales_order, fg_item
            ) this_so ON this_so.parent = sco.purchase_order
            JOIN (
                SELECT parent, fg_item, SUM(fg_item_qty) AS total_fg_qty
                FROM `tabPurchase Order Item`
                WHERE fg_item_qty > 0 AND IFNULL(sales_order, '') != ''
                GROUP BY parent, fg_item
            ) po_fg_totals ON po_fg_totals.parent = sco.purchase_order AND po_fg_totals.fg_item = this_so.fg_item
            WHERE this_so.sales_order IN %(sos)s
            GROUP BY sosi.rm_item_code, this_so.sales_order, this_so.fg_item
        """, {"sos": tuple({v["so_id"] for v in bom_vals_with_shortage})}, as_dict=1):
            rm_jobber_map[(d.so, d.fg, d.rm)] = max(0.0, flt(d.qty, 3))

    for val in bom_vals_with_shortage:
        bom_qty = flt(bom_qty_map.get(val["bom_no"]))
        factor = val["shortage"] / bom_qty
        exploded = bom_explosion_map.get(val["bom_no"], [])
        for exp in exploded:
            rm_wh = exp.source_warehouse or val['warehouse']
            rm_key = (exp.item_code, rm_wh)
            if rm_key not in rm_aggregation:
                # open_supply_qty/mr_links (and po_supply_qty/po_links
                # below) are filled in the final pass once every
                # linked order for this RM is known — they now depend
                # on WHICH orders are involved (see _mr_supply_for /
                # _po_supply_for), not just the raw item+warehouse.
                rm_aggregation[rm_key] = {
                    "item_code": exp.item_code, "warehouse": rm_wh, "uom": exp.stock_uom,
                    "available": rm_bin_map.get(rm_key, 0.0),
                    "qty_needed": 0.0, "linked_orders": [],
                    "open_supply_qty": 0.0, "mr_links": [],
                }
            # Per-1-finished-good ratio, normalized by the BOM's own
            # reference quantity (not just the raw BOM Explosion Item
            # row, which is only "per unit" when the BOM's quantity
            # happens to be 1) — exposed so the dialog can show the
            # calculator (qty-to-make x per-unit = total), not just
            # the already-computed total with no way to verify it.
            bom_qty_per_unit = flt(exp.stock_qty) / bom_qty if bom_qty else 0
            contribution = flt(exp.stock_qty) * factor
            rm_aggregation[rm_key]["qty_needed"] += contribution

            # Each linked order's own share of the need, not just its
            # name — a Material Request built from this RM row needs a
            # per-order qty to split into properly-referenced lines
            # (see process_submission in material_request.js), since a
            # single sales_order field can't cover a many-orders-to-one
            # RM row.
            linked = rm_aggregation[rm_key]["linked_orders"]
            existing_link = next((o for o in linked if o["name"] == val["so_id"]), None)
            jobber_here = min(contribution, rm_jobber_map.get((val["so_id"], val["item_code"], exp.item_code), 0.0))
            if existing_link:
                existing_link["qty"] += contribution
                existing_link["so_jobber_qty"] = flt(existing_link.get("so_jobber_qty")) + jobber_here
                existing_link["fg_order_qty"] = flt(existing_link.get("fg_order_qty")) + flt(val["order_qty"])
                existing_link["fg_covered"] = flt(existing_link.get("fg_covered")) + max(0, flt(val["order_qty"]) - flt(val["shortage"]))
            else:
                # This exact order's OWN tagged MR/PO supply for this
                # raw material (general/untagged supply is handled
                # separately at the RM row level, see the final pass
                # below) — lets the dialog recompute Pending MR/PO
                # live as orders are ticked/unticked, instead of a
                # fixed aggregate that silently used one order's
                # dedicated supply to cover a DIFFERENT, unrelated
                # order the moment that other order was unticked.
                so_mr = _mr_supply_for(exp.item_code, rm_wh, val["so_id"])
                so_po = _po_supply_for(exp.item_code, rm_wh, val["so_id"])
                general_mr_here = mr_supply_map.get((exp.item_code, rm_wh, None), {"total_qty": 0.0})
                general_po_here = po_supply_map.get((exp.item_code, rm_wh, None), {"total_qty": 0.0})
                linked.append({
                    "name": val["so_id"], "customer_name": val["customer_name"], "qty": contribution,
                    "fg_item_code": val["item_code"], "fg_qty": val["shortage"],
                    # Raw ordered qty and how much of it is already
                    # covered (stock/picks/MR/PO on the finished good
                    # itself) — without these the dialog only ever
                    # showed the already-netted fg_qty with no way to
                    # see why it was lower than what was actually
                    # ordered, which read as a wrong/missing amount
                    # rather than the FG's own coverage already
                    # reducing how much still needs producing.
                    "fg_order_qty": val["order_qty"],
                    "fg_covered": max(0, flt(val["order_qty"]) - flt(val["shortage"])),
                    "bom_qty_per_unit": bom_qty_per_unit,
                    "so_mr_qty": max(0, flt(so_mr["qty"]) - flt(general_mr_here["total_qty"])),
                    "so_po_qty": max(0, flt(so_po["qty"]) - flt(general_po_here["total_qty"])),
                    "so_jobber_qty": jobber_here,
                })

    # Raw material currently OUTSTANDING at a subcontractor (sent but not yet
    # consumed into a Subcontracting Receipt), company-wide, across every
    # Sales Order — purely informational (available/qty_needed above already
    # read live Bin stock, so final_shortage below is already correct); this
    # just explains WHY Stock is lower than a bulk purchase would otherwise
    # suggest, the same clarity gap flagged on the Item Stock & Action Plan's
    # own "Outstanding at Jobber" column. Once a transfer is consumed it has
    # already turned into that other order's finished-good stock — a
    # completed, unrelated transaction — so this reads Subcontracting Order
    # Supplied Item's own supplied/consumed/returned ledger, not just every
    # transfer ever made.
    rm_transferred_map = {}
    if rm_aggregation:
        rm_item_codes_for_transfer = tuple({k[0] for k in rm_aggregation.keys()}) or ("",)
        rm_transfer_rows = frappe.db.sql("""
            SELECT sosi.rm_item_code as item_code,
                   SUM(sosi.supplied_qty - sosi.consumed_qty - sosi.returned_qty) as outstanding_qty
            FROM `tabSubcontracting Order Supplied Item` sosi
            JOIN `tabSubcontracting Order` sco ON sco.name = sosi.parent AND sco.docstatus = 1
            WHERE sosi.rm_item_code IN %s
            GROUP BY sosi.rm_item_code
        """, (rm_item_codes_for_transfer,), as_dict=True)
        rm_transferred_map = {r.item_code: flt(r.outstanding_qty, 2) for r in rm_transfer_rows}

    # Per-order stock, from the SAME pools the Sales Order's RM table reads:
    # each linked order may use only its OWN reserved raw material plus
    # unclaimed stock (shared, handed out once). The shelf total used to be
    # netted off every order combined, so SAL-ORD-2026-00147's own 60 Fabric
    # blue "covered" SAL-ORD-2026-00146 as well, and 00147 was listed even
    # though its RM table said Covered. An order whose own stock + own MR/PO
    # already covers its share is dropped from the row — nothing to request
    # for it — and a row with no orders left is dropped too.
    rm_main_codes = {k[0] for k in rm_aggregation if k[1] == MAIN_WAREHOUSE}
    rm_order_pools = _rm_stock_pools(rm_main_codes, MAIN_WAREHOUSE) if rm_main_codes else {}
    for rm_key in list(rm_aggregation.keys()):
        rm = rm_aggregation[rm_key]
        pool = rm_order_pools.get(rm_key[0]) if rm_key[1] == MAIN_WAREHOUSE else None
        general_mr_here = flt(mr_supply_map.get((rm_key[0], rm_key[1], None), {"total_qty": 0.0})["total_qty"])
        general_po_here = flt(po_supply_map.get((rm_key[0], rm_key[1], None), {"total_qty": 0.0})["total_qty"])
        free_left = max(0.0, flt(pool.get("free", 0))) if pool else flt(rm["available"])
        kept = []
        for o in rm["linked_orders"]:
            # Already at the jobber for this order first, then its own stock.
            o["so_jobber_qty"] = flt(min(flt(o.get("so_jobber_qty")), flt(o["qty"])), 3)
            need_after_jobber = flt(o["qty"]) - o["so_jobber_qty"]
            own_left = flt((pool.get("earmarked") or {}).get(o["name"], 0)) if pool else 0.0
            take_own = min(own_left, need_after_jobber)
            take_free = min(free_left, need_after_jobber - take_own)
            free_left -= take_free
            o["so_stock_qty"] = flt(take_own + take_free, 3)
            o["net_qty"] = flt(max(0.0, flt(o["qty"]) - o["so_jobber_qty"] - o["so_stock_qty"]
                                   - flt(o.get("so_mr_qty")) - flt(o.get("so_po_qty"))), 3)
            if o["net_qty"] > 0.001:
                kept.append(o)
        if not kept:
            del rm_aggregation[rm_key]
            continue
        rm["linked_orders"] = kept
        rm["qty_needed"] = flt(sum(flt(o["qty"]) for o in kept), 3)
        rm["available"] = flt(sum(o["so_stock_qty"] for o in kept), 3)
        rm["jobber_qty"] = flt(sum(o["so_jobber_qty"] for o in kept), 3)
        rm["reserved_for_others"] = {
            so: flt(q, 3) for so, q in ((pool or {}).get("earmarked") or {}).items()
            if flt(q) > 0.001 and so not in {o["name"] for o in kept}}
        rm["_so_mr_total"] = sum(flt(o.get("so_mr_qty")) for o in kept) + general_mr_here
        rm["_so_po_total"] = sum(flt(o.get("so_po_qty")) for o in kept) + general_po_here

    for rm_key, rm in rm_aggregation.items():
        rm["sent_to_jobber_qty"] = rm_transferred_map.get(rm_key[0], 0.0)

        # What's already on hand, plus any pending PO (raised directly,
        # bypassing MR) or pending MR, all cover part of the need before
        # anything new gets requested — the stock and PO legs were missing
        # entirely, so the dialog kept proposing the FULL need even after
        # stock covered some of it, or a PO was already placed for it.
        # These aggregate figures (every linked order's own supply, plus
        # anything general) match the default "every order ticked" state;
        # general_mr_qty/general_po_qty are exposed too so the client can
        # recompute live as orders are unticked — see so_mr_qty/so_po_qty on
        # each linked order above.
        mr_supply = _mr_supply_for(rm_key[0], rm_key[1])
        rm["open_supply_qty"] = mr_supply["qty"]
        rm["mr_links"] = mr_supply["links"]

        po_supply = _po_supply_for(rm_key[0], rm_key[1])
        rm["po_supply_qty"] = po_supply["qty"]
        rm["po_links"] = po_supply["links"]

        general_mr = mr_supply_map.get((rm_key[0], rm_key[1], None), {"total_qty": 0.0})
        general_po = po_supply_map.get((rm_key[0], rm_key[1], None), {"total_qty": 0.0})
        rm["general_mr_qty"] = flt(general_mr["total_qty"])
        rm["general_po_qty"] = flt(general_po["total_qty"])

        # Only supply that belongs to the listed orders (or to no order).
        rm["open_supply_qty"] = flt(rm.pop("_so_mr_total"), 3)
        rm["po_supply_qty"] = flt(rm.pop("_so_po_total"), 3)
        rm["final_shortage"] = max(
            rm["qty_needed"] - flt(rm.get("jobber_qty")) - flt(rm["available"])
            - rm["open_supply_qty"] - rm["po_supply_qty"], 0)

    return {"standard": standard_results, "raw": list(rm_aggregation.values())}



import frappe

@frappe.whitelist()
def get_so_mr_summary(sales_order):
    # Fetch all Material Requests linked to this SO through their items
    # We group by name to avoid duplicates if multiple items are in one MR
    mrs = frappe.db.sql("""
        SELECT 
            parent.name, 
            parent.transaction_date, 
            parent.material_request_type, 
            parent.status, 
            parent.docstatus
        FROM `tabMaterial Request` parent
        JOIN `tabMaterial Request Item` child ON child.parent = parent.name
        WHERE child.sales_order = %s AND parent.docstatus < 2
        GROUP BY parent.name
        ORDER BY parent.creation DESC
    """, (sales_order), as_dict=True)

    return mrs



import frappe
from frappe.utils import getdate, nowdate
import json

@frappe.whitelist()
def create_material_request_custom(items, company, sales_order_name, is_subcontracted=0):
    # If items come as a string from JS, parse them
    if isinstance(items, str):
        items = json.loads(items)
        
    today = nowdate()
    
    mr = frappe.new_doc("Material Request")
    mr.material_request_type = "Purchase"
    mr.transaction_date = today
    mr.company = company
    mr.custom_is_subcontracted = is_subcontracted # Matching your custom logic
    
    for it in items:
        # THE DATE FIX: 
        # Reqd by Date (schedule_date) cannot be before Transaction Date (today)
        target_date = it.get('schedule_date')
        if not target_date or getdate(target_date) < getdate(today):
            target_date = today

        mr.append("items", {
            "item_code": it.get('item_code'),
            # Linking the specific Sales Order LINE (not just the order) is
            # what makes this request count as coverage for that line and
            # brings it inside guard_mr_item_not_over_so_need's cap. Only set
            # when the caller could attribute it to exactly one line.
            "sales_order_item": it.get('sales_order_item') or None,
            "qty": it.get('qty'),
            "warehouse": it.get('warehouse'),
            "schedule_date": target_date, # Validated Date
            "uom": it.get('uom'),
            "bom_no": it.get('bom_no'),
            "sales_order": sales_order_name,
            # Passed through when the caller knows (the Raw Material MR /
            # Finished Item MR collectors both state it). Left blank otherwise,
            # so set_procurement_purpose falls back to inferring it.
            "custom_procurement_purpose": it.get('custom_procurement_purpose') or None,
            # the item's own description (as the form fills it) — never an auto text: users type their own
            "description": it.get('description') or frappe.get_cached_value("Item", it.get('item_code'), "description")
        })
    
    mr.insert()
    # mr.submit() # Uncomment this if you want it automatically submitted
    
    return mr.name



import frappe
from frappe.utils import flt

# 1. Custom Link Field Dropdown Query
@frappe.whitelist()
@frappe.validate_and_sanitize_search_inputs
def item_with_active_bom_query(doctype, txt, searchfield, start, page_len, filters):
    # This SQL strictly returns items that have a Default, Active, and Submitted BOM
    search_condition = ""
    if txt:
        search_condition = "AND (item.name LIKE %(txt)s OR item.item_name LIKE %(txt)s)"

    query = f"""
        SELECT item.name, item.item_name, item.description
        FROM `tabItem` item
        WHERE item.disabled = 0
          AND item.is_stock_item = 1
          AND EXISTS (
              SELECT 1 FROM `tabBOM` bom 
              WHERE bom.item = item.name 
                AND bom.is_active = 1 
                AND bom.is_default = 1
                AND bom.docstatus = 1
          )
          {search_condition}
        ORDER BY item.name ASC
        LIMIT %(start)s, %(page_len)s
    """
    
    return frappe.db.sql(query, {
        'txt': '%' + txt + '%',
        'start': start,
        'page_len': page_len
    })

import frappe
from frappe.utils import flt, cint

@frappe.whitelist()
def get_custom_bom_data(item_code, qty):
    if not item_code:
        return {"status": "error", "message": "No item code selected."}

    # strictly an integer, minimum 1
    target_qty = cint(qty) if qty else 1 

    # 1. Get Default & Active BOM specifically mapped to this item
    bom_name = frappe.db.get_value("BOM", {
        "item": item_code,
        "is_active": 1,
        "docstatus": 1
    }, "name", order_by="is_default desc")

    if not bom_name:
        return {"status": "error", "message": "No active and default BOM found."}

    # 2. IMPORTANT: Lookup the linked "Subcontracting BOM" to get service conversions
    sub_bom = frappe.db.get_value("Subcontracting BOM", {
        "finished_good": item_code,
        "finished_good_bom": bom_name,
        "is_active": 1,
    }, ["name", "service_item", "finished_good_qty", "service_item_qty"], as_dict=True)

    if not sub_bom:
        return {"status": "error", "message": "No Active Subcontracting BOM found mapping this FG."}

    bom_doc = frappe.get_doc("BOM", bom_name)
    base_qty = flt(bom_doc.quantity) or 1.0

    items = []
    for rm in bom_doc.items:
        # Strict logic per unit
        req_per_unit = flt(rm.stock_qty) / base_qty
        
        items.append({
            "item_code": rm.item_code,
            "item_name": rm.item_name,
            "uom": rm.stock_uom,
            "req_per_unit": req_per_unit
            # Note: total_req will be calculated dynamically on Frontend instantly!
        })

    return {
        "status": "success",
        "bom_name": bom_name,
        "subcontracting_bom": sub_bom,  # Sending to JS
        "items": items
    }




# import frappe
# from frappe.utils import flt

# @frappe.whitelist()
# def sync_standard_and_pos_prices():
#     standard_price_list = "Standard Selling"
#     pos_price_list = "POS Price"

#     batch_size = 500
#     start = 0
#     total_processed = 0

#     while True:
#         items = frappe.get_all(
#             "Item",
#             fields=["name", "custom_standard_selling_price", "custom_tax_rate"],
#             limit_start=start,
#             limit_page_length=batch_size
#         )

#         if not items:
#             break

#         for item in items:
#             item_code = item.name
#             base_price = flt(item.custom_standard_selling_price)

#             # If price is 0 → set 10
#             if base_price == 0:
#                 base_price = 10
#                 frappe.db.set_value(
#                     "Item",
#                     item_code,
#                     "custom_standard_selling_price",
#                     10
#                 )

#             # Extract tax %
#             tax_rate = 0
#             tax_rate_str = item.custom_tax_rate or ""

#             if "%" in tax_rate_str:
#                 try:
#                     tax_rate = flt(tax_rate_str.split("%")[0].split()[-1])
#                 except:
#                     tax_rate = 0

#             tax_amount = base_price * tax_rate / 100
#             final_pos_rate = base_price - tax_amount  # your logic

#             # STANDARD SELLING
#             std_ip = frappe.db.get_value(
#                 "Item Price",
#                 {"item_code": item_code, "price_list": standard_price_list}
#             )

#             if std_ip:
#                 frappe.db.set_value("Item Price", std_ip, "price_list_rate", base_price)
#             else:
#                 frappe.get_doc({
#                     "doctype": "Item Price",
#                     "item_code": item_code,
#                     "price_list": standard_price_list,
#                     "price_list_rate": base_price
#                 }).insert(ignore_permissions=True)

#             # POS PRICE
#             pos_ip = frappe.db.get_value(
#                 "Item Price",
#                 {"item_code": item_code, "price_list": pos_price_list}
#             )

#             if pos_ip:
#                 frappe.db.set_value("Item Price", pos_ip, "price_list_rate", final_pos_rate)
#             else:
#                 frappe.get_doc({
#                     "doctype": "Item Price",
#                     "item_code": item_code,
#                     "price_list": pos_price_list,
#                     "price_list_rate": final_pos_rate
#                 }).insert(ignore_permissions=True)

#             total_processed += 1

#         frappe.db.commit()
#         start += batch_size

#     return f"Processed {total_processed} items successfully."



# import frappe
# from frappe.utils import flt

# # -----------------------------------------
# # Button Trigger Method
# # -----------------------------------------
# @frappe.whitelist()
# def start_item_price_sync():
#     frappe.enqueue(
#         "erp_dacsinc_custom.custom_script.sync_standard_and_pos_prices",
#         queue="long",
#         timeout=6000
#     )
#     return "Price sync started in background. You can continue working."


# # -----------------------------------------
# # Background Worker Function
# # -----------------------------------------
# @frappe.whitelist()
# def sync_standard_and_pos_prices():
#     standard_price_list = "Standard Selling"
#     pos_price_list = "POS Price"

#     batch_size = 500
#     start = 0
#     total_processed = 0

#     while True:
#         items = frappe.get_all(
#             "Item",
#             fields=["name", "custom_standard_selling_price", "custom_tax_rate"],
#             limit_start=start,
#             limit_page_length=batch_size
#         )

#         if not items:
#             break

#         for item in items:
#             item_code = item.name
#             base_price = flt(item.custom_standard_selling_price)

#             # If 0 → set 10
#             if base_price == 0:
#                 base_price = 10
#                 frappe.db.set_value(
#                     "Item",
#                     item_code,
#                     "custom_standard_selling_price",
#                     10
#                 )

#             # Tax extraction
#             tax_rate = 0
#             tax_rate_str = item.custom_tax_rate or ""

#             if "%" in tax_rate_str:
#                 try:
#                     tax_rate = flt(tax_rate_str.split("%")[0].split()[-1])
#                 except:
#                     tax_rate = 0

#             tax_amount = base_price * tax_rate / 100
#             final_pos_rate = base_price - tax_amount  # your logic

#             # STANDARD SELLING
#             upsert_price(item_code, standard_price_list, base_price)

#             # POS PRICE
#             upsert_price(item_code, pos_price_list, final_pos_rate)

#             total_processed += 1

#         frappe.db.commit()
#         start += batch_size

#     frappe.logger().info(f"Item Price Sync Completed. Total: {total_processed}")


# # -----------------------------------------
# # Helper Function (Cleaner Code)
# # -----------------------------------------
# def upsert_price(item_code, price_list, rate):
#     ip = frappe.db.get_value(
#         "Item Price",
#         {"item_code": item_code, "price_list": price_list}
#     )

#     if ip:
#         frappe.db.set_value("Item Price", ip, "price_list_rate", rate)
#     else:
#         frappe.get_doc({
#             "doctype": "Item Price",
#             "item_code": item_code,
#             "price_list": price_list,
#             "price_list_rate": rate
#         }).insert(ignore_permissions=True)

import frappe
from frappe.utils import now, random_string

def share_notification_settings(doc, method=None):
    """
    Auto-shares Notification Settings via direct SQL.
    This BYPASSES the 'You need to have Share permission' error.
    """
    target_user = "anuj@dacsinc.in"

    # 1. Do not share with self
    if doc.name == target_user:
        return

    try:
        # 2. Check if the Share record already exists
        # This prevents duplicate primary key errors
        exists = frappe.db.exists("DocShare", {
            "share_doctype": "Notification Settings",
            "share_name": doc.name,
            "user": target_user
        })

        if not exists:
            # 3. Create a unique ID for the new Share record
            new_name = random_string(10)
            
            # 4. Use Raw SQL Insert
            # This skips the DocType validation logic completely.
            # We hardcode Administrator as owner to ensure maximum permission.
            frappe.db.sql("""
                INSERT INTO `tabDocShare` 
                (name, creation, modified, modified_by, owner, docstatus, 
                share_doctype, share_name, user, `read`, `write`, `share`, `everyone`) 
                VALUES 
                (%s, %s, %s, 'Administrator', 'Administrator', 0, 
                'Notification Settings', %s, %s, 1, 1, 1, 0)
            """, (new_name, now(), now(), doc.name, target_user))

            # 5. Commit immediately so it sticks to the database
            frappe.db.commit()

    except Exception:
        # If it fails, log the full error so you can see it in Error Logs
        frappe.log_error(title="SQL Auto-Share Failed", message=frappe.get_traceback())

import frappe
from frappe.utils import flt


# =====================================================
# BUTTON TRIGGER METHOD (Starts Background Job)
# =====================================================
@frappe.whitelist()
def start_item_price_sync():
    frappe.enqueue(
        "erp_dacsinc_custom.custom_script.sync_standard_and_pos_prices",
        queue="long",
        timeout=6000
    )
    return "Item Price Sync started in background."


# =====================================================
# MAIN BACKGROUND FUNCTION
# =====================================================
@frappe.whitelist()
def sync_standard_and_pos_prices():

    standard_price_list = "Standard Selling"
    pos_price_list = "POS Price"

    batch_size = 500
    start = 0
    total_processed = 0

    while True:
        items = frappe.get_all(
            "Item",
            filters={
                "has_variants": 0,  # Ignore template items
                "custom_standard_selling_price": ["in", [0, 10]]
            },
            fields=[
                "name",
                "custom_standard_selling_price",
                "custom_tax_rate"
            ],
            limit_start=start,
            limit_page_length=batch_size
        )

        if not items:
            break

        for item in items:
            item_code = item.name
            base_price = flt(item.custom_standard_selling_price)

            # -----------------------------------------
            # If price is 0 → set to 10
            # -----------------------------------------
            if base_price == 0:
                base_price = 10
                frappe.db.set_value(
                    "Item",
                    item_code,
                    "custom_standard_selling_price",
                    10
                )

            # -----------------------------------------
            # Extract tax %
            # -----------------------------------------
            tax_rate = 0
            tax_rate_str = item.custom_tax_rate or ""

            if "%" in tax_rate_str:
                try:
                    tax_rate = flt(
                        tax_rate_str.split("%")[0].split()[-1]
                    )
                except:
                    tax_rate = 0

            tax_amount = base_price * tax_rate / 100
            final_pos_rate = base_price - tax_amount   # your logic

            # -----------------------------------------
            # Update Standard Selling Price
            # -----------------------------------------
            upsert_price(item_code, standard_price_list, base_price)

            # -----------------------------------------
            # Update POS Price
            # -----------------------------------------
            upsert_price(item_code, pos_price_list, final_pos_rate)

            total_processed += 1

        frappe.db.commit()
        start += batch_size

    frappe.logger().info(
        f"Item Price Sync Completed. Total Processed: {total_processed}"
    )


# =====================================================
# HELPER FUNCTION (Create or Update Item Price)
# =====================================================
def upsert_price(item_code, price_list, rate):

    ip_name = frappe.db.get_value(
        "Item Price",
        {
            "item_code": item_code,
            "price_list": price_list
        }
    )

    if ip_name:
        frappe.db.set_value(
            "Item Price",
            ip_name,
            "price_list_rate",
            rate
        )
    else:
        frappe.get_doc({
            "doctype": "Item Price",
            "item_code": item_code,
            "price_list": price_list,
            "price_list_rate": rate
        }).insert(ignore_permissions=True)



import frappe
from frappe import _, get_print

@frappe.whitelist()
def download_quotation_pdf(quotation):
    if not quotation:
        frappe.throw(_("Quotation is required"))

    # Fetch document and verify user read permission
    doc = frappe.get_doc("Quotation", quotation)
    doc.check_permission("read")

    # Generate PDF directly using imported get_print
    pdf = get_print(
        doctype="Quotation",
        name=quotation,
        print_format="Quotation print format 7Apr",
        letterhead="DAC Letter Header quotation",
        no_letterhead=0,
        as_pdf=True
    )

    # Set response headers for file download
    frappe.local.response.filename = f"{quotation}.pdf"
    frappe.local.response.filecontent = pdf
    frappe.local.response.type = "download"


def after_insert_quotation(doc, method):
    """
    Share the Quotation with custom_lead_owner if it's set on insertion.
    """
    if doc.custom_lead_owner:
        if not frappe.db.exists("DocShare", {"share_doctype": doc.doctype, "share_name": doc.name, "user": doc.custom_lead_owner}):
            from erp_dacsinc_custom.order_flow_api import add_docshare
            add_docshare(doc.doctype, doc.name, doc.custom_lead_owner, read=1, write=1, share=1, notify=0)


def on_update_quotation(doc, method):
    """
    Share the Quotation with custom_lead_owner if it changes in draft mode.
    """
    if doc.docstatus == 0:
        doc_before = doc.get_doc_before_save()
        old_owner = doc_before.custom_lead_owner if doc_before else None
        new_owner = doc.custom_lead_owner

        if new_owner and new_owner != old_owner:
            from erp_dacsinc_custom.order_flow_api import add_docshare
            if not frappe.db.exists("DocShare", {"share_doctype": doc.doctype, "share_name": doc.name, "user": new_owner}):
                add_docshare(doc.doctype, doc.name, new_owner, read=1, write=1, share=1, notify=0)
            
            if old_owner:
                # Downgrade old owner's access to read-only, matching Lead behavior
                add_docshare(doc.doctype, doc.name, old_owner, read=1, write=0, share=1, notify=0)


def get_sales_order_permission_query_conditions(user):
    from erp_dacsinc_custom.order_flow_api import is_scoped_merchandiser_for_doctype

    if not user:
        user = frappe.session.user

    # is_scoped_merchandiser_for_doctype (not a bare role check): a user who
    # holds Merchandiser User alongside a broader role that also grants
    # Sales Order read (Operation Team, Sales Manager, ...) must not be
    # narrowed down — that combination needs the same company-wide
    # visibility their other role already grants everywhere else.
    if is_scoped_merchandiser_for_doctype("Sales Order", user):
        # Their own customers' orders, PLUS anything they raised themselves.
        # The owner half matters on its own: a merchandiser placing an order
        # for a customer assigned to someone else must still be able to open
        # what they just created — without it, saving a Sales Order and then
        # being denied it is the result.
        # Also the orders they're the Lead Owner of (shared with them, so_share.py).
        escaped = frappe.db.escape(user)
        # And orders whose customer has no merchandiser assigned yet.
        return """(exists (
            select name from tabCustomer cust
            where cust.name = `tabSales Order`.customer
            and (cust.custom_merchandiser_user = {0} or ifnull(cust.custom_merchandiser_user, '') = '')
        ) or `tabSales Order`.owner = {0} or `tabSales Order`.custom_lead_owner = {0})""".format(escaped)

    return ""


def has_sales_order_permission(doc, ptype=None, user=None):
    from erp_dacsinc_custom.order_flow_api import is_scoped_merchandiser_for_doctype

    if not user:
        user = frappe.session.user

    if is_scoped_merchandiser_for_doctype("Sales Order", user):
        # Exactly what the query condition above lists: their own customers'
        # orders, orders whose customer has no merchandiser assigned yet, and
        # orders they raised or are Lead Owner of. An order whose customer
        # belongs to ANOTHER merchandiser is refused.
        if getattr(doc, "owner", None) == user or doc.get("custom_lead_owner") == user:
            return True
        customer_merchandiser = frappe.db.get_value("Customer", doc.customer, "custom_merchandiser_user")
        return not customer_merchandiser or customer_merchandiser == user

    return True


# MOM 8 Oct 2026 (1a-i): a merchandiser may PICK any customer on a Sales Order — the
# Customer field's search, filling the customer's details, saving a draft order — while
# the Customer list, opening another merchandiser's customer and the dashboards stay
# limited to their own (rule below). Recognised by the request being one of these.
SO_CUSTOMER_PICK_METHODS = {
	"frappe.desk.search.search_link", "frappe.desk.search.search_widget",
	"erpnext.controllers.queries.customer_query",
}
SO_CUSTOMER_DETAIL_METHODS = {
	"erpnext.accounts.party.get_party_details", "frappe.client.validate_link",
	"frappe.desk.form.utils.validate_link", "frappe.client.get_value",
}


def picking_customer_for_sales_order():
	"""Is this request a Sales Order picking / filling / saving its customer?"""
	if not getattr(frappe.local, "request", None):
		return False
	fd = frappe.local.form_dict or {}
	cmd = fd.get("cmd") or ""
	if not cmd and frappe.local.request.path.startswith("/api/method/"):
		cmd = frappe.local.request.path[len("/api/method/"):]
	if cmd in SO_CUSTOMER_PICK_METHODS:
		return fd.get("doctype") == "Customer" and fd.get("reference_doctype") == "Sales Order"
	if cmd == "erpnext.accounts.party.get_party_details":
		return fd.get("party_type") == "Customer" and fd.get("doctype") == "Sales Order"
	if cmd in SO_CUSTOMER_DETAIL_METHODS:
		return fd.get("doctype") == "Customer"
	if cmd in ("frappe.desk.form.save.savedocs", "run_doc_method", "frappe.client.save", "frappe.client.insert"):
		doc = fd.get("doc") or fd.get("docs")
		if isinstance(doc, str):
			try:
				doc = frappe.parse_json(doc)
			except Exception:
				doc = None
		return isinstance(doc, dict) and doc.get("doctype") == "Sales Order" and int(doc.get("docstatus") or 0) == 0
	return False


def get_customer_permission_query_conditions(user=None):
    """Merchandiser User: the customers whose orders they may see — assigned to
    them or to nobody yet, plus customers they created and customers of orders
    they raised or are Lead Owner of (same rule as their Sales Orders), so every
    order they can open still has a customer they can open."""
    from erp_dacsinc_custom.order_flow_api import is_scoped_merchandiser_for_doctype

    user = user or frappe.session.user
    if not is_scoped_merchandiser_for_doctype("Customer", user):
        return ""
    if picking_customer_for_sales_order():
        return ""  # the Sales Order's Customer field offers every customer
    esc = frappe.db.escape(user)
    return """(`tabCustomer`.custom_merchandiser_user = {0}
        or ifnull(`tabCustomer`.custom_merchandiser_user, '') = ''
        or `tabCustomer`.owner = {0}
        or exists (select so.name from `tabSales Order` so
            where so.customer = `tabCustomer`.name and (so.owner = {0} or so.custom_lead_owner = {0})))""".format(esc)


def has_customer_permission(doc, ptype=None, user=None, debug=False):
    from erp_dacsinc_custom.order_flow_api import is_scoped_merchandiser_for_doctype

    user = user or frappe.session.user
    if doc.is_new() or not is_scoped_merchandiser_for_doctype("Customer", user):
        return None
    if ptype in ("select", "read") and picking_customer_for_sales_order():
        return True  # picking / filling a customer on a draft Sales Order
    if not doc.get("custom_merchandiser_user") or doc.custom_merchandiser_user == user or doc.owner == user:
        return True
    return bool(frappe.db.sql("""select 1 from `tabSales Order` where customer = %(c)s
        and (owner = %(u)s or custom_lead_owner = %(u)s) limit 1""", {"c": doc.name, "u": user}))


# --------------------------------------------------------------------------
# Merchandiser scoping for the documents hanging off a Sales Order
# --------------------------------------------------------------------------
#
# Scoping the Sales Order alone left every downstream document open: a
# merchandiser could not see another merchandiser's order, but could open its
# Pick List, Purchase Order, Material Request, Delivery Note, Invoice or
# Receipt — by URL, or straight from those doctypes' own list views, which had
# no condition on them at all. Same rule as the Sales Order itself, one level
# out: you get the document if it is tied to an order you may see, or if you
# raised it yourself.
#
# A document with NO Sales Order line (general stock procurement, say) is
# deliberately NOT visible to a scoped merchandiser — it is not their work.
# The owner half is what keeps them able to open whatever they create.
#
# {doctype: (child table, the child field naming the Sales Order)}
SO_LINKED_DOCTYPES = {
    "Pick List": ("Pick List Item", "sales_order"),
    "Purchase Order": ("Purchase Order Item", "sales_order"),
    "Material Request": ("Material Request Item", "sales_order"),
    "Delivery Note": ("Delivery Note Item", "against_sales_order"),
    "Sales Invoice": ("Sales Invoice Item", "sales_order"),
    "Purchase Receipt": ("Purchase Receipt Item", "sales_order"),
}


def _visible_sales_order_clause(user, so_column):
    """SQL predicate: `so_column` holds a Sales Order this user may see —
    their customer's, or one they raised. Mirrors
    get_sales_order_permission_query_conditions exactly, so a document can
    never be visible through a Sales Order the user cannot open, or hidden
    for one they can."""
    esc = frappe.db.escape(user)
    return """exists (
        select so.name from `tabSales Order` so
        left join `tabCustomer` cust on cust.name = so.customer
        where so.name = {so_col}
          and (cust.custom_merchandiser_user = {u} or ifnull(cust.custom_merchandiser_user, '') = ''
               or so.owner = {u} or so.custom_lead_owner = {u})
    )""".format(so_col=so_column, u=esc)


def _so_linked_query_conditions(doctype, user=None):
    from erp_dacsinc_custom.order_flow_api import is_scoped_merchandiser_for_doctype

    user = user or frappe.session.user
    if not is_scoped_merchandiser_for_doctype(doctype, user):
        return ""

    child_table, so_field = SO_LINKED_DOCTYPES[doctype]
    esc = frappe.db.escape(user)
    return """(exists (
        select child.name from `tab{child}` child
        where child.parent = `tab{dt}`.name
          and ifnull(child.{so_field}, '') != ''
          and {visible}
    ) or `tab{dt}`.owner = {u})""".format(
        child=child_table, dt=doctype, so_field=so_field, u=esc,
        visible=_visible_sales_order_clause(user, "child.{0}".format(so_field)),
    )


def _so_linked_has_permission(doctype, doc, user=None):
    from erp_dacsinc_custom.order_flow_api import is_scoped_merchandiser_for_doctype

    user = user or frappe.session.user
    if not is_scoped_merchandiser_for_doctype(doctype, user):
        return True
    if getattr(doc, "owner", None) == user:
        return True

    child_table, so_field = SO_LINKED_DOCTYPES[doctype]
    # The child table's own field: `items` on most, `locations` on a Pick List. Reading
    # `items` for every doctype found no Sales Order on any Pick List, so a merchandiser
    # was refused every Pick List they hadn't created themselves.
    table_field = next((df.fieldname for df in frappe.get_meta(doctype).get_table_fields()
                        if df.options == child_table), "items")
    so_names = {
        (row.get(so_field) if isinstance(row, dict) else getattr(row, so_field, None))
        for row in (doc.get(table_field) or [])
    }
    so_names = {n for n in so_names if n}
    if not so_names:
        return False
    # One query for every linked order, not one per row.
    visible = frappe.db.sql("""
        select so.name from `tabSales Order` so
        left join `tabCustomer` cust on cust.name = so.customer
        where so.name in %(names)s
          and (cust.custom_merchandiser_user = %(user)s or ifnull(cust.custom_merchandiser_user, '') = ''
               or so.owner = %(user)s or so.custom_lead_owner = %(user)s)
        limit 1
    """, {"names": tuple(so_names), "user": user})
    return bool(visible)


# Subcontracting Order: reaches its Sales Order through its Purchase Order (the SCO is made
# from a subcontracted PO whose items carry sales_order). A merchandiser sees the SCOs of
# the orders they may see, plus the ones they made — the same rule as the PO itself.
def get_subcontracting_order_permission_query_conditions(user=None):
    from erp_dacsinc_custom.order_flow_api import is_scoped_merchandiser_for_doctype

    user = user or frappe.session.user
    if not is_scoped_merchandiser_for_doctype("Subcontracting Order", user):
        return ""
    return """(exists (
        select poi.name from `tabPurchase Order Item` poi
        where poi.parent = `tabSubcontracting Order`.purchase_order
          and ifnull(poi.sales_order, '') != ''
          and {visible}
    ) or `tabSubcontracting Order`.owner = {u})""".format(
        u=frappe.db.escape(user), visible=_visible_sales_order_clause(user, "poi.sales_order"))


def has_subcontracting_order_permission(doc, ptype=None, user=None):
    from erp_dacsinc_custom.order_flow_api import is_scoped_merchandiser_for_doctype

    user = user or frappe.session.user
    if not is_scoped_merchandiser_for_doctype("Subcontracting Order", user) or doc.is_new():
        return True
    if doc.owner == user:
        return True
    if not doc.get("purchase_order"):
        return False
    return bool(frappe.db.sql("""
        select 1 from `tabPurchase Order Item` poi
        where poi.parent = %(po)s and ifnull(poi.sales_order, '') != '' and {visible}
        limit 1
    """.format(visible=_visible_sales_order_clause(user, "poi.sales_order")), {"po": doc.purchase_order}))


# Stock Entry: a Merchandiser User sees the jobber transfers of the orders they may see —
# entries whose Subcontracting Order (or subcontracted Purchase Order) belongs to one of
# their Sales Orders — plus ones they made. Every other Stock Entry stays hidden.
def _merch_stock_entry_clause(user, se="`tabStock Entry`"):
    visible = _visible_sales_order_clause(user, "poi.sales_order")
    return """({se}.owner = {u} or exists (
        select poi.name from `tabPurchase Order Item` poi
        where ifnull(poi.sales_order, '') != '' and {visible}
          and (poi.parent = {se}.purchase_order
               or poi.parent = (select sco.purchase_order from `tabSubcontracting Order` sco
                                where sco.name = {se}.subcontracting_order))
    ))""".format(se=se, u=frappe.db.escape(user), visible=visible)


def get_stock_entry_merchandiser_conditions(user=None):
    from erp_dacsinc_custom.order_flow_api import is_scoped_merchandiser_for_doctype

    from erp_dacsinc_custom import ops_manager

    user = user or frappe.session.user
    if not is_scoped_merchandiser_for_doctype("Stock Entry", user):
        # Operations Manager: the jobber transfers of every order (ops_manager.py)
        return ops_manager.stock_entry_clause(user) if ops_manager.is_limited("Stock Entry", user) else ""
    return _merch_stock_entry_clause(user)


def has_stock_entry_merchandiser_permission(doc, ptype=None, user=None):
    from erp_dacsinc_custom.order_flow_api import is_scoped_merchandiser_for_doctype

    from erp_dacsinc_custom import ops_manager

    user = user or frappe.session.user
    if doc.is_new():
        return None
    if not is_scoped_merchandiser_for_doctype("Stock Entry", user):
        if not ops_manager.is_limited("Stock Entry", user):
            return None
        return bool(frappe.db.sql("select 1 from `tabStock Entry` where name = %s and "
                                  + ops_manager.stock_entry_clause(user), doc.name))
    return bool(frappe.db.sql("select 1 from `tabStock Entry` where name = %s and " + _merch_stock_entry_clause(user), doc.name))


def guard_merchandiser_plain_po(doc, method=None):
    """Purchase Order validate: a Merchandiser User raises only Subcontract POs
    (is_subcontracted = 1) — the POs behind their orders' Subcontracting Orders. A plain
    purchase PO is the purchase team's. Admins are never limited (is_scoped_...)."""
    from erp_dacsinc_custom import ops_manager
    from erp_dacsinc_custom.order_flow_api import is_scoped_merchandiser_for_doctype

    if doc.get("is_subcontracted"):
        return
    if ops_manager.is_limited("Purchase Order"):
        frappe.throw(_("As an Operations Manager you can create only Subcontract POs (Is Subcontracted ticked). "
                       "A normal purchase PO is raised by the purchase team."), frappe.PermissionError,
                     title=_("Subcontract PO only"))
    if not is_scoped_merchandiser_for_doctype("Purchase Order", frappe.session.user):
        return
    frappe.throw(_("As a Merchandiser you can create only Subcontract POs (Is Subcontracted ticked). "
                   "A normal purchase PO is raised by the purchase team."), frappe.PermissionError,
                 title=_("Subcontract PO only"))


def get_pick_list_permission_query_conditions(user=None):
    return _so_linked_query_conditions("Pick List", user)


def has_pick_list_permission(doc, ptype=None, user=None):
    return _so_linked_has_permission("Pick List", doc, user)


# Merchandiser User sees only SUBCONTRACTED Purchase Orders (is_subcontracted = 1) of the
# orders they may see — the POs behind their orders' Subcontracting Orders — never a plain
# purchase PO. (View only: the access sheet gives them no create / submit.)
def get_purchase_order_permission_query_conditions(user=None):
    from erp_dacsinc_custom import ops_manager

    cond = _so_linked_query_conditions("Purchase Order", user)
    if cond:
        return f"(`tabPurchase Order`.`is_subcontracted` = 1 and {cond})"
    # Operations Manager: every order's Subcontract POs, no plain purchase PO (ops_manager.py)
    if ops_manager.is_limited("Purchase Order", user or frappe.session.user):
        return "(`tabPurchase Order`.`is_subcontracted` = 1)"
    return ""


def has_purchase_order_permission(doc, ptype=None, user=None):
    from erp_dacsinc_custom.order_flow_api import is_scoped_merchandiser_for_doctype

    from erp_dacsinc_custom import ops_manager

    if (not doc.is_new() and not doc.get("is_subcontracted")
            and (is_scoped_merchandiser_for_doctype("Purchase Order", user or frappe.session.user)
                 or ops_manager.is_limited("Purchase Order", user or frappe.session.user))):
        return False
    return _so_linked_has_permission("Purchase Order", doc, user)


def get_material_request_permission_query_conditions(user=None):
    return _so_linked_query_conditions("Material Request", user)


def has_material_request_permission(doc, ptype=None, user=None):
    return _so_linked_has_permission("Material Request", doc, user)


def get_delivery_note_permission_query_conditions(user=None):
    return _so_linked_query_conditions("Delivery Note", user)


def has_delivery_note_permission(doc, ptype=None, user=None):
    return _so_linked_has_permission("Delivery Note", doc, user)


def get_sales_invoice_permission_query_conditions(user=None):
    return _so_linked_query_conditions("Sales Invoice", user)


def has_sales_invoice_permission(doc, ptype=None, user=None):
    return _so_linked_has_permission("Sales Invoice", doc, user)


def get_purchase_receipt_permission_query_conditions(user=None):
    return _so_linked_query_conditions("Purchase Receipt", user)


def has_purchase_receipt_permission(doc, ptype=None, user=None):
    return _so_linked_has_permission("Purchase Receipt", doc, user)


def sales_invoice_validate(doc, method):
    """
    If any item in the Sales Invoice is linked to a Sales Order that has skip_delivery_note = 1,
    then automatically check the 'update_stock' checkbox in the Sales Invoice.
    """
    has_skip = False
    so_names = list(set([item.sales_order for item in doc.items if item.sales_order]))
    if so_names:
        for so_name in so_names:
            skip_dn = frappe.db.get_value("Sales Order", so_name, "skip_delivery_note")
            if skip_dn:
                has_skip = True
                break
    if has_skip:
        doc.update_stock = 1


@frappe.whitelist()
def create_dn_or_si_from_pick_lists(sales_order, pick_lists, doctype):
    """
    Creates a draft Delivery Note or Sales Invoice from the specified Pick Lists
    linked to the Sales Order.
    """
    if isinstance(pick_lists, str):
        pick_lists = json.loads(pick_lists or "[]")
        
    if not pick_lists:
        frappe.throw(_("No Pick Lists selected."))

    # This order is already committed to one route or the other (see
    # guard_so_fulfillment_route_lock, enforced again at submit) — block it
    # here too, before a draft is even built, rather than letting the user
    # fill in a document that will only fail at the very end.
    if doctype == "Delivery Note" and _so_has_submitted_stock_si(sales_order):
        frappe.throw(_(
            "Sales Order {0} already has a Sales Invoice with Update Stock. "
            "This order is locked to the direct-billing route — a Delivery Note "
            "cannot be created for it."
        ).format(sales_order))

    if doctype == "Sales Invoice":
        # Only take the "invoice against the Delivery Note" shortcut when a
        # submitted DN was actually raised FROM these specific Pick Lists —
        # matched via against_pick_list (set on the DN's own item rows when
        # it's built, above). An SO can carry OTHER, unrelated Delivery
        # Notes for different items/lines; matching by "any submitted DN
        # anywhere on this Sales Order" (as this used to) pulled that
        # unrelated DN's full item list into the invoice regardless of what
        # THIS Pick List actually covers — silently invoicing far more than
        # what was just picked. Scoping to against_pick_list keeps the
        # original intent (an item that already shipped via DN gets
        # invoiced against that DN, not re-priced from scratch) without
        # leaking in whatever else the Sales Order happens to have shipped.
        submitted_dns = frappe.db.sql("""
            SELECT DISTINCT dn.name
            FROM `tabDelivery Note Item` dni
            JOIN `tabDelivery Note` dn ON dn.name = dni.parent
            WHERE dni.against_sales_order = %(so)s AND dn.docstatus = 1
              AND dni.against_pick_list IN %(pls)s
        """, {"so": sales_order, "pls": tuple(pick_lists)}, as_dict=True)

        if submitted_dns:
            # Already on the DN route — invoice against the Delivery Note
            # (standard billing), not directly from the Pick List.
            from erpnext.stock.doctype.delivery_note.delivery_note import make_sales_invoice as make_sales_invoice_from_dn
            dn_name = submitted_dns[0].name
            doc = make_sales_invoice_from_dn(dn_name)
            return doc.as_dict()

    # Get all the items and warehouses from the eligible Pick Lists.
    # Excludes Pick Lists already Completed — fully delivered/invoiced, so
    # mapping them again here would build a duplicate document. A Pick List
    # that's only "Partly Delivered" still has a remaining, un-delivered
    # balance on its line (picked_qty minus what's already gone out via an
    # earlier DN/SI — see custom_script._calculate_pick_list_delivery_status
    # and Pick List Item.delivered_qty, which ERPNext's own DN/SI submit
    # keeps in sync via the pick_list_item reference), so it belongs here
    # too — the SUM below nets that off so only the outstanding remainder is
    # mapped, never the already-shipped/invoiced portion again. Defense-in-
    # depth: the client already filters/nets these before offering this
    # action, but a stale client list must not be trusted blindly.
    # "Open" is Pick List's own core status for "nothing delivered yet" —
    # there is no "Submitted" option on this doctype.
    pick_items = frappe.db.sql("""
        SELECT
            pli.item_code, pli.warehouse,
            SUM(pli.picked_qty - IFNULL(pli.delivered_qty, 0)) AS qty,
            pli.sales_order_item, pli.parent AS pick_list, pli.name AS pick_list_item
        FROM `tabPick List Item` pli
        JOIN `tabPick List` pl ON pl.name = pli.parent
        WHERE pli.sales_order = %(so)s AND pl.name IN %(pls)s AND pl.docstatus = 1
          AND pl.status IN ('Open', 'Partly Delivered')
        GROUP BY pli.item_code, pli.warehouse, pli.sales_order_item, pli.parent, pli.name
        HAVING SUM(pli.picked_qty - IFNULL(pli.delivered_qty, 0)) > 0.0001
    """, {"so": sales_order, "pls": tuple(pick_lists)}, as_dict=True)

    if not pick_items:
        frappe.throw(_("No submitted Pick List items found for the selected Pick Lists."))

    # Net off what a DRAFT Delivery Note / Update-Stock Sales Invoice already
    # holds for these same Pick List lines.
    #
    # pli.delivered_qty above only moves on SUBMIT, so nothing here knew about
    # a draft already built from the very same pick — clicking the action
    # twice produced two identical drafts (confirmed live: DN-26-00035 and
    # DN-26-00036 on SAL-ORD-2026-00124, both 5 Nos of the same item, same
    # so_detail, same pick_list_item), and submitting both would deliver 10
    # against a 5-qty pick. A Delivery Note Item carries pick_list_item, so
    # drafts net per pick line; a Sales Invoice Item has no such field (see
    # the DN/SI row-lock note in the docs) and nets by so_detail instead,
    # which this function always sets on that route.
    draft_by_pick_item = defaultdict(float)
    draft_by_so_item = defaultdict(float)
    draft_docs_by_key = defaultdict(set)
    for r in frappe.db.sql("""
        SELECT dni.pick_list_item, dni.so_detail, dni.qty, dni.parent
        FROM `tabDelivery Note Item` dni
        JOIN `tabDelivery Note` dn ON dn.name = dni.parent
        WHERE dni.against_sales_order = %(so)s AND dn.docstatus = 0
    """, {"so": sales_order}, as_dict=True):
        if r.pick_list_item:
            draft_by_pick_item[r.pick_list_item] += flt(r.qty)
            draft_docs_by_key[r.pick_list_item].add(r.parent)
        elif r.so_detail:
            draft_by_so_item[r.so_detail] += flt(r.qty)
            draft_docs_by_key[r.so_detail].add(r.parent)
    for r in frappe.db.sql("""
        SELECT sii.so_detail, sii.qty, sii.parent
        FROM `tabSales Invoice Item` sii
        JOIN `tabSales Invoice` si ON si.name = sii.parent
        WHERE sii.sales_order = %(so)s AND si.docstatus = 0 AND IFNULL(si.update_stock, 0) = 1
    """, {"so": sales_order}, as_dict=True):
        if r.so_detail:
            draft_by_so_item[r.so_detail] += flt(r.qty)
            draft_docs_by_key[r.so_detail].add(r.parent)

    blocked_by_drafts = {}
    remaining_items = []
    for p in pick_items:
        on_draft = flt(draft_by_pick_item.get(p.pick_list_item, 0))
        if not on_draft and p.sales_order_item:
            on_draft = flt(draft_by_so_item.get(p.sales_order_item, 0))
        if on_draft > 0.0001:
            docs = sorted(draft_docs_by_key.get(p.pick_list_item)
                          or draft_docs_by_key.get(p.sales_order_item) or [])
            entry = blocked_by_drafts.setdefault(p.item_code, {"qty": 0.0, "docs": set()})
            entry["qty"] += min(on_draft, flt(p.qty))
            entry["docs"].update(docs)
        left = flt(p.qty) - on_draft
        if left > 0.0001:
            p.qty = left
            remaining_items.append(p)

    if not remaining_items:
        lines = "<br>".join(
            _("{0}: {1} already on {2}").format(
                frappe.bold(code), flt(v["qty"], 3),
                ", ".join(sorted(v["docs"])) or _("a draft"))
            for code, v in blocked_by_drafts.items()
        )
        frappe.throw(
            _("Every picked item is already on a draft {0} for this order — creating another would deliver the same stock twice.<br><br>{1}<br><br>Open the existing document and submit it instead.")
            .format(doctype, lines),
            title=_("Already on a draft {0}").format(doctype),
        )
    pick_items = remaining_items

    if doctype == "Delivery Note":
        from erpnext.selling.doctype.sales_order.sales_order import make_delivery_note
        doc = make_delivery_note(sales_order)
    else:
        from erpnext.selling.doctype.sales_order.sales_order import make_sales_invoice
        doc = make_sales_invoice(sales_order)
        # This Sales Invoice is being built directly from Pick Lists, not a
        # Delivery Note — that's only a meaningful route when it actually
        # moves the stock. Always Update Stock here, regardless of
        # skip_delivery_note (which only affects the SO's own default
        # workflow expectation, not what this specific action does).
        doc.update_stock = 1

    # Map by sales_order_item first, then by item_code
    pick_by_so_item = {}
    pick_by_item_code = {}
    for p in pick_items:
        if p.sales_order_item:
            pick_by_so_item.setdefault(p.sales_order_item, []).append(p)
        else:
            pick_by_item_code.setdefault(p.item_code, []).append(p)

    keep_items = []
    for item in doc.items:
        so_item = item.so_detail or item.sales_order_item
        matches = []
        if so_item in pick_by_so_item:
            matches = pick_by_so_item[so_item]
        elif item.item_code in pick_by_item_code:
            matches = pick_by_item_code[item.item_code]

        if matches:
            first = True
            for p in matches:
                if first:
                    item.qty = p.qty
                    item.warehouse = p.warehouse
                    item.stock_qty = p.qty * flt(item.conversion_factor or 1)
                    if doctype == "Delivery Note":
                        item.against_pick_list = p.pick_list
                        item.pick_list_item = p.pick_list_item
                    keep_items.append(item)
                    first = False
                else:
                    new_item = frappe.copy_doc(item)
                    new_item.qty = p.qty
                    new_item.warehouse = p.warehouse
                    new_item.stock_qty = p.qty * flt(new_item.conversion_factor or 1)
                    if doctype == "Delivery Note":
                        new_item.against_pick_list = p.pick_list
                        new_item.pick_list_item = p.pick_list_item
                    keep_items.append(new_item)

    doc.items = keep_items
    
    # Run standard validation/processing on client request by returning doc as dict
    return doc.as_dict()


@frappe.whitelist()
def remove_duplicate_bom_items():
    if "System Manager" not in frappe.get_roles():
        frappe.throw(frappe._("Not permitted"), frappe.PermissionError)

    # Only process BOMs that are in Draft status (docstatus = 0)
    draft_boms = frappe.get_all("BOM", filters={"docstatus": 0}, fields=["name"])
    
    modified_boms = []
    errors = []
    
    for bom in draft_boms:
        try:
            bom_doc = frappe.get_doc("BOM", bom.name)
            
            seen_items = set()
            new_items = []
            duplicates_found = False
            
            for item in bom_doc.items:
                # Deduplicate by item_code and qty
                item_key = (item.item_code, flt(item.qty))
                if item_key not in seen_items:
                    seen_items.add(item_key)
                    new_items.append(item)
                else:
                    duplicates_found = True
            
            if duplicates_found:
                # Replace the items list with the deduplicated list
                bom_doc.set("items", new_items)
                
                # Save the document (will trigger cost recalculations and update exploded items)
                bom_doc.save(ignore_permissions=True)
                modified_boms.append(bom.name)
        except Exception as e:
            frappe.log_error(message=frappe.get_traceback(), title=f"Error removing duplicates from BOM {bom.name}")
            errors.append(f"BOM {bom.name}: {str(e)}")
            
    return {
        "status": "success",
        "modified_boms": modified_boms,
        "errors": errors
    }


@frappe.whitelist()
def remove_duplicate_items_for_bom(bom_name):
    if "System Manager" not in frappe.get_roles():
        frappe.throw(frappe._("Not permitted"), frappe.PermissionError)
        
    bom_doc = frappe.get_doc("BOM", bom_name)
    if bom_doc.docstatus != 0:
        frappe.throw(frappe._("Only draft BOMs can be deduplicated."))
        
    seen_items = set()
    new_items = []
    duplicates_found = False
    
    for item in bom_doc.items:
        item_key = (item.item_code, flt(item.qty))
        if item_key not in seen_items:
            seen_items.add(item_key)
            new_items.append(item)
        else:
            duplicates_found = True
            
    if duplicates_found:
        bom_doc.set("items", new_items)
        bom_doc.save(ignore_permissions=True)
        return True
    return False







