"""Daily Embroidery Pending email (docs/embroidery-pending-report.md).

Every evening (time: Admin Settings, report_schedule.py) the Admin gets one mail about Embroidery Work Orders: what was sent and moved today,
and everything still pending, in five groups — Panel and Full Piece against an SCO / subcontract PO, Full Piece
against a normal PO, Full Piece straight from a Sales Order, and direct embroidery (work type Stock Transfer).
The full list goes as an Excel attachment.

"Pending" follows order_flow_api._EWO_OPEN_SQL: an EWO's own status stays Open for its whole life, so a Panel job
is pending until its stage is "Returned to Jobber (Closed)", any other job while a line has ordered > received.
"""

import io
import re

import frappe
from frappe import _
from frappe.utils import add_days, cint, date_diff, escape_html, flt, formatdate, get_url, getdate, nowdate

from erp_dacsinc_custom.report_schedule import when_text

PANEL, FULL_PIECE, TRANSFER = "Panel Job Work", "Full Piece Job Work", "Stock Transfer"
PANEL_CLOSED = "Returned to Jobber (Closed)"
OLD_DAYS = 7

# group key → (short name, what it is — one plain line)
GROUPS = {
	"panel": (_("Panel (SCO)"),
	          _("Panels of a stitching (subcontract) order sent to an embroidery jobber.")),
	"fp_sco": (_("Full Piece (SCO)"),
	           _("Stitched pieces of a subcontract order sent to an embroidery jobber.")),
	"fp_po": (_("Full Piece (Purchase Order)"),
	          _("Bought-in pieces of a normal Purchase Order sent to an embroidery jobber.")),
	"fp_so": (_("Full Piece (Sales Order)"),
	          _("Pieces sent straight from a Sales Order to an embroidery jobber.")),
	"direct": (_("Direct Embroidery"),
	           _("Our stock sent to an embroidery jobber by Stock Entry, collected back later.")),
}

# Panel steps, as the PO's panel dialog (Step 1 … Step 4): stage → (step no., where it is now, what to do next, whose move).
# "us" = the goods are with us and we must act; "jobber" = waiting on the embroidery jobber.
PANEL_STEPS = {
	"Pending Process Start": (0, _("Not started"), _("Get panels from stitcher"), "us"),
	"Received from Jobber (Internal)": (1, _("Panels in from stitcher"), _("Send to embroidery"), "us"),
	"Sent to Panel Jobber": (2, _("At embroidery jobber"), _("Receive back"), "jobber"),
	"Received from Panel Jobber": (3, _("Back from embroidery"), _("Return to stitcher"), "us"),
	PANEL_CLOSED: (4, _("Returned to stitcher"), _("Done"), "done"),
}


def _steps(w, ordered, received):
	"""(step no., total steps, where it is now, next to do, whose move)."""
	if w.work_type == PANEL:
		no, now, nxt, who = PANEL_STEPS.get(w.panel_stage or "Pending Process Start", (0, w.panel_stage, "", "us"))
		if no == 2 and 0.001 < received < ordered - 0.001:   # part of the panels are back, the rest still out
			return no, 4, _("{0} of {1} back").format(_n(received), _n(ordered)), _("Receive the rest"), "jobber"
		return no, 4, now, nxt, who
	if received >= ordered - 0.001:
		return 2, 2, _("Back from embroidery"), _("Done"), "done"
	if received > 0.001:
		return 1, 2, _("{0} of {1} back").format(_n(received), _n(ordered)), _("Receive the rest"), "jobber"
	return 1, 2, _("At embroidery jobber"), _("Receive back"), "jobber"


SETTINGS_FIELDS = ("ewo_report_enabled", "ewo_report_recipients")

# Where a job came from (cards + breakup rows) and the stage it is in now (cards + breakup columns).
SOURCES = {"sco": _("SCO PO"), "po": _("Purchase Order"), "so": _("Sales Order"), "direct": _("Direct")}
SOURCE_OF = {"panel": "sco", "fp_sco": "sco", "fp_po": "po", "fp_so": "so", "direct": "direct"}
STAGES = {
	"not_started": (_("Not started"), _("panels not yet in from stitcher")),
	"to_send": (_("With us — send to embroidery"), _("panels in from stitcher")),
	"at_jobber": (_("At embroidery jobber"), _("nothing back yet")),
	"part": (_("Part received"), _("rest still at embroidery jobber")),
	"to_return": (_("Back — return to stitcher"), _("panels back, send to stitcher")),
}


# Stage rows of the "where the goods are now" table, in work order: (where the goods are, what has to happen next, side).
STAGE_STORY = {
	"not_started": (_("Panels still with the stitching jobber"), _("Bring panels in from the stitcher"), "us"),
	"to_send": (_("Panels with us, in from the stitcher"), _("Send to embroidery jobber"), "us"),
	"at_jobber": (_("At embroidery jobber — nothing back yet"), _("Receive back from embroidery jobber"), "jobber"),
	"part": (_("At embroidery jobber — part received back"), _("Receive the rest"), "jobber"),
	"to_return": (_("Panels with us, back from embroidery"), _("Send back to the stitching jobber"), "us"),
}


DONE_STAGE = (_("Completed"), _("Done"), "done")


def _stage_key(w, step_no, ordered, received):
	if w.work_type == PANEL:
		if step_no == 0:
			return "not_started"
		if step_no == 1:
			return "to_send"
		if step_no == 3:
			return "to_return"
		if step_no == 4:
			return "done"
	if received >= ordered - 0.001:
		return "done"
	return "part" if received > 0.001 else "at_jobber"


def _group(w):
	if w.work_type == TRANSFER:
		return "direct"
	if w.work_type == PANEL:
		return "panel"
	if w.subcontracting_order:
		return "fp_sco"
	if w.purchase_order:
		return "fp_sco" if w.po_subcontracted else "fp_po"
	return "fp_so"


