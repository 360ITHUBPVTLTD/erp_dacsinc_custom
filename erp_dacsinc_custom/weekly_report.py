"""Weekly Embroidery and Jobber emails (docs/report-emails.md).

The same data as the daily emails (embroidery_report.build / jobber_report.build) for what is pending now, plus what
was raised and received back in the 7 full days before the day the email goes out (Saturday morning: Saturday to Friday).
"""

import io
import json

import frappe
from frappe import _
from frappe.utils import add_days, cint, escape_html, flt, formatdate, get_url, getdate, nowdate

from erp_dacsinc_custom import embroidery_report as emb
from erp_dacsinc_custom import jobber_report as job
from erp_dacsinc_custom.jobber_report import (
	ACCENT, AMBER, BLUE, FONT, GREEN, MUTED, RED, _card, _cards, _heading, _n, _none, _pct, _tbl,
)


def _week(day=None):
	"""(first day, last day, send day): the 7 full days before the send day, which itself has only just begun."""
	sent = getdate(day or nowdate())
	return getdate(add_days(sent, -7)), getdate(add_days(sent, -1)), sent


def _d(date):
	return formatdate(date, "dd-MM-yyyy")


# ------------------------------------------------------------------ jobber data
def build_jobber(day=None):
	start, end, sent = _week(day)
	d = job.build(sent)  # pending: as it is now
	span = {"s": start, "e": end}
	received = frappe.db.sql("""
		SELECT scr.posting_date AS date, sco.purchase_order, ri.item_code, ri.item_name, ri.qty,
		       COALESCE(NULLIF(sco.supplier_name, ''), sco.supplier, NULLIF(scr.supplier_name, ''), scr.supplier) AS jobber
		FROM `tabSubcontracting Receipt` scr
		JOIN `tabSubcontracting Receipt Item` ri ON ri.parent = scr.name
		LEFT JOIN `tabSubcontracting Order` sco ON sco.name = ri.subcontracting_order
		WHERE scr.docstatus = 1 AND scr.is_return = 0 AND scr.posting_date BETWEEN %(s)s AND %(e)s
		ORDER BY scr.posting_date, scr.name, ri.idx""", span, as_dict=True)
	new = frappe.db.sql("""
		SELECT DATE(sco.creation) AS date, sco.purchase_order,
		       COALESCE(NULLIF(sco.supplier_name, ''), sco.supplier) AS jobber,
		       (SELECT SUM(i.qty) FROM `tabSubcontracting Order Item` i WHERE i.parent = sco.name) AS qty
		FROM `tabSubcontracting Order` sco
		WHERE sco.docstatus = 1 AND DATE(sco.creation) BETWEEN %(s)s AND %(e)s
		ORDER BY sco.creation""", span, as_dict=True)
	links = job._so_links({x.purchase_order for x in received} | {x.purchase_order for x in new})
	for x in received + new:
		so = links.get(x.purchase_order, [])
		x.sales_order = ", ".join(s for s, _c in so)
		x.customer = ", ".join(dict.fromkeys(c for _s, c in so if c))

	rows = {}
	def of(name):
		return rows.setdefault(name, frappe._dict(jobber=name, new=0, new_qty=0, back=0, open=0, ordered=0, received=0,
		                                          pending=0, late=0, oldest=0))
	for j in d.jobbers:
		of(j.jobber).update(open=len(j.rows), ordered=j.ordered, received=j.received, pending=j.pending, late=j.late, oldest=j.oldest)
	for x in new:
		of(x.jobber).new += 1
		of(x.jobber).new_qty += flt(x.qty)
	for x in received:
		of(x.jobber).back += flt(x.qty)
	return frappe._dict(
		start=start, end=end, now=d, received=received, new=new, days=_by_day(start, received, new),
		jobbers=sorted(rows.values(), key=lambda r: (-r.pending, -r.back, r.jobber or "")),
		total=frappe._dict(new=len(new), new_qty=sum(flt(x.qty) for x in new), back=sum(flt(x.qty) for x in received),
		                   back_pos=len({x.purchase_order for x in received}), open=d.total.open, ordered=d.total.ordered,
		                   received=d.total.received, pending=d.total.pending, late=d.total.late))


