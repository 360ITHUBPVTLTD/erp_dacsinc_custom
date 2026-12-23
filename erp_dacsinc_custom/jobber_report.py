"""Daily Jobber Report email (docs/jobber-report.md).

Every evening (time: Admin Settings, report_schedule.py) the Admin gets one mail about stitching jobbers: every open SCO PO (subcontract Purchase Order,
with its Subcontracting Order holding what came back), ordered / received / pending per jobber, what happened today,
and each jobber's pending SCO POs. The full list goes as an Excel attachment.

Open = a submitted Subcontracting Order not Completed / Closed / Cancelled whose Purchase Order is not Closed /
Completed. Pending = ordered − received back (Subcontracting Order Item qty − received_qty).
"""

import io

import frappe
from frappe import _
from frappe.utils import date_diff, escape_html, flt, formatdate, get_url, getdate, nowdate

from erp_dacsinc_custom.report_schedule import when_text

LATE_DAYS = 15

# next step of each open SCO PO (exactly one per SCO PO): (card title, what it means, colour, whose move)
STAGES = {
	"at_jobber": (_("Receive stitched pieces"), _("nothing received back yet"), "#b45309", "jobber"),
	"part": (_("Receive the rest"), _("some pieces back, the rest still with the jobber"), "#1d4ed8", "jobber"),
}

# raw material sent to the jobber vs what the SCO PO needs (exactly one per SCO PO): (title, meaning, colour, icon)
RM_FLAGS = {
	"less": (_("Raw material sent less"), _("some raw material sent short of what the order needs"), "#b91c1c", "▼"),
	"extra": (_("Raw material sent extra"), _("more raw material sent than the order needs"), "#7c3aed", "▲"),
	"both": (_("Less on some, extra on others"), _("one item short, another sent extra"), "#be185d", "▼▲"),
	"none": (_("No raw material sent"), _("nothing sent to the jobber yet"), "#64748b", "○"),
	"ok": (_("Raw material as needed"), _("sent exactly what the order needs"), "#047857", "✓"),
}
RM_TOL = 0.01


# ------------------------------------------------------------------ data
DONE_STAGE = (_("Completed"), _("fully received, or the SCO PO is completed / closed"), "#047857", "")


def build(report_date=None):
	day = getdate(report_date or nowdate())
	rows = _sco_rows(day)
	users = {}
	return _finish_build(day, rows, users)


def _sco_rows(day, completed=False, from_date=None, to_date=None):
	"""One row per SCO PO (its Subcontracting Order behind it): open ones with something pending, or — for the
	Jobber Tracker's Completed view — the finished ones (Completed / Closed, or nothing left to receive)."""
	cond = ("(sco.status IN ('Completed', 'Closed') OR IFNULL(po.status, '') IN ('Closed', 'Completed'))" if completed else
	        "sco.status NOT IN ('Completed', 'Closed', 'Cancelled') AND IFNULL(po.status, '') NOT IN ('Closed', 'Completed', 'Cancelled')")
	if from_date:
		cond += " AND sco.transaction_date >= %(from_date)s"
	if to_date:
		cond += " AND sco.transaction_date <= %(to_date)s"
	scos = frappe.db.sql(f"""
		SELECT sco.name, sco.purchase_order, sco.supplier, sco.supplier_name, sco.transaction_date, sco.status,
		       sco.creation, sco.owner, po.status AS po_status
		FROM `tabSubcontracting Order` sco
		LEFT JOIN `tabPurchase Order` po ON po.name = sco.purchase_order
		WHERE sco.docstatus = 1 AND IFNULL(po.status, '') != 'Cancelled' AND {cond}
		  AND DATE(sco.creation) <= %(day)s""", {"day": day, "from_date": from_date, "to_date": to_date}, as_dict=True)
	names = [s.name for s in scos] or [""]
	items = frappe.db.sql("""SELECT parent, idx, item_code, item_name, stock_uom, qty, received_qty
		FROM `tabSubcontracting Order Item` WHERE parent IN %(n)s ORDER BY parent, idx""", {"n": names}, as_dict=True)
	users = dict(frappe.db.sql("SELECT name, full_name FROM tabUser WHERE name IN %(u)s",
	                           {"u": list({s.owner for s in scos}) or [""]}))
	by_parent = {}
	for it in items:
		by_parent.setdefault(it.parent, []).append(it)
	# raw material: required vs sent (net of returns), per raw-material item of each order
	rm_of = {}
	for m in frappe.db.sql("""SELECT parent, rm_item_code, stock_uom, SUM(required_qty) AS required,
			SUM(supplied_qty - IFNULL(returned_qty, 0)) AS sent
		FROM `tabSubcontracting Order Supplied Item` WHERE parent IN %(n)s
		GROUP BY parent, rm_item_code, stock_uom ORDER BY parent, MIN(idx)""", {"n": names}, as_dict=True):
		m.diff = flt(m.sent) - flt(m.required)
		rm_of.setdefault(m.parent, []).append(m)

	rows = []
	for s in scos:
		lines = by_parent.get(s.name, [])
		ordered = sum(flt(i.qty) for i in lines)
		received = sum(flt(i.received_qty) for i in lines)
		pending = sum(max(flt(i.qty) - flt(i.received_qty), 0) for i in lines)
		if completed:
			stage = "done"
		elif pending <= 0.001:
			continue
		else:
			stage = "part" if received > 0.001 else "at_jobber"
		rm = rm_of.get(s.name, [])
		rm_less = [m for m in rm if m.diff < -RM_TOL]
		rm_extra = [m for m in rm if m.diff > RM_TOL]
		if not any(flt(m.sent) > RM_TOL for m in rm) and rm:
			rm_flag = "none"
		elif rm_less and rm_extra:
			rm_flag = "both"
		elif rm_less:
			rm_flag = "less"
		elif rm_extra:
			rm_flag = "extra"
		else:
			rm_flag = "ok"
		days = date_diff(day, s.transaction_date)
		rows.append(frappe._dict(
			sco=s.name, ref=s.purchase_order or "",
			jobber=s.supplier_name or s.supplier, supplier=s.supplier, date=s.transaction_date, days=days,
			late=not completed and days > LATE_DAYS,
			stage=stage, status=s.status, rm=rm, rm_flag=rm_flag, rm_less=rm_less, rm_extra=rm_extra, ordered=ordered, received=received, pending=pending,
			item_list=_item_list(lines), lines=lines, created_by=users.get(s.owner) or s.owner))
	rows.sort(key=lambda r: (str(r.date), r.ref))
	_add_so_links(rows)
	return rows