# ------------------------------------------------------------------ data
def build(report_date=None, activity_date=None, scope="open", from_date=None, to_date=None):
	"""Pending as of report_date (today); what was sent / received on activity_date (default: the same day —
	kept separate so another day's activity can be shown against today's pending).
	scope: open (default, for daily email) | completed | all. from_date / to_date filter rows by EWO date."""
	day = getdate(report_date or nowdate())
	act = getdate(activity_date or day)
	scope = scope if scope in ("open", "completed", "all") else "open"
	fd = getdate(from_date) if from_date else None
	td = getdate(to_date) if to_date else None
	wos = frappe.db.sql("""
		SELECT e.name, e.date, e.creation, e.modified, e.owner, e.work_type, e.panel_stage, e.full_piece_stage, e.status,
		       COALESCE(NULLIF(e.panel_jobber, ''), e.full_piece_jobber) AS jobber,
		       e.purchase_order, e.subcontracting_order, e.saels_order_id, e.notes, e.from_warehouse,
		       e.stock_entry_sent, po.is_subcontracted AS po_subcontracted,
		       COALESCE(sco.supplier, po.supplier) AS stitch_jobber
		FROM `tabEmbroidery Work Order` e
		LEFT JOIN `tabPurchase Order` po ON po.name = e.purchase_order
		LEFT JOIN `tabSubcontracting Order` sco ON sco.name = e.subcontracting_order
		WHERE e.docstatus = 1 AND DATE(e.creation) <= %(day)s""", {"day": day}, as_dict=True)
	if not wos:
		return _empty(day)
	names = [w.name for w in wos]
	items = frappe.db.sql("""SELECT parent, idx, item_code, item_name, ordered_qty, received_qty, same_item, target_item, uom
		FROM `tabEmbroidery Work Order Item` WHERE parent IN %(n)s ORDER BY parent, idx""", {"n": names}, as_dict=True)
	receipts = frappe.db.sql("""SELECT parent, date, qty, source_item, target_item, to_warehouse, stock_entry
		FROM `tabEmbroidery Work Order Receipt` WHERE parent IN %(n)s AND date = %(act)s ORDER BY parent, idx""",
		{"n": names, "act": act}, as_dict=True)
	# Sales Order: the EWO's own, else the PO lines' (one PO can serve one order here)
	so_of_po = dict(frappe.db.sql("""SELECT parent, MAX(sales_order) FROM `tabPurchase Order Item`
		WHERE parent IN %(p)s AND IFNULL(sales_order, '') != '' GROUP BY parent""",
		{"p": [w.purchase_order for w in wos if w.purchase_order] or [""]}))
	sos = {w.saels_order_id or so_of_po.get(w.purchase_order) for w in wos} - {None, ""}
	customer = dict(frappe.db.sql("SELECT name, customer_name FROM `tabSales Order` WHERE name IN %(s)s",
	                              {"s": list(sos) or [""]}))
	suppliers = {w.jobber for w in wos} | {w.stitch_jobber for w in wos}
	sup_name = dict(frappe.db.sql("SELECT name, supplier_name FROM tabSupplier WHERE name IN %(s)s",
	                              {"s": [s for s in suppliers if s] or [""]}))
	users = dict(frappe.db.sql("SELECT name, full_name FROM tabUser WHERE name IN %(u)s",
	                           {"u": list({w.owner for w in wos})}))

	by_parent = {}
	for it in items:
		by_parent.setdefault(it.parent, []).append(it)
	stamp = formatdate(act, "dd-MM-yyyy")

	rows, created, moved = [], [], []
	for w in wos:
		lines = by_parent.get(w.name, [])
		ordered = sum(flt(i.ordered_qty) for i in lines)
		received = sum(flt(i.received_qty) for i in lines)
		pending = sum(max(flt(i.ordered_qty) - flt(i.received_qty), 0) for i in lines)
		if w.work_type == PANEL:
			is_open = (w.panel_stage or "") != PANEL_CLOSED
		else:
			is_open = any(flt(i.ordered_qty) - flt(i.received_qty) > 0.001 for i in lines)
		step_no, step_total, stage, next_step, who = _steps(w, ordered, received)
		so = w.saels_order_id or so_of_po.get(w.purchase_order) or ""
		ref_dt, ref = _ref(w, so)
		row = frappe._dict(
			ref_dt=ref_dt, ref=ref, name=w.name, group=_group(w), work_type=w.work_type, date=w.date, days=date_diff(day, w.date),
			# embroidery jobber: Panel Jobber / Full Piece Jobber of the work order; stitching jobber: the SCO PO's supplier
			jobber=sup_name.get(w.jobber, w.jobber or "") or _("Not assigned yet"),
			stitch_jobber=sup_name.get(w.stitch_jobber, w.stitch_jobber or "") if _group(w) in ("panel", "fp_sco") else "",
			purchase_order=w.purchase_order or "", sco=w.subcontracting_order or "", sales_order=so,
			customer=customer.get(so, ""), stage=stage, step_no=step_no, step_total=step_total, next_step=next_step, who=who, ordered=ordered, received=received, pending=pending,
			item_list=_item_list(lines), lines=lines, notes=_first_note(w.notes),
			created_by=users.get(w.owner) or w.owner, stock_entry=w.stock_entry_sent or "",
			from_warehouse=w.from_warehouse or "", is_open=is_open,
			source=SOURCE_OF[_group(w)], stage_key=_stage_key(w, step_no, ordered, received),
			with_us=received if w.work_type == PANEL and step_no == 3 else (ordered if w.work_type == PANEL and step_no in (0, 1) else 0))
		row_date = getdate(w.date) if w.date else getdate(w.creation)
		in_range = (not fd or row_date >= fd) and (not td or row_date <= td)
		if in_range and ((scope == "open" and is_open) or (scope == "completed" and not is_open) or scope == "all"):
			rows.append(row)
		if getdate(w.creation) == act:
			created.append(row)
		# what moved today: Stock Transfer receipts are dated rows; Panel / Full Piece write a dated line in Notes
		if w.work_type == TRANSFER:
			for r in receipts:
				if r.parent == w.name:
					moved.append(frappe._dict(name=w.name, ref_dt=row.ref_dt, ref=row.ref, group=row.group, jobber=row.jobber,
						stitch_jobber=row.stitch_jobber, time="", what=_("{0} pcs came back — {1}{2} (into {3})").format(
							_n(r.qty), r.source_item, "" if r.target_item in (None, "", r.source_item) else f" → {r.target_item}",
							r.to_warehouse or ""), qty=flt(r.qty), kind="all" if received >= ordered - 0.001 else "part"))
		else:
			for line in (w.notes or "").splitlines():
				m = re.match(r"\s*•\s*(\d{2}-\d{2}-\d{4})\s+([\d:]+\s*[AP]M):\s*(.+)", line)
				if m and m.group(1) == stamp:
					moved.append(frappe._dict(name=w.name, ref_dt=row.ref_dt, ref=row.ref, group=row.group, jobber=row.jobber,
					                          stitch_jobber=row.stitch_jobber, time=m.group(2), what=_plain_note(m.group(3), row.step_total),
					                          qty=None, kind=_note_kind(m.group(3))))

		# Full Piece receiving writes no dated line (and Panel's "Partial Receipt" line has no qty), so a job changed
		# today with something back is listed with its running total — the mail can't know how many came today.
		if (w.work_type != TRANSFER and received > 0.001 and getdate(w.modified) == act
				and not any(m.name == w.name for m in moved)):
			moved.append(frappe._dict(name=w.name, ref_dt=row.ref_dt, ref=row.ref, group=row.group, jobber=row.jobber,
				stitch_jobber=row.stitch_jobber, time=w.modified.strftime("%I:%M %p"),
				what=_back_text(ordered, received), qty=None, kind="all" if received >= ordered - 0.001 else "part"))

	rows.sort(key=lambda r: (str(r.date), r.name))
	created.sort(key=lambda r: r.name)
	summary = []
	for key, (head, _hint) in GROUPS.items():
		rs = [r for r in rows if r.group == key]
		summary.append(frappe._dict(key=key, label=head, open=len(rs), ordered=sum(r.ordered for r in rs),
			received=sum(r.received for r in rs), pending=sum(r.pending for r in rs),
			old=sum(1 for r in rs if r.days > OLD_DAYS), oldest=max([r.days for r in rs] or [0]),
			created=sum(1 for r in created if r.group == key), moved=len({m.name for m in moved if m.group == key})))
	jobbers = {}
	for r in rows:
		j = jobbers.setdefault(r.jobber or _("(no jobber)"), frappe._dict(jobber=r.jobber or _("(no jobber)"), open=0, pending=0, oldest=0))
		j.open += 1
		j.pending += r.pending
		j.oldest = max(j.oldest, r.days)
	return frappe._dict(
		day=day, act=act, word=_word(day, act), rows=rows, created=created, moved=moved, summary=summary,
		jobbers=sorted(jobbers.values(), key=lambda j: -j.pending),
		total=frappe._dict(our_move=sum(1 for r in rows if r.who == "us"), at_jobber=sum(1 for r in rows if r.who == "jobber"),
		                   at_jobber_qty=sum(r.pending for r in rows if r.who == "jobber"), part=sum(1 for r in rows if 0.001 < r.received < r.ordered - 0.001),
		                   open=len(rows), pending=sum(r.pending for r in rows), old=sum(1 for r in rows if r.days > OLD_DAYS),
		                   created=len(created), created_qty=sum(r.ordered for r in created),
		                   moved=len({m.name for m in moved}),
		                   received_today=sum(m.qty or 0 for m in moved)))