def _by_day(start, received, new):
	out = []
	for i in range(7):
		date = getdate(add_days(start, i))
		out.append(frappe._dict(date=date, new=sum(1 for x in new if x.date == date),
		                        new_qty=sum(flt(x.qty) for x in new if x.date == date),
		                        back=sum(flt(x.qty) for x in received if x.date == date)))
	return out


# ------------------------------------------------------------------ embroidery data
def _receipts(start, end, rows):
	"""Pieces received back in the week. Direct embroidery keeps dated receipt rows; Panel and Full Piece only add to a
	running total, so theirs come from the work order's change history (track_changes). `unknown` = jobs with pieces back
	in the week from before that history was kept: listed without a quantity, never guessed."""
	of = {r.name: r for r in rows}
	out = [frappe._dict(name=x.parent, date=x.date, item_code=x.source_item, qty=flt(x.qty)) for x in frappe.db.sql("""
		SELECT parent, date, source_item, qty FROM `tabEmbroidery Work Order Receipt`
		WHERE date BETWEEN %s AND %s""", (start, end), as_dict=True) if x.parent in of and of[x.parent].group == "direct"]
	item_of = {i.name: i.item_code for i in frappe.db.sql(
		"SELECT name, item_code FROM `tabEmbroidery Work Order Item`", as_dict=True)}
	explained = {}
	for v in frappe.db.sql("""SELECT docname, creation, data FROM tabVersion
		WHERE ref_doctype = 'Embroidery Work Order' AND data LIKE '%%received_qty%%' ORDER BY creation""", as_dict=True):
		if v.docname not in of or of[v.docname].group == "direct":
			continue
		date = getdate(v.creation)
		for _table, _idx, row_name, changes in json.loads(v.data).get("row_changed") or []:
			for field, old, new in changes:
				if field != "received_qty":
					continue
				qty = flt(new) - flt(old)
				explained[v.docname] = explained.get(v.docname, 0) + qty
				if start <= date <= end:
					out.append(frappe._dict(name=v.docname, date=date, item_code=item_of.get(row_name, ""), qty=qty))
	known = {x.name for x in out}
	modified = dict(frappe.db.sql("""SELECT name, DATE(modified) FROM `tabEmbroidery Work Order`
		WHERE docstatus = 1 AND DATE(modified) BETWEEN %s AND %s""", (start, end)))
	unknown = [r for r in rows if r.group != "direct" and r.name in modified and r.name not in known
	           and r.received - explained.get(r.name, 0) > 0.001]
	for x in out:
		x.row = of[x.name]
	return sorted(out, key=lambda x: (str(x.date), x.name)), unknown