def _add_so_links(rows):
	links = _so_links({r.ref for r in rows})
	for r in rows:
		r.so_links = links.get(r.ref, [])
		r.sales_order = ", ".join(so for so, _c in r.so_links)
		r.customer = ", ".join(dict.fromkeys(c for _s, c in r.so_links if c))


def _finish_build(day, rows, users):
	# today
	received_today = frappe.db.sql("""
		SELECT scr.name, scr.supplier, scr.supplier_name, ri.item_code, ri.qty, ri.subcontracting_order,
		       sco.purchase_order
		FROM `tabSubcontracting Receipt` scr
		JOIN `tabSubcontracting Receipt Item` ri ON ri.parent = scr.name
		LEFT JOIN `tabSubcontracting Order` sco ON sco.name = ri.subcontracting_order
		WHERE scr.docstatus = 1 AND scr.is_return = 0 AND scr.posting_date = %(day)s
		ORDER BY scr.name, ri.idx""", {"day": day}, as_dict=True)
	new_today = frappe.db.sql("""
		SELECT sco.name, sco.purchase_order, sco.supplier_name, sco.owner,
		       (SELECT SUM(i.qty) FROM `tabSubcontracting Order Item` i WHERE i.parent = sco.name) AS qty
		FROM `tabSubcontracting Order` sco WHERE sco.docstatus = 1 AND DATE(sco.creation) = %(day)s
		ORDER BY sco.name""", {"day": day}, as_dict=True)
	sent_today = frappe.db.sql("""
		SELECT se.name, se.supplier_name, se.supplier, se.subcontracting_order, sco.purchase_order, sco.supplier_name AS sco_supplier,
		       d.item_code, d.qty, d.stock_uom
		FROM `tabStock Entry` se JOIN `tabStock Entry Detail` d ON d.parent = se.name
		LEFT JOIN `tabSubcontracting Order` sco ON sco.name = se.subcontracting_order
		WHERE se.docstatus = 1 AND se.purpose = 'Send to Subcontractor' AND se.posting_date = %(day)s
		ORDER BY se.name, d.idx""", {"day": day}, as_dict=True)
	# one row per SCO PO (a PO can have several receipt lines / stock entries in a day), so each card = its list
	rx_lines, received_today = received_today, []
	for x in rx_lines:
		g = next((g for g in received_today if g.purchase_order == x.purchase_order), None)
		if not g:
			g = frappe._dict(purchase_order=x.purchase_order, supplier_name=x.supplier_name, qty=0, item_qty={}, receipts=set())
			received_today.append(g)
		g.qty += flt(x.qty)
		g.item_qty[x.item_code] = g.item_qty.get(x.item_code, 0) + flt(x.qty)
		g.receipts.add(x.name)
	for g in received_today:
		g.item_text = ", ".join(f"{code} × {_n(q)}" for code, q in list(g.item_qty.items())[:3]) + (
			_(" + {0} more items").format(len(g.item_qty) - 3) if len(g.item_qty) > 3 else "")
	se_lines, sent_today = sent_today, []
	for x in se_lines:
		g = next((g for g in sent_today if g.purchase_order == x.purchase_order), None)
		if not g:
			g = frappe._dict(purchase_order=x.purchase_order, jobber=x.sco_supplier or x.supplier_name or x.supplier or "",
			                 item_qty={}, entries=set())
			sent_today.append(g)
		key = (x.item_code, x.stock_uom or "")
		g.item_qty[key] = g.item_qty.get(key, 0) + flt(x.qty)
		g.entries.add(x.name)
	# raw materials are in different units (metres, Nos), so they are listed, never added up
	for g in sent_today:
		g.item_text = ", ".join(f"{code} × {_n(q)} {uom}".strip() for (code, uom), q in list(g.item_qty.items())[:3]) + (
			_(" + {0} more items").format(len(g.item_qty) - 3) if len(g.item_qty) > 3 else "")
	for u in frappe.db.sql("SELECT name, full_name FROM tabUser WHERE name IN %(u)s",
	                       {"u": list({n.owner for n in new_today}) or [""]}):
		users[u[0]] = u[1]

	# subcontract POs with no Subcontracting Order yet (stitching can't start)
	no_sco = frappe.db.sql("""
		SELECT po.name, po.supplier_name, po.transaction_date,
		       (SELECT SUM(i.fg_item_qty) FROM `tabPurchase Order Item` i WHERE i.parent = po.name) AS qty
		FROM `tabPurchase Order` po
		WHERE po.docstatus = 1 AND po.is_subcontracted = 1 AND po.status NOT IN ('Closed', 'Completed', 'Cancelled')
		  AND NOT EXISTS (SELECT 1 FROM `tabSubcontracting Order` s WHERE s.purchase_order = po.name AND s.docstatus = 1)
		ORDER BY po.transaction_date""", as_dict=True)

	# Sales Order + customer of every SCO PO shown (only when its lines are linked to a Sales Order)
	links = _so_links({x.purchase_order for x in received_today} | {n.purchase_order for n in new_today}
	                  | {x.purchase_order for x in sent_today} | {p.name for p in no_sco})
	tagged = [(p, p.name) for p in no_sco] + [
		(x, x.purchase_order) for x in list(received_today) + list(new_today) + list(sent_today)]
	for x, po in tagged:
		x.so_links = links.get(po, [])
		x.sales_order = ", ".join(so for so, _c in x.so_links)
		x.customer = ", ".join(dict.fromkeys(c for _s, c in x.so_links if c))

	jobbers = {}
	for r in rows:
		j = jobbers.setdefault(r.jobber, frappe._dict(jobber=r.jobber, rows=[], ordered=0, received=0, pending=0, oldest=0, late=0,
		                                             stages={k: 0 for k in STAGES}, rm_flags={k: 0 for k in RM_FLAGS}))
		j.rows.append(r)
		j.ordered += r.ordered
		j.received += r.received
		j.pending += r.pending
		j.oldest = max(j.oldest, r.days)
		j.late += 1 if r.late else 0
		j.stages[r.stage] += 1
		j.rm_flags[r.rm_flag] += 1
	return frappe._dict(
		day=day, rows=rows, jobbers=sorted(jobbers.values(), key=lambda j: -j.pending), no_sco=no_sco,
		received_today=received_today, new_today=[frappe._dict(n, created_by=users.get(n.owner) or n.owner) for n in new_today],
		sent_today=sent_today,
		total=frappe._dict(open=len(rows), ordered=sum(r.ordered for r in rows), received=sum(r.received for r in rows),
		                   pending=sum(r.pending for r in rows), late=sum(1 for r in rows if r.late),
		                   stages={k: sum(1 for r in rows if r.stage == k) for k in STAGES},
		                   rm_flags={k: sum(1 for r in rows if r.rm_flag == k) for k in RM_FLAGS},
		                   rx_qty=sum(flt(x.qty) for x in received_today)))