def _note_kind(text):
	"""What a dated Notes line is: all received / part received / any other step change."""
	if text.startswith("Full Receipt Complete"):
		return "all"
	if text.startswith("Partial Receipt") or text.startswith("Received over"):
		return "part"
	return "update"


def _back_text(ordered, received):
	if received >= ordered - 0.001:
		return _("All {0} pcs back from embroidery jobber").format(_n(ordered))
	return _("Now {0} of {1} pcs back · {2} still with embroidery jobber").format(
		_n(received), _n(ordered), _n(ordered - received))


def _word(day, act):
	"""How the mail names the activity day: Today / Yesterday / the date."""
	if act == day:
		return _("Today")
	if act == getdate(add_days(day, -1)):
		return _("Yesterday")
	return formatdate(act, "dd-MM-yyyy")


def _ref(w, so):
	"""The number the team knows the work by: the Embroidery Work Order only for direct embroidery; else the SCO PO /
	PO it was sent from, or the Sales Order."""
	if w.work_type == TRANSFER:
		return "Embroidery Work Order", w.name
	if w.purchase_order:
		return "Purchase Order", w.purchase_order
	if w.subcontracting_order:
		return "Subcontracting Order", w.subcontracting_order
	if so:
		return "Sales Order", so
	return "Embroidery Work Order", w.name


def _empty(day):
	return frappe._dict(day=getdate(day), act=getdate(day), word=_("Today"), rows=[], created=[], moved=[], jobbers=[],
		summary=[frappe._dict(key=k, label=v[0], open=0, ordered=0, received=0, pending=0, old=0, oldest=0, created=0, moved=0)
		         for k, v in GROUPS.items()],
		total=frappe._dict(our_move=0, at_jobber=0, at_jobber_qty=0, part=0, open=0, pending=0, old=0, created=0, created_qty=0, moved=0, received_today=0))


def _item_list(lines):
	"""First item and how many more (a work order often has one item in many sizes)."""
	codes = list(dict.fromkeys(i.item_code for i in lines))
	if len(codes) <= 2:
		return ", ".join(codes)
	return _("{0} + {1} more").format(codes[0], len(codes) - 1)


def _plain_note(text, total=4):
	"""A system line from Notes as a step: "Status changed to 'Sent to Panel Jobber'. Comment: x" →
	"Step 2 of 4: Sent to embroidery jobber — x"."""
	text = text.strip()
	comment = ""
	if "Comment:" in text:
		text, comment = (x.strip() for x in text.split("Comment:", 1))
	m = re.match(r"Status changed to '(.+?)'", text)
	if m and m.group(1) in PANEL_STEPS:
		no, now, _next, _who = PANEL_STEPS[m.group(1)]
		text = _("Step {0} of 4: {1}").format(no, now)
	elif m:
		text = m.group(1)
	elif text.startswith("Full Receipt Complete"):
		text = _("All pieces received back from embroidery jobber")
	elif text.startswith("Partial Receipt logged"):
		text = _("Part received back — the rest is still with the embroidery jobber")
	return text + (f" — {comment}" if comment else "")