def build_embroidery(day=None):
	start, end, sent = _week(day)
	d = emb.build(sent, scope="all")  # pending: as it is now
	raised = dict(frappe.db.sql("""SELECT name, DATE(creation) FROM `tabEmbroidery Work Order`
		WHERE docstatus = 1 AND DATE(creation) BETWEEN %s AND %s""", (start, end)))
	received, unknown = _receipts(start, end, d.rows)
	new = [frappe._dict(date=raised[r.name], qty=r.ordered, row=r) for r in d.rows if r.name in raised]
	new.sort(key=lambda x: (str(x.date), x.row.name))
	open_rows = [r for r in d.rows if r.is_open]

	def summary(key_of):
		out = {}
		def of(key):
			return out.setdefault(key, frappe._dict(key=key, new=0, new_qty=0, back=0, open=0, ordered=0, received=0, pending=0, late=0, oldest=0))
		for r in open_rows:
			o = of(key_of(r))
			o.open += 1
			o.ordered += r.ordered
			o.received += r.received
			o.pending += r.pending
			o.late += 1 if r.days > emb.OLD_DAYS else 0
			o.oldest = max(o.oldest, r.days)
		for x in new:
			of(key_of(x.row)).new += 1
			of(key_of(x.row)).new_qty += x.qty
		for x in received:
			of(key_of(x.row)).back += x.qty
		return out

	types = summary(lambda r: r.group)
	blank = frappe._dict(new=0, new_qty=0, back=0, open=0, ordered=0, received=0, pending=0, late=0, oldest=0)
	return frappe._dict(
		start=start, end=end, rows=open_rows, received=received, new=new, unknown=unknown, days=_by_day(start, received, new),
		types=[frappe._dict(types.get(k) or blank, key=k, label=v[0]) for k, v in emb.GROUPS.items()],
		jobbers=sorted(summary(lambda r: r.jobber).values(), key=lambda j: (-j.pending, -j.back, j.key)),
		total=frappe._dict(new=len(new), new_qty=sum(x.qty for x in new), back=sum(x.qty for x in received),
		                   back_jobs=len({x.name for x in received}), open=len(open_rows), ordered=sum(r.ordered for r in open_rows),
		                   received=sum(r.received for r in open_rows), pending=sum(r.pending for r in open_rows),
		                   late=sum(1 for r in open_rows if r.days > emb.OLD_DAYS)))


# ------------------------------------------------------------------ mail
def _head(title, note, page, label):
	return (f'<div style="background:{ACCENT};color:#fff;padding:14px 18px;border-radius:10px;{FONT}">'
	        f'<div style="font-size:19px;font-weight:700;">{title}</div>'
	        f'<div style="font-size:12.5px;opacity:.9;margin-top:2px;">{note}</div></div>'
	        f'<div style="margin:10px 0 0;{FONT}"><a href="{get_url("/app/" + page)}" style="display:inline-block;background:{ACCENT};'
	        f'color:#fff;text-decoration:none;font-weight:700;font-size:13.5px;padding:8px 14px;border-radius:6px;">{label} →</a></div>')


def _red(n):
	return f'<span style="color:{RED};font-weight:700;">{n}</span>' if n else "0"


def _summary_tbl(first, unit, rows, t, late_days):
	"""This week (raised, received) then everything open now (total, received, pending); the total row adds up."""
	body = [[f"<b>{escape_html(name)}</b>", r.new, _n(r.new_qty), f'<b style="color:{GREEN};">{_n(r.back)}</b>' if r.back else "0",
	         r.open, _n(r.ordered), _n(r.received), f"<b>{_n(r.pending)}</b>", _pct(r.received, r.ordered), _red(r.late)] for name, r in rows]
	body.append({"cells": [_("Total"), t.new, _n(t.new_qty), _n(t.back), t.open, _n(t.ordered), _n(t.received), _n(t.pending),
	                       _pct(t.received, t.ordered), t.late], "bg": "#eef2ff", "bold": True})
	return _tbl([first, _("New {0}<br>this week").format(unit), _("New pcs<br>this week"), _("Received<br>this week"),
	             _("Open {0}<br>now").format(unit), _("Total qty"), _("Received"), _("Pending"), _("% back"), _("Over {0}<br>days").format(late_days)],
	            body, right=range(1, 10))


def _days_tbl(d, unit):
	return _tbl([_("Day"), _("New {0}").format(unit), _("New pcs"), _("Received back (pcs)")],
	            [[f'{x.date.strftime("%A")}, {_d(x.date)}', x.new, _n(x.new_qty), _n(x.back)] for x in d.days]
	            + [{"cells": [_("Total"), d.total.new, _n(d.total.new_qty), _n(d.total.back)], "bg": "#eef2ff", "bold": True}], right=(1, 2, 3))


def _foot(late_days, extra=""):
	return (f'<div style="margin-top:18px;font-size:12px;color:{MUTED};{FONT}">' + extra
	        + _("Total qty, Received and Pending are for everything still open now, whenever it was raised. Over {0} days = raised more "
	            "than {0} days ago and still open. Every line is in the attached Excel. Sent every Saturday at 8:00 AM from the ERP.").format(late_days)
	        + "</div></div>")


