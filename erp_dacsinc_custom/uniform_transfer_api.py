# -*- coding: utf-8 -*-
# Copyright (c) 2026, Administrator and contributors
# For license information, please see license.txt

import frappe
from frappe.utils import nowdate, flt

from erp_dacsinc_custom.order_flow_permissions import guard_act, guard_tab
from erp_dacsinc_custom.order_flow_api import _paged_query, _attach_creator_names

# Embroidery Transfers are Embroidery Work Orders of work type "Stock Transfer" (EM/26-27/00001 numbers, the same series as
# the Full Piece / Panel ones; docs/order-flow-dashboard.md › Embroidery Transfers). The tab still speaks of
# Sent / Partially Received / Received / Cancelled; the work order's own status is Open / Partially Received /
# Completed and a cancelled one is docstatus 2.
EWO = "Embroidery Work Order"
STOCK_TRANSFER = "Stock Transfer"
TAB_STATUS = {"Open": "Sent", "Partially Received": "Partially Received", "Completed": "Received"}
EWO_STATUS = {v: k for k, v in TAB_STATUS.items()}
_TAB_STATUS_SQL = """CASE WHEN ewo.docstatus = 2 THEN 'Cancelled' WHEN ewo.status = 'Completed' THEN 'Received'
    WHEN ewo.status = 'Partially Received' THEN 'Partially Received' ELSE 'Sent' END"""


def _transfer(transfer_id):
    doc = frappe.get_doc(EWO, transfer_id)
    if doc.work_type != STOCK_TRANSFER:
        frappe.throw(f"{transfer_id} is not an embroidery stock transfer.")
    return doc

def _remarks(ewo, sent, jobber_name=None):
    """The Remarks of a transfer's Stock Entry: which Embroidery Transfer it is, the jobber and the notes —
    so the entry explains itself on its form, in the stock ledger and on the Item Stock Ledger page."""
    jobber_name = jobber_name or frappe.db.get_value("Supplier", ewo.full_piece_jobber, "supplier_name") or ewo.full_piece_jobber or ""
    text = (f"Embroidery Transfer {ewo.name} — " + (f"sent to {jobber_name}" if sent else f"received back from {jobber_name}"))
    if (ewo.notes or "").strip():
        text += f". Notes: {ewo.notes.strip()}"
    return text


@frappe.whitelist()
def transfer_of_stock_entry(stock_entry):
    """Stock Entry form (public/js/stock_entry_embroidery.js): the Embroidery Transfer a Stock Entry belongs to —
    the sending Material Transfer (stock_entry_sent) or a receipt's Repack (Embroidery Work Order Receipt) —
    with its jobber, notes and status. Read from the transfer, so entries made before their Remarks were filled
    show it too. Only for a user who may read the Stock Entry."""
    if not frappe.has_permission("Stock Entry", "read", doc=stock_entry):
        return None
    name, sent = frappe.db.get_value(EWO, {"stock_entry_sent": stock_entry, "work_type": STOCK_TRANSFER}, "name"), True
    if not name:
        name, sent = frappe.db.get_value("Embroidery Work Order Receipt", {"stock_entry": stock_entry, "parenttype": EWO}, "parent"), False
    if not name:
        return None
    d = frappe.db.get_value(EWO, name, ["name", "full_piece_jobber", "notes", "status", "docstatus", "date"], as_dict=True)
    if not d:
        return None
    return {"transfer": d.name, "sent": sent, "jobber": d.full_piece_jobber,
            "jobber_name": frappe.db.get_value("Supplier", d.full_piece_jobber, "supplier_name") if d.full_piece_jobber else None,
            "notes": d.notes, "date": d.date,
            "status": "Cancelled" if d.docstatus == 2 else TAB_STATUS.get(d.status, d.status)}