def _first_note(notes):
	"""What the user typed: Notes without the system's dated "• dd-mm-yyyy …" lines."""
	keep = [ln.strip() for ln in (notes or "").splitlines() if ln.strip() and not ln.strip().startswith("•")]
	return " ".join(keep)[:120]


def _n(x):
	x = flt(x, 2)
	return f"{x:,.0f}" if x == int(x) else f"{x:,.2f}"


# ------------------------------------------------------------------ mail
# Email-safe: tables and inline styles only (Gmail / Outlook / phones). Written for someone who doesn't use the
# ERP every day: plain words, short type names, status in words, late rows in red.
INK, MUTED, LINE, SOFT, HEAD = "#0f172a", "#64748b", "#e2e8f0", "#f8fafc", "#e0e7ff"
ACCENT, GREEN, RED, AMBER = "#3730a3", "#047857", "#b91c1c", "#b45309"
TONES = {"amber": ("#fef3c7", "#92400e"), "blue": ("#dbeafe", "#1e40af"), "grey": ("#f1f5f9", "#475569"),
         "green": ("#d1fae5", "#065f46"), "red": ("#fee2e2", "#991b1b")}
FONT = "font-family:'Segoe UI',Roboto,Helvetica,Arial,sans-serif;"
MAX_ROWS = 40


def _link(r):
	"""Link to the row's reference document (SO / PO / SCO PO, or the Embroidery Work Order for direct)."""
	if r.group == "direct":
		# direct embroidery is worked from the Order Flow dashboard, not the work order form: open its
		# Embroidery Transfers tab searched for this job (order_flow.js apply_link_args)
		from urllib.parse import urlencode

		url = get_url("/app/order-flow?" + urlencode({"tab": "uniform", "search": r.name}))
	else:
		url = get_url(f"/app/{frappe.scrub(r.ref_dt).replace('_', '-')}/{r.ref}")
	return f'<a href="{url}" style="color:{ACCENT};text-decoration:none;font-weight:600;">{escape_html(r.ref)}</a>'


def _step_cell(r):
	"""One cell: "Step 3/4 · Back from embroidery" and under it the next step — red when the move is ours."""
	color = RED if r.who == "us" else AMBER
	return (f'<div style="white-space:nowrap;"><b>{_("Step {0}/{1}").format(r.step_no, r.step_total)}</b> · {escape_html(r.stage)}</div>'
	        f'<div style="white-space:nowrap;color:{color};font-weight:700;">→ {escape_html(r.next_step)}'
	        f'{" (" + _("our move") + ")" if r.who == "us" else ""}</div>')


def _pill(text, tone):
	bg, fg = TONES[tone]
	return (f'<span style="display:inline-block;padding:2px 8px;border-radius:10px;background:{bg};color:{fg};'
	        f'font-size:11.5px;font-weight:600;white-space:nowrap;">{escape_html(text)}</span>')


def _tbl(head, body, right=(), nowrap=(0,)):
	"""body: list of cell lists, or {"cells": [...], "bg": colour, "bold": True}."""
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
	        f'border:1px solid {LINE};">{"<tr>" + th + "</tr>"}{"".join(trs)}</table>')


def _part(letter, title, sub=""):
	"""A big part heading: A / B / C."""
	return (f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="margin:28px 0 4px;"><tr>'
	        f'<td width="34" style="vertical-align:top;"><div style="width:28px;height:28px;border-radius:14px;background:{ACCENT};'
	        f'color:#fff;text-align:center;line-height:28px;font-weight:700;{FONT}">{letter}</div></td>'
	        f'<td style="{FONT}"><div style="font-size:17px;font-weight:700;color:{INK};">{title}</div>'
	        + (f'<div style="font-size:12.5px;color:{MUTED};">{sub}</div>' if sub else "") + '</td></tr></table>')


def _sub(title, hint=""):
	return (f'<div style="margin:16px 0 6px;{FONT}"><span style="font-size:14px;font-weight:700;color:{INK};">{title}</span>'
	        + (f'<span style="font-size:12px;color:{MUTED};"> — {hint}</span>' if hint else "") + '</div>')


def _none(text):
	return f'<div style="padding:10px 12px;background:{SOFT};border:1px dashed {LINE};color:{MUTED};font-size:13px;{FONT}">{text}</div>'


def _tile(label, value, sub, color):
	return (f'<td width="25%" style="padding:12px 14px;border:1px solid {LINE};border-top:4px solid {color};background:#ffffff;{FONT}">'
	        f'<div style="font-size:12px;color:{MUTED};font-weight:600;">{label}</div>'
	        f'<div style="font-size:26px;font-weight:700;color:{color};margin-top:2px;">{value}</div>'
	        f'<div style="font-size:12px;color:{MUTED};">{sub}</div></td>')


def _days(r):
	if r.days > OLD_DAYS:
		return f'<span style="color:{RED};font-weight:700;">{r.days} {_("days")}</span>'
	return f'{r.days} {_("days") if r.days != 1 else _("day")}'


def _for(r):
	"""What the work order is for, in one short line."""
	if r.group == "direct":
		return escape_html(r.notes)
	if r.group in ("panel", "fp_sco"):
		bits = [r.customer, _("stitching: {0}").format(r.stitch_jobber) if r.stitch_jobber else "", r.sco or r.purchase_order]
	elif r.group == "fp_po":
		bits = [r.customer, r.purchase_order]
	else:
		bits = [r.customer, r.sales_order]
	return escape_html(" · ".join(b for b in bits if b))