def _so_links(pos):
	"""{PO: [(Sales Order, customer name), ...]} from the PO's lines; POs not raised against a Sales Order are absent."""
	pos = [p for p in pos if p] or [""]
	out = {}
	for po, so, cust in frappe.db.sql("""SELECT DISTINCT poi.parent, poi.sales_order, so.customer_name
		FROM `tabPurchase Order Item` poi LEFT JOIN `tabSales Order` so ON so.name = poi.sales_order
		WHERE poi.parent IN %(p)s AND IFNULL(poi.sales_order, '') != ''
		ORDER BY poi.parent, poi.sales_order""", {"p": pos}):
		out.setdefault(po, []).append((so, cust or ""))
	return out


def _item_list(lines):
	codes = list(dict.fromkeys(i.item_code for i in lines))
	if len(codes) <= 2:
		return ", ".join(codes)
	return _("{0} + {1} more").format(codes[0], len(codes) - 1)


def _n(x):
	x = flt(x, 2)
	return f"{x:,.0f}" if x == int(x) else f"{x:,.2f}"


def _pct(r, o):
	return f"{int(round(100 * flt(r) / flt(o)))}%" if flt(o) else "—"


# ------------------------------------------------------------------ mail (email-safe: tables + inline styles)
INK, MUTED, LINE, SOFT, HEAD = "#0f172a", "#64748b", "#e2e8f0", "#f8fafc", "#e0e7ff"
ACCENT, GREEN, RED, AMBER, BLUE = "#3730a3", "#047857", "#b91c1c", "#b45309", "#1d4ed8"
FONT = "font-family:'Segoe UI',Roboto,Helvetica,Arial,sans-serif;"


def _url(doctype, name):
	return get_url(f"/app/{frappe.scrub(doctype).replace('_', '-')}/{name}")


def _a(doctype, name):
	if not name:
		return "—"
	return (f'<a href="{_url(doctype, name)}" style="color:{ACCENT};text-decoration:none;font-weight:600;">'
	        f'{escape_html(name)}</a>')