def jobber_html(d):
	t = d.total
	out = [f'<div style="max-width:1120px;{FONT}">', _head(
		_("Stitching Jobbers — week {0} to {1}").format(_d(d.start), _d(d.end)),
		_("1 SCO PO = one stitching order to a jobber. Pending = ordered − received back."), job.TRACKER_PAGE, _("Open Jobber Tracker"))]
	out.append(_cards([
		_card(_("Received this week"), _n(t.back), _("pcs, against {0} SCO POs").format(t.back_pos), GREEN),
		_card(_("New SCO POs this week"), t.new, _("{0} pcs ordered").format(_n(t.new_qty)), BLUE),
		_card(_("Pending now"), _n(t.pending), _("pcs in {0} open SCO POs").format(t.open), AMBER),
		_card(_("Over {0} days").format(job.LATE_DAYS), t.late, _("open SCO POs, not fully back"), RED if t.late else GREEN)]))
	out.append(_heading("1", _("JOBBER-WISE — total, received and pending"), _("most pending first"), ACCENT))
	out.append(_summary_tbl(_("Jobber"), _("SCO POs"), [(j.jobber or "—", j) for j in d.jobbers], t, job.LATE_DAYS)
	           if d.jobbers else _none(_("No SCO POs open, raised or received this week.")))
	out.append(_heading("2", _("DAY BY DAY"), _("what was raised and received back each day"), BLUE))
	out.append(_days_tbl(d, _("SCO POs")))
	out.append(_foot(job.LATE_DAYS))
	return "".join(out)


def embroidery_html(d):
	t = d.total
	out = [f'<div style="max-width:1120px;{FONT}">', _head(
		_("Embroidery — week {0} to {1}").format(_d(d.start), _d(d.end)),
		_("1 job = 1 Embroidery Work Order = one lot of goods sent to an embroidery jobber."), emb.TRACKER_PAGE, _("Open Embroidery Tracker"))]
	out.append(_cards([
		_card(_("Received this week"), _n(t.back), _("pcs, from {0} jobs").format(t.back_jobs), GREEN),
		_card(_("New jobs this week"), t.new, _("{0} pcs").format(_n(t.new_qty)), BLUE),
		_card(_("Pending now"), _n(t.pending), _("pcs in {0} open jobs").format(t.open), AMBER),
		_card(_("Over {0} days").format(emb.OLD_DAYS), t.late, _("open jobs, not finished"), RED if t.late else GREEN)]))
	out.append(_heading("1", _("BY WORK ORDER TYPE — total, received and pending"), _("every type, whether or not it moved this week"), ACCENT))
	out.append(_summary_tbl(_("Type"), _("jobs"), [(x.label, x) for x in d.types], t, emb.OLD_DAYS))
	if d.unknown:
		out.append(f'<div style="margin-top:6px;font-size:12.5px;color:{AMBER};{FONT}">' + _(
			"{0} more Panel / Full Piece jobs changed this week and have pieces back, but how many came back this week was not recorded "
			"at that time. They are listed in the Excel, not added to Received this week.").format(len(d.unknown)) + "</div>")
	out.append(_heading("2", _("BY EMBROIDERY JOBBER"), _("most pending first"), AMBER))
	out.append(_summary_tbl(_("Embroidery jobber"), _("jobs"), [(j.key, j) for j in d.jobbers], t, emb.OLD_DAYS)
	           if d.jobbers else _none(_("No jobs open, raised or received this week.")))
	out.append(_heading("3", _("DAY BY DAY"), _("what was raised and received back each day"), BLUE))
	out.append(_days_tbl(d, _("jobs")))
	# a Panel job whose panels are all back stays open until they are returned to the stitcher
	out.append(_foot(emb.OLD_DAYS, _("A Panel job stays open until its panels are returned to the stitcher, so it can be open with 0 pending. ")))
	return "".join(out)


