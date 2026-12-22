"""Closing Stock Summary — closing quantity and value on a date, warehouse > item group > item, with group and warehouse
subtotals and a grand total: the layout of the client's old MAXX "Closing Stock Summary" (docs/closing-stock-summary.md).

Quantity and value come from ERPNext's own Stock Balance report, so the two always agree.
"""

import base64
import io
from collections import defaultdict

import frappe
from frappe import _
from frappe.utils import cint, cstr, escape_html, flt, fmt_money, formatdate, getdate, today
from frappe.utils.nestedset import get_descendants_of

REPORT = "Closing Stock Summary"
# Cost values: checked here as well as on the Report, because the access sheet adds roles to reports by document type.
ALLOWED_ROLES = {"System Manager", "Admin", "Accounts Manager", "Accounts User", "Accounts Executive",
                 "Finance Executive", "Auditor"}
ITEMS, GROUPS = "Item Wise", "Group Wise"
MOVEMENT = ("opening", "in_qty", "out_qty")


def execute(filters=None):
	d = build(filters)
	return columns(d), rows(d), notes_html(d), None, cards(d)


# ---------------------------------------------------------------------------------------------------
# Downloads (the report's own PDF and Excel buttons)
# ---------------------------------------------------------------------------------------------------

@frappe.whitelist()
def download_excel(filters=None):
	"""{"b64", "filename"}: the report as shown (its filters and view)."""
	frappe.permissions.can_export("Journal Entry", raise_exception=True)
	d = build(filters)
	buf = io.BytesIO()
	workbook(d).save(buf)
	return _file(d, buf.getvalue(), "xlsx")


@frappe.whitelist()
def download_pdf(filters=None):
	"""{"b64", "filename"}: A4 PDF with the letter head, the column headings and page numbers on every page."""
	frappe.has_permission("Journal Entry", "print", throw=True)
	from frappe.utils.pdf import get_pdf

	d = build(filters)
	return _file(d, get_pdf(pdf_html(d), {
		"page-size": "A4", "margin-top": "10mm", "margin-bottom": "13mm", "margin-left": "8mm", "margin-right": "8mm",
		"footer-left": title(d), "footer-right": "Page [page] of [topage]", "footer-font-size": "7", "footer-spacing": "3",
	}), "pdf")


def _file(d, content, ext):
	return {"b64": base64.b64encode(content).decode(), "filename": f"Closing Stock Summary {formatdate(d.from_date, 'dd-MM-yyyy')} to {formatdate(d.date, 'dd-MM-yyyy')}.{ext}"}


# ---------------------------------------------------------------------------------------------------
# Data
# ---------------------------------------------------------------------------------------------------

def build(filters):
	"""{from_date, date (= To Date), view, movement, stores: [{warehouse, label, is_jobber, qty, amount, n, groups: [{name, qty, amount, n, lines}]}],
	qty, amount, n, …} — stores: default warehouse first, then A–Z, jobbers last; groups and items A–Z."""
	if not ALLOWED_ROLES & set(frappe.get_roles()):
		frappe.throw(_("Only Accounts and Admin can open the {0}.").format(_(REPORT)), frappe.PermissionError)

	f = frappe._dict(frappe.parse_json(filters) or {})
	d = frappe._dict(
		company=f.company or frappe.defaults.get_user_default("Company") or frappe.db.get_single_value("Global Defaults", "default_company"),
		date=getdate(f.to_date or today()), view=f.view or ITEMS, movement=cint(f.show_movement),
		warehouses=_list(f.warehouse), item_groups=_list(f.item_group), item_code=f.item_code or None)

	d.from_date = getdate(f.from_date or get_fiscal_year_start(d))
	if d.from_date > d.date:
		frappe.throw(_("From Date must be before To Date."))

	stores = {}
	for r in _balances(d):
		s = stores.setdefault(r.warehouse, defaultdict(list))
		s[r.item_group or _("No Group")].append(frappe._dict(
			item_code=r.item_code, item_name=r.item_name or r.item_code, uom=r.stock_uom,
			opening=flt(r.opening_qty, 3), in_qty=flt(r.in_qty, 3), out_qty=flt(r.out_qty, 3),
			qty=flt(r.bal_qty, 3), amount=flt(r.bal_val, 2)))

	names = dict(frappe.get_all("Warehouse", fields=["name", "warehouse_name"], as_list=True))
	jobbers = _jobber_warehouses()
	first = frappe.db.get_single_value("Stock Settings", "default_warehouse")
	d.stores = []
	for wh in sorted(stores, key=lambda w: (w in jobbers, w != first, cstr(names.get(w)).lower())):
		label = names.get(wh) or wh
		s = frappe._dict(warehouse=wh, is_jobber=wh in jobbers, groups=[],
			label=_("With Jobbers ({0})").format(label) if wh in jobbers else label)
		for g in sorted(stores[wh], key=str.lower):
			items = sorted(stores[wh][g], key=lambda x: x.item_name.lower())
			s.groups.append(_total(frappe._dict(name=g, lines=items), items))
		d.stores.append(_total(s, s.groups))
	return _total(d, d.stores)