def _po_cell(po, links, date=None):
	"""SCO PO number (the only link), its date, then the Sales Order and customer under it when linked."""
	cell = f'<span style="white-space:nowrap;">{_a("Purchase Order", po)}</span>'
	if date:
		cell += f'<div style="font-size:11px;color:{MUTED};white-space:nowrap;">{formatdate(date, "dd-MM-yyyy")}</div>'
	for so, cust in links[:2]:
		cell += (f'<div style="font-size:11.5px;color:{INK};margin-top:2px;"><span style="color:{MUTED};white-space:nowrap;">'
		         f'{escape_html(so)}</span>' + (f' · {escape_html(cust)}' if cust else "") + "</div>")
	if len(links) > 2:
		cell += f'<div style="font-size:11px;color:{MUTED};">{_("+ {0} more Sales Orders").format(len(links) - 2)}</div>'
	return cell


def _tbl(head, body, right=(), nowrap=(0,)):
	th = "".join(f'<th align="{"right" if i in right else "left"}" style="padding:8px 9px;background:{HEAD};color:{ACCENT};'
	             f'font-size:12px;font-weight:700;border-bottom:2px solid #c7d2fe;white-space:nowrap;{FONT}">{h}</th>'
	             for i, h in enumerate(head))
	trs = []
	for row in body:
		opts = row if isinstance(row, dict) else {"cells": row}
		bg = opts.get("bg") or "#ffffff"
		weight = "font-weight:700;" if opts.get("bold") else ""
		trs.append("<tr>" + "".join(
			f'<td align="{"right" if i in right else "left"}" style="padding:7px 9px;background:{bg};border-bottom:1px solid {LINE};'
			f'font-size:13px;color:{INK};vertical-align:top;{weight}{"white-space:nowrap;" if i in nowrap or i in right else ""}{FONT}">{v}</td>'
			for i, v in enumerate(opts["cells"])) + "</tr>")
	return (f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="border-collapse:collapse;'
	        f'border:1px solid {LINE};"><tr>{th}</tr>{"".join(trs)}</table>')


def _none(text):
	return f'<div style="padding:10px 12px;background:{SOFT};border:1px dashed {LINE};color:{MUTED};font-size:13px;{FONT}">{text}</div>'


def _card(title, value, sub, color, width="25%"):
	return (f'<td width="{width}" style="padding:10px 12px;border:1px solid {LINE};border-top:4px solid {color};background:#fff;'
	        f'vertical-align:top;{FONT}"><div style="font-size:12.5px;color:{MUTED};font-weight:700;">{title}</div>'
	        f'<div style="font-size:28px;font-weight:700;color:{color};line-height:1.25;">{value}</div>'
	        f'<div style="font-size:12px;color:{MUTED};">{sub}</div></td>')


def _cards(cards):
	gap = '<td width="8" style="font-size:0;">&nbsp;</td>'
	return ('<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="margin:10px 0 4px;"><tr>'
	        + gap.join(cards) + "</tr></table>")


def _heading(no, title, note, color):
	return (f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="margin:24px 0 6px;"><tr>'
	        f'<td width="34" style="vertical-align:top;"><div style="width:28px;height:28px;border-radius:14px;background:{color};'
	        f'color:#fff;text-align:center;line-height:28px;font-weight:700;{FONT}">{no}</div></td>'
	        f'<td style="{FONT}"><div style="font-size:17px;font-weight:700;color:{color};">{title}</div>'
	        f'<div style="font-size:12.5px;color:{MUTED};">{note}</div></td></tr></table>')


def _stage_pill(stage):
	title, _hint, color, _who = STAGES[stage]
	return f'<span style="color:{color};font-weight:700;white-space:nowrap;">→ {escape_html(title)}</span>'


def _rm_line(m, icon, color, word):
	return (f'<div style="font-size:11.5px;color:{INK};margin-top:2px;"><span style="color:{color};font-weight:700;">{icon}</span> '
	        f'{escape_html(m.rm_item_code)}: ' + _("sent {0} of {1} {2}").format(_n(m.sent), _n(m.required), escape_html(m.stock_uom or ""))
	        + f' <b style="color:{color};">({_n(abs(m.diff))} {word})</b></div>')


def _rm_cell(r):
	"""Raw-material flag of one SCO PO, with the items sent less / extra and by how much."""
	title, _hint, color, icon = RM_FLAGS[r.rm_flag]
	cell = f'<span style="color:{color};font-weight:700;white-space:nowrap;">{icon} {escape_html(title)}</span>'
	if r.rm_flag == "none":
		return cell
	shown = 0
	for group, ic, col, word in ((r.rm_less, "▼", RM_FLAGS["less"][2], _("less")), (r.rm_extra, "▲", RM_FLAGS["extra"][2], _("extra"))):
		for m in group[:2]:
			cell += _rm_line(m, ic, col, word)
		shown += len(group)
		if len(group) > 2:
			cell += f'<div style="font-size:11px;color:{MUTED};">' + _("+ {0} more items {1} — see Excel").format(len(group) - 2, word) + "</div>"
	return cell


def _since(r):
	if r.late:
		return f'<span style="color:{RED};font-weight:700;">{r.days} {_("days")}</span>'
	return f'{r.days} {_("days") if r.days != 1 else _("day")}'


