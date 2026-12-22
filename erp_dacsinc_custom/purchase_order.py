# frappe
from collections import defaultdict
import frappe
from frappe.utils import cint, flt, getdate

# --- HELPER FUNCTION ---
# This new helper function centralizes the logic for calculating reserved quantities 
# from Pick Lists, fixing the NameError from the original script.
def _get_pick_list_reserved_qty(sales_order, item_code):
    """
    Calculates the total quantity of a specific item reserved for a sales order
    across all relevant Pick Lists (both Draft and Submitted).
    """
    # Sum quantities from submitted (but not completed) Pick Lists
    pl_picked_qty = flt(frappe.db.sql("""
        SELECT SUM(pli.picked_qty) FROM `tabPick List Item` pli 
        JOIN `tabPick List` pl ON pl.name = pli.parent
        WHERE pli.sales_order = %s AND pli.item_code = %s AND pl.docstatus = 1 
        AND pl.status NOT IN ('Completed', 'Cancelled')
    """, (sales_order, item_code))[0][0])
    
    # Sum quantities from draft Pick Lists
    pl_yet_to_pick_qty = flt(frappe.db.sql("""
        SELECT SUM(pli.qty) FROM `tabPick List Item` pli 
        JOIN `tabPick List` pl ON pl.name = pli.parent
        WHERE pli.sales_order = %s AND pli.item_code = %s AND pl.docstatus = 0
    """, (sales_order, item_code))[0][0])
    
    return pl_picked_qty + pl_yet_to_pick_qty


# # The validation function is updated with the exact same logic for consistency.
# @frappe.whitelist()
# def validate_and_get_items_for_po(selected_items, is_subcontracted=False):
#     selected_items = frappe.parse_json(selected_items)
#     is_subcontracted = cint(is_subcontracted)
#     item_code_field = 'fg_item' if is_subcontracted else 'item_code'
    
#     valid_items = []
#     rejected_items = []
    
#     for item in selected_items:
#         # pendingQty is the Quantity to Purchase/Manufacture as entered by the user
#         qty_to_add = item.get('pendingQty', 0)

#         # Get original SO details.
#         so_item_details = frappe.db.get_value("Sales Order Item", 
#             {'parent': item.get('salesOrder'), 'item_code': item.get('itemCode')}, 
#             ['qty', 'delivered_qty'], 
#             as_dict=True
#         )
#         if not so_item_details:
#             rejected_items.append({"sales_order": item.get('salesOrder'), "item_name": item.get('itemName'), "reason": "Sales Order Item not found."})
#             continue

#         # 1. Calculate quantity already on other Purchase Orders.
#         ordered_on_pos_raw = frappe.db.sql("""
#             SELECT SUM(poi.qty) FROM `tabPurchase Order Item` AS poi
#             JOIN `tabPurchase Order` AS po ON po.name = poi.parent
#             WHERE po.docstatus = 1 AND poi.sales_order = %(sales_order)s AND poi.{field} = %(item_code)s
#         """.format(field=item_code_field), {'sales_order': item.get('salesOrder'),'item_code': item.get('itemCode')})
#         ordered_on_pos = (ordered_on_pos_raw[0][0] or 0) if ordered_on_pos_raw else 0

#         # 2. FIXED: Calculate the quantity reserved via Pick Lists for this Sales Order.
#         reserved_via_pick_list = _get_pick_list_reserved_qty(item.get('salesOrder'), item.get('itemCode'))
        
#         # 3. The true maximum allowable quantity for a new PO.
#         max_allowable_qty = so_item_details.qty - so_item_details.delivered_qty - ordered_on_pos - reserved_via_pick_list
        
#         # The Core Validation.
#         if qty_to_add > (max_allowable_qty + 0.001) or max_allowable_qty <= 0:
#             # We reject if quantity exceeds the max, or if max is effectively 0
#              rejected_items.append({
#                 "sales_order": item.get('salesOrder'),
#                 "item_name": item.get('itemName'),
#                 "reason": f"Cannot add {qty_to_add} units. {max_allowable_qty:.2f} pending procurement."
#             })
#         else:
#             # Item is valid, add it to the list.
#             item_details_data = {}
#             if is_subcontracted:
#                 service_item_code = None
#                 bom_name = item.get('bom_no')
#                 if bom_name:
#                     service_item_code = frappe.db.get_value("BOM", bom_name, "custom_service_item")

#                 # 2. If BOM not passed or custom_service_item is empty, try Default BOM of the Item
#                 if not service_item_code:
#                     default_bom = frappe.db.get_value("Item", item.get('itemCode'), "default_bom")
#                     if default_bom:
#                         service_item_code = frappe.db.get_value("BOM", default_bom, "custom_service_item")

#                 # 3. Fallback if still not found
#                 if not service_item_code:
#                     service_item_code = "Order Charges"
#                 # Fetch details for the Service Item
#                 item_details_data = get_item_details_for_po(service_item_code) or {}
                
#                 # Set Purchase Order Item standard fields (The Service Item):
#                 item_details_data['item_code'] = service_item_code
                
#                 # ----------------- QTY is SYNCHRONIZED WITH fg_item_qty -----------------
#                 # Service Item Qty
#                 item_details_data['qty'] = qty_to_add 

#                 # Set Subcontracting specific fields:
#                 # fg_item is set to BOM ID per previous request
#                 item_details_data['fg_item'] = item.get('itemCode')           
#                 # Finished Good QTY is set to user input Qty
#                 item_details_data['fg_item_qty'] = qty_to_add            
#                 # -----------------------------------------------------------------------

#                 item_details_data['sales_order'] = item.get('salesOrder') 
#                 item_details_data['bom'] = item.get('bom')                

#                 # Update description to be informative
#                 description = item_details_data.get('description', '')
#                 new_description_line = f"\n\nManufacturing of: {item.get('itemName')} ({item.get('itemCode')})\nRef SO: {item.get('salesOrder')}"
#                 item_details_data['description'] = (description + new_description_line).strip()
            
#             else:
#                 # Standard procurement (remains unchanged)
#                 item_details_data = get_item_details_for_po(item.get('itemCode')) or {}
                
#                 item_details_data['item_code'] = item.get('itemCode')
#                 item_details_data['qty'] = item.get('pendingQty')
#                 item_details_data['sales_order'] = item.get('salesOrder')
                
#             valid_items.append(item_details_data)
#     print(valid_items)
#     print(rejected_items)
#     return {
#         "valid_items": valid_items,
#         "rejected_items": rejected_items
#     }



# import frappe
# import json
# from frappe.utils import flt

# @frappe.whitelist()
# def validate_and_get_items_for_po(selected_items, is_subcontracted=0):
#     if isinstance(selected_items, str):
#         selected_items = json.loads(selected_items)

#     valid_items = []
#     is_subcontracted = int(is_subcontracted)

#     for entry in selected_items:
#         item_code = entry.get('item_code')
#         # Fetch standard item details required for a PO row
#         item_doc = frappe.get_cached_doc("Item", item_code)
        
#         # Get default warehouse from Item or Item Default
#         default_warehouse = item_doc.item_defaults[0].default_warehouse if item_doc.item_defaults else None

#         item_details = {
#             "item_code": item_code,
#             "item_name": item_doc.item_name,
#             "description": item_doc.description,
#             "uom": item_doc.stock_uom,
#             "stock_uom": item_doc.stock_uom,
#             "conversion_factor": 1.0,
#             "warehouse": default_warehouse or frappe.db.get_single_value('Stock Settings', 'default_warehouse'),
#             "sales_order": entry.get('sales_order'),
#             "bom": entry.get('bom'),
#         }

#         # Specific Logic for Subcontracting
#         if is_subcontracted:
#             # For Subcontract POs, the Item from SO is the 'fg_item'
#             item_details["fg_item"] = item_code
#             item_details["fg_item_qty"] = flt(entry.get('qty'))
#             # We must also fetch the primary raw material if applicable, 
#             # or rely on ERPNext to fetch via BOM later.
#             # But here we set the FG to ensure the PO understands what is being made.
        
#         # Fetch last purchase rate or standard rate
#         rate = frappe.db.get_value("Item Price", {"item_code": item_code, "price_list": "Standard Purchase"}, "price_list_rate")
#         item_details["rate"] = flt(rate) if rate else 0.0

#         valid_items.append(item_details)

#     return {"valid_items": valid_items}



import frappe
import json
from frappe.utils import flt, cint
from erp_dacsinc_custom.custom_script import (
    check_bom_raw_materials_in_stock, check_bom_rm_for_so, rm_held_warning, rm_not_available_text,
    RM_COVERED, RM_SHORT, RM_HELD)

@frappe.whitelist()
def validate_and_get_items_for_po(selected_items, is_subcontracted=0, allow_held=0, exclude_po=None, this_doc=None, this_fg=None):
    # allow_held is accepted only so an old cached browser tab doesn't crash;
    # it is ignored — RM reserved for another order is never usable.
    if isinstance(selected_items, str):
        selected_items = json.loads(selected_items)
    from erp_dacsinc_custom.custom_script import po_room_by_so_item
    po_room = po_room_by_so_item([e.get("soRowName") for e in selected_items], exclude_po, this_doc)
    room_left = {k: v[0] for k, v in po_room.items()}
    # Raw material for the ticked rows TOGETHER, after the finished goods already on this
    # PO (this_fg: its rows on screen) — the same count the PO's submit check uses.
    rm_rows = list(json.loads(this_fg) if isinstance(this_fg, str) else (this_fg or [])) if cint(is_subcontracted) else []

    is_subcontracted = cint(is_subcontracted)
    valid_items = []
    rejected_items = []
    rm_bom_cache = {}

    for entry in selected_items:
        qty_to_add = flt(entry.get("pendingQty") or entry.get("qty"), 0)
        if qty_to_add <= 0:
            rejected_items.append({
                "sales_order": entry.get("salesOrder"),
                "item_name": entry.get("itemName", entry.get("item_code")),
                "reason": "Quantity ≤ 0"
            })
            continue

        sales_order = entry.get("salesOrder")
        item_code = entry.get("itemCode") or entry.get("item_code")
        so_row_name = entry.get("soRowName")

        # ── Basic SO item validation ──
        # The same item_code can legitimately appear twice on one Sales
        # Order — once with a BOM, once without (a known, intentional data
        # pattern for this business, not an error). Filtering by (parent,
        # item_code) alone can't tell those two rows apart and may silently
        # grab either one; so_row_name (the exact Sales Order Item name,
        # sent by the dialog that already knows which specific row the user
        # ticked) removes that ambiguity. Falls back to the old lookup only
        # for any other caller that doesn't have a row name to give us.
        if so_row_name:
            so_item = frappe.db.get_value(
                "Sales Order Item",
                {"name": so_row_name, "parent": sales_order, "item_code": item_code},
                ["name", "qty", "delivered_qty", "bom_no"],
                as_dict=True,
            )
        else:
            so_item = frappe.db.get_value(
                "Sales Order Item",
                {"parent": sales_order, "item_code": item_code},
                ["name", "qty", "delivered_qty", "bom_no"],
                as_dict=True,
            )

        if not so_item:
            rejected_items.append({
                "sales_order": sales_order,
                "item_name": entry.get("itemName", item_code),
                "reason": "Sales Order Item not found"
            })
            continue

        # Same count as the save check (guard_po_item_not_over_so_need): never add more than
        # the line still has room for after every PO already linked to it.
        if so_item.name not in room_left:
            po_room.update(po_room_by_so_item([so_item.name], exclude_po, this_doc))
            room_left[so_item.name] = po_room.get(so_item.name, (qty_to_add, []))[0]
        room = room_left.get(so_item.name, qty_to_add)
        if room <= 0.001:
            held = ", ".join(f"{d['id']} ({d['status']}, {d['qty']:g})" for d in po_room.get(so_item.name, (0, []))[1])
            rejected_items.append({
                "sales_order": sales_order,
                "item_name": entry.get("itemName", item_code),
                "reason": f"Already fully ordered for this Sales Order line on {held or 'other Purchase Orders'}."
            })
            continue
        if qty_to_add > room:
            qty_to_add = room
        room_left[so_item.name] = room - qty_to_add

        # ── Subcontracted path ────────────────────────────────────────
        if is_subcontracted:
            service_item_code = None
            # so_item.bom_no (just read from the DB above) is the
            # authoritative BOM the Sales Order Item itself was raised
            # against — trusted over whatever the client payload says, since
            # a stale dialog or a direct API call sending an empty bom_no
            # here used to silently fall through to the Finished Good's
            # default_bom later in _explode_rm_requirements, with no error
            # and no visible sign that the "wrong" BOM was used for a Finished
            # Good that has more than one.
            bom_name = so_item.bom_no or entry.get("bom_no") or entry.get("bom")

            # Hard block, no override: this dialog's checkbox is already
            # disabled client-side when RM is short, but re-check here too
            # so a bypassed/stale checkbox (or a direct API call) still
            # can't get a Subcontract PO row past this point.
            #
            # Checked against THIS Sales Order's own share, the same rule as
            # its Item Stock & Action Plan — not the warehouse total, which is
            # what let this dialog raise an SCO on raw material the order's
            # own widget said it didn't have (it was held for another order).
            # Counted together with the rows already accepted (and those already on the
            # PO): two rows sharing a raw material can't both claim the same stock.
            # The same count "Create SCO & Material Transfer" uses (rm_short_lines), for
            # this row TOGETHER with the rows already accepted and those already on the PO.
            candidate = {"bom": bom_name, "qty": qty_to_add, "sales_order": sales_order}
            short = [l for l in rm_short_lines(rm_rows + [candidate])
                     if l["item_code"] in rm_rows_requirement([candidate])]
            # One rule, no override: RM reserved for another order is as
            # unusable as RM that isn't there (same as the SO RM table).
            if short:
                room_left[so_item.name] = room_left.get(so_item.name, 0) + qty_to_add  # not taken
                rejected_items.append({
                    "sales_order": sales_order,
                    "item_name": entry.get("itemName", item_code),
                    "reason": "Raw material not available for this order (counted together with the other "
                              "rows ticked and those already on this PO, as Create SCO & Material Transfer will) — "
                              + rm_short_text(short)
                              + ". Request RM (Material Request) for this order first."
                })
                continue
            rm_rows.append(candidate)

            # 1. From passed BOM
            if bom_name:
                service_item_code = frappe.db.get_value("BOM", bom_name, "custom_service_item")

            # 2. Fallback to item's default BOM
            if not service_item_code:
                default_bom = frappe.db.get_value("Item", item_code, "default_bom")
                if default_bom:
                    service_item_code = frappe.db.get_value("BOM", default_bom, "custom_service_item")

            # 3. Ultimate fallback
            if not service_item_code:
                service_item_code = "Order Charges"   # ← change if you have a better default

            # Get base details using the **service item**
            item_details = get_item_details_for_po(service_item_code) or {}

            # Overwrite / set mandatory fields
            item_details.update({
                "item_code": service_item_code,
                "qty": qty_to_add,               # service qty = fg qty
                "fg_item": item_code,            # the item being manufactured
                "fg_item_qty": qty_to_add,
                "sales_order": sales_order,
                # Links this row back to the exact Sales Order Item it fulfils
                # — without it, Order Flow's is_rm_tier check (_EVENT_SQL) has
                # nothing to key on and silently mistakes this PO for a
                # raw-material-only request, hiding it from "PO Raised" /
                # Document Flow and leaving the order stuck on "Newly Created".
                "sales_order_item": so_item.name,
                "bom": bom_name,
            })


        # ── Normal procurement path ───────────────────────────────────
        else:
            # Hard block, no override: get_pending_so_with_material_stock
            # already excludes any row whose OWN bom_no is set from this
            # dialog, but re-check here too so a bypassed/stale row (or a
            # direct API call) still can't slip a BOM/manufactured item
            # through as a plain buy-out.
            #
            # Scoped to THIS row's own bom_no (so_item was fetched by exact
            # so_row_name above, when the caller sent one) rather than "does
            # ANY sibling row for this item_code carry a BOM" — the same
            # item_code can legitimately appear twice on one Sales Order,
            # once with a BOM and once without, and the old sibling-wide
            # check rejected the genuinely non-BOM row just because its
            # BOM'd sibling existed elsewhere on the same order.
            if so_row_name:
                row_has_bom = bool(so_item.bom_no)
            else:
                # No exact row to check against — fall back to the older,
                # more conservative sibling check rather than risk letting
                # a BOM item through when we can't tell which row this is.
                row_has_bom = bool(frappe.db.sql("""
                    SELECT 1 FROM `tabSales Order Item`
                    WHERE parent=%s AND item_code=%s AND bom_no IS NOT NULL AND bom_no != ''
                    LIMIT 1
                """, (sales_order, item_code)))

            if row_has_bom:
                rejected_items.append({
                    "sales_order": sales_order,
                    "item_name": entry.get("itemName", item_code),
                    "reason": "This item is manufactured via a BOM on this Sales Order — it must be procured with a Subcontract PO, not a plain purchase."
                })
                continue

            item_details = get_item_details_for_po(item_code) or {}

            item_details.update({
                "item_code": item_code,
                "qty": qty_to_add,
                "sales_order": sales_order,
                # Same reasoning as the subcontracted branch above — without
                # this, a plain direct-buy PO for this SO's own item is
                # mistaken for a raw-material request by Order Flow.
                "sales_order_item": so_item.name,
                # Important: make sure subcontracting fields are NOT set
                "fg_item": None,
                "fg_item_qty": None,
                "bom": None,
            })

            # Optional: clean description if needed
            # item_details["description"] = ... 

        # Common fields (both paths)
        item_details.setdefault("warehouse", None)   # let ERPNext decide / ask user
        item_details.setdefault("schedule_date", nowdate())
        # get_item_details_for_po supplies rate but never amount, since it
        # has no qty of its own to multiply by — do that here now that qty
        # is set, so this row doesn't land on rate>0/amount=0.
        item_details["amount"] = flt(item_details.get("rate")) * flt(item_details.get("qty"))

        valid_items.append(item_details)

    return {
        "valid_items": valid_items,
        "rejected_items": rejected_items
    }

# @frappe.whitelist()
# def validate_and_get_items_for_po(selected_items, is_subcontracted=False):
#     from frappe.utils import cint, flt

#     selected_items = frappe.parse_json(selected_items)
#     is_subcontracted = cint(is_subcontracted)
#     item_code_field = 'fg_item' if is_subcontracted else 'item_code'
    
#     valid_items = []
    
#     # We collect rejected items to debug, though we aim to accept user input
#     rejected_items = [] 
    
#     for item in selected_items:
#         # pendingQty is the Quantity the user explicitly typed in the dialog
#         qty_to_add = flt(item.get('pendingQty', 0))
#         sales_order = item.get('salesOrder')
#         item_code = item.get('itemCode')
#         item_name = item.get('itemName')

#         if qty_to_add <= 0:
#             continue

#         # 1. Fetch SO Item Details
#         # We sum them up just in case the item appears twice in the SO (Split lines)
#         so_data = frappe.db.sql("""
#             SELECT SUM(qty) as qty, SUM(delivered_qty) as delivered_qty 
#             FROM `tabSales Order Item` 
#             WHERE parent = %s AND item_code = %s
#         """, (sales_order, item_code), as_dict=True)

#         if not so_data or not so_data[0].qty:
#             rejected_items.append({"item_code": item_code, "reason": "Item not found in Sales Order"})
#             continue
            
#         so_qty = flt(so_data[0].qty)
#         delivered_qty = flt(so_data[0].delivered_qty)

#         # 2. Prepare Item Data
#         item_details_data = {}

#         if is_subcontracted:
#             service_item_code = None
            
#             # FIX: Use 'bom' from JSON, not 'bom_no'
#             bom_name = item.get('bom') 
            
#             if bom_name:
#                 service_item_code = frappe.db.get_value("BOM", bom_name, "custom_service_item")

#             # Fallback to Item Default BOM
#             if not service_item_code:
#                 default_bom = frappe.db.get_value("Item", item_code, "default_bom")
#                 if default_bom:
#                     service_item_code = frappe.db.get_value("BOM", default_bom, "custom_service_item")

#             # Final Fallback
#             if not service_item_code:
#                 service_item_code = "Order Charges" # Ensure this Item exists in your system!

#             # Fetch basic details (UOM, Rate, etc) for the Service Item
#             # Using standard frappe call if your custom function doesn't exist
#             try:
#                 # Try your custom function if it exists globally
#                 item_details_data = get_item_details_for_po(service_item_code) or {}
#             except NameError:
#                 # Fallback to standard fetch
#                 item_details_data = frappe.db.get_value("Item", service_item_code, 
#                     ["item_name", "description", "stock_uom as uom", "purchase_uom"], as_dict=True) or {}
#                 item_details_data['conversion_factor'] = 1

#             # --- Subcontracting Mapping ---
#             item_details_data['item_code'] = service_item_code
#             item_details_data['qty'] = qty_to_add 
            
#             # Important: Map FG Item
#             item_details_data['fg_item'] = item_code
#             item_details_data['fg_item_qty'] = qty_to_add            
#             item_details_data['bom'] = bom_name
            
#             # Description
#             desc = item_details_data.get('description', '')
#             item_details_data['description'] = f"{desc}\nManufacturing: {item_name}\nRef SO: {sales_order}".strip()

#         else:
#             # Standard Buying
#             try:
#                 item_details_data = get_item_details_for_po(item_code) or {}
#             except NameError:
#                 item_details_data = frappe.db.get_value("Item", item_code, 
#                     ["item_name", "description", "stock_uom as uom"], as_dict=True) or {}
#                 item_details_data['conversion_factor'] = 1

#             item_details_data['item_code'] = item_code
#             item_details_data['qty'] = qty_to_add
#             item_details_data['description'] = item_details_data.get('description', item_name)

#         # Common Fields
#         item_details_data['sales_order'] = sales_order
        
#         # Add to valid list (We trust the user input)
#         valid_items.append(item_details_data)

#     return {
#         "valid_items": valid_items,
#         "rejected_items": rejected_items # Check this in console if list is still empty
#     }

# import frappe
# from frappe import _
# from frappe.utils import flt, cint
# from collections import defaultdict

# @frappe.whitelist()
# def get_pending_so_with_material_stock(is_subcontracted=False):
#     is_subcontracted = cint(is_subcontracted)
#     item_code_field = "fg_item" if is_subcontracted else "item_code"
    
#     # Existing helper is a placeholder - let's implement the specific logic in the loop for visibility
#     # We will rename the variable to what it actually represents: the total committed/reserved via Pick List
#     # We will assume you replace `frm.trigger('refresh');` with the necessary imports or logic
#     # if frappe's existing `_get_pick_list_reserved_qty` is not suitable/does not exist.
    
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
        
#         # 1. Quantity of THIS Sales Order Item already accounted for on an open PO
#         ordered_on_pos_raw = frappe.db.sql("""
#             SELECT SUM(poi.qty) FROM `tabPurchase Order Item` AS poi
#             JOIN `tabPurchase Order` AS po ON po.name = poi.parent
#             WHERE po.docstatus = 1 AND po.status NOT IN ('Closed', 'Cancelled')
#             AND poi.sales_order = %(sales_order)s AND poi.{field} = %(item_code)s
#         """.format(field=item_code_field), {'sales_order': so_item.sales_order, 'item_code': so_item.item_code})
#         ordered_on_pos = flt(ordered_on_pos_raw[0][0])

#         # 2. Pick List reservation for THIS SO (The total committed via PL: Draft (yet to pick) and Submitted (picked))
        
#         # New: Get the submitted (picked) quantity
#         pl_picked_qty = flt(frappe.db.sql("""
#             SELECT SUM(pli.picked_qty) FROM `tabPick List Item` pli 
#             JOIN `tabPick List` pl ON pl.name = pli.parent
#             WHERE pli.sales_order = %s AND pli.item_code = %s AND pl.docstatus = 1 
#             AND pl.status NOT IN ('Completed', 'Cancelled')
#         """, (so_item.sales_order, so_item.item_code))[0][0])
        
#         # New: Get the draft (yet to pick) quantity
#         pl_yet_to_pick_qty = flt(frappe.db.sql("""
#             SELECT SUM(pli.qty) FROM `tabPick List Item` pli 
#             JOIN `tabPick List` pl ON pl.name = pli.parent
#             WHERE pli.sales_order = %s AND pli.item_code = %s AND pl.docstatus = 0
#         """, (so_item.sales_order, so_item.item_code))[0][0])
        
#         # Total committed by Pick List (Picked + Yet to Pick)
#         total_pl_committed = pl_picked_qty + pl_yet_to_pick_qty

#         # --- KEY CALCULATION: Remaining SO Quantity - Committed to Pick Lists ---
#         qty_uncommitted = so_item.qty - so_item.delivered_qty - total_pl_committed

#         if qty_uncommitted > 0.001:
#             # The SO item is not fully delivered AND has an uncommitted/unreserved quantity that needs procurement/picking.
            
#             # 3. FINAL Qty to purchase (The procurement need): 
#             # (Total Required - Delivered - Committed by PL) - Ordered (on PO)
#             qty_pending_purchase = qty_uncommitted - ordered_on_pos
            
#             # Use the procurement need as the item's main 'pending_qty'. Must not be negative.
#             so_item['pending_qty'] = max(0, flt(qty_pending_purchase)) 
            
#             # Detailed Breakdown for FE if needed (and total)
#             so_item['pl_picked_qty'] = pl_picked_qty
#             so_item['pl_yet_to_pick_qty'] = pl_yet_to_pick_qty
#             so_item['fg_reserved_for_so_qty'] = total_pl_committed # Renamed in the UI from previous value
            
#             if so_item['pending_qty'] > 0: # Only add items that require procurement
#                  final_pending_orders.append(so_item)


#     if not final_pending_orders:
#         return {}

#     # --- Building the summary and propagating item status (Aggregation remains the same) ---
#     item_summary_dict = defaultdict(lambda: {"total_qty": 0, "order_count": 0, "boms": set(), "item_name": ""})
#     for so in final_pending_orders:
#         item_code = so.item_code
#         item_summary_dict[item_code]["total_qty"] += so.pending_qty # Sum the procurement need
#         item_summary_dict[item_code]["order_count"] += 1
#         item_summary_dict[item_code]["item_name"] = so.item_name
#         if so.bom: item_summary_dict[item_code]["boms"].add(so.bom)
    
#     item_summary = []
#     for item_code, data in item_summary_dict.items():
        
#         # 1. Overall Total Stock (Actual) 
#         # Using a safer query if Bin doesn't have aggregate sum defined
#         fg_actual_res = frappe.db.sql("SELECT SUM(actual_qty) FROM `tabBin` WHERE item_code = %s", item_code)
#         fg_actual = flt(fg_actual_res[0][0])
        
#         # 2. Overall Reserved Quantity (from Stock Reservation Entry - the main commitment driver)
#         # SRE Total Committed
#         total_reserved_res = frappe.db.sql("SELECT SUM(reserved_qty) FROM `tabStock Reservation Entry` WHERE item_code = %s AND docstatus = 1", item_code)
#         total_reserved = flt(total_reserved_res[0][0])
        
#         # Available = Total Actual - Total Committed (from Stock Reservation)
#         fg_available = fg_actual - total_reserved
        
#         # Pick List aggregation is for reference/display, no change needed as it is non-additive in calculation here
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
#         # You'll need an implementation for _get_bom_stock_details if this is not a standard helper
#         # materials = _get_bom_stock_details(bom, data["total_qty"]) if bom and data["total_qty"] > 0 else [] 
        
#         # Temporarily removing the _get_bom_stock_details call as its logic is in the other Python function which you didn't provide.
#         # Ensure it's imported or defined if required. If not available, replace with []
#         materials = [] 
#         # Check if the needed BOM helper is a common one or defined below
#         try:
#              # Assume _get_bom_stock_details is a custom defined function like _get_pick_list_reserved_qty
#              materials = _get_bom_stock_details(bom, data["total_qty"]) if bom and data["total_qty"] > 0 else [] 
#         except NameError:
#              pass # Use empty list if helper is not defined in this scope

        
#         item_summary.append({
#             "item_code": item_code, 
#             "item_name": data["item_name"],
            
#             # --- POPULATED SUMMARY FIELDS ---
#             "fg_total_stock": flt(fg_actual), 
#             "fg_available_qty": flt(fg_available), # Unrestricted/Uncommitted stock based on general SRE
#             "fg_picked_submitted": flt(total_picked_submitted),
#             "fg_picked_draft": flt(total_picked_draft),
            
#             # --- OLD/GENERAL FIELDS ---
#             "total_pending_qty": data["total_qty"], # Total Procurement Need across all SOs for this item
#             "order_count": data["order_count"],
#             "total_reserved_qty": flt(total_reserved), # General item reserved from SREs
#             "raw_materials": materials
#         })
        
#     # Final Propagation Loop 
#     for so_item in final_pending_orders:
#         summary = next(i for i in item_summary if i['item_code'] == so_item.item_code)
        
#         # Attach *total* item data from the Summary back to the individual SO row
#         so_item['fg_total_stock'] = summary['fg_total_stock']
#         so_item['fg_total_reserved_qty'] = summary['total_reserved_qty']
#         so_item['fg_available_qty'] = summary['fg_available_qty'] 
#         so_item['fg_picked_submitted'] = summary['fg_picked_submitted']
#         so_item['fg_picked_draft'] = summary['fg_picked_draft']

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
#     is_subcontracted = cint(is_subcontracted)
#     item_code_field = "fg_item" if is_subcontracted else "item_code"
    
#     # Filter to ensure we get relevant Sales Order items
#     condition = "AND soi.bom_no IS NOT NULL AND soi.bom_no != ''" if is_subcontracted else "AND (soi.bom_no IS NULL OR soi.bom_no = '')"

#     # 1. Fetch Sales Order Items that are open and have pending delivery quantity
#     pending_orders_raw = frappe.db.sql(f"""
#         SELECT
#             soi.name AS so_item_name, 
#             soi.parent AS sales_order, 
#             so.customer AS customer,
#             soi.item_code, 
#             soi.item_name, 
#             soi.qty, 
#             soi.bom_no AS bom,
#             soi.delivered_qty
#         FROM `tabSales Order Item` AS soi 
#         JOIN `tabSales Order` AS so ON so.name = soi.parent
#         WHERE so.docstatus = 1 
#         AND so.status NOT IN ('On Hold', 'Completed', 'Cancelled', 'Closed')
#         AND soi.qty > soi.delivered_qty {condition}
#         ORDER BY so.transaction_date ASC, soi.item_code ASC
#     """, as_dict=True)

#     if not pending_orders_raw:
#         return {}

#     final_pending_orders = []

#     # 2. Iterate through items to attach Stock, PO, and Pick List data
#     for so_item in pending_orders_raw:
        
#         # --- A. INCOMING PURCHASE ORDER DATA ---
#         # Fetch Total Qty, Received Qty, and List of PO Names linked to this specific SO Item
#         po_stats = frappe.db.sql("""
#             SELECT 
#                 SUM(poi.qty), 
#                 SUM(poi.received_qty),
#                 GROUP_CONCAT(DISTINCT po.name SEPARATOR ', ')
#             FROM `tabPurchase Order Item` AS poi
#             JOIN `tabPurchase Order` AS po ON po.name = poi.parent
#             WHERE po.docstatus = 1 
#             AND po.status NOT IN ('Closed', 'Cancelled', 'Completed')
#             AND poi.sales_order = %(sales_order)s 
#             AND poi.{field} = %(item_code)s
#         """.format(field=item_code_field), {
#             'sales_order': so_item.sales_order, 
#             'item_code': so_item.item_code
#         })
        
#         # Safe extraction of SQL results
#         ordered_on_pos = flt(po_stats[0][0]) if po_stats and po_stats[0][0] else 0.0
#         received_on_pos = flt(po_stats[0][1]) if po_stats and po_stats[0][1] else 0.0
#         incoming_po_names = po_stats[0][2] if po_stats and po_stats[0][2] else ""

#         # --- B. PICK LIST RESERVATIONS (Display Only) ---
#         # Pick List Submitted (Processed/Picked)
#         pl_picked_qty = flt(frappe.db.sql("""
#             SELECT SUM(pli.picked_qty) FROM `tabPick List Item` pli 
#             JOIN `tabPick List` pl ON pl.name = pli.parent
#             WHERE pli.sales_order = %s AND pli.item_code = %s AND pl.docstatus = 1 
#             AND pl.status NOT IN ('Completed', 'Cancelled')
#         """, (so_item.sales_order, so_item.item_code))[0][0])
        
#         # Pick List Draft (Waiting to be picked)
#         pl_yet_to_pick_qty = flt(frappe.db.sql("""
#             SELECT SUM(pli.qty) FROM `tabPick List Item` pli 
#             JOIN `tabPick List` pl ON pl.name = pli.parent
#             WHERE pli.sales_order = %s AND pli.item_code = %s AND pl.docstatus = 0
#         """, (so_item.sales_order, so_item.item_code))[0][0])
        
#         total_pl_committed = pl_picked_qty + pl_yet_to_pick_qty

#         # --- C. CALCULATION LOGIC ---
        
#         # 1. Net Required Qty (SO Qty - Delivered)
#         qty_net_required = so_item.qty - so_item.delivered_qty
        
#         # 2. Calculate Pending Purchase based strictly on External Demand
#         # Logic: We need 10. We have ordered 5 from Vendor. We need to buy 5 more.
#         # (We do NOT subtract the Pick List quantity from the procurement suggestion, 
#         # as requested, to keep the 'need' aligned with the PO shortage).
#         qty_pending_purchase = qty_net_required - ordered_on_pos

#         # Only add to list if there is a pending delivery requirement (Qty > 0.001)
#         if qty_net_required > 0.001:
            
#             # --- D. POPULATE RESPONSE OBJECT ---
#             so_item['pending_qty'] = max(0, flt(qty_pending_purchase)) 
            
#             # PO Data
#             so_item['incoming_po_qty'] = ordered_on_pos  
#             so_item['received_po_qty'] = received_on_pos
#             so_item['incoming_po_names'] = incoming_po_names
            
#             # Pick List Data
#             so_item['pl_picked_qty'] = pl_picked_qty
#             so_item['pl_yet_to_pick_qty'] = pl_yet_to_pick_qty
#             so_item['fg_reserved_for_so_qty'] = total_pl_committed

#             final_pending_orders.append(so_item)

#     if not final_pending_orders:
#         return {}

#     # --- 3. Build Global Item Summary (For the top table) ---
#     item_summary_dict = defaultdict(lambda: {"total_qty": 0, "order_count": 0, "boms": set(), "item_name": ""})
    
#     for so in final_pending_orders:
#         item_code = so.item_code
#         item_summary_dict[item_code]["total_qty"] += so.pending_qty 
#         item_summary_dict[item_code]["order_count"] += 1
#         item_summary_dict[item_code]["item_name"] = so.item_name
#         if so.bom: item_summary_dict[item_code]["boms"].add(so.bom)
    
#     item_summary = []
#     for item_code, data in item_summary_dict.items():
        
#         # Fetch Real Stock (Actual in Bins)
#         fg_actual = flt(frappe.db.sql("SELECT SUM(actual_qty) FROM `tabBin` WHERE item_code = %s", item_code)[0][0] or 0)
        
#         # Fetch Reserved Stock (Stock Reservation Entry)
#         total_reserved = flt(frappe.db.sql("SELECT SUM(reserved_qty) FROM `tabStock Reservation Entry` WHERE item_code = %s AND docstatus = 1", item_code)[0][0] or 0)
        
#         fg_available = fg_actual - total_reserved
        
#         # Fetch Aggregate Pick List Info
#         picked_stats = frappe.db.sql("""
#             SELECT 
#                 (SELECT SUM(pli.picked_qty) FROM `tabPick List Item` pli JOIN `tabPick List` pl ON pl.name = pli.parent WHERE pli.item_code = %(ic)s AND pl.docstatus = 1 AND pl.status != 'Completed'),
#                 (SELECT SUM(pli.qty) FROM `tabPick List Item` pli JOIN `tabPick List` pl ON pl.name = pli.parent WHERE pli.item_code = %(ic)s AND pl.docstatus = 0)
#         """, {'ic': item_code})
        
#         total_picked_submitted = flt(picked_stats[0][0]) if picked_stats and picked_stats[0][0] else 0.0
#         total_picked_draft = flt(picked_stats[0][1]) if picked_stats and picked_stats[0][1] else 0.0

#         # Try to fetch raw materials (Subcontracting logic) if function exists
#         materials = [] 
#         bom = next(iter(data["boms"]), None)
#         try:
#              # Assuming 'get_bom_stock_details' is a helper available in the same module scope or needs to be ignored
#              if "get_bom_stock_details" in globals() and bom:
#                  materials = get_bom_stock_details(bom, data["total_qty"])
#         except Exception:
#             pass # Skip material breakdown if helper not found

#         item_summary.append({
#             "item_code": item_code, 
#             "item_name": data["item_name"],
            
#             "fg_total_stock": fg_actual, 
#             "fg_available_qty": fg_available, 
#             "fg_picked_submitted": total_picked_submitted,
#             "fg_picked_draft": total_picked_draft,
            
#             "total_pending_qty": data["total_qty"], 
#             "order_count": data["order_count"],
#             "total_reserved_qty": total_reserved, 
#             "raw_materials": materials
#         })

#     # --- 4. Propagate Summary Status back to individual rows for detailed display ---
#     for so_item in final_pending_orders:
#         summary = next(i for i in item_summary if i['item_code'] == so_item.item_code)
#         so_item['fg_total_stock'] = summary['fg_total_stock']
#         so_item['fg_total_reserved_qty'] = summary['total_reserved_qty']
#         so_item['fg_available_qty'] = summary['fg_available_qty'] 
#         so_item['fg_picked_submitted'] = summary['fg_picked_submitted']
#         so_item['fg_picked_draft'] = summary['fg_picked_draft']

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
#     Fetches Sales Orders with pending delivery items.
#     Calculates Procurement Need based on:
#     Need = (SO Qty - Delivered) - (Linked POs) - (Effective Stock Picked)
#     """
#     is_subcontracted = cint(is_subcontracted)
#     item_code_field = "fg_item" if is_subcontracted else "item_code"
    
#     # Filter conditions (Check BOM if Subcontracted)
#     condition = "AND soi.bom_no IS NOT NULL AND soi.bom_no != ''" if is_subcontracted else "AND (soi.bom_no IS NULL OR soi.bom_no = '')"

#     # 1. Base Query: Get Open Sales Order Items
#     pending_orders_raw = frappe.db.sql(f"""
#         SELECT
#             soi.name AS so_item_name, 
#             soi.parent AS sales_order, 
#             so.customer AS customer,
#             soi.item_code, 
#             soi.item_name, 
#             soi.qty, 
#             soi.bom_no AS bom,
#             soi.delivered_qty
#         FROM `tabSales Order Item` AS soi 
#         JOIN `tabSales Order` AS so ON so.name = soi.parent
#         WHERE so.docstatus = 1 
#         AND so.status NOT IN ('On Hold', 'Completed', 'Cancelled', 'Closed')
#         AND soi.qty > soi.delivered_qty {condition}
#         ORDER BY so.transaction_date ASC, soi.item_code ASC
#     """, as_dict=True)

#     if not pending_orders_raw:
#         return {}

#     final_pending_orders = []

#     # 2. Iterate Row-by-Row to calculate specific status
#     for so_item in pending_orders_raw:
        
#         # --- A. INCOMING PURCHASE ORDERS (SUPPLY) ---
#         # We need to know:
#         # 1. Total Ordered (Covers the requirement)
#         # 2. Total Received (Used to offset 'Pick List' counts to avoid double counting)
#         po_stats = frappe.db.sql("""
#             SELECT 
#                 SUM(poi.qty), 
#                 SUM(poi.received_qty),
#                 GROUP_CONCAT(DISTINCT po.name SEPARATOR ', ')
#             FROM `tabPurchase Order Item` AS poi
#             JOIN `tabPurchase Order` AS po ON po.name = poi.parent
#             WHERE po.docstatus = 1 
#             AND po.status NOT IN ('Closed', 'Cancelled', 'Completed')
#             AND poi.sales_order = %(sales_order)s 
#             AND poi.{field} = %(item_code)s
#         """.format(field=item_code_field), {
#             'sales_order': so_item.sales_order, 
#             'item_code': so_item.item_code
#         })
        
#         ordered_on_pos = flt(po_stats[0][0]) if po_stats and po_stats[0][0] else 0.0
#         received_on_pos = flt(po_stats[0][1]) if po_stats and po_stats[0][1] else 0.0
#         incoming_po_names = po_stats[0][2] if po_stats and po_stats[0][2] else ""

#         # --- B. STOCK RESERVATIONS (PICK LISTS) ---
#         # 1. Submitted Pick Lists (Physically picked or segregated)
#         pl_picked_qty = flt(frappe.db.sql("""
#             SELECT SUM(pli.picked_qty) FROM `tabPick List Item` pli 
#             JOIN `tabPick List` pl ON pl.name = pli.parent
#             WHERE pli.sales_order = %s AND pli.item_code = %s AND pl.docstatus = 1 
#             AND pl.status NOT IN ('Completed', 'Cancelled')
#         """, (so_item.sales_order, so_item.item_code))[0][0])
        
#         # 2. Draft Pick Lists (Intention to pick)
#         pl_yet_to_pick_qty = flt(frappe.db.sql("""
#             SELECT SUM(pli.qty) FROM `tabPick List Item` pli 
#             JOIN `tabPick List` pl ON pl.name = pli.parent
#             WHERE pli.sales_order = %s AND pli.item_code = %s AND pl.docstatus = 0
#         """, (so_item.sales_order, so_item.item_code))[0][0])
        
#         total_pl_committed = pl_picked_qty + pl_yet_to_pick_qty

#         # --- C. CALCULATION LOGIC (FIX FOR 10 vs 7) ---
        
#         qty_left_to_deliver = so_item.qty - so_item.delivered_qty
        
#         # Step C1: Calculate "Shelf Stock Used"
#         # Logic: If we ordered 5 on a PO and received 5, those 5 are now in stock.
#         # If we pick 3, it's likely from those 5. We shouldn't deduct 5 (PO) AND 3 (Pick).
#         # "Extra" stock used is: Total Picked - Received from Linked POs.
#         picked_from_shelf_stock = max(0, total_pl_committed - received_on_pos)
        
#         # Step C2: Total Coverage
#         # Coverage = External Supply (Ordered PO) + Internal Supply (Existing Shelf Stock)
#         deductible_coverage = ordered_on_pos + picked_from_shelf_stock
        
#         # Step C3: Pending Purchase
#         # If Req=10, PO=0, Pick=3. Shelf=3. Deduct=3. Result=7. (CORRECT)
#         qty_pending_purchase = qty_left_to_deliver - deductible_coverage

#         # --- D. APPEND RESULT ---
#         if qty_left_to_deliver > 0.001:
            
#             so_item['pending_qty'] = max(0, flt(qty_pending_purchase)) 
            
#             # Additional Context for UI
#             so_item['incoming_po_qty'] = ordered_on_pos  
#             so_item['received_po_qty'] = received_on_pos
#             so_item['incoming_po_names'] = incoming_po_names
            
#             so_item['pl_picked_qty'] = pl_picked_qty
#             so_item['pl_yet_to_pick_qty'] = pl_yet_to_pick_qty
#             so_item['fg_reserved_for_so_qty'] = total_pl_committed

#             final_pending_orders.append(so_item)

#     if not final_pending_orders:
#         return {}

#     # 3. Calculate Item Summaries (Top Table Aggregates)
#     item_summary_dict = defaultdict(lambda: {"total_qty": 0, "order_count": 0, "boms": set(), "item_name": ""})
    
#     for so in final_pending_orders:
#         item_code = so.item_code
#         item_summary_dict[item_code]["total_qty"] += so.pending_qty 
#         item_summary_dict[item_code]["order_count"] += 1
#         item_summary_dict[item_code]["item_name"] = so.item_name
#         if so.bom: item_summary_dict[item_code]["boms"].add(so.bom)
    
#     item_summary = []
#     for item_code, data in item_summary_dict.items():
        
#         # Global Stock Check
#         fg_actual = flt(frappe.db.sql("SELECT SUM(actual_qty) FROM `tabBin` WHERE item_code = %s", item_code)[0][0] or 0)
        
#         # Global Reservation Check (SRE)
#         total_reserved = flt(frappe.db.sql("SELECT SUM(reserved_qty) FROM `tabStock Reservation Entry` WHERE item_code = %s AND docstatus = 1", item_code)[0][0] or 0)
        
#         fg_available = fg_actual - total_reserved
        
#         # Global Pick Stats (For Display)
#         picked_stats = frappe.db.sql("""
#             SELECT 
#                 (SELECT SUM(pli.picked_qty) FROM `tabPick List Item` pli JOIN `tabPick List` pl ON pl.name = pli.parent WHERE pli.item_code = %(ic)s AND pl.docstatus = 1 AND pl.status != 'Completed'),
#                 (SELECT SUM(pli.qty) FROM `tabPick List Item` pli JOIN `tabPick List` pl ON pl.name = pli.parent WHERE pli.item_code = %(ic)s AND pl.docstatus = 0)
#         """, {'ic': item_code})
        
#         total_picked_submitted = flt(picked_stats[0][0]) if picked_stats and picked_stats[0][0] else 0.0
#         total_picked_draft = flt(picked_stats[0][1]) if picked_stats and picked_stats[0][1] else 0.0
        
#         # Raw Material Details (Optional Helper)
#         materials = [] 
#         bom = next(iter(data["boms"]), None)
#         try:
#              # Dynamically call BOM helper if available in system
#              if "get_bom_stock_details" in globals() and bom:
#                  materials = get_bom_stock_details(bom, data["total_qty"])
#         except Exception:
#             pass

#         item_summary.append({
#             "item_code": item_code, 
#             "item_name": data["item_name"],
            
#             "fg_total_stock": fg_actual, 
#             "fg_available_qty": fg_available, 
#             "fg_picked_submitted": total_picked_submitted,
#             "fg_picked_draft": total_picked_draft,
            
#             "total_pending_qty": data["total_qty"], 
#             "order_count": data["order_count"],
#             "total_reserved_qty": total_reserved, 
#             "raw_materials": materials
#         })

#     # 4. Attach Summaries back to Rows for Frontend
#     for so_item in final_pending_orders:
#         summary = next(i for i in item_summary if i['item_code'] == so_item.item_code)
#         so_item['fg_total_stock'] = summary['fg_total_stock']
#         so_item['fg_total_reserved_qty'] = summary['total_reserved_qty']
#         so_item['fg_available_qty'] = summary['fg_available_qty'] 
#         so_item['fg_picked_submitted'] = summary['fg_picked_submitted']
#         so_item['fg_picked_draft'] = summary['fg_picked_draft']

#     return {
#         "item_summary": sorted(item_summary, key=lambda x: x['total_pending_qty'], reverse=True),
#         "sales_orders": final_pending_orders
#     }



# import frappe
# from frappe.utils import flt, cint
# from collections import defaultdict

# @frappe.whitelist()
# def get_pending_so_with_material_stock(is_subcontracted=False):
#     is_subcontracted = cint(is_subcontracted)
#     join_field = "fg_item" if is_subcontracted else "item_code"
#     condition = "AND soi.bom_no IS NOT NULL AND soi.bom_no != ''" if is_subcontracted else "AND (soi.bom_no IS NULL OR soi.bom_no = '')"

#     # --- 1. Fetch Sales Order Lines ---
#     pending_orders = frappe.db.sql(f"""
#         SELECT
#             soi.name as so_row_name, soi.parent AS sales_order, so.customer, 
#             so.sales_partner AS jobber_name, soi.item_code, soi.item_name, 
#             soi.qty, soi.delivered_qty, soi.bom_no AS bom
#         FROM `tabSales Order Item` soi 
#         JOIN `tabSales Order` so ON so.name = soi.parent
#         WHERE so.docstatus = 1 AND so.status NOT IN ('On Hold', 'Completed', 'Cancelled', 'Closed')
#         AND soi.qty > soi.delivered_qty {condition}
#         ORDER BY so.transaction_date ASC, soi.item_code ASC
#     """, as_dict=True)

#     if not pending_orders: return {}

#     items = list(set(d.item_code for d in pending_orders))
#     item_summaries = defaultdict(lambda: {"draft_picks": 0, "sub_picks": 0, "qty_need": 0, "count": 0, "item_name": ""})

#     # --- 2. Global Inventory and All POs ---
#     po_data = frappe.db.sql(f"""
#         SELECT poi.parent as po_name, po.supplier, poi.sales_order, poi.qty, poi.{join_field} as item_code
#         FROM `tabPurchase Order Item` poi JOIN `tabPurchase Order` po ON po.name = poi.parent
#         WHERE poi.{join_field} IN %(items)s AND po.docstatus = 1 AND po.status NOT IN ('Closed', 'Cancelled', 'Completed')
#     """, {"items": items}, as_dict=True)

#     final_rows = []
#     # Allocation tracker to avoid double-deduction on multi-line SOs
#     so_linked_po_tracker = defaultdict(float)

#     for row in pending_orders:
#         it, so = row.item_code, row.sales_order
#         req = flt(row.qty) - flt(row.delivered_qty)
        
#         # --- A. PICK LISTS (This SO + Item) ---
#         picks = frappe.db.sql("""
#             SELECT SUM(pli.qty) as q, pl.docstatus 
#             FROM `tabPick List Item` pli JOIN `tabPick List` pl ON pl.name = pli.parent
#             WHERE pli.sales_order=%s AND pli.item_code=%s AND pl.docstatus != 2
#             GROUP BY pl.docstatus
#         """, (so, it), as_dict=True)
        
#         row["pick_draft"] = sum(p.q for p in picks if p.docstatus == 0)
#         row["pick_sub"] = sum(p.q for p in picks if p.docstatus == 1)

#         # --- B. INCOMING POs ---
#         # 1. Linked to THIS SO
#         this_so_pos = [p for p in po_data if p.item_code == it and p.sales_order == so]
#         total_so_linked = sum(flt(p.qty) for p in this_so_pos)
        
#         used_already = so_linked_po_tracker[(so, it)]
#         avail_linked = max(0, total_so_linked - used_already)
#         allocated = min(req, avail_linked)
#         so_linked_po_tracker[(so, it)] += allocated
        
#         row["linked_po_qty"] = allocated
#         row["linked_po_details"] = [{"id": p.po_name, "sup": p.supplier, "qty": p.qty} for p in this_so_pos]

#         # 2. Other POs
#         others = [p for p in po_data if p.item_code == it and p.sales_order != so]
#         row["other_po_qty"] = sum(flt(p.qty) for p in others)
#         row["other_po_list"] = [{"id": p.po_name, "sup": p.supplier, "qty": p.qty} for p in others]

#         # --- C. TOP TABLE DATA AGGREGATION ---
#         # Overall Draft/Sub picks for this ITEM (across ALL sales orders)
#         global_picks = frappe.db.sql("""
#             SELECT SUM(pli.qty) as q, pl.docstatus 
#             FROM `tabPick List Item` pli JOIN `tabPick List` pl ON pl.name = pli.parent
#             WHERE pli.item_code=%s AND pl.docstatus != 2
#             GROUP BY pl.docstatus
#         """, (it), as_dict=True)
        
#         summ = item_summaries[it]
#         summ["draft_picks"] = sum(p.q for p in global_picks if p.docstatus == 0)
#         summ["sub_picks"] = sum(p.q for p in global_picks if p.docstatus == 1)
#         summ["item_name"] = row.item_name
#         summ["qty_need"] += max(0, req - allocated - row["pick_sub"])
#         summ["count"] += 1
        
#         final_rows.append(row)

#     # Convert summaries to list
#     summ_list = []
#     for code, data in item_summaries.items():
#         avail = flt(frappe.db.get_value("Bin", {"item_code": code}, "actual_qty"))
#         summ_list.append({
#             "item_code": code, "item_name": data["item_name"], "total_need": data["qty_need"],
#             "avail": avail, "draft_picks": data["draft_picks"], "sub_picks": data["sub_picks"],
#             "so_count": data["count"]
#         })

#     return {
#         "item_summary": sorted(summ_list, key=lambda x: x['total_need'], reverse=True),
#         "sales_orders": final_rows
#     }


# import frappe
# from frappe.utils import flt, cint
# from collections import defaultdict

# @frappe.whitelist()
# def get_pending_so_with_material_stock(is_subcontracted=False):
#     is_subcontracted = cint(is_subcontracted)
#     join_field = "fg_item" if is_subcontracted else "item_code"
#     condition = "AND soi.bom_no IS NOT NULL AND soi.bom_no != ''" if is_subcontracted else "AND (soi.bom_no IS NULL OR soi.bom_no = '')"

#     # --- 1. Fetch Sales Order Lines ---
#     pending_orders = frappe.db.sql(f"""
#         SELECT
#             soi.name as so_row_name, soi.parent AS sales_order, so.customer, 
#             so.sales_partner AS jobber_name, soi.item_code, soi.item_name, 
#             soi.qty, soi.delivered_qty, soi.bom_no AS bom
#         FROM `tabSales Order Item` soi 
#         JOIN `tabSales Order` so ON so.name = soi.parent
#         WHERE so.docstatus = 1 AND so.status NOT IN ('On Hold', 'Completed', 'Cancelled', 'Closed')
#         AND soi.qty > soi.delivered_qty {condition}
#         ORDER BY so.transaction_date ASC, soi.item_code ASC, soi.idx ASC
#     """, as_dict=True)

#     if not pending_orders: return {}

#     items = list(set(d.item_code for d in pending_orders))
    
#     # --- 2. Global Inventory and All POs ---
#     po_data = frappe.db.sql(f"""
#         SELECT poi.parent as po_name, po.supplier, poi.sales_order, poi.qty, poi.{join_field} as item_code
#         FROM `tabPurchase Order Item` poi JOIN `tabPurchase Order` po ON po.name = poi.parent
#         WHERE poi.{join_field} IN %(items)s AND po.docstatus = 1 AND po.status NOT IN ('Closed', 'Cancelled', 'Completed')
#     """, {"items": items}, as_dict=True)

#     # --- 3. FETCH ALL PICK LIST DATA IN ONE GO ---
#     # We get totals per Sales Order and Item to manage the "Allocation Bank"
#     pick_data_raw = frappe.db.sql("""
#         SELECT pli.sales_order, pli.item_code, SUM(pli.qty) as total_qty, pl.docstatus 
#         FROM `tabPick List Item` pli JOIN `tabPick List` pl ON pl.name = pli.parent
#         WHERE pli.item_code IN %s AND pl.docstatus != 2
#         GROUP BY pli.sales_order, pli.item_code, pl.docstatus
#     """, (items,), as_dict=True)

#     # Convert Pick Data to a manageable dictionary: {(so, item, docstatus): qty}
#     pick_bank = defaultdict(float)
#     for p in pick_data_raw:
#         pick_bank[(p.sales_order, p.item_code, p.docstatus)] = flt(p.total_qty)

#     final_rows = []
    
#     # Trackers to avoid double-deduction on multiple rows of same item in same SO
#     so_linked_po_tracker = defaultdict(float)
#     so_pick_sub_tracker = defaultdict(float)
#     so_pick_draft_tracker = defaultdict(float)

#     for row in pending_orders:
#         it, so = row.item_code, row.sales_order
#         req = flt(row.qty) - flt(row.delivered_qty)
        
#         # --- A. DISTRIBUTE SUBMITTED PICKS (DOCSTATUS 1) ---
#         total_sub_avail = pick_bank.get((so, it, 1), 0.0)
#         already_used_sub = so_pick_sub_tracker[(so, it)]
        
#         pick_sub_for_this_row = min(req, max(0, total_sub_avail - already_used_sub))
#         row["pick_sub"] = pick_sub_for_this_row
#         so_pick_sub_tracker[(so, it)] += pick_sub_for_this_row

#         # --- B. DISTRIBUTE DRAFT PICKS (DOCSTATUS 0) ---
#         # Note: We reduce need first by pick_sub before checking draft coverage
#         rem_after_sub = max(0, req - pick_sub_for_this_row)
#         total_draft_avail = pick_bank.get((so, it, 0), 0.0)
#         already_used_draft = so_pick_draft_tracker[(so, it)]
        
#         pick_draft_for_this_row = min(rem_after_sub, max(0, total_draft_avail - already_used_draft))
#         row["pick_draft"] = pick_draft_for_this_row
#         so_pick_draft_tracker[(so, it)] += pick_draft_for_this_row
#         rem_after_all_picks = max(0, req - pick_sub_for_this_row - pick_draft_for_this_row)
#         # --- C. DISTRIBUTE LINKED POs ---
#         rem_after_picks = max(0, req - pick_sub_for_this_row)
#         this_so_pos = [p for p in po_data if p.item_code == it and p.sales_order == so]
#         total_so_linked = sum(flt(p.qty) for p in this_so_pos)
        
#         used_po_already = so_linked_po_tracker[(so, it)]
#         avail_linked_po = max(0, total_so_linked - used_po_already)
#         allocated_po = min(rem_after_all_picks, avail_linked_po)
        
#         so_linked_po_tracker[(so, it)] += allocated_po
#         row["linked_po_qty"] = allocated_po
#         row["linked_po_details"] = [{"id": p.po_name, "sup": p.supplier, "qty": p.qty} for p in this_so_pos]

#         # D. Other Global PO Info (for display only, not row math)
#         others = [p for p in po_data if p.item_code == it and p.sales_order != so]
#         row["other_po_qty"] = sum(flt(p.qty) for p in others)
#         row["other_po_list"] = [{"id": p.po_name, "sup": p.supplier, "qty": p.qty} for p in others]

#         final_rows.append(row)

#     # --- 4. ITEM SUMMARY (GLOBAL) ---
#     item_summaries = defaultdict(lambda: {"qty_need": 0, "item_name": ""})
#     for r in final_rows:
#         it = r.item_code
#         item_summaries[it]["item_name"] = r.item_name
#         # Need = Req - Picked(Sub) - LinkedPO
#         item_summaries[it]["qty_need"] += max(0, (flt(r.qty) - flt(r.delivered_qty)) - r.pick_sub - r.linked_po_qty)

#     summ_list = []
#     for it, data in item_summaries.items():
#         avail = flt(frappe.db.get_value("Bin", {"item_code": it}, "actual_qty"))
#         global_picks = frappe.db.sql("""
#             SELECT SUM(pli.qty) as q, pl.docstatus 
#             FROM `tabPick List Item` pli JOIN `tabPick List` pl ON pl.name = pli.parent
#             WHERE pli.item_code=%s AND pl.docstatus != 2
#             GROUP BY pl.docstatus
#         """, (it), as_dict=True)
        
#         summ_list.append({
#             "item_code": it, "item_name": data["item_name"], "total_need": data["qty_need"], "avail": avail,
#             "draft_picks": sum(p.q for p in global_picks if p.docstatus == 0),
#             "sub_picks": sum(p.q for p in global_picks if p.docstatus == 1),
#         })

#     return {"item_summary": sorted(summ_list, key=lambda x: x['total_need'], reverse=True), "sales_orders": final_rows}






import frappe
from frappe.utils import flt, cint
from collections import defaultdict

@frappe.whitelist()
def get_pending_so_with_material_stock(is_subcontracted=False, exclude_po=None, this_doc=None):
    """exclude_po: the Purchase Order the dialog is open on (its own saved rows are counted
    by the save check as this document, not as another PO)."""
    is_subcontracted = cint(is_subcontracted)
    join_field = "fg_item" if is_subcontracted else "item_code"
    if is_subcontracted:
        condition = "AND soi.bom_no IS NOT NULL AND soi.bom_no != ''"
    else:
        # A single item_code can carry more than one Sales Order Item row on
        # the same order — one line built against a BOM, another line for the
        # same item bought as-is — and each row's OWN bom_no is what decides
        # which path it belongs to, never a sibling row's. Previously any row
        # was excluded from the plain-buy fetch if ANY other row for the same
        # (parent, item_code) had a BOM, which hid a genuinely non-BOM row
        # from Purchase/Material Request planning whenever a BOM-tagged
        # sibling row existed for the same item.
        condition = "AND (soi.bom_no IS NULL OR soi.bom_no = '')"

    # --- 1. Fetch Sales Order Lines ---
    pending_orders = frappe.db.sql(f"""
        SELECT
            soi.name as so_row_name, soi.parent AS sales_order, so.customer, so.customer_name,
            so.sales_partner AS jobber_name, soi.item_code, soi.item_name, soi.idx AS so_idx,
            soi.qty, soi.delivered_qty, soi.bom_no AS bom
        FROM `tabSales Order Item` soi
        JOIN `tabSales Order` so ON so.name = soi.parent
        WHERE so.docstatus = 1 AND so.status NOT IN ('On Hold', 'Completed', 'Cancelled', 'Closed')
        AND IFNULL(so.custom_old_record_item_is_disabled, 0) = 0
        AND soi.qty > soi.delivered_qty {condition}
        ORDER BY so.transaction_date ASC, soi.item_code ASC, soi.idx ASC
    """, as_dict=True)

    if not pending_orders: return {}

    items = list(set(d.item_code for d in pending_orders))
    
    # --- 2. Global Inventory and All POs (JOIN with tabSupplier for the Name) ---
    # Draft Purchase Orders count as coverage here, exactly as they already do
    # in the Sales Order over-order guard (custom_script.get_so_item_commitment,
    # `po.docstatus IN (0, 1)`). Counting only submitted POs made this dialog
    # disagree with the guard that runs on save: it offered the full remaining
    # qty even though a draft PO already held it, and saving the resulting PO
    # was then rejected as over the Sales Order line's own need — an error
    # about a document this dialog never mentioned. Each row carries its own
    # `is_draft` so every figure derived from it can say which part is still
    # only a draft rather than silently folding the two together.
    po_data = frappe.db.sql(f"""
        SELECT
            poi.parent as po_name,
            po.supplier as supplier_id,
            sup.supplier_name,
            poi.sales_order,
            so.customer_name AS so_customer_name,
            poi.qty,
            poi.subcontracted_quantity,
            po.docstatus,
            poi.{join_field} as item_code
        FROM `tabPurchase Order Item` poi
        JOIN `tabPurchase Order` po ON po.name = poi.parent
        LEFT JOIN `tabSupplier` sup ON po.supplier = sup.name
        LEFT JOIN `tabSales Order` so ON so.name = poi.sales_order
        WHERE poi.{join_field} IN %(items)s
        AND po.docstatus IN (0, 1)
        AND po.status NOT IN ('Closed', 'Cancelled', 'Completed')
    """, {"items": items}, as_dict=True)

    for p in po_data:
        p.is_draft = 1 if cint(p.docstatus) == 0 else 0

    # A subcontracted PO row's own qty is a one-time commitment already spent
    # the moment ERPNext turns it into an SCO (subcontracted_quantity climbs
    # to match) — from then on that qty represents production already fully
    # ordered, not open capacity still able to absorb a NEW shortfall. Only
    # the un-subcontracted remainder (qty - subcontracted_quantity) is real,
    # still-available coverage; crediting the full original qty here credited
    # the same 100 units twice — once as the 90 units it already produced
    # (reflected in picks/stock), again as "still covers this 10-unit gap"
    # for a subcontract PO that in fact has zero spare capacity left to give.
    if is_subcontracted:
        for p in po_data:
            p.qty = max(0, flt(p.qty) - flt(p.subcontracted_quantity))

    # --- 3. FETCH ALL PICK LIST DATA IN ONE GO ---
    # Row-level detail, not a pre-summed total — a single (Sales Order, item)
    # pool used to be handed out to sibling lines by a running tracker below,
    # which silently credited a bom-tagged line's own already-DELIVERED pick
    # to a completely different, non-BOM line for the same item on the same
    # order (exposed once such a non-BOM line stopped being excluded from
    # this dialog entirely — see get_pending_so_with_material_stock's BOM
    # condition above). sales_order_item/picked_qty/delivered_qty let each
    # pending row claim only its OWN pick, and only the still-undelivered
    # remainder of it — once delivered, that stock has already left the
    # warehouse and is no longer available to offset anything.
    pick_data_raw = frappe.db.sql("""
        SELECT pli.sales_order, pli.item_code, pli.sales_order_item,
               pli.qty, pli.picked_qty, IFNULL(pli.delivered_qty, 0) AS delivered_qty,
               pl.docstatus, pl.status AS pl_status
        FROM `tabPick List Item` pli JOIN `tabPick List` pl ON pl.name = pli.parent
        WHERE pli.item_code IN %s AND pl.docstatus != 2
    """, (items,), as_dict=True)

    for p in pick_data_raw:
        if p.pl_status == "Completed":
            p.delivered_qty = p.picked_qty

    pick_rows_by_so_item = defaultdict(list)
    for p in pick_data_raw:
        pick_rows_by_so_item[(p.sales_order, p.item_code)].append(p)

    # The same item_code can appear on more than one line of the same Sales
    # Order (one line built against a BOM, another bought as-is) — only when
    # that's genuinely the case is a pick scoped down to its own
    # sales_order_item; a single-line item still claims the whole (SO, item)
    # pool, so a Pick List whose sales_order_item link happens to be missing
    # (an older/manually-created pick) is never silently dropped.
    rows_per_so_item = defaultdict(set)
    for r in pending_orders:
        rows_per_so_item[(r.sales_order, r.item_code)].add(r.so_row_name)

    # Indexed once by item_code so the per-row "this SO's POs" / "other SOs'
    # POs" split below scans only the (typically small) list of POs for THAT
    # item, not the full po_data list for every single pending SO row — with
    # many distinct items and many POs, that used to be an O(rows x all POs)
    # scan repeated on every row.
    po_by_item = defaultdict(list)
    for p in po_data:
        po_by_item[p.item_code].append(p)

    # Qty already REQUESTED for these orders on a Material Request but not yet
    # turned into a Purchase Order (qty - ordered_qty). Without this the
    # dialog offered the full remaining qty for direct purchase even when an
    # MR for it was already sitting open — confirmed live: an order 20 short
    # with 10 on a PO and 10 open on a Material Request still offered 10 to
    # buy here, and taking it would have left that MR's 10 stranded, open
    # forever, having quietly ordered the same 10 twice. Only submitted MRs
    # count: a draft one commits nothing.
    mr_open_rows = frappe.db.sql("""
        SELECT mri.sales_order, mri.item_code, mri.parent AS mr_name,
               mr.status, (mri.qty - mri.ordered_qty) AS open_qty
        FROM `tabMaterial Request Item` mri
        JOIN `tabMaterial Request` mr ON mr.name = mri.parent
        WHERE mr.docstatus = 1
          AND (mri.qty - mri.ordered_qty) > 0
          AND mri.sales_order IS NOT NULL AND mri.sales_order != ''
    """, as_dict=True)
    mr_open_by_so_item = defaultdict(lambda: {"qty": 0.0, "links": []})
    for r in mr_open_rows:
        entry = mr_open_by_so_item[(r.sales_order, r.item_code)]
        entry["qty"] += flt(r.open_qty)
        entry["links"].append({"id": r.mr_name, "status": r.status, "qty": flt(r.open_qty)})

    from erp_dacsinc_custom.custom_script import po_room_by_so_item
    po_room = po_room_by_so_item([r.so_row_name for r in pending_orders], exclude_po, this_doc)

    final_rows = []

    so_linked_po_tracker = defaultdict(float)
    rm_bom_cache = {}

    for row in pending_orders:
        it, so = row.item_code, row.sales_order
        req = flt(row.qty) - flt(row.delivered_qty)

        # --- A. PICKS LOGIC ---
        all_picks = pick_rows_by_so_item.get((so, it), [])
        if len(rows_per_so_item[(so, it)]) > 1:
            scoped_picks = [p for p in all_picks if not p.sales_order_item or p.sales_order_item == row.so_row_name]
        else:
            scoped_picks = all_picks

        pick_sub_for_this_row = min(req, sum(
            max(0, flt(p.picked_qty) - flt(p.delivered_qty)) for p in scoped_picks if p.docstatus == 1
        ))
        row["pick_sub"] = pick_sub_for_this_row

        rem_after_sub = max(0, req - pick_sub_for_this_row)
        pick_draft_for_this_row = min(rem_after_sub, sum(
            flt(p.qty) for p in scoped_picks if p.docstatus == 0
        ))
        row["pick_draft"] = pick_draft_for_this_row

        rem_after_all_picks = max(0, req - pick_sub_for_this_row - pick_draft_for_this_row)

        # --- B. DISTRIBUTE LINKED POs ---
        # Submitted POs are consumed BEFORE draft ones. Both cover the line, so
        # the total is the same either way, but the order decides which part of
        # the coverage gets reported as "still only a draft" — and the honest
        # answer is whatever is left after the firm commitments are counted.
        # Draft-first would understate it, making a line look firmly covered
        # while the only thing holding the qty is a PO nobody has submitted.
        item_pos = po_by_item.get(it, [])
        this_so_pos = [p for p in item_pos if p.sales_order == so]
        submitted_so_pos = [p for p in this_so_pos if not p.is_draft]
        draft_so_pos = [p for p in this_so_pos if p.is_draft]

        avail_submitted = max(0, sum(flt(p.qty) for p in submitted_so_pos)
                              - so_linked_po_tracker[(so, it, 1)])
        allocated_submitted = min(rem_after_all_picks, avail_submitted)
        so_linked_po_tracker[(so, it, 1)] += allocated_submitted

        avail_draft = max(0, sum(flt(p.qty) for p in draft_so_pos)
                          - so_linked_po_tracker[(so, it, 0)])
        allocated_draft = min(max(0, rem_after_all_picks - allocated_submitted), avail_draft)
        so_linked_po_tracker[(so, it, 0)] += allocated_draft

        allocated_po = allocated_submitted + allocated_draft
        row["linked_po_qty"] = allocated_po
        row["linked_po_draft_qty"] = allocated_draft

        # Here we use supplier_name and fallback to supplier_id. Zero-capacity
        # rows (a subcontracted PO already fully turned into an SCO, nothing
        # left to give) are left out — they're not open coverage anymore,
        # just history, and listing them as "linked" here reads as unclaimed
        # capacity that in fact no longer exists.
        row["linked_po_details"] = [
            {"id": p.po_name, "sup": p.supplier_name or p.supplier_id, "qty": p.qty,
             "draft": p.is_draft}
            for p in this_so_pos if flt(p.qty) > 0
        ]

        # --- C. Other Global PO Info ---
        # "Other" collapses two very different situations that were
        # previously indistinguishable here: a PO with no sales_order at all
        # (unclaimed general stock — could still help this order) versus one
        # earmarked for a SPECIFIC different Sales Order (already spoken for,
        # not really available to this one). Carrying sales_order/customer
        # through lets the dialog say which is which instead of just "Other".
        others = [p for p in item_pos if p.sales_order != so]
        row["other_po_qty"] = sum(flt(p.qty) for p in others)
        row["other_po_draft_qty"] = sum(flt(p.qty) for p in others if p.is_draft)
        row["other_po_list"] = [
            {
                "id": p.po_name, "sup": p.supplier_name or p.supplier_id, "qty": p.qty,
                "sales_order": p.sales_order or None, "so_customer_name": p.so_customer_name,
                "draft": p.is_draft,
            }
            for p in others
        ]

        # --- C2. ALREADY ON AN OPEN MATERIAL REQUEST ---
        # An open MR is a request that still has to become a Purchase Order.
        # It is netted off here so this dialog can never offer the same qty
        # for a second, direct purchase, and the MR itself is carried through
        # so the row can say WHICH request already covers it — the right move
        # for that qty is "Get Items from MR", not another PO.
        mr_cover = mr_open_by_so_item.get((so, it), {"qty": 0.0, "links": []})
        rem_after_po = max(0, rem_after_all_picks - allocated_po)
        allocated_mr = min(rem_after_po, flt(mr_cover["qty"]))
        row["mr_open_qty"] = allocated_mr
        row["mr_open_details"] = mr_cover["links"] if allocated_mr > 0 else []

        # Nothing left to buy for this exact (Sales Order, item) line once
        # picks, its own linked PO and any open Material Request already
        # cover it — leaving it in the dialog with a Final of 0 (checkbox
        # permanently disabled anyway) just clutters the list with rows
        # nobody can act on.
        to_buy = max(0, rem_after_po - allocated_mr)
        # Never more than saving the PO will accept: the line's qty minus every PO already
        # linked to it, as guard_po_item_not_over_so_need counts (any PO status — the
        # figures above skip Completed / Closed POs and match by order, not by line).
        room, room_docs = po_room.get(row.so_row_name, (to_buy, []))
        if room < to_buy:
            to_buy = room
            row["po_room_docs"] = room_docs
        if to_buy <= 0.001:
            continue
        # The one figure the row is actually offering to buy. Kept on the row
        # so the overview can total THIS, rather than re-deriving a need from a
        # shorter subtraction of its own — that second formula omitted draft
        # picks and any open Material Request, so the overview announced 26
        # still to buy above rows that between them offered 14.
        row["to_buy"] = flt(to_buy, 2)

        # --- D. RM physical-stock check (subcontract/BOM rows only) ---
        # Hard block, no override: a BOM row this dialog would send on to
        # validate_and_get_items_for_po must already show as blocked here,
        # or "select all" would happily check a row the backend then
        # silently drops. qty_needed mirrors the client's own `to_buy` math
        # (req - linked PO - sub picks - draft picks) so the two agree.
        #
        # Against this Sales Order's own share, same as its widget. Strict:
        # "short" AND "held" (on the shelf but reserved for another order)
        # both block — rm_state only tells the dialog which label to show.
        row["rm_in_stock"] = True
        row["rm_state"] = "covered"
        row["rm_shortage_items"] = []
        row["rm_held_lines"] = []
        row["rm_block_reason"] = ""
        if is_subcontracted and row.bom:
            rm = check_bom_rm_for_so(row.bom, to_buy, row.sales_order, rm_bom_cache)
            row["rm_state"] = rm["state"]
            row["rm_in_stock"] = rm["state"] == RM_COVERED
            row["rm_shortage_items"] = [
                {"item_code": l["item_code"], "uom": l["uom"], "required_qty": l["required"],
                 "available_qty": l["own"], "reserved_for": list((l.get("held_by") or {}).keys())}
                for l in rm["lines"] if l["state"] != RM_COVERED]
            row["rm_held_lines"] = rm_held_warning(rm["lines"])
            row["rm_block_reason"] = rm_not_available_text(rm["lines"])
            # Same count as "Create SCO & Material Transfer" (3-decimal precision): a row
            # the 2-decimal check above rounds up to "covered" must not be offered either.
            if row["rm_in_stock"]:
                short = rm_short_lines([{"bom": row.bom, "qty": to_buy, "sales_order": row.sales_order}])
                if short:
                    row["rm_in_stock"], row["rm_state"] = False, RM_SHORT
                    row["rm_block_reason"] = rm_short_text(short)
                    row["rm_shortage_items"] = [{"item_code": l["item_code"], "uom": l["uom"], "required_qty": l["required"],
                                                 "available_qty": l["can_send"], "reserved_for": list(l["held_by"])} for l in short]

        final_rows.append(row)

    # --- 3b. One order's lines share its raw material ---
    # Each row's RM check above judges the row alone. Lines of the same Sales Order draw on
    # the same stock, so — as its Item Stock & Action Plan does — they take it in line order:
    # a later line whose raw material the earlier ones use up is blocked here too (the Add
    # step and the PO submit check would refuse it anyway, rm_short_lines).
    if is_subcontracted:
        by_so = defaultdict(list)
        for r in final_rows:
            by_so[r.sales_order].append(r)
        for so_rows in by_so.values():
            if len(so_rows) < 2:
                continue
            taken = []
            for r in sorted(so_rows, key=lambda x: cint(x.so_idx)):
                if not r["rm_in_stock"]:
                    continue
                me = {"bom": r.bom, "qty": r.to_buy, "sales_order": r.sales_order}
                mine = rm_rows_requirement([me])
                short = [l for l in rm_short_lines(taken + [me]) if l["item_code"] in mine]
                if short:
                    r["rm_in_stock"], r["rm_state"] = False, RM_SHORT
                    r["rm_block_reason"] = rm_short_text(short) + " — after this order's earlier lines take theirs"
                    r["rm_shortage_items"] = [{"item_code": l["item_code"], "uom": l["uom"], "required_qty": l["required"],
                                               "available_qty": l["can_send"], "reserved_for": list(l["held_by"])} for l in short]
                else:
                    taken.append(me)

    # --- 4. ITEM SUMMARY (GLOBAL) ---
    item_summaries = defaultdict(lambda: {"qty_need": 0, "item_name": "", "draft_po": 0.0, "draft_po_ids": []})
    for r in final_rows:
        it = r.item_code
        item_summaries[it]["item_name"] = r.item_name
        item_summaries[it]["qty_need"] += flt(r.to_buy)
        # How much of this item's need is being held down by a PO that is
        # still only a draft, and which POs those are — so the overview can
        # say WHY a need reads lower than the orders on screen suggest,
        # instead of just showing a smaller number.
        item_summaries[it]["draft_po"] += flt(r.get("linked_po_draft_qty") or 0)
        for p in (r.get("linked_po_details") or []):
            if p.get("draft") and p["id"] not in item_summaries[it]["draft_po_ids"]:
                item_summaries[it]["draft_po_ids"].append(p["id"])

    # Bulk-fetch stock + pick totals for every summarized item in one query
    # each, instead of one Bin lookup and one Pick List query per unique
    # item — with many distinct items across many pending orders this was a
    # pair of round-trips per item instead of a pair for the whole dialog.
    # "Available" is scoped to the main stock warehouse (VV Puram - IND) —
    # stock sitting in other warehouses (POS counters, other stores) isn't
    # actually available for fulfillment/procurement decisions here.
    summary_items = tuple(item_summaries.keys()) or ("",)
    summary_bin_rows = frappe.db.sql("""
        SELECT item_code, SUM(actual_qty) as actual_qty FROM `tabBin`
        WHERE item_code IN %s AND warehouse = %s GROUP BY item_code
    """, (summary_items, "VV Puram - IND"), as_dict=True)
    # Rounded to 2dp — same reasoning as get_pending_so_with_raw_materials_summary's
    # stock_map: a raw UOM-conversion remainder must not survive into this
    # dialog's qty-need math as a fake fractional shortage.
    summary_avail_map = {r.item_code: flt(r.actual_qty, 2) for r in summary_bin_rows}

    # Only picks that are still HOLDING stock count. A submitted Pick List that
    # has been delivered — or a Completed one, where the whole picked qty has
    # gone out — is a finished transaction: the goods have left the warehouse
    # and are already absent from "In Stock" above, so carrying their qty here
    # showed a huge historical total beside a small live need and read as if
    # hundreds of units were sitting reserved somewhere. Same rule the per-row
    # figures already use (see pick_data_raw's picked_qty - delivered_qty and
    # its Completed override); this summary was the one place still summing
    # every Pick List ever raised.
    summary_pick_rows = frappe.db.sql("""
        SELECT pli.item_code, pl.docstatus, pl.status AS pl_status,
               SUM(pli.qty) AS draft_qty,
               SUM(GREATEST(IFNULL(pli.picked_qty, 0) - IFNULL(pli.delivered_qty, 0), 0)) AS held_qty
        FROM `tabPick List Item` pli JOIN `tabPick List` pl ON pl.name = pli.parent
        WHERE pli.item_code IN %s AND pl.docstatus != 2
        GROUP BY pli.item_code, pl.docstatus, pl.status
    """, (summary_items,), as_dict=True)
    summary_picks_by_item = defaultdict(list)
    for p in summary_pick_rows:
        summary_picks_by_item[p.item_code].append(p)

    # Stock of a sold item that was actually bought as RAW MATERIAL for a BOM
    # is on the shelf but owed to a Subcontract PO, so it must not read as
    # available to cover a sold line of that same item here either — same
    # reservation the Item Stock & Action Plan (rm_earmarked_qty) and the
    # Material Request fetch dialog apply, off the same pool
    # (_rm_stock_pools), so the three cannot disagree about who owns a unit.
    from erp_dacsinc_custom.order_flow_api import _rm_stock_pools
    summary_rm_pools = (_rm_stock_pools(set(summary_items), "VV Puram - IND")
                        if summary_items != ("",) else {})

    summ_list = []
    for it, data in item_summaries.items():
        rm_earmarked = flt(sum(
            q for q in (((summary_rm_pools.get(it) or {}).get("earmarked") or {}).values())
            if flt(q) > 0.001), 2)
        avail = max(0.0, flt(summary_avail_map.get(it, 0.0)) - rm_earmarked)
        global_picks = summary_picks_by_item.get(it, [])

        summ_list.append({
            "item_code": it, "item_name": data["item_name"], "total_need": data["qty_need"], "avail": avail,
            # Shown beside In Stock so the gap between the two is explained
            # rather than looking like a wrong stock figure.
            "rm_earmarked": rm_earmarked,
            "draft_picks": flt(sum(flt(p.draft_qty) for p in global_picks if p.docstatus == 0), 2),
            "sub_picks": flt(sum(flt(p.held_qty) for p in global_picks
                                 if p.docstatus == 1 and p.pl_status != "Completed"), 2),
            "draft_po_qty": flt(data["draft_po"], 2),
            "draft_po_ids": data["draft_po_ids"],
        })

    return {"item_summary": sorted(summ_list, key=lambda x: x['total_need'], reverse=True), "sales_orders": final_rows}




def get_item_details_for_po(item_code, uom=None):
    if not item_code: return {}
    details = frappe.db.get_value(
        "Item", item_code,
        ["purchase_uom", "stock_uom", "description", "item_name", "last_purchase_rate",
         "valuation_rate", "gst_hsn_code"],
        as_dict=True,
    )
    if not details: return {}
    # `uom` may be forced by the caller (e.g. the row's own SO-item uom) —
    # the conversion factor must be looked up against THAT uom, never a
    # different one, or it silently misstates the row's actual stock qty.
    uom = uom or details.purchase_uom or details.stock_uom
    if uom == details.stock_uom:
        factor = 1.0
    else:
        factor = flt(frappe.db.get_value("UOM Conversion Detail", {"parent": item_code, "uom": uom}, "conversion_factor")) or 1.0

    # A grid row added by script (rather than typed in by hand) never runs
    # ERPNext's own item_code trigger, so nothing populates rate on its own.
    # The correct source is the system's standard Buying Price List (Buying
    # Settings) — same lookup a human typing this item_code into a PO row
    # gets via ERPNext's own get_item_details.
    from erpnext.stock.get_item_details import get_item_price
    from frappe.utils import nowdate

    buying_price_list = frappe.db.get_single_value("Buying Settings", "buying_price_list")
    price_list_rate = 0
    if buying_price_list:
        # ignore_party=True: this helper has no customer/supplier context to
        # offer, so go straight for the general (party-less) Item Price row
        # rather than get_price_list_rate_for's default path, which — with
        # no `qty` passed — silently drops even a matching general-price row.
        price_rows = get_item_price(
            frappe._dict({
                "price_list": buying_price_list,
                "uom": uom,
                "transaction_date": nowdate(),
            }),
            item_code,
            ignore_party=True,
        )
        # get_item_price only matches an Item Price row whose OWN uom is
        # blank or exactly equal to the uom passed in — an Item Price
        # recorded against stock_uom (the common case; nothing forces a
        # supplier's Item Price to also carry a purchase_uom variant) never
        # matches a caller asking in a different uom, and silently returns
        # nothing. Mirrors get_price_list_rate_for's own stock_uom retry —
        # without it, a script-added row with any uom other than exactly
        # what the Item Price record happens to use always priced at 0,
        # even though a human typing the same item_code into the grid would
        # see the correct rate (core's own item_code trigger does retry).
        if not price_rows and uom != details.stock_uom:
            price_rows = get_item_price(
                frappe._dict({
                    "price_list": buying_price_list,
                    "uom": details.stock_uom,
                    "transaction_date": nowdate(),
                }),
                item_code,
                ignore_party=True,
            )
        if price_rows:
            row_rate, row_uom = flt(price_rows[0][1]), price_rows[0][2]
            price_list_rate = row_rate if row_uom == uom else row_rate * factor

    # Mirrors erpnext.stock.get_item_details.get_price_list_rate exactly:
    # when the price list has nothing, ERPNext's own native item_code
    # handler falls back to last_purchase_rate — UNLESS Buying Settings'
    # "disable_last_purchase_rate" is checked, in which case it deliberately
    # leaves rate at 0 rather than substitute a stale historical price. This
    # system has that setting checked, so a script-added row must land on
    # the exact same 0 a human typing the item code would see — silently
    # falling back anyway (the previous behavior here) contradicted this
    # system's own configured standard. No valuation_rate fallback either:
    # ERPNext's own buying rate resolution doesn't have one.
    rate = price_list_rate
    if not rate and not frappe.db.get_single_value("Buying Settings", "disable_last_purchase_rate"):
        rate = flt(details.last_purchase_rate)
    return {
        "uom": uom, "stock_uom": details.stock_uom, "description": details.description,
        "item_name": details.item_name, "conversion_factor": factor, "rate": rate,
        "price_list_rate": price_list_rate,
        # gst_hsn_code is a fetch_from field (item_code.gst_hsn_code) — that
        # copy only ever fires from the actual Link field's UI control, never
        # from a script-added row (frm.add_child / frappe.model.set_value),
        # so a script-added row must carry it explicitly or it stays blank.
        "gst_hsn_code": details.gst_hsn_code,
    }


@frappe.whitelist()
def default_subcontract_service_item(fg_item=None):
	"""Service Item for the Add Subcontract Item dialog: the one on this Finished Good's active Subcontracting BOM,
	else the one most Subcontracting BOMs use (Stitching Charges here). Only enabled, non-stock items."""
	if fg_item:
		item = frappe.db.get_value("Subcontracting BOM", {"finished_good": fg_item, "is_active": 1}, "service_item")
		if item and frappe.db.get_value("Item", item, "disabled") == 0:
			return item
	rows = frappe.db.sql("""select sb.service_item from `tabSubcontracting BOM` sb
		join `tabItem` i on i.name = sb.service_item and i.disabled = 0 and i.is_stock_item = 0
		where sb.is_active = 1 group by sb.service_item order by count(*) desc limit 1""")
	return rows[0][0] if rows else None


@frappe.whitelist()
def build_subcontract_item_row(service_item, fg_item, bom, qty):
    """
    Backs the "Add Subcontract Item" dialog — turns a Service Item / Finished
    Good / BOM / Qty choice into a fully-valid subcontracted Purchase Order
    Item dict, the same way build_rm_purchase_rows does for the plain-
    purchase "Fetch Raw Materials" flow. A script-added row never runs
    ERPNext's own item_code trigger, so rate/uom/conversion_factor/HSN would
    otherwise stay blank exactly like that flow's rows used to.
    """
    qty = flt(qty)
    if not service_item or not fg_item or not bom or qty <= 0:
        frappe.throw(_("Service Item, Finished Good, BOM and a positive Qty are all required."))

    if not frappe.db.exists("BOM", {"name": bom, "item": fg_item}):
        frappe.throw(_("{0} is not a BOM for {1}.").format(bom, fg_item))

    fg_details = frappe.db.get_value("Item", fg_item, ["item_name", "stock_uom"], as_dict=True) or {}
    details = get_item_details_for_po(service_item) or {}
    rate = flt(details.get("rate"))

    return {
        "item_code": service_item,
        "item_name": details.get("item_name"),
        "description": details.get("description"),
        "qty": qty,
        "uom": details.get("uom"),
        "stock_uom": details.get("stock_uom"),
        "conversion_factor": flt(details.get("conversion_factor")) or 1.0,
        "rate": rate,
        "amount": rate * qty,
        "price_list_rate": flt(details.get("price_list_rate")),
        "gst_hsn_code": details.get("gst_hsn_code"),
        "fg_item": fg_item,
        "fg_item_qty": qty,
        "bom": bom,
        "schedule_date": nowdate(),
    }


@frappe.whitelist()
def get_over_transfer_allowance():
    """
    Stock Settings' "Over Transfer Allowance" (%) — confusingly stored under
    the fieldname mr_qty_allowance, a holdover from when this same setting
    was labelled for Material Requests only. Exposed as its own whitelisted
    read here because frappe.db.get_single_value called directly from the
    client enforces read permission on Stock Settings itself, which most
    users raising a Subcontract PO (Purchase/Manufacturing Manager, not
    System Manager) don't have — this just needs the one number, not access
    to the settings doctype.
    """
    return flt(frappe.db.get_single_value("Stock Settings", "mr_qty_allowance")) or 0


@frappe.whitelist()
def build_rm_purchase_rows(rows):
    """
    Turns the "Fetch Raw Materials from SO" dialog's selected rows into
    fully-valid Purchase Order Item dicts — uom, stock_uom,
    conversion_factor and rate all come from get_item_details_for_po
    instead of being left blank, which is what made conversion_factor
    (unconditionally mandatory on this doctype) and a real rate/amount
    missing when the dialog only ever set item_code/qty/uom itself.

    This dialog is for buying raw material to stock, never for a
    subcontracted PO (it only shows on a plain Purchase Order) — so
    fg_item/fg_item_qty are deliberately never touched here.
    """
    if isinstance(rows, str):
        rows = json.loads(rows or "[]")

    built = []
    for row in rows:
        item_code = row.get("item_code")
        qty = flt(row.get("qty"))
        if not item_code or qty <= 0:
            continue

        details = get_item_details_for_po(item_code, uom=row.get("uom")) or {}
        rate = flt(details.get("rate"))
        built.append({
            "item_code": item_code,
            "item_name": row.get("item_name") or details.get("item_name"),
            "description": details.get("description"),
            "qty": qty,
            "uom": details.get("uom") or row.get("uom"),
            "stock_uom": details.get("stock_uom"),
            "conversion_factor": flt(details.get("conversion_factor")) or 1.0,
            "rate": rate,
            "amount": rate * qty,
            "price_list_rate": flt(details.get("price_list_rate")),
            "gst_hsn_code": details.get("gst_hsn_code"),
            "schedule_date": nowdate(),
        })

    return built


def _get_bom_stock_details(bom, fg_qty):
    if not bom or fg_qty <= 0:
        return []
    
    raw_materials_req = defaultdict(float)
    raw_materials_details = {}
    
    bom_items = frappe.get_all("BOM Item", filters={"parent": bom}, fields=["item_code", "item_name", "stock_uom", "stock_qty"])
    
    for bom_item in bom_items:
        required = flt(bom_item.stock_qty) * fg_qty
        raw_materials_req[bom_item.item_code] += required
        if bom_item.item_code not in raw_materials_details:
            raw_materials_details[bom_item.item_code] = {'item_name': bom_item.item_name, 'stock_uom': bom_item.stock_uom}
    
    materials = []
    item_codes = list(raw_materials_req.keys())
    if not item_codes:
        return []

    stock_data = frappe.get_all("Bin", filters={'item_code': ['in', item_codes]}, 
                               fields=['item_code', 'actual_qty'])
    
    item_stock_map = {d.item_code: d.actual_qty for d in stock_data}
    
    for rm_code, required_qty in raw_materials_req.items():
        details = raw_materials_details.get(rm_code, {})
        actual_qty = flt(item_stock_map.get(rm_code, 0))
        # Note: 'available_qty' for raw materials is simplified here. 
        # A full system-wide reservation check could be more complex.
        # This provides a good snapshot based on physical stock.
        materials.append({
            'item_code': rm_code, 'item_name': details.get('item_name', ''),
            'required_qty': required_qty, 'available_qty': actual_qty,
            'actual_qty': actual_qty, 'stock_uom': details.get('stock_uom', '')
        })
    return materials





import frappe
import json
from frappe import _
from frappe.utils import flt, getdate

# @frappe.whitelist()
# def get_pending_so_with_raw_materials_summary():
#     """
#     MODIFIED V8.1 (CORRECTED & FINAL):
#     - This is the full, unabbreviated version of the script.
#     - All SQL queries are complete, resolving the TypeError from the traceback.
#     - Contains all features: FG "In-Production" calculation, BOM-only SO item filtering,
#       and advanced raw material availability logic.
#     """
#     pending_sos = []
#     company = frappe.defaults.get_user_default("Company") or frappe.get_doc("Global Defaults").default_company

#     # Step 1: Get pending Sales Order Items that have a BOM.
#     so_items = frappe.db.sql("""
#         SELECT
#             si.parent as sales_order, si.item_code, si.item_name, si.qty,
#             COALESCE(si.delivered_qty, 0) as delivered_qty,
#             (si.qty - COALESCE(si.delivered_qty, 0)) as pending_qty,
#             so.customer, si.bom_no as bom, si.uom
#         FROM `tabSales Order Item` si JOIN `tabSales Order` so ON si.parent = so.name
#         WHERE so.docstatus = 1 AND so.status NOT IN ('Closed', 'Cancelled', 'On Hold')
#           AND (si.qty - COALESCE(si.delivered_qty, 0)) > 0.001
#           AND si.bom_no IS NOT NULL AND si.bom_no != ''
#         ORDER BY so.transaction_date DESC, so.name
#     """, as_dict=1)

#     if not so_items:
#         return {"sales_orders": []}

#     # Step 2: Collect all unique item codes and BOMs.
#     all_bom_item_codes = set()
#     all_finished_good_codes = {item['item_code'] for item in so_items}
#     boms_to_fetch = {item['bom'] for item in so_items}

#     all_bom_items = {}
#     if boms_to_fetch:
#         db_bom_items = frappe.get_all("BOM Item", filters={"parent": ("in", list(boms_to_fetch))}, fields=["parent", "item_code", "item_name", "stock_uom", "stock_qty"])
#         for bom_item in db_bom_items:
#             all_bom_items.setdefault(bom_item.parent, []).append(bom_item)
#             all_bom_item_codes.add(bom_item.item_code)

#     stock_info = {}
#     unallocated_ordered_map = {}
#     so_rm_ordered_map = {}
#     existing_pos_map = {}
#     in_production_fg_map = {}

#     # Step 3: Get physical stock for ALL items (RMs and FGs).
#     all_items_to_check = tuple(all_bom_item_codes.union(all_finished_good_codes))
#     if all_items_to_check:
#         bin_data = frappe.db.sql("""
#             SELECT b.item_code, SUM(COALESCE(b.actual_qty, 0) - COALESCE(b.reserved_qty, 0)) as available_qty
#             FROM `tabBin` b JOIN `tabWarehouse` w ON b.warehouse = w.name
#             WHERE b.item_code IN %s AND w.company = %s GROUP BY b.item_code
#         """, (all_items_to_check, company), as_dict=True)
#         stock_info = {row['item_code']: max(0, row.get('available_qty', 0)) for row in bin_data}

#     # Step 4: Calculate "In-Production" quantity for Finished Goods.
#     if all_finished_good_codes:
#         fg_codes = tuple(all_finished_good_codes)
#         in_production_data = frappe.db.sql("""
#             SELECT fg_item, SUM(fg_qty) as total_in_production FROM (
#                 SELECT DISTINCT rmb.source_finished_good as fg_item, rmb.order_for_fg as fg_qty,
#                                 rmb.parent, rmb.source_sales_order
#                 FROM `tabPurchase Order Raw Material Source` rmb
#                 JOIN `tabPurchase Order` po ON rmb.parent = po.name
#                 WHERE po.docstatus = 1 AND po.status NOT IN ('Closed', 'Cancelled')
#                   AND rmb.source_finished_good IN %s
#             ) as distinct_production_runs
#             GROUP BY fg_item
#         """, (fg_codes,), as_dict=1)
#         in_production_fg_map = {row['fg_item']: row['total_in_production'] for row in in_production_data}

#     # Step 5: Get all PO-related data for Raw Materials.
#     if all_bom_item_codes:
#         rm_item_codes = tuple(all_bom_item_codes)
        
#         total_ordered_items = frappe.db.sql("""
#             SELECT poi.item_code, SUM(poi.qty - COALESCE(poi.received_qty, 0)) AS total_ordered
#             FROM `tabPurchase Order Item` poi JOIN `tabPurchase Order` po ON poi.parent = po.name
#             WHERE poi.item_code IN %s AND po.docstatus = 1 AND po.status NOT IN ('Closed', 'Cancelled') AND po.company = %s
#             GROUP BY poi.item_code
#         """, (rm_item_codes, company), as_dict=True)
#         total_ordered_map = {row['item_code']: flt(row.get('total_ordered', 0)) for row in total_ordered_items}

#         linked_quantities = frappe.db.sql("""
#             SELECT rmb.raw_material_item, SUM(rmb.order_for_rm) as total_linked_qty
#             FROM `tabPurchase Order Raw Material Source` rmb JOIN `tabPurchase Order` po ON rmb.parent = po.name
#             WHERE rmb.raw_material_item IN %s AND po.docstatus = 1 AND po.status NOT IN ('Closed', 'Cancelled') AND po.company = %s
#             GROUP BY rmb.raw_material_item
#         """, (rm_item_codes, company), as_dict=1)
#         linked_map = {item['raw_material_item']: item['total_linked_qty'] for item in linked_quantities}

#         for item_code, total_ordered in total_ordered_map.items():
#             unallocated_ordered_map[item_code] = max(0, total_ordered - linked_map.get(item_code, 0))

#         sales_order_names = tuple(so['sales_order'] for so in so_items)
#         if sales_order_names:
#             so_rm_links = frappe.db.sql("""
#                 SELECT rmb.source_sales_order, rmb.raw_material_item, SUM(rmb.order_for_rm) as ordered_qty
#                 FROM `tabPurchase Order Raw Material Source` rmb JOIN `tabPurchase Order` po ON rmb.parent = po.name
#                 WHERE rmb.source_sales_order IN %s AND po.docstatus = 1 AND po.status NOT IN ('Closed', 'Cancelled')
#                 GROUP BY rmb.source_sales_order, rmb.raw_material_item
#             """, (sales_order_names,), as_dict=1)
#             so_rm_ordered_map = {(link['source_sales_order'], link['raw_material_item']): link['ordered_qty'] for link in so_rm_links}

#         pos_data = frappe.db.sql("""
#             SELECT po.name, po.supplier, poi.item_code FROM `tabPurchase Order Item` poi
#             JOIN `tabPurchase Order` po ON poi.parent = po.name
#             WHERE poi.item_code IN %s AND po.docstatus = 1 AND po.status NOT IN ('Closed', 'Cancelled') AND po.company = %s
#         """, (rm_item_codes, company), as_dict=True)
#         for pos in pos_data:
#             po_link_text = f"{pos['name']} ({pos['supplier'] or 'N/A'})"
#             existing_pos_map.setdefault(pos['item_code'], []).append(po_link_text)

#     # Step 6: Process each SO item and package the final data for the UI.
#     for so_item in so_items:
#         sales_order, item_code = so_item['sales_order'], so_item['item_code']
        
#         picked_submitted_query = frappe.db.sql("""
#             SELECT COALESCE(SUM(pli.picked_qty), 0) as total FROM `tabPick List Item` pli
#             JOIN `tabPick List` pl ON pli.parent = pl.name
#             WHERE pli.sales_order = %s AND pli.item_code = %s AND pl.docstatus = 1
#         """, (sales_order, item_code), as_dict=True)
#         picked_submitted = picked_submitted_query[0].get('total', 0) if picked_submitted_query else 0

#         picked_draft_query = frappe.db.sql("""
#             SELECT COALESCE(SUM(pli.qty), 0) as total FROM `tabPick List Item` pli
#             JOIN `tabPick List` pl ON pli.parent = pl.name
#             WHERE pli.sales_order = %s AND pli.item_code = %s AND pl.docstatus = 0
#         """, (sales_order, item_code), as_dict=True)
#         picked_draft = picked_draft_query[0].get('total', 0) if picked_draft_query else 0
        
#         qty_awaiting_pick = max(0, so_item['pending_qty'] - picked_submitted - picked_draft)
        
#         if qty_awaiting_pick <= 0.001: 
#             continue
        
#         physical_stock = flt(stock_info.get(item_code, 0))
#         in_production_qty = flt(in_production_fg_map.get(item_code, 0))

#         so_item.update({
#             'picked_submitted': picked_submitted,
#             'picked_draft': picked_draft,
#             'qty_awaiting_pick': qty_awaiting_pick,
#             'available_fg_qty': physical_stock + in_production_qty
#         })

#         raw_materials = []
#         for bom_item in all_bom_items.get(so_item['bom'], []):
#             rm_code = bom_item['item_code']
#             raw_materials.append({
#                 "item_code": rm_code,
#                 "item_name": bom_item['item_name'],
#                 "uom": bom_item['stock_uom'],
#                 "base_stock_qty": flt(bom_item['stock_qty']),
#                 "available_qty": flt(stock_info.get(rm_code, 0)),
#                 "unallocated_ordered_qty": flt(unallocated_ordered_map.get(rm_code, 0)),
#                 "ordered_for_this_so": flt(so_rm_ordered_map.get((sales_order, rm_code), 0)),
#                 "existing_pos": ', '.join(existing_pos_map.get(rm_code, []))
#             })
        
#         so_item["raw_materials"] = raw_materials
#         pending_sos.append(so_item)
    
#     return {"sales_orders": pending_sos}

import frappe
from frappe.utils import flt, cint

@frappe.whitelist()
def get_pending_so_with_raw_materials_summary():
    company = frappe.defaults.get_user_default("Company") or frappe.get_doc("Global Defaults").default_company
    pending_sos = []

    # 1. Fetch Sales Order Items (Pending only)
    # ------------------------------------------------------------------
    so_items = frappe.db.sql("""
        SELECT
            si.name as so_item_name,
            si.parent as sales_order, si.item_code, si.item_name, si.qty,
            COALESCE(si.delivered_qty, 0) as delivered_qty,
            (si.qty - COALESCE(si.delivered_qty, 0)) as pending_qty,
            so.customer,so.customer_name, si.bom_no as bom, si.uom, si.idx
        FROM `tabSales Order Item` si
        JOIN `tabSales Order` so ON si.parent = so.name
        WHERE so.docstatus = 1 AND so.status NOT IN ('Closed', 'Cancelled', 'On Hold')
          AND IFNULL(so.custom_old_record_item_is_disabled, 0) = 0
          AND (si.qty - COALESCE(si.delivered_qty, 0)) > 0.001
          AND si.bom_no IS NOT NULL AND si.bom_no != ''
        ORDER BY so.transaction_date DESC, so.name, si.idx
    """, as_dict=1)

    if not so_items:
        return {"sales_orders": []}

    # 2. Extract Keys for Bulk Queries
    # ------------------------------------------------------------------
    boms_to_fetch = {item['bom'] for item in so_items}
    all_bom_item_codes = set()
    
    # Map BOM -> List of RMs
    all_bom_items = {}
    # BOM Item.stock_qty is the qty needed for the BOM's OWN reference
    # quantity (BOM.quantity — usually 1, but not always), not necessarily
    # "per 1 finished good" — normalizing here is what makes the per-unit
    # figure shown to the user (and the qty_needed math above it) correct
    # for a batch-sized BOM instead of silently assuming quantity=1.
    bom_qty_map = {}
    if boms_to_fetch:
        bom_qty_map = {
            b.name: flt(b.quantity) or 1.0
            for b in frappe.get_all("BOM", filters={"name": ("in", list(boms_to_fetch))}, fields=["name", "quantity"])
        }
        db_bom_items = frappe.get_all("BOM Item",
            filters={"parent": ("in", list(boms_to_fetch))},
            fields=["parent", "item_code", "item_name", "stock_uom", "stock_qty"]
        )
        for bom_item in db_bom_items:
            bom_item["stock_qty_per_unit"] = flt(bom_item.stock_qty) / bom_qty_map.get(bom_item.parent, 1.0)
            all_bom_items.setdefault(bom_item.parent, []).append(bom_item)
            all_bom_item_codes.add(bom_item.item_code)

    all_finished_good_codes = {item['item_code'] for item in so_items}
    all_material_codes = tuple(all_bom_item_codes.union(all_finished_good_codes))
    
    stock_map = {}           # Physical Stock
    incoming_po_map = {}     # General incoming POs (Net pending)
    incoming_po_draft_map = {}   # ...of which is still on a DRAFT PO
    so_linked_po_map = {}    # Specific SO-Linked POs (Net pending)
    so_linked_po_draft_map = {}  # ...of which is still on a DRAFT PO
    existing_po_refs = {}    # Links for UI
    mr_pending_map = {}      # General pending MRs (Net pending)
    so_linked_mr_map = {}    # Specific SO-Linked MRs (Net pending)
    existing_mr_refs = {}    # Links for UI
    # Per-item total of every SPECIFIC Sales Order's own linked share (summed
    # from so_linked_po_map/so_linked_mr_map once those are populated below)
    # — declared here so they're always defined even if all_bom_item_codes
    # turns out empty, since the per-so_item loop further down reads them
    # unconditionally for every row.
    total_so_linked_po_by_item = {}
    total_so_linked_po_draft_by_item = {}
    total_so_linked_mr_by_item = {}

    if all_material_codes:
        # A. Get Physical Actual Stock (In Bin)
        # -------------------------------------
        # Scoped to the main stock warehouse (VV Puram - IND) — stock in
        # other warehouses (POS counters, other stores) isn't actually
        # available for fulfillment/procurement decisions here.
        bin_data = frappe.db.sql("""
            SELECT b.item_code, SUM(COALESCE(b.actual_qty, 0) - COALESCE(b.reserved_qty, 0)) as free_qty
            FROM `tabBin` b
            JOIN `tabWarehouse` w ON b.warehouse = w.name
            WHERE b.item_code IN %s AND w.company = %s AND b.warehouse = %s
            GROUP BY b.item_code
        """, (all_material_codes, company, "VV Puram - IND"), as_dict=True)
        # Rounded to the same 2dp this whole dialog displays stock at — a raw
        # UOM-conversion remainder (0.999 instead of 1.000) otherwise survives
        # into the Purchase calc even though "Stock" reads as a clean 1.00,
        # so "Required 7.00 − Stock 1.00" quietly computes as 6.001 instead
        # of the 6.00 the displayed numbers promise.
        stock_map = {r['item_code']: max(0, flt(r['free_qty'], 2)) for r in bin_data}

        # A2. Raw material currently OUTSTANDING at a subcontractor (sent but
        # not yet consumed into a Subcontracting Receipt) — a batch bought to
        # cover several orders is a SHARED pool, and once part of it is sent
        # to a jobber for a subcontract order (any order, not just the one
        # this row is for) and hasn't come back as finished goods yet, that's
        # why Stock reads lower than the full purchase would suggest. Once
        # consumed, it's already turned into that other order's finished-good
        # stock — a completed, unrelated transaction, not still "elsewhere
        # with your raw material" — so this reads Subcontracting Order
        # Supplied Item's own supplied/consumed/returned ledger rather than
        # just summing every transfer ever made. Purely informational context
        # here (Stock above is already live, so the Purchase math already
        # accounts for it correctly) — this just explains WHERE the rest went.
        rm_transfer_data = frappe.db.sql("""
            SELECT sosi.rm_item_code as item_code,
                   SUM(sosi.supplied_qty - sosi.consumed_qty - sosi.returned_qty) as outstanding_qty
            FROM `tabSubcontracting Order Supplied Item` sosi
            JOIN `tabSubcontracting Order` sco ON sco.name = sosi.parent AND sco.docstatus = 1
            WHERE sosi.rm_item_code IN %s
            GROUP BY sosi.rm_item_code
        """, (all_material_codes,), as_dict=True)
        rm_transferred_map = {r['item_code']: flt(r['outstanding_qty'], 2) for r in rm_transfer_data}

        # B. Get Pending (Unreceived) Purchase Orders
        #    NOTE: We calculate `qty - received_qty` to avoid double counting received goods 
        #    which are already in `stock_map`.
        # -------------------------------------
        if all_bom_item_codes:
            rm_tuple = tuple(all_bom_item_codes)
            
            # 1. General Incoming Quantity
            # Draft Purchase Orders are counted as incoming, the same rule the
            # Sales Order over-order guard already applies (see
            # custom_script.get_so_item_commitment) — a draft PO for this raw
            # material is qty already committed, and re-suggesting it here is
            # exactly how the same material ends up ordered twice. The draft
            # share is aggregated separately (never folded into the total) so
            # every coverage figure downstream can name it as a draft.
            incoming_data = frappe.db.sql("""
                SELECT poi.item_code, po.docstatus,
                       SUM(poi.qty - COALESCE(poi.received_qty, 0)) AS net_pending
                FROM `tabPurchase Order Item` poi 
                JOIN `tabPurchase Order` po ON poi.parent = po.name
                WHERE poi.item_code IN %s 
                  AND po.docstatus IN (0, 1) AND po.status NOT IN ('Closed', 'Cancelled', 'Completed') 
                  AND po.company = %s
                  AND (poi.qty - COALESCE(poi.received_qty, 0)) > 0
                GROUP BY poi.item_code, po.docstatus
            """, (rm_tuple, company), as_dict=True)
            for r in incoming_data:
                incoming_po_map[r['item_code']] = flt(
                    incoming_po_map.get(r['item_code'], 0.0) + flt(r['net_pending']), 2)
                if cint(r['docstatus']) == 0:
                    incoming_po_draft_map[r['item_code']] = flt(
                        incoming_po_draft_map.get(r['item_code'], 0.0) + flt(r['net_pending']), 2)

            # 2. Linked SO Quantity (Via Custom Table `Purchase Order Raw Material Source`)
            #    We approximate pending link by joining PO Status. 
            #    Strict logic: Ratio of Item Pending Qty vs Total Order.
            linked_data = frappe.db.sql("""
                SELECT 
                    rmb.source_sales_order, 
                    rmb.raw_material_item, 
                    po.docstatus,
                    SUM(
                        IF(poi.qty > 0, 
                           (rmb.order_for_rm * ((poi.qty - COALESCE(poi.received_qty, 0)) / poi.qty)), 
                           0)
                    ) as net_linked_pending
                FROM `tabPurchase Order Raw Material Source` rmb 
                JOIN `tabPurchase Order` po ON rmb.parent = po.name
                JOIN `tabPurchase Order Item` poi ON (po.name = poi.parent AND rmb.raw_material_item = poi.item_code)
                WHERE rmb.raw_material_item IN %s
                  AND po.docstatus IN (0, 1) AND po.status NOT IN ('Closed', 'Cancelled', 'Completed')
                GROUP BY rmb.source_sales_order, rmb.raw_material_item, po.docstatus
            """, (rm_tuple,), as_dict=1)
            
            for row in linked_data:
                key = (row['source_sales_order'], row['raw_material_item'])
                so_linked_po_map[key] = flt(
                    so_linked_po_map.get(key, 0.0) + flt(row['net_linked_pending']), 2)
                if cint(row['docstatus']) == 0:
                    so_linked_po_draft_map[key] = flt(
                        so_linked_po_draft_map.get(key, 0.0) + flt(row['net_linked_pending']), 2)

            # 3. Existing PO Links (for UI) — carries the supplier name too,
            # not just the bare PO name, so the dialog can actually say WHO
            # this raw material is already on order with instead of just a
            # PO number with nothing to identify it by at a glance.
            po_refs = frappe.db.sql("""
                SELECT DISTINCT po.name, poi.item_code, po.supplier, sup.supplier_name, poi.sales_order,
                       po.docstatus
                FROM `tabPurchase Order Item` poi
                JOIN `tabPurchase Order` po ON poi.parent = po.name
                LEFT JOIN `tabSupplier` sup ON po.supplier = sup.name
                WHERE poi.item_code IN %s AND po.docstatus IN (0, 1)
                  AND po.status NOT IN ('Closed', 'Cancelled', 'Completed')
            """, (rm_tuple,), as_dict=True)
            for ref in po_refs:
                existing_po_refs.setdefault(ref['item_code'], []).append({
                    "name": ref['name'],
                    "supplier": ref['supplier_name'] or ref['supplier'],
                    "sales_order": ref['sales_order'] or None,
                    "docstatus": cint(ref['docstatus']),
                })

            # 4. Pending Material Requests for these raw materials — the
            # reverse of the fix applied to the MR planner's own RM demand
            # calc (custom_script.fetch_multi_order_requirements): an MR
            # already raised for this RM (e.g. via that same planner, or the
            # Item Stock & Action Plan's per-row "Material Request" button)
            # already covers part of the need, so this dialog must not
            # suggest buying the full amount again on top of it.
            mr_pending_data = frappe.db.sql("""
                SELECT mri.item_code, mri.sales_order, mr.name as mr_name, mr.docstatus,
                       SUM(mri.qty - mri.ordered_qty) as pending_qty
                FROM `tabMaterial Request Item` mri
                JOIN `tabMaterial Request` mr ON mr.name = mri.parent
                WHERE mri.item_code IN %s AND mr.docstatus < 2 AND mr.status != 'Stopped'
                  AND (mri.qty - mri.ordered_qty) > 0
                GROUP BY mri.item_code, mri.sales_order, mr.name, mr.docstatus
            """, (rm_tuple,), as_dict=True)
            for row in mr_pending_data:
                mr_pending_map[row.item_code] = flt(mr_pending_map.get(row.item_code, 0.0) + flt(row.pending_qty), 2)
                if row.sales_order:
                    so_linked_mr_map[(row.sales_order, row.item_code)] = flt(
                        so_linked_mr_map.get((row.sales_order, row.item_code), 0.0) + flt(row.pending_qty), 2)
                # Traceable "why is this already covered" reference — same
                # spirit as existing_po_refs, so the dialog can show WHICH
                # Material Request already covers part of the need, not just
                # a smaller number with nothing to click through to. Carries
                # sales_order too so the dialog can tell "unclaimed, could
                # help this order" apart from "already earmarked elsewhere".
                existing_mr_refs.setdefault(row.item_code, []).append(
                    {"name": row.mr_name, "docstatus": row.docstatus, "sales_order": row.sales_order or None})

            # Per-item total of every SPECIFIC Sales Order's own linked share
            # — used below so "unallocated" (general) supply for one SO's row
            # excludes every OTHER SO's dedicated share too, not just this
            # row's own. Without this, an MR/PO raised for SAL-ORD-B's raw
            # material need was counted as "general, could cover anyone" from
            # SAL-ORD-A's point of view the moment A's own row was computed —
            # it isn't general at all, it already belongs to B.
            total_so_linked_po_by_item = {}
            for (_so, _item), _qty in so_linked_po_map.items():
                total_so_linked_po_by_item[_item] = total_so_linked_po_by_item.get(_item, 0.0) + _qty
            total_so_linked_po_draft_by_item = {}
            for (_so, _item), _qty in so_linked_po_draft_map.items():
                total_so_linked_po_draft_by_item[_item] = total_so_linked_po_draft_by_item.get(_item, 0.0) + _qty
            total_so_linked_mr_by_item = {}
            for (_so, _item), _qty in so_linked_mr_map.items():
                total_so_linked_mr_by_item[_item] = total_so_linked_mr_by_item.get(_item, 0.0) + _qty

    # 3. FG already committed to an existing SUBCONTRACTED PO for this exact
    # Sales Order line — this dialog is for fetching raw material toward a
    # PLAIN purchase, and must not ask for material to (re)produce units
    # whose production is already handled through subcontracting, whether
    # or not that PO has been turned into an SCO/received yet. A
    # subcontracted PO's service-item row carries its own sales_order/
    # fg_item directly (Purchase Order Raw Material Source, unlike the
    # plain-purchase flow above, is never populated for these rows).
    # ------------------------------------------------------------------
    in_production_map = {}
    in_production_draft_map = {}
    in_production_draft_refs = {}
    if all_finished_good_codes:
        so_ids_for_prod = tuple({item['sales_order'] for item in so_items}) or ("",)
        fg_in_prod = frappe.db.sql("""
             SELECT poi.sales_order, poi.fg_item, po.name AS po_name, po.docstatus,
                    SUM(poi.fg_item_qty) as qty
             FROM `tabPurchase Order Item` poi
             JOIN `tabPurchase Order` po ON poi.parent = po.name
             WHERE po.docstatus IN (0, 1) AND po.is_subcontracted = 1
               AND po.status NOT IN ('Closed', 'Cancelled')
               AND poi.sales_order IN %s AND poi.fg_item IN %s AND poi.fg_item_qty > 0
             GROUP BY poi.sales_order, poi.fg_item, po.name, po.docstatus
        """, (so_ids_for_prod, tuple(all_finished_good_codes)), as_dict=1)
        # Submitted and draft are kept as two separate figures, never summed
        # into one. This note is informational (qty_awaiting_pick is driven by
        # live stock, not by "was a PO raised"), and a draft subcontract PO is
        # a materially weaker signal than a submitted one — reporting them as a
        # single number would quietly promote an unsubmitted PO to a firm
        # commitment in the reader's eyes.
        for r in fg_in_prod:
            key = (r['sales_order'], r['fg_item'])
            if cint(r['docstatus']) == 0:
                in_production_draft_map[key] = flt(in_production_draft_map.get(key, 0.0) + flt(r['qty']), 2)
                in_production_draft_refs.setdefault(key, []).append(r['po_name'])
            else:
                in_production_map[key] = flt(in_production_map.get(key, 0.0) + flt(r['qty']), 2)


    # 3b. Bulk-fetch Pick List data for every pending SO line in one query,
    # instead of one query (with 2 correlated subqueries) per row — with
    # many pending Sales Orders that turned into a fresh round-trip for
    # every single line, just to compute how much of it is already picked.
    # ------------------------------------------------------------------
    so_ids_for_pick = tuple({item['sales_order'] for item in so_items}) or ("",)
    pick_rows_all = frappe.db.sql("""
        SELECT pli.sales_order, pli.item_code, pli.sales_order_item, pli.qty, pli.picked_qty, pl.docstatus
        FROM `tabPick List Item` pli
        JOIN `tabPick List` pl ON pli.parent = pl.name
        WHERE pli.sales_order IN %s AND pl.docstatus < 2
    """, (so_ids_for_pick,), as_dict=True)
    pick_by_so_item = {}
    for r in pick_rows_all:
        pick_by_so_item.setdefault((r.sales_order, r.item_code), []).append(r)

    # 3c. The SAME stock pools the Sales Order's Item Stock & Action Plan
    # reads (order_flow_api._rm_stock_pools), fetched once for every raw
    # material and every finished good on screen. Reading tabBin instead is
    # what made this dialog say "Covered" for raw material the SO's own RM
    # table said was reserved for another order (SAL-ORD-2026-00146 vs 00147).
    # ------------------------------------------------------------------
    from erp_dacsinc_custom.order_flow_api import _rm_stock_pools, _rm_available_for, _rm_borrowable_from
    from erp_dacsinc_custom.so_embroidery import held_at_jobber_by_item
    main_wh = "VV Puram - IND"
    rm_pools = _rm_stock_pools(set(all_bom_item_codes), main_wh) if all_bom_item_codes else {}
    fg_pools = _rm_stock_pools(set(all_finished_good_codes), main_wh) if all_finished_good_codes else {}
    fg_emb_held = held_at_jobber_by_item(all_finished_good_codes)
    so_ids_all = tuple({item['sales_order'] for item in so_items}) or ("",)
    so_direct_ewo_open = {}
    for r in frappe.db.sql("""
        SELECT ewo.saels_order_id AS so, c.item_code,
               SUM(GREATEST(c.ordered_qty - IFNULL(c.received_qty, 0), 0)) AS pending
        FROM `tabEmbroidery Work Order Item` c
        JOIN `tabEmbroidery Work Order` ewo ON ewo.name = c.parent
        WHERE ewo.docstatus = 1 AND IFNULL(ewo.purchase_order, '') = ''
          AND ewo.saels_order_id IN %s
        GROUP BY ewo.saels_order_id, c.item_code
    """, (so_ids_all,), as_dict=1):
        so_direct_ewo_open[(r.so, r.item_code)] = flt(r.pending)
    ewo_claimed = set()
    # This order's own raw material is ONE amount per material, shared by
    # all its lines in line order — exactly like the widget's rm_alloc_used.
    rm_used_by_so = {}

    # 4. Construct Final Data
    # ------------------------------------------------------------------
    for so_item in so_items:
        sales_order = so_item['sales_order']
        item_code = so_item['item_code']

        # Picks of THIS line (draft + submitted, not yet delivered).
        picked_submitted = 0.0
        picked_draft = 0.0
        for r in pick_by_so_item.get((sales_order, item_code), []):
            if (r.sales_order_item == so_item.get("so_item_name")) or (not r.sales_order_item):
                if r.docstatus == 1:
                    picked_submitted += flt(r.picked_qty)
                elif r.docstatus == 0:
                    picked_draft += flt(r.qty)

        # Qty to Make — the widget's fg_shortfall, from the same inputs:
        #   still to cover = pending − this line's picks − its open SO-direct embroidery
        #   free FG        = on shelf − every undelivered pick − FG stock reserved as RM
        #                    − FG out at an SO-direct embroidery jobber
        key = (sales_order, item_code)
        ewo_this = 0.0
        if key not in ewo_claimed:
            ewo_claimed.add(key)
            ewo_this = so_direct_ewo_open.get(key, 0.0)
        pending_to_cover = max(0.0, flt(so_item['pending_qty']) - min(
            flt(so_item['pending_qty']), picked_submitted + picked_draft) - ewo_this)
        fgp = fg_pools.get(item_code) or {}
        free_fg = max(0.0, flt(fgp.get("physical", 0)) - flt(fgp.get("picked", 0))
                      - sum(flt(v) for v in (fgp.get("earmarked") or {}).values())
                      - flt(fg_emb_held.get(item_code, 0)))
        qty_awaiting_pick = flt(max(0.0, pending_to_cover - free_fg), 3)

        already_subcontracted = in_production_map.get((sales_order, item_code), 0)
        so_item['available_fg_stock'] = flt(free_fg, 3)
        so_item['fg_in_production'] = already_subcontracted
        so_item['fg_in_production_draft'] = in_production_draft_map.get((sales_order, item_code), 0)
        so_item['fg_in_production_draft_pos'] = in_production_draft_refs.get((sales_order, item_code), [])
        so_item['picked_submitted'] = picked_submitted
        so_item['picked_draft'] = picked_draft
        so_item['qty_awaiting_pick'] = qty_awaiting_pick

        # Attach RMs
        raw_materials_list = []
        bom_rows = all_bom_items.get(so_item['bom'], [])
        used = rm_used_by_so.setdefault(sales_order, {})

        for rm in bom_rows:
            rm_code = rm['item_code']
            pool = rm_pools.get(rm_code) or {}
            # This order's own share (its reserved RM + unclaimed stock), what
            # earlier lines of the same order already took, and this line's part.
            own_total = _rm_available_for(pool, sales_order) if pool else 0.0
            own_left = max(0.0, flt(own_total - used.get(rm_code, 0.0), 3))
            line_need = flt(qty_awaiting_pick * flt(rm['stock_qty_per_unit']), 3)
            take = min(own_left, line_need)
            used[rm_code] = flt(used.get(rm_code, 0.0) + take, 3)
            reserved_for_others = {so: flt(q, 3) for so, q in (_rm_borrowable_from(pool, sales_order) or {}).items()}

            # Qty ordered specifically for this SO that hasn't arrived yet
            linked_pending = so_linked_po_map.get((sales_order, rm_code), 0)
            total_pending = incoming_po_map.get(rm_code, 0)
            # Unallocated = total pending minus EVERY Sales Order's own linked
            # share — a PO earmarked for a different SO already belongs to it.
            unallocated_pending = max(0, total_pending - total_so_linked_po_by_item.get(rm_code, 0))
            # Draft slices, clamped to their parent figure (reported, never deducted twice).
            linked_pending_draft = min(linked_pending,
                                       so_linked_po_draft_map.get((sales_order, rm_code), 0))
            unallocated_pending_draft = min(unallocated_pending, max(
                0, incoming_po_draft_map.get(rm_code, 0)
                - total_so_linked_po_draft_by_item.get(rm_code, 0)))
            linked_mr_pending = so_linked_mr_map.get((sales_order, rm_code), 0)
            total_mr_pending = mr_pending_map.get(rm_code, 0)
            unallocated_mr_pending = max(0, total_mr_pending - total_so_linked_mr_by_item.get(rm_code, 0))

            raw_materials_list.append({
                "item_code": rm_code,
                "item_name": rm['item_name'],
                "uom": rm['stock_uom'],
                "bom_qty_per_unit": flt(rm['stock_qty_per_unit']),
                # Stock THIS line may use: this order's reserved RM + unclaimed
                # stock, after the order's earlier lines took theirs — the
                # same figure as the SO RM table's "Available for this order".
                "available_qty": flt(take, 3),
                # For the consolidated table (so the shared free stock is
                # counted once, and each ticked order's reserved share once):
                "own_reserved_qty": flt((pool.get("earmarked") or {}).get(sales_order, 0), 3),
                "free_qty": flt(max(0.0, flt(pool.get("free", 0))), 3),
                "on_shelf_qty": flt(max(0.0, flt(pool.get("physical", 0)) - flt(pool.get("picked", 0))), 3),
                "picked_qty": flt(pool.get("picked", 0), 3),
                "reserved_for_others": reserved_for_others,
                "ordered_linked_qty": linked_pending,              # Only unreceived specific POs
                "ordered_linked_draft_qty": linked_pending_draft,  # ...still on a DRAFT PO
                "incoming_general_qty": unallocated_pending,       # Only unreceived general POs
                "incoming_general_draft_qty": unallocated_pending_draft,  # ...still on a DRAFT PO
                "mr_linked_qty": linked_mr_pending,                # Only open specific MRs
                "mr_general_qty": unallocated_mr_pending,          # Only open general MRs
                "existing_po_list": existing_po_refs.get(rm_code, []),
                "existing_mr_list": existing_mr_refs.get(rm_code, []),
                "sent_to_jobber_qty": rm_transferred_map.get(rm_code, 0),
            })

        so_item['raw_materials'] = raw_materials_list
        pending_sos.append(so_item)

    return {"sales_orders": pending_sos}

import frappe
import collections
import json
# @frappe.whitelist()
# def get_linked_subcontracting_docs(purchase_order_name):
#     """
#     Finds all linked subcontracting documents and injects child Item details 
#     for display on the Purchase Order dashboard.
#     """
#     docs = {"sco": [], "ste": [], "scr": [], "pr": [], "pi": [], "ewo": []}

#     # Helper function to efficiently attach child table items
#     def attach_items(parent_list, child_doctype, child_fields):
#         if not parent_list:
#             return
        
#         parent_names = [d["name"] for d in parent_list]
        
#         items = frappe.db.get_all(
#             child_doctype,
#             filters={"parent": ["in", parent_names]},
#             fields=["parent"] + child_fields
#         )
        
#         item_map = collections.defaultdict(list)
#         for item in items:
#             item_map[item["parent"]].append(item)
            
#         for p in parent_list:
#             p["items"] = item_map.get(p["name"], [])

#     # 1. Embroidery Work Orders (EWO)
#     ewo_names = frappe.db.get_all(
#         "Embroidery Work Order",
#         filters={"purchase_order": purchase_order_name, "docstatus": ["!=", 2]}, 
#         pluck="name"
#     )
#     if ewo_names:
#         docs["ewo"] = frappe.db.get_all("Embroidery Work Order", 
#             filters={"name": ["in", ewo_names], "docstatus": 1},
#             fields=[
#                 "name", "date", "status", "notes", "per_received", "stage", "supplier", 
#                 "work_type", 
#                 # Panel Fields
#                 "panel_jobber", "panel_stage",
#                 # Full Piece Fields (ADDED THESE)
#                 "full_piece_jobber", "full_piece_stage"
#             ], 
#             order_by="creation desc"
#         )
        
#         attach_items(docs["ewo"], "Embroidery Work Order Item", ["item_code", "item_name", "ordered_qty", "received_qty"])

#     # 2. Subcontracting Orders (SCO)
#     sco_names = frappe.db.get_all(
#         "Subcontracting Order",
#         filters={"purchase_order": purchase_order_name, "docstatus": 1},
#         pluck="name"
#     )
#     if sco_names:
#         docs["sco"] = frappe.db.get_all("Subcontracting Order", filters={"name": ["in", sco_names]},
#             fields=["name", "transaction_date", "total", "status"])
#         attach_items(docs["sco"], "Subcontracting Order Item", ["item_code", "item_name", "qty", "received_qty", "amount"])

#         # 3. Material Transfers (Stock Entry linked to SCO)
#         ste_names = frappe.db.get_all(
#             "Stock Entry",
#             filters={"subcontracting_order": ["in", sco_names], "docstatus": 1},
#             pluck="name"
#         )
#         if ste_names:
#             docs["ste"] = frappe.db.get_all("Stock Entry", filters={"name": ["in", ste_names]},
#                 fields=["name", "posting_date", "stock_entry_type"])
#             attach_items(docs["ste"], "Stock Entry Detail", ["item_code", "item_name", "qty", "uom"])

#         # 4. Subcontracting Receipts (linked to SCO)
#         scr_names = frappe.db.get_all(
#             "Subcontracting Receipt",
#             filters={"subcontracting_order": ["in", sco_names], "docstatus": 1},
#             pluck="name"
#         )
#         if scr_names:
#             docs["scr"] = frappe.db.get_all("Subcontracting Receipt", filters={"name": ["in", scr_names]},
#                 fields=["name", "posting_date", "status"])
#             attach_items(docs["scr"], "Subcontracting Receipt Item", ["item_code", "item_name", "qty", "amount"])

#     # 5. Purchase Receipts (linked via Child Table)
#     pr_parents = frappe.db.get_all(
#         "Purchase Receipt Item", filters={"purchase_order": purchase_order_name},
#         pluck="parent", distinct=True
#     )
#     if pr_parents:
#         pr_names = frappe.db.get_all("Purchase Receipt", filters={"name": ["in", pr_parents], "docstatus": 1}, pluck="name")
#         if pr_names:
#             docs["pr"] = frappe.db.get_all("Purchase Receipt", filters={"name": ["in", pr_names]},
#                 fields=["name", "posting_date", "rounded_total", "status"])
#             attach_items(docs["pr"], "Purchase Receipt Item", ["item_code", "item_name", "qty", "rate", "amount"])

#     # 6. Purchase Invoices (linked via Child Table)
#     pi_parents = frappe.db.get_all(
#         "Purchase Invoice Item", filters={"purchase_order": purchase_order_name},
#         pluck="parent", distinct=True
#     )
#     if pi_parents:
#         pi_names = frappe.db.get_all("Purchase Invoice", filters={"name": ["in", pi_parents], "docstatus": 1}, pluck="name")
#         if pi_names:
#             docs["pi"] = frappe.db.get_all("Purchase Invoice", filters={"name": ["in", pi_names]},
#                 fields=["name", "posting_date", "due_date", "status"])
#             attach_items(docs["pi"], "Purchase Invoice Item", ["item_code", "item_name", "qty", "rate", "amount"])

#     return docs
import frappe
import collections
import frappe
import collections
import frappe
import collections

@frappe.whitelist()
def get_linked_subcontracting_docs(purchase_order_name):
    docs = { "sco": [], "ste": [], "scr": [], "pr": [], "pi": [], "ewo": [] }

    def attach_items(parent_list, child_doctype, child_fields):
        if not parent_list: return
        parent_names = [d["name"] for d in parent_list]
        items = frappe.db.get_all(child_doctype, 
            filters={"parent": ["in", parent_names]}, 
            fields=["parent"] + child_fields
        )
        item_map = collections.defaultdict(list)
        for item in items: item_map[item["parent"]].append(item)
        for p in parent_list: p["items"] = item_map.get(p["name"], [])

    # 1. Embroidery Work Orders
    docs["ewo"] = frappe.db.get_all("Embroidery Work Order", 
        filters={"purchase_order": purchase_order_name, "docstatus": ["!=", 2]},
        fields=["name", "work_type", "status", "stage", "panel_stage"], 
        order_by="creation desc")
    attach_items(docs["ewo"], "Embroidery Work Order Item", ["item_code", "ordered_qty", "received_qty"])

    # 2. Subcontract Orders
    sco_list = frappe.db.get_all("Subcontracting Order", 
        filters={"purchase_order": purchase_order_name, "docstatus": 1},
        fields=["name", "transaction_date", "total", "status"])
    docs["sco"] = sco_list
    sco_names = [d["name"] for d in sco_list]
    attach_items(docs["sco"], "Subcontracting Order Item", ["item_code", "qty", "received_qty"])

    # 3. Subcontract Receipts
    if sco_names:
        docs["scr"] = frappe.db.get_all("Subcontracting Receipt", 
            filters={"subcontracting_order": ["in", sco_names], "docstatus": 1},
            fields=["name", "posting_date", "status"])
        attach_items(docs["scr"], "Subcontracting Receipt Item", ["item_code", "qty"])

    # 4. Stock Entries (Consolidated Logic)
    ste_normal = []
    if sco_names:
        ste_normal = frappe.db.get_all("Stock Entry",
            filters={"subcontracting_order": ["in", sco_names], "docstatus": 1},
            fields=["name", "posting_date", "stock_entry_type", "custom_creation_source"])
        for s in ste_normal:
            if (s.get("custom_creation_source") or "") == "Extra RM to Jobber":
                s["is_extra_rm"] = 1
    
    ste_extra = frappe.db.get_all("Stock Entry", filters={
        "custom_reference_id": purchase_order_name,
        "custom_extra_fg_collect_from_jobbers": 1,
        "docstatus": 1
    }, fields=["name", "posting_date", "stock_entry_type", "custom_extra_fg_collect_from_jobbers"])
    
    for s in ste_extra: s["is_extra"] = 1
    
    all_ste_map = {d["name"]: d for d in ste_normal}
    for e in ste_extra: all_ste_map[e["name"]] = e
    docs["ste"] = list(all_ste_map.values())
    
    # --- FIX: Removed "item_name" which is not a valid column in Stock Entry Detail ---
    attach_items(docs["ste"], "Stock Entry Detail", ["item_code", "qty", "uom"])

    # 5. Purchase Receipts
    pr_normal_names = frappe.db.get_all("Purchase Receipt Item", 
        filters={"purchase_order": purchase_order_name, "docstatus": 1}, 
        pluck="parent", distinct=True)
    pr_normal = []
    if pr_normal_names:
        pr_normal = frappe.db.get_all("Purchase Receipt", 
            filters={"name": ["in", pr_normal_names]}, 
            fields=["name", "posting_date", "rounded_total", "status"])
            
    pr_extra = frappe.db.get_all("Purchase Receipt", filters={
        "custom_reference_id": purchase_order_name,
        "custom_extra_fg_collect_from_jobbers": 1,
        "docstatus": 1
    }, fields=["name", "posting_date", "rounded_total", "status", "custom_extra_fg_collect_from_jobbers"])
    
    for p in pr_extra: p["is_extra"] = 1

    all_pr_map = {d["name"]: d for d in pr_normal}
    for e in pr_extra: all_pr_map[e["name"]] = e
    docs["pr"] = list(all_pr_map.values())
    attach_items(docs["pr"], "Purchase Receipt Item", ["item_code", "qty", "rate"])

    # 6. Purchase Invoices
    pi_parents = frappe.db.get_all("Purchase Invoice Item", 
        filters={"purchase_order": purchase_order_name}, 
        pluck="parent", distinct=True)
    if pi_parents:
        docs["pi"] = frappe.db.get_all("Purchase Invoice", 
            filters={"name": ["in", pi_parents], "docstatus": 1}, 
            fields=["name", "due_date", "status"])
        attach_items(docs["pi"], "Purchase Invoice Item", ["item_code", "qty"])

    return docs
def _embroidery_receive_allowance_pct():
    """Admin Settings 'Embroidery Receive Allowance (%)' — how much over the sent qty an embroidery
    jobber's return (Panel or Full Piece) may be received (default 30). 0 means exact (no allowance).
    Read straight from the Singles table so it is robust before the field is synced (e.g. between a
    deploy and its migrate)."""
    row = frappe.db.sql(
        "SELECT value FROM tabSingles WHERE doctype='Admin Settings' AND field='embroidery_receive_allowance_percent' LIMIT 1")
    return flt(row[0][0]) if row and row[0][0] not in (None, "") else 30.0


@frappe.whitelist()
def get_ewo_details(name):
    """ Helper to get child table details for Receiving Dialog """
    doc = frappe.get_doc("Embroidery Work Order", name)
    return {"items": doc.items,
            "embroidery_receive_allowance_percent": _embroidery_receive_allowance_pct()}
@frappe.whitelist()
def receive_panel_items(name, items_data, notes=""):
    """
    Updates Received Qty.
    If ALL items are fully received, advances stage.
    If NOT fully received, keeps stage as is (allowing more receipts).
    """
    import json
    import frappe.utils
    
    received_items = json.loads(items_data) # List of { name: row_id, qty: current_session_qty }
    
    doc = frappe.get_doc("Embroidery Work Order", name)
    
    updated_any = False
    
    # Panel jobbers can return a few extra panels — allow up to the Admin Settings
    # "Panel Embroidery Receive Allowance (%)" over the sent qty (default 30%). Panel only; Full Piece
    # and Stock Transfer receive by their own exact paths.
    allow_pct = _embroidery_receive_allowance_pct()
    over_notes = []

    def _n(x):
        return "%g" % flt(x, 2)

    # 1. Update Cumulative Received Qty
    for row_input in received_items:
        current_input_qty = float(row_input['qty'])
        if current_input_qty > 0:
            for doc_item in doc.items:
                if doc_item.name == row_input['name']:
                    # Front end sends the qty receiving NOW; add to what was already received.
                    new_received_qty = (doc_item.received_qty or 0) + current_input_qty

                    # Cap at the sent qty plus the Panel allowance %. Without a bound a partial
                    # receipt here could silently push received_qty past the allowed max.
                    max_allowed = flt(doc_item.ordered_qty) * (1 + allow_pct / 100.0)
                    if new_received_qty - max_allowed > 0.0005:
                        frappe.throw(_("Cannot receive {0} of {1}. Max is {2} — {3} sent + {4}% allowance.").format(
                            _n(new_received_qty), doc_item.item_code, _n(max_allowed), _n(doc_item.ordered_qty), _n(allow_pct)))

                    # Note it when the return exceeds what was sent (used the allowance).
                    if new_received_qty - flt(doc_item.ordered_qty) > 0.0005:
                        over_notes.append("{0}: {1} received vs {2} sent".format(
                            doc_item.item_code, _n(new_received_qty), _n(doc_item.ordered_qty)))

                    doc_item.received_qty = new_received_qty
                    updated_any = True
    
    if updated_any:
        # 2. Check if FULLY COMPLETED
        all_fully_received = True
        for i in doc.items:
            # Tolerence for small float diffs
            if i.received_qty < i.ordered_qty:
                all_fully_received = False
                break
        
        timestamp = frappe.utils.format_datetime(frappe.utils.now(), "dd-MM-yyyy hh:mm a")

        if all_fully_received:
            # ALL GOOD -> MOVE TO NEXT STAGE
            doc.panel_stage = "Received from Panel Jobber"
            doc.notes = (doc.notes or "") + f"\n• {timestamp}: Full Receipt Complete. Workflow moved to Step 4."
        else:
            # PARTIAL -> STAY ON SAME STAGE
            # doc.panel_stage remains "Sent to Panel Jobber"
            doc.notes = (doc.notes or "") + f"\n• {timestamp}: Partial Receipt logged. Workflow remains active for balance."

        if over_notes:
            doc.notes = (doc.notes or "") + "\n• {0}: Received over sent qty within the {1}% Panel allowance — {2}.".format(
                timestamp, _n(allow_pct), "; ".join(over_notes))
        
        if notes:
            doc.notes += f" Comment: {notes}"
            
        doc.save(ignore_permissions=True)
    
    return True

from erpnext.subcontracting.doctype.subcontracting_order.subcontracting_order import make_subcontracting_receipt
from erpnext.subcontracting.doctype.subcontracting_receipt.subcontracting_receipt import make_purchase_receipt as make_purchase_receipt_from_scr
from erpnext.stock.doctype.purchase_receipt.purchase_receipt import make_purchase_invoice


# @frappe.whitelist()
# def get_sco_status_for_po(purchase_order_name):
#     """
#     Checks the status of the Subcontracting Order linked to a Purchase Order.
#     Returns the SCO name and whether there are items pending receipt.
#     """
#     sco_info = frappe.db.get_value(
#         "Subcontracting Order",
#         {"purchase_order": purchase_order_name, "docstatus": 1},
#         ["name", "per_received"],
#         as_dict=True
#     )

#     if not sco_info:
#         return {"sco_exists": False, "items_pending": False}

#     return {
#         "sco_exists": True,
#         "sco_name": sco_info.name,
#         "items_pending": flt(sco_info.per_received) < 100
#     }



import frappe
from frappe import _
from frappe.utils import flt, get_abbr, nowdate
from collections import defaultdict

# # --- NEW FUNCTION TO GET REQUIRED MATERIALS ---
# @frappe.whitelist()
# def get_required_raw_materials_for_po(purchase_order_name):
#     """
#     Aggregates all required raw materials for a subcontracting Purchase Order.
#     Fetches FG Items from PO, finds their default BOMs, and calculates total RM requirements.
#     """
#     po = frappe.get_doc("Purchase Order", purchase_order_name)
#     if not po.is_subcontracted:
#         frappe.throw(_("This action is only available for Subcontracting Purchase Orders."))

#     # Aggregate required FG quantities from the PO
#     fg_requirements = defaultdict(float)
#     for item in po.items:
#         if item.fg_item and item.fg_item_qty > 0:
#             fg_requirements[item.fg_item] += flt(item.fg_item_qty)
    
#     if not fg_requirements:
#         return []

#     # Aggregate raw material requirements based on the BOM of each FG
#     rm_requirements = defaultdict(float)
#     for fg_item_code, total_fg_qty in fg_requirements.items():
#         # Get the default BOM for the finished good
#         default_bom = frappe.db.get_value("Item", fg_item_code, "default_bom")
#         if not default_bom:
#             frappe.throw(_("Please set a default BOM for Finished Good: {0}").format(fg_item_code))
        
#         # Get BOM items (raw materials)
#         bom_items = frappe.get_all("BOM Item", filters={"parent": default_bom}, fields=["item_code", "qty"])
#         for bom_item in bom_items:
#             required_qty = flt(bom_item.qty) * flt(total_fg_qty)
#             rm_requirements[bom_item.item_code] += required_qty
            
#     # Get stock levels for each required raw material
#     results = []
#     for rm_code, req_qty in rm_requirements.items():
#         item_details = frappe.db.get_value("Item", rm_code, ["item_name", "stock_uom"], as_dict=1)
        
#         # Get available quantity from Bin
#         # Get available quantity from Bin
#         stock_data = frappe.db.sql("""
#             SELECT SUM(actual_qty), SUM(reserved_qty)
#             FROM `tabBin` WHERE item_code = %s
#         """, (rm_code), as_list=True)

#         actual_qty = flt(stock_data[0][0])
#         reserved_qty = flt(stock_data[0][1])

#         # Prevent negative available qty
#         available_qty = max(actual_qty - reserved_qty, 0)

#         # print(f"DEBUG: RM {rm_code} - Actual: {actual_qty}, Reserved: {reserved_qty}, Available: {available_qty}")
#         results.append({
#             "item_code": rm_code,
#             "item_name": item_details.item_name,
#             "uom": item_details.stock_uom,
#             "required_qty": req_qty,
#             "available_qty": actual_qty
#         })
        
#     return sorted(results, key=lambda x: x['item_name'])



def _remaining_fg_qty(item):
    # A subcontracted PO Item can be split across more than one Subcontracting
    # Order — ERPNext supports "Create SC" being run again for whatever
    # remains after an earlier partial SCO, and tracks how much of
    # fg_item_qty has already gone into an SCO in its own
    # `subcontracted_quantity` field (see is_po_fully_subcontracted).
    return max(0, flt(item.fg_item_qty) - flt(item.subcontracted_quantity))


def _resolve_po_item_bom(item):
    """The BOM a subcontracted PO Item row must be produced (and its raw
    material calculated) against: the linked Sales Order Item's own bom_no
    first — that is the BOM the order was actually taken on, and a Finished
    Good can have several — then the row's own `bom`, and the Finished
    Good's default_bom only for a row with neither (e.g. a manually added
    row with no Sales Order behind it)."""
    if item.get("sales_order_item"):
        so_bom = frappe.db.get_value("Sales Order Item", item.sales_order_item, "bom_no")
        if so_bom:
            return so_bom
    return item.bom or frappe.db.get_value("Item", item.fg_item, "default_bom")


def _explode_rm_requirements(po):
    """Explodes BOM demand for every subcontracted FG row on `po` into raw
    material requirements: {rm_item_code: required_qty}.

    Explodes per PO Item row, not per fg_item code — the same Finished Good
    can appear on this PO more than once against DIFFERENT BOMs (an item can
    have several BOMs; whichever one was actually chosen on the source Sales
    Order Item row is what this PO Item's own `bom` field was stamped with —
    see validate_and_get_items_for_po). Grouping by fg_item first and
    resolving one BOM per group would silently use only one of those BOMs —
    usually the Item's current default — for every row, ignoring whichever
    BOM the other row(s) actually chose.

    Each raw material's Required Qty here is purely a reference figure —
    "Raw Material Stock Check & Planning" lets every raw material's own
    "Qty to Supply" be typed independently of every other one, including
    ones feeding the SAME Finished Good row, and independently of the SCO's
    own qty (always the row's full _remaining_fg_qty — see
    create_subcontracting_docs). Sending less of one material than its
    Required Qty is a real, deliberate workflow here (e.g. this material
    physically isn't all on hand yet; the rest gets transferred to the SAME
    SCO in a later round via ERPNext's own standard Material Transfer),
    not something to silently reduce or infer a smaller batch from.
    """
    # {rm_item_code: {"required_qty": total, "sources": [...]}} — `sources`
    # is display-only: one entry per PO row feeding this raw material, so the
    # dialog can say which Sales Order / Finished Good / BOM each part of the
    # total comes from, and what 1 piece of that Finished Good needs.
    rm_requirements = defaultdict(lambda: {"required_qty": 0.0, "sources": []})
    bom_qty_cache = {}
    fg_names = {}
    customer_names = {}
    for item in po.items:
        if not item.fg_item:
            continue
        remaining_fg_qty = _remaining_fg_qty(item)
        if remaining_fg_qty <= 0:
            continue

        bom_name = _resolve_po_item_bom(item)
        if not bom_name:
            frappe.throw(_("Please set a BOM for Finished Good: {0}").format(item.fg_item))

        if bom_name not in bom_qty_cache:
            bom_qty_cache[bom_name] = flt(frappe.db.get_value("BOM", bom_name, "quantity")) or 1.0
        bom_qty = bom_qty_cache[bom_name]

        # BOM Item.stock_qty is the qty needed for the BOM's OWN reference
        # quantity (BOM.quantity — usually 1, but not always), in the raw
        # material's own stock UOM — not "qty" (the row's own, possibly
        # different, UOM) and not automatically "per 1 finished good" either.
        # Dividing by bom_qty here mirrors the same normalization
        # get_pending_so_with_raw_materials_summary already does for this
        # exact BOM data; without it, a BOM whose own Quantity isn't 1, or
        # whose Item row UOM differs from the raw material's stock UOM,
        # silently over/under-stated Required Qty here — while Available Qty
        # (always read from Bin.actual_qty, i.e. stock UOM) never moved,
        # comparing the two at mismatched scale or units.
        if item.fg_item not in fg_names:
            fg_names[item.fg_item] = frappe.db.get_value("Item", item.fg_item, "item_name") or item.fg_item

        sales_order = item.get("sales_order")
        if not sales_order and item.get("sales_order_item"):
            sales_order = frappe.db.get_value("Sales Order Item", item.sales_order_item, "parent")
        if sales_order and sales_order not in customer_names:
            customer_names[sales_order] = frappe.db.get_value("Sales Order", sales_order, "customer_name")

        bom_items = frappe.get_all("BOM Item", filters={"parent": bom_name}, fields=["item_code", "stock_qty"])
        for bom_item in bom_items:
            per_unit = flt(bom_item.stock_qty) / bom_qty
            qty = per_unit * remaining_fg_qty
            rm_requirements[bom_item.item_code]["required_qty"] += qty
            rm_requirements[bom_item.item_code]["sources"].append({
                "po_item_row": item.name,
                "sales_order": sales_order,
                "customer_name": customer_names.get(sales_order),
                "fg_item": item.fg_item,
                "fg_item_name": fg_names[item.fg_item],
                "fg_qty": flt(remaining_fg_qty, 3),
                "bom": bom_name,
                "per_unit": flt(per_unit, 4),
                "qty": flt(qty, 3),
            })

    return rm_requirements


def rm_rows_requirement(rows):
    """{raw material: required qty} for finished-good rows [{"bom", "qty"}], exactly as
    _explode_rm_requirements counts them for the SCO dialog: BOM Item.stock_qty / BOM.quantity
    per piece × the row's qty."""
    req, bom_qty, bom_items = defaultdict(float), {}, {}
    for r in rows:
        bom, qty = r.get("bom"), flt(r.get("qty"))
        if not bom or qty <= 0:
            continue
        if bom not in bom_qty:
            bom_qty[bom] = flt(frappe.db.get_value("BOM", bom, "quantity")) or 1.0
            bom_items[bom] = frappe.get_all("BOM Item", filters={"parent": bom}, fields=["item_code", "stock_qty"])
        for bi in bom_items[bom]:
            req[bi.item_code] += flt(bi.stock_qty) / bom_qty[bom] * qty
    return req


def rm_sendable(requirement, sales_orders, warehouse="VV Puram - IND"):
    """For each raw material: what "Create SCO & Material Transfer" will let this PO send
    (get_required_raw_materials_for_po + check_rm_supply_shortfall): this PO's Sales Orders'
    own share — their earmarks plus unclaimed stock — never more than is on the shelf and
    not picked, at the Stock Entry's qty precision. Returns {rm: {"required", "can_send",
    "held_by", "item_name", "uom"}} and is the ONE count the fetch prompt, the PO submit
    check and the SCO dialog share, so a PO that passed the first two is never stopped at
    the third (stock taken by others in between aside)."""
    from erp_dacsinc_custom.order_flow_api import _rm_stock_pools
    from erp_dacsinc_custom.custom_script import rm_line_state

    precision = frappe.get_precision("Stock Entry Detail", "qty") or 3
    sos = sorted({so for so in (sales_orders or []) if so})
    items = [k for k, v in requirement.items() if flt(v) > 0]
    if not items:
        return {}
    pools = _rm_stock_pools(set(items), warehouse)
    bins = dict(frappe.db.sql("SELECT item_code, actual_qty FROM `tabBin` WHERE warehouse = %s AND item_code IN %s",
                              (warehouse, tuple(items))))
    meta = {d.name: d for d in frappe.get_all("Item", filters={"name": ["in", items]}, fields=["name", "item_name", "stock_uom"])}
    out = {}
    for it in items:
        required = flt(requirement[it], precision)
        share = rm_line_state(pools.get(it) or {}, sos, required)
        on_shelf = flt(min(flt(bins.get(it), precision), share["on_shelf"]), precision)
        own = flt(share["own"], precision) if sos else on_shelf
        out[it] = {"required": required, "can_send": flt(min(on_shelf, own), precision),
                   "held_by": share["held_by"] if sos else {},
                   "item_name": (meta.get(it) or {}).get("item_name") or it, "uom": (meta.get(it) or {}).get("stock_uom") or ""}
    return out


def rm_short_lines(rows, warehouse="VV Puram - IND"):
    """The raw materials finished-good rows [{"bom", "qty", "sales_order"}] TOGETHER can't
    send in full at SCO time (rm_sendable): [{item_code, item_name, uom, required, can_send,
    held_by}]."""
    req = rm_rows_requirement(rows)
    send = rm_sendable(req, [r.get("sales_order") for r in rows], warehouse)
    precision = frappe.get_precision("Stock Entry Detail", "qty") or 3
    return [dict(item_code=it, **v) for it, v in send.items()
            if flt(v["required"] - v["can_send"], precision) > 0]


def rm_short_text(lines):
    parts = []
    for l in lines:
        t = _("{0} needs {1} {2}, can send {3}").format(l["item_code"], flt(l["required"], 3), l["uom"], flt(l["can_send"], 3))
        if l.get("held_by"):
            t += _(" (the rest on the shelf was bought for {0} and stays with that order)").format(", ".join(l["held_by"]))
        parts.append(t)
    return "; ".join(parts)


def po_fg_rows(po):
    """A Subcontract PO's finished-good rows still to be sent, as rm_short_lines takes them."""
    return [{"bom": _resolve_po_item_bom(i), "qty": _remaining_fg_qty(i), "sales_order": i.get("sales_order"),
             "idx": i.idx, "fg_item": i.fg_item} for i in po.items if i.get("fg_item") and _remaining_fg_qty(i) > 0]


def guard_subcontract_po_rm(doc, method=None):
    """Purchase Order before_submit: a Subcontract PO is submitted only when raw material
    shortfall is zero or within Admin Settings 'Max RM Shortage on PO Submit (%)'.
    Shortfalls beyond the tolerance always block; within-tolerance ones are allowed (the
    client shows a confirmation dialog before submit reaches this hook)."""
    if not doc.get("is_subcontracted"):
        return
    short = rm_short_lines(po_fg_rows(doc))
    if not short:
        return
    max_pct = _max_rm_shortage_on_submit_pct()
    precision = frappe.get_precision("Stock Entry Detail", "qty") or 3
    over_threshold = []
    for l in short:
        req = flt(l["required"], precision)
        can_send = flt(l["can_send"], precision)
        shortfall_pct = (flt(req - can_send, precision) / req * 100) if req else 100.0
        if shortfall_pct > max_pct:
            over_threshold.append(l)
    if over_threshold:
        frappe.throw(_("This Subcontract PO can't be sent to the jobber in full — raw material is not available "
                       "for its rows together:") + f"<ul>{''.join(f'<li>{frappe.utils.escape_html(rm_short_text([l]))}</li>' for l in over_threshold)}</ul>"
                     + _("Reduce or remove rows, or Request RM (Material Request) for their orders first."),
                     title=_("Raw Material Not Available"))


@frappe.whitelist()
def get_required_raw_materials_for_po(purchase_order_name):
    po = frappe.get_doc("Purchase Order", purchase_order_name)
    if not po.is_subcontracted:
        frappe.throw(_("This action is only available for Subcontracting Purchase Orders."))

    # Target warehouse specified by the user
    target_warehouse = "VV Puram - IND"

    if not any(item.fg_item and _remaining_fg_qty(item) > 0 for item in po.items):
        return []

    rm_requirements = _explode_rm_requirements(po)

    # This PO's own share of each raw material (its Sales Orders' earmarks,
    # fitted to real stock, plus unclaimed stock) — see rm_line_state.
    # available_qty stays the physical figure (what ERPNext's own transfer
    # check allows); own_qty is what the SO widgets agree is these orders'.
    # Anything sent above own_qty is another order's material and is refused
    # (check_rm_supply_shortfall reports it, create_subcontracting_docs blocks it).
    from erp_dacsinc_custom.order_flow_api import _rm_stock_pools
    from erp_dacsinc_custom.custom_script import rm_line_state
    po_sales_orders = sorted({i.sales_order for i in po.items if i.get("sales_order")})
    rm_pools = _rm_stock_pools(set(rm_requirements), target_warehouse) if rm_requirements else {}

    results = []
    for rm_code, requirement in rm_requirements.items():
        req_qty = requirement["required_qty"]
        item_details = frappe.db.get_value("Item", rm_code, ["item_name", "stock_uom"], as_dict=1)
        # NOTE: rm_sendable() below repeats this exact calculation for the PO submit
        # check and the fetch prompt — change both together.

        # CHANGED: Query filtered by the specific Warehouse
        stock_data = frappe.db.get_value("Bin",
            filters={"item_code": rm_code, "warehouse": target_warehouse},
            fieldname="actual_qty",
            as_dict=True
        )

        # Handle cases where the item might not have a Bin record in that warehouse yet.
        # Rounded to the same 3-decimal precision stock qty fields are stored
        # at — Bin.actual_qty is a running total of many stock ledger
        # additions/subtractions and routinely carries float residue (e.g.
        # 83.999999999999994), which printed as "83.999" and made a
        # perfectly sufficient 84-unit stock read as short by a thousandth
        # of a unit. required_qty gets the same treatment so the two are
        # never compared at mismatched precision. Both use the Stock Entry's
        # own qty precision (System Settings float_precision, 3 here) — not
        # 2dp, which turned a BOM like 0.125/piece × 3 = 0.375 into a
        # displayed 0.38 that no longer matched what the SCO itself requires.
        precision = frappe.get_precision("Stock Entry Detail", "qty") or 3
        available_qty = flt(flt(stock_data.actual_qty) if stock_data else 0.0, precision)
        required_qty = flt(req_qty, precision)

        pool = rm_pools.get(rm_code) or {}
        share = rm_line_state(pool, po_sales_orders, required_qty)
        # What a transfer may actually take: on the shelf and NOT held by a
        # Pick List (draft or submitted) for a delivery. Sending picked stock
        # to a jobber is what left STO-PICK-2026-00101 unable to submit, so
        # it is the dialog's ceiling, not just a warning.
        on_shelf = flt(min(available_qty, share["on_shelf"]), precision)
        results.append({
            "item_code": rm_code,
            "item_name": item_details.item_name,
            "uom": item_details.stock_uom,
            "required_qty": required_qty,
            "available_qty": on_shelf,
            "in_warehouse_qty": available_qty,
            "picked_qty": flt(pool.get("picked", 0), precision),
            "picked_docs": pool.get("picked_docs") or {},
            # No Sales Order on the PO: nothing to hold it against — own = all of it.
            "own_qty": flt(share["own"], precision) if po_sales_orders else on_shelf,
            "held_by": share["held_by"] if po_sales_orders else {},
            "rm_state": share["state"] if po_sales_orders else None,
            "sources": requirement["sources"],
        })

    return sorted(results, key=lambda x: x['item_name'])


from erpnext.buying.doctype.purchase_order.purchase_order import make_subcontracting_order
from erpnext.controllers.subcontracting_controller import make_rm_stock_entry

# @frappe.whitelist()
# # @frappe.db.transaction
# def create_subcontracting_docs(purchase_order_name):
#     """
#     Creates and submits a Subcontracting Order, and then immediately creates and
#     submits the corresponding Material Transfer Stock Entry to a common warehouse.
#     This is a single, atomic transaction.
#     """
#     po = frappe.get_doc("Purchase Order", purchase_order_name)

#     subcontractor_warehouse = "Jobers Warehouse - IND"

#     if not frappe.db.exists("Warehouse", subcontractor_warehouse):
#         frappe.throw(_("The common subcontracting warehouse '{0}' does not exist. Please create it before proceeding.").format(subcontractor_warehouse))

#     # Create the Subcontracting Order
#     sco = make_subcontracting_order(purchase_order_name)
    
#     # Set custom/required values before saving
#     sco.supplier = po.supplier
#     target_warehouse = "VV Puram - IND"
#     sco.set_warehouse = target_warehouse
#     for item in sco.items:
#         item.warehouse = target_warehouse
    
#     # Save and submit the SCO
#     sco.insert(ignore_permissions=True)
#     sco.submit()
#     po.add_comment("Comment", _("Created Subcontracting Order: {0}").format(sco.name))

#     # --- START OF FIX ---

#     # 1. Get the doclist from the controller function
#     # The name is changed to `ste_doclist` for clarity.
#     ste_doclist = make_rm_stock_entry(subcontract_order=sco.name, order_doctype=sco.doctype)
    
#     # 2. Convert the returned doclist (list of dicts) into a proper Document object.
#     ste_doc = frappe.get_doc(ste_doclist)
    
#     # --- END OF FIX ---
    
#     # Now, `ste_doc` is a proper Document object, and the rest of the code will work.
#     for item in ste_doc.items:
#         item.t_warehouse = subcontractor_warehouse
    
#     # Save and submit the now-corrected Stock Entry
#     ste_doc.insert(ignore_permissions=True)
#     ste_doc.submit()
#     po.add_comment("Comment", _("Created Material Transfer: {0}").format(ste_doc.name))
    
#     return {
#         "sco_name": sco.name,
#         "ste_name": ste_doc.name
#     }

def _allocate_qty_across_rows(original_qtys, target_total, precision):
    """Split `target_total` across rows so they sum to EXACTLY target_total
    at `precision` decimals — never a thousandth more or less than what was
    typed.

    Works in integer units of 10**-precision, not floats: float maths on
    values like 0.8 or 0.6 (0.8 is really 0.80000000000000004) is what made
    the old "prorate, then ceil each row to 2dp" approach turn a typed 0.8
    into 0.81 — even for a raw material with only one row.

    Each row keeps its own original (BOM-derived) qty and only the
    DIFFERENCE between target_total and their sum is spread across rows, in
    proportion to their size, largest remainder first. So when target_total
    equals the required total every row is left exactly as ERPNext computed
    it, and when more is sent no row ever drops below what it needs.
    """
    scale = 10 ** precision
    orig_units = [int(round(flt(q) * scale)) for q in original_qtys]
    target_units = max(0, int(round(flt(target_total) * scale)))
    if not orig_units:
        return []

    total_units = sum(orig_units)
    if total_units <= 0:
        base, extra = divmod(target_units, len(orig_units))
        units = [base + (1 if i < extra else 0) for i in range(len(orig_units))]
        return [u / scale for u in units]

    delta = target_units - total_units
    sign = 1 if delta >= 0 else -1
    exact = [abs(delta) * u / total_units for u in orig_units]
    share = [int(math.floor(e + 1e-9)) for e in exact]
    for i in sorted(range(len(exact)), key=lambda i: exact[i] - share[i], reverse=True)[:abs(delta) - sum(share)]:
        share[i] += 1
    units = [u + sign * s for u, s in zip(orig_units, share)]

    # Sending less can round a tiny row a unit below zero — move that unit
    # onto the largest row instead, keeping the total exact.
    for i, u in enumerate(units):
        if u < 0:
            units[i] = 0
            largest = max(range(len(units)), key=lambda j: units[j])
            units[largest] += u
    return [u / scale for u in units]


@frappe.whitelist()
def check_rm_supply_shortfall(purchase_order_name, updated_materials_for_supply):
    """Reports any raw material whose "Qty to Supply" is set below its own
    Required Qty (a confirm), and BLOCKS any set above this PO's own share
    (stock reserved for another Sales Order — `blocked`/`block_msg`).

    The SCO this round creates is always for the PO row's full remaining FG
    qty (see create_subcontracting_docs) — every raw material's own "Qty to
    Supply" is independent of every other one, including ones feeding the
    SAME Finished Good, and independent of that SCO qty. Sending less of one
    material than Required Qty is a legitimate, deliberate choice (e.g. it
    isn't all physically on hand yet — the rest gets transferred to the SAME
    SCO in a later round via ERPNext's own standard "Material Transfer"),
    so this only surfaces a confirmation for the user to knowingly accept,
    mirroring check_over_collection_limit's own confirm-don't-block pattern
    for "Receive Goods for SCO"'s over-collection case.
    """
    supply_quantities = {
        item['item_code']: flt(item['qty_to_supply']) for item in json.loads(updated_materials_for_supply)
    }
    required_materials = get_required_raw_materials_for_po(purchase_order_name)

    precision = frappe.get_precision("Stock Entry Detail", "qty") or 3
    short_items = []
    for m in required_materials:
        required_qty = flt(m['required_qty'], precision)
        supplied_qty = flt(supply_quantities.get(m['item_code'], 0), precision)
        shortfall = flt(required_qty - supplied_qty, precision)
        if shortfall > 0:
            short_items.append({
                "item_code": m['item_code'], "uom": m['uom'],
                "required_qty": required_qty, "supplied_qty": supplied_qty,
                "shortfall": shortfall,
            })

    # Sending MORE than this PO's own share — the rest is physically there
    # but reserved for another Sales Order. Never allowed: reported as a
    # block (the dialog stops; create_subcontracting_docs refuses it too).
    held_items = []
    for m in required_materials:
        supplied_qty = flt(supply_quantities.get(m['item_code'], 0), precision)
        own_qty = flt(m.get('own_qty', m['available_qty']), precision)
        if supplied_qty > own_qty + 0.001:
            held_items.append({
                "item_code": m['item_code'], "uom": m['uom'], "supplied_qty": supplied_qty,
                "own_qty": own_qty,
                "held_by": ", ".join((m.get('held_by') or {}).keys()) or "other orders",
            })

    if held_items:
        msg = "<h5 style='color:#b91c1c;'>Short for this PO — cannot send more than its own stock</h5><ul>"
        for i in held_items:
            msg += (f"<li><b>{i['item_code']}</b>: this PO's own stock is {i['own_qty']} {i['uom']}, "
                    f"you entered {i['supplied_qty']}. The rest on the shelf was bought for "
                    f"{frappe.utils.escape_html(i['held_by'])} and stays with that order.</li>")
        msg += "</ul>Reduce Qty to Supply to the PO's own stock, or Request RM for the rest."
        return {"has_shortfall": bool(short_items), "has_held": True, "blocked": True, "block_msg": msg}

    if not short_items:
        return {"has_shortfall": False, "has_held": False, "confirm_msg": ""}

    max_pct = _max_rm_shortage_on_submit_pct()
    confirm_msg = "<h5>Sending Less Than Required</h5>"
    confirm_msg += "You are sending less than the required qty for these raw materials. Continue?<br><br>"
    confirm_msg += "<table class='table table-bordered table-sm'><thead><tr class='small'>"
    confirm_msg += "<th>Item</th><th>Required</th><th>Supplying</th><th>Short By</th><th>Short %</th></tr></thead><tbody>"
    for i in short_items:
        req = flt(i['required_qty'], precision)
        shortfall_pct = flt(i['shortfall'] / req * 100, 2) if req else 100.0
        within = shortfall_pct <= max_pct
        pct_cell = (f"<td class='text-success'>{shortfall_pct}% <small>(within {max_pct}% limit)</small></td>"
                    if within else f"<td class='text-danger'>{shortfall_pct}%</td>")
        confirm_msg += (
            f"<tr><td>{i['item_code']}</td><td>{i['required_qty']} {i['uom']}</td>"
            f"<td>{i['supplied_qty']} {i['uom']}</td>"
            f"<td class='text-danger'>{i['shortfall']} {i['uom']}</td>{pct_cell}</tr>"
        )
    confirm_msg += f"</tbody></table><p class='text-muted' style='font-size:12px;'>The PO submit shortfall tolerance is {max_pct}%. Items within tolerance can still be submitted.</p>"

    return {"has_shortfall": True, "has_held": False, "confirm_msg": confirm_msg}


@frappe.whitelist()
def create_subcontracting_docs(purchase_order_name, updated_materials_for_supply=None, allow_held=0):
    """
    Creates a Subcontracting Order and its corresponding Material Transfer.
    Uses 'qty_to_supply' from `updated_materials_for_supply` for the Stock Entry.

    The SCO is always raised for the PO row's full remaining FG qty — how
    much of any given raw material is actually sent in THIS Material
    Transfer is independent of that (see check_rm_supply_shortfall for how
    under-supply is surfaced instead of silently allowed or hard-blocked).
    """
    po = frappe.get_doc("Purchase Order", purchase_order_name)
    subcontractor_warehouse = "Jobers Warehouse - IND" # Ensure this warehouse exists

    # Sending more than this PO's own share takes another Sales Order's raw
    # material. The dialog confirms that first (check_rm_supply_shortfall)
    # and says so with allow_held — refused here otherwise, so a direct call
    # or a stale dialog can't do it silently.
    # Never, confirmed or not: stock held by a Pick List for a delivery.
    # (Only when the qty is beyond what is on the shelf unpicked — within
    # that, the reserved-for-another-order check below gives the real reason.)
    if updated_materials_for_supply:
        shares = {m["item_code"]: m for m in get_required_raw_materials_for_po(purchase_order_name)}
        for row in json.loads(updated_materials_for_supply):
            m = shares.get(row.get("item_code"))
            if m and flt(m.get("picked_qty")) > 0.001 and flt(row.get("qty_to_supply")) > flt(m["available_qty"]) + 0.001:
                pls = ", ".join(f"{pl} ({flt(q, 2)})" for pl, q in (m.get("picked_docs") or {}).items())
                frappe.throw(_(
                    "{0}: only {1} can be sent. {2} of the stock is picked for a delivery{3} and can't go to a jobber."
                ).format(m["item_code"], flt(m["available_qty"]), flt(m.get("picked_qty")),
                         f" ({pls})" if pls else ""),
                    title=_("Picked for Delivery"))
    # Never, confirmed or not: more than this PO's own share — the rest is
    # reserved for another Sales Order (same rule as the SO RM table and the
    # Fetch Pending SO dialog). allow_held is ignored; kept in the signature
    # only so a cached browser tab doesn't crash.
    shares = {m["item_code"]: m for m in get_required_raw_materials_for_po(purchase_order_name)}
    to_send = ({r.get("item_code"): flt(r.get("qty_to_supply")) for r in json.loads(updated_materials_for_supply)}
               if updated_materials_for_supply else
               {code: flt(m["required_qty"]) for code, m in shares.items()})
    for code, qty in to_send.items():
        m = shares.get(code)
        if m and qty > flt(m.get("own_qty", m["available_qty"])) + 0.001:
            holders = ", ".join(m.get("held_by") or {})
            frappe.throw(_(
                "{0}: this Purchase Order's own raw material is {1} {2}, you are sending {3}. {4} "
                "Send only {1} now, or Request RM (Material Request) for the rest."
            ).format(code, flt(m.get("own_qty"), 3), m.get("uom") or "", flt(qty, 3),
                     _("The rest on the shelf was bought for {0} and stays with that order.").format(holders) if holders
                     else _("There is no more on the shelf.")),
                title=_("Raw Material Short for This Order"))

    if not frappe.db.exists("Warehouse", subcontractor_warehouse):
        frappe.throw(_("Warehouse '{0}' not found. Please create it first.").format(subcontractor_warehouse))

    # --- Create the Subcontracting Order ---
    sco = make_subcontracting_order(purchase_order_name)
    sco.supplier = po.supplier
    target_warehouse = "VV Puram - IND" # The warehouse from which materials are transferred
    sco.set_warehouse = target_warehouse # This sets the default for the SCO items
    # ERPNext's own mapper (SubcontractingOrder.populate_items_table) picks
    # the SCO item's BOM by itself — the Finished Good's active
    # "Subcontracting BOM", else its default_bom — and never looks at the PO
    # row or the Sales Order at all. For a Finished Good with several BOMs
    # that silently produced (and transferred raw material for) the wrong
    # one. Setting it here, before insert, is enough: validate() re-explodes
    # supplied_items (and so the Material Transfer below) from item.bom.
    po_items_by_name = {row.name: row for row in po.items}
    for item in sco.items:
        item.warehouse = target_warehouse # Ensure each item also has the source warehouse
        po_row = po_items_by_name.get(item.purchase_order_item)
        if po_row:
            resolved_bom = _resolve_po_item_bom(po_row)
            if resolved_bom:
                item.bom = resolved_bom
    sco.insert(ignore_permissions=True)
    sco.submit()
    po.add_comment("Comment", _("Created Subcontracting Order: {0}").format(sco.name))

    # --- Create the Material Transfer Stock Entry ---
    ste_doclist = make_rm_stock_entry(subcontract_order=sco.name, order_doctype=sco.doctype)
    ste_doc = frappe.get_doc(ste_doclist)

    # --- NEW: LOGIC TO UPDATE QUANTITIES BASED ON 'qty_to_supply' ---
    if updated_materials_for_supply:
        supply_quantities = {
            item['item_code']: flt(item['qty_to_supply']) for item in json.loads(updated_materials_for_supply)
        }

        # Clamp each requested qty to what's actually on the shelf right now.
        # get_required_raw_materials_for_po rounds "Available Qty" to 2dp for
        # display, so a real ledger balance like 13.999 (routine UOM-conversion
        # residue, not a real shortage) reads there as a clean "14" — the user
        # then types 14, and without this clamp that exact figure goes straight
        # into the Stock Entry, which ERPNext's own submit-time stock check
        # correctly rejects as "0.001 units short" since only 13.999 truly
        # exist. Capping to the real balance moves everything that's actually
        # there instead of failing over a thousandth of a unit no one can act on.
        item_codes = list(supply_quantities.keys())
        if item_codes:
            real_stock_rows = frappe.db.sql("""
                SELECT item_code, actual_qty FROM `tabBin`
                WHERE item_code IN %s AND warehouse = %s
            """, (tuple(item_codes), target_warehouse), as_dict=1)
            real_stock_map = {r.item_code: flt(r.actual_qty) for r in real_stock_rows}
            for item_code in list(supply_quantities.keys()):
                real_avail = real_stock_map.get(item_code, 0)
                if supply_quantities[item_code] > real_avail:
                    supply_quantities[item_code] = max(0, real_avail)

        # make_rm_stock_entry adds ONE Stock Entry row per Subcontracting
        # Order Supplied Item row, and a single raw material can legitimately
        # have several of those — one per SCO Item row that consumes it (a
        # finished good split across multiple SCO lines, or several finished
        # goods on this PO sharing the same raw material). The dialog shows
        # only one combined "Qty to Supply" per raw material, so that single
        # figure is a TOTAL across every matching row here, not a per-row
        # value. Setting every matching row to that same total (as this used
        # to) silently multiplied the real transfer by however many rows the
        # item had — e.g. entering 84 with the item split across 2 rows
        # attempted to transfer 168, which is exactly what turned a
        # perfectly sufficient stock balance into ERPNext's own "Insufficient
        # Stock" rejection at submit time. Distributing proportionally to
        # each row's own original (BOM-derived) share keeps the total exactly
        # equal to what the user asked for.
        rows_by_item = defaultdict(list)
        for item in ste_doc.items:
            rows_by_item[item.item_code].append(item)

        # Split with _allocate_qty_across_rows: the rows always sum to
        # exactly what was typed, at the Stock Entry's own qty precision (no
        # float drift, no per-row rounding up). The Subcontracting Receipt's
        # "Consumed Qty must be <= Available Qty" check is why each row keeps
        # its own BOM-derived qty and only the difference is spread — a row
        # is never cut below what it needs unless the user chose to send
        # less than Required in total.
        qty_precision = frappe.get_precision("Stock Entry Detail", "qty") or 3
        for item_code, rows in rows_by_item.items():
            target_total = flt(supply_quantities.get(item_code, 0), qty_precision)
            allocated = _allocate_qty_across_rows([row.qty for row in rows], target_total, qty_precision)
            for row, qty in zip(rows, allocated):
                row.t_warehouse = subcontractor_warehouse  # Transfer to subcontractor's warehouse
                row.qty = qty
    else:
        # If no updated_materials_for_supply, default all to 0 or original SCO quantities
        # Depending on desired default behavior. For this, we'll set to 0.
        for item in ste_doc.items:
            item.qty = 0
            item.t_warehouse = subcontractor_warehouse

    # Filter out items with 0 quantity if desired
    ste_doc.items = [item for item in ste_doc.items if item.qty > 0]
    
    # If no items are to be transferred, prevent submission of an empty Stock Entry
    if not ste_doc.items:
        frappe.throw(_("No raw materials selected for transfer. Stock Entry cannot be created."))

    # Save and submit the now-corrected Stock Entry
    ste_doc.insert(ignore_permissions=True)
    ste_doc.submit()
    po.add_comment("Comment", _("Created Material Transfer: {0}").format(ste_doc.name))
    _comment_rm_sent(po, sco, ste_doc)

    return {
        "sco_name": sco.name,
        "ste_name": ste_doc.name,
    }


def _ensure_extra_rm_access():
    """Only Admin and Production Manager may view or send extra raw material to a jobber."""
    from erp_dacsinc_custom.order_flow_permissions import is_admin
    user = frappe.session.user
    if is_admin(user) or "Production Manager" in frappe.get_roles(user):
        return
    frappe.throw(_("Only Admin and Production Manager can send extra raw material to a jobber."),
                 frappe.PermissionError)


def _max_extra_rm_pct():
    """Admin Settings 'Max Extra Raw Material to Jobber (%)', default 10. Read from the stored
    Singles value so it works whether or not the field has been migrated yet on this site."""
    row = frappe.db.sql("select value from tabSingles where doctype=%s and field=%s",
                        ("Admin Settings", "max_extra_rm_percent"))
    return (flt(row[0][0]) if row and row[0][0] else 0.0) or 100.0


def _max_rm_shortage_on_submit_pct():
    """Admin Settings 'Max RM Shortage on PO Submit (%)', default 5.
    Returns 5.0 when the field has never been explicitly saved (no Singles row or empty)."""
    row = frappe.db.sql("select value from tabSingles where doctype=%s and field=%s",
                        ("Admin Settings", "max_rm_shortage_on_submit"))
    if not row or row[0][0] is None or str(row[0][0]).strip() == "":
        return 5.0
    return flt(row[0][0])


@frappe.whitelist()
def get_po_submit_rm_shortfall(purchase_order_name):
    """Pre-submit check for a Subcontract PO: returns shortfall lines with per-line tolerance
    info so the client can show a confirmation dialog instead of letting the server throw."""
    po = frappe.get_doc("Purchase Order", purchase_order_name)
    if not po.get("is_subcontracted"):
        return {"short_lines": [], "all_within_tolerance": True, "max_pct": 0}
    max_pct = _max_rm_shortage_on_submit_pct()
    short = rm_short_lines(po_fg_rows(po))
    if not short:
        return {"short_lines": [], "all_within_tolerance": True, "max_pct": max_pct}
    precision = frappe.get_precision("Stock Entry Detail", "qty") or 3
    all_within = True
    result_lines = []
    for l in short:
        req = flt(l["required"], precision)
        can_send = flt(l["can_send"], precision)
        shortfall_qty = flt(req - can_send, precision)
        shortfall_pct = flt(shortfall_qty / req * 100, 2) if req else 100.0
        within = shortfall_pct <= max_pct
        if not within:
            all_within = False
        result_lines.append(dict(l, shortfall_qty=shortfall_qty, shortfall_pct=shortfall_pct, within_tolerance=within))
    return {"short_lines": result_lines, "all_within_tolerance": all_within,
            "max_pct": max_pct, "can_submit_with_confirm": all_within}


@frappe.whitelist()
def get_extra_rm_context(purchase_order_name):
    """Raw material already sent to the jobber for this subcontracted PO's open SCO — for the
    'Send Extra RM' prompt. One source warehouse and one jobber warehouse, both taken automatically
    (the same ones the first transfer used), so the user only types the extra qty + a note."""
    _ensure_extra_rm_access()
    po = frappe.get_doc("Purchase Order", purchase_order_name)
    scos = frappe.get_all("Subcontracting Order",
                          filters={"purchase_order": purchase_order_name, "docstatus": 1},
                          pluck="name", order_by="creation desc")
    if not scos:
        frappe.throw(_("No Subcontracting Order yet for this Purchase Order — send the raw material first."))
    sco = scos[0]
    sco_doc = frappe.get_doc("Subcontracting Order", sco)
    max_pct = _max_extra_rm_pct()
    items = []
    for s in sco_doc.supplied_items:
        required = flt(s.required_qty)
        sent = flt(s.total_supplied_qty or s.supplied_qty)
        # extra ceiling = max_pct % of required, less any extra already sent beyond required
        max_extra = max(0.0, flt(required * max_pct / 100.0 - max(0.0, sent - required), 3))
        items.append({
            "name": s.name,
            "rm_item_code": s.rm_item_code,
            "item_name": frappe.db.get_value("Item", s.rm_item_code, "item_name"),
            "main_item_code": s.main_item_code,
            "stock_uom": s.stock_uom,
            "required_qty": required,
            "sent_qty": sent,
            "max_extra": max_extra,
        })
    return {
        "po": purchase_order_name, "sco": sco, "supplier": po.supplier,
        "supplier_name": po.supplier_name, "jobber_warehouse": sco_doc.supplier_warehouse,
        "source_warehouse": "VV Puram - IND", "more_scos": len(scos) - 1,
        "max_extra_pct": max_pct, "items": items,
    }


@frappe.whitelist()
def send_extra_rm(purchase_order_name, items, note):
    """Send extra raw material to the jobber for the PO's open SCO as a 'Send to Subcontractor'
    transfer (VV Puram - IND -> the SCO's jobber warehouse), linked to the SCO + PO, with a
    mandatory note. It raises the Supplied qty on the SCO, so the extra is consumed when the
    Finished Goods are received. No new account, no warehouse picking."""
    _ensure_extra_rm_access()
    note = (note or "").strip()
    if not note:
        frappe.throw(_("Please enter a Note — the reason for sending extra raw material."))
    rows = json.loads(items) if isinstance(items, str) else (items or [])
    rows = [r for r in rows if flt(r.get("qty")) > 0]
    if not rows:
        frappe.throw(_("Enter an extra quantity for at least one raw material."))

    scos = frappe.get_all("Subcontracting Order",
                          filters={"purchase_order": purchase_order_name, "docstatus": 1},
                          pluck="name", order_by="creation desc")
    if not scos:
        frappe.throw(_("No open Subcontracting Order for this Purchase Order."))
    sco = scos[0]
    sco_doc = frappe.get_doc("Subcontracting Order", sco)
    supplied_by_name = {s.name: s for s in sco_doc.supplied_items}
    max_pct = _max_extra_rm_pct()

    rm_items = []
    for r in rows:
        s = supplied_by_name.get(r.get("name"))
        if not s:
            continue
        required = flt(s.required_qty)
        sent = flt(s.total_supplied_qty or s.supplied_qty)
        cap = max(0.0, flt(required * max_pct / 100.0 - max(0.0, sent - required), 3))
        if flt(r.get("qty")) > cap + 0.001:
            frappe.throw(_("{0}: you can send at most {1} extra. You entered {2}.").format(
                s.rm_item_code, flt(cap, 3), flt(r.get("qty"), 3)),
                title=_("Over the Extra RM limit"))
        rm_items.append({
            "name": s.name, "rm_item_code": s.rm_item_code, "main_item_code": s.main_item_code,
            "item_name": frappe.db.get_value("Item", s.rm_item_code, "item_name"),
            "stock_uom": s.stock_uom, "qty": flt(r.get("qty")), "warehouse": "VV Puram - IND",
        })
    if not rm_items:
        frappe.throw(_("None of the selected raw materials belong to this Subcontracting Order."))

    from erpnext.controllers.subcontracting_controller import make_rm_stock_entry
    ste = frappe.get_doc(make_rm_stock_entry(subcontract_order=sco, rm_items=rm_items,
                                             order_doctype="Subcontracting Order"))
    for it in ste.items:
        if not it.s_warehouse:
            it.s_warehouse = "VV Puram - IND"
        it.t_warehouse = sco_doc.supplier_warehouse
    ste.remarks = _("Extra raw material to jobber for PO {0} / SCO {1}. Reason: {2}").format(
        purchase_order_name, sco, note)
    if ste.meta.has_field("custom_system_generated"):
        ste.custom_system_generated = 1
    if ste.meta.has_field("custom_creation_source"):
        ste.custom_creation_source = "Extra RM to Jobber"
    ste.flags.ignore_permissions = True
    ste.insert(ignore_permissions=True)
    ste.submit()

    ste.add_comment("Comment", _("Extra raw material to jobber for PO {0} / SCO {1}. Reason: {2}").format(
        purchase_order_name, sco, note))
    line = _("Extra raw material sent to jobber — Stock Entry {0}. Reason: {1}").format(ste.name, note)
    frappe.get_doc("Purchase Order", purchase_order_name).add_comment("Comment", line)
    frappe.get_doc("Subcontracting Order", sco).add_comment("Comment", line)
    return {"ste": ste.name, "sco": sco}


def _comment_rm_sent(po, sco, ste_doc):
    """PO timeline record of raw material sent to the jobber vs what the SCO
    needs (its own supplied items, i.e. each line's own BOM), per raw
    material, flagging less / more."""
    precision = frappe.get_precision("Stock Entry Detail", "qty") or 3
    required, sent, uom = defaultdict(float), defaultdict(float), {}
    for s in sco.supplied_items:
        required[s.rm_item_code] += flt(s.required_qty)
        uom[s.rm_item_code] = s.stock_uom
    for r in ste_doc.items:
        sent[r.item_code] += flt(r.qty)
        uom.setdefault(r.item_code, r.stock_uom)

    rows = [
        [frappe.utils.escape_html(code), f"{flt(required[code], precision)} {uom.get(code) or ''}",
         f"{flt(sent[code], precision)} {uom.get(code) or ''}",
         _qty_diff_html(required[code], sent[code], precision)]
        for code in sorted(set(required) | set(sent))
    ]
    title = _("Raw material sent to jobber — {0} / {1}").format(sco.name, ste_doc.name)
    po.add_comment("Comment", _qty_comment_table(
        title, [_("Raw Material"), _("Required"), _("Sent"), _("Difference")], rows))


import frappe
from frappe import _
from frappe.utils import flt, nowdate
import json # Ensure json is imported


@frappe.whitelist()
def create_material_request_for_shortage(purchase_order_name, materials_for_mr_calculation=None):
    """
    Creates a Material Request for items with a stock shortage based on the
    original required quantities and available stock.
    """
    if not materials_for_mr_calculation:
        frappe.throw(_("No materials data received for Material Request calculation."))
    
    materials_data = json.loads(materials_for_mr_calculation)
    shortage_items = []

    for item_data in materials_data:
        # These quantities are the initial 'required_qty' and 'available_qty'
        # passed from the client for MR calculation. Rounded to 3 decimals
        # (matching get_required_raw_materials_for_po) before subtracting —
        # Bin.actual_qty routinely carries float residue from historical
        # stock-ledger arithmetic (e.g. 83.999999999999994 for a physical
        # 84), and comparing that raw against a required_qty that already
        # came out clean produced a phantom "shortage" of a millionth of a
        # unit, raising a Material Request for essentially nothing.
        required_qty = flt(item_data['required_qty'], 2)
        available_qty = flt(item_data['available_qty'], 2)  # This should be the current available stock

        # Calculate shortage
        shortage = flt(required_qty - available_qty, 2)

        if shortage > 0:
            shortage_items.append({
                "item_code": item_data['item_code'],
                "qty": shortage,
                # Raised to cover a BOM shortage, and these rows carry no
                # sales_order for set_procurement_purpose to infer from.
                "custom_procurement_purpose": "Raw Material"
            })

    if not shortage_items:
        return frappe.utils.data.cstr("No stock shortage found. Material Request not created.")
        
    # --- Create the Material Request ---
    mr = frappe.new_doc("Material Request")
    mr.material_request_type = "Purchase" # Or "Manufacture" if it's for internal production
    mr.schedule_date = nowdate() # Set today's date or a future date

    for item in shortage_items:
        mr.append("items", item)

    mr.insert(ignore_permissions=True)
    mr.submit()

    return {"mr_name": mr.name}

# @frappe.whitelist()
# def create_receipt_documents(sco_name, items_to_receive):
#     """
#     1. Creates and submits a Subcontracting Receipt (SCR).
#     2. Creates and submits a Purchase Receipt (PR) from the SCR.
#     3. Creates and submits a Purchase Invoice (PI) from the PR.
#     """
#     items_to_receive = frappe.parse_json(items_to_receive)

#     # 1. Create Subcontracting Receipt (SCR)
#     scr = make_subcontracting_receipt(sco_name)
    
#     # Filter items and update quantities based on user input
#     final_items = []
#     for item_in_scr in scr.items:
#         matching_item = next((i for i in items_to_receive if i.get("name") == item_in_scr.subcontracting_order_item), None)
#         if matching_item:
#             qty_to_receive = flt(matching_item.get("qty_to_receive"))
#             if qty_to_receive > 0:
#                 item_in_scr.qty = qty_to_receive
#                 final_items.append(item_in_scr)

#     if not final_items:
#         frappe.throw(_("No items with a quantity greater than zero were selected for receipt."))
        
#     scr.items = final_items
#     scr.insert(ignore_permissions=True)
#     scr.submit()
    
#     # 2. Create Purchase Receipt (PR) from the SCR
#     pr = make_purchase_receipt_from_scr(scr.name)
#     pr.insert(ignore_permissions=True)
#     pr.submit()
    
#     # --- START OF NEW LOGIC ---
#     # 3. Create Purchase Invoice (PI) from the PR
#     # pi = make_purchase_invoice(pr.name)
#     # pi.insert(ignore_permissions=True)
#     # Note: Depending on your company's process, you may want to leave the PI in Draft.
#     # To save as draft, comment out the line below.
#     # pi.submit()
#     # --- END OF NEW LOGIC ---

#     # Add comments back to the original Purchase Order for full traceability
#     po_name = None
#     if scr.items:
#         source_sco_name = scr.items[0].subcontracting_order
#         if source_sco_name:
#             po_name = frappe.db.get_value("Subcontracting Order", source_sco_name, "purchase_order")
            
#     if po_name:
#         po = frappe.get_doc("Purchase Order", po_name)
#         po.add_comment("Comment", _("Created Purchase Receipt: {0}").format(pr.name))
#         # po.add_comment("Comment", _("Created Purchase Invoice: {0}").format(pi.name))

#     # Return the names of ALL documents created
#     return {"scr_name": scr.name, "pr_name": pr.name}



def _get_extra_collected_qty_map(po_name):
    """Extra FG already collected beyond the normal SCR flow, via the
    over-collection side-channel in create_receipt_documents (a Stock Entry
    tagged custom_extra_fg_collect_from_jobbers=1 / custom_reference_id=PO).
    That Stock Entry never touches Subcontracting Order Item.received_qty
    (only a submitted Subcontracting Receipt does, through core ERPNext), so
    anything enforcing the over-collection % cap must add this back in or
    the cap resets every round, letting repeated "extra" receipts blow past
    it indefinitely. Scoped to the PO (matching the side-channel's own
    tagging) rather than the SCO, since one PO can have more than one SCO.
    """
    if not po_name:
        return {}
    rows = frappe.db.sql("""
        SELECT sed.item_code, SUM(sed.qty) AS qty
        FROM `tabStock Entry Detail` sed
        INNER JOIN `tabStock Entry` se ON se.name = sed.parent
        WHERE se.docstatus = 1
          AND se.custom_extra_fg_collect_from_jobbers = 1
          AND se.custom_reference_id = %s
        GROUP BY sed.item_code
    """, (po_name,), as_dict=True)
    return {r.item_code: flt(r.qty) for r in rows}


def _sco_line_sales_orders(sco):
    """{SCO item name: (sales_order, customer_name)} via each SCO line's
    purchase_order_item — one SCO can carry the same Finished Good several
    times for different orders, so a line's own order is what tells them
    apart."""
    po_item_names = [i.purchase_order_item for i in sco.items if i.purchase_order_item]
    if not po_item_names:
        return {}
    so_by_po_item = dict(frappe.get_all(
        "Purchase Order Item", filters={"name": ("in", po_item_names)},
        fields=["name", "sales_order"], as_list=True,
    ))
    so_names = [s for s in set(so_by_po_item.values()) if s]
    customers = dict(frappe.get_all(
        "Sales Order", filters={"name": ("in", so_names)},
        fields=["name", "customer_name"], as_list=True,
    )) if so_names else {}
    result = {}
    for i in sco.items:
        so = so_by_po_item.get(i.purchase_order_item)
        result[i.name] = (so, customers.get(so))
    return result


def _qty_diff_html(expected, actual, precision=3):
    diff = flt(flt(actual, precision) - flt(expected, precision), precision)
    if diff < 0:
        return f'<b style="color:#b45309">{abs(diff)} less</b>'
    if diff > 0:
        return f'<b style="color:#1d4ed8">{diff} more</b>'
    return '<span style="color:#15803d">as expected</span>'


def _qty_comment_table(title, headers, rows):
    """A small HTML table for a PO timeline comment — a permanent record of
    exactly what was sent/received against what was expected."""
    esc = frappe.utils.escape_html
    head = "".join(f'<th style="text-align:left;padding:2px 8px;border-bottom:1px solid #ddd">{esc(h)}</th>' for h in headers)
    body = "".join(
        "<tr>" + "".join(f'<td style="padding:2px 8px">{c}</td>' for c in r) + "</tr>"
        for r in rows
    )
    return f"<b>{title}</b><table style='border-collapse:collapse;margin-top:4px'><tr>{head}</tr>{body}</table>"


@frappe.whitelist()
def get_pending_sco_items(sco_name):
    perc = frappe.get_single("Admin Settings").allow_over_collecting_of_fg or 0.0
    sco = frappe.get_doc("Subcontracting Order", sco_name)
    extra_collected = _get_extra_collected_qty_map(sco.purchase_order)
    line_orders = _sco_line_sales_orders(sco)

    items = []
    for item in sco.items:
        ordered_qty = flt(item.qty)
        # Effective received qty = normal SCR receipts (the DB field) + any
        # extra already collected via the Stock Entry side-channel, which
        # the DB field itself never reflects. See _get_extra_collected_qty_map.
        received_qty = flt(item.received_qty) + extra_collected.get(item.item_code, 0)
        allowed_max = ordered_qty * (1 + perc / 100)
        if received_qty >= allowed_max:
            continue
        pending_qty = max(0, ordered_qty - received_qty)
        sales_order, customer_name = line_orders.get(item.name, (None, None))
        items.append({
            "name": item.name,
            "item_code": item.item_code,
            "item_name": item.item_name,
            "ordered_qty": ordered_qty,
            "received_qty": received_qty,
            "pending_qty": pending_qty,
            "bom": item.bom,
            "sales_order": sales_order,
            "customer_name": customer_name,
        })
    return {"items": items, "allow_over_fg_perc": perc}



# @frappe.whitelist()
# def create_receipt_documents(sco_name, items_to_receive):
#     items_to_receive = frappe.parse_json(items_to_receive)
#     sco = frappe.get_doc("Subcontracting Order", sco_name)
#     perc = frappe.get_single("Admin Settings").allow_over_collecting_of_fg or 0.0

#     po_name = sco.purchase_order

#     scr = make_subcontracting_receipt(sco_name)

#     final_items = []
#     extra_quantities = []
#     processed_ids = set()

#     def get_best_warehouse(item_wh=None):
#         wh = (
#             item_wh
#             or sco.set_warehouse
#             or frappe.db.get_single_value("Stock Settings", "default_warehouse")
#             or frappe.db.get_value("Company", sco.company, "default_warehouse")
#         )
#         if not wh:
#             frappe.throw(
#                 title="Warehouse Configuration Missing",
#                 msg=(
#                     "Target warehouse is mandatory for Material Receipt Stock Entry, but no warehouse was found.\n\n"
#                     "Please set a warehouse in **at least one** of these locations:\n"
#                     "• Stock Settings → Default Warehouse (recommended - global)\n"
#                     "• Company → Default Warehouse\n"
#                     "• Subcontracting Order header → Set Warehouse\n"
#                     "• Subcontracting Order Items table → Warehouse column\n\n"
#                     f"SCO: {sco_name} | Company: {sco.company}"
#                 )
#             )
#         return wh

#     # ── Normal items ──
#     for item_in_scr in scr.items:
#         matching = next((i for i in items_to_receive if i.get("name") == item_in_scr.subcontracting_order_item), None)
#         if matching:
#             qty_to_receive = flt(matching.get("qty_to_receive"))
#             processed_ids.add(matching.get("name"))
#             if qty_to_receive > 0:
#                 pending_qty = flt(item_in_scr.qty)
#                 ordered_qty = flt(frappe.db.get_value("Subcontracting Order Item", item_in_scr.subcontracting_order_item, "qty"))
#                 allowed_qty = pending_qty + (ordered_qty * perc / 100)

#                 if qty_to_receive > allowed_qty:
#                     frappe.throw(_("Quantity exceeds allowed limit for {0}").format(item_in_scr.item_name))

#                 normal_qty = min(qty_to_receive, pending_qty)
#                 extra_qty = qty_to_receive - normal_qty

#                 if normal_qty > 0:
#                     item_in_scr.qty = normal_qty
#                     final_items.append(item_in_scr)

#                 if extra_qty > 0:
#                     extra_quantities.append({
#                         "item_code": item_in_scr.item_code,
#                         "item_name": item_in_scr.item_name,
#                         "description": item_in_scr.description or item_in_scr.item_name,
#                         "qty": extra_qty,
#                         "stock_uom": item_in_scr.stock_uom,
#                         "conversion_factor": flt(item_in_scr.conversion_factor) or 1,
#                         "warehouse": get_best_warehouse(item_in_scr.warehouse)
#                     })

#     # ── Extra for pending=0 items ──
#     for user_item in items_to_receive:
#         child_id = user_item.get("name")
#         if child_id in processed_ids:
#             continue
#         qty_to_receive = flt(user_item.get("qty_to_receive"))
#         if qty_to_receive <= 0:
#             continue

#         sco_item = next((i for i in sco.items if i.name == child_id), None)
#         if not sco_item:
#             frappe.throw(_("Invalid item {0}").format(child_id))

#         ordered_qty = flt(sco_item.qty)
#         received_qty = flt(sco_item.received_qty)
#         pending_qty = max(0, ordered_qty - received_qty)
#         allowed_qty = pending_qty + (ordered_qty * perc / 100)

#         if qty_to_receive > allowed_qty:
#             frappe.throw(_("Quantity exceeds allowed limit for {0}").format(sco_item.item_name))

#         extra_quantities.append({
#             "item_code": sco_item.item_code,
#             "item_name": sco_item.item_name,
#             "description": sco_item.description or sco_item.item_name,
#             "qty": qty_to_receive,
#             "stock_uom": sco_item.stock_uom,
#             "conversion_factor": flt(sco_item.conversion_factor) or 1,
#             "warehouse": get_best_warehouse(sco_item.warehouse)
#         })

#     if not final_items and not extra_quantities:
#         frappe.throw(_("No valid quantities selected for receipt."))

#     scr_name = pr_name = se_name = None

#     if final_items:
#         scr.items = final_items
#         scr.insert(ignore_permissions=True)
#         scr.submit()
#         scr_name = scr.name

#         pr = make_purchase_receipt_from_scr(scr.name)
#         pr.insert(ignore_permissions=True)
#         pr.submit()
#         pr_name = pr.name

#     if extra_quantities:
#         se = frappe.new_doc("Stock Entry")
#         se.stock_entry_type = "Material Receipt"
#         se.company = sco.company
#         se.posting_date = frappe.utils.nowdate()
#         se.posting_time = frappe.utils.nowtime()
#         se.set_posting_time = 1

#         comment = f"Extra FG receipt for SCO {sco_name}\nPO: {po_name or 'N/A'}\nAllowed over: {perc}%\n\n"
#         for ex in extra_quantities:
#             comment += f"• {ex['item_name']}: {ex['qty']} {ex['stock_uom']} → {ex['warehouse']}\n"
#         se.add_comment("Comment", comment)

#         if po_name and "custom_extra_so_order_po_reference" in se.meta.get_valid_columns():
#             se.custom_extra_so_order_po_reference = po_name

#         for ex in extra_quantities:
#             se.append("items", {
#                 "item_code": ex["item_code"],
#                 "qty": ex["qty"],
#                 "uom": ex["stock_uom"],
#                 "stock_uom": ex["stock_uom"],
#                 "conversion_factor": ex["conversion_factor"],
#                 "t_warehouse": ex["warehouse"],
#                 "basic_rate": 0.0,
#                 "amount": 0.0,
#                 "is_scrap_item": 0,
#             })

#         se.insert(ignore_permissions=True)
#         se.submit()
#         se_name = se.name

#     if po_name:
#         po = frappe.get_doc("Purchase Order", po_name)
#         if pr_name:
#             po.add_comment("Comment", f"Created PR (normal): {pr_name}")
#         if se_name:
#             po.add_comment("Comment", f"Created Stock Entry (extra): {se_name}")

#     return {"scr_name": scr_name, "pr_name": pr_name, "se_name": se_name}
from frappe import _
from frappe.utils import flt
import math
import json

@frappe.whitelist()
def check_over_collection_limit(sco_name, items_to_receive_json):
    """
    Validates limits with rounding (No changes to logic here).
    """
    items_to_receive = frappe.parse_json(items_to_receive_json)
    
    settings = frappe.get_single("Admin Settings")
    perc = flt(getattr(settings, 'allow_over_collecting_of_fg', 0.0))
    
    sco = frappe.get_doc("Subcontracting Order", sco_name)
    extra_collected = _get_extra_collected_qty_map(sco.purchase_order)

    over_items = []
    blocked_items = []
    has_extra = False
    block_action = False

    for req in items_to_receive:
        child_name = req.get("name")
        requested_qty = flt(req.get("qty_to_receive"))

        sco_item = next((i for i in sco.items if i.name == child_name), None)
        if not sco_item: continue

        ordered_qty = flt(sco_item.qty)
        # Core received_qty (DB field, updated only by a submitted SCR) is
        # what determines whether THIS request is "normal" vs "extra" — it
        # must match get_qty_split's own boundary in create_receipt_documents.
        # The % cap itself, though, has to include extras already collected
        # via the Stock Entry side-channel (see _get_extra_collected_qty_map),
        # or repeated "extra" receipts can blow past the cap every round.
        received_qty = flt(sco_item.received_qty)
        total_received_qty = received_qty + extra_collected.get(sco_item.item_code, 0)

        # Rounding Logic: Ceiling
        exact_max = ordered_qty * (1 + (perc / 100.0))
        rounded_max = math.ceil(exact_max)

        max_allowed_remaining = max(0, rounded_max - total_received_qty)
        pending_qty = max(0, ordered_qty - received_qty)
        extra_qty = requested_qty - pending_qty

        # Validation
        if requested_qty > (max_allowed_remaining + 0.001):
            block_action = True
            blocked_items.append({
                "item": sco_item.item_name, "req": requested_qty, "max": max_allowed_remaining
            })

        if extra_qty > 0.001 and not block_action:
            has_extra = True
            over_items.append({
                "item_name": sco_item.item_name,
                "pending_qty": pending_qty, "requested_qty": requested_qty, "extra_qty": extra_qty
            })

    # Prepare Messages
    error_msg = ""
    if block_action:
        error_msg = f"<h5>Action Blocked</h5>Qty exceeds the {perc}% limit (rounded up)."

    confirm_msg = ""
    if has_extra and not block_action:
        confirm_msg = "<h5>Extra Production Detected</h5>"
        confirm_msg += f"Quantity exceeds pending order but is within {perc}% limit.<br><br>"
        confirm_msg += "<table class='table table-bordered table-sm'><thead><tr class='small'><th>Item</th><th>Pending</th><th>Receive</th><th>Extra</th></tr></thead><tbody>"
        for i in over_items:
            confirm_msg += (f"<tr><td>{i['item_name']}</td><td>{flt(i['pending_qty'], 2)}</td>"
                            f"<td>{flt(i['requested_qty'], 2)}</td><td class='text-danger'>+{flt(i['extra_qty'], 2)}</td></tr>")
        confirm_msg += "</tbody></table>"

    return {
        "block_action": block_action,
        "error_msg": error_msg,
        "has_extra": has_extra,
        "confirm_msg": confirm_msg,
        "allow_perc": perc
    }


def _comment_fg_received(po, sco, receive_log, scr_name, pr_name, se_name):
    """PO timeline record of finished goods received from the jobber vs
    what was still pending on each SCO line — less (line stays open) or more
    (over-collected, via the extra Stock Entry)."""
    if not receive_log:
        return
    esc = frappe.utils.escape_html
    line_orders = _sco_line_sales_orders(sco)
    rows = []
    for line, pending, qty_now in receive_log:
        so, customer = line_orders.get(line.name, (None, None))
        order = esc(so or "—") + (f" ({esc(customer)})" if customer else "")
        rows.append([
            esc(line.item_name or line.item_code), order, esc(line.bom or "—"),
            f"{flt(pending, 3)} {line.stock_uom or ''}", f"{flt(qty_now, 3)} {line.stock_uom or ''}",
            _qty_diff_html(pending, qty_now),
        ])
    docs = ", ".join(d for d in [scr_name, pr_name, se_name] if d)
    title = _("Finished goods received from jobber — {0}").format(sco.name) + (f" ({docs})" if docs else "")
    po.add_comment("Comment", _qty_comment_table(
        title, [_("Finished Good"), _("Sales Order"), _("BOM"), _("Pending"), _("Received"), _("Difference")], rows))


def _fix_scr_consumption_per_sco_row(scr):
    """Rebuild a saved (draft) Subcontracting Receipt's consumed raw materials
    per SCO line, for any Finished Good that sits on more than one line of
    its Subcontracting Order. Saves the SCR again if anything changed.

    ERPNext core (backflush "Material Transferred for Subcontract") pools
    transferred material per (raw material, Finished Good, SCO) — across ALL
    lines of that Finished Good, whatever their BOM — but divides by the qty
    to receive per (Finished Good, SCO, BOM). With the same Finished Good on
    several lines under different BOMs, the first line is charged the whole
    pool and the others get nothing; confirmed on SC-ORD-2026-00020 (3 Beige
    T Shirt lines, BOM-002/003/003): line 1 "consumed" all 991 Buttons sent
    for the three lines, against 280 sent for it, failing submit with
    "Consumed Qty 991.0 must be <= Available Qty For Consumption 280.0".

    Each affected receipt line instead consumes what was sent for ITS OWN SCO
    line (total_supplied_qty - consumed_qty on the SCO's supplied items for
    that line), pro rata to how much of that line's pending qty arrives now —
    all of it when the line is fully received. Lines of a Finished Good that
    appears only once are left exactly as ERPNext computed them.
    """
    if frappe.db.get_single_value(
        "Buying Settings", "backflush_raw_materials_of_subcontract_based_on"
    ) == "BOM":
        return

    sco_names = {it.subcontracting_order for it in scr.items if it.subcontracting_order}
    if not sco_names:
        return
    sco_lines = frappe.get_all(
        "Subcontracting Order Item",
        filters={"parent": ("in", list(sco_names))},
        fields=["name", "parent", "item_code", "qty", "received_qty"],
    )
    line_count = defaultdict(int)
    for l in sco_lines:
        line_count[(l.parent, l.item_code)] += 1
    sco_line_by_name = {l.name: l for l in sco_lines}

    affected = [
        it for it in scr.items
        if it.subcontracting_order_item in sco_line_by_name
        and line_count[(it.subcontracting_order, it.item_code)] > 1
    ]
    if not affected:
        return

    precision = frappe.get_precision("Subcontracting Receipt Supplied Item", "consumed_qty") or 3
    affected_names = {it.name for it in affected}
    scr.supplied_items = [s for s in scr.supplied_items if s.reference_name not in affected_names]

    for it in affected:
        line = sco_line_by_name[it.subcontracting_order_item]
        pending = flt(line.qty) - flt(line.received_qty)
        ratio = 1.0 if flt(it.qty) >= pending - 1e-9 or pending <= 0 else flt(it.qty) / pending

        for sup in frappe.get_all(
            "Subcontracting Order Supplied Item",
            filters={"parent": line.parent, "reference_name": line.name},
            fields=["rm_item_code", "stock_uom", "conversion_factor", "bom_detail_no",
                    "required_qty", "total_supplied_qty", "consumed_qty"],
            order_by="idx",
        ):
            available = flt(sup.total_supplied_qty) - flt(sup.consumed_qty)
            consumed = flt(available * ratio, precision)
            if consumed <= 0:
                continue
            item_name, description = frappe.db.get_value("Item", sup.rm_item_code, ["item_name", "description"])
            rm_obj = scr.append("supplied_items", {
                "main_item_code": it.item_code,
                "rm_item_code": sup.rm_item_code,
                "item_name": item_name,
                "description": description,
                "stock_uom": sup.stock_uom,
                "conversion_factor": flt(sup.conversion_factor) or 1,
                "bom_detail_no": sup.bom_detail_no,
                "reference_name": it.name,
                "subcontracting_order": line.parent,
                "required_qty": flt(flt(sup.required_qty) * flt(it.qty) / flt(line.qty), precision) if flt(line.qty) else 0,
                "consumed_qty": consumed,
            })
            scr.set_rate_for_supplied_items(rm_obj, it)

    for idx, row in enumerate(scr.supplied_items, start=1):
        row.idx = idx
    scr.save(ignore_permissions=True)


@frappe.whitelist()
def create_receipt_documents(sco_name, items_to_receive):
    items_to_receive = frappe.parse_json(items_to_receive)
    sco = frappe.get_doc("Subcontracting Order", sco_name)
    
    if not sco.purchase_order:
        frappe.throw(_("No Purchase Order linked to this SCO."))
        
    po_doc = frappe.get_doc("Purchase Order", sco.purchase_order)

    # Captured before any document is created (a submitted SCR changes each
    # line's received_qty) — the PO comment written at the end compares what
    # arrives now against what was still pending on each line.
    sco_lines_by_name = {i.name: i for i in sco.items}
    receive_log = []
    for req in items_to_receive:
        line = sco_lines_by_name.get(req.get("name"))
        qty_now = flt(req.get("qty_to_receive"))
        if line and qty_now > 0:
            receive_log.append((line, max(0, flt(line.qty) - flt(line.received_qty)), qty_now))

    # --- FIND SERVICE ITEM IN PO (To prevent Stock Error) ---
    # We prioritize Finding a Non-Stock item in the PO
    service_item_data = {}
    
    # 1. Try to find explicitly non-stock item in PO
    for pi in po_doc.items:
        is_stock = frappe.db.get_value("Item", pi.item_code, "is_stock_item")
        if not is_stock: 
            service_item_data = {
                "item_code": pi.item_code, "item_name": pi.item_name,
                "rate": pi.rate, "uom": pi.uom
            }
            break
            
    # 2. Fallback: Take first item if no service item found
    if not service_item_data and po_doc.items:
        pi = po_doc.items[0]
        service_item_data = {
            "item_code": pi.item_code, "item_name": pi.item_name,
            "rate": pi.rate, "uom": pi.uom
        }

    # Imports
    try:
        from erpnext.subcontracting.doctype.subcontracting_order.subcontracting_order import make_subcontracting_receipt
        from erpnext.subcontracting.doctype.subcontracting_receipt.subcontracting_receipt import make_purchase_receipt
    except ImportError:
        pass

    scr = make_subcontracting_receipt(sco_name)

    final_scr_items = []
    extra_items = []
    processed_guids = set()

    def get_qty_split(sco_line, total_q):
        pending = max(0, flt(sco_line.qty) - flt(sco_line.received_qty))
        if total_q <= pending: return total_q, 0.0
        return pending, (total_q - pending)

    # 1. PROCESS SCR ITEMS
    for item_in_scr in scr.items:
        match = next((i for i in items_to_receive if i.get("name") == item_in_scr.subcontracting_order_item), None)
        if match:
            processed_guids.add(match.get("name"))
            qty_input = flt(match.get("qty_to_receive"))
            sco_line = frappe.get_doc("Subcontracting Order Item", item_in_scr.subcontracting_order_item)
            
            norm_q, extra_q = get_qty_split(sco_line, qty_input)
            
            if norm_q > 0:
                item_in_scr.qty = norm_q
                final_scr_items.append(item_in_scr)
            
            if extra_q > 0:
                wh = (sco_line.warehouse or sco.set_warehouse or 
                      frappe.db.get_value("Company", sco.company, "default_warehouse"))
                
                extra_items.append({
                    "fg_item": sco_line.item_code,
                    "fg_name": sco_line.item_name,
                    "qty": extra_q,
                    "warehouse": wh,
                    "uom": sco_line.stock_uom,
                    "svc_code": service_item_data.get("item_code"),
                    "svc_rate": service_item_data.get("rate"),
                    "svc_uom": service_item_data.get("uom")
                })

    # 2. PROCESS PURELY EXTRA ITEMS
    for user_item in items_to_receive:
        if user_item.get("name") in processed_guids: continue
        qty = flt(user_item.get("qty_to_receive"))
        if qty <= 0: continue
        
        sco_line = next((i for i in sco.items if i.name == user_item.get("name")), None)
        if sco_line:
            wh = (sco_line.warehouse or sco.set_warehouse or 
                  frappe.db.get_value("Company", sco.company, "default_warehouse"))
            
            extra_items.append({
                "fg_item": sco_line.item_code,
                "fg_name": sco_line.item_name,
                "qty": qty,
                "warehouse": wh,
                "uom": sco_line.stock_uom,
                "svc_code": service_item_data.get("item_code"),
                "svc_rate": service_item_data.get("rate"),
                "svc_uom": service_item_data.get("uom")
            })

    # --- DOCUMENT GENERATION ---
    scr_name, pr_name, se_name = None, None, None
    pr = None

    # A. NORMAL FLOW — build (but don't submit yet) the PR off the SCR, so
    # any extra-qty service rows below land on this SAME Purchase Receipt
    # instead of a second one.
    if final_scr_items:
        scr.items = final_scr_items
        scr.save(ignore_permissions=True)
        _fix_scr_consumption_per_sco_row(scr)
        scr.submit()
        scr_name = scr.name

        pr = make_purchase_receipt_from_scr(scr.name)

    # B. EXTRA FLOW (over-collection beyond the SCO's ordered qty)
    if extra_items:
        # 1. STOCK ENTRY (Material Receipt) — always its own document: this
        # is what actually puts the extra physical FG into stock, and an SCR
        # can't be submitted for qty above what the SCO ordered.
        se = frappe.new_doc("Stock Entry")
        se.stock_entry_type = "Material Receipt"
        se.company = sco.company
        se.set_posting_time = 1

        # --- CUSTOM FIELDS SET HERE ---
        se.custom_extra_fg_collect_from_jobbers = 1
        se.custom_reference_id = sco.purchase_order
        from erp_dacsinc_custom import stock_entry_source
        stock_entry_source.stamp(se, stock_entry_source.SRC_SCO_EXTRA_FG)
        # ------------------------------

        for ex in extra_items:
            se.append("items", {
                "item_code": ex["fg_item"], # Real FG
                "qty": ex["qty"],
                "uom": ex["uom"],
                "t_warehouse": ex["warehouse"],
                "basic_rate": 0.0,
                "is_scrap_item": 0
            })
        se.insert(ignore_permissions=True)
        se.submit()
        se_name = se.name

        # 2. SERVICE CHARGE for the extra qty — appended onto the PR from
        # step A when one exists (only built fresh when this batch is
        # PURELY extra, i.e. there was no normal SCR portion at all), so a
        # mixed normal+extra receipt produces exactly ONE Purchase Receipt.
        # Each row's own description flags it as extra so it's visible on
        # the document itself, not only in a field that's easy to miss.
        if pr is None:
            pr = frappe.new_doc("Purchase Receipt")
            pr.supplier = sco.supplier
            pr.company = sco.company
            pr.currency = po_doc.currency
            pr.conversion_rate = po_doc.conversion_rate or 1
            pr.set_posting_time = 1
            pr.is_subcontracted = 1

        # --- CUSTOM FIELDS SET HERE ---
        pr.custom_extra_fg_collect_from_jobbers = 1
        pr.custom_reference_id = sco.purchase_order
        # ------------------------------

        extra_summary_lines = []
        for ex in extra_items:
            pr.append("items", {
                "item_code": ex["svc_code"], # Service/PO Item
                "qty": ex["qty"],
                "rate": ex["svc_rate"],
                "uom": ex["svc_uom"],
                "warehouse": "", # Non-stock ideally
                "description": f"⚠ EXTRA (over-collected beyond SCO qty) — {ex['fg_name']}: {flt(ex['qty'], 2)} {ex['uom']}"
            })
            extra_summary_lines.append(f"{ex['fg_name']}: +{flt(ex['qty'], 2)} {ex['uom']}")

    # Save + submit the single merged PR (normal rows, extra rows, or both),
    # then leave a comment spelling out exactly what was over-collected.
    if pr is not None:
        pr.save(ignore_permissions=True)
        pr.submit()
        pr_name = pr.name
        if extra_items:
            pr.add_comment(
                "Comment",
                "Includes extra qty received beyond SCO ordered qty (over-collection allowance):<br>"
                + "<br>".join(extra_summary_lines)
            )

    _comment_fg_received(po_doc, sco, receive_log, scr_name, pr_name, se_name)

    return {
        "scr_name": scr_name,
        "pr_name": pr_name,
        "se_name": se_name,
        "has_extra": bool(extra_items)
    }

# Mocking helper for function call, replace with standard frappe method
def make_subcontracting_receipt(sco_name):
    # This usually exists in erpnext.subcontracting.doctype.subcontracting_order.subcontracting_order
    from erpnext.subcontracting.doctype.subcontracting_order.subcontracting_order import make_subcontracting_receipt
    return make_subcontracting_receipt(sco_name)

def make_purchase_receipt_from_scr(scr_name):
    # This usually exists in erpnext.subcontracting.doctype.subcontracting_receipt.subcontracting_receipt
    from erpnext.subcontracting.doctype.subcontracting_receipt.subcontracting_receipt import make_purchase_receipt
    return make_purchase_receipt(scr_name)
# @frappe.whitelist()
# def check_over_collection_limit(sco_name, items_to_receive_json):
#     items_to_receive = frappe.parse_json(items_to_receive_json)
#     perc = frappe.get_single("Admin Settings").allow_over_collecting_of_fg or 0.0

#     sco = frappe.get_doc("Subcontracting Order", sco_name)
#     over_items = []
#     has_extra = False
#     is_over = False

#     for req in items_to_receive:
#         child_name = req.get("name")
#         requested_qty = flt(req.get("qty_to_receive"))

#         sco_item = next((i for i in sco.items if i.name == child_name), None)
#         if not sco_item:
#             continue

#         ordered_qty = flt(sco_item.qty)
#         received_qty = flt(sco_item.received_qty)
#         pending_qty = max(0, ordered_qty - received_qty)
#         max_allowed_total = ordered_qty * (1 + perc / 100)
#         max_allowed_remaining = max(0, max_allowed_total - received_qty)

#         extra_qty = requested_qty - pending_qty

#         if extra_qty > 0:
#             has_extra = True

#         if requested_qty > max_allowed_remaining:
#             is_over = True

#         if extra_qty > 0 or requested_qty > pending_qty:
#             over_items.append({
#                 "item_name": sco_item.item_name,
#                 "ordered_qty": ordered_qty,
#                 "received_qty": received_qty,
#                 "requested_qty": requested_qty,
#                 "max_allowed_qty": max_allowed_remaining,
#                 "pending_qty": pending_qty
#             })

#     return {
#         "has_extra": has_extra,
#         "is_over": is_over,
#         "allow_pct": perc,
#         "over_items": over_items
#     }

# def get_item_details_for_po(item_code):
#     if not item_code: return {}
#     details = frappe.db.get_value("Item", item_code, ["purchase_uom", "stock_uom", "description", "item_name"], as_dict=True)
#     if not details: return {}
#     uom = details.purchase_uom or details.stock_uom
#     factor = frappe.db.get_value("UOM Conversion Detail", {"parent": item_code, "uom": uom}, "conversion_factor") or 1.0
#     return {"uom": uom, "stock_uom": details.stock_uom, "description": details.description, "item_name": details.item_name, "conversion_factor": factor}



# import frappe
# from collections import defaultdict

# # -------------------------------------------------------------------------
# # 1. CREATE PICK LIST (Event: on_submit)
# # -------------------------------------------------------------------------
# @frappe.whitelist()
# def create_putaway_picklist(doc, method=None):
#     # Skip Subcontracting logic as per requirement (modify if needed)
#     if doc.is_subcontracted: 
#         return

#     try:
#         so_items_map = defaultdict(list)
        
#         # Loop over PR items to group them by Sales Order
#         for row in doc.items:
#             valid_qty = row.qty - (row.get("rejected_qty") or 0)
#             if valid_qty <= 0: continue
            
#             # Identify Link (new vs old naming convention)
#             po_item_link = row.get("purchase_order_item") or row.get("po_detail")
#             if not po_item_link: continue

#             # Fetch linked Sales Order details
#             po_data = frappe.db.get_value("Purchase Order Item", po_item_link, ["sales_order", "sales_order_item"], as_dict=True)
#             if not po_data or not po_data.sales_order: continue

#             so_items_map[po_data.sales_order].append({
#                 "item_code": row.item_code,
#                 "item_name": row.item_name,
#                 "warehouse": row.warehouse,
#                 "qty": valid_qty,
#                 "uom": row.uom,
#                 "stock_uom": row.stock_uom,
#                 "conversion_factor": row.conversion_factor or 1,
#                 "sales_order_item": po_data.sales_order_item,
#                 "serial_no": row.serial_no,
#                 "batch_no": row.batch_no
#             })

#         # Create Pick Lists
#         for so_name, items in so_items_map.items():
#             customer = frappe.db.get_value("Sales Order", so_name, "customer")
            
#             pl = frappe.new_doc("Pick List")
#             pl.company = doc.company
#             pl.purpose = "Delivery"
#             pl.customer = customer
            
#             # --- KEY CHANGE: Assign the Custom Link Field ---
#             pl.custom_purchase_receipt = doc.name 
            
#             # Set optional note for user reference
#             pl.custom_notes = f"Auto-created from PR: {doc.name}"
            
#             for i in items:
#                 pl.append("locations", {
#                     "item_code": i["item_code"],
#                     "item_name": i["item_name"],
#                     "warehouse": i["warehouse"],
#                     "qty": i["qty"],
#                     "uom": i["uom"],
#                     "stock_uom": i["stock_uom"],
#                     "stock_qty": i["qty"] * i["conversion_factor"],
#                     "conversion_factor": i["conversion_factor"],
#                     "sales_order": so_name,
#                     "sales_order_item": i["sales_order_item"],
#                     "serial_no": i["serial_no"],
#                     "batch_no": i["batch_no"]
#                 })
            
#             pl.insert(ignore_permissions=True)
#             frappe.msgprint(f"Pick List Created: <a href='/app/pick-list/{pl.name}'><b>{pl.name}</b></a>", indicator="green")

#     except Exception as e:
#         frappe.log_error(f"PL Creation Error: {str(e)}", "Pick List Automation")


# # -------------------------------------------------------------------------
# # 2. DELETE PICK LIST (Event: on_cancel)
# # -------------------------------------------------------------------------
# @frappe.whitelist()
# def delete_putaway_picklist(doc, method=None):
#     """
#     On Purchase Receipt Cancel:
#     - Finds linked Pick Lists via 'custom_purchase_receipt'.
#     - If Draft -> Deletes.
#     - If Submitted -> Cancels (un-reserves stock), then Deletes.
#     """
#     try:
#         # 1. Find all linked Pick Lists (Draft or Submitted)
#         # docstatus < 2 means getting Draft (0) and Submitted (1)
#         linked_pick_lists = frappe.db.get_all(
#             "Pick List",
#             filters={
#                 "custom_purchase_receipt": doc.name,
#                 "docstatus": ["<", 2] 
#             },
#             fields=["name", "docstatus"]
#         )

#         if not linked_pick_lists:
#             return

#         for pl_info in linked_pick_lists:
#             pl_doc = frappe.get_doc("Pick List", pl_info.name)

#             # A. If Submitted, Cancel it first to un-reserve items
#             if pl_info.docstatus == 1:
#                 pl_doc.cancel()
#                 # frappe.msgprint(f"Cancelled linked Pick List: {pl_info.name}")

#             # B. Now that it is Cancelled (or was Draft), Delete it
#             pl_doc.delete()

#         # Feedback to User
#         names = ", ".join([d.name for d in linked_pick_lists])
#         frappe.msgprint(
#             f"Auto-Cancelled and Deleted linked Pick List(s): <b>{names}</b>",
#             title="Cleanup Successful",
#             indicator="red"
#         )

#     except frappe.LinkExistsError:
#         # Standard error if Pick List is used in a Delivery Note
#         frappe.throw(
#             f"Cannot Cancel Purchase Receipt <b>{doc.name}</b> because the automated Pick List <b>{pl_doc.name}</b> "
#             "is already linked to a Delivery Note or another document. <br><br>"
#             "Please cancel the downstream document first."
#         )

#     except Exception as e:
#         frappe.log_error(f"PL Cancellation Error: {str(e)}", "Pick List Automation")
#         frappe.throw(f"Could not auto-cancel linked Pick List. Error: {str(e)}")






@frappe.whitelist()
def create_putaway_picklist(doc, method=None):
    from collections import defaultdict

    so_items_map = defaultdict(list)
    # Tracks how much of each Sales Order Item's own remaining requirement
    # this run has already allocated to a Pick List row — needed because a
    # single Purchase Receipt can carry more than one row against the same
    # PO/SO item (e.g. batch- or serial-split receiving), and each row's
    # "how much is still needed" check would otherwise be computed against
    # the same not-yet-saved picked_qty and double-allocate.
    allocated_so_far = defaultdict(float)
    leftover_notes = []
    bulk_cache = {}   # sales_order -> is it a bulk / make-to-stock order (skip the putaway Pick List)

    try:
        for row in doc.items:
            # 1. Basic Validation
            valid_qty = row.qty - (row.get("rejected_qty") or 0)
            if valid_qty <= 0:
                continue

            # 2. Detect linked PO Item
            po_item_link = row.get("purchase_order_item") or row.get("po_detail")
            if not po_item_link:
                continue

            # 3. Get PO Data
            # We try to get sales_order_item here, but sometimes it is None in the DB
            po_data = frappe.db.get_value(
                "Purchase Order Item",
                po_item_link,
                ["fg_item", "item_code", "sales_order", "sales_order_item"],
                as_dict=True,
            )

            if not po_data or not po_data.sales_order:
                continue

            # Bulk / make-to-stock order (customer custom_is_bulk_production): produced into stock, never picked —
            # don't create a putaway Pick List for its received goods. Its stock is moved via Transfer Stock.
            _so = po_data.sales_order
            if _so not in bulk_cache:
                bulk_cache[_so] = bool(frappe.db.get_value("Sales Order", _so, "custom_is_bulk_order"))
            if bulk_cache[_so]:
                continue

            # 4. Determine correct Item Code (Subcontracting vs Normal)
            if doc.is_subcontracted:
                # Use FG Item logic
                final_item_code = po_data.fg_item
                if not final_item_code:
                    continue
                final_item_name = frappe.db.get_value("Item", final_item_code, "item_name")
            else:
                final_item_code = row.item_code
                final_item_name = row.item_name

            # -----------------------------------------------------------
            # CRITICAL FIX: Find the Sales Order Row ID (sales_order_item)
            # -----------------------------------------------------------
            so_item_id = po_data.sales_order_item

            # If the PO doesn't have the link, we must find it manually in the SO
            if not so_item_id:
                # ...but NOT when what arrived is raw material. A raw-material
                # purchase carries the Sales Order it is for while leaving
                # sales_order_item empty (that field points at a SOLD line,
                # and raw material is not one) — so this fallback would match
                # it to a sold line purely on item code and auto-create a
                # Pick List to DELIVER material that was bought to be
                # consumed by a BOM. Confirmed live: a label received through
                # an RM MR -> PO -> PR chain produced a draft Pick List
                # against the Sales Order that was supposed to consume it.
                #
                # An explicit sales_order_item above is always trusted, so an
                # item that is genuinely both sold AND used as raw material on
                # the same order still gets its Pick List when the purchase
                # actually named the sold line.
                if frappe.db.sql("""
                    SELECT 1 FROM `tabSales Order Item` soi
                    JOIN `tabBOM Item` bi ON bi.parent = soi.bom_no
                    WHERE soi.parent = %s AND bi.item_code = %s
                      AND IFNULL(soi.bom_no, '') != ''
                    LIMIT 1
                """, (po_data.sales_order, final_item_code)):
                    continue

                so_item_id = frappe.db.get_value(
                    "Sales Order Item",
                    {
                        "parent": po_data.sales_order,
                        "item_code": final_item_code
                    },
                    "name"
                )

            # If we still don't have a link, we can't create a valid Pick List item
            if not so_item_id:
                frappe.log_error(f"Skipping Item {final_item_code}: Linked Sales Order Item not found in {po_data.sales_order}")
                continue

            # -----------------------------------------------------------
            # Cap to what the Sales Order actually still needs — a PO/PR
            # raised for more than the SO requires (over-ordered batch
            # size, supplier MOQ, etc.) must not force all of it onto this
            # order's Pick List. picked_qty never drops back down once a
            # Delivery Note ships those units (same lesson as
            # _compute_stage_info's ready-to-deliver gate), so the correct
            # "still open" quantity is qty minus whichever of
            # delivered_qty / picked_qty already accounts for more of it.
            #
            # Sales Order Item.picked_qty itself only updates once a Pick
            # List is SUBMITTED — so two separate Purchase Receipts, each
            # arriving before the other's auto-created Pick List gets
            # submitted, would both read picked_qty as whatever it was
            # before either draft existed and both conclude the full
            # remaining qty is still needed, each creating their own
            # Pick List for it (two 300s auto-created for one 500 line,
            # confirmed live). Querying Pick List Item directly for BOTH
            # draft and submitted reservations against this exact SO line
            # closes that gap — a still-draft Pick List from a moment ago
            # is just as real a reservation as a submitted one for this
            # purpose, even though it hasn't bumped picked_qty yet.
            # -----------------------------------------------------------
            so_item = frappe.db.get_value(
                "Sales Order Item", so_item_id,
                ["qty", "delivered_qty", "picked_qty"], as_dict=True
            )
            # A DRAFT Pick List Item's own picked_qty is still 0 at this
            # point — ERPNext only fills it in (from stock_qty, if the user
            # hasn't set it) as part of SUBMIT (Pick List.validate_picked_items),
            # never on plain insert. Summing picked_qty alone would read
            # every still-draft Pick List this same hook already created as
            # "reserving nothing" and happily create another one on top of
            # it — exactly the two-300s-for-one-500-line bug this whole
            # block exists to prevent. qty is what's actually populated at
            # creation time, so use that for a still-draft row; a submitted
            # row's picked_qty is the authoritative final amount (which can
            # be LESS than qty if a user reduced it before submitting).
            existing_pick_reservation = flt(frappe.db.sql("""
                SELECT SUM(CASE WHEN pl.docstatus = 1 THEN pli.picked_qty ELSE pli.qty END)
                FROM `tabPick List Item` pli
                JOIN `tabPick List` pl ON pl.name = pli.parent
                WHERE pli.sales_order_item = %(so_item_id)s AND pl.docstatus IN (0, 1)
            """, {"so_item_id": so_item_id})[0][0])
            already_covered = max(
                flt(so_item.delivered_qty),
                min(flt(so_item.qty), max(flt(so_item.picked_qty), existing_pick_reservation)),
            )
            remaining_needed = max(0, flt(so_item.qty) - already_covered - allocated_so_far[so_item_id])
            alloc_qty = min(valid_qty, remaining_needed)

            if alloc_qty <= 0:
                leftover_notes.append(
                    f"{final_item_code}: {valid_qty} received but {po_data.sales_order} "
                    f"already has its full requirement covered — none allocated, stock left available"
                )
                continue

            allocated_so_far[so_item_id] += alloc_qty
            if alloc_qty < valid_qty:
                leftover_notes.append(
                    f"{final_item_code}: {alloc_qty} of {valid_qty} received allocated to "
                    f"{po_data.sales_order} (its full remaining need); {valid_qty - alloc_qty} left in stock, unallocated"
                )

            # 5. Add to Map
            so_items_map[po_data.sales_order].append({
                "item_code": final_item_code,
                "item_name": final_item_name,
                "warehouse": row.warehouse,
                "qty": alloc_qty,
                "uom": row.uom,
                "stock_uom": row.stock_uom,
                "conversion_factor": row.conversion_factor or 1,
                "sales_order_item": so_item_id, # <--- This is the variable that fixes the DN issue
                "serial_no": row.serial_no,
                "batch_no": row.batch_no
            })

        # -----------------------------------------------------------
        # BUILD PICK LISTS (Draft Mode)
        # -----------------------------------------------------------
        for so_name, items in so_items_map.items():
            customer = frappe.db.get_value("Sales Order", so_name, "customer")
            
            for i in items:
                pl = frappe.new_doc("Pick List")
                pl.company = doc.company
                pl.purpose = "Delivery"
                pl.customer = customer
                pl.parent_warehouse = doc.set_warehouse
                pl.custom_purchase_receipt = doc.name
                pl.custom_notes = f"Created from PR {doc.name}"

                pl.append("locations", {
                    "item_code": i["item_code"],
                    "item_name": i["item_name"],
                    "warehouse": i["warehouse"],
                    "qty": i["qty"],
                    "uom": i["uom"],
                    "stock_uom": i["stock_uom"],
                    "stock_qty": i["qty"] * i["conversion_factor"],
                    "conversion_factor": i["conversion_factor"],
                    "sales_order": so_name,
                    "sales_order_item": i["sales_order_item"], # Ensure this is populated
                    "serial_no": i["serial_no"],
                    "batch_no": i["batch_no"]
                })

                # Save as Draft (No Submit)
                pl.insert(ignore_permissions=True)
                
                frappe.msgprint(
                    f"Pick List Created (Draft): <a href='/app/pick-list/{pl.name}'><b>{pl.name}</b></a> for item {i['item_code']}",
                    indicator="green"
                )

        # Surface any over-received balance explicitly — otherwise the
        # difference between "received" and "allocated to this SO" is
        # silent, and the very complaint this cap exists to fix (a PO/PR
        # for more than the Sales Order needs quietly turning into an
        # over-sized Pick List) would just become a quieter, unexplained
        # under-allocation instead.
        if leftover_notes:
            frappe.msgprint(
                "<br>".join(leftover_notes),
                title="Purchase Receipt Qty Not Fully Allocated",
                indicator="orange"
            )

    except Exception as e:
        frappe.log_error(f"PL Creation Error: {str(e)}", "Pick List Automation")

# -------------------------------------------------------------------------
# 2. DELETE PICK LIST (Event: on_cancel)
# -------------------------------------------------------------------------
# No changes needed here, keeping logic consistent
@frappe.whitelist()
def delete_putaway_picklist(doc, method=None):
    """
    Cleans up ONLY the still-draft putaway Pick List(s) this Purchase Receipt
    auto-created (see create_putaway_picklist) when it's cancelled — a draft
    nobody has acted on yet is a dead artifact once its source receipt is
    undone, so deleting it outright is safe.

    A putaway Pick List that has already been SUBMITTED is deliberately left
    untouched here. create_putaway_picklist always stamps sales_order /
    sales_order_item on its location rows, so a submitted one is not just an
    internal artifact of this Purchase Receipt — it is also a real, completed
    delivery Pick List for that Sales Order. Frappe's own "Cancel All
    Documents" dialog already lists it as a document linked to that Sales
    Order and will cancel it correctly, in its own right order, as part of
    that same cascade. This function used to cancel-then-delete it here too,
    which raced against that cascade: cancelling this Purchase Receipt (one
    step in "Cancel All") deleted the Pick List out from under Frappe's own
    later, separately-queued step to cancel that same Pick List — producing
    a confusing "Pick List ... not found" 404 instead of a clean cancel.
    """
    try:
        linked_pick_lists = frappe.db.get_all(
            "Pick List",
            filters={
                "custom_purchase_receipt": doc.name,
                "docstatus": 0,
            },
            fields=["name"]
        )

        if not linked_pick_lists:
            return

        for pl_info in linked_pick_lists:
            frappe.get_doc("Pick List", pl_info.name).delete()

        names = ", ".join([d.name for d in linked_pick_lists])
        frappe.msgprint(
            f"Deleted unused draft Pick List(s): <b>{names}</b>",
            title="Cleanup Successful",
            indicator="orange"
        )

    except Exception as e:
        frappe.log_error(f"PL Cleanup Error: {str(e)}", "Pick List Automation")
        frappe.throw(f"Could not clean up an automated draft Pick List. Error: {str(e)}")












####Purchase Invoice####
# import frappe

# @frappe.whitelist()
# def get_pending_pr_items(supplier):
#     if not supplier:
#         return []

#     # FIX: We Calculate Billed Qty dynamically by joining 'tabPurchase Invoice Item'
#     # We look for Purchase Invoice Items that point to this PR Detail (pr_detail)
#     # and are submitted (docstatus=1).
    
#     sql_query = """
#         SELECT 
#             pr.name as pr_name, 
#             pr.posting_date,
#             pri.name as pr_detail, 
#             pri.item_code, 
#             pri.item_name, 
#             pri.uom,
#             pri.rate, 
#             pri.qty as order_qty, 
#             pri.received_qty, 
            
#             -- Calculate Total Billed Qty from linked Invoice Items
#             IFNULL(SUM(pii.qty), 0) as billed_qty,
            
#             -- Calculate Pending
#             (pri.received_qty - IFNULL(SUM(pii.qty), 0)) as pending_qty,
            
#             pri.amount,
#             pri.cost_center,
#             pri.expense_account
#         FROM 
#             `tabPurchase Receipt` pr
#         JOIN 
#             `tabPurchase Receipt Item` pri ON pri.parent = pr.name
        
#         -- LEFT JOIN to find linked Invoice Items
#         LEFT JOIN
#             `tabPurchase Invoice Item` pii ON pii.pr_detail = pri.name AND pii.docstatus = 1
            
#         WHERE 
#             pr.supplier = %s 
#             AND pr.docstatus = 1 
#             AND pr.status != 'Closed'
#             AND pr.status != 'Completed'
            
#         GROUP BY
#             pri.name
            
#         HAVING 
#             pending_qty > 0
            
#         ORDER BY 
#             pr.posting_date DESC
#     """
    
#     data = frappe.db.sql(sql_query, (supplier,), as_dict=True)
#     return data 





# ############# embroidery work order #############
# @frappe.whitelist()
# def create_embroidery_work_order(po_name, sco_name, items_to_send, notes="", supplier=None, stage="Pre-Receipt"):
#     """
#     Creates an Embroidery Work Order and sets its stage (Pre/Post-Receipt).
#     """
#     import json
#     items = json.loads(items_to_send)
#     po_doc = frappe.get_doc("Purchase Order", po_name)

#     ewo = frappe.new_doc("Embroidery Work Order")
#     ewo.purchase_order = po_name
#     ewo.subcontracting_order = sco_name
#     ewo.supplier = supplier if supplier else po_doc.supplier
#     ewo.date = nowdate()
#     ewo.notes = notes
#     ewo.stage = stage  # <-- SET THE STAGE HERE

#     for item_data in items:
#         ewo.append("items", {
#             "item_code": item_data.get("item_code"),
#             "item_name": item_data.get("item_name"),
#             "ordered_qty": item_data.get("qty_to_send"),
#             "received_qty": 0,
#             "pending_qty": item_data.get("qty_to_send")
#         })

#     ewo.insert(ignore_permissions=True)
#     ewo.submit()
#     return ewo.name



# import frappe
# from frappe.utils import cint

# @frappe.whitelist()
# def get_pending_pr_items(supplier, is_subcontracted=0):
#     if not supplier:
#         return []

#     # Ensure we have an integer 0 or 1 for the SQL query
#     is_subcontracted_val = cint(is_subcontracted)
    
#     sql_query = """
#         SELECT 
#             pr.name as pr_name, 
#             pr.posting_date,
#             pr.is_subcontracted,
#             pri.name as pr_detail, 
#             pri.item_code, 
#             pri.item_name, 
#             pri.uom,
#             pri.rate, 
#             pri.received_qty, 
            
#             -- Calculate Total Billed Qty (using subquery for accuracy)
#             IFNULL((
#                 SELECT SUM(pii.qty) 
#                 FROM `tabPurchase Invoice Item` pii 
#                 WHERE pii.pr_detail = pri.name 
#                 AND pii.docstatus = 1
#             ), 0) as billed_qty,
            
#             -- Calculate Pending
#             (pri.received_qty - IFNULL((
#                 SELECT SUM(pii.qty) 
#                 FROM `tabPurchase Invoice Item` pii 
#                 WHERE pii.pr_detail = pri.name 
#                 AND pii.docstatus = 1
#             ), 0)) as pending_qty,
            
#             pri.cost_center,
#             pri.expense_account
#         FROM 
#             `tabPurchase Receipt` pr
#         JOIN 
#             `tabPurchase Receipt Item` pri ON pri.parent = pr.name
#         WHERE 
#             pr.supplier = %(supplier)s 
#             AND pr.docstatus = 1 
#             AND IFNULL(pr.is_subcontracted, 0) = %(is_subcontracted)s
#             AND pr.status NOT IN ('Closed', 'Completed')
#         HAVING 
#             pending_qty > 0.0001
#         ORDER BY 
#             pr.posting_date DESC
#     """
    
#     return frappe.db.sql(sql_query, {
#         "supplier": supplier,
#         "is_subcontracted": is_subcontracted_val
#     }, as_dict=True)














# import frappe
# from frappe.utils import cint

# @frappe.whitelist()
# def get_pending_pr_items(supplier, is_subcontracted=0):
#     if not supplier:
#         return []

#     is_subcontracted_val = cint(is_subcontracted)
    
#     sql_query = """
#         SELECT 
#             pr.name as pr_name, 
#             pr.posting_date,
#             pr.is_subcontracted,
#             pri.name as pr_detail, 
#             pri.item_code, 
#             pri.item_name, 
#             pri.uom,
#             pri.rate, 
#             pri.received_qty, 
            
#             -- Calculate Total Billed Qty (using subquery for accuracy)
#             IFNULL((
#                 SELECT SUM(pii.qty) 
#                 FROM `tabPurchase Invoice Item` pii 
#                 WHERE pii.pr_detail = pri.name 
#                 AND pii.docstatus = 1
#             ), 0) as billed_qty,
            
#             -- Calculate Pending
#             (pri.received_qty - IFNULL((
#                 SELECT SUM(pii.qty) 
#                 FROM `tabPurchase Invoice Item` pii 
#                 WHERE pii.pr_detail = pri.name 
#                 AND pii.docstatus = 1
#             ), 0)) as pending_qty,
            
#             pri.cost_center,
#             pri.expense_account,
#             pr.supplier_warehouse, # Make sure this is still here
#             po_item.fg_item as finished_good_item_code, # Make sure this is still here
#             po_item.qty as po_item_qty, 
#             po_item.item_code as po_item_code 
#         FROM 
#             `tabPurchase Receipt` pr
#         JOIN 
#             `tabPurchase Receipt Item` pri ON pri.parent = pr.name
#         LEFT JOIN 
#             `tabPurchase Order Item` po_item ON po_item.name = pri.purchase_order_item
#         WHERE 
#             pr.supplier = %(supplier)s 
#             AND pr.docstatus = 1 
#             AND IFNULL(pr.is_subcontracted, 0) = %(is_subcontracted)s
#             AND pr.status NOT IN ('Closed', 'Completed')
#         HAVING 
#             pending_qty > 0.0001
#         ORDER BY 
#             pr.posting_date DESC
#     """
    
#     return frappe.db.sql(sql_query, {
#         "supplier": supplier,
#         "is_subcontracted": is_subcontracted_val
#     }, as_dict=True)




import frappe
from frappe.utils import flt, cint

@frappe.whitelist()
def get_pending_pr_items(supplier, is_subcontracted=0):
    if not supplier:
        return []

    # 1. Fetch pending PR Items with Finished Good info from PO
    data = frappe.db.sql("""
        SELECT 
            pr.name as pr_name, 
            pr.posting_date,
            pri.name as pr_detail, 
            pri.item_code, 
            pri.item_name, 
            pri.uom,
            pri.rate, 
            pri.received_qty as total_pr_qty, 
            pri.cost_center,
            pri.expense_account,
            po_item.fg_item as finished_good_item_code 
        FROM `tabPurchase Receipt` pr
        JOIN `tabPurchase Receipt Item` pri ON pri.parent = pr.name
        LEFT JOIN `tabPurchase Order Item` po_item ON po_item.name = pri.purchase_order_item
        WHERE pr.supplier = %(supplier)s 
            AND pr.docstatus = 1 
            AND IFNULL(pr.is_subcontracted, 0) = %(is_subcontracted)s
            AND pr.status NOT IN ('Closed', 'Completed')
        ORDER BY pr.posting_date DESC
    """, {"supplier": supplier, "is_subcontracted": cint(is_subcontracted)}, as_dict=1)

    final_data = []
    for d in data:
        # 2. Trace Billing History per PR Item row
        history = frappe.db.sql("""
            SELECT pii.parent as inv_id, SUM(pii.qty) as billed_amt
            FROM `tabPurchase Invoice Item` pii
            JOIN `tabPurchase Invoice` pi ON pii.parent = pi.name
            WHERE pii.pr_detail = %s AND pi.docstatus = 1
            GROUP BY pii.parent
        """, (d.pr_detail), as_dict=1)

        total_billed = sum(flt(h.billed_amt) for h in history)
        pending = flt(d.total_pr_qty) - total_billed

        # 3. Only include if there is something left to bill
        if pending > 0.001:
            d['billed_qty'] = total_billed
            d['pending_qty'] = pending
            d['history_links'] = history # Array of {inv_id: '...', billed_amt: 0}
            final_data.append(d)

    return final_data


@frappe.whitelist()
def map_pr_items_for_invoice(rows):
    """Purchase Invoice "Get Items from PR" dialog: build the invoice lines for the chosen
    receipt lines with ERPNext's own Purchase Receipt → Purchase Invoice mapping
    (make_purchase_invoice), so UOM, conversion factor, rate, discount, warehouse, PO link
    and accounts come from the receipt exactly. The dialog used to set item_code on a blank
    row, and ERPNext's item fetch then overwrote the UOM in the background — "UOM must be
    equal to 'Meter'" on save.

    rows: [{"pr_detail": ..., "qty": ...}]. Returns {"items": [...rows to add, in that order],
    "header": {is_subcontracted, supplier_warehouse}} — the header values come from the same
    mapping, so a subcontract (SCO) receipt makes a subcontracted invoice with the receipt's
    supplier warehouse. A qty above what the receipt line still has to bill (after earlier
    invoices and returns) is refused, and normal and subcontract receipts can't be mixed.
    """
    import json
    from erpnext.stock.doctype.purchase_receipt.purchase_receipt import make_purchase_invoice

    rows = json.loads(rows) if isinstance(rows, str) else (rows or [])
    wanted = {}
    for r in rows:
        if r.get("pr_detail") and flt(r.get("qty")) > 0:
            wanted[r["pr_detail"]] = flt(r["qty"])
    if not wanted:
        return []

    by_pr = defaultdict(list)
    for d in frappe.get_all("Purchase Receipt Item", filters={"name": ["in", list(wanted)]},
                            fields=["name", "parent"]):
        by_pr[d.parent].append(d.name)

    skip = {"name", "parent", "parentfield", "parenttype", "idx", "doctype", "owner",
            "creation", "modified", "modified_by", "docstatus", "__islocal", "__unsaved"}
    mapped = {}
    header = {}
    kinds = set()
    for pr_name, details in by_pr.items():
        frappe.get_doc("Purchase Receipt", pr_name).check_permission("read")
        pi = make_purchase_invoice(pr_name)
        kinds.add(cint(pi.is_subcontracted))
        header.setdefault("is_subcontracted", cint(pi.is_subcontracted))
        if pi.get("supplier_warehouse") and not header.get("supplier_warehouse"):
            header["supplier_warehouse"] = pi.supplier_warehouse
        for item in pi.get("items"):
            if item.pr_detail not in details:
                continue
            qty = wanted[item.pr_detail]
            if qty - flt(item.qty) > 0.0001:
                frappe.throw(frappe._("{0} ({1}): only {2} {3} is left to bill on {4}.").format(
                    item.item_code, item.item_name, flt(item.qty), item.uom, pr_name))
            item.qty = qty
            item.received_qty = qty
            item.stock_qty = flt(qty * flt(item.conversion_factor or 1), item.precision("stock_qty"))
            item.amount = flt(qty * flt(item.rate), item.precision("amount"))
            mapped[item.pr_detail] = {k: v for k, v in item.as_dict().items() if k not in skip}

    if len(kinds) > 1:
        frappe.throw(frappe._("Normal and subcontract (job work) receipts can't be billed on the same invoice. "
                              "Select only one kind."))
    missing = [d for d in wanted if d not in mapped]
    if missing:
        frappe.throw(frappe._("Some selected receipt lines have nothing left to bill (already billed, returned or closed). "
                              "Refresh the list and select again."))
    return {"items": [mapped[r["pr_detail"]] for r in rows if r.get("pr_detail") in mapped],
            "header": header}


@frappe.whitelist()
def pending_pr_line_counts(supplier):
    """How many receipt lines are waiting to be billed for this supplier: normal and
    subcontract (job work). The PI dialog uses it to open on the kind that exists."""
    return {"normal": len(get_pending_pr_items(supplier, 0)),
            "subcontracted": len(get_pending_pr_items(supplier, 1))}




# @frappe.whitelist()
# def get_sco_status_for_po(purchase_order_name):
#     """
#     Determines status to toggle buttons on the PO.
#     - fg_received=False: Show Panel Job Buttons
#     - fg_received=True:  Show Full Piece Job Buttons
#     """
#     # Find linked Subcontracting Order (SCO)
#     sco_list = frappe.get_all("Subcontracting Order", filters={"purchase_order": purchase_order_name, "docstatus": 1}, fields=["name"])
    
#     if not sco_list:
#         return {"sco_exists": False}

#     sco_name = sco_list[0].name
#     sco_doc = frappe.get_doc("Subcontracting Order", sco_name)
    
#     # Analyze Items in SCO
#     items_pending = False      # Is there balance to receive from Main Jobber?
#     fg_received_total = 0      # Have we received ANY finished goods yet?
#     is_panel_job_open = False  # To lock "Receive" button if panel work is running

#     # Check for active panel jobs (prevents user from Receiving FG if active)
#     active_panel = frappe.db.count("Embroidery Work Order", {
#         "subcontracting_order": sco_name, 
#         "work_type": "Panel Job Work", 
#         "stage": ["in", ["Received from Jobber (Internal)", "Sent to Panel Jobber", "Received from Panel Jobber"]] 
#     })
#     if active_panel > 0:
#         is_panel_job_open = True

#     # Check Stock Levels on SCO
#     for item in sco_doc.items:
#         if item.received_qty < item.qty:
#             items_pending = True
#         fg_received_total += item.received_qty

#     return {
#         "sco_exists": True,
#         "sco_name": sco_name,
#         "items_pending": items_pending, 
#         "is_panel_job_open": is_panel_job_open,
#         "fg_received": fg_received_total > 0 # This determines the Button Switch
#     }




# @frappe.whitelist()
# def get_sco_status_for_po(purchase_order_name):
#     """
#     Checks status using 'panel_stage' field specifically.
#     """
#     # 1. Find SCO
#     sco_list = frappe.get_all("Subcontracting Order", filters={"purchase_order": purchase_order_name, "docstatus": 1}, fields=["name"])
#     if not sco_list:
#         return {"sco_exists": False}

#     sco_name = sco_list[0].name
#     sco_doc = frappe.get_doc("Subcontracting Order", sco_name)

#     # 2. Check Items Pending on SCO
#     items_pending = False
#     fg_received_total = 0
#     for item in sco_doc.items:
#         if item.received_qty < item.qty:
#             items_pending = True
#         fg_received_total += item.received_qty
#     # print("items_pending", items_pending)
#     # print("fg_received_total", fg_received_total)
#     # 3. Check Embroidery Work Orders using 'panel_stage'
#     # Fetching specifically the field 'panel_stage'
#     panel_jobs = frappe.get_all("Embroidery Work Order", 
#         filters={
#             "purchase_order": purchase_order_name, 
#             "work_type": "Panel Job Work",
#             "docstatus": 1
#         },
#         fields=["name", "panel_stage"] 
#     )

#     is_panel_job_open = False
#     has_closed_panel_job = False
    
#     # Exact text to match
#     closed_status = "Returned to Jobber (Closed)"
#     # Statuses that count as "Finished" (Job is not running)
#     ignore_statuses = [closed_status]

#     for job in panel_jobs:
#         current_stage = (job.get("panel_stage") or "").strip()

#         # Condition 1: Check if this specific job is the closed one
#         if current_stage == closed_status:
#             has_closed_panel_job = True

#         # Condition 2: Check if this job is currently "Open" / Running
#         # If it's NOT in our list of ignored/closed statuses, we assume it is open/running.
#         if current_stage not in ignore_statuses:
#             is_panel_job_open = True

#     return {
#         "sco_exists": True,
#         "sco_name": sco_name,
#         "items_pending": items_pending, 
#         "is_panel_job_open": is_panel_job_open,
#         "fg_received": fg_received_total > 0,
#         "has_closed_panel_job": has_closed_panel_job
#     }



@frappe.whitelist()
def get_sco_status_for_po(purchase_order_name):
    # A Purchase Order that was deleted (an Embroidery Work Order can still
    # point at it) is "missing", not a 404 on every render.
    if not purchase_order_name or not frappe.db.exists("Purchase Order", purchase_order_name):
        return {"missing": True, "sco_exists": False, "items_pending": False, "is_panel_job_open": False}
    po_doc = frappe.get_doc("Purchase Order", purchase_order_name)
    sco_name = frappe.db.get_value("Subcontracting Order", 
        {"purchase_order": purchase_order_name, "docstatus": 1}, "name")

    items_pending = False
    fg_received_total = 0

    if sco_name:
        sco_doc = frappe.get_doc("Subcontracting Order", sco_name)
        for item in sco_doc.items:
            if flt(item.received_qty) < flt(item.qty): items_pending = True
            fg_received_total += flt(item.received_qty)
    else:
        # For non-subcontracted orders (Direct)
        for item in po_doc.items:
            if flt(item.received_qty) < flt(item.qty): items_pending = True
            fg_received_total += flt(item.received_qty)

    # Embroidery Check
    panel_jobs = frappe.get_all("Embroidery Work Order", 
        filters={"purchase_order": purchase_order_name, "work_type": "Panel Job Work", "docstatus": 1},
        fields=["name", "panel_stage"] 
    )

    is_panel_job_open = False
    has_closed_panel_job = False
    closed_text = "Returned to Jobber (Closed)"

    for job in panel_jobs:
        if job.panel_stage == closed_text:
            has_closed_panel_job = True
        else:
            is_panel_job_open = True

    return {
        "sco_exists": sco_name is not None,
        "sco_name": sco_name,
        "items_pending": items_pending, 
        "is_panel_job_open": is_panel_job_open,
        "fg_received": fg_received_total > 0,
        "has_closed_panel_job": has_closed_panel_job
    }



# @frappe.whitelist()
# def get_panel_work_summary(sco_name):
#     # 1. Fetch Aggregated Ordered Qty (Grouping by Item Code)
#     sql = """
#         SELECT 
#             item_code, 
#             MIN(item_name) as item_name, 
#             SUM(qty) as ordered_qty 
#         FROM `tabSubcontracting Order Item` 
#         WHERE parent = %s 
#         GROUP BY item_code
#     """
#     all_sco_items = frappe.db.sql(sql, (sco_name), as_dict=1)
    
#     # 2. Fetch Work Orders
#     ewos = frappe.db.get_all("Embroidery Work Order", 
#         filters={"subcontracting_order": sco_name, "docstatus": ["!=", 2]}, 
#         fields=["name", "panel_stage", "date", "panel_jobber"],
#         order_by="creation desc"
#     )
    
#     # ... (Logic for separating active/closed remains the same)
    
#     active_ewo_names = []
#     closed_ewos = []
#     for e in ewos:
#         if e.panel_stage == 'Returned to Jobber (Closed)':
#             closed_ewos.append(e.name)
#         else:
#             active_ewo_names.append(e.name)

#     # 3. Sum Quantities (Map Logic)
#     proc_map = {} 
#     qty_in_progress = {}
#     qty_completed = {}

#     if ewos:
#         all_ewo_items = frappe.db.get_all("Embroidery Work Order Item", 
#             filters={"parent": ["in", [x.name for x in ewos]]}, 
#             fields=["parent", "item_code", "ordered_qty", "received_qty", "item_name"]
#         )
        
#         for i in all_ewo_items:
#             # Map for Active Table details
#             if i.parent not in proc_map: proc_map[i.parent] = []
#             proc_map[i.parent].append(i)

#             # Sum for Summary Table
#             if i.parent in closed_ewos:
#                 qty_completed[i.item_code] = qty_completed.get(i.item_code, 0) + i.ordered_qty
#             else:
#                 qty_in_progress[i.item_code] = qty_in_progress.get(i.item_code, 0) + i.ordered_qty

#     # 4. Final Processing
#     processed_items = []
#     for item in all_sco_items:
#         comp = qty_completed.get(item.item_code, 0)
#         prog = qty_in_progress.get(item.item_code, 0)
        
#         # Calculation for Total Collected so far (Active + Done)
#         total_collected = comp + prog
        
#         # Only cap display for cleanliness; pending math allows new creation logic if needed
#         item['completed_qty'] = comp
#         item['progress_qty'] = prog
#         item['collected_qty'] = total_collected 
#         # Calculate real pending based on TOTAL order vs TOTAL collected
#         item['pending_qty'] = max(0, item.ordered_qty - total_collected)
        
#         processed_items.append(item)

#     # 5. Generate Active Process List Details (Unchanged logic)
#     active_processes = []
#     for p in ewos:
#         if p.name in active_ewo_names: 
#             p_items = proc_map.get(p.name, [])
#             parts = []
#             for pi in p_items:
#                 sent = int(pi.ordered_qty)
#                 rec = int(pi.received_qty or 0)
                
#                 # Visual Logic
#                 status_color = "#e67e22" # Orange (Partial)
#                 status_label = f"Pending Recv ({rec})"
                
#                 if rec >= sent: 
#                     status_color = "#28a745" # Green
#                     status_label = f"<b>✔ All Recv ({rec})</b>"
#                 elif rec > 0:
#                     status_label = f"<b>Partial ({rec}/{sent})</b>"
#                 else:
#                     status_color = "#e74c3c" # Red
                
#                 # Clean visual item
#                 html = f"""<div style='border-left:3px solid {status_color}; padding-left:6px; margin-bottom:3px;'>
#                     <div style='font-weight:600;font-size:11px;color:#333;'>{pi.item_name}</div>
#                     <div style='font-size:10px;color:#666;'>Sent: {sent} | <span style='color:{status_color}'>{status_label}</span></div>
#                 </div>"""
#                 parts.append(html)
            
#             p['details_html'] = "".join(parts) if parts else "-"
#             active_processes.append(p)

#     return { "all_items": processed_items, "active_processes": active_processes }


# @frappe.whitelist()
# def get_panel_work_summary(po_name):
#     # 1. Determine Context (Check if an SCO exists for this PO)
#     sco_name = frappe.db.get_value("Subcontracting Order", 
#         {"purchase_order": po_name, "docstatus": 1}, "name")
    
#     # 2. Fetch Base Items (Where process begins)
#     # If Subcontracting Order exists, we follow its Finished Goods.
#     # Otherwise, we follow the items on the Purchase Order itself.
#     if sco_name:
#         sql = """
#             SELECT 
#                 item_code, 
#                 MIN(item_name) as item_name, 
#                 SUM(qty) as ordered_qty 
#             FROM `tabSubcontracting Order Item` 
#             WHERE parent = %s 
#             GROUP BY item_code
#         """
#         all_items = frappe.db.sql(sql, (sco_name), as_dict=1)
#     else:
#         sql = """
#             SELECT 
#                 item_code, 
#                 MIN(item_name) as item_name, 
#                 SUM(qty) as ordered_qty 
#             FROM `tabPurchase Order Item` 
#             WHERE parent = %s 
#             GROUP BY item_code
#         """
#         all_items = frappe.db.sql(sql, (po_name), as_dict=1)

#     # 3. Fetch all Work Orders linked to this Purchase Order (Works for both)
#     ewos = frappe.db.get_all("Embroidery Work Order", 
#         filters={"purchase_order": po_name, "work_type": "Panel Job Work", "docstatus": ["!=", 2]}, 
#         fields=["name", "panel_stage", "date", "panel_jobber"],
#         order_by="creation desc"
#     )
    
#     active_ewo_names = []
#     closed_ewo_names = []
#     for e in ewos:
#         if e.panel_stage == 'Returned to Jobber (Closed)':
#             closed_ewo_names.append(e.name)
#         else:
#             active_ewo_names.append(e.name)

#     # 4. Map Work Order progress to summary items
#     proc_map = {} 
#     qty_in_progress = {}
#     qty_completed = {}

#     if ewos:
#         # Get all child items for these Work Orders
#         all_ewo_items = frappe.db.get_all("Embroidery Work Order Item", 
#             filters={"parent": ["in", [x.name for x in ewos]]}, 
#             fields=["parent", "item_code", "ordered_qty", "received_qty", "item_name"]
#         )
        
#         for i in all_ewo_items:
#             # Table visualization mapping
#             if i.parent not in proc_map: proc_map[i.parent] = []
#             proc_map[i.parent].append(i)

#             # Calculation mapping
#             if i.parent in closed_ewo_names:
#                 qty_completed[i.item_code] = qty_completed.get(i.item_code, 0) + i.ordered_qty
#             else:
#                 qty_in_progress[i.item_code] = qty_in_progress.get(i.item_code, 0) + i.ordered_qty

#     # 5. Build final "Incoming/Summary" table
#     processed_items = []
#     for item in all_items:
#         comp = qty_completed.get(item.item_code, 0)
#         prog = qty_in_progress.get(item.item_code, 0)
#         total_collected = comp + prog
        
#         item['completed_qty'] = comp
#         item['progress_qty'] = prog
#         item['collected_qty'] = total_collected 
#         item['pending_qty'] = max(0, item.ordered_qty - total_collected)
#         processed_items.append(item)

#     # 6. Build final "Active Process" details for HTML
#     active_processes = []
#     for p in ewos:
#         if p.name in active_ewo_names: 
#             p_items = proc_map.get(p.name, [])
#             parts = []
#             for pi in p_items:
#                 sent = int(pi.ordered_qty)
#                 rec = int(pi.received_qty or 0)
                
#                 status_color = "#e67e22" if rec < sent else "#28a745"
#                 status_label = f"Partial ({rec}/{sent})" if 0 < rec < sent else (f"<b>✔ Recv ({rec})</b>" if rec >= sent else "Waiting")
                
#                 html = f"""<div style='border-left:3px solid {status_color}; padding-left:6px; margin-bottom:3px;'>
#                     <div style='font-weight:600;font-size:11px;'>{pi.item_name}</div>
#                     <div style='font-size:10px;color:#666;'>Qty: {sent} | <span style='color:{status_color}'>{status_label}</span></div>
#                 </div>"""
#                 parts.append(html)
            
#             p['details_html'] = "".join(parts) if parts else "-"
#             active_processes.append(p)

#     return { "all_items": processed_items, "active_processes": active_processes, "sco_name": sco_name }

@frappe.whitelist()
def get_panel_work_summary(po_name):
    # 1. Determine Context (Check if an SCO exists for this PO)
    sco_name = frappe.db.get_value("Subcontracting Order", 
        {"purchase_order": po_name, "docstatus": 1}, "name")
    
    # 2. Fetch Base Items (Where process begins)
    if sco_name:
        sql = """
            SELECT 
                item_code, 
                MIN(item_name) as item_name, 
                SUM(qty) as ordered_qty 
            FROM `tabSubcontracting Order Item` 
            WHERE parent = %s 
            GROUP BY item_code
        """
        all_items = frappe.db.sql(sql, (sco_name,), as_dict=1) # Fixed: sql parameters should be a tuple/list
    else:
        sql = """
            SELECT 
                item_code, 
                MIN(item_name) as item_name, 
                SUM(qty) as ordered_qty 
            FROM `tabPurchase Order Item` 
            WHERE parent = %s 
            GROUP BY item_code
        """
        all_items = frappe.db.sql(sql, (po_name,), as_dict=1) # Fixed: sql parameters should be a tuple/list

    # 3. Fetch all Work Orders linked to this Purchase Order
    ewos = frappe.db.get_all("Embroidery Work Order", 
        filters={"purchase_order": po_name, "work_type": "Panel Job Work", "docstatus": ["!=", 2]}, 
        fields=["name", "panel_stage", "date", "panel_jobber"],
        order_by="creation desc"
    )
    jobber_ids = list(set([e.panel_jobber for e in ewos if e.panel_jobber]))
    supplier_map = {}
    if jobber_ids:
        suppliers = frappe.get_all("Supplier", 
            filters={"name": ["in", jobber_ids]}, 
            fields=["name", "supplier_name"]
        )
        supplier_map = {s.name: s.supplier_name for s in suppliers}
    # --- ADDED: Fetch files/images associated with these EWOs ---
    ewo_names = [e.name for e in ewos]
    images_dict = {}
    if ewo_names:
        attachments = frappe.get_all("File", 
            filters={
                "attached_to_doctype": "Embroidery Work Order",
                "attached_to_name": ["in", ewo_names]
            }, 
            fields=["file_url", "attached_to_name"]
        )
        for f in attachments:
            if f.attached_to_name not in images_dict:
                images_dict[f.attached_to_name] = []
            images_dict[f.attached_to_name].append(f.file_url)
    # -------------------------------------------------------------
    
    active_ewo_names = []
    closed_ewo_names = []
    for e in ewos:
        e['panel_jobber_name'] = supplier_map.get(e.panel_jobber, e.panel_jobber)
        if e.panel_stage == 'Returned to Jobber (Closed)':
            closed_ewo_names.append(e.name)
        else:
            active_ewo_names.append(e.name)

    # 4. Map Work Order progress to summary items
    proc_map = {} 
    qty_in_progress = {}
    qty_completed = {}

    if ewos:
        # Get all child items for these Work Orders
        all_ewo_items = frappe.db.get_all("Embroidery Work Order Item", 
            filters={"parent": ["in", [x.name for x in ewos]]}, 
            fields=["parent", "item_code", "ordered_qty", "received_qty", "item_name"]
        )
        
        for i in all_ewo_items:
            # Table visualization mapping
            if i.parent not in proc_map: proc_map[i.parent] = []
            proc_map[i.parent].append(i)

            # Calculation mapping
            if i.parent in closed_ewo_names:
                qty_completed[i.item_code] = qty_completed.get(i.item_code, 0) + i.ordered_qty
            else:
                qty_in_progress[i.item_code] = qty_in_progress.get(i.item_code, 0) + i.ordered_qty

    from erp_dacsinc_custom.so_embroidery import allowed_qty, send_allowance_pct
    send_pct = send_allowance_pct()
    # 5. Build final "Incoming/Summary" table
    processed_items = []
    for item in all_items:
        comp = qty_completed.get(item.item_code, 0)
        prog = qty_in_progress.get(item.item_code, 0)
        total_collected = comp + prog
        
        item['completed_qty'] = comp
        item['progress_qty'] = prog
        item['collected_qty'] = total_collected 
        item['pending_qty'] = max(0, item.ordered_qty - total_collected)
        # up to ordered + Embroidery Send Allowance % may go in all (so_embroidery.allowed_qty)
        item['allowed_qty'] = allowed_qty(item.ordered_qty, send_pct)
        item['can_send'] = flt(max(0, item['allowed_qty'] - total_collected), 3)
        processed_items.append(item)

    # 6. Build final "Active Process" details for HTML
    active_processes = []
    for p in ewos:
        if p.name in active_ewo_names: 
            p['details_html'] = ewo_items_progress_html(proc_map.get(p.name, []))
            # --- ADDED: Attach images to each active process ---
            p['images'] = images_dict.get(p.name, [])
            # ----------------------------------------------------
            active_processes.append(p)

    return { "all_items": processed_items, "active_processes": active_processes, "sco_name": sco_name,
             "embroidery_send_allowance_percent": send_pct }



# @frappe.whitelist()
# def create_embroidery_work_order(po_name, sco_name, items_to_send, notes="", supplier=None, panel_jobber=None, type="Normal Embroidery", stage="Pre-Receipt"):
#     import json
#     items = json.loads(items_to_send)
#     po_doc = frappe.get_doc("Purchase Order", po_name)

#     ewo = frappe.new_doc("Embroidery Work Order")
#     ewo.purchase_order = po_name
#     ewo.subcontracting_order = sco_name
#     ewo.supplier = supplier if supplier else po_doc.supplier # Actual Jobber
#     ewo.date = frappe.utils.nowdate()
#     ewo.notes = notes
    
#     # 1. Save Work Type
#     if hasattr(ewo, 'work_type'):
#         ewo.work_type = type
    
#     if type == "Panel Job Work":
#         # 2. Save Panel Fields
#         if hasattr(ewo, 'panel_jobber'):
#              ewo.panel_jobber = panel_jobber
#         if hasattr(ewo, 'panel_stage'):
#              ewo.panel_stage = stage # Starts as "1. Received from Actual Jobber"
#     else:
#         # Normal flow
#         ewo.stage = stage

#     # Add Items
#     for item_data in items:
#         ewo.append("items", {
#             "item_code": item_data.get("item_code"),
#             "item_name": item_data.get("item_name"),
#             "ordered_qty": item_data.get("qty_to_send"),
#             "received_qty": 0,
#             "pending_qty": item_data.get("qty_to_send")
#         })

#     ewo.insert(ignore_permissions=True)
#     ewo.submit()
#     return ewo.name


import json

def _check_panel_send(po_name, items, notes=""):
    """A new Panel batch against the same figures as its prompt (get_panel_work_summary): ordered + Embroidery Send
    Allowance %, less what is already sent. The Purchase Order row is locked, so two people (or a double click)
    can't send the same qty twice. Returns the notes, with a line for what goes beyond the ordered qty."""
    from erp_dacsinc_custom.so_embroidery import over_send_note, send_allowance_pct, throw_over_send

    wanted = defaultdict(float)
    for i in items:
        wanted[i.get("item_code")] += flt(i.get("qty_to_send"))
    if not any(q > 0 for q in wanted.values()):
        frappe.throw(_("Enter a quantity greater than 0 for at least one item."))
    frappe.db.sql("SELECT name FROM `tabPurchase Order` WHERE name = %s FOR UPDATE", po_name)
    pct = send_allowance_pct()
    rows = {r.item_code: r for r in get_panel_work_summary(po_name)["all_items"]}
    for item_code, qty in wanted.items():
        r = rows.get(item_code)
        if not r:
            frappe.throw(_("Item {0} is not on {1}.").format(item_code, po_name))
        if qty > flt(r.can_send) + 0.001:
            throw_over_send(item_code, qty, r.can_send, r.ordered_qty, pct, r.collected_qty)
    return over_send_note(notes, [(ic, flt(rows[ic].collected_qty) + q, rows[ic].ordered_qty) for ic, q in wanted.items()], pct)


@frappe.whitelist()
def create_embroidery_work_order(po_name, sco_name, items_to_send, notes="", supplier=None, panel_jobber=None, type="Normal Embroidery", stage="Pre-Receipt", attachment_urls=None):
    items = json.loads(items_to_send)
    po_doc = frappe.get_doc("Purchase Order", po_name)
    if type == "Panel Job Work":
        notes = _check_panel_send(po_name, items, notes)

    ewo = frappe.new_doc("Embroidery Work Order")
    ewo.purchase_order = po_name
    ewo.subcontracting_order = sco_name
    ewo.supplier = supplier if supplier else po_doc.supplier
    ewo.date = frappe.utils.nowdate()
    ewo.notes = notes
    
    if hasattr(ewo, 'work_type'):
        ewo.work_type = type
    
    if type == "Panel Job Work":
        if hasattr(ewo, 'panel_jobber'):
             ewo.panel_jobber = panel_jobber
        if hasattr(ewo, 'panel_stage'):
             ewo.panel_stage = stage
    else:
        ewo.stage = stage

    for item_data in items:
        ewo.append("items", {
            "item_code": item_data.get("item_code"),
            "item_name": item_data.get("item_name"),
            "ordered_qty": item_data.get("qty_to_send"),
            "received_qty": 0,
            "pending_qty": item_data.get("qty_to_send")
        })

    ewo.insert(ignore_permissions=True)
    ewo.submit()

    # --- NEW: Process Multiple Attachments ---
    if attachment_urls:
        urls = json.loads(attachment_urls)
        for url in urls:
            if not url: continue
            
            # Linking the file in the database so it appears in the Sidebar
            file_names = frappe.get_all("File", filters={"file_url": url, "attached_to_name": None}, fields=["name"])
            
            # If the file exists and is not linked, link it
            # Otherwise, create a new reference to link a shared file
            if file_names:
                frappe.db.set_value("File", file_names[0].name, {
                    "attached_to_doctype": "Embroidery Work Order",
                    "attached_to_name": ewo.name,
                    "is_private": 0
                })
            else:
                # If the file record can't be found (rare), create a pointer to that URL
                frappe.get_doc({
                    "doctype": "File",
                    "file_url": url,
                    "attached_to_doctype": "Embroidery Work Order",
                    "attached_to_name": ewo.name,
                    "is_private": 0
                }).insert(ignore_permissions=True)

    return ewo.name
@frappe.whitelist()
def update_panel_process_stage(name, next_stage, notes="", panel_jobber=None):
    # Fetch doc
    doc = frappe.get_doc("Embroidery Work Order", name)
    
    # 1. Update the Stage
    doc.panel_stage = next_stage
    
    # 2. Update Panel Jobber if provided
    if panel_jobber and hasattr(doc, 'panel_jobber'):
        doc.panel_jobber = panel_jobber

    # 3. Append Notes (FIXED DATE FORMATTING)
    # Formats to: 05-12-2025 02:30 PM
    formatted_now = frappe.utils.format_datetime(frappe.utils.now(), "dd-MM-yyyy hh:mm a")
    
    # Clean string construction
    new_note = f"\n• {formatted_now}: Status changed to '{next_stage}'."
    if notes:
        new_note += f" Comment: {notes}"

    doc.notes = (doc.notes or "") + new_note
    
    doc.save(ignore_permissions=True)
    return True




@frappe.whitelist()
def get_pending_sco_items_for_embroidery(sco_name):
    sco = frappe.get_doc("Subcontracting Order", sco_name)
    pending_items = []
    for item in sco.items:
        # We need to find the pending qty for subcontracting
        pending_qty = item.qty - item.received_qty
        if pending_qty > 0.001:
            pending_items.append({
                "item_code": item.item_code,
                "item_name": item.item_name,
                "pending_qty": pending_qty,
                "sco_item_child_id": item.name # To link back if needed
            })
    return pending_items





@frappe.whitelist()
def receive_embroidery_items(ewo_name, items_to_receive):
    import json
    items = json.loads(items_to_receive)
    ewo = frappe.get_doc("Embroidery Work Order", ewo_name)

    for received_item in items:
        for ewo_item in ewo.items:
            if ewo_item.name == received_item.get("child_id"):
                new_received_qty = flt(ewo_item.received_qty) + flt(received_item.get("qty_to_receive"))
                ewo_item.received_qty = new_received_qty
                ewo_item.pending_qty = flt(ewo_item.ordered_qty) - new_received_qty
                break # Move to the next received item

    # The custom script on the doctype will handle status updates, but we can also do it here for safety
    total_ordered = sum(item.ordered_qty for item in ewo.items)
    total_received = sum(item.received_qty for item in ewo.items)
    ewo.per_received = (total_received / total_ordered) * 100 if total_ordered else 100
    if ewo.per_received >= 100:
        ewo.status = "Completed"
    elif ewo.per_received > 0:
        ewo.status = "Partially Received"
    
    ewo.save(ignore_permissions=True)
    return ewo.name

@frappe.whitelist()
def get_pending_ewo_items(ewo_name):
    ewo = frappe.get_doc("Embroidery Work Order", ewo_name)
    pending_items = []
    for item in ewo.items:
        if item.pending_qty > 0.001:
            pending_items.append({
                "child_id": item.name,
                "item_code": item.item_code,
                "item_name": item.item_name,
                "ordered_qty": item.ordered_qty,
                "previously_received_qty": item.received_qty, # NEW
                "pending_qty": item.pending_qty
            })
    return pending_items


@frappe.whitelist()
def get_received_sco_items_for_embroidery(sco_name):
    """
    Fetches items that have already been RECEIVED against a Subcontracting Order.
    This is used for creating a post-receipt Embroidery Work Order.
    """
    sco = frappe.get_doc("Subcontracting Order", sco_name)
    received_items = []
    for item in sco.items:
        # We only care about items that have a received quantity > 0
        if item.received_qty > 0:
            received_items.append({
                "item_code": item.item_code,
                "item_name": item.item_name,
                # The quantity available to send is the quantity that was received.
                "available_qty": item.received_qty 
            })
    return received_items





@frappe.whitelist()
def get_po_full_piece_summary(po_name):
    # 1. Identify Linked SCO
    sco = frappe.db.get_value("Subcontracting Order", {"purchase_order": po_name, "docstatus": 1}, "name")
    
    # 2. Get TOTAL Physically Received Goods from Manufacturer
    # We group by Item Code because multiple SCO receipts might exist
    sql_received = """
        SELECT item_code, MIN(item_name) as item_name, SUM(received_qty) as total_received
        FROM `tabSubcontracting Order Item`
        WHERE parent = %s
        GROUP BY item_code
        HAVING SUM(received_qty) > 0
    """
    fg_items = frappe.db.sql(sql_received, (sco), as_dict=1)

    # 3. Calculate usage (How many sent for Full Piece Job already?)
    # Strict Filter: work_type = "Full Piece Job Work"
    ewos = frappe.db.get_all("Embroidery Work Order", 
        filters={
            "purchase_order": po_name,
            "work_type": "Full Piece Job Work",
            "docstatus": ["!=", 2]
        },
        fields=["name", "full_piece_stage", "date", "full_piece_jobber"],
        order_by="creation desc"
    )

    used_map = {}
    proc_map = {} # For Detailed HTML mapping

    if ewos:
        # Sum up qty sent to Full Piece Jobbers
        ewo_items = frappe.db.get_all("Embroidery Work Order Item", 
            filters={"parent": ["in", [x.name for x in ewos]]},
            fields=["parent", "item_code", "ordered_qty", "received_qty", "item_name"]
        )
        
        for i in ewo_items:
            used_map[i.item_code] = used_map.get(i.item_code, 0) + i.ordered_qty
            
            # Organize active details
            if i.parent not in proc_map: proc_map[i.parent] = []
            proc_map[i.parent].append(i)

    # 4. Prepare "Pending" List (Inventory Logic)
    processed_items = []
    for item in fg_items:
        used = used_map.get(item.item_code, 0)
        
        # LOGIC:
        # Available for Full Piece = (Total Received from Manuf.) - (Already Sent for Full Piece)
        balance = max(0, item.total_received - used)
        
        item['sent_qty'] = used
        item['pending_qty'] = balance
        processed_items.append(item)

    # 5. HTML Details for Dashboard
    active_processes = []
    for p in ewos:
        p['details_html'] = ewo_items_progress_html(proc_map.get(p.name, []))
        active_processes.append(p)

    return { "all_items": processed_items, "active_processes": active_processes }






@frappe.whitelist()
def get_full_piece_summary(sco_name):
    """
    Calculates quantities for Full Piece Dashboard.
    Source: Finished Goods Received from SCO (via Purchase Receipt).
    Minus: Quantities already sent to Full Piece Jobber.
    """
    sco_doc = frappe.get_doc("Subcontracting Order", sco_name)
    summary_items = []

    # Get Active Full Piece Processes
    active_processes = frappe.get_all("Embroidery Work Order", 
        filters={
            "subcontracting_order": sco_name,
            "work_type": "Full Piece Job Work",
            "full_piece_stage": "Sent to Full Piece Jobber", # Only show active/sent ones in bottom list
            "docstatus": 1
        },
        fields=["name", "date", "full_piece_jobber", "full_piece_stage"],
        order_by="creation desc"
    )

    # Process items to check Stock Availability for Full Piece
    for item in sco_doc.items:
        # 1. Total Finished Good Qty Received from Main Jobber (Base Availability)
        total_received_from_po = item.received_qty 

        # 2. Calculate how many are already sent for Full Piece Work
        total_sent_full_piece = frappe.db.sql("""
            SELECT SUM(child.ordered_qty) 
            FROM `tabEmbroidery Work Order` par
            JOIN `tabEmbroidery Work Order Item` child ON child.parent = par.name
            WHERE par.subcontracting_order = %s 
            AND par.work_type = 'Full Piece Job Work'
            AND child.item_code = %s
            AND par.docstatus = 1
        """, (sco_name, item.item_code))[0][0] or 0
        
        balance_qty = total_received_from_po - total_sent_full_piece
        
        # We need this item logic if there is balance to send
        summary_items.append({
            "item_code": item.item_code,
            "item_name": item.item_name,
            "total_recvd_from_po": total_received_from_po,
            "already_sent_full_piece": total_sent_full_piece,
            "balance_pending": balance_qty if balance_qty > 0 else 0
        })

    # Add HTML details for active processes
    for proc in active_processes:
        items = frappe.get_all("Embroidery Work Order Item", filters={"parent": proc.name},
                               fields=["item_name", "ordered_qty", "received_qty"])
        proc["details_html"] = ewo_items_progress_html(items)

    return {
        "available_items": summary_items,
        "active_processes": active_processes
    }




@frappe.whitelist()
def update_full_piece_stage(name, next_stage, notes=""):
    """ Updates the Full Piece Stage to close it. """
    doc = frappe.get_doc("Embroidery Work Order", name)
    doc.full_piece_stage = next_stage
    doc.notes = notes
    doc.save(ignore_permissions=True)

@frappe.whitelist()
def create_full_piece_order(sco_name, items_data, supplier):
    """ Creates EWO for Full Piece """
    import json
    from frappe.utils import nowdate
    items = json.loads(items_data)
    
    # Fetch SCO to get PO link
    sco = frappe.db.get_value("Subcontracting Order", sco_name, "purchase_order")
    
    ewo = frappe.new_doc("Embroidery Work Order")
    ewo.subcontracting_order = sco_name
    ewo.purchase_order = sco # Optional based on your logic
    ewo.type = "Full Piece Job Work"
    ewo.full_piece_jobber = supplier
    ewo.full_piece_stage = "Sent to Full Piece Jobber" # Initial Step
    ewo.date = nowdate()
    
    for i in items:
        ewo.append("items", {
            "item_code": i['item_code'],
            "item_name": i['item_name'],
            "ordered_qty": i['qty'],
            "pending_qty": i['qty'], # Used for next step
        })
        
    ewo.insert(ignore_permissions=True)
    ewo.submit()




@frappe.whitelist()
def create_full_piece_receipt(ewo_name, items_data, notes=None):
    """ STEP 2: RECEIVE BACK """
    items = json.loads(items_data) # [{name: row_name, qty: received_qty}, ...]
    doc = frappe.get_doc("Embroidery Work Order", ewo_name)
    
    all_done = True

    # Full Piece jobbers may return a few extra — allow up to the Admin Settings "Full Piece Embroidery
    # Receive Allowance (%)" over what was sent (default 30%). Full Piece only.
    allow_pct = _embroidery_receive_allowance_pct()
    over_notes = []

    def _n(x):
        return "%g" % flt(x, 2)

    for input_row in items:
        # Match input to Child Table Row
        for row in doc.items:
            if row.name == input_row['name']:
                current_recv = flt(row.received_qty) + flt(input_row['qty'])

                # Validation — cap at sent + the Full Piece allowance %.
                max_allowed = flt(row.ordered_qty) * (1 + allow_pct / 100.0)
                if current_recv - max_allowed > 0.0005:
                    frappe.throw(_("Cannot receive {0} of {1}. Max is {2} — {3} sent + {4}% allowance.").format(
                        _n(current_recv), row.item_code, _n(max_allowed), _n(row.ordered_qty), _n(allow_pct)))
                if current_recv - flt(row.ordered_qty) > 0.0005:
                    over_notes.append("{0}: {1} received vs {2} sent".format(
                        row.item_code, _n(current_recv), _n(row.ordered_qty)))

                row.received_qty = current_recv
                row.pending_qty = max(0, flt(row.ordered_qty) - current_recv)

    # Check if doc is fully complete
    for row in doc.items:
        if row.pending_qty > 0.0:
            all_done = False

    if notes:   # added to what is there: the dispatch notes and the "sent over" line stay
        doc.notes = (doc.notes + "\n" if doc.notes else "") + notes
    if over_notes:
        doc.notes = (doc.notes or "") + "\n• Received over sent qty within the {0}% Full Piece allowance — {1}.".format(
            _n(allow_pct), "; ".join(over_notes))
    if all_done:
        doc.full_piece_stage = "Received from Full Piece Jobber" # Close it

    doc.save(ignore_permissions=True)

    # Releases whichever draft Pick List(s) this EWO's rows drew stock from
    # (see so_embroidery.py) — a no-op for a PO-linked EWO, whose rows carry
    # no such source.
    from erp_dacsinc_custom.so_embroidery import release_pick_list_holds
    release_pick_list_holds(doc)



import json
import frappe
from frappe.utils import nowdate, flt

# @frappe.whitelist()
# def create_full_piece_send(items_data, supplier, sco_name=None, po_name=None):
#     """
#     Creates an Embroidery Work Order for the Full Piece stage.
#     Handles both Subcontracted (via sco_name) and Direct POs (via po_name).
#     """
#     items = json.loads(items_data)
    
#     # 1. Resolve the target Purchase Order
#     # If po_name is passed directly from JS, use it. 
#     # Otherwise, try to find the linked PO from the SCO.
#     final_po_name = po_name
    
#     if not final_po_name and sco_name:
#         final_po_name = frappe.db.get_value("Subcontracting Order", sco_name, "purchase_order")
        
#     if not final_po_name:
#         frappe.throw("Reference Purchase Order not found. Cannot link Job Work.")

#     # 2. Initialize the Embroidery Work Order
#     ewo = frappe.new_doc("Embroidery Work Order")
#     ewo.subcontracting_order = sco_name # Will be None for Direct POs (OK)
#     ewo.purchase_order = final_po_name
#     ewo.work_type = "Full Piece Job Work"
#     ewo.full_piece_jobber = supplier
#     ewo.full_piece_stage = "Sent to Full Piece Jobber" 
#     ewo.date = nowdate()
    
#     # 3. Add Line Items
#     for i in items:
#         qty = flt(i.get('qty', 0))
#         ewo.append("items", {
#             "item_code": i.get('item_code'),
#             "item_name": i.get('item_name'),
#             "ordered_qty": qty,     # Qty currently sending to assembly
#             "received_qty": 0,      # Qty received back (initially 0)
#             "pending_qty": qty      # Remaining balance
#         })
    
#     # 4. Save and Submit
#     ewo.save(ignore_permissions=True)
#     ewo.submit()
    
#     return ewo.name

@frappe.whitelist()
def create_full_piece_send(items_data, supplier, sco_name=None, po_name=None, notes="", attachment_urls=None):
    items = json.loads(items_data)
    final_po_name = po_name if po_name else frappe.db.get_value("Subcontracting Order", sco_name, "purchase_order")
        
    if not final_po_name:
        frappe.throw("Purchase Order not found.")

    # A Sales Order line goes to Full Piece embroidery once, whether from
    # this PO or straight from the Sales Order's stock — see so_embroidery.
    # The PO row is locked so the same qty can't be sent twice at once.
    from erp_dacsinc_custom.so_embroidery import over_send_note, send_allowance_pct, validate_po_fp_send
    wanted = defaultdict(float)
    for i in items:
        wanted[i.get('item_code')] += flt(i.get('qty'))
    frappe.db.sql("SELECT name FROM `tabPurchase Order` WHERE name = %s FOR UPDATE", final_po_name)
    rows = validate_po_fp_send(final_po_name, wanted)
    notes = over_send_note(notes,
        [(ic, flt(rows[ic]["already_assigned"]) + q, rows[ic]["ordered_qty"]) for ic, q in wanted.items()], send_allowance_pct())

    ewo = frappe.new_doc("Embroidery Work Order")
    ewo.subcontracting_order = sco_name
    ewo.purchase_order = final_po_name
    ewo.work_type = "Full Piece Job Work"
    ewo.full_piece_jobber = supplier
    ewo.full_piece_stage = "Sent to Full Piece Jobber" 
    ewo.date = nowdate()
    ewo.notes = notes # Add if notes field exists in EWO
    
    for i in items:
        ewo.append("items", {
            "item_code": i.get('item_code'),
            "item_name": i.get('item_name'),
            "ordered_qty": flt(i.get('qty', 0)),
            "pending_qty": flt(i.get('qty', 0))
        })
    
    ewo.insert(ignore_permissions=True)
    ewo.submit()

    # --- Link Multiple Attachments ---
    if attachment_urls:
        urls = json.loads(attachment_urls)
        for url in urls:
            file_names = frappe.get_all("File", filters={"file_url": url, "attached_to_name": None}, fields=["name"])
            if file_names:
                frappe.db.set_value("File", file_names[0].name, {
                    "attached_to_doctype": "Embroidery Work Order",
                    "attached_to_name": ewo.name,
                    "is_private": 0
                })
            else:
                # Handle existing/reused file URLs
                frappe.get_doc({
                    "doctype": "File", "file_url": url,
                    "attached_to_doctype": "Embroidery Work Order",
                    "attached_to_name": ewo.name, "is_private": 0
                }).insert(ignore_permissions=True)
    
    return ewo.name
# @frappe.whitelist()
# def get_full_piece_dashboard_data(po_name):
#     """
#     Unified provider for Full Piece Dashboard. 
#     Source: SCO (if subcontracted) OR PO (if direct).
#     """
#     # 1. Identify context (Does a Subcontracting Order exist?)
#     sco_name = frappe.db.get_value("Subcontracting Order", 
#         {"purchase_order": po_name, "docstatus": 1}, "name")
    
#     # 2. GET ALL EMBROIDERY WORK ORDERS (Both types)
#     # Linked via purchase_order field to ensure we find everything for this specific PO
#     ewos = frappe.get_all("Embroidery Work Order", 
#         filters={"purchase_order": po_name, "docstatus": 1},
#         fields=["name", "date", "full_piece_jobber", "full_piece_stage", "work_type", "panel_stage"],
#         order_by="creation desc"
#     )

#     full_piece_processes = []
#     qty_assigned_to_fp = {}      # Track items already sent for Full Piece
#     qty_returned_from_panel = {} # Track items cleared from Panel work

#     if ewos:
#         # Optimized: Fetch all items for all EWOs in one query
#         ewo_items = frappe.get_all("Embroidery Work Order Item", 
#             filters={"parent": ["in", [e.name for e in ewos]]}, 
#             fields=["parent", "item_code", "item_name", "ordered_qty", "received_qty"]
#         )
        
#         # Build maps for calculation
#         for i in ewo_items:
#             parent_ewo = next((e for e in ewos if e.name == i.parent), None)
#             if not parent_ewo: continue

#             # Accumulate assigned qty for Full Piece phase
#             if parent_ewo.work_type == 'Full Piece Job Work':
#                 qty_assigned_to_fp[i.item_code] = qty_assigned_to_fp.get(i.item_code, 0) + i.ordered_qty
            
#             # Accumulate successful Panel returns (which makes them available for Full Piece)
#             if parent_ewo.work_type == 'Panel Job Work' and parent_ewo.panel_stage == 'Returned to Jobber (Closed)':
#                 qty_returned_from_panel[i.item_code] = qty_returned_from_panel.get(i.item_code, 0) + i.ordered_qty

#         # Generate History List for Part 2 of the Dashboard
#         for e in ewos:
#             if e.work_type == 'Full Piece Job Work':
#                 # Link line item HTML visualization
#                 item_details = [i for i in ewo_items if i.parent == e.name]
#                 html = "<div style='font-size:11px;'>"
#                 for idtl in item_details:
#                     bal = flt(idtl.ordered_qty) - flt(idtl.received_qty)
#                     color = "#28a745" if bal <= 0 else "#e67e22"
#                     status = "Finished" if bal <= 0 else f"Bal {int(bal)}"
#                     html += f"<div><b>{idtl.item_name}</b>: {int(idtl.ordered_qty)} sent | <span style='color:{color};'>{status}</span></div>"
#                 html += "</div>"
#                 e["details_html"] = html
#                 full_piece_processes.append(e)

#     # 3. GET SOURCE ITEMS (Fallback: SCO -> PO)
#     if sco_name:
#         # Subcontracting Logic
#         items_source = frappe.get_all("Subcontracting Order Item", 
#             filters={"parent": sco_name}, 
#             fields=["item_code", "item_name", "received_qty"])
#     else:
#         # Direct Purchase Order Logic
#         items_source = frappe.get_all("Purchase Order Item", 
#             filters={"parent": po_name}, 
#             fields=["item_code", "item_name", "received_qty"])

#     available_items = []
#     for item in items_source:
#         # Official Quantity Received at warehouse
#         official_received = flt(item.received_qty)
#         # Quantity physically cleared from Panel Work
#         panel_cleared = flt(qty_returned_from_panel.get(item.item_code, 0))
#         # Total already assigned to Full Piece jobbers
#         already_sent_to_fp = flt(qty_assigned_to_fp.get(item.item_code, 0))
        
#         # Rule: Items are ready for Full Piece if they are either:
#         # Officially Received OR Returned from Panels
#         available_in_hand = max(official_received, panel_cleared)
#         balance = available_in_hand - already_sent_to_fp
        
#         available_items.append({
#             "item_code": item.item_code,
#             "item_name": item.item_name,
#             "stock_in_factory": int(available_in_hand), # Show what we can use
#             "already_assigned": int(already_sent_to_fp),
#             "balance_avail": int(balance) if balance > 0 else 0
#         })

#     return {
#         "available_items": available_items,
#         "active_processes": full_piece_processes,
#         "sco_name": sco_name
#     }





# @frappe.whitelist()
# def get_full_piece_dashboard_data(po_name):
#     """
#     Data provider for Full Piece Dashboard. 
#     Allows direct POs to dispatch work based on 'Ordered Qty'.
#     """
#     po_doc = frappe.get_doc("Purchase Order", po_name)
#     sco_name = frappe.db.get_value("Subcontracting Order", 
#         {"purchase_order": po_name, "docstatus": 1}, "name")
    
#     # 1. GET ALL EMBROIDERY WORK ORDERS (Jobs)
#     ewos = frappe.get_all("Embroidery Work Order", 
#         filters={"purchase_order": po_name, "docstatus": 1},
#         fields=["name", "date", "full_piece_jobber", "full_piece_stage", "work_type", "panel_stage"],
#         order_by="creation desc"
#     )

#     full_piece_processes = []
#     qty_assigned_to_fp = {}      
#     qty_returned_from_panel = {} 

#     if ewos:
#         ewo_items = frappe.get_all("Embroidery Work Order Item", 
#             filters={"parent": ["in", [e.name for e in ewos]]}, 
#             fields=["parent", "item_code", "item_name", "ordered_qty", "received_qty"]
#         )
        
#         for i in ewo_items:
#             parent_ewo = next((e for e in ewos if e.name == i.parent), None)
#             if not parent_ewo: continue

#             if parent_ewo.work_type == 'Full Piece Job Work':
#                 qty_assigned_to_fp[i.item_code] = qty_assigned_to_fp.get(i.item_code, 0) + i.ordered_qty
            
#             if parent_ewo.work_type == 'Panel Job Work' and parent_ewo.panel_stage == 'Returned to Jobber (Closed)':
#                 qty_returned_from_panel[i.item_code] = qty_returned_from_panel.get(i.item_code, 0) + i.ordered_qty

#         for e in ewos:
#             if e.work_type == 'Full Piece Job Work':
#                 items = [i for i in ewo_items if i.parent == e.name]
#                 html = "<div style='font-size:11px;'>"
#                 for itm in items:
#                     bal = flt(itm.ordered_qty) - flt(itm.received_qty)
#                     clr = "#28a745" if bal <= 0 else "#e67e22"
#                     html += f"<div><b>{itm.item_name}</b>: {int(itm.ordered_qty)} | <span style='color:{clr}; font-weight:700;'>{ 'Done' if bal <=0 else f'Bal {int(bal)}'}</span></div>"
#                 html += "</div>"
#                 e["details_html"] = html
#                 full_piece_processes.append(e)

#     # 2. SOURCE ITEMS SELECTION
#     if sco_name:
#         items_source = frappe.get_all("Subcontracting Order Item", filters={"parent": sco_name}, fields=["item_code", "item_name", "received_qty", "qty"])
#     else:
#         items_source = frappe.get_all("Purchase Order Item", filters={"parent": po_name}, fields=["item_code", "item_name", "received_qty", "qty"])

#     available_items = []
#     for item in items_source:
#         already_sent_to_fp = flt(qty_assigned_to_fp.get(item.item_code, 0))
        
#         # --- LOGIC CORE ---
#         if po_doc.is_subcontracted == 0:
#             # DIRECT PO: New work. Everything ordered is "available" for Jobber
#             total_basis = flt(item.qty)
#         else:
#             # SUBCONTRACTED PO: Factory work. Must wait for Official Receipt or Panel Return
#             total_basis = max(flt(item.received_qty), flt(qty_returned_from_panel.get(item.item_code, 0)))

#         balance = total_basis - already_sent_to_fp
        
#         available_items.append({
#             "item_code": item.item_code,
#             "item_name": item.item_name,
#             "stock_in_factory": int(total_basis), 
#             "already_assigned": int(already_sent_to_fp),
#             "balance_avail": int(balance) if balance > 0 else 0
#         })

#     return {
#         "available_items": available_items,
#         "active_processes": full_piece_processes,
#         "sco_name": sco_name
#     }




def ewo_items_progress_html(items):
    """
    Item-wise "sent vs received" for the Panel / Full Piece job-work panels.

    Every one of those panels answers the same question — how much of each
    item went to the jobber and how much has actually come back — and each
    used to phrase it differently: one showed only the sent qty, another only
    a balance, another only the received qty once complete, so the same
    situation read three different ways depending on which panel you opened.
    This is the single rendering they all use now.

    `items` rows need item_name / ordered_qty / received_qty (the Embroidery
    Work Order Item fields).
    """
    parts = []
    for it in items or []:
        sent = flt(it.get("ordered_qty"))
        rec = flt(it.get("received_qty"))
        bal = max(0, sent - rec)
        extra = max(0, rec - sent)   # Panel jobbers may return extra panels (within the allowance)
        if bal <= 0 and sent > 0:
            color, state = "#28a745", "Complete"
        elif rec > 0:
            color, state = "#e67e22", f"Bal {flt(bal, 2):g}"
        else:
            color, state = "#6c757d", "Awaiting"
        extra_html = (f" <span style='color:#6f42c1;font-weight:700;'>(+{flt(extra, 2):g} extra)</span>"
                      if extra > 0.0005 else "")
        parts.append(
            f"<div style='border-left:3px solid {color}; padding-left:6px; margin-bottom:3px;'>"
            f"<div style='font-weight:600;font-size:11px;'>{frappe.utils.escape_html(it.get('item_name') or '')}</div>"
            f"<div style='font-size:10px;color:#666;'>"
            f"Sent {flt(sent, 2):g} &middot; Received <b style='color:{color};'>{flt(rec, 2):g}</b>{extra_html}"
            f" &middot; <span style='color:{color};font-weight:700;'>{state}</span>"
            f"</div></div>"
        )
    return "".join(parts) if parts else "-"


@frappe.whitelist()
def get_full_piece_dashboard_data(po_name):
    """
    Data provider for Full Piece Dashboard. 
    Allows direct POs to dispatch work based on 'Ordered Qty'.
    """
    po_doc = frappe.get_doc("Purchase Order", po_name)
    sco_name = frappe.db.get_value("Subcontracting Order", 
        {"purchase_order": po_name, "docstatus": 1}, "name")
    
    # 1. GET ALL EMBROIDERY WORK ORDERS (Jobs) linked to this PO
    ewos = frappe.get_all("Embroidery Work Order", 
        filters={"purchase_order": po_name, "docstatus": 1},
        fields=["name", "date", "full_piece_jobber", "full_piece_stage", "work_type", "panel_stage"],
        order_by="creation desc"
    )

    full_piece_processes = []
    qty_assigned_to_fp = {}      
    qty_returned_from_panel = {} 

    if ewos:
        jobber_ids = list(set(
            [e.full_piece_jobber for e in ewos if e.full_piece_jobber] + 
            [e.panel_jobber for e in ewos if e.panel_jobber]
        ))
        
        supplier_map = {}
        if jobber_ids:
            suppliers = frappe.get_all("Supplier", 
                filters={"name": ["in", jobber_ids]}, 
                fields=["name", "supplier_name"]
            )
            supplier_map = {s.name: s.supplier_name for s in suppliers}
        # --- NEW: Bulk Fetch File Attachments for these EWOs ---
        ewo_names = [e.name for e in ewos]
        attachments = frappe.get_all("File", 
            filters={
                "attached_to_doctype": "Embroidery Work Order",
                "attached_to_name": ["in", ewo_names],
                "is_folder": 0
            }, 
            fields=["attached_to_name", "file_url"]
        )
        
        # Map attachments to their parent EWO
        image_map = {}
        for f in attachments:
            if f.attached_to_name not in image_map:
                image_map[f.attached_to_name] = []
            image_map[f.attached_to_name].append(f.file_url)
        # -------------------------------------------------------

        # Get Child Items for all fetched EWOs
        ewo_items = frappe.get_all("Embroidery Work Order Item", 
            filters={"parent": ["in", ewo_names]}, 
            fields=["parent", "item_code", "item_name", "ordered_qty", "received_qty"]
        )
        
        # Organize items by parent for display and calculations
        items_by_parent = {}
        for i in ewo_items:
            items_by_parent.setdefault(i.parent, []).append(i)
            
            parent_ewo_meta = next((e for e in ewos if e.name == i.parent), None)
            if not parent_ewo_meta: continue

            # Track total qty already assigned to Full Piece process
            if parent_ewo_meta.work_type == 'Full Piece Job Work':
                qty_assigned_to_fp[i.item_code] = qty_assigned_to_fp.get(i.item_code, 0) + i.ordered_qty
            
            # Track items completed from Panel Process (available for Full Piece)
            if parent_ewo_meta.work_type == 'Panel Job Work' and parent_ewo_meta.panel_stage == 'Returned to Jobber (Closed)':
                qty_returned_from_panel[i.item_code] = qty_returned_from_panel.get(i.item_code, 0) + i.ordered_qty

        # Process each EWO for the dashboard view
        for e in ewos:
            e["full_piece_jobber_name"] = supplier_map.get(e.full_piece_jobber, e.full_piece_jobber)
            e["panel_jobber_name"] = supplier_map.get(e.panel_jobber, e.panel_jobber)
            if e.work_type == 'Full Piece Job Work':
                e["details_html"] = ewo_items_progress_html(items_by_parent.get(e.name, []))
                
                # ATTACH FILES HERE for JavaScript to display
                e["images"] = image_map.get(e.name, [])
                
                full_piece_processes.append(e)

    # 2. SOURCE ITEMS SELECTION (Available balance to send)
    if sco_name:
        items_source = frappe.get_all("Subcontracting Order Item", filters={"parent": sco_name}, fields=["item_code", "item_name", "received_qty", "qty"])
    else:
        items_source = frappe.get_all("Purchase Order Item", filters={"parent": po_name}, fields=["item_code", "item_name", "received_qty", "qty"])

    # One row per item: a Work Order is by item, so lines of the same item share one "already sent".
    by_item = {}
    for item in items_source:
        t = by_item.setdefault(item.item_code, frappe._dict(item_code=item.item_code, item_name=item.item_name, qty=0.0, received_qty=0.0))
        t.qty += flt(item.qty)
        t.received_qty += flt(item.received_qty)

    # Up to Admin Settings › Embroidery Send Allowance % more than ordered may go in all.
    from erp_dacsinc_custom.so_embroidery import allowed_qty, cap_po_fp_balance, send_allowance_pct
    send_pct = send_allowance_pct()

    available_items = []
    for item in by_item.values():
        already_sent_to_fp = flt(qty_assigned_to_fp.get(item.item_code, 0))
        
        if po_doc.is_subcontracted == 0:
            # DIRECT PO: Order is the source
            total_basis = flt(item.qty)
        else:
            # SUBCONTRACTED PO: Receipt or Panel Returns are the source
            total_basis = max(flt(item.received_qty), flt(qty_returned_from_panel.get(item.item_code, 0)))

        balance = total_basis - already_sent_to_fp
        # The allowance is on the ordered part of what is here, so panels already sent with an extra
        # don't earn a second extra; whatever is here may always go.
        allowed = max(total_basis, allowed_qty(min(total_basis, item.qty), send_pct))
        
        available_items.append({
            "item_code": item.item_code,
            "item_name": item.item_name,
            "ordered_qty": flt(item.qty),
            "stock_in_factory": int(total_basis), 
            "already_assigned": int(already_sent_to_fp),
            "balance_avail": int(balance) if balance > 0 else 0,
            "allowed_qty": int(allowed),
            "can_send": int(max(0, allowed - already_sent_to_fp)),
        })

    # Capped by what each item's Sales Order still has left to send, so qty
    # already sent straight from the Sales Order is not offered again here.
    available_items = cap_po_fp_balance(po_name, available_items)

    return {
        "available_items": available_items,
        "is_subcontracted": po_doc.is_subcontracted,
        "embroidery_send_allowance_percent": send_pct,
        "active_processes": full_piece_processes,
        "sco_name": sco_name
    }


# import frappe
# from frappe.utils import flt
# @frappe.whitelist()
# def get_detailed_pending_pos(supplier):
#     if not supplier:
#         return []

#     return frappe.db.sql("""
#         SELECT 
#             po.name as purchase_order,
#             po.transaction_date as po_date,
#             poi.name as po_item_id,
#             poi.item_code,
            
#             poi.item_name,
#             poi.uom,
#             (poi.qty - poi.received_qty) as pending_qty,
#             poi.rate,
#             poi.warehouse,
#             poi.schedule_date,
#             poi.sales_order,
#             so.customer as customer,  -- Changed alias from customer_id to customer
#             so.customer_name as customer_name
#         FROM `tabPurchase Order Item` poi
#         JOIN `tabPurchase Order` po ON poi.parent = po.name
#         LEFT JOIN `tabSales Order` so ON poi.sales_order = so.name
#         WHERE po.supplier = %s 
#             AND po.docstatus = 1 
#             AND po.is_subcontracted = 0
#             AND po.status NOT IN ('Closed', 'Cancelled')
#             AND (poi.qty - poi.received_qty) > 0
#         ORDER BY po.transaction_date DESC, po.name DESC
#     """, (supplier), as_dict=1)


import frappe
from frappe.utils import flt

@frappe.whitelist()
def get_detailed_pending_pos(supplier):
    if not supplier:
        return []

    # 1. Fetch pending PO Items
    data = frappe.db.sql("""
        SELECT 
            po.name as purchase_order,
            po.transaction_date as po_date,
            poi.name as po_item_id,
            poi.item_code,
            poi.item_name,
            poi.uom,
            poi.qty as total_qty,           -- The original PO Quantity
            poi.received_qty,               -- What has been received so far
            (poi.qty - poi.received_qty) as pending_qty,
            poi.rate,
            poi.warehouse,
            poi.sales_order,
            so.customer as customer,
            so.customer_name as customer_name
        FROM `tabPurchase Order Item` poi
        JOIN `tabPurchase Order` po ON poi.parent = po.name
        LEFT JOIN `tabSales Order` so ON poi.sales_order = so.name
        WHERE po.supplier = %s 
            AND po.docstatus = 1 
            AND po.is_subcontracted = 0
            AND po.status NOT IN ('Closed', 'Cancelled', 'Completed')
            AND (poi.qty - poi.received_qty) > 0
        ORDER BY po.transaction_date DESC, po.name DESC
    """, (supplier), as_dict=1)

    for row in data:
        # 2. Audit Trail: Find specific Purchase Receipts that linked to this PO Item
        if flt(row.received_qty) > 0:
            history = frappe.db.sql("""
                SELECT DISTINCT parent as pr_id
                FROM `tabPurchase Receipt Item`
                WHERE purchase_order_item = %s 
                  AND docstatus = 1
            """, (row.po_item_id), as_dict=1)
            row['history_links'] = [h.pr_id for h in history]
        else:
            row['history_links'] = []

    return data

import frappe
from erpnext.stock.doctype.purchase_receipt.purchase_receipt import make_purchase_invoice

@frappe.whitelist()
def make_purchase_invoice_custom(source_name, target_doc=None):
    # 1. Generate the Purchase Invoice using the standard ERPNext logic
    doc = make_purchase_invoice(source_name, target_doc)
    
    # 2. Fetch the source Purchase Receipt data
    source_pr = frappe.get_doc("Purchase Receipt", source_name)
    
    # 3. Map your custom fields to the standard PI fields
    # Make sure these fieldnames match your system exactly
    doc.bill_no = source_pr.custom_supplier_invoice_no
    doc.bill_date = source_pr.custom_supplier_invoice_date
    
    # 4. Return the modified document object to the frontend
    return doc





# import frappe
# from frappe.utils import flt

# @frappe.whitelist()
# def get_mr_suggestions_for_po():
#     """
#     Fetches grouped needs from open Material Requests that are of type 'Purchase' 
#     AND have already been SUBMITTED (docstatus=1).
#     """
    
#     # Filter by parent.docstatus = 1 (Submitted) to meet the requirement
#     data = frappe.db.sql("""
#         SELECT
#             child.item_code,
#             child.warehouse,
#             child.uom,
#             child.parent AS mr_id,
#             parent.docstatus,
#             parent.status,
#             COALESCE(child.qty, 0.0) AS mr_qty,
#             COALESCE(child.ordered_qty, 0.0) AS ordered_qty,
#             parent.creation
#         FROM `tabMaterial Request Item` child
#         INNER JOIN `tabMaterial Request` parent ON child.parent = parent.name
#         WHERE parent.docstatus = 1  -- <-- STRICTLY ENFORCING SUBMITTED STATUS
#           AND parent.material_request_type = 'Purchase'
#           AND (child.qty - child.ordered_qty) > 0
#     """, as_dict=True)

#     aggregated_needs = {}
    
#     for row in data:
#         key = (row.item_code, row.warehouse)
        
#         if key not in aggregated_needs:
#             item_name = frappe.db.get_value("Item", row.item_code, "item_name")
#             available_stock = flt(frappe.db.get_value("Bin", 
#                 {"item_code": row.item_code, "warehouse": row.warehouse}, "actual_qty")) or 0.0
                
#             aggregated_needs[key] = {
#                 'item_code': row.item_code,
#                 'item_name': item_name,
#                 'warehouse': row.warehouse,
#                 'uom': row.uom,
#                 'available': available_stock,
#                 'total_required_qty': 0.0,
#                 'mr_links': {},
#             }
        
#         pending_on_mr_line = flt(row.mr_qty - row.ordered_qty)
        
#         aggregated_needs[key]['total_required_qty'] = flt(aggregated_needs[key]['total_required_qty'] + pending_on_mr_line)
        
#         # Track unique MRs and their balances
#         if row.mr_id not in aggregated_needs[key]['mr_links']:
#              aggregated_needs[key]['mr_links'][row.mr_id] = {
#                  'status': row.status, 
#                  'qty': 0.0,
#                  'creation': row.creation
#              }
#         aggregated_needs[key]['mr_links'][row.mr_id]['qty'] += pending_on_mr_line

#     # Format output
#     final_list = []
#     for key, item in aggregated_needs.items():
        
#         formatted_links = []
#         for mr_id, details in item['mr_links'].items():
#              formatted_links.append({
#                 'name': mr_id,
#                 'status': details['status'], 
#                 'qty_balance': details['qty'] 
#              })
             
#         final_list.append({
#             'item_code': item['item_code'],
#             'item_name': item['item_name'],
#             'warehouse': item['warehouse'],
#             'uom': item['uom'],
#             'available': item['available'],
#             'total_needed': item['total_required_qty'],
#             'suggested_qty': item['total_required_qty'], 
#             'mr_links': formatted_links
#         })
        
#     return final_list
import frappe
from frappe.utils import flt

@frappe.whitelist()
def get_mr_suggestions_for_po(purchase_order=None):
    """ 
    Traces unfulfilled Material Requests, their origin Sales Orders (and Customers), 
    and previously created Purchase Orders (and Suppliers).

    `purchase_order` is the draft this dialog is being opened FROM, when it has
    been saved at least once. Its own rows are part of the already-ordered
    total like any other draft PO's, but they are flagged `is_current` so the
    dialog can say "this PO" instead of listing the document the user is
    looking at as an unexplained third party holding the qty.
    """
    # Fetch unfulfilled Purchase Material Request items linked to Sales Orders
    data = frappe.db.sql("""
        SELECT
            child.name AS mr_item_id,
            child.item_code,
            child.item_name,
            child.warehouse,
            child.uom,
            child.qty AS mr_total_qty,       -- Original MR Quantity
            child.ordered_qty,               -- Sum of previously ordered quantity
            child.parent AS mr_id,
            child.sales_order,
            so.customer_name AS customer_name,
            (child.qty - child.ordered_qty) AS pending_qty,
            -- Pinned to the main stock warehouse (VV Puram - IND), not
            -- child.warehouse — the MR line's own warehouse isn't reliably
            -- the one "available stock" should be measured against here.
            (SELECT actual_qty FROM `tabBin` WHERE item_code = child.item_code AND warehouse = 'VV Puram - IND') as available_qty
        FROM `tabMaterial Request Item` child
        INNER JOIN `tabMaterial Request` parent ON child.parent = parent.name
        LEFT JOIN `tabSales Order` so ON child.sales_order = so.name
        WHERE parent.docstatus = 1
          AND parent.material_request_type = 'Purchase'
          AND (child.qty - child.ordered_qty) > 0
          AND (so.name IS NULL OR IFNULL(so.custom_old_record_item_is_disabled, 0) = 0)
        ORDER BY child.item_code ASC
    """, as_dict=True)

    for row in data:
        # TRACING: Find existing POs and their Suppliers already created from this specific line
        row['previous_po_history'] = frappe.db.sql("""
            SELECT po.name as po_id, po.supplier_name, po.docstatus,
                   poi.qty AS po_qty
            FROM `tabPurchase Order Item` poi
            JOIN `tabPurchase Order` po ON poi.parent = po.name
            WHERE poi.material_request_item = %s
              AND po.docstatus < 2
        """, (row.mr_item_id), as_dict=True)
        for p in row['previous_po_history']:
            p['is_draft'] = 1 if cint(p.docstatus) == 0 else 0
            p['is_current'] = 1 if (purchase_order and p.po_id == purchase_order) else 0

        # Material Request Item.ordered_qty only moves when a Purchase Order is
        # SUBMITTED. A DRAFT Purchase Order already covering this line leaves it
        # untouched, so the line still reads as fully pending, gets offered for
        # ordering all over again, and submitting both POs then trips ERPNext's
        # own over-limit check ("This document is over limit by Qty ... Are you
        # making another Purchase Order against the same Material Request
        # Item?") — the raw core error the user hits with no way to see what
        # caused it. Same root cause as the duplicate Pick List bug: a
        # cumulative counter that only moves on submit is never proof that
        # nothing more is already committed.
        #
        # Summing the live PO rows directly (draft AND submitted) is the whole
        # picture, so it REPLACES child.ordered_qty rather than adding to it —
        # adding would double-count every submitted PO.
        row['already_ordered_qty'] = flt(sum(flt(p.po_qty) for p in row['previous_po_history']), 2)
        # The draft share of that total, reported separately so the dialog can
        # explain a reduced "Net Due" by naming the draft PO holding it — a
        # deduction against a document that has not been submitted is the one
        # the user is most likely to want to check (or finish) rather than
        # simply trust.
        row['draft_ordered_qty'] = flt(
            sum(flt(p.po_qty) for p in row['previous_po_history'] if p['is_draft']), 2)
        row['pending_qty'] = max(0, flt(row.mr_total_qty) - row['already_ordered_qty'])
        # A line already on ANOTHER draft PO is not offered at all, even with qty left — saving would
        # refuse it (guard_po_against_mr: one draft per MR line). The dialog names that draft.
        row['other_draft'] = next((p.po_id for p in row['previous_po_history']
                                   if p['is_draft'] and not p['is_current']), None)
        if row['other_draft']:
            row['pending_qty'] = 0
        row['fully_ordered'] = row['pending_qty'] <= 0.01

    return data

# --------------------------------------------------------------------------
# Price Check (custom_price_check_html on the Purchase Order form)
# --------------------------------------------------------------------------

PO_PRICE_CHECK_ROLE_FIELD = "po_price_check_roles"


def can_see_po_price_check(user=None):
    """
    Whether `user` may see the Price Check table.

    Unlike the Order Flow tabs, an EMPTY role list here means NOBODY. What a
    supplier charges — and what rivals charge for the same item — is a
    deliberate disclosure, so this defaults to hidden and has to be switched
    on for named roles in Admin Settings. Administrator and the app's admin
    roles always see it, the same bypass the dashboard uses so the feature can
    never become unadministrable.
    """
    from erp_dacsinc_custom.order_flow_permissions import is_admin

    user = user or frappe.session.user
    if is_admin(user):
        return True
    try:
        settings = frappe.get_cached_doc("Admin Settings")
        allowed = {d.role for d in (settings.get(PO_PRICE_CHECK_ROLE_FIELD) or []) if d.role}
    except Exception:
        frappe.log_error(title="PO Price Check: could not read role config",
                         message=frappe.get_traceback())
        return False
    if not allowed:
        return False
    return bool(allowed & set(frappe.get_roles(user)))


@frappe.whitelist()
def get_po_price_check(purchase_order=None, items=None, supplier=None, price_list=None, company=None):
    """
    Per item on a Purchase Order: the buying price list rate, what THIS
    supplier last charged, and what OTHER suppliers last charged — so the rate
    being entered can be judged against the alternatives instead of taken on
    trust.

    Works for an unsaved form too: pass `items` (a JSON list of item codes)
    with `supplier`, rather than a saved `purchase_order` name.

    "Last charged" is read from SUBMITTED Purchase Orders only. A draft is
    somebody's proposal, not evidence of a price ever agreed, and quoting it
    back as history would make a typo look like a precedent.
    """
    if not can_see_po_price_check():
        # Not an error — the caller is a form that simply renders nothing.
        return {"allowed": False, "rows": []}

    if purchase_order:
        po = frappe.get_doc("Purchase Order", purchase_order)
        po.check_permission("read")
        item_codes = [i.item_code for i in po.items if i.item_code]
        supplier = supplier or po.supplier
        price_list = price_list or po.buying_price_list
        company = company or po.company
    else:
        if isinstance(items, str):
            items = json.loads(items or "[]")
        item_codes = [i for i in (items or []) if i]

    item_codes = list(dict.fromkeys(item_codes))
    if not item_codes:
        return {"allowed": True, "rows": []}

    price_list = price_list or frappe.db.get_single_value("Buying Settings", "buying_price_list") \
        or "Standard Buying"

    # 1. Price list rate. A supplier-specific Item Price wins over the generic
    #    one for the same list — that is what ERPNext itself applies.
    pl_rates, pl_supplier_rates = {}, {}
    for r in frappe.db.sql("""
        SELECT item_code, supplier, price_list_rate, uom, currency
        FROM `tabItem Price`
        WHERE item_code IN %(items)s AND price_list = %(pl)s AND IFNULL(buying, 0) = 1
          AND (valid_from IS NULL OR valid_from <= %(today)s)
          AND (valid_upto IS NULL OR valid_upto >= %(today)s)
    """, {"items": tuple(item_codes), "pl": price_list, "today": nowdate()}, as_dict=True):
        if r.supplier:
            if r.supplier == supplier:
                pl_supplier_rates[r.item_code] = r
        else:
            pl_rates.setdefault(r.item_code, r)

    # 2. Last submitted rate per (item, supplier), newest first.
    history = defaultdict(list)
    for r in frappe.db.sql("""
        SELECT poi.item_code, po.supplier, sup.supplier_name, poi.rate, poi.qty,
               po.transaction_date, po.name AS po_name, po.currency
        FROM `tabPurchase Order Item` poi
        JOIN `tabPurchase Order` po ON po.name = poi.parent
        LEFT JOIN `tabSupplier` sup ON sup.name = po.supplier
        WHERE poi.item_code IN %(items)s AND po.docstatus = 1 AND poi.rate > 0
        ORDER BY po.transaction_date DESC, po.creation DESC
    """, {"items": tuple(item_codes)}, as_dict=True):
        history[r.item_code].append(r)

    rows = []
    for code in item_codes:
        seen_suppliers, this_supplier, others = set(), None, []
        for h in history.get(code, []):
            if h.supplier in seen_suppliers:
                continue          # only each supplier's most recent rate
            seen_suppliers.add(h.supplier)
            entry = {
                "supplier": h.supplier, "supplier_name": h.supplier_name or h.supplier,
                "rate": flt(h.rate), "qty": flt(h.qty),
                "date": h.transaction_date, "purchase_order": h.po_name,
                "currency": h.currency,
            }
            if supplier and h.supplier == supplier:
                this_supplier = entry
            else:
                others.append(entry)

        pl_row = pl_supplier_rates.get(code) or pl_rates.get(code)
        other_rates = [flt(o["rate"]) for o in others]
        # Cheapest first. The list is truncated for display, so the order it is
        # sorted in decides WHICH suppliers survive that cut — sorting by rate
        # means the ones worth seeing are the ones kept, rather than whichever
        # happened to be billed most recently.
        others.sort(key=lambda o: flt(o["rate"]))
        rows.append({
            "item_code": code,
            "item_name": frappe.db.get_value("Item", code, "item_name") or code,
            "price_list": price_list,
            "price_list_rate": flt(pl_row.price_list_rate) if pl_row else None,
            "price_list_is_supplier_specific": bool(pl_supplier_rates.get(code)),
            "this_supplier": this_supplier,
            "other_suppliers": others[:4],
            "other_supplier_count": len(others),
            "best_other_rate": min(other_rates) if other_rates else None,
        })

    return {"allowed": True, "supplier": supplier, "price_list": price_list, "rows": rows}


def guard_subcontract_po_jobber(doc, method=None):
    """A subcontracted Purchase Order (job work) must be raised on a jobber (Supplier ›
    Is Jobber). The form's supplier list already shows only jobbers once Is Subcontracted is
    ticked, but picking the supplier first and ticking the box afterwards, or creating the PO
    from code, got around it — and a non-jobber subcontract PO lands under Supplier Payables
    and the plain-PO lists instead of Job Work. Checked on save and on submit; an already
    submitted PO (Update Items etc.) is left alone."""
    if not cint(doc.get("is_subcontracted")) or not doc.get("supplier"):
        return
    if doc.docstatus == 1 and getattr(doc, "_action", None) != "submit":
        return
    if cint(frappe.db.get_value("Supplier", doc.supplier, "custom_is_jobber")):
        return
    frappe.throw(
        frappe._("{0} ({1}) is not a jobber. A subcontracted Purchase Order must be raised on a jobber — "
                 "choose a jobber, or tick Is Jobber on the supplier if they do job work.").format(
            frappe.bold(doc.supplier_name or doc.supplier), doc.supplier),
        title=frappe._("Not a Jobber"))


@frappe.whitelist()
def check_po_against_mr(rows, purchase_order=None):
    """Purchase Order lines asking for more than their Material Request line still has open —
    shown on the form (red rows, "Correct quantities") and enforced on save (guard_po_against_mr).

    rows: [{"row": <child name>, "material_request_item": ..., "qty": ..., "stock_qty": ...,
    "conversion_factor": ..., "uom": ...}] in grid order. Returns the lines to correct with the
    quantity they may keep (0 → remove the line) and the submitted POs that already ordered it."""
    import json
    rows = json.loads(rows) if isinstance(rows, str) else (rows or [])
    return _po_mr_over(rows, purchase_order)


def _po_mr_over(rows, purchase_order=None):
    """The rule: what submitted POs (other than this one) already ordered, plus this PO's lines, may not
    exceed the MR line's stock qty plus the over-receipt allowance (Item › Over Delivery/Receipt
    Allowance, else Stock Settings) — ERPNext's own submit check ("Limit Crossed"). A line already
    fully ordered by submitted POs, or on a stopped / cancelled MR, has nothing left: the allowance
    is for receiving a little more, not for ordering a line twice (a stale draft made while the MR
    was open, then another PO ordered it)."""
    rows = [r for r in rows if r.get("material_request_item")]
    if not rows:
        return []
    mri_names = list({r["material_request_item"] for r in rows})
    mri = {d.name: d for d in frappe.db.sql("""
        SELECT mri.name, mri.parent, mri.item_code, mri.stock_qty, mri.stock_uom, mr.docstatus, mr.status
        FROM `tabMaterial Request Item` mri JOIN `tabMaterial Request` mr ON mr.name = mri.parent
        WHERE mri.name IN %(m)s""", {"m": mri_names}, as_dict=True)}
    ordered, ordered_by = {}, {}
    for d in frappe.db.sql("""
        SELECT poi.material_request_item, po.name, SUM(poi.stock_qty) AS qty
        FROM `tabPurchase Order Item` poi JOIN `tabPurchase Order` po ON po.name = poi.parent
        WHERE po.docstatus = 1 AND poi.material_request_item IN %(m)s AND po.name != %(me)s
        GROUP BY poi.material_request_item, po.name
    """, {"m": mri_names, "me": purchase_order or ""}, as_dict=True):
        ordered[d.material_request_item] = flt(ordered.get(d.material_request_item)) + flt(d.qty)
        ordered_by.setdefault(d.material_request_item, []).append(d.name)
    global_allow = flt(frappe.db.get_single_value("Stock Settings", "over_delivery_receipt_allowance"))
    left = {}
    for name, m in mri.items():
        if m.docstatus != 1 or m.status in ("Stopped", "Cancelled") or flt(ordered.get(name)) >= flt(m.stock_qty) - 0.0005:
            left[name] = 0.0
            continue
        allow = flt(frappe.get_cached_value("Item", m.item_code, "over_delivery_receipt_allowance")) or global_allow
        left[name] = flt(m.stock_qty) * (1 + allow / 100.0) - flt(ordered.get(name))
    out = []
    for r in rows:
        m = mri.get(r["material_request_item"])
        if not m:
            continue
        cf = flt(r.get("conversion_factor")) or 1
        want = flt(r.get("stock_qty")) or flt(r.get("qty")) * cf
        keep_stock = max(0.0, min(want, left[m.name]))
        left[m.name] -= keep_stock
        if want - keep_stock > 0.0005:
            out.append({
                "row": r.get("row"), "idx": r.get("idx"), "item_code": m.item_code, "material_request": m.parent,
                "mr_status": m.status, "ordered_by": ordered_by.get(m.name, []),
                "qty": flt(r.get("qty")), "uom": r.get("uom") or m.stock_uom,
                "allowed_qty": flt(keep_stock / cf, 6), "over_by_stock_qty": flt(want - keep_stock, 3),
                "stock_uom": m.stock_uom,
            })
    return out


def guard_po_against_mr(doc, method=None):
    """Purchase Order › validate (drafts and submit). Hard rules for lines made from a Material Request:

    1. No line may ask for more than its MR line still has open (_po_mr_over) — an MR already fully
       ordered (or received) by another PO leaves 0: that line has to go. The form's "Correct
       quantities" sets every line to what it may keep.
    2. A line added to this draft (Get Items From › Material Request) whose MR line is already on
       another draft PO is refused — finish or delete that draft first (draft_guard.py does the same
       for a new PO)."""
    if doc.docstatus > 1 or doc.flags.ignore_draft_guard or frappe.flags.in_import or frappe.flags.in_patch \
            or frappe.flags.in_migrate or frappe.flags.in_install:
        return
    rows = [{"row": r.name, "idx": r.idx, "material_request_item": r.material_request_item, "qty": r.qty,
             "stock_qty": r.stock_qty, "conversion_factor": r.conversion_factor, "uom": r.uom}
            for r in doc.items if r.material_request_item]
    if not rows:
        return
    link = frappe.utils.get_link_to_form
    over = _po_mr_over(rows, None if doc.is_new() else doc.name)
    if over:
        lines = []
        for o in over:
            by = ", ".join(link("Purchase Order", n) for n in o["ordered_by"])
            if flt(o["allowed_qty"]) <= 0.0005:
                why = _("nothing left — already ordered on {0}").format(by) if by else _("nothing left ({0})").format(_(o["mr_status"]))
            else:
                why = _("only {0} {1} left").format(flt(o["allowed_qty"], 3), o["uom"]) + (_(" (rest ordered on {0})").format(by) if by else "")
            lines.append(_("Row {0}: <b>{1}</b> — asks {2} {3} from {4}: {5}").format(
                o["idx"], o["item_code"], flt(o["qty"], 3), o["uom"], link("Material Request", o["material_request"]), why))
        frappe.throw(_("These lines ask for more than their Material Request still has open:") + "<br><br>"
                     + "<br>".join(lines) + "<br><br>"
                     + _("Click <b>Correct quantities</b> above the items (it reduces or removes these lines), then save."),
                     title=_("Material Request already ordered"))

    # 2. rows added to an existing draft that another draft already holds
    if doc.is_new():
        return  # a new PO: draft_guard.guard_duplicate_draft (before_insert)
    saved = set(frappe.get_all("Purchase Order Item", filters={"parent": doc.name}, pluck="name"))
    added = {r["material_request_item"]: r for r in rows if r["row"] not in saved}
    if not added:
        return
    other = frappe.db.sql("""
        SELECT poi.material_request_item, poi.parent, poi.material_request
        FROM `tabPurchase Order Item` poi JOIN `tabPurchase Order` po ON po.name = poi.parent
        WHERE po.docstatus = 0 AND po.name != %(me)s AND poi.material_request_item IN %(m)s
    """, {"me": doc.name, "m": list(added)}, as_dict=True)
    if other:
        lines = [_("Row {0}: {1} is already on draft {2}").format(
            added[o.material_request_item]["idx"], link("Material Request", o.material_request), link("Purchase Order", o.parent))
            for o in other]
        frappe.throw("<br>".join(lines) + "<br><br>"
                     + _("Open that draft and finish it (or delete it), or remove these rows here."),
                     title=_("Already on another draft"))