def _total(target, parts):
	for k in (*MOVEMENT, "qty"):
		target[k] = flt(sum(p[k] for p in parts), 3)
	target.amount = flt(sum(p.amount for p in parts), 2)
	target.n = sum(p.get("n", 1) for p in parts)
	return target


def get_fiscal_year_start(d):
	from erpnext.accounts.utils import get_fiscal_year

	return get_fiscal_year(d.date, company=d.company)[1]


def _balances(d):
	from erpnext.stock.report.stock_balance.stock_balance import StockBalanceReport

	f = frappe._dict(company=d.company, from_date=d.from_date, to_date=d.date, valuation_field_type="Currency",
		include_zero_stock_items=d.movement)
	if d.warehouses:
		f.warehouse = d.warehouses
	if d.item_code:
		f.item_code = [d.item_code]
	report = StockBalanceReport(f)
	report.run()
	groups = set(d.item_groups)
	for g in d.item_groups:
		groups.update(get_descendants_of("Item Group", g, ignore_permissions=True))
	# with Opening / In / Out shown, an item that moved but has nothing left is listed too
	shown = lambda r: flt(r.bal_qty, 3) or flt(r.bal_val, 2) or (d.movement and (flt(r.opening_qty, 3) or flt(r.in_qty, 3) or flt(r.out_qty, 3)))  # noqa: E731
	return [r for r in report.data if shown(r) and (not groups or r.item_group in groups)]


def _list(v):
	if isinstance(v, str):
		v = frappe.parse_json(v) if v.startswith("[") else [v]
	return [x for x in (v or []) if x]


def _jobber_warehouses():
	"""Where material sent to jobbers is kept (same rule as the Item Stock Ledger page)."""
	return set(frappe.get_all("Subcontracting Order", filters={"docstatus": 1}, distinct=True, pluck="supplier_warehouse")) \
		| set(frappe.get_all("Warehouse", filters={"name": ["like", "%Jober%"]}, pluck="name"))


# ---------------------------------------------------------------------------------------------------
# On screen
# ---------------------------------------------------------------------------------------------------

def quantity_columns(d):
	"""(key, label) of the quantity columns — the same on screen, in the PDF and in Excel."""
	out = [("opening", _("Opening Qty")), ("in_qty", _("In Qty")), ("out_qty", _("Out Qty"))] if d.movement else []
	return [*out, ("qty", _("Stock Qty"))]


def columns(d):
	return [
		{"fieldname": "name", "label": _("Warehouse / Group / Item"), "fieldtype": "Data", "width": 430},
		*[{"fieldname": k, "label": label, "fieldtype": "Float", "precision": 2, "width": 130} for k, label in quantity_columns(d)],
		*([{"fieldname": "uom", "label": _("UOM"), "fieldtype": "Data", "width": 80},
			{"fieldname": "rate", "label": _("Valuation Rate"), "fieldtype": "Currency", "width": 130}] if d.view == ITEMS else []),
		{"fieldname": "amount", "label": _("Closing Amount"), "fieldtype": "Currency", "width": 170},
	]