def mail_html(d):
	"""Main cards (open SCO POs by stage), 1 Today, 2 jobber-wise summary, 3 each jobber's pending SCO POs."""
	e = escape_html
	t = d.total
	out = [f'<div style="max-width:1120px;{FONT}color:{INK};">']
	out.append(f'<div style="background:{ACCENT};color:#fff;padding:14px 18px;border-radius:10px;{FONT}">'
	           f'<div style="font-size:19px;font-weight:700;">{_("Stitching Jobbers — {0}, {1} — {2} SCO POs open · {3} pcs pending").format(d.day.strftime("%A"), formatdate(d.day, "dd-MM-yyyy"), t.open, _n(t.pending))}</div>'
	           f'<div style="font-size:12.5px;opacity:.9;margin-top:2px;">{_("1 SCO PO = one stitching order to a jobber. Pending = ordered − received back.")}</div></div>')
	out.append(f'<div style="margin:10px 0 0;{FONT}"><a href="{get_url("/app/" + TRACKER_PAGE)}" style="display:inline-block;'
	           f'background:{ACCENT};color:#fff;text-decoration:none;font-weight:700;font-size:13.5px;padding:8px 14px;border-radius:6px;">'
	           f'{_("Open Jobber Tracker")} →</a> <span style="font-size:12px;color:{MUTED};">'
	           f'{_("live list with every SCO PO’s items and raw material, filters and cards")}</span></div>')

	# main cards: every open SCO PO has exactly one next step and exactly one raw-material flag
	out.append(_cards([_card(_("SCO POs open"), t.open, _("{0} pcs pending").format(_n(t.pending)), ACCENT, "34%")]
	                  + [_card(e(title), t.stages[k], e(hint), color, "33%") for k, (title, hint, color, _w) in STAGES.items()]))
	out.append(f'<div style="font-size:12.5px;color:{MUTED};{FONT}">'
	           + _("Next step for the {0} open SCO POs: {1}. <b style='color:{2};'>Over {4} days: {3}</b> of the {0} were raised more than "
	               "{4} days ago and are still not fully received back.").format(
	               t.open, " + ".join(str(t.stages[k]) for k in STAGES), RED, t.late, LATE_DAYS) + "</div>")
	out.append(f'<div style="margin:16px 0 0;font-size:14px;font-weight:700;color:{INK};{FONT}">'
	           + _("RAW MATERIAL SENT TO JOBBERS — checked on all {0} open SCO POs").format(t.open) + "</div>")
	out.append(_cards([_card(f"{icon} {e(title)}", t.rm_flags[k], e(hint), color, "20%") for k, (title, hint, color, icon) in RM_FLAGS.items()]))
	out.append(f'<div style="font-size:12.5px;color:{MUTED};{FONT}">'
	           + _("{0} = {1}. Each flagged SCO PO is marked in its jobber's list below with the items and quantities; every raw-material "
	               "line is in the Excel sheet \"Raw material check\".").format(t.open, " + ".join(str(t.rm_flags[k]) for k in RM_FLAGS)) + "</div>")

	# 1. today
	out.append(_heading("1", _("TODAY — what happened"), _("received back from jobbers, new SCO POs, material sent"), BLUE))
	out.append(_cards([
		_card(_("Received back today"), len(d.received_today), _("SCO POs · {0} pcs received").format(_n(t.rx_qty)), GREEN, "34%"),
		_card(_("New SCO POs today"), len(d.new_today), _("{0} pcs ordered").format(_n(sum(flt(n.qty) for n in d.new_today))), BLUE, "33%"),
		_card(_("Raw material sent today"), len(d.sent_today), _("SCO POs that got raw material"), AMBER, "33%"),
	]))
	# only the SCO PO is shown and linked (never the Subcontracting Order behind it)
	rows = [[f'<span style="color:{GREEN};font-weight:700;">{_("Received back")}</span>', _po_cell(x.purchase_order, x.so_links),
	         e(x.supplier_name), e(x.item_text), f"<b>{_n(x.qty)}</b>"] for x in d.received_today]
	rows += [[f'<span style="color:{BLUE};font-weight:700;">{_("New SCO PO")}</span>', _po_cell(n.purchase_order, n.so_links),
	          e(n.supplier_name), e(_("raised by {0}").format(n.created_by)), f"<b>{_n(n.qty)}</b>"] for n in d.new_today]
	rows += [[f'<span style="color:{AMBER};font-weight:700;">{_("Raw material sent")}</span>', _po_cell(s.purchase_order, s.so_links),
	          e(s.jobber), e(s.item_text), ""] for s in d.sent_today]
	out.append(_tbl([_("What"), _("SCO PO / Sales Order · Customer"), _("Jobber"), _("Item / Details"), _("Qty")], rows, right=(4,), nowrap=(0,))
	           if rows else _none(_("Nothing received, raised or sent today.")))

	# 2. jobber-wise summary
	out.append(_heading("2", _("JOBBER-WISE SUMMARY — {0} jobbers").format(len(d.jobbers)), _("most pending first"), ACCENT))
	def flagged(counts, k):
		n, color = counts[k], RM_FLAGS[k][2]
		return f'<span style="color:{color};font-weight:700;">{n}</span>' if n else "0"

	body = [[f"<b>{e(j.jobber)}</b>", len(j.rows), _n(j.ordered), _n(j.received), f"<b>{_n(j.pending)}</b>", _pct(j.received, j.ordered),
	         flagged(j.rm_flags, "less"), flagged(j.rm_flags, "extra"), flagged(j.rm_flags, "both"),
	         f'<span style="color:{RED};font-weight:700;">{j.late}</span>' if j.late else "0", f"{j.oldest} {_('days')}"] for j in d.jobbers]
	body.append({"cells": [_("Total"), t.open, _n(t.ordered), _n(t.received), _n(t.pending), _pct(t.received, t.ordered),
	                       t.rm_flags["less"], t.rm_flags["extra"], t.rm_flags["both"], t.late, ""],
	             "bg": "#eef2ff", "bold": True})
	out.append(_tbl([_("Jobber"), _("SCO POs"), _("Ordered"), _("Received"), _("Pending"), _("% back"),
	                 _("▼ RM less"), _("▲ RM extra"), _("▼▲ Both"), _("Over {0} days").format(LATE_DAYS), _("Oldest")],
	                body, right=(1, 2, 3, 4, 5, 6, 7, 8, 9, 10)) if d.jobbers else _none(_("No open SCO POs.")))

	# 3. each jobber's pending SCO POs
	out.append(_heading("3", _("EACH JOBBER'S PENDING SCO POs"), _("oldest first; red = raised more than {0} days ago and not fully back").format(LATE_DAYS), AMBER))
	for j in d.jobbers:
		out.append(f'<div style="margin:14px 0 5px;font-size:14px;font-weight:700;color:{INK};{FONT}">{e(j.jobber)} — '
		           + _("{0} SCO POs, {1} pcs pending").format(len(j.rows), _n(j.pending))
		           + f' <span style="font-weight:400;color:{MUTED};font-size:12.5px;">('
		           + ", ".join([f"{e(STAGES[k][0].lower())}: {n}" for k, n in j.stages.items() if n]
		                       + [f"{RM_FLAGS[k][3]} {e(RM_FLAGS[k][0].lower())}: {n}" for k, n in j.rm_flags.items() if n and k != "ok"])
		           + ")</span></div>")
		# every open SCO PO of the jobber (no cap), linked to the PO
		body = [{"cells": [_po_cell(r.ref, r.so_links, r.date),
		                   e(r.item_list) + f'<div style="font-size:11px;color:{MUTED};">{_("{0} item lines").format(len(r.lines)) if len(r.lines) > 1 else ""}</div>',
		                   _n(r.ordered), _n(r.received), f"<b>{_n(r.pending)}</b>", _stage_pill(r.stage), _rm_cell(r), _since(r)],
		         "bg": "#fef2f2" if r.late else None} for r in j.rows]
		out.append(_tbl([_("SCO PO / Sales Order · Customer"), _("Item"), _("Ordered"), _("Received"), _("Pending"), _("Next step"), _("Raw material sent"), _("Since")],
		                body, right=(2, 3, 4), nowrap=(5, 7)))

	if d.no_sco:
		out.append(_heading("!", _("SUBCONTRACT POs WITH NO SUBCONTRACTING ORDER YET — {0}").format(len(d.no_sco)),
		                    _("stitching cannot start until the Subcontracting Order is made"), RED))
		out.append(_tbl([_("SCO PO"), _("Jobber"), _("Date"), _("Qty")],
		                [[_po_cell(p.name, p.so_links), e(p.supplier_name), formatdate(p.transaction_date, "dd-MM-yyyy"), _n(p.qty)]
		                 for p in d.no_sco], right=(3,)))

	out.append(f'<div style="margin-top:18px;font-size:12px;color:{MUTED};{FONT}">'
	           + _("▼ less / ▲ extra = raw material sent to the jobber compared with what the SCO PO needs (sent net of returns). "
	               "Since = days from the SCO PO date; red = more than {0} days and not fully back. Every SCO PO line is in the "
	               "attached Excel. Sent {1} from the ERP.").format(LATE_DAYS, when_text("jobber_daily")) + "</div></div>")
	return "".join(out)