def _free_stock(item_code, warehouse):
    """What can really leave `warehouse`: stock on hand minus what is held for Sales Orders
    (stock_hold: Pick Lists, embroidery at the jobber, raw-material earmarks — held only in the
    hold warehouse). Returns (actual, held, free, holds[])."""
    from erp_dacsinc_custom import stock_hold

    actual = flt(frappe.db.get_value("Bin", {"item_code": item_code, "warehouse": warehouse}, "actual_qty"))
    holds, held = [], 0.0
    if warehouse == stock_hold.HOLD_WAREHOUSE:
        for h, got in stock_hold.allocate(stock_hold.holds_for([item_code]).get(item_code, []), actual):
            if got > 0:
                held += got
                holds.append({"kind": h["kind"], "doc": h["doc"], "sales_order": h.get("sales_order"), "qty": got})
    return actual, flt(held, 3), flt(max(0.0, actual - held), 3), holds


@frappe.whitelist()
def create_embroidery_transfers(lines, from_warehouse, wip_warehouse, supplier=None, notes=None):
    """Embroidery Transfers tab › Create Transfer: several lines at once — each line is a plain
    (source) item, the embroidered (target) item it comes back as (the same item when it only
    goes for embroidery), and a qty. One Stock Entry moves every line from `from_warehouse` to
    the jobber's WIP warehouse, and ONE submitted Embroidery Work Order (work type Stock Transfer)
    holds every line (Items) to follow them back.
    Only free stock may go: a source item's lines together may not exceed what is not held for
    Sales Orders (_free_stock) — no override here.
    `supplier`: the embroidery jobber the goods go to (Supplier › Is Jobber), as on an Embroidery
    Work Order — required; kept as its Full Piece Jobber, so the work order print shows it. The Stock Entry's
    Remarks name the transfer, the jobber and the notes (_remarks)."""
    import json
    guard_tab("uniform")
    guard_act("uniform")
    lines = json.loads(lines) if isinstance(lines, str) else (lines or [])
    clean = []
    for n, l in enumerate(lines, 1):
        src, tgt, qty = (l.get("source_item") or "").strip(), (l.get("target_item") or "").strip(), flt(l.get("qty"))
        if not src and not qty:
            continue
        if not src:
            frappe.throw(f"Line {n}: choose the plain (source) item.")
        tgt = tgt or (src if l.get("same_item") else "")
        if not tgt:
            frappe.throw(f"Line {n}: choose the embroidered (target) item, or tick Same item.")
        if qty <= 0:
            frappe.throw(f"Line {n}: quantity must be greater than 0.")
        clean.append({"source_item": src, "target_item": tgt, "qty": qty})
    if not clean:
        frappe.throw("Add at least one line.")
    if not from_warehouse or not wip_warehouse:
        frappe.throw("Choose the From Warehouse and the WIP Warehouse.")
    if not supplier:
        frappe.throw("Choose the embroidery jobber the goods are sent to.")
    jobber = frappe.db.get_value("Supplier", supplier, ["supplier_name", "custom_is_jobber", "disabled"], as_dict=True)
    if not jobber or jobber.disabled or not jobber.custom_is_jobber:
        frappe.throw(f"{supplier} is not an active jobber — choose a supplier ticked Is Jobber.")

    wanted = {}
    for l in clean:
        wanted[l["source_item"]] = wanted.get(l["source_item"], 0) + l["qty"]
    short = []
    for item, qty in wanted.items():
        actual, held, free, _ = _free_stock(item, from_warehouse)
        if qty - free > 0.0005:
            short.append(f"{item}: {qty:g} asked, only {free:g} free in {from_warehouse} "
                         f"({actual:g} on hand, {held:g} held for Sales Orders)")
    if short:
        frappe.throw("Only free stock can go to embroidery:<br>" + "<br>".join(short), title="Not enough free stock")

    se = frappe.new_doc("Stock Entry")
    se.purpose = "Material Transfer"
    se.stock_entry_type = "Material Transfer"
    se.from_warehouse = from_warehouse
    se.to_warehouse = wip_warehouse
    for l in clean:
        se.append("items", {"item_code": l["source_item"], "qty": l["qty"],
                            "uom": frappe.db.get_value("Item", l["source_item"], "stock_uom"),
                            "s_warehouse": from_warehouse, "t_warehouse": wip_warehouse})
    from erp_dacsinc_custom import stock_entry_source
    stock_entry_source.stamp(se, stock_entry_source.SRC_EMB_SENT)
    se.insert(ignore_permissions=True)

    ewo = frappe.new_doc(EWO)
    ewo.update({"work_type": STOCK_TRANSFER, "date": nowdate(), "full_piece_jobber": supplier, "notes": notes,
                "from_warehouse": from_warehouse, "wip_warehouse": wip_warehouse, "stock_entry_sent": se.name})
    for l in clean:
        ewo.append("items", {"item_code": l["source_item"], "item_name": frappe.db.get_value("Item", l["source_item"], "item_name"),
                             "target_item": l["target_item"], "same_item": 1 if l["source_item"] == l["target_item"] else 0,
                             "ordered_qty": l["qty"], "uom": frappe.db.get_value("Item", l["source_item"], "stock_uom")})
    ewo.flags.from_transfer_api = True
    ewo.insert(ignore_permissions=True)
    # the work order is numbered now: the sending entry's Remarks name it, the jobber and the notes before it is
    # submitted (so its GL entries carry the same text)
    se.remarks = _remarks(ewo, True, jobber.supplier_name)
    se.submit()
    ewo.submit()
    return {"transfers": [ewo.name], "transfer": ewo.name, "stock_entry": se.name}