def mail_html(d):
	"""One total, then each count as a heading with its jobs listed under it:
	A. we must send (goods with us), B. waiting for each embroidery jobber (goods there), C. today."""
	e = escape_html
	t = d.total
	short = {k: v[0] for k, v in GROUPS.items()}
	out = [f'<div style="max-width:1000px;{FONT}color:{INK};">']
	out.append(f'<div style="background:{ACCENT};color:#fff;padding:14px 18px;border-radius:10px;{FONT}">'
	           f'<div style="font-size:19px;font-weight:700;">{_("Embroidery — {0}, {1} — {2} jobs open").format(d.day.strftime("%A"), formatdate(d.day, "dd-MM-yyyy"), t.open)}</div>'
	           f'<div style="font-size:12.5px;opacity:.9;margin-top:2px;">{_("1 job = 1 Embroidery Work Order = one lot of goods sent to an embroidery jobber.")}</div></div>')

	def card(title, value, sub, color, width="25%"):
		return (f'<td width="{width}" style="padding:10px 12px;border:1px solid {LINE};border-top:4px solid {color};background:#fff;'
		        f'vertical-align:top;{FONT}"><div style="font-size:12.5px;color:{MUTED};font-weight:700;">{title}</div>'
		        f'<div style="font-size:28px;font-weight:700;color:{color};line-height:1.25;">{value}</div>'
		        f'<div style="font-size:12px;color:{MUTED};">{sub}</div></td>')

	# the Embroidery Tracker page: the same picture, live, with each job's details and action
	out.append(f'<div style="margin:10px 0 0;{FONT}"><a href="{get_url("/app/" + TRACKER_PAGE)}" style="display:inline-block;'
	           f'background:{ACCENT};color:#fff;text-decoration:none;font-weight:700;font-size:13.5px;padding:8px 14px;border-radius:6px;">'
	           f'{_("Open Embroidery Tracker")} →</a> <span style="font-size:12px;color:{MUTED};">'
	           f'{_("live list with every job’s details and action buttons")}</span></div>')

	# main cards: the whole picture first — every open job is either with us (section 2) or at a jobber (section 3)
	ours_n = sum(1 for r in d.rows if r.who == "us")
	wait = [r for r in d.rows if r.who == "jobber"]
	gap = '<td width="8" style="font-size:0;">&nbsp;</td>'
	out.append('<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="margin:12px 0 2px;"><tr>' + gap.join([
		card(_("Jobs open"), t.open, _("not finished — {0} with us + {1} at jobbers").format(ours_n, len(wait)), ACCENT, "34%"),
		card(_("We must send"), ours_n, _("goods with us — see 2 below"), RED if ours_n else GREEN, "33%"),
		card(_("Waiting for embroidery jobber"), len(wait), _("{0} pcs at jobbers — see 3 below").format(_n(sum(r.pending for r in wait))), AMBER, "33%"),
	]) + "</tr></table>")

	def heading(letter, title, note, color):
		return (f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="margin:24px 0 6px;"><tr>'
		        f'<td width="34" style="vertical-align:top;"><div style="width:28px;height:28px;border-radius:14px;background:{color};'
		        f'color:#fff;text-align:center;line-height:28px;font-weight:700;{FONT}">{letter}</div></td>'
		        f'<td style="{FONT}"><div style="font-size:17px;font-weight:700;color:{color};">{title}</div>'
		        f'<div style="font-size:12.5px;color:{MUTED};">{note}</div></td></tr></table>')

	def group_title(text, sub=""):
		return (f'<div style="margin:14px 0 5px;font-size:14px;font-weight:700;color:{INK};{FONT}">{text}'
		        + (f' <span style="font-weight:400;color:{MUTED};font-size:12.5px;">{sub}</span>' if sub else "") + "</div>")

	def came_from(r):
		return {"sco": _("SCO PO"), "po": _("Purchase Order"), "so": _("Sales Order"), "direct": _("Direct")}[r.source]

	# C. today
	# today first: count cards, then each thing that happened
	W = d.word
	out.append(heading("1", _("{0} — what happened").format(W.upper()) + (f" ({formatdate(d.act, 'dd-MM-yyyy')})" if d.act != d.day else ""),
	                   _("sent to embroidery, received back and other updates — {0}").format(W.lower()), "#1d4ed8"))
	n_part = len({m.name for m in d.moved if m.kind == "part"})
	n_all = len({m.name for m in d.moved if m.kind == "all"})
	n_upd = len({m.name for m in d.moved if m.kind == "update"})

	gap = '<td width="8" style="font-size:0;">&nbsp;</td>'
	out.append('<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="margin:4px 0 10px;"><tr>' + gap.join([
		card(_("Sent {0}").format(W.lower()), t.created, _("jobs · {0} pcs sent to embroidery").format(_n(t.created_qty)), "#1d4ed8"),
		card(_("All received {0}").format(W.lower()), n_all, _("jobs fully back from embroidery"), GREEN),
		card(_("Part received {0}").format(W.lower()), n_part, _("jobs partly back, rest still at jobber"), AMBER),
		card(_("Other updates {0}").format(W.lower()), n_upd, _("e.g. sent to jobber, returned to stitcher"), "#475569"),
	]) + "</tr></table>")
	refs_today = [r.ref for r in d.created] + [m.ref for m in {m.name: m for m in d.moved}.values()]

	def ref_cell(x):
		sub = (f'<div style="font-size:11px;color:{MUTED};">{e(x.name)}</div>' if x.ref != x.name and refs_today.count(x.ref) > 1 else "")
		return _link(x) + sub

	rows = [[_pill(_("Sent"), "blue"), ref_cell(r), e(short[r.group]),
	         e(_("{0} pcs sent to {1}").format(_n(r.ordered), r.jobber)) + (f'<div style="font-size:12px;color:{MUTED};">{e(r.item_list)} · {_("by")} {e(r.created_by)}</div>')]
	        for r in d.created]
	kind_pill = {"all": (_("All received"), "green"), "part": (_("Part received"), "amber"), "update": (_("Updated"), "grey")}
	rows += [[_pill(*kind_pill[m.kind]), ref_cell(m), e(short[m.group]),
	          e(m.what) + (f'<div style="font-size:12px;color:{MUTED};">{e(m.jobber)}{" · " + e(m.time) if m.time else ""}</div>')]
	         for m in d.moved]
	out.append(_tbl([_("What"), _("Ref No."), _("Type"), _("Details")], rows, nowrap=(0, 1, 2)) if rows else _none(_("Nothing sent or received {0}.").format(W.lower())))

	# A. goods with us — we must send
	ours = [r for r in d.rows if r.who == "us"]
	out.append(heading("2", _("WE MUST SEND — {0} jobs").format(len(ours)), _("the goods are with us"), RED))
	if not ours:
		out.append(_none(_("Nothing waiting on us.")))
	for key, what in (("to_return", _("Panels came back from embroidery — send back to the stitching jobber")),
	                  ("to_send", _("Panels in from the stitcher — send to the embroidery jobber")),
	                  ("not_started", _("Panels still at the stitcher — bring them in"))):
		rs = [r for r in ours if r.stage_key == key]
		if not rs:
			continue
		out.append(group_title(f"{e(what)} — {len(rs)}"))
		if key == "to_return":
			head, body = [_("Ref No."), _("Customer"), _("Item"), _("Pcs"), _("From embroidery jobber"), _("Send to"), _("Since")], [
				[_link(r), e(r.customer or "—"), e(r.item_list), f"<b>{_n(r.with_us)}</b>", e(r.jobber),
				 f'<b style="color:{RED};">{e(r.stitch_jobber or "—")}</b>', _days(r)] for r in rs]
		elif key == "to_send":
			head, body = [_("Ref No."), _("Customer"), _("Item"), _("Pcs"), _("Stitching jobber"), _("Send to"), _("Since")], [
				[_link(r), e(r.customer or "—"), e(r.item_list), f"<b>{_n(r.with_us)}</b>", e(r.stitch_jobber or "—"),
				 f'<b style="color:{RED};">{e(r.jobber)}</b>', _days(r)] for r in rs]
		else:
			head, body = [_("Ref No."), _("Customer"), _("Item"), _("Pcs"), _("Stitching jobber"), _("Embroidery jobber"), _("Since")], [
				[_link(r), e(r.customer or "—"), e(r.item_list), f"<b>{_n(r.ordered)}</b>", f'<b style="color:{RED};">{e(r.stitch_jobber or "—")}</b>',
				 e(r.jobber), _days(r)] for r in rs]
		out.append(_tbl(head, body, right=(3,), nowrap=(0, 3, 6)))

	# B. goods at embroidery jobbers — waiting to receive, one block per jobber (most pieces first)
	waiting = [r for r in d.rows if r.who == "jobber"]
	out.append(heading("3", _("WAITING FOR EMBROIDERY JOBBER — {0} jobs, {1} pcs").format(len(waiting), _n(sum(r.pending for r in waiting))),
	                   _("the goods are at the jobber, to be received back"), AMBER))
	if not waiting:
		out.append(_none(_("Nothing at embroidery jobbers.")))
	by_jobber = {}
	for r in waiting:
		by_jobber.setdefault(r.jobber, []).append(r)
	for jobber, rs in sorted(by_jobber.items(), key=lambda kv: -sum(r.pending for r in kv[1])):
		rs.sort(key=lambda r: (str(r.date), r.name))
		out.append(group_title(e(jobber) + " — " + _("{0} jobs, {1} pcs still there").format(len(rs), _n(sum(r.pending for r in rs))),
		                       _("(oldest {0} days)").format(max(r.days for r in rs))))
		body = []
		for r in rs[:MAX_ROWS]:
			back = (f'<span style="color:{AMBER};font-weight:700;">{_n(r.received)}</span>' if r.received > 0.001 else "0")
			body.append([_link(r), e(came_from(r)), e(r.customer or r.notes or "—"), e(r.item_list), _n(r.ordered), back,
			             f"<b>{_n(r.pending)}</b>", _days(r)])
		more = (f'<div style="font-size:12px;color:{MUTED};margin-top:4px;">{_("+ {0} more jobs of this jobber in the Excel.").format(len(rs) - MAX_ROWS)}</div>'
		        if len(rs) > MAX_ROWS else "")
		out.append(_tbl([_("Ref No."), _("Came from"), _("Customer / Notes"), _("Item"), _("Sent"), _("Back"), _("Still there"), _("Since")],
		                body, right=(4, 5, 6), nowrap=(0, 1, 4, 5, 6, 7)) + more)

	out.append(f'<div style="margin-top:18px;font-size:12px;color:{MUTED};{FONT}">'
	           + _("Since = days from when the job was sent; red = more than {0} days. Every detail is in the attached Excel. "
	               "Sent {1} from the ERP.").format(OLD_DAYS, when_text("embroidery_daily")) + "</div></div>")
	return "".join(out)


