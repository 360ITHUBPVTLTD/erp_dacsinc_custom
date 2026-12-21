"""Daily Embroidery Pending email (docs/embroidery-pending-report.md).

Every evening the Admin gets one mail about Embroidery Work Orders: what was created today, what moved today,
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
		return no, 4, now, nxt, who
	if received >= ordered - 0.001:
		return 2, 2, _("Back from embroidery"), _("Done"), "done"
	if received > 0.001:
		return 1, 2, _("{0} of {1} back").format(_n(received), _n(ordered)), _("Receive the rest"), "jobber"
	return 1, 2, _("At embroidery jobber"), _("Receive back"), "jobber"


SETTINGS_FIELDS = ("ewo_report_enabled", "ewo_report_recipients")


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
def build(report_date=None):
	day = getdate(report_date or nowdate())
	wos = frappe.db.sql("""
		SELECT e.name, e.date, e.creation, e.owner, e.work_type, e.panel_stage, e.full_piece_stage, e.status,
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
		FROM `tabEmbroidery Work Order Receipt` WHERE parent IN %(n)s AND date = %(day)s ORDER BY parent, idx""",
		{"n": names, "day": day}, as_dict=True)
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
	stamp = formatdate(day, "dd-MM-yyyy")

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
			from_warehouse=w.from_warehouse or "", is_open=is_open)
		if is_open:
			rows.append(row)
		if getdate(w.creation) == day:
			created.append(row)
		# what moved today: Stock Transfer receipts are dated rows; Panel / Full Piece write a dated line in Notes
		if w.work_type == TRANSFER:
			for r in receipts:
				if r.parent == w.name:
					moved.append(frappe._dict(name=w.name, ref_dt=row.ref_dt, ref=row.ref, group=row.group, jobber=row.jobber,
						stitch_jobber=row.stitch_jobber, time="", what=_("{0} pcs came back — {1}{2} (into {3})").format(
							_n(r.qty), r.source_item, "" if r.target_item in (None, "", r.source_item) else f" → {r.target_item}",
							r.to_warehouse or ""), qty=flt(r.qty)))
		else:
			for line in (w.notes or "").splitlines():
				m = re.match(r"\s*•\s*(\d{2}-\d{2}-\d{4})\s+([\d:]+\s*[AP]M):\s*(.+)", line)
				if m and m.group(1) == stamp:
					moved.append(frappe._dict(name=w.name, ref_dt=row.ref_dt, ref=row.ref, group=row.group, jobber=row.jobber,
					                          stitch_jobber=row.stitch_jobber, time=m.group(2), what=_plain_note(m.group(3), row.step_total),
					                          qty=None))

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
		day=day, rows=rows, created=created, moved=moved, summary=summary,
		jobbers=sorted(jobbers.values(), key=lambda j: -j.pending),
		total=frappe._dict(our_move=sum(1 for r in rows if r.who == "us"), open=len(rows), pending=sum(r.pending for r in rows), old=sum(1 for r in rows if r.days > OLD_DAYS),
		                   created=len(created), created_qty=sum(r.ordered for r in created),
		                   moved=len({m.name for m in moved}),
		                   received_today=sum(m.qty or 0 for m in moved)))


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
	return frappe._dict(day=getdate(day), rows=[], created=[], moved=[], jobbers=[],
		summary=[frappe._dict(key=k, label=v[0], open=0, ordered=0, received=0, pending=0, old=0, oldest=0, created=0, moved=0)
		         for k, v in GROUPS.items()],
		total=frappe._dict(our_move=0, open=0, pending=0, old=0, created=0, created_qty=0, moved=0, received_today=0))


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
MAX_ROWS = 25


def _link(r):
	"""Link to the row's reference document (SO / PO / SCO PO, or the Embroidery Work Order for direct)."""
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
	"""Short: one sentence, today's sent / came back, pending by type, then each pending job (oldest first)."""
	e = escape_html
	t = d.total
	short = {k: v[0] for k, v in GROUPS.items()}
	out = [f'<div style="max-width:880px;{FONT}color:{INK};">']
	out.append(f'<div style="background:{ACCENT};color:#fff;padding:14px 18px;border-radius:10px 10px 0 0;{FONT}">'
	           f'<div style="font-size:19px;font-weight:700;">{_("Embroidery Pending — Daily Report")}</div>'
	           f'<div style="font-size:13px;opacity:.85;">{d.day.strftime("%A")}, {formatdate(d.day, "dd-MM-yyyy")}</div></div>')
	late = f"<b style='color:{RED};'>{t.old}</b>" if t.old else "<b>0</b>"
	out.append(f'<div style="padding:12px 18px;background:#eef2ff;border:1px solid #c7d2fe;border-top:0;border-radius:0 0 10px 10px;'
	           f'font-size:14.5px;line-height:1.6;{FONT}">'
	           + _("Today: <b>{0}</b> sent to embroidery ({1} pcs), <b>{2}</b> pcs came back.<br>"
	               "Pending: <b>{3}</b> jobs, <b>{4}</b> pcs with jobbers — {5} late (sent over {6} days ago, not finished).").format(
	               t.created, _n(t.created_qty), _n(t.received_today), t.open, _n(t.pending), late, OLD_DAYS)
	           + (_("<br><b style='color:{0};'>Our move: {1}</b> jobs are with us and need to be sent on "
	                "(to embroidery jobber or back to stitching jobber).").format(RED, t.our_move) if t.our_move else "")
	           + "</div>")

	# 1. today
	out.append(_sub(_("1. Sent today ({0})").format(len(d.created))))
	if d.created:
		out.append(_tbl([_("Ref No."), _("Type"), _("Customer / Notes"), _("Embroidery Jobber"), _("Stitching Jobber"), _("Item"),
		                 _("Pcs"), _("Sent by")],
			[[_link(r), e(short[r.group]), e(r.customer or r.notes), e(r.jobber), e(r.stitch_jobber or "—"), e(r.item_list),
			  _n(r.ordered), e(r.created_by)] for r in d.created], right=(6,), nowrap=(0, 1, 7)))
	else:
		out.append(_none(_("Nothing sent today.")))
	out.append(_sub(_("2. Came back / updated today ({0})").format(len(d.moved))))
	if d.moved:
		out.append(_tbl([_("Ref No."), _("Type"), _("Embroidery Jobber"), _("Stitching Jobber"), _("Time"), _("What happened")],
			[[_link(m), e(short[m.group]), e(m.jobber), e(m.stitch_jobber or "—"), e(m.time), e(m.what)] for m in d.moved],
			nowrap=(0, 1, 4)))
	else:
		out.append(_none(_("Nothing came back today.")))

	# 3. pending by type
	out.append(_sub(_("3. Pending by type")))
	body = [[e(x.label), x.open, f"<b>{_n(x.pending)}</b>", f'<span style="color:{RED};font-weight:700;">{x.old}</span>' if x.old else "0"]
	        for x in d.summary if x.open]
	body.append({"cells": [_("Total"), t.open, _n(t.pending), t.old], "bg": "#eef2ff", "bold": True})
	out.append(_tbl([_("Type"), _("Jobs"), _("Pcs Pending"), _("Late")], body, right=(1, 2, 3)))

	# 4. pending jobs
	out.append(_sub(_("4. Pending jobs — oldest first"),
	                _("Since = days from the work order date (when it was sent). Red row = Late: more than {0} days and not finished.").format(OLD_DAYS)))
	out.append(f'<div style="font-size:12px;color:{MUTED};margin:0 0 4px;line-height:1.6;{FONT}">'
	           + _("<b>Panel steps:</b> 1 Panels in from stitcher → 2 At embroidery jobber → 3 Back from embroidery → 4 Returned to stitcher.<br>"
	               "<b>Full Piece / Direct:</b> 1 At embroidery jobber → 2 Back. "
	               "<b style='color:{0};'>Red next step</b> = goods are with us, we must send them.").format(RED)
	           + "</div>")
	for key, (name, _what) in GROUPS.items():
		rs = [r for r in d.rows if r.group == key]
		if not rs:
			continue
		stitch = True   # both jobbers on every table; "—" where there is no stitching jobber (SO / PO / direct)
		body = []
		for r in rs[:MAX_ROWS]:
			cells = [_link(r), e(r.customer or r.notes), e(r.jobber)] + ([e(r.stitch_jobber or "—")] if stitch else []) + [
			         e(r.item_list), _n(r.ordered), _n(r.received), _days(r), _step_cell(r), e(r.created_by)]
			body.append({"cells": cells, "bg": "#fef2f2" if r.days > OLD_DAYS else None})
		more = (f'<div style="font-size:12px;color:{MUTED};margin-top:4px;">{_("+ {0} more in the Excel.").format(len(rs) - MAX_ROWS)}</div>'
		        if len(rs) > MAX_ROWS else "")
		ref_head = _("Embroidery No.") if key == "direct" else {"panel": _("SCO PO No."), "fp_sco": _("SCO PO No."),
		                                                        "fp_po": _("PO No."), "fp_so": _("SO No.")}[key]
		out.append(f'<div style="margin:14px 0 5px;font-size:13.5px;font-weight:700;color:{ACCENT};{FONT}">{e(name)} ({len(rs)})</div>')
		head = [ref_head, _("Customer / Notes") if key != "direct" else _("Notes"), _("Embroidery Jobber")] + (
			[_("Stitching Jobber")] if stitch else []) + [_("Item"), _("Sent"), _("Back"), _("Since"), _("Step now → next"), _("Sent by")]
		k = 1 if stitch else 0
		out.append(_tbl(head, body, right=(4 + k, 5 + k), nowrap=(0, 4 + k, 5 + k, 6 + k, 8 + k)) + more)
	if not d.rows:
		out.append(_none(_("Nothing pending.")))
	out.append(f'<div style="margin-top:16px;font-size:11.5px;color:{MUTED};{FONT}">'
	           f'{_("Full list in the attached Excel. Sent daily at 8 PM from the ERP.")}</div></div>')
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

	ws = wb.active
	ws.title = "Summary"
	sheet(ws, ["Type", "Created today", "Moved today", "Open WOs", "Sent", "Received", "Pending", f"Over {OLD_DAYS} days", "Oldest (days)"],
	      [[s.label, s.created, s.moved, s.open, s.ordered, s.received, s.pending, s.old, s.oldest] for s in d.summary], [52, 12, 12, 10, 10, 10, 10, 12, 12])

	ws = wb.create_sheet("Pending (item-wise)")
	rows = []
	for r in d.rows:
		for i in r.lines:
			p = max(flt(i.ordered_qty) - flt(i.received_qty), 0)
			rows.append([r.ref, r.name, GROUPS[r.group][0], r.date, r.days, r.jobber, r.sco, r.purchase_order, r.sales_order, r.customer,
			             r.stitch_jobber, r.stage, r.next_step, i.item_code, i.target_item if not cint(i.same_item) else i.item_code, i.uom,
			             flt(i.ordered_qty), flt(i.received_qty), p, r.notes, r.created_by])
	sheet(ws, ["Ref No. (SO / PO / SCO PO)", "Embroidery No.", "Type", "Date", "Days", "Embroidery Jobber", "SCO", "PO", "Sales Order", "Customer",
	           "Stitching Jobber", "Now", "Next", "Item Sent", "Comes Back As", "UOM", "Sent", "Received", "Pending", "Notes", "Created by"],
	      rows, [18, 16, 26, 11, 6, 24, 18, 18, 18, 28, 24, 30, 30, 30, 30, 6, 9, 9, 9, 36, 18])

	ws = wb.create_sheet("Created today")
	sheet(ws, ["Ref No.", "Embroidery No.", "Type", "For", "Jobber", "Items", "Pcs", "Notes", "Sent by"],
	      [[r.ref, r.name, GROUPS[r.group][0], _plain(_for(r)), r.jobber, r.item_list, r.ordered, r.notes, r.created_by] for r in d.created],
	      [18, 16, 26, 40, 24, 40, 8, 36, 18])
	ws = wb.create_sheet("Moved today")
	sheet(ws, ["Ref No.", "Embroidery No.", "Type", "Jobber", "What happened", "Qty"],
	      [[m.ref, m.name, GROUPS[m.group][0], m.jobber, m.what, m.qty] for m in d.moved], [18, 16, 26, 24, 70, 8])
	ws = wb.create_sheet("Pending by jobber")
	sheet(ws, ["Jobber", "Open WOs", "Pending pcs", "Oldest (days)"],
	      [[j.jobber, j.open, j.pending, j.oldest] for j in d.jobbers], [30, 10, 12, 12])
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


def send(report_date=None, recipients=None):
	d = build(report_date)
	recipients = recipients or _recipients()
	if not recipients:
		return 0
	company = frappe.defaults.get_global_default("company") or ""
	subject = _("{0} | Embroidery Pending | {1} | {2} open · {3} pcs pending · {4} created today").format(
		company, formatdate(d.day, "dd-MM-yyyy"), d.total.open, _n(d.total.pending), d.total.created).lstrip(" |")
	frappe.sendmail(recipients=recipients, subject=subject, message=mail_html(d), now=True,
	                attachments=[{"fname": f"Embroidery Pending {formatdate(d.day, 'dd-MM-yyyy')}.xlsx", "fcontent": excel(d)}])
	return len(recipients)


def send_daily():
	"""Scheduler (hooks.py, 8:00 PM): runs only when Admin Settings › Daily Embroidery Pending Email is ticked."""
	if not cint(frappe.db.get_single_value("Admin Settings", "ewo_report_enabled")):
		return
	try:
		send()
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
	_check_admin()
	return mail_html(build(report_date or add_days(nowdate(), 0)))
