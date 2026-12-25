"""The POS Stock Requests & Transfers page (/app/pos-stock, docs/pos-stock-transit.md): two sections, never mixed: Stock Requests
(Material Request) and Stock Transfers (Stock Entry). A transfer HO sent for a request is a transfer; the request points to it.

It adds no rules of its own. A store's requests come from pos_request.py, transfers through Transit from pos_transit.py;
what a user sees and may do is what those two say. Here each one becomes the same kind of entry: who → who, the steps
with the one it is at, one sentence saying what happens next, and the buttons.

- view "mine" = this user can do the next step; "others" = someone else must; "done" = finished in the last 30 days
  (any time when searching).
- kind of a transfer: "store" (into a store), "ho" (to HO (Offline) / Online).
"""

import frappe
from frappe import _
from frappe.utils import cint, flt, getdate, today

from erp_dacsinc_custom import pos_request as R
from erp_dacsinc_custom import pos_transit as T
from erp_dacsinc_custom.pos_item_view import is_limited

VIEWS = ("mine", "others", "done")
KINDS = ("store", "ho")  # of the transfers
SECTIONS = ("request", "transfer")  # Material Requests | Stock Entries, never in one list
# an action that is the next step; the others (cancel, change …) don't make it "your turn"
NEXT = {"send", "review", "dispatch", "approve", "take_back", "accept", "approve_old"}


def _pcs(items, f="qty"):
	return f"{flt(sum(flt(i[f]) for i in items), 2):g}"


def _entry(kind, name, doctype, **k):
	return {"kind": kind, "name": name, "doctype": doctype, "actions": [], "links": [], "note": None, "reason": None, **k}


# ------------------------------------------------------------------ requests
def _sees_requests():
	from erp_dacsinc_custom.pos_scope import store_manager_warehouses

	return bool((R.is_approver() or R.is_pos_admin() or R.accepts_any() or store_manager_warehouses() or T.looks_at())
				and frappe.has_permission("Material Request", "read"))


def _requests(store, search, moving):
	if not _sees_requests():
		return []
	look = T.looks_at()
	out, seen, ho = [], set(), T._label(T._supply())
	for tab in ("pending", "draft", "dispatch", "transit", "received"):
		for r in R.get_board(tab=tab, store=store, limit=200, search=search)["rows"]:
			if r.get("kind") or r["name"] in seen:  # a search may answer with another tile; transfers are listed below
				continue
			if isinstance(look, set) and r["set_warehouse"] not in look:  # a POS User: their store only
				continue
			seen.add(r["name"])
			out.append(_request(r, ho, moving.get(r["name"], [])))
	return out


def _request(r, ho, moving):
	status, can, store = r["status"], r["can"], T._label(r["set_warehouse"])
	step, tone, now = {
		"Draft": (0, "grey", _("Not sent to HO yet.")),
		"Rejected": (0, "red", _("HO rejected it. Change it and send it again.")),
		"Pending HO Approval": (1, "orange", _("HO must approve it.")),
		"Approved": (2, "orange", _("Approved. HO must send the stock.")),
		"Partly Received": (2, "orange", _("Part received. HO must send the rest.")),
		"In Transit": (3, "blue", _("On the way. {0} accepts it under Stock Transfers.").format(store)),
		"Received": (4, "green", _("Received by {0}.").format(store)),
	}.get(status, (0, "grey", _(status)))
	e = _entry("request", r["name"], "Material Request", from_label=ho, to_label=store, title=_("{0} asks HO").format(store),
			   steps=[_("Asked"), _("HO approves"), _("HO sends"), _("Store receives")], step=step, tone=tone, now=now,
			   by=r["owner_name"], on=r["creation"], days=(frappe.utils.now_datetime() - r["creation"]).days, late=bool(r["waiting_days"] and r["waiting_days"] >= T.LATE_DAYS),
			   items=[{"item_code": i["item_code"], "qty": i["qty"], "uom": i["uom"], "got": min(i["dispatched"], i["qty"])} for i in r["items"]],
			   reason=r.get("custom_pos_rejection_reason") if status == "Rejected" else None, need_by=str(r["schedule_date"] or ""),
			   done=status == "Received", modified=r["modified"])
	for key, action, label in (("send", "send", _("Send to HO for approval")), ("review", "review", _("Review & approve")),
							   ("dispatch", "dispatch", _("Send to store")), ("purchase", "purchase", _("Buy what is short"))):
		if can.get(key):
			e["actions"].append([action, label])
	if can.get("send"):
		e["actions"].append(["edit", _("Edit")])
	e["links"] = [["Purchase Order", p["name"]] for p in r["purchase_orders"]]
	e["moving"] = [{k: m[k] for k in ("name", "now", "tone", "late", "days")} for m in moving]
	old = [t for t in r["transfers"] if t not in {m["name"] for m in moving}]
	if old and can.get("receive"):
		e["actions"].append(["open_old", _("Check & receive"), old[0]])
	e["mine"] = any(a[0] in NEXT for a in e["actions"]) or bool(old and can.get("receive"))
	return e