# ------------------------------------------------------------------ excel
def _book(sheets):
	from openpyxl import Workbook
	from openpyxl.styles import Font, PatternFill

	wb = Workbook()
	wb.remove(wb.active)
	for title, header, rows, widths in sheets:
		ws = wb.create_sheet(title)
		ws.append(header)
		for c in ws[1]:
			c.font, c.fill = Font(bold=True, color="1E40AF"), PatternFill("solid", fgColor="DBEAFE")
		for r in rows:
			ws.append(r)
		for i, w in enumerate(widths):
			ws.column_dimensions[ws.cell(row=1, column=i + 1).column_letter].width = w
		ws.freeze_panes = "A2"
		ws.auto_filter.ref = ws.dimensions
	bio = io.BytesIO()
	wb.save(bio)
	return bio.getvalue()


def _summary_sheet(title, first, unit, rows, t, late_days):
	line = lambda name, r: [name, r.new, r.new_qty, r.back, r.open, r.ordered, r.received, r.pending, _pct(r.received, r.ordered), r.late]
	return (title, [first, f"New {unit} this week", "New pcs this week", "Received this week", f"Open {unit} now", "Total qty", "Received",
	                "Pending", "% back", f"Over {late_days} days"],
	        [line(n, r) for n, r in rows] + [line("Total", t)], [32, 16, 16, 18, 14, 11, 11, 11, 8, 13])


def _days_sheet(d, unit):
	return ("Day by day", ["Date", "Day", f"New {unit}", "New pcs", "Received back"],
	        [[x.date, x.date.strftime("%A"), x.new, x.new_qty, x.back] for x in d.days]
	        + [["Total", "", d.total.new, d.total.new_qty, d.total.back]], [12, 12, 14, 12, 14])


def jobber_excel(d):
	return _book([
		_summary_sheet("Jobber summary", "Jobber", "SCO POs", [(j.jobber, j) for j in d.jobbers], d.total, job.LATE_DAYS),
		_days_sheet(d, "SCO POs"),
		("Received this week", ["Date", "Jobber", "SCO PO", "Sales Order", "Customer", "Item", "Item Name", "Qty"],
		 [[x.date, x.jobber, x.purchase_order, x.sales_order, x.customer, x.item_code, x.item_name, flt(x.qty)] for x in d.received],
		 [12, 30, 18, 18, 28, 32, 32, 10]),
		("New SCO POs this week", ["Date", "Jobber", "SCO PO", "Sales Order", "Customer", "Qty"],
		 [[x.date, x.jobber, x.purchase_order, x.sales_order, x.customer, flt(x.qty)] for x in d.new], [12, 30, 18, 18, 28, 10]),
		("Pending now", ["Jobber", "SCO PO", "Sales Order", "Customer", "Date", "Days", f"Over {job.LATE_DAYS} days", "Item", "Item Name", "UOM",
		                 "Total qty", "Received", "Pending"],
		 [[r.jobber, r.ref, r.sales_order, r.customer, r.date, r.days, "Yes" if r.late else "", i.item_code, i.item_name, i.stock_uom,
		   flt(i.qty), flt(i.received_qty), max(flt(i.qty) - flt(i.received_qty), 0)] for r in d.now.rows for i in r.lines],
		 [30, 18, 18, 28, 11, 6, 13, 32, 32, 6, 10, 10, 10]),
	])