@frappe.whitelist()
def create_embroidery_transfer(source_item, target_item, qty, from_warehouse, wip_warehouse, supplier=None):
    """One line — kept for callers of the old single-line dialog (same rules as above)."""
    r = create_embroidery_transfers([{"source_item": source_item, "target_item": target_item, "qty": qty}],
                                    from_warehouse, wip_warehouse, supplier=supplier)
    return r["transfer"]


def setup_transfer_form():
    """Freeze the quantities on the Embroidery Work Order form so they can't be hand-edited once the
    transfer is submitted / (partially) received (user, 04-12-2026). The qty is set by the dashboard's
    Create Transfer (ordered_qty) and its Receive button (received_qty / pending_qty), both server-side;
    a user typing over them on the submitted form corrupted the receive maths. Read-only Property
    Setters (not allow_on_submit changes — the Receive flow's server-side save still needs
    allow_on_submit to persist received_qty / pending_qty). App-managed, idempotent, no core file edit."""
    for field in ("ordered_qty", "received_qty", "pending_qty", "source_pick_lists"):
        frappe.make_property_setter(
            {"doctype": "Embroidery Work Order Item", "doctype_or_field": "DocField", "fieldname": field,
             "property": "read_only", "value": "1", "property_type": "Check"},
            validate_fields_for_doctype=False)


# --- Dormant (user, 04-12-2026): the in-dashboard Cancel button + "create a duplicate from a cancelled
# transfer" were built then HIDDEN — re-creating with the same qty didn't serve the real need (a wrong
# qty). The functions below are kept, UNWIRED, to revive later (re-add the before_cancel hook, the form
# doctype_js and the uniform_html buttons). Staff cancel a transfer by the standard form Cancel for now;
# the doctype's own on_cancel still returns the stock. Only setup_transfer_form (the qty freeze) is live.
def guard_transfer_cancel(doc, method=None):
    """Embroidery Work Order before_cancel (NOT wired — see the note above). A Stock Transfer may only be
    cancelled while NOTHING has come back from the jobber (status Open, no receipts, no received entry) —
    once anything is received, it can't be cancelled from the dashboard / form. Other work
    types (Full Piece / Panel) are untouched. The sending Stock Entry is reversed by the doctype's own
    on_cancel (EmbroideryWorkOrder.on_cancel), so nothing more is needed here."""
    if doc.get("work_type") != STOCK_TRANSFER:
        return
    if doc.status not in (None, "", "Open") or any(flt(r.received_qty) > 0.0005 for r in (doc.get("items") or [])) \
            or (doc.get("receipts") or []) or doc.get("stock_entry_received"):
        frappe.throw(
            frappe._("This embroidery transfer already has goods received back from the jobber, so it "
                     "can't be cancelled. Reverse / handle the receipts first."),
            title=frappe._("Transfer already received"))


