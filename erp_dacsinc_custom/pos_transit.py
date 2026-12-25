"""POS store stock through the Transit warehouse, in every direction (docs/pos-stock-transit.md):
store → HO, store → store, HO → store (for a store's request or without one).

A transfer that waited as a DRAFT moved and held nothing: the stock stayed in the sender's books, could be sold
or sent again, and accepting it late failed. Now it is ERPNext's "Add to Transit" pair of Stock Entries, made
only by this module:

  Send ........ sender → In Transit, SUBMITTED at once (the stock leaves the sender now)
  Approve ..... In Transit → where it was sent, by the one who receives it
  Reject ...... nothing moves; the sender takes it back
  Take back ... In Transit → the sender

- **Send To** (`custom_send_to`) decides who receives it: *HO (Offline)* / *Online* — the approver roles of Admin
  Settings › POS, both into the supply warehouse (VV Puram); *Store* — the store in `custom_transit_to`: its POS
  users, POS Admin or Warehouse Incharge (pos_request.can_accept's rule).
- Nobody receives what they sent themselves, except admins (System Manager, Super Admin, Admin: everything) and,
  into a store, POS Admin / Warehouse Incharge.
- HO's transfer for a store's request carries it in `custom_pos_request`; the RECEIPT carries ERPNext's own
  Material Request link, so the request counts what arrived, not what was sent (dispatch in pos_request.py).
- Every rule is checked here; the screen only shows what `can` says. The documents are written with
  ignore_permissions after that check. Shown on the POS Stock Requests & Transfers page, the POS Requests Board and the Stock Entry form.
- `custom_transit_status` on the sending entry is computed from the entries against it (recompute).
- `move_drafts` turns the drafts made before this into transfers in Transit.
"""

import frappe
from frappe import _
from frappe.utils import add_days, cint, escape_html, flt, get_url, now_datetime

HO, ONLINE = "HO (Offline)", "Online"
SEND_TO = (HO, ONLINE)
STORE = "Store"
ROLE_FIELDS = {HO: "pos_transit_ho_roles", ONLINE: "pos_transit_online_roles"}
# what the two fields start with (set_default_approvers)
START_ROLES = {HO: ("Admin", "Production Manager", "Warehouse Incharge", "Warhouse Executive", "POS Admin"),
			   ONLINE: ("Admin", "Production Manager", "Warehouse Incharge", "POS Admin")}
IN_TRANSIT, SHORT, REJECTED = "In Transit", "Short", "Rejected"
RECEIVED, TAKEN_BACK, SETTLED, CANCELLED = "Received", "Taken Back", "Settled", "Cancelled"
OPEN = (IN_TRANSIT, SHORT, REJECTED)
STATUSES = OPEN + (RECEIVED, TAKEN_BACK, SETTLED, CANCELLED)
WAREHOUSE_FIELD = "pos_transit_warehouse"
LATE_DAYS = 2
DONE_DAYS = 30
EPS = 0.0001


# ------------------------------------------------------------------ setup (after_migrate, idempotent)
def setup():
	ensure_fields()
	ensure_warehouse()


def ensure_fields():
	from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

	ro = {"read_only": 1, "no_copy": 1, "allow_on_submit": 1}
	create_custom_fields({"Stock Entry": [
		{"fieldname": "custom_send_to", "fieldtype": "Select", "label": "Send To", "bold": 1,
		 "options": "\n" + "\n".join(SEND_TO + (STORE,)), "insert_after": "custom_approved_by", "in_standard_filter": 1,
		 "depends_on": "eval:doc.custom_send_to", "read_only": 1, "no_copy": 1,
		 "description": "POS transfer through Transit: who receives it."},
		{"fieldname": "custom_transit_to", "fieldtype": "Link", "options": "Warehouse", "label": "Going To",
		 "insert_after": "custom_send_to", "depends_on": "eval:doc.custom_transit_to", "read_only": 1, "no_copy": 1},
		{"fieldname": "custom_pos_request", "fieldtype": "Link", "options": "Material Request", "label": "POS Request",
		 "insert_after": "custom_transit_to", "depends_on": "eval:doc.custom_pos_request", "read_only": 1, "no_copy": 1},
		{"fieldname": "custom_transit_status", "fieldtype": "Select", "label": "Transit Status",
		 "options": "\n" + "\n".join(STATUSES), "insert_after": "custom_pos_request", "in_standard_filter": 1,
		 "depends_on": "eval:doc.custom_transit_status", **ro},
		{"fieldname": "custom_transit_reason", "fieldtype": "Small Text", "label": "Rejection Reason",
		 "insert_after": "custom_transit_status", "depends_on": "eval:doc.custom_transit_reason", **ro},
	], "Stock Entry Detail": [
		{"fieldname": "custom_pos_request_item", "fieldtype": "Data", "label": "POS Request Item", "hidden": 1,
		 "insert_after": "material_request_item", "read_only": 1, "no_copy": 1},
	]}, update=True)


def ensure_warehouse():
	"""One warehouse of type Transit, on the supply warehouse's stock account, set in Admin Settings."""
	from erp_dacsinc_custom.pos_scope import pos_source_warehouse

	if not frappe.get_meta("Admin Settings").has_field(WAREHOUSE_FIELD) or transit_warehouse():
		return
	supply = pos_source_warehouse()
	if not supply:
		return
	company, account, parent = frappe.db.get_value("Warehouse", supply, ["company", "account", "parent_warehouse"])
	name = f"In Transit - {frappe.get_cached_value('Company', company, 'abbr')}"
	if not frappe.db.exists("Warehouse", name):
		if not frappe.db.exists("Warehouse Type", "Transit"):
			frappe.get_doc({"doctype": "Warehouse Type", "name": "Transit"}).insert(ignore_permissions=True)
		frappe.get_doc({"doctype": "Warehouse", "warehouse_name": "In Transit", "company": company, "account": account,
						"parent_warehouse": parent or None, "warehouse_type": "Transit"}).insert(ignore_permissions=True)
	frappe.db.set_single_value("Admin Settings", WAREHOUSE_FIELD, name)