def rows(d):
	"""Tree rows (indent 0 warehouse, 1 group, 2 item) and the grand total. `kind` styles them in the JS."""
	keys = (*[k for k, _label in quantity_columns(d)], "amount")
	row = lambda x, name, indent, kind, **more: {"name": name, "indent": indent, "kind": kind, **{k: x[k] for k in keys}, **more}  # noqa: E731
	out = []
	for s in d.stores:
		out.append(row(s, s.label, 0, "store", warehouse=s.warehouse))
		for g in s.groups:
			out.append(row(g, g.name, 1, "group", warehouse=s.warehouse))
			if d.view == ITEMS:
				out += [row(i, i.item_name, 2, "item", item_code=i.item_code, uom=i.uom, rate=rate(i), warehouse=s.warehouse) for i in g.lines]
	if out:
		out.append(row(d, _("Grand Total"), 0, "total"))
	return out


def rate(i):
	return flt(i.amount / i.qty, 2) if i.qty else None


def filtered(d):
	return bool(d.warehouses or d.item_groups or d.item_code)


def ledger_balance(d):
	"""The stock accounts' balance on the date, to compare with the report's total."""
	return flt(frappe.db.sql("""
		SELECT SUM(gl.debit - gl.credit) FROM `tabGL Entry` gl JOIN `tabAccount` a ON a.name = gl.account
		WHERE a.account_type = 'Stock' AND gl.company = %s AND gl.is_cancelled = 0 AND gl.posting_date <= %s
	""", (d.company, d.date))[0][0], 2)


def cards(d):
	return [{"label": _("Stock Qty"), "value": d.qty, "datatype": "Float", "indicator": "Blue"},
		{"label": _("Closing Amount"), "value": d.amount, "datatype": "Currency", "indicator": "Green"}]


def notes(d):
	"""What the reader must know before using the figures of this date."""
	out = []
	# a store whose opening stock was entered after the date has no (or incomplete) stock here
	late = frappe.db.sql("""
		SELECT w.warehouse_name, MIN(sr.posting_date) FROM `tabStock Reconciliation` sr
		JOIN `tabStock Reconciliation Item` i ON i.parent = sr.name JOIN `tabWarehouse` w ON w.name = i.warehouse
		WHERE sr.docstatus = 1 AND sr.purpose = 'Opening Stock' AND sr.company = %s
		GROUP BY w.name HAVING MIN(sr.posting_date) > %s ORDER BY 2, 1""", (d.company, d.date))
	if late:
		out.append(_("Opening stock was entered after this date, so it is not included: {0}.").format(
			", ".join(f"{w} ({formatdate(dt, 'dd-MM-yyyy')})" for w, dt in late)))
	n, amt = frappe.db.sql("""
		SELECT COUNT(*), SUM(grand_total) FROM `tabPOS Invoice` WHERE docstatus = 1 AND company = %s
		AND IFNULL(consolidated_invoice, '') = '' AND posting_date <= %s""", (d.company, d.date))[0]
	if n:
		out.append(_("{0} POS bill(s) worth {1} are not in a POS Closing yet, so their stock is still counted here.").format(
			n, money_text(amt)))
	pending = frappe.db.count("Repost Item Valuation", {"docstatus": 1, "status": ["in", ["Queued", "In Progress", "Failed"]]})
	if pending:
		out.append(_("{0} stock value recalculation(s) are still pending or failed (Repost Item Valuation), so some amounts can still change.").format(pending))
	bad = [(s.label, i) for s in d.stores for g in s.groups for i in g.lines if i.amount < 0 or i.qty < 0 or (not i.qty and i.amount)]
	if bad:
		out.append(_("{0} item(s) have a wrong stock value (negative, or value without stock): {1}.").format(len(bad), "; ".join(
			f"{i.item_name} – {label} ({flt(i.qty, 2):g} {i.uom}, {money_text(i.amount)})" for label, i in bad[:10]))
			+ (" …" if len(bad) > 10 else ""))
	if not filtered(d):
		diff = flt(d.amount - ledger_balance(d), 2)
		if abs(diff) >= 100:
			out.append(_("The closing amount differs from the stock account in the books by {0}.").format(money_text(diff)))
	return out


def notes_html(d):
	items = notes(d)
	if not items:
		return None
	return ('<div style="background:#fffbeb;border:1px solid #fde68a;border-radius:8px;padding:10px 14px;margin:8px 0;color:#92400e;">'
		+ "".join(f"<div>• {escape_html(x)}</div>" for x in items) + "</div>")