@frappe.whitelist()
def cancel_embroidery_transfer(transfer_id):
    """Embroidery Transfers tab / EWO form: cancel an Open transfer — the sending Stock Entry is cancelled
    with it (guard_transfer_cancel) so the stock returns. Only a user whose role has the **Cancel**
    permission on Embroidery Work Order may do it (the button is shown only to them too), so "who can
    cancel" stays controlled by the access sheet / Role Permissions, not hard-coded here."""
    guard_tab("uniform")
    guard_act("uniform")
    doc = _transfer(transfer_id)
    if doc.docstatus != 1:
        frappe.throw(frappe._("Only a submitted (Open) transfer can be cancelled."))
    doc.check_permission("cancel")  # natural Cancel-permission check — raises if the role can't cancel
    doc.cancel()  # before_cancel guards "nothing received"; on_cancel reverses the sending Stock Entry
    return {"transfer": doc.name, "stock_entry": doc.get("stock_entry_sent")}


@frappe.whitelist()
def duplicate_embroidery_transfer(transfer_id):
    """Create a brand-new transfer that copies every line, warehouse, jobber and note of an existing
    (usually cancelled) one — a fresh Embroidery Work Order AND a fresh Stock Entry, each with its own
    new number. Reuses create_embroidery_transfers, so the same free-stock rule applies: only stock not
    held for Sales Orders can go, else it is refused."""
    guard_tab("uniform")
    guard_act("uniform")
    src = _transfer(transfer_id)
    if not src.get("items"):
        frappe.throw(frappe._("This transfer has no lines to copy."))
    lines = [{"source_item": r.item_code, "target_item": r.target_item or r.item_code,
              "qty": flt(r.ordered_qty), "same_item": 1 if r.item_code == (r.target_item or r.item_code) else 0}
             for r in src.items]
    r = create_embroidery_transfers(lines, src.from_warehouse, src.wip_warehouse,
                                    supplier=src.full_piece_jobber, notes=src.notes)
    return {"transfer": r["transfer"], "stock_entry": r["stock_entry"], "from": transfer_id}