def set_default_approvers(send_to=HO):
	"""Patches, once each: START_ROLES. A field that already has a role is left alone."""
	field = ROLE_FIELDS[send_to]
	if approver_roles(send_to):
		return
	for idx, role in enumerate([r for r in START_ROLES[send_to] if frappe.db.exists("Role", r)], 1):
		frappe.get_doc({"doctype": "Order Flow Tab Role", "parent": "Admin Settings", "parenttype": "Admin Settings",
						"parentfield": field, "idx": idx, "role": role}).insert(ignore_permissions=True)
	frappe.clear_document_cache("Admin Settings", "Admin Settings")


def transit_warehouse():
	if not frappe.get_meta("Admin Settings").has_field(WAREHOUSE_FIELD):
		return None
	return frappe.db.get_single_value("Admin Settings", WAREHOUSE_FIELD) or None


# ------------------------------------------------------------------ who
def _is_admin(user=None):
	from erp_dacsinc_custom.order_flow_permissions import is_admin

	return is_admin(user or frappe.session.user)


def _is_pos_admin(user=None):
	return "POS Admin" in frappe.get_roles(user or frappe.session.user)


def approver_roles(send_to):
	return frappe.get_all("Order Flow Tab Role", filters={"parenttype": "Admin Settings", "parent": "Admin Settings",
														  "parentfield": ROLE_FIELDS[send_to]}, pluck="role")


def approves(user=None):
	"""The Send To options this user approves."""
	user = user or frappe.session.user
	if _is_admin(user):
		return list(SEND_TO)
	roles = set(frappe.get_roles(user))
	return [s for s in SEND_TO if roles & set(approver_roles(s))]


def _handles_ho(user=None):
	"""Sends HO's stock to the stores, and sees every store transfer: admins, POS Admin, Warehouse Incharge and the
	approvers of store requests (Admin Settings › POS › Approver Roles)."""
	from erp_dacsinc_custom.pos_request import accepts_any, is_approver

	return _is_admin(user) or accepts_any(user) or is_approver(user)


def store_options(user=None):
	"""[(warehouse, label)] of the stores this user sends from: a POS Store Manager theirs, POS Admin / admins any."""
	from erp_dacsinc_custom.pos_scope import all_store_warehouses, store_manager_warehouses

	user = user or frappe.session.user
	mine = store_manager_warehouses(user)
	if mine is None:
		mine = all_store_warehouses() if (_is_admin(user) or _is_pos_admin(user)) else []
	mine = set(mine) & set(all_store_warehouses())  # not the switched-off POS counters
	return sorted(((w, _label(w)) for w in mine), key=lambda x: x[1])


def _label(warehouse):
	"""What people call it: "Varthur store" (from the store name "Dac's Inc – Varthur"), "HO" for the supply warehouse."""
	from erp_dacsinc_custom.pos_request import _store_labels

	if not hasattr(frappe.local, "pos_labels"):
		frappe.local.pos_labels = {w: _("{0} store").format(label.split(" – ")[-1].strip()) for w, label in _store_labels().items()}
	return frappe.local.pos_labels.get(warehouse) or (_("HO") if warehouse == _supply() else warehouse)


def sources(user=None):
	"""Where this user may send from (and take back into): their stores and, for HO's people, the supply warehouse."""
	from erp_dacsinc_custom.pos_request import accepts_any

	out = {w for w, _l in store_options(user)}
	if _is_admin(user) or accepts_any(user):
		out.add(_supply())
	return out - {None}


def looks_at(user=None):
	"""Who only looks, no buttons: "all" for Production Assistant (requests and transfers into a store), the warehouses of their
	own stores for a POS User who isn't its manager, else None."""
	from erp_dacsinc_custom.pos_scope import _user_stores, all_store_warehouses, store_warehouses

	user = user or frappe.session.user
	roles = set(frappe.get_roles(user))
	if _handles_ho(user):
		return None
	if "Production Assistant" in roles:
		return "all"
	if "POS User" in roles and "POS Store Manager" not in roles:
		return set(store_warehouses(_user_stores(user))) & set(all_store_warehouses())
	return None


def _viewer(user=None):
	"""What this user sees: transfers from / to `stores`, those of the `send_to` they approve, every transfer into a
	store when `ho` or `all`. `stores` and `all` only show; what may be done comes from sources / _receives."""
	look = looks_at(user)
	return frappe._dict(stores={w for w, _l in store_options(user)} | (look if isinstance(look, set) else set()), all=look == "all", send_to=set(approves(user)), ho=_handles_ho(user),
						sources=sources(user))


def _check_ready():
	from erp_dacsinc_custom.pos_scope import pos_source_warehouse

	transit, supply = transit_warehouse(), pos_source_warehouse()
	if not transit or not supply:
		frappe.throw(_("Set the Transit Warehouse in Admin Settings › POS first."), title=_("Not set up"))
	return transit, supply


# ------------------------------------------------------------------ stock at the store
def available(items, warehouse):
	"""{item: qty that can be sent}: from a store, on hand less what its POS bills of the open shift already sold (they
	leave the books only when the shift is closed); from HO, what is free there (pos_request._free_at: not held for
	Sales Orders)."""
	if warehouse == _supply():
		from erp_dacsinc_custom.pos_request import _free_at

		free = _free_at(items, warehouse)
		return {i: flt(free.get(i)) for i in set(items) if i}
	from erpnext.accounts.doctype.pos_invoice.pos_invoice import get_pos_reserved_qty

	items = sorted({i for i in items if i})
	if not items:
		return {}
	out = {b.item_code: flt(b.actual_qty) for b in frappe.get_all(
		"Bin", filters={"item_code": ["in", items], "warehouse": warehouse}, fields=["item_code", "actual_qty"])}
	return {i: max(0.0, out.get(i, 0) - flt(get_pos_reserved_qty(i, warehouse))) if out.get(i) else 0.0 for i in items}


def _require_source(warehouse):
	if warehouse not in sources():
		frappe.throw(_("You can send stock only from your own store."), frappe.PermissionError, title=_("Not allowed"))