# ------------------------------------------------------------------ transfers through Transit
def _transfer(r):
	left = _pcs(r["items"], "left")
	step, tone, now = {
		T.IN_TRANSIT: (1, "blue", _("On the way. {0} checks it and accepts it.").format(r["to"])),
		T.SHORT: (1, "orange", _("{0} pcs did not arrive. {1} receives them when they come, or {2} takes them back.").format(left, r["to"], r["store"])),
		T.REJECTED: (1, "red", _("{0} rejected it. {1} must take it back.").format(r["to"], r["store"])),
		T.RECEIVED: (3, "green", _("Received by {0}.").format(r["to"])),
		T.TAKEN_BACK: (3, "grey", _("Taken back by {0}.").format(r["store"])),
		T.SETTLED: (3, "grey", _("Settled: part received, the rest taken back.")),
	}.get(r["status"], (1, "grey", _(r["status"])))
	can = r["can"]
	labels = {"approve": _("Receive the rest") if r["status"] == T.SHORT else _("Check & accept"), "reject": _("Reject"),
			  "take_back": _("Take back"),
			  "change_send_to": _("Change to {0}").format(T.HO if r["send_to"] == T.ONLINE else T.ONLINE), "cancel": _("Cancel")}
	e = _entry("store" if r["to_store"] else "ho", r["name"], "Stock Entry", from_label=r["store"], to_label=r["to"],
			   title=f"{r['store']} → {r['to']}", steps=[_("Sent"), _("In Transit"), _("Received")],
			   step=step, tone=tone, now=now, by=r["by"], on=r["on"], days=r["days"], late=r["late"], note=r["remarks"], reason=r["reason"]
			   if r["status"] == T.REJECTED else None, done=r["status"] not in T.OPEN, modified=r["modified"], own=r["own"], raw=r,
			   items=[{"item_code": i["item_code"], "qty": i["sent"], "uom": i["uom"], "got": i["received"], "back": i["back"], "off": i["off"],
					   "left": i["left"]} for i in r["items"]],
			   history=[{"kind": l["kind"], "by": l["by"], "on": l["on"], "name": l["name"], "note": l["note"]} for l in r["log"]])
	e["actions"] = [[a, label] for a, label in labels.items() if can.get(a)]
	e["for_request"] = r["request"]
	e["mine"] = any(a[0] in NEXT for a in e["actions"])
	return e


def _old_drafts(store, search):
	"""Transfers made before Transit and still drafts (pos_transit.move_drafts)."""
	if not frappe.has_permission("Stock Entry", "read"):
		return []
	out, look, movable = [], T.looks_at(), {d[0] for d in T.movable_drafts()}
	own = {T._label(w) for w in look} if isinstance(look, set) else None  # a POS User: their store only
	name = lambda text: next((T._label(w) for w, l in R._store_labels().items() if l == text), T._label(text))
	for r in R._search_drafts(R._store_transfers(store) + R._store_returns(store), search):
		r["from"], r["to"] = name(r["from"]), name(r["to"])
		if own is not None and not own & {r["from"], r["to"]}:
			continue
		accept = r["can"].get("accept") or r["can"].get("approve")
		e = _entry("ho" if r["kind"] == "return" else "store", r["name"], "Stock Entry", from_label=r["from"], to_label=r["to"],
				   title=f"{r['from']} → {r['to']}", steps=[_("Sent"), _("In Transit"), _("Received")], step=0, tone="grey",
				   now=_("Old draft: the stock has not left {0}.").format(r["from"]), by=r["owner_name"], on=r["sent_on"], days=r["waiting_days"],
				   late=r["waiting_days"] >= T.LATE_DAYS, done=False, modified=r["sent_on"], old=True,
				   items=[{"item_code": i["item_code"], "qty": i["qty"], "uom": i["uom"], "got": 0} for i in r["items"]])
		if r["name"] in movable:
			e["actions"].append(["move_draft", _("Move to Transit")])
		if T._is_admin():
			e["actions"].append(["delete_draft", _("Delete draft")])
		elif accept:
			e["actions"].append(["open_old", _("Check & accept"), r["name"]])
		e["mine"] = bool(e["actions"])
		out.append(e)
	return out