def title(d):
	return _("Closing Stock Summary from {0} to {1}").format(formatdate(d.from_date, "dd-MM-yyyy"), formatdate(d.date, "dd-MM-yyyy"))


def money_text(v):
	return fmt_money(flt(v, 2), 2, "INR")


def filter_text(d):
	names = dict(frappe.get_all("Warehouse", fields=["name", "warehouse_name"], as_list=True)) if d.warehouses else {}
	return "   |   ".join(x for x in (
		d.warehouses and _("Warehouse: {0}").format(", ".join(names.get(w) or w for w in d.warehouses)),
		d.item_groups and _("Item Group: {0}").format(", ".join(d.item_groups)),
		d.item_code and _("Item: {0}").format(d.item_code)) if x)


# ---------------------------------------------------------------------------------------------------
# Excel
# ---------------------------------------------------------------------------------------------------

def workbook(d):
	from openpyxl import Workbook
	from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
	from openpyxl.utils import get_column_letter

	from erp_dacsinc_custom.export_letter_head import add_to_workbook

	thin = Side(style="thin", color="D0D7DE")
	border = Border(left=thin, right=thin, top=thin, bottom=thin)
	fill = {k: PatternFill("solid", fgColor=v) for k, v in
		{"head": "1F4E78", "store": "BDD7EE", "group": "DDEBF7", "sub": "F2F6FA", "total": "FFE699"}.items()}
	bold, white, normal, red = Font(bold=True, size=10), Font(bold=True, size=10, color="FFFFFF"), Font(size=10), Font(size=10, color="C00000")
	QTY, MONEY = "#,##0.00;[Red]-#,##0.00", "[>=10000000]##\\,##\\,##\\,##0.00;[>=100000]##\\,##\\,##0.00;##,##0.00"
	left, right, center = Alignment(vertical="center"), Alignment(horizontal="right", vertical="center"), Alignment(horizontal="center", vertical="center")

	def put(ws, r, values, kind=None, formats=()):
		for c, v in enumerate(values, 1):
			x = ws.cell(row=r, column=c, value=v)
			x.border = border
			x.font = white if kind == "head" else bold if kind else red if isinstance(v, (int, float)) and v < 0 else normal
			fmt = formats[c - 1] if c <= len(formats) else None
			x.alignment = center if kind == "head" else right if fmt else left
			if fmt:
				# the lakh / crore format has no room for a minus sign: negative amounts use the plain one
				x.number_format = QTY if fmt == MONEY and isinstance(v, (int, float)) and v < 0 else fmt
			if kind:
				x.fill = fill[kind]

	def finish(ws, widths, head_row):
		for c, w in enumerate(widths, 1):
			ws.column_dimensions[get_column_letter(c)].width = w
		ws.freeze_panes = f"A{head_row + 1}"
		ws.print_title_rows = f"{head_row}:{head_row}"
		ws.sheet_view.showGridLines = False
		ws.page_setup.paperSize, ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 9, 1, 0
		ws.sheet_properties.pageSetUpPr.fitToPage = True

	wb = Workbook()
	ws, items, qtys = wb.active, d.view == ITEMS, quantity_columns(d)
	ws.title = "Closing Stock"
	ws.sheet_properties.outlinePr.summaryBelow = True
	fmts = (None, None, *[QTY] * len(qtys), None, MONEY, MONEY)
	line = lambda x, no, name, uom=None, r=None: [no, name, *[x[k] for k, _label in qtys], uom, r, x.amount]  # noqa: E731
	blank = [None] * (len(qtys) + 3)
	put(ws, 1, [_("S.No"), _("Item") if items else _("Item Group"), *[label for _k, label in qtys], _("UOM"), _("Valuation Rate"), _("Closing Amount")], "head")
	r = 1
	for s in d.stores:
		r += 1
		put(ws, r, [s.label, None, *blank], "store")
		for k, g in enumerate(s.groups, 1):
			r += 1
			if not items:
				put(ws, r, line(g, k, g.name), None, fmts)
				continue
			put(ws, r, [None, g.name, *blank], "group")
			for n, i in enumerate(g.lines, 1):
				r += 1
				put(ws, r, line(i, n, i.item_name, i.uom, rate(i)), None, fmts)
				ws.row_dimensions[r].outlineLevel = 1
			r += 1
			put(ws, r, line(g, None, _("{0} total").format(g.name)), "sub", fmts)
		r += 1
		put(ws, r, line(s, None, _("{0} total").format(s.label)), "store", fmts)
	put(ws, r + 1, line(d, None, _("Grand Total")), "total", fmts)
	finish(ws, [8, 62, *[15] * len(qtys), 9, 14, 19], 1)
	if not items:   # UOM and Rate belong to an item
		ws.delete_cols(3 + len(qtys), 2)
		ws.column_dimensions[get_column_letter(3 + len(qtys))].width = 19

	return add_to_workbook(wb, title(d), [filter_text(d)], company=d.company)