@frappe.whitelist()
@frappe.validate_and_sanitize_search_inputs
def item_query(doctype, txt, searchfield, start, page_len, filters):
	"""Item picker of the Send dialog: only items the store has, with the qty."""
	warehouse = (filters or {}).get("warehouse")
	_require_source(warehouse)
	words = (txt or "").split()
	cond = "".join(f""" and (i.name like %(t{n})s or i.item_name like %(t{n})s
		or exists (select 1 from `tabItem Barcode` b where b.parent = i.name and b.barcode like %(t{n})s))"""
				   for n in range(len(words)))
	return frappe.db.sql(f"""select i.name, i.item_name, concat(trim(bin.actual_qty) + 0, ' ', i.stock_uom)
		from tabBin bin join tabItem i on i.name = bin.item_code
		where bin.warehouse = %(wh)s and bin.actual_qty > 0 and i.disabled = 0 {cond}
		order by i.name limit %(limit)s offset %(start)s""",
						 {"wh": warehouse, "limit": cint(page_len), "start": cint(start),
						  **{f"t{n}": f"%{w}%" for n, w in enumerate(words)}})


def item_of_barcode(barcode):
	barcode = barcode.strip()
	item_code = frappe.db.get_value("Item Barcode", {"barcode": barcode}, "parent") or \
		(barcode if frappe.db.exists("Item", barcode) else None)
	if not item_code:
		frappe.throw(_("No item has the barcode {0}.").format(frappe.bold(escape_html(barcode))), title=_("Not found"))
	return item_code


@frappe.whitelist()
def item_stock(warehouse, item_code=None, barcode=None):
	"""One item of the Send dialog, picked or scanned: what the store can send of it."""
	_require_source(warehouse)
	if barcode and not item_code:
		item_code = item_of_barcode(barcode)
	name, uom = frappe.db.get_value("Item", item_code, ["item_name", "stock_uom"]) or (None, None)
	return {"item_code": item_code, "item_name": name, "uom": uom, "available": available([item_code], warehouse).get(item_code, 0)}


# ------------------------------------------------------------------ actions
def _save(se, source):
	"""Insert and submit one of this module's entries. The user was checked by the caller."""
	from erp_dacsinc_custom.stock_entry_source import stamp

	stamp(se, source)
	se.flags.pos_transit = True
	se.flags.ignore_permissions = True
	se.insert()
	se.submit()
	return se


def _destination(warehouse, send_to):
	"""(Send To, warehouse it goes to) of the Send dialog's choice: HO (Offline) / Online, or a store's warehouse."""
	from erp_dacsinc_custom.pos_scope import all_store_warehouses

	supply = _supply()
	if send_to in SEND_TO and warehouse != supply:
		return send_to, supply
	if send_to in all_store_warehouses() and send_to != warehouse:
		return STORE, send_to
	frappe.throw(_("Choose where to send it."), title=_("Send To"))


@frappe.whitelist(methods=["POST"])
def send(warehouse, send_to, items, remarks=None):
	"""Send stock: it leaves the sender's books now and waits in Transit for the one who receives it.
	send_to: HO (Offline) / Online, or the warehouse of the store it goes to."""
	_check_ready()
	_require_source(warehouse)
	kind, target = _destination(warehouse, send_to)
	want = {}
	for r in frappe.parse_json(items) or []:
		if not r.get("item_code"):
			continue
		if flt(r.get("qty")) <= EPS:
			frappe.throw(_("Enter a quantity for {0}.").format(frappe.bold(r["item_code"])))
		want[r["item_code"]] = want.get(r["item_code"], 0) + flt(r["qty"])
	if not want:
		frappe.throw(_("Add at least one item."))
	have = available(want, warehouse)
	short = [_("{0}: you entered {1}, there are {2} to send").format(frappe.bold(i), f"{q:g}", f"{have.get(i, 0):g}")
			 for i, q in want.items() if q > have.get(i, 0) + EPS]
	if short:
		note = _("Stock held for Sales Orders doesn't count.") if warehouse == _supply() else \
			_("Bills of a POS shift that is still open are already taken off.")
		frappe.throw("<br>".join(short) + "<br><br>" + note, title=_("Not enough stock"))
	rows = [{"item_code": i, "qty": q, "uom": frappe.get_cached_value("Item", i, "stock_uom"), "conversion_factor": 1}
			for i, q in want.items()]
	return {"name": send_rows(warehouse, kind, target, rows, remarks).name}


def send_rows(warehouse, kind, target, rows, remarks=None, request=None):
	"""The sending entry, submitted. The caller checked the user and the stock (pos_request.dispatch, send)."""
	transit, _s = _check_ready()
	se = frappe.new_doc("Stock Entry")
	se.update({"stock_entry_type": "Material Transfer", "purpose": "Material Transfer", "add_to_transit": 1,
			   "company": frappe.db.get_value("Warehouse", warehouse, "company"), "from_warehouse": warehouse,
			   "to_warehouse": transit, "custom_send_to": kind, "custom_transit_to": target, "custom_pos_request": request,
			   "custom_transit_status": IN_TRANSIT, "remarks": (remarks or "").strip() or None})
	for r in rows:
		se.append("items", {**r, "s_warehouse": warehouse, "t_warehouse": transit})
	_save(se, "POS Transit: Send")
	_tell_receivers(se)
	return se


def _get(name, *status):
	"""The sending entry, locked so two clicks can't both move the same stock."""
	frappe.db.get_value("Stock Entry", name, "name", for_update=True)
	doc = frappe.get_doc("Stock Entry", name)
	if not doc.get("custom_send_to") or doc.docstatus != 1:
		frappe.throw(_("{0} is not a POS transfer in Transit.").format(name))
	if doc.custom_transit_status not in status:
		frappe.throw(_("{0} is already {1}. Refresh the list.").format(name, frappe.bold(_(doc.custom_transit_status))),
					 title=_("Already done"))
	return doc


def _moves(names):
	"""{sending entry: {row: {"got": qty, "back": qty, "off": qty}}}: received, taken back, written off."""
	out = {}
	if not names:
		return out
	for r in frappe.db.sql("""select d.against_stock_entry p, d.ste_detail r, se.purpose, d.t_warehouse = o.from_warehouse back,
			sum(d.transfer_qty) q
		from `tabStock Entry Detail` d join `tabStock Entry` se on se.name = d.parent
		join `tabStock Entry` o on o.name = d.against_stock_entry
		where se.docstatus = 1 and d.against_stock_entry in %(n)s group by 1, 2, 3, 4""", {"n": tuple(names)}, as_dict=True):
		row = out.setdefault(r.p, {}).setdefault(r.r, {"got": 0.0, "back": 0.0, "off": 0.0})
		row["off" if r.purpose == "Material Issue" else "back" if r.back else "got"] += flt(r.q)
	return out