# ------------------------------------------------------------------ excel
def _plain(html_text):
	import html

	return html.unescape(html_text or "")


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
	late = lambda r: "Yes" if r.days > OLD_DAYS else ""
	who = {"us": "Us (send on)", "jobber": "Embroidery jobber", "done": "Done"}
	moved_by = {}
	for m in d.moved:
		moved_by.setdefault(m.name, []).append(m)
	kind_txt = {"all": "All received", "part": "Part received", "update": "Updated"}

	ws = wb.active
	ws.title = "Summary"
	sheet(ws, ["Count", "Value", "Detail"], [
		["Report date", formatdate(d.day, "dd-MM-yyyy"), ""],
		["Pending jobs", t.open, f"{_n(t.pending)} pcs not back yet"],
		["At embroidery jobber", t.at_jobber, f"{_n(t.at_jobber_qty)} pcs · {t.part} part received"],
		["With us — to send on", t.our_move, "to embroidery jobber or back to stitcher"],
		[f"Late (over {OLD_DAYS} days)", t.old, "sent over 7 days ago, not finished"],
		[f"Sent {d.word.lower()}", t.created, f"{_n(t.created_qty)} pcs"],
		[f"Received {d.word.lower()}", len({m.name for m in d.moved if m.kind in ("all", "part")}), ""],
		[f"Other updates {d.word.lower()}", len({m.name for m in d.moved if m.kind == "update"}), ""],
	], [28, 14, 50])
	ws.append([])
	ws.append(["Type", "Pending jobs", "Sent", "Received", "Pcs not back", f"Late (over {OLD_DAYS} days)", "Oldest (days)", f"Sent {d.word.lower()}", f"Updated {d.word.lower()}"])
	for c in ws[ws.max_row]:
		c.font, c.fill = bold, fill
	for x in d.summary:
		ws.append([x.label, x.open, x.ordered, x.received, x.pending, x.old, x.oldest, x.created, x.moved])
	ws.append([])
	ws.append(["Came from", "Type"] + [v[0] for v in STAGES.values()] + ["Total jobs", "Pcs not back", "Late"])
	for c in ws[ws.max_row]:
		c.font, c.fill = bold, fill
	for gkey, (gname, _w) in GROUPS.items():
		rs = [r for r in d.rows if r.group == gkey]
		ws.append([SOURCES[SOURCE_OF[gkey]], gname] + [sum(1 for r in rs if r.stage_key == k) for k in STAGES]
		          + [len(rs), sum(r.pending for r in rs), sum(1 for r in rs if r.days > OLD_DAYS)])
	ws.append(["Total", ""] + [sum(1 for r in d.rows if r.stage_key == k) for k in STAGES] + [len(d.rows), t.pending, t.old])
	for c in ws[ws.max_row]:
		c.font = Font(bold=True)

	pend_head = ["Ref No. (SO / PO / SCO PO)", "Embroidery No.", "Came from", "Type", "Stage now", "Sent on", "Days", "Late", "Step", "Now", "Next", "Whose move",
	             "Embroidery Jobber", "Stitching Jobber", "Customer", "Sales Order", "Purchase Order", "SCO", "Item Sent", "Item Name",
	             "Comes Back As", "UOM", "Sent", "Received", "At Jobber", "From Warehouse", "Stock Entry", "Notes", "Sent by"]
	pend_w = [20, 16, 14, 24, 26, 11, 6, 6, 7, 28, 22, 16, 26, 26, 28, 18, 18, 18, 30, 30, 30, 6, 9, 9, 9, 20, 18, 36, 18]

	def item_rows(r):
		out = []
		for i in r.lines:
			out.append([r.ref, r.name, SOURCES[r.source], GROUPS[r.group][0], STAGES.get(r.stage_key, DONE_STAGE)[0], r.date, r.days, late(r), f"{r.step_no}/{r.step_total}", r.stage, r.next_step,
			            who.get(r.who, ""), r.jobber, r.stitch_jobber, r.customer, r.sales_order, r.purchase_order, r.sco,
			            i.item_code, i.item_name, i.target_item if not cint(i.same_item) and i.target_item else i.item_code, i.uom,
			            flt(i.ordered_qty), flt(i.received_qty), max(flt(i.ordered_qty) - flt(i.received_qty), 0),
			            r.from_warehouse, r.stock_entry, r.notes, r.created_by])
		return out

	ws = wb.create_sheet("Pending (all details)")
	sheet(ws, pend_head, [x for r in d.rows for x in item_rows(r)], pend_w)

	ws = wb.create_sheet(f"Sent {d.word.lower()}"[:31])
	sheet(ws, [f"Received {d.word.lower()} too"] + pend_head,
	      [["Yes" if r.name in moved_by else ""] + x for r in d.created for x in item_rows(r)], [10] + pend_w)

	ws = wb.create_sheet(f"Received - updated {d.word.lower()}"[:31])
	cur = {r.name: r for r in d.rows + d.created}
	rows = []
	for m in d.moved:
		r = cur.get(m.name)
		rows.append([kind_txt.get(m.kind, ""), m.time, m.ref, m.name, GROUPS[m.group][0], m.jobber, m.stitch_jobber, m.what,
		             m.qty if m.qty is not None else "", r.ordered if r else "", r.received if r else "", r.pending if r else "",
		             (f"{r.stage} → {r.next_step}" if r else "Finished")])
	sheet(ws, ["Action", "Time", "Ref No.", "Embroidery No.", "Type", "Embroidery Jobber", "Stitching Jobber", "What happened",
	           "Qty (this receipt)", "Sent (job)", "Received (job)", "At Jobber (job)", "Now → Next"],
	      rows, [14, 10, 20, 16, 24, 26, 26, 60, 10, 10, 10, 10, 40])

	ws = wb.create_sheet("Pending by jobber")
	sheet(ws, ["Embroidery Jobber", "Pending jobs", "Pcs not back", "Oldest (days)"],
	      [[j.jobber, j.open, j.pending, j.oldest] for j in d.jobbers], [30, 12, 12, 12])
	bio = io.BytesIO()
	wb.save(bio)
	return bio.getvalue()