# ------------------------------------------------------------------ excel
def excel(d):
	from openpyxl import Workbook
	from openpyxl.styles import Font, PatternFill

	wb = Workbook()
	bold, fill = Font(bold=True, color="1E40AF"), PatternFill("solid", fgColor="DBEAFE")

	def sheet(ws, header, rows, widths):
		ws.append(header)
		for c in ws[1]:
			c.font, c.fill = bold, fill
		for r in rows:
			ws.append(r)
		for i, w in enumerate(widths):
			ws.column_dimensions[ws.cell(row=1, column=i + 1).column_letter].width = w
		ws.freeze_panes = "A2"
		ws.auto_filter.ref = ws.dimensions

	t = d.total
	ws = wb.active
	ws.title = "Jobber summary"
	sheet(ws, ["Jobber", "SCO POs", "Ordered", "Received", "Pending", "% back"] + [v[0] for v in STAGES.values()]
	      + [v[0] for v in RM_FLAGS.values()] + [f"Over {LATE_DAYS} days", "Oldest (days)"],
	      [[j.jobber, len(j.rows), j.ordered, j.received, j.pending, _pct(j.received, j.ordered)] + [j.stages[k] for k in STAGES]
	       + [j.rm_flags[k] for k in RM_FLAGS] + [j.late, j.oldest] for j in d.jobbers]
	      + [["Total", t.open, t.ordered, t.received, t.pending, _pct(t.received, t.ordered)] + [t.stages[k] for k in STAGES]
	         + [t.rm_flags[k] for k in RM_FLAGS] + [t.late, ""]],
	      [32, 9, 11, 11, 11, 8, 22, 22, 20, 20, 24, 20, 20, 14, 12])

	ws = wb.create_sheet("Pending (all details)")
	rows = []
	for r in d.rows:
		for i in r.lines:
			rows.append([r.jobber, r.ref, r.sales_order, r.customer, r.date, r.days, "Yes" if r.late else "", STAGES[r.stage][0], RM_FLAGS[r.rm_flag][0],
			             i.item_code, i.item_name, i.stock_uom, flt(i.qty), flt(i.received_qty),
			             max(flt(i.qty) - flt(i.received_qty), 0), r.created_by])
	sheet(ws, ["Jobber", "SCO PO", "Sales Order", "Customer", "Date", "Days", f"Over {LATE_DAYS} days", "Next step", "Raw material sent",
	           "Item", "Item Name", "UOM", "Ordered", "Received", "Pending", "Raised by"],
	      rows, [30, 18, 18, 28, 11, 6, 6, 24, 26, 32, 32, 6, 10, 10, 10, 18])

	ws = wb.create_sheet("Raw material check")
	rows = []
	for r in d.rows:
		for m in r.rm:
			flag = "Sent less" if m.diff < -RM_TOL else "Sent extra" if m.diff > RM_TOL else "As needed"
			rows.append([r.jobber, r.ref, r.sales_order, r.customer, RM_FLAGS[r.rm_flag][0], m.rm_item_code, m.stock_uom,
			             flt(m.required), flt(m.sent), flt(m.diff), flag])
	sheet(ws, ["Jobber", "SCO PO", "Sales Order", "Customer", "Order flag", "Raw material", "UOM", "Needed", "Sent (net)",
	           "Difference (+ extra / - less)", "This item"], rows, [30, 18, 18, 28, 26, 36, 8, 11, 11, 14, 12])

	ws = wb.create_sheet("Today")
	rows = [["Received back", x.purchase_order, x.sales_order, x.customer, x.supplier_name, x.item_text, flt(x.qty)] for x in d.received_today]
	rows += [["New SCO PO", n.purchase_order, n.sales_order, n.customer, n.supplier_name, f"raised by {n.created_by}", flt(n.qty)] for n in d.new_today]
	rows += [["Raw material sent", s.purchase_order, s.sales_order, s.customer, s.jobber, s.item_text, None]
	         for s in d.sent_today]
	sheet(ws, ["What", "SCO PO", "Sales Order", "Customer", "Jobber", "Item / Details", "Qty"], rows, [16, 18, 18, 28, 30, 34, 10])

	ws = wb.create_sheet("No Subcontracting Order")
	sheet(ws, ["SCO PO", "Sales Order", "Customer", "Jobber", "Date", "Qty"],
	      [[p.name, p.sales_order, p.customer, p.supplier_name, p.transaction_date, flt(p.qty)] for p in d.no_sco], [18, 18, 28, 30, 12, 10])
	bio = io.BytesIO()
	wb.save(bio)
	return bio.getvalue()