def _supply():
	from erp_dacsinc_custom.pos_scope import pos_source_warehouse

	return pos_source_warehouse()


def _left(doc, moves=None):
	moves = (moves if moves is not None else _moves([doc.name])).get(doc.name, {})
	return {d.name: max(0.0, flt(d.transfer_qty) - sum(moves.get(d.name, {}).values())) for d in doc.items}


def _move_out(doc, target, qtys, source, purpose="Material Transfer", remarks=None, received=False):
	"""An entry out of Transit against `doc`: qtys {row: qty}, never more than is left there. received: it reaches the
	store that asked for it, so its rows count towards the request (ERPNext's Material Request link)."""
	left, qtys = _left(doc), frappe.parse_json(qtys) if qtys else None
	se = frappe.new_doc("Stock Entry")
	se.update({"stock_entry_type": purpose, "purpose": purpose, "company": doc.company, "outgoing_stock_entry": doc.name,
			   "from_warehouse": doc.to_warehouse, "to_warehouse": target, "remarks": remarks})
	for d in doc.items:
		qty = left[d.name] if qtys is None else flt(qtys.get(d.name))
		if qty < -EPS or qty > left[d.name] + EPS:
			frappe.throw(_("{0}: enter between 0 and {1}, what is in Transit.").format(
				frappe.bold(d.item_code), f"{left[d.name]:g}"), title=_("Quantity"))
		if qty > EPS:
			se.append("items", {"item_code": d.item_code, "qty": qty, "uom": d.stock_uom, "stock_uom": d.stock_uom,
								"conversion_factor": 1, "s_warehouse": doc.to_warehouse, "t_warehouse": target,
								"against_stock_entry": doc.name, "ste_detail": d.name,
								**({"material_request": doc.custom_pos_request, "material_request_item": d.custom_pos_request_item}
								   if received and doc.get("custom_pos_request") and d.get("custom_pos_request_item") else {})})
	if not se.items:
		frappe.throw(_("Every quantity is 0, so there is nothing to do."))
	return _save(se, source)


def compute_status(doc):
	if doc.docstatus == 2:
		return CANCELLED
	moves = _moves([doc.name]).get(doc.name, {})
	left = sum(_left(doc, {doc.name: moves}).values())
	got, back, off = (sum(m[k] for m in moves.values()) for k in ("got", "back", "off"))
	if left > EPS:
		# only reject() writes the reason: a take back that is cancelled leaves the transfer rejected
		if doc.get("custom_transit_reason") and got <= EPS:
			return REJECTED
		return SHORT if got + back + off > EPS else IN_TRANSIT
	if back <= EPS and off <= EPS:
		return RECEIVED
	return TAKEN_BACK if got <= EPS and off <= EPS else SETTLED


def recompute(name):
	doc = frappe.get_doc("Stock Entry", name)
	status = compute_status(doc)
	if status != doc.get("custom_transit_status"):
		doc.db_set("custom_transit_status", status)
	if doc.get("custom_pos_request"):
		from erp_dacsinc_custom.pos_request import refresh_status

		refresh_status([doc.custom_pos_request])
	return status


def _receives(send_to, target, owner, me=None):
	"""(may this user receive / reject it, is it only their own sending that stops them)."""
	from erp_dacsinc_custom.pos_request import accepts_any, is_store_user

	user = frappe.session.user
	if _is_admin(user):
		return True, False
	if send_to == STORE:
		if accepts_any(user):
			return True, False
		able = is_store_user({target}, user)
	else:
		able = send_to in (me.send_to if me else approves(user))
	return able and owner != user, able and owner == user


def _require_receiver(doc):
	ok, own = _receives(doc.custom_send_to, _target(doc), doc.owner)
	if own:
		frappe.throw(_("You sent this yourself, so someone else must check it."), frappe.PermissionError,
					 title=_("Not your own transfer"))
	if not ok:
		msg = _("Only {0} receives this: a POS user there, POS Admin or Warehouse Incharge.").format(_label(_target(doc))) \
			if doc.custom_send_to == STORE else \
			_("Only the {0} approvers approve this (Admin Settings › POS).").format(doc.custom_send_to)
		frappe.throw(msg, frappe.PermissionError, title=_("Not allowed"))


def _target(doc):
	return doc.get("custom_transit_to") or _supply()


@frappe.whitelist(methods=["POST"])
def approve(name, qtys=None):
	"""What really arrived goes where it was sent. Less than sent → Short: the rest stays in Transit."""
	doc = _get(name, IN_TRANSIT, SHORT)
	_require_receiver(doc)
	se = _move_out(doc, _target(doc), qtys, "POS Transit: Receive", received=True)
	se.db_set("custom_approved_by", frappe.session.user)
	doc.db_set("custom_approved_by", frappe.session.user)
	status = recompute(name)
	_tell_sender(doc, "short" if status == SHORT else "approved")
	return {"name": se.name, "status": status}


@frappe.whitelist(methods=["POST"])
def reject(name, reason):
	doc = _get(name, IN_TRANSIT)
	_require_receiver(doc)
	reason = (reason or "").strip()
	if not reason:
		frappe.throw(_("Give the reason, so the sender knows why."))
	doc.db_set({"custom_transit_status": REJECTED, "custom_transit_reason": reason})
	doc.add_comment("Info", _("Rejected: {0}").format(escape_html(reason)))
	_tell_sender(doc, "rejected")
	return {"status": REJECTED}


def _is_sender(from_warehouse, me=None):
	"""Belongs to the place it was sent from: takes it back, cancels it. HO's request approvers send for HO too."""
	return from_warehouse in (me.sources if me else sources()) or (from_warehouse == _supply() and (me.ho if me else _handles_ho()))


@frappe.whitelist(methods=["POST"])
def take_back(name, qtys=None):
	"""The sender has the pieces again (rejected, or found after a short receipt): Transit → the sender."""
	doc = _get(name, REJECTED, SHORT)
	if not _is_sender(doc.from_warehouse):
		frappe.throw(_("Only the one who sent it takes it back."), frappe.PermissionError, title=_("Not allowed"))
	se = _move_out(doc, doc.from_warehouse, qtys, "POS Transit: Take back")
	status = recompute(name)
	_tell_receivers(doc, "taken_back")
	return {"name": se.name, "status": status}