# ------------------------------------------------------------------ send
def _recipients():
	raw = frappe.db.get_single_value("Admin Settings", "ewo_report_recipients") or ""
	out = []
	for part in raw.replace(";", ",").replace("\n", ",").split(","):
		part = part.strip()
		if part and frappe.utils.validate_email_address(part):
			out.append(part)
	return sorted(set(out))


def _subject(d):
	company = frappe.defaults.get_global_default("company") or ""
	return _("{0} | Embroidery Pending | {1} | {2} open · {3} pcs pending · {4} sent {5}").format(
		company, formatdate(d.day, "dd-MM-yyyy"), d.total.open, _n(d.total.pending), d.total.created, d.word.lower()).lstrip(" |")


def _mail_data():
	"""What the daily mail shows: pending as of now, and today's sent / received."""
	return build(nowdate())


def send(recipients=None, day=None):
	d = build(day or nowdate())
	recipients = recipients or _recipients()
	if not recipients:
		return 0
	frappe.sendmail(recipients=recipients, subject=_subject(d), message=mail_html(d), now=True,
	                attachments=[{"fname": f"Embroidery Pending {formatdate(d.day, 'dd-MM-yyyy')}.xlsx", "fcontent": excel(d)}])
	return len(recipients)


def send_scheduled(day=None):
	"""report_schedule.run_due, at the time set in Admin Settings › Daily Embroidery Pending Email."""
	try:
		send(day=day)
	except Exception:
		frappe.log_error(frappe.get_traceback(), "Embroidery Pending Report")