@frappe.whitelist()
def receive_embroidery_transfer(transfer_id, lines=None, to_warehouse=None, qty=None):
    """Receive embroidered items back against a transfer, line by line.

    lines: [{"row": <Items row name>, "qty": <received now>, "to_warehouse": <where it goes>}] —
    each line its own quantity and warehouse; lines with no qty are skipped. Every received line
    gets its own Repack Stock Entry (plain item out of the jobber's WIP, embroidered item into
    that line's warehouse), so each item's valuation is its own, and its own row in Receipts.
    A line can be received in parts; the transfer is Partially Received until every line is back.
    (to_warehouse / qty without lines: the old single-line call — the only line, or every
    pending line in full.)"""
    import json
    guard_tab("uniform")  # exclusively invoked from that tab's "Receive" button
    guard_act("uniform")
    ewo = _transfer(transfer_id)
    if ewo.docstatus != 1 or ewo.status not in ("Open", "Partially Received"):
        frappe.throw(f"Transfer {transfer_id} has already been fully received or cancelled.")
    lines = json.loads(lines) if isinstance(lines, str) else (lines or [])
    if not lines:
        if not to_warehouse:
            frappe.throw("Choose where the received items go.")
        pending = [r for r in ewo.items if flt(r.ordered_qty) - flt(r.received_qty) > 0.0005]
        lines = [{"row": r.name, "to_warehouse": to_warehouse,
                  "qty": (flt(qty) if (qty not in (None, "") and len(pending) == 1) else flt(r.ordered_qty) - flt(r.received_qty))}
                 for r in pending]

    by_row = {r.name: r for r in ewo.items}
    todo = []
    for l in lines:
        q = flt(l.get("qty"))
        if q <= 0:
            continue
        row = by_row.get(l.get("row"))
        if not row:
            frappe.throw("A line to receive is not on this transfer — refresh and try again.")
        pending = flt(row.ordered_qty) - flt(row.received_qty)
        if q - pending > 0.0005:
            frappe.throw(f"Row {row.idx} ({row.target_item}): cannot receive {q:g} — only {pending:g} is pending.")
        if not l.get("to_warehouse"):
            frappe.throw(f"Row {row.idx} ({row.target_item}): choose the warehouse it goes to.")
        todo.append((row, q, l["to_warehouse"]))
    if not todo:
        frappe.throw("Enter the quantity received for at least one line.")

    back_remarks = _remarks(ewo, False)
    for row, q, wh in todo:
        se = frappe.new_doc("Stock Entry")
        se.purpose = "Repack"
        se.stock_entry_type = "Repack"
        se.remarks = back_remarks
        se.append("items", {"item_code": row.item_code, "qty": q, "s_warehouse": ewo.wip_warehouse,
                            "uom": frappe.db.get_value("Item", row.item_code, "stock_uom")})
        se.append("items", {"item_code": row.target_item, "qty": q, "t_warehouse": wh,
                            "uom": frappe.db.get_value("Item", row.target_item, "stock_uom")})
        from erp_dacsinc_custom import stock_entry_source
        stock_entry_source.stamp(se, stock_entry_source.SRC_EMB_RECV)
        se.insert(ignore_permissions=True)
        se.submit()
        row.received_qty = flt(row.received_qty) + q
        ewo.append("receipts", {"date": nowdate(), "qty": q, "to_warehouse": wh, "stock_entry": se.name,
                                "source_item": row.item_code, "target_item": row.target_item, "item_row": row.name})
        ewo.to_warehouse = wh
        ewo.stock_entry_received = se.name
    ewo.date_received = nowdate()
    ewo.save(ignore_permissions=True)   # validate(): pending, totals, status (allowed on the submitted work order)
    return {"status": TAB_STATUS.get(ewo.status, ewo.status), "received_qty": ewo.total_received,
            "outstanding": flt(ewo.total_qty) - flt(ewo.total_received)}