@frappe.whitelist(methods=["POST"])
def cancel_send(name):
	doc = _get(name, IN_TRANSIT)
	if doc.owner != frappe.session.user and not _is_sender(doc.from_warehouse):
		frappe.throw(_("Only the one who sent it cancels it."), frappe.PermissionError, title=_("Not allowed"))
	doc.flags.ignore_permissions = True
	doc.cancel()
	_tell_receivers(doc, "cancelled")
	return {"status": CANCELLED}


# ------------------------------------------------------------------ Stock Entry hooks: no other way through Transit
def guard_entry(doc, method=None):
	"""before_validate. (1) Transit stock is moved only by this module. (2) Stock goes from or to a POS store — store →
	HO, store → store, HO → store — only through Transit. A draft made before this may still be finished."""
	if doc.flags.pos_transit or doc.docstatus == 2:
		return
	transit = transit_warehouse()
	if not transit:
		return
	from erp_dacsinc_custom.pos_scope import all_store_warehouses

	rows = [(d.get("s_warehouse") or doc.get("from_warehouse"), d.get("t_warehouse") or doc.get("to_warehouse"))
			for d in doc.get("items") or []]
	if any(transit in pair for pair in rows):
		frappe.throw(_("The Transit warehouse is used only by the POS Stock Requests & Transfers page: receive, reject or take back there, or with "
					   "the buttons on the transfer that was sent."), title=_("Use POS Stock Requests & Transfers"))
	if (doc.get("purpose") or doc.get("stock_entry_type")) != "Material Transfer":
		return
	places = set(all_store_warehouses()) | {_supply()}
	targets = {t for s, t in rows if s in places and t in places and s != t}
	if doc.is_new():
		before = set()
	else:
		before = set(frappe.get_all("Stock Entry Detail", filters={"parent": doc.name}, pluck="t_warehouse"))
	if targets - before:
		frappe.throw(_("Stock to or from a POS store is sent from the POS Stock Requests & Transfers page (Send stock, or Send to store on a "
					   "request). It then leaves the sender at once and waits in Transit until it is received."),
					 title=_("Use POS Stock Requests & Transfers"))


def guard_cancel(doc, method=None):
	"""before_cancel: a sending entry with stock already approved / taken back can't be cancelled under it."""
	if doc.get("custom_send_to") and frappe.db.exists(
			"Stock Entry Detail", {"against_stock_entry": doc.name, "docstatus": 1}):
		frappe.throw(_("Part of this transfer was already received or taken back, so it can't be cancelled."))


def after_cancel(doc, method=None):
	"""on_cancel: of the sending entry, or of an entry against it → the status follows."""
	if doc.get("custom_send_to"):
		doc.db_set("custom_transit_status", CANCELLED)
	elif doc.get("outgoing_stock_entry") and frappe.db.get_value("Stock Entry", doc.outgoing_stock_entry, "custom_send_to"):
		recompute(doc.outgoing_stock_entry)


# ------------------------------------------------------------------ the board (pos_request.get_board) and the form
# tile → the transfers under it; "done" joins the board's Received tile
TABS = {
	"to_ho": {"label": "To HO (Offline)", "status": (IN_TRANSIT,), "send_to": HO},
	"to_online": {"label": "To Online", "status": (IN_TRANSIT,), "send_to": ONLINE},
	"to_store": {"status": (IN_TRANSIT,), "send_to": STORE},
	"short": {"label": "Short / Rejected", "status": (SHORT, REJECTED)},
	"done": {"status": (RECEIVED, TAKEN_BACK, SETTLED)},
}


def words_of(search):
	return (search or "").lower().split()


def item_words(items):
	"""{item code: "code name barcodes"} in lower case, for the search box."""
	items = list({i for i in items if i})
	out = {i.name: f"{i.name} {i.item_name}".lower() for i in frappe.get_all("Item", filters={"name": ["in", items or [""]]},
																			  fields=["name", "item_name"])}
	for b in frappe.get_all("Item Barcode", filters={"parent": ["in", items or [""]]}, fields=["parent", "barcode"]):
		out[b.parent] = f"{out.get(b.parent, '')} {(b.barcode or '').lower()}"
	return out


def _search(heads, search):
	"""Every typed word must be in the transfer: its number or a receipt's, request, from, to, status, sender, receiver,
	note, reason, or an item's code / name / barcode."""
	words = words_of(search)
	if not words or not heads:
		return heads
	names, text = [h.name for h in heads], {}
	lines = frappe.get_all("Stock Entry Detail", filters={"parent": ["in", names]}, fields=["parent", "item_code"])
	items = item_words(r.item_code for r in lines)
	for r in lines:
		text.setdefault(r.parent, []).append(items.get(r.item_code) or r.item_code)
	for r in frappe.get_all("Stock Entry", filters={"outgoing_stock_entry": ["in", names], "docstatus": 1},
							fields=["name", "owner", "outgoing_stock_entry"]):
		text.setdefault(r.outgoing_stock_entry, []).append(f"{r.name} {frappe.utils.get_fullname(r.owner)}")
	for h in heads:
		text.setdefault(h.name, []).extend(str(x) for x in (
			h.name, h.request, h.from_warehouse, _label(h.from_warehouse), h.target, _label(h.target), h.send_to, h.status, h.remarks,
			h.reason, h.owner, frappe.utils.get_fullname(h.owner)) if x)
	return [h for h in heads if all(w in " ".join(text[h.name]).lower() for w in words)]


def board(store=None, search=None):
	"""{tile: [transfer heads]}, or None for someone with no part in it. A store sees what it sent and what comes to
	it, an approver those of their Send To, HO's people every store transfer, POS Admin / admins all; finished ones of
	the last DONE_DAYS, or of any time when searching."""
	me = _viewer()
	if not frappe.db.has_column("Stock Entry", "custom_transit_to") or not (me.stores or me.send_to or me.ho or me.all):
		return None
	heads = _heads(me, ("1 = 1" if words_of(search) else "(se.custom_transit_status in %(open)s or se.modified >= %(since)s)")
				   + (" and %(store)s in (se.from_warehouse, se.custom_transit_to)" if store else ""), {"store": store})
	heads = _search(heads, search)
	return {k: [h for h in heads if h.status in t["status"] and t.get("send_to") in (None, h.send_to)] for k, t in TABS.items()}