# ---------------------------------------------------------------------------------------------------
# PDF
# ---------------------------------------------------------------------------------------------------

CSS = """
body { font-family: Arial, Helvetica, sans-serif; font-size: 7.5pt; color: #111; }
h1 { font-size: 12pt; text-align: center; margin: 6px 0 2px; }
.sub { text-align: center; font-size: 8pt; color: #555; margin-bottom: 6px; }
table.cs { width: 100%; border-collapse: collapse; }
.cs thead { display: table-header-group; }
.cs tr { page-break-inside: avoid; }
.cs th { background: #1f4e78; color: #fff; padding: 4px 5px; border: 1px solid #1f4e78; white-space: nowrap; }
.cs td { padding: 1.5px 5px; border: 1px solid #cfd8e3; }
.cs .r { text-align: right; white-space: nowrap; }
.cs .store td { background: #bdd7ee; font-weight: bold; }
.cs .group td { background: #ddebf7; font-weight: bold; }
.cs .tot td { background: #f2f6fa; font-weight: bold; }
.cs .grand td { background: #ffe699; font-weight: bold; }
.cs .neg { color: #c00000; }
"""


def pdf_html(d):
	from erp_dacsinc_custom.export_letter_head import letter_head_html

	qty = lambda v: money_text(v).replace("₹", "").strip()  # noqa: E731
	num = lambda v, fn=qty: f'<td class="r{" neg" if flt(v) < 0 else ""}">{fn(v) if v is not None else ""}</td>'  # noqa: E731
	h = [f"<style>{CSS}</style>", letter_head_html(d.company), f"<h1>{escape_html(title(d))}</h1>",
		f'<div class="sub">{escape_html(filter_text(d))}</div>']

	items, qtys = d.view == ITEMS, quantity_columns(d)   # UOM and Rate belong to an item: not in the Group Wise view
	n_cols = 3 + len(qtys) + (2 if items else 0)
	unit = lambda uom="", r=None: f"<td>{escape_html(cstr(uom))}</td>{num(r)}" if items else ""  # noqa: E731
	line = lambda x, kind, no, name, *u: (f'<tr class="{kind}"><td class="r">{no}</td><td>{escape_html(name)}</td>'  # noqa: E731
		+ "".join(num(x[k]) for k, _label in qtys) + unit(*u) + num(x.amount) + "</tr>")
	head = lambda label, width: f'<th style="width:{width}%">{escape_html(label)}</th>'  # noqa: E731
	h.append('<table class="cs"><thead><tr>' + head(_("S.No"), 5) + f'<th>{_("Item") if items else _("Item Group")}</th>'
		+ "".join(head(label, 11) for _k, label in qtys) + (head(_("UOM"), 7) + head(_("Valuation Rate"), 11) if items else "")
		+ head(_("Closing Amount"), 15) + "</tr></thead><tbody>")
	for s in d.stores:
		h.append(f'<tr class="store"><td colspan="{n_cols}">{escape_html(s.label)}</td></tr>')
		for k, g in enumerate(s.groups, 1):
			if not items:
				h.append(line(g, "", k, g.name))
				continue
			h.append(f'<tr class="group"><td></td><td colspan="{n_cols - 1}">{escape_html(g.name)}</td></tr>')
			h += [line(i, "", n, i.item_name, i.uom, rate(i)) for n, i in enumerate(g.lines, 1)]
			h.append(line(g, "tot", "", _("{0} total").format(g.name)))
		h.append(line(s, "store", "", _("{0} total").format(s.label)))
	h.append(line(d, "grand", "", _("Grand Total")) + "</tbody></table>")
	return "".join(h)