def embroidery_excel(d):
	head = ["Type", "Ref No.", "Embroidery No.", "Embroidery Jobber", "Stitching Jobber", "Customer"]
	base = lambda r: [emb.GROUPS[r.group][0], r.ref, r.name, r.jobber, r.stitch_jobber, r.customer]
	wide = [24, 18, 16, 28, 28, 28]
	return _book([
		_summary_sheet("By type", "Type", "jobs", [(x.label, x) for x in d.types], d.total, emb.OLD_DAYS),
		_summary_sheet("By jobber", "Embroidery Jobber", "jobs", [(j.key, j) for j in d.jobbers], d.total, emb.OLD_DAYS),
		_days_sheet(d, "jobs"),
		("Received this week", ["Date"] + head + ["Item", "Qty received", "Note"],
		 [[x.date] + base(x.row) + [x.item_code, x.qty, ""] for x in d.received]
		 + [[""] + base(r) + [r.item_list, "", "Pieces back; quantity of this week not recorded"] for r in d.unknown], [12] + wide + [32, 12, 44]),
		("New jobs this week", ["Date"] + head + ["Item", "Qty"],
		 [[x.date] + base(x.row) + [i.item_code, flt(i.ordered_qty)] for x in d.new for i in x.row.lines], [12] + wide + [32, 10]),
		("Pending now", head + ["Sent on", "Days", f"Over {emb.OLD_DAYS} days", "Now", "Next", "Item", "UOM", "Total qty", "Received", "Pending"],
		 [base(r) + [r.date, r.days, "Yes" if r.days > emb.OLD_DAYS else "", r.stage, r.next_step, i.item_code, i.uom, flt(i.ordered_qty),
		             flt(i.received_qty), max(flt(i.ordered_qty) - flt(i.received_qty), 0)] for r in d.rows for i in r.lines],
		 wide + [11, 6, 12, 28, 22, 32, 6, 10, 10, 10]),
	])


# ------------------------------------------------------------------ send
# report → (build, html, excel, name, settings field prefix, the daily report's Send To)
WEEKLY = {
	"jobber": (build_jobber, jobber_html, jobber_excel, _("Weekly Jobber Report"), "jobber_weekly", job._recipients),
	"embroidery": (build_embroidery, embroidery_html, embroidery_excel, _("Weekly Embroidery Report"), "ewo_weekly", emb._recipients),
}


def _recipients(report):
	"""The weekly Send To; empty = the daily email's."""
	raw = frappe.db.get_single_value("Admin Settings", f"{WEEKLY[report][4]}_recipients") or ""
	ids = [x.strip() for x in raw.replace(";", ",").replace("\n", ",").split(",")]
	return sorted({x for x in ids if x and frappe.utils.validate_email_address(x)}) or WEEKLY[report][5]()


def _subject(report, d):
	company = frappe.defaults.get_global_default("company") or ""
	return _("{0} | {1} | {2} to {3} | {4} pcs received · {5} pcs pending").format(
		company, WEEKLY[report][3], _d(d.start), _d(d.end), _n(d.total.back), _n(d.total.pending)).lstrip(" |")


def send(report, day=None):
	build, html, excel, name = WEEKLY[report][:4]
	recipients = _recipients(report)
	if not recipients:
		return 0
	d = build(day)
	frappe.sendmail(recipients=recipients, subject=_subject(report, d), message=html(d), now=True,
	                attachments=[{"fname": f"{name} {_d(d.end)}.xlsx", "fcontent": excel(d)}])
	return len(recipients)


def _scheduled(report):
	"""Scheduler (hooks.py, Saturday 8:00 AM): runs only when its weekly email is ticked in Admin Settings."""
	if not cint(frappe.db.get_single_value("Admin Settings", f"{WEEKLY[report][4]}_enabled")):
		return
	try:
		send(report)
	except Exception:
		frappe.log_error(frappe.get_traceback(), WEEKLY[report][3])


def send_embroidery():
	_scheduled("embroidery")


def send_jobber():
	_scheduled("jobber")


def _check(report):
	job._check_admin()
	if report not in WEEKLY:
		frappe.throw(_("Unknown report."))


@frappe.whitelist()
def preview(report):
	"""Admin Settings › Weekly … › Send Now: the 7 days ending yesterday, as it goes on a Saturday morning."""
	_check(report)
	d = WEEKLY[report][0]()
	return {"subject": _subject(report, d), "recipients": ", ".join(_recipients(report)), "html": WEEKLY[report][1](d)}


@frappe.whitelist()
def send_now(report):
	_check(report)
	sent = send(report)
	if not sent:
		frappe.throw(_("Add at least one email ID under Send To and save first."))
	return sent