def _heads(me, cond, params):
	return frappe.db.sql(f"""select se.name, se.from_warehouse, ifnull(se.custom_transit_to, %(supply)s) target, se.custom_send_to send_to,
			se.custom_pos_request request, se.custom_transit_status status, se.custom_transit_reason reason, se.owner,
			se.creation, se.modified, se.remarks
		from `tabStock Entry` se where se.docstatus = 1 and ifnull(se.custom_send_to, '') != ''
			and (se.from_warehouse in %(stores)s or se.custom_transit_to in %(stores)s or se.custom_send_to in %(mine)s) and {cond}
		order by se.creation""", {"stores": tuple(me.stores) or ("",), "supply": _supply(),
								  "mine": tuple(me.send_to) + ((STORE,) if me.ho or me.all else ()) or ("",),
								  "open": OPEN, "since": add_days(now_datetime(), -DONE_DAYS), **params}, as_dict=True)


def is_late(h):
	return h.status in OPEN and (now_datetime() - h.creation).days >= LATE_DAYS


def board_rows(heads):
	return _rows(heads, _viewer())


def send_options():
	"""What the Send dialog needs, or None when this user can't send. Each place it can go from, and to."""
	from erp_dacsinc_custom.pos_scope import all_store_warehouses

	mine = sources()
	if not mine or not transit_warehouse():
		return None
	opt = lambda w: {"value": w, "label": _label(w)}
	by_label = lambda ws: sorted((opt(w) for w in ws), key=lambda x: x["label"])
	return {"from": by_label(mine - {_supply()}) + ([opt(_supply())] if _supply() in mine else []),
			"ho": _supply(), "to_ho": list(SEND_TO), "to_store": by_label(all_store_warehouses())}


def filter_stores(me=None):
	from erp_dacsinc_custom.pos_scope import all_store_warehouses

	me = me or _viewer()
	return sorted(({"value": w, "label": _label(w)} for w in all_store_warehouses() if me.send_to or me.ho or me.all or w in me.stores),
				  key=lambda s: s["label"])


@frappe.whitelist()
def get_send_options():
	return send_options()


@frappe.whitelist()
def get_transfer(name):
	"""One transfer for the Stock Entry form: the board's row, with what this user may do."""
	heads = _heads(_viewer(), "se.name = %(name)s", {"name": name})
	return board_rows(heads)[0] if heads else None


def _rows(heads, me):
	names = [h.name for h in heads]
	if not names:
		return []
	moves, lines, log = _moves(names), {}, {}
	for d in frappe.get_all("Stock Entry Detail", filters={"parent": ["in", names]}, order_by="idx",
							fields=["parent", "name", "item_code", "item_name", "transfer_qty", "stock_uom"]):
		lines.setdefault(d.parent, []).append(d)
	source = {h.name: h.from_warehouse for h in heads}
	for m in frappe.db.sql("""select distinct d.against_stock_entry p, se.name, se.purpose, d.t_warehouse t, se.owner, se.creation, se.remarks
		from `tabStock Entry Detail` d join `tabStock Entry` se on se.name = d.parent
		where se.docstatus = 1 and d.against_stock_entry in %(n)s order by se.creation""", {"n": tuple(names)}, as_dict=True):
		kind = "write_off" if m.purpose == "Material Issue" else "take_back" if m.t == source[m.p] else "approve"
		log.setdefault(m.p, []).append({"name": m.name, "kind": kind, "by": frappe.utils.get_fullname(m.owner), "on": m.creation,
										"note": m.remarks if kind == "write_off" else None})
	user, out = frappe.session.user, []
	for h in heads:
		mv, items = moves.get(h.name, {}), []
		for d in lines.get(h.name, []):
			m = mv.get(d.name, {"got": 0, "back": 0, "off": 0})
			items.append({"row": d.name, "item_code": d.item_code, "item_name": d.item_name, "uom": d.stock_uom, "sent": flt(d.transfer_qty),
						  "received": m["got"], "back": m["back"], "off": m["off"],
						  "left": max(0.0, flt(d.transfer_qty) - m["got"] - m["back"] - m["off"])})
		receives, own = _receives(h.send_to, h.target, h.owner, me)
		sender = _is_sender(h.from_warehouse, me)
		waiting = h.status in (IN_TRANSIT, SHORT)
		out.append({
			"kind": "transit", "to_store": h.send_to == STORE, "supply": h.target, "modified": h.modified,
			**{k: h[k] for k in ("name", "send_to", "status", "reason", "remarks", "request")},
			"store": _label(h.from_warehouse), "to": _label(h.target) if h.send_to == STORE else h.send_to,
			"by": frappe.utils.get_fullname(h.owner), "on": h.creation, "days": (now_datetime() - h.creation).days, "late": is_late(h),
			"items": items, "log": log.get(h.name, []), "own": own and waiting,
			"can": {
				"approve": receives and waiting, "reject": receives and h.status == IN_TRANSIT,
				"take_back": h.status in (REJECTED, SHORT) and sender,
				"cancel": h.status == IN_TRANSIT and (h.owner == user or sender),
				"change_send_to": h.status == IN_TRANSIT and h.send_to != STORE and (h.send_to in me.send_to or sender),
			},
		})
	return out


# ------------------------------------------------------------------ a store's request (pos_request.py): what is on its way
def request_in_transit(request):
	"""({request row: stock qty still in Transit}, [open sending entries]) of HO's transfers for a store's request."""
	pending, names = {}, []
	for r in frappe.get_all("Stock Entry", filters={"custom_pos_request": request, "docstatus": 1,
													"custom_transit_status": ["in", OPEN]}, pluck="name", order_by="creation"):
		doc = frappe.get_doc("Stock Entry", r)
		left = _left(doc)
		names.append(r)
		for d in doc.items:
			if d.get("custom_pos_request_item"):
				pending[d.custom_pos_request_item] = pending.get(d.custom_pos_request_item, 0) + left[d.name]
	return pending, names