@frappe.whitelist()
def get_embroidery_transfers(status=None, search=None, scope=None, page=1, page_size=100, **kwargs):
    """
    Returns the list of Embroidery Transfers (Stock Transfer work orders), filtered by status,
    scope, and/or search query — every other tab's "Open orders" / "Created
    by me" dropdown actually narrows that tab's list; this one used to accept
    `scope` and silently ignore it, so switching the dropdown here had no
    effect at all and a fully Received transfer still showed under "Open".

    `status` (the tab's own Status dropdown) and `scope` are independent axes
    and can combine: `scope="mine"` narrows to transfers this user created,
    on top of whatever status is chosen. But an explicit `status` always wins
    over scope's own open/closed bucketing — picking "Received" from the
    Status dropdown must show Received transfers even while "Open orders" is
    still selected in the other dropdown, not silently intersect with it.
    """
    guard_tab("uniform")
    conditions = ["ewo.work_type = %(st)s"]
    values = {"st": STOCK_TRANSFER}

    if status == "Cancelled":
        conditions.append("ewo.docstatus = 2")
    elif status:
        conditions.append("ewo.docstatus = 1 AND ewo.status = %(status)s")
        values["status"] = EWO_STATUS.get(status, status)
    elif scope == "open":
        # "Open" here means still in progress — not yet fully received.
        conditions.append("ewo.docstatus = 1 AND ewo.status IN ('Open', 'Partially Received')")

    if scope == "mine":
        conditions.append("ewo.owner = %(me)s")
        values["me"] = frappe.session.user

    if search:
        conditions.append("""(ewo.name LIKE %(search)s OR sup.supplier_name LIKE %(search)s OR EXISTS (SELECT 1 FROM `tabEmbroidery Work Order Item` li
                             WHERE li.parent = ewo.name AND (li.item_code LIKE %(search)s OR li.target_item LIKE %(search)s)))""")
        values["search"] = f"%{search}%"

    # The page's custom date range ("from~to") narrows by date sent. "Last N days" is not
    # applied here: this tab has always listed every transfer.
    days = kwargs.get("days")
    if days and "~" in str(days):
        from erp_dacsinc_custom.order_flow_api import _from_date, _to_next
        conditions.append("ewo.date >= %(from_date)s AND ewo.date < %(to_next)s")
        values["from_date"], values["to_next"] = _from_date(days), _to_next(days)

    transfers = _paged_query(f"""
        SELECT ewo.name, ewo.total_qty AS qty, ewo.total_received AS received_qty, ewo.from_warehouse, ewo.wip_warehouse,
               ewo.to_warehouse, {_TAB_STATUS_SQL} AS status, ewo.date AS date_sent, ewo.date_received, ewo.stock_entry_sent,
               ewo.stock_entry_received, ewo.owner, ewo.full_piece_jobber AS supplier, sup.supplier_name, ewo.notes
        FROM `tabEmbroidery Work Order` ewo
        LEFT JOIN `tabSupplier` sup ON sup.name = ewo.full_piece_jobber
        WHERE {' AND '.join(conditions)}
        ORDER BY ewo.creation DESC
    """, values, page, page_size)
    # each transfer's item lines (several per transfer)
    names = [r.name for r in transfers["rows"]]
    lines = {}
    if names:
        for li in frappe.get_all("Embroidery Work Order Item", filters={"parent": ["in", names], "parenttype": EWO},
                                 fields=["name", "parent", "idx", "item_code as source_item", "target_item", "same_item",
                                         "ordered_qty as qty", "received_qty", "uom"],
                                 order_by="idx asc"):
            li.pending_qty = flt(flt(li.qty) - flt(li.received_qty), 6)
            lines.setdefault(li.parent, []).append(li)
    for r in transfers["rows"]:
        r["items"] = lines.get(r.name, [])
        r["source_item"] = r["items"][0].source_item if len(r["items"]) == 1 else ""
        r["target_item"] = r["items"][0].target_item if len(r["items"]) == 1 else ""
    _attach_creator_names(transfers["rows"])
    return transfers

@frappe.whitelist()
def get_transfer_receipts(transfer_id):
    """The row toggle on the Embroidery Transfers tab: the transfer's item lines and its receipt
    history (each receipt with its item, qty, warehouse and Stock Entry)."""
    guard_tab("uniform")
    return {
        "items": frappe.get_all("Embroidery Work Order Item",
            filters={"parent": transfer_id, "parenttype": EWO},
            fields=["name", "idx", "item_code as source_item", "target_item", "same_item", "ordered_qty as qty", "received_qty",
                    "pending_qty", "uom"],
            order_by="idx asc"),
        "receipts": frappe.get_all("Embroidery Work Order Receipt",
            filters={"parent": transfer_id, "parenttype": EWO},
            fields=["date", "qty", "to_warehouse", "stock_entry", "source_item", "target_item"], order_by="idx asc"),
    }


@frappe.whitelist()
def get_item_stock_details(item_code, warehouse):
    """Stock of an item in a warehouse for the transfer dialog: on hand, what is held for Sales
    Orders (with the documents), and what is free to send (net_available)."""
    guard_tab("uniform")  # exclusively invoked from that tab's transfer dialog
    actual, held, free, holds = _free_stock(item_code, warehouse)
    return {"actual_qty": actual, "held_qty": held, "holds": holds, "net_available": free,
            "stock_uom": frappe.db.get_value("Item", item_code, "stock_uom")}