# ------------------------------------------------------------------ the page
@frappe.whitelist()
def get_page(section=None, view=None, kind=None, store=None, search=None, limit=30):
	"""One section — Stock Requests (Material Request) or Stock Transfers (Stock Entry) — with its counts and the entries
	of one view. Allowed: whoever has a part in it (stores, approvers, POS Admin, admins). No section, or a search that
	finds nothing in it: the one that has something."""
	search, limit = (search or "").strip(), min(cint(limit) or 30, 300)
	tiles = T.board(store)
	if tiles is None:
		return {"allowed": False}
	found = T.board(store, search) if search else tiles
	of_requests = {}
	for r in T.board_rows([h for k, v in tiles.items() if k != "done" for h in v if h.request]):
		of_requests.setdefault(r["request"], []).append(_transfer(r))
	transfers = [_transfer(r) for r in T.board_rows(list({h.name: h for v in found.values() for h in v}.values()))]
	entries = {"request": _requests(store, search, of_requests), "transfer": transfers + _old_drafts(store, search)}
	for e in entries["request"] + entries["transfer"]:
		e["view"] = "done" if e["done"] else "mine" if e["mine"] else "others"
	sections = [s for s in SECTIONS if s == "transfer" or _sees_requests()]
	count = lambda s, **w: sum(1 for e in entries[s] if all(e[k] == v for k, v in w.items() if v))
	if search and section not in sections:  # a mail link: the document itself, not the request that only mentions it
		section = next((s for s in sections if any(e["name"] == search for e in entries[s])), section)
	if section not in sections or (search and not entries[section]):
		section = next((s for s in sections if (count(s) if search else count(s, view="mine"))), section if section in sections else sections[0])
	kind = kind if kind in KINDS and section == "transfer" else None
	if view not in VIEWS or (search and not count(section, view=view, kind=kind)):
		view = next((v for v in VIEWS if count(section, view=v, kind=kind)), view if view in VIEWS else "mine")
	rows = [e for e in entries[section] if e["view"] == view and (not kind or e["kind"] == kind)]
	# longest waiting first; finished ones newest first
	rows.sort(key=lambda e: str(e["modified"] if view == "done" else e["on"]), reverse=view == "done")
	return {
		"allowed": True, "section": section, "view": view, "kind": kind, "supply": T._label(T._supply()), "done_days": T.DONE_DAYS,
		# on the tabs: what needs this user, or what the search found
		"sections": {s: count(s) if search else count(s, view="mine") for s in sections},
		"views": {v: count(section, view=v, kind=kind) for v in VIEWS}, "kinds": {k: count(section, view=view, kind=k) for k in KINDS},
		"rows": rows[:limit], "more": max(0, len(rows) - limit), "stores": T.filter_stores(), "send": T.send_options(),
		"request": request_options(),
	}


# ------------------------------------------------------------------ Ask HO for stock
@frappe.whitelist()
def request_options():
	"""The stores this user may ask for: a store manager theirs, POS Admin / admins any; None when they can't."""
	stores = T.store_options()
	if not stores or not frappe.has_permission("Material Request", "create"):
		return None
	return {"stores": [{"value": w, "label": l} for w, l in stores], "source": T._label(T._supply())}


def _require_store(store):
	if store not in {w for w, _l in T.store_options()}:
		frappe.throw(_("You can ask only for your own store."), frappe.PermissionError, title=_("Not allowed"))


@frappe.whitelist()
def request_item(store, item_code=None, barcode=None):
	"""One item of the request, picked or scanned: what HO has free and what the store has."""
	_require_store(store)
	if barcode and not item_code:
		item_code = T.item_of_barcode(barcode)
	item = frappe.db.get_value("Item", item_code, ["name", "item_name", "stock_uom", "is_stock_item", "has_variants", "disabled"], as_dict=True)
	if not item or not item.is_stock_item or item.has_variants or item.disabled:
		frappe.throw(_("{0} can't be asked for.").format(frappe.bold(item_code)))
	return {"item_code": item.name, "item_name": item.item_name, "uom": item.stock_uom,
			# what HO has is not shown to store logins (pos_item_view.py)
			"free": None if is_limited() else flt(R._free_at([item.name], T._supply()).get(item.name)), "at_store": T.available([item.name], store).get(item.name, 0)}


@frappe.whitelist(methods=["POST"])
def create_request(store, items, need_by, send=1):
	"""Makes the store's Material Request and, unless kept as a draft, sends it to HO for approval."""
	_require_store(store)
	if not need_by or getdate(need_by) < getdate(today()):
		frappe.throw(_("Choose the date you need it by, today or later."))
	want = {}
	for r in frappe.parse_json(items) or []:
		if flt(r.get("qty")) <= T.EPS:
			frappe.throw(_("Enter a quantity for {0}.").format(frappe.bold(r.get("item_code"))))
		want[r["item_code"]] = want.get(r["item_code"], 0) + flt(r["qty"])
	if not want:
		frappe.throw(_("Add at least one item."))
	source = T._supply()
	doc = frappe.get_doc({
		"doctype": "Material Request", "material_request_type": "Material Transfer", "schedule_date": need_by,
		"company": frappe.db.get_value("Warehouse", store, "company"), "set_warehouse": store, "set_from_warehouse": source,
		"items": [{"item_code": i, "qty": q, "uom": frappe.get_cached_value("Item", i, "stock_uom"), "conversion_factor": 1,
				   "schedule_date": need_by, "warehouse": store, "from_warehouse": source} for i, q in want.items()]})
	doc.insert()
	if cint(send):
		R.send_for_approval(doc.name)
	return {"name": doc.name, "sent": bool(cint(send))}