# ------------------------------------------------------------------ drafts made before Transit
def _drafts():
	"""[(name, from, to)] draft transfers store → HO, store → store or HO → store: the ones guard_entry no longer lets
	anyone make."""
	from erp_dacsinc_custom.pos_scope import all_store_warehouses

	places = tuple(set(all_store_warehouses()) | {_supply() or ""})
	out = {}
	for r in frappe.db.sql("""select se.name, d.s_warehouse s, d.t_warehouse t from `tabStock Entry` se join `tabStock Entry Detail` d
		on d.parent = se.name where se.docstatus = 0 and se.purpose = 'Material Transfer' and d.s_warehouse in %(p)s
		and d.t_warehouse in %(p)s and d.s_warehouse != d.t_warehouse group by 1, 2, 3 order by se.creation""", {"p": places}, as_dict=True):
		out.setdefault(r.name, set()).add((r.s, r.t))
	return [(n, *next(iter(v))) for n, v in out.items() if len(v) == 1]


def movable_drafts():
	"""_drafts() this user may move into Transit: the ones they made or their store sends (cancel_send's rule); admins all."""
	drafts = _drafts()
	if _is_admin():
		return drafts
	owner = dict(frappe.get_all("Stock Entry", filters={"name": ["in", [d[0] for d in drafts] or [""]]}, fields=["name", "owner"], as_list=True))
	return [d for d in drafts if owner.get(d[0]) == frappe.session.user or _is_sender(d[1])]


@frappe.whitelist(methods=["POST"])
def move_drafts(name=None):
	"""POS Stock Requests & Transfers page, by whoever made the draft, its sending store or an admin: turn the old drafts into transfers in Transit — the same Stock Entry, submitted from the
	sender into Transit, with its number, sender and date of making kept. What the sender no longer has can't be moved:
	that qty is taken off (written in a comment); a draft with nothing left stays a draft. Tells nobody by mail."""
	mine = [d for d in movable_drafts() if not name or d[0] == name]
	if not mine and not _is_admin():
		frappe.throw(_("Only the one who made this draft, or the store it is sent from, moves it to Transit."),
					 frappe.PermissionError, title=_("Not allowed"))
	_check_ready()
	out = {"moved": [], "less": [], "left": []}
	for name, source, target in mine:
		frappe.db.savepoint("move_draft")
		try:
			less = _move_draft(name, source, target)
		except Exception as e:
			frappe.db.rollback(save_point="move_draft")
			frappe.clear_last_message()
			out["left"].append({"name": name, "why": frappe.utils.strip_html(str(e))[:200]})
			continue
		out["less" if less else "moved"].append({"name": name, "less": less})
	return out


def _move_draft(name, source, target):
	transit, supply = _check_ready()
	doc = frappe.get_doc("Stock Entry", name)
	have = available([d.item_code for d in doc.items], source)
	if source == supply:  # what HO has free leaves out drafts for store requests, this one included: add it back
		for d in doc.items:
			if d.get("material_request"):
				have[d.item_code] = have.get(d.item_code, 0) + flt(d.transfer_qty)
	rows, less = [], []
	for d in doc.items:
		cf, need = flt(d.conversion_factor) or 1, flt(d.qty) * (flt(d.conversion_factor) or 1)
		qty = min(need, max(0.0, have.get(d.item_code, 0)))
		have[d.item_code] = have.get(d.item_code, 0) - qty
		if qty + EPS < need:
			less.append(f"{d.item_code}: {need:g} → {qty:g}")
		if qty <= EPS:
			continue
		d.qty, d.t_warehouse = qty / cf, transit
		if d.get("material_request") and d.get("material_request_item"):
			doc.custom_pos_request, d.custom_pos_request_item = d.material_request, d.material_request_item
			d.material_request = d.material_request_item = None
		rows.append(d)
	if not rows:
		frappe.throw(_("{0} no longer has any of this stock.").format(_label(source)))
	doc.set("items", rows)
	doc.update({"from_warehouse": source, "to_warehouse": transit, "add_to_transit": 1, "set_posting_time": 0,
				"custom_send_to": HO if target == supply else STORE, "custom_transit_to": target, "custom_transit_status": IN_TRANSIT})
	doc.flags.pos_transit = True
	doc.flags.ignore_permissions = True
	doc.save()
	doc.submit()
	doc.add_comment("Info", _("Moved to Transit from an old draft.") + (
		" " + _("Not in {0} any more, so taken off: {1}").format(_label(source), escape_html("; ".join(less))) if less else ""))
	return less


@frappe.whitelist(methods=["POST"])
def change_send_to(name, send_to):
	"""HO (Offline) ⇄ Online while it waits: the store chose the wrong one, or it came from an old draft."""
	doc = _get(name, IN_TRANSIT)
	if doc.custom_send_to not in SEND_TO or send_to not in SEND_TO:
		frappe.throw(_("Only a transfer to HO can be changed between HO (Offline) and Online."))
	if doc.custom_send_to not in approves() and not _is_sender(doc.from_warehouse):
		frappe.throw(_("Only its approver or the store that sent it changes this."), frappe.PermissionError, title=_("Not allowed"))
	if send_to != doc.custom_send_to:
		frappe.db.set_value("Stock Entry", name, "custom_send_to", send_to)
		doc.add_comment("Info", _("Send To changed: {0} → {1}").format(doc.custom_send_to, send_to))
		doc.custom_send_to = send_to
		_tell_receivers(doc)
	return {"send_to": send_to}


# ------------------------------------------------------------------ notifications: bell + mail
def _users_with(roles):
	return [u for u in set(frappe.get_all("Has Role", filters={"parenttype": "User", "role": ["in", list(roles) or [""]]}, pluck="parent"))
			if u not in ("Administrator", "Guest") and frappe.db.get_value("User", u, "enabled")]


def _receivers(doc, exclude=None):
	"""Who receives it: the approver roles of its Send To, or the POS users of the store it goes to and whoever raised
	the request. Nobody there: the Admin role — so a transfer never waits unseen."""
	from erp_dacsinc_custom.pos_scope import store_manager_warehouses

	if doc.custom_send_to != STORE:
		users = _users_with(approver_roles(doc.custom_send_to))
	else:
		profiles = frappe.get_all("POS Profile", filters={"warehouse": doc.custom_transit_to, "disabled": 0}, pluck="name")
		users = [u for u in set(frappe.get_all("POS Profile User", filters={"parent": ["in", profiles or [""]]}, pluck="user"))
				 if store_manager_warehouses(u) is not None and frappe.db.get_value("User", u, "enabled")]
		if doc.get("custom_pos_request"):
			users.append(frappe.db.get_value("Material Request", doc.custom_pos_request, "owner"))
	return sorted(set(users or _users_with(["Admin"])) - {exclude, "Administrator", "Guest", None})