# ------------------------------------------------------------------ send
def _subject(d):
	company = frappe.defaults.get_global_default("company") or ""
	return _("{0} | Jobber Report | {1} | {2} SCO POs open · {3} pcs pending · {4} pcs received today").format(
		company, formatdate(d.day, "dd-MM-yyyy"), d.total.open, _n(d.total.pending), _n(d.total.rx_qty)).lstrip(" |")


def _recipients():
	raw = frappe.db.get_single_value("Admin Settings", "jobber_report_recipients") or ""
	out = []
	for part in raw.replace(";", ",").replace("\n", ",").split(","):
		part = part.strip()
		if part and frappe.utils.validate_email_address(part):
			out.append(part)
	return sorted(set(out))


def send(recipients=None, day=None):
	d = build(day or nowdate())
	recipients = recipients or _recipients()
	if not recipients:
		return 0
	frappe.sendmail(recipients=recipients, subject=_subject(d), message=mail_html(d), now=True,
	                attachments=[{"fname": f"Jobber Report {formatdate(d.day, 'dd-MM-yyyy')}.xlsx", "fcontent": excel(d)}])
	return len(recipients)


def send_scheduled(day=None):
	"""report_schedule.run_due, at the time set in Admin Settings › Daily Jobber Report Email."""
	try:
		send(day=day)
	except Exception:
		frappe.log_error(frappe.get_traceback(), "Jobber Report")


def _check_admin():
	from erp_dacsinc_custom.order_flow_permissions import is_admin

	if not (is_admin() or "System Manager" in frappe.get_roles()):
		frappe.throw(_("Only Admin can send this report."), frappe.PermissionError)