def _check_admin():
	from erp_dacsinc_custom.order_flow_permissions import is_admin

	if not (is_admin() or "System Manager" in frappe.get_roles()):
		frappe.throw(_("Only Admin can send this report."), frappe.PermissionError)


@frappe.whitelist()
def send_now(recipients=None):
	"""Send today's mail now — Admin Settings › Send Now (saved recipients) and the Embroidery Work Order list's
	test button (the email IDs typed in its box)."""
	_check_admin()
	if recipients:
		recipients = [x.strip() for x in recipients.replace(";", ",").replace("\n", ",").split(",") if x.strip()]
		bad = [x for x in recipients if not frappe.utils.validate_email_address(x)]
		if bad:
			frappe.throw(_("Not a valid email ID: {0}").format(", ".join(bad)))
	sent = send(recipients=recipients or None)
	if not sent:
		frappe.throw(_("Add at least one email ID under Send To and save first."))
	return sent


@frappe.whitelist()
def saved_recipients():
	_check_admin()
	return ", ".join(_recipients())


@frappe.whitelist()
def preview(report_date=None):
	"""Admin Settings › Send Now shows this first: the daily mail exactly as it will go (subject, saved Send To,
	body); the send happens only from the preview's Send button."""
	_check_admin()
	d = _mail_data()
	return {"subject": _subject(d), "recipients": ", ".join(_recipients()), "html": mail_html(d)}


# ------------------------------------------------------------------ Embroidery Tracker page
TRACKER_PAGE = "embroidery-tracker"


def _check_tracker():
	"""Whoever may open the Embroidery Tracker page (its Page roles) may read its data."""
	if not frappe.get_doc("Page", TRACKER_PAGE).is_permitted():
		frappe.throw(_("Not permitted to open the Embroidery Tracker."), frappe.PermissionError)


def _action_url(r):
	"""Where the next step is done: the Order Flow dashboard, opened on this job's tab and searched for it."""
	from urllib.parse import urlencode

	if r.group == "direct":
		args = {"tab": "uniform", "search": r.name}
	else:
		args = {"tab": "jobwork", "sub": "pn" if r.group == "panel" else "fp", "search": r.name}
	return "/app/order-flow?" + urlencode(args)


def _doc_url(doctype, name):
	return f"/app/{frappe.scrub(doctype).replace('_', '-')}/{name}" if name else ""


@frappe.whitelist()
def get_tracker(scope="open", from_date=None, to_date=None):
	"""Embroidery Tracker page: the same build() as the daily email, so every count on the page equals the mail.
	scope: open | completed | all. from_date / to_date filter on the EWO date."""
	_check_tracker()
	scope = scope if scope in ("open", "completed", "all") else "open"
	from_date = getdate(from_date) if from_date else None
	to_date = getdate(to_date) if to_date else None
	d = build(nowdate(), scope=scope, from_date=from_date, to_date=to_date)
	created_names = {r.name for r in d.created}
	moved_kind = {}
	for m in d.moved:
		moved_kind.setdefault(m.name, set()).add(m.kind)

	stages_out = {k: {"where": v[0], "next": v[1], "side": v[2]} for k, v in STAGE_STORY.items()}
	if scope != "open":
		stages_out["done"] = {"where": _("Completed"), "next": _("Done"), "side": "done"}

	def row(r):
		return {
			"name": r.name, "ref": r.ref, "ref_dt": r.ref_dt, "ref_url": _doc_url(r.ref_dt, r.ref),
			"ewo_url": _doc_url("Embroidery Work Order", r.name), "action_url": _action_url(r),
			"group": r.group, "type": GROUPS[r.group][0], "source": r.source, "came_from": SOURCES[r.source],
			"stage_key": r.stage_key, "stage": r.stage, "next_step": r.next_step, "who": r.who,
			"step_no": r.step_no, "step_total": r.step_total,
			"jobber": r.jobber, "stitch_jobber": r.stitch_jobber, "customer": r.customer, "notes": r.notes,
			"sales_order": r.sales_order, "purchase_order": r.purchase_order, "sco": r.sco,
			"so_url": _doc_url("Sales Order", r.sales_order), "po_url": _doc_url("Purchase Order", r.purchase_order),
			"sco_url": _doc_url("Subcontracting Order", r.sco),
			"date": str(r.date), "days": r.days, "late": r.is_open and r.days > OLD_DAYS,
			"ordered": r.ordered, "received": r.received, "pending": r.pending, "with_us": r.with_us,
			"item_list": r.item_list, "created_by": r.created_by, "stock_entry": r.stock_entry,
			"from_warehouse": r.from_warehouse, "is_open": r.is_open,
			"today": (["sent"] if r.name in created_names else []) + sorted(moved_kind.get(r.name, [])),
			"lines": [{"item_code": i.item_code, "item_name": i.item_name, "uom": i.uom,
			           "comes_back_as": i.target_item if not cint(i.same_item) and i.target_item else i.item_code,
			           "sent": flt(i.ordered_qty), "back": flt(i.received_qty),
			           "at_jobber": max(flt(i.ordered_qty) - flt(i.received_qty), 0)} for i in r.lines],
		}

	return {
		"day": str(d.day), "late_days": OLD_DAYS, "scope": scope,
		"from_date": str(from_date or ""), "to_date": str(to_date or ""),
		"rows": [row(r) for r in d.rows],
		"created": [row(r) for r in d.created],
		"moved": [{"name": m.name, "ref": m.ref, "ref_url": _doc_url(m.ref_dt, m.ref), "type": GROUPS[m.group][0],
		           "jobber": m.jobber, "stitch_jobber": m.stitch_jobber, "time": m.time, "what": m.what, "kind": m.kind,
		           "qty": m.qty} for m in d.moved],
		"stages": stages_out,
		"sources": SOURCES,
	}


@frappe.whitelist()
def tracker_excel():
	"""Embroidery Tracker › Download Excel: the daily email's attachment, for today."""
	_check_tracker()
	d = build(nowdate())
	frappe.response["filename"] = f"Embroidery Tracker {formatdate(d.day, 'dd-MM-yyyy')}.xlsx"
	frappe.response["filecontent"] = excel(d)
	frappe.response["type"] = "binary"