def _notify(users, doc, title, note, items=True):
	"""Bell notification and mail to each user, after the change is saved."""
	users = [u for u in dict.fromkeys(users) if u and u not in ("Administrator", "Guest")]
	if users:
		frappe.enqueue("erp_dacsinc_custom.pos_transit._deliver", queue="short", enqueue_after_commit=True, users=users,
					   name=doc.name, title=title, note=note, sender=frappe.session.user, items=items)


def _deliver(users, name, title, note, sender=None, items=True):
	from erp_dacsinc_custom import pos_notify as N

	doc = frappe.get_doc("Stock Entry", name)
	store, to = _label(doc.from_warehouse), _label(_target(doc)) if doc.custom_send_to == STORE else doc.custom_send_to
	emails = []
	for u in users:
		email, enabled = frappe.db.get_value("User", u, ["email", "enabled"]) or (None, 0)
		if not enabled:
			continue
		emails.append(email)
		frappe.get_doc({"doctype": "Notification Log", "for_user": u, "from_user": sender, "type": "Alert",
						"document_type": "Stock Entry", "document_name": name, "link": f"/app/pos-stock?name={name}",
						"subject": f"<b>{escape_html(title)}</b>: {name} · {escape_html(store or '')} → {escape_html(to)}",
						"email_content": escape_html(note)}).insert(ignore_permissions=True)
	if not [e for e in emails if e]:
		return
	left = _left(doc)
	body = "".join(f"""<tr><td style="{N.TD}">{escape_html(d.item_code)}</td>
		<td style="{N.TD}text-align:right;"><b>{flt(d.transfer_qty):g}</b> {escape_html(d.stock_uom or '')}</td>
		<td style="{N.TD}text-align:right;">{left[d.name]:g}</td></tr>""" for d in doc.items) if items else ""
	table = (f'<table style="{N.TABLE}"><tr><th style="{N.TH}text-align:left;">Item</th><th style="{N.TH}text-align:right;">Sent</th>'
			 f'<th style="{N.TH}text-align:right;">Still in Transit</th></tr>{body}</table>') if items else ""
	facts = N._facts([("From", store), ("To", to), ("For request", doc.get("custom_pos_request") or "—"), ("Sent by", frappe.utils.get_fullname(doc.owner)),
					  ("Sent on", frappe.utils.format_datetime(doc.creation)), ("Status", doc.custom_transit_status)])
	for email in {e for e in emails if e}:
		frappe.sendmail(recipients=[email], subject=f"{title}: {name} — {store} to {to}",
						message=N._shell(title, name, f'<p style="font-size:14px;color:#111827;">{escape_html(note)}</p>' + facts + table
										 + N._button(get_url(f"/app/pos-stock?name={name}"), "Open the transfer")),
						reference_doctype="Stock Entry", reference_name=name)


def _tell_receivers(doc, kind="sent"):
	to_store = doc.custom_send_to == STORE
	title, note = {
		"sent": (_("Stock is on its way") if to_store else _("Approval needed"),
				 _("{0} sent stock. It is in Transit now. When it arrives, check it and accept or reject it.") if to_store else
				 _("{0} sent stock. It is in Transit now. Check what arrived, then approve or reject it.")),
		"cancelled": (_("Cancelled by the sender"), _("{0} cancelled this transfer. Nothing to receive.")),
		"taken_back": (_("Taken back by the sender"), _("{0} took the stock back.")),
	}[kind]
	_notify(_receivers(doc, exclude=frappe.session.user), doc, title,
			note.format(frappe.utils.get_fullname(frappe.session.user)))


def _tell_sender(doc, kind, reason=None):
	who = frappe.utils.get_fullname(frappe.session.user)
	title, note = {
		"approved": (_("Received"), _("{0} received the stock.").format(who)),
		"short": (_("Received less than sent"), _("{0} received less than you sent. The rest is still in Transit: look for it, and if "
												 "you still have it, press Take back.").format(who)),
		"rejected": (_("Rejected"), _("{0} rejected it: {1}. When you have the stock again, press Take back.").format(
			who, doc.get("custom_transit_reason"))),
	}[kind]
	_notify([doc.owner], doc, title, note)


def remind_daily():
	"""Scheduler, 10 AM: one mail per person listing what has waited LATE_DAYS days for them —
	approvers what to approve, senders what to take back or look for."""
	from erp_dacsinc_custom import pos_notify as N

	if not frappe.db.has_column("Stock Entry", "custom_transit_to"):
		return
	todo = {}
	for r in frappe.get_all("Stock Entry", filters={"docstatus": 1, "custom_transit_status": ["in", OPEN],
													"creation": ["<=", add_days(now_datetime(), -LATE_DAYS)]},
							fields=["name", "owner", "creation", "from_warehouse", "custom_send_to", "custom_transit_to",
									"custom_pos_request", "custom_transit_status"], order_by="creation"):
		approve_it = r.custom_transit_status == IN_TRANSIT
		for u in (_receivers(r, exclude=r.owner) if approve_it else [r.owner]):
			if u not in ("Administrator", "Guest"):
				todo.setdefault(u, []).append((r, _("Receive or reject") if approve_it else _("Take back, or look for it")))
	for user, rows in todo.items():
		email = frappe.db.get_value("User", {"name": user, "enabled": 1}, "email")
		if not email:
			continue
		body = "".join(f"""<tr><td style="{N.TD}"><a href="{get_url(f"/app/pos-stock?name={r.name}")}">{r.name}</a></td>
			<td style="{N.TD}">{escape_html(_label(r.from_warehouse) or '')} → {escape_html(_label(r.custom_transit_to) if r.custom_send_to == STORE else r.custom_send_to)}</td>
			<td style="{N.TD}text-align:right;">{(now_datetime() - r.creation).days} days</td><td style="{N.TD}"><b>{todo_text}</b></td></tr>"""
					   for r, todo_text in rows)
		head = "".join(f'<th style="{N.TH}text-align:left;">{h}</th>' for h in ("Transfer", "From → to", "Waiting", "What to do"))
		frappe.sendmail(recipients=[email], subject=_("{0} stock transfer(s) are waiting for you").format(len(rows)),
						message=N._shell(_("Waiting for you"), _("POS stock in Transit"), f'<table style="{N.TABLE}"><tr>{head}</tr>{body}</table>'))