@frappe.whitelist()
def preview():
	"""Admin Settings › Daily Jobber Report Email › Send Now shows this first: the daily mail exactly as it will go."""
	_check_admin()
	d = build()
	return {"subject": _subject(d), "recipients": ", ".join(_recipients()), "html": mail_html(d)}


@frappe.whitelist()
def send_now():
	"""Sent from the preview's Send button, to the saved Send To list."""
	_check_admin()
	sent = send()
	if not sent:
		frappe.throw(_("Add at least one email ID under Send To and save first."))
	return sent


# ------------------------------------------------------------------ Jobber Tracker page
TRACKER_PAGE = "jobber-tracker"


def _check_tracker():
	"""Whoever may open the Jobber Tracker page (its Page roles) may read its data."""
	if not frappe.get_doc("Page", TRACKER_PAGE).is_permitted():
		frappe.throw(_("Not permitted to open the Jobber Tracker."), frappe.PermissionError)


def _po_url(po):
	return f"/app/purchase-order/{po}" if po else ""


@frappe.whitelist()
def get_tracker(scope="open", from_date=None, to_date=None):
	"""Jobber Tracker page: the same build() as the daily email, so the Open view's counts equal the mail.
	scope: open | completed | all — Completed adds the finished SCO POs, to track which jobbers got raw material
	less / extra overall. from_date / to_date filter on the SCO PO date. Only SCO PO numbers go out (never the
	Subcontracting Order / receipt / stock entry behind them)."""
	_check_tracker()
	scope = scope if scope in ("open", "completed", "all") else "open"
	from_date = getdate(from_date) if from_date else None
	to_date = getdate(to_date) if to_date else None
	d = build(nowdate())
	rows = []
	if scope in ("open", "all"):
		rows += [r for r in d.rows if (not from_date or getdate(r.date) >= from_date) and (not to_date or getdate(r.date) <= to_date)]
	if scope in ("completed", "all"):
		rows += _sco_rows(d.day, completed=True, from_date=from_date, to_date=to_date)
	rows.sort(key=lambda r: (str(r.date), r.ref))
	stages = dict(STAGES)
	if scope != "open":
		stages["done"] = DONE_STAGE
	new_pos = {n.purchase_order for n in d.new_today}
	rx_pos = {x.purchase_order for x in d.received_today}
	sent_pos = {x.purchase_order for x in d.sent_today}

	def row(r):
		return {
			"ref": r.ref, "url": _po_url(r.ref), "jobber": r.jobber, "date": str(r.date), "days": r.days, "late": r.late,
			"sales_order": r.sales_order, "customer": r.customer, "stage": r.stage, "rm_flag": r.rm_flag,
			"ordered": r.ordered, "received": r.received, "pending": r.pending, "item_list": r.item_list,
			"created_by": r.created_by,
			"today": [k for k, pos in (("new", new_pos), ("rx", rx_pos), ("sent", sent_pos)) if r.ref in pos],
			"lines": [{"item_code": i.item_code, "item_name": i.item_name, "uom": i.stock_uom, "ordered": flt(i.qty),
			           "received": flt(i.received_qty), "pending": max(flt(i.qty) - flt(i.received_qty), 0)} for i in r.lines],
			"rm": [{"item_code": m.rm_item_code, "uom": m.stock_uom, "required": flt(m.required), "sent": flt(m.sent),
			        "diff": flt(m.diff)} for m in r.rm],
		}

	def today(kind, x, jobber, details, qty):
		return {"kind": kind, "ref": x.purchase_order or "", "url": _po_url(x.purchase_order), "jobber": jobber,
		        "sales_order": x.sales_order, "customer": x.customer, "details": details, "qty": None if qty is None else flt(qty)}

	return {
		"day": str(d.day), "late_days": LATE_DAYS, "rm_tol": RM_TOL, "scope": scope,
		"from_date": str(from_date or ""), "to_date": str(to_date or ""),
		"rows": [row(r) for r in rows],
		"today": [today("rx", x, x.supplier_name, x.item_text, x.qty) for x in d.received_today]
		+ [today("new", n, n.supplier_name, _("raised by {0}").format(n.created_by), n.qty) for n in d.new_today]
		+ [today("sent", x, x.jobber, x.item_text, None) for x in d.sent_today],
		"no_sco": [{"ref": p.name, "url": _po_url(p.name), "jobber": p.supplier_name, "date": str(p.transaction_date),
		            "sales_order": p.sales_order, "customer": p.customer, "qty": flt(p.qty)} for p in d.no_sco],
		"stages": {k: {"title": v[0], "hint": v[1], "color": v[2]} for k, v in stages.items()},
		"rm_flags": {k: {"title": v[0], "hint": v[1], "color": v[2], "icon": v[3]} for k, v in RM_FLAGS.items()},
	}


@frappe.whitelist()
def tracker_excel():
	"""Jobber Tracker › Download Excel: the daily email's attachment, for today."""
	_check_tracker()
	d = build(nowdate())
	frappe.response["filename"] = f"Jobber Tracker {formatdate(d.day, 'dd-MM-yyyy')}.xlsx"
	frappe.response["filecontent"] = excel(d)
	frappe.response["type"] = "binary"
