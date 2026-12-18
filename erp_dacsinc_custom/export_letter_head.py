"""Letter head on every export (docs/export-letter-head.md).

One letter head — Admin Settings › Letter Head on Exports, else the company's default letter head, else the
site's default — is put on top of:

- Excel from any report / list / Report Builder (Menu › Export): the two Frappe export endpoints are overridden
  (hooks.override_whitelisted_methods) to run Frappe's own export, then add the letter head to the .xlsx —
  also when the export runs in the background and is e-mailed;
- the app's own Excel files (Order Flow dashboard export, CRM workbooks, POS closing mail, GSTR-1 B2CS):
  `add_to_workbook` / `add_to_xlsx` on the finished workbook;
- report / list Print and PDF: the boot carries the letter head (`dacs_export_letter_head`) and
  public/js/export_letter_head.js ticks "With Letter head" in Frappe's print settings by default;
- the app's own PDFs / print pages (statement of account, group outstanding, lead report, item stock ledger):
  `letter_head_html()`.

CSV stays plain data (header rows would break re-use and imports); Data Import templates are not touched.
Excel can't show HTML, so the letter head goes in as its logo (first <img> of the letter head) and its text
lines: the company name, the address, contacts and GST / PAN lines.
"""

import html as html_lib
import os
import re
import urllib.parse
from contextlib import contextmanager
from copy import copy

import frappe
from frappe import _
from frappe.utils import cint, cstr, format_datetime, formatdate, get_fullname, now_datetime

SETTING = "export_letter_head"


# ---------------------------------------------------------------- which letter head

def letter_head_name(company=None):
	"""Admin Settings › Letter Head on Exports, else the company's default, else the site's default."""
	try:
		if frappe.get_meta("Admin Settings").has_field(SETTING):
			name = frappe.db.get_single_value("Admin Settings", SETTING)
			if name and frappe.db.exists("Letter Head", {"name": name, "disabled": 0}):
				return name
	except Exception:
		pass
	company = company or frappe.defaults.get_user_default("Company") \
		or frappe.db.get_single_value("Global Defaults", "default_company")
	name = company and frappe.db.get_value("Company", company, "default_letter_head")
	if name and frappe.db.exists("Letter Head", {"name": name, "disabled": 0}):
		return name
	return frappe.db.get_value("Letter Head", {"is_default": 1, "disabled": 0}, "name")


def letter_head(company=None):
	"""{name, header, footer, lines, logo} of the export letter head (cached for the request), or None."""
	cache = getattr(frappe.local, "dacs_export_lh", None)
	if cache is None:
		cache = frappe.local.dacs_export_lh = {}
	key = company or ""
	if key in cache:
		return cache[key]
	name = letter_head_name(company)
	out = None
	if name:
		lh = frappe.db.get_value("Letter Head", name, ["content", "footer", "source", "image"], as_dict=True) or {}
		header = lh.get("content") or ""
		if not header and lh.get("source") == "Image" and lh.get("image"):
			header = f'<img src="{lh.image}" style="max-height:100px;">'
		try:
			header = frappe.render_template(header, {"doc": frappe._dict(company=company)}) if header else ""
		except Exception:
			pass
		out = frappe._dict(name=name, header=header, footer=lh.get("footer") or "",
			lines=text_lines(header), logo=_logo_path(header))
	cache[key] = out
	return out


def letter_head_html(company=None):
	"""The export letter head as HTML, for the app's own PDFs and print pages ('' when there is none)."""
	lh = letter_head(company)
	return lh.header if lh else ""


def extend_bootinfo(bootinfo):
	"""frappe.boot.dacs_export_letter_head: the letter head for report / list Print and PDF — shipped here
	because frappe.boot.letter_heads is empty for users who can't read Letter Head."""
	try:
		lh = letter_head()
	except Exception:
		lh = None
	if lh:
		bootinfo.dacs_export_letter_head = {"name": lh.name, "header": lh.header, "footer": lh.footer}


def text_lines(content):
	"""The letter head's text as short lines: the first is the company name; an address line ending in a
	comma runs on into the next; short label lines (G.S.T. / PAN / MSME) go side by side."""
	s = re.sub(r"<!--.*?-->", "", cstr(content), flags=re.S)
	s = re.sub(r"(?is)<(style|script)[^>]*>.*?</\1>", "", s)
	s = re.sub(r"(?i)<br\s*/?>", "\n", s)
	s = re.sub(r"(?i)</(div|p|tr|td|th|h[1-6]|li|table)>", "\n", s)
	s = html_lib.unescape(re.sub(r"<[^>]+>", "", s))
	lines = [re.sub(r"\s+", " ", x).strip() for x in s.split("\n")]
	lines = [x for x in lines if x]
	joined = []
	for x in lines:
		if joined and joined[-1].endswith(","):
			joined[-1] += " " + x
		else:
			joined.append(x)
	out, short_run = [], False
	for i, x in enumerate(joined):
		short = i > 0 and len(x) <= 45
		if short and short_run:
			out[-1] += "  |  " + x
		else:
			out.append(x)
		short_run = short
	return out


def _logo_path(content):
	"""File path of the letter head's first image, if it is a file of this site."""
	m = re.search(r"""<img[^>]+src\s*=\s*["']([^"']+)["']""", cstr(content), flags=re.I)
	if not m:
		return None
	src = urllib.parse.unquote(m.group(1).split("?")[0])
	if src.startswith(("http://", "https://")):
		src = urllib.parse.urlparse(src).path
	for prefix, folder in (("/private/files/", ("private", "files")), ("/files/", ("public", "files"))):
		if src.startswith(prefix):
			base = os.path.abspath(frappe.get_site_path(*folder))
			path = os.path.abspath(os.path.join(base, src[len(prefix):]))
			if path.startswith(base + os.sep) and os.path.isfile(path):
				return path
	return None


# ---------------------------------------------------------------- Excel

@contextmanager
def xlsx_letter_head(title, info=None, company=None, header_after_blank=False):
	"""Inside this block, the next frappe.utils.xlsxutils.make_xlsx() call of this request writes the letter
	head on top while it writes the file (write-only, one pass — reopening a 50,000-row file to add rows
	took ~30 s), makes the column-header row bold and widens columns to their header / values (never
	narrower than Frappe's widths).
	header_after_blank: the column header is the first row after the first empty row (Frappe's "Include
	filters" puts the filters above it)."""
	_install_make_xlsx_hook()
	_install_total_row_hook()
	frappe.local.dacs_xlsx_ctx = frappe._dict(title=title, info=info, company=company,
		header_after_blank=header_after_blank)
	try:
		yield
	finally:
		frappe.local.dacs_xlsx_ctx = None


def _install_make_xlsx_hook():
	"""Wrap make_xlsx once per process. The wrapper does nothing unless this request opened
	xlsx_letter_head (frappe.local is per request / job), so Data Import templates, Auto Email Reports and
	everything else keep calling the plain function."""
	from frappe.utils import xlsxutils

	if getattr(xlsxutils.make_xlsx, "_dacs_letter_head", False):
		return
	original = xlsxutils.make_xlsx

	def make_xlsx(data, sheet_name, wb=None, column_widths=None):
		ctx = getattr(frappe.local, "dacs_xlsx_ctx", None)
		if not ctx or wb is not None:
			return original(data, sheet_name, wb=wb, column_widths=column_widths)
		frappe.local.dacs_xlsx_ctx = None   # one file per block
		lh = letter_head(ctx.company)
		if not lh:
			return original(data, sheet_name, wb=wb, column_widths=column_widths)
		from openpyxl import Workbook

		data = list(data)
		head = _header_index(data, ctx.header_after_blank)
		# never narrower than the header and the values need (Frappe's widths cut date-times to ###)
		fit = _fit_widths(data[head:head + 201])
		given = list(column_widths or [])
		column_widths = [max(given[i] if i < len(given) and given[i] else 0, fit[i] if i < len(fit) else 0)
			for i in range(max(len(given), len(fit)))]
		book = Workbook(write_only=True)
		return original(_rows_with_letter_head(book, lh, ctx, data, head, column_widths), sheet_name,
			wb=book, column_widths=column_widths)

	make_xlsx._dacs_letter_head = True
	make_xlsx.__wrapped__ = original
	xlsxutils.make_xlsx = make_xlsx


def _install_total_row_hook():
	"""Wrap frappe.desk.query_report.add_total_row once per process. Frappe's server-side total row (the
	one an Excel export of a report with Add Total Row carries) adds up every number column, while the
	screen leaves a column marked disable_total blank (rates, %, days, balances). The wrapper blanks
	those cells too, so the file's Total row matches the screen."""
	from frappe.desk import query_report

	if getattr(query_report.add_total_row, "_dacs_disable_total", False):
		return
	original = query_report.add_total_row

	def add_total_row(result, columns, meta=None, is_tree=False, parent_field=None):
		result = original(result, columns, meta=meta, is_tree=is_tree, parent_field=parent_field)
		total = result[-1] if result else None
		if isinstance(total, list):
			for i, col in enumerate(columns):
				if i >= len(total):
					break
				if isinstance(col, dict) and col.get("disable_total"):
					total[i] = ""
				elif isinstance(total[i], float):
					total[i] = round(total[i], 6)   # 6826207.499999999 → 6826207.5
		return result

	add_total_row._dacs_disable_total = True
	add_total_row.__wrapped__ = original
	query_report.add_total_row = add_total_row


def _header_index(data, after_blank):
	if after_blank:
		for i, row in enumerate(data):
			if not any(v not in (None, "") for v in row):
				return i + 1
	return 0


def _fit_widths(rows):
	"""Column widths (characters, 8 to 45) from the header and the first 200 rows."""
	widths = []
	for row in rows:
		for i, v in enumerate(row):
			if v is None:
				continue
			text = v.strftime("%d-%m-%Y %H:%M") if hasattr(v, "hour") else \
				v.strftime("%d-%m-%Y") if hasattr(v, "strftime") else cstr(v)
			while len(widths) <= i:
				widths.append(8)
			widths[i] = max(widths[i], min(45, len(text) + 2))
	return widths


def _rows_with_letter_head(book, lh, ctx, data, head, column_widths):
	"""make_xlsx's rows: the letter head rows (styled write-only cells), then the data with its column
	header bold. A generator: make_xlsx creates the sheet before it reads the first row, so the logo and
	the row height can be put on it here."""
	from openpyxl.cell import WriteOnlyCell
	from openpyxl.styles import Border, Font, PatternFill, Side
	from openpyxl.utils import get_column_letter
	from frappe.utils.xlsxutils import ILLEGAL_CHARACTERS_RE, handle_html

	ws = book.worksheets[0]
	lines = lh.lines or [lh.name]
	info = [x for x in (ctx.info or []) if x] + [generated_line()]
	logo_px = _put_logo(ws, lh, len(lines))
	_set_heights(ws, len(lines), bool(ctx.title))
	widths_px, x = [], 0
	for w in column_widths or []:
		x += int((w or 8.43) * 7 + 5)
		widths_px.append(x)
	text_col = 1
	if logo_px:
		text_col = next((i + 2 for i, edge in enumerate(widths_px) if edge >= logo_px + 8), None) \
			or len(widths_px) + 1 + max(0, -(-(logo_px + 8 - x) // 64))
	ncols = max(max((len(r) for r in data[:50]), default=1), text_col + 4)

	def cell(value, **style):
		c = WriteOnlyCell(ws, value)
		for k, v in style.items():
			setattr(c, k, v)
		return c

	rule = Border(bottom=Side(style="medium", color="000000"))
	for i, line in enumerate(lines):
		font = Font(bold=True, size=14) if i == 0 else Font(size=9, color="333333")
		if i < len(lines) - 1:
			yield [None] * (text_col - 1) + [cell(line, font=font)]
		else:
			yield [cell(line if c == text_col else None, border=rule, **({"font": font} if c == text_col else {}))
				for c in range(1, ncols + 1)]
	if ctx.title:
		yield [cell(ctx.title, font=Font(bold=True, size=12))]
	for line in info:
		yield [cell(line, font=Font(italic=True, size=9, color="555555"))]
	yield []

	bold, fill = Font(bold=True), PatternFill("solid", fgColor="E5E7EB")
	for i, row in enumerate(data):
		if i == head and row:
			yield [cell(ILLEGAL_CHARACTERS_RE.sub("", handle_html(v)) if isinstance(v, str) else v, font=bold, fill=fill)
				if v not in (None, "") else None for v in row]
		else:
			yield row


def _set_heights(ws, n_lines, has_title):
	"""Fixed heights for the letter head rows (22 pt name, 15 pt lines, 20 pt title), so the logo sized
	for them fits whatever default row height the viewer uses."""
	ws.row_dimensions[1].height = 22
	for r in range(2, n_lines + 1):
		ws.row_dimensions[r].height = 15
	if has_title:
		ws.row_dimensions[n_lines + 1].height = 20


def _put_logo(ws, lh, n_lines):
	"""The letter head's logo at A1, as tall as its text rows (_set_heights); its width in pixels (0 = none)."""
	if not lh.logo:
		return 0
	try:
		from openpyxl.drawing.image import Image

		img = Image(lh.logo)
		h = 29 + 20 * (n_lines - 1) - 4   # 22 pt + 15 pt per line, in pixels, less a small margin
		img.width, img.height = int(img.width * h / img.height), h
		ws.add_image(img, "A1")
		return img.width
	except Exception:
		return 0


def add_to_workbook(wb, title, info=None, company=None):
	"""Letter head on top of every sheet of an openpyxl Workbook built by the app (in place): the sheet's
	content moves down with its styles, merged cells, frozen panes … (_shift_down)."""
	lh = letter_head(company)
	if not lh:
		return wb
	info = [x for x in (info or []) if x] + [generated_line()]
	for ws in wb.worksheets:
		_add_to_sheet(ws, lh, title, info)
	return wb


def period_line(from_date=None, to_date=None):
	"""'Period: 01-04-2026 to 31-03-2027' ('' without dates), for the info rows under the title."""
	if from_date and to_date:
		return _("Period: {0} to {1}").format(formatdate(from_date), formatdate(to_date))
	if from_date or to_date:
		return _("Date: {0}").format(formatdate(from_date or to_date))
	return ""


def generated_line():
	return _("Generated on {0} by {1}").format(
		format_datetime(now_datetime(), "dd-MM-yyyy hh:mm a"), get_fullname(frappe.session.user))


def _add_to_sheet(ws, lh, title, info):
	from openpyxl.styles import Alignment, Border, Font, Side

	lines = lh.lines or [lh.name]
	n = len(lines) + (1 if title else 0) + len(info) + 1   # + one blank row before the data
	if ws.max_row > 1 or ws.max_column > 1 or ws.cell(1, 1).value is not None:
		_shift_down(ws, n)

	# the logo top-left, the text to its right (it overflows into the empty cells beside it)
	_set_heights(ws, len(lines), bool(title))
	logo_px = _put_logo(ws, lh, len(lines))
	text_col = _column_after(ws, logo_px + 8) if logo_px else 1
	for i, line in enumerate(lines):
		c = ws.cell(row=1 + i, column=text_col, value=line)
		c.font = Font(bold=True, size=14) if i == 0 else Font(size=9, color="333333")
		c.alignment = Alignment(vertical="center", wrap_text=False)
	rule = Side(style="medium", color="000000")
	for col in range(1, max(ws.max_column, text_col + 4) + 1):
		ws.cell(row=len(lines), column=col).border = Border(bottom=rule)
	r = len(lines) + 1
	if title:
		ws.cell(row=r, column=1, value=title).font = Font(bold=True, size=12)
		r += 1
	for x in info:
		ws.cell(row=r, column=1, value=x).font = Font(italic=True, size=9, color="555555")
		r += 1


def _column_after(ws, px):
	"""The first column that starts at least `px` pixels from the left edge."""
	from openpyxl.utils import get_column_letter

	default = ws.sheet_format.defaultColWidth or 8.43
	x, col = 0, 1
	while x < px and col < 30:
		d = ws.column_dimensions.get(get_column_letter(col))
		w = d.width if d is not None and d.width else default
		x += int(w * 7 + 5)
		col += 1
	return col


def _shift_down(ws, n):
	"""Move everything on the sheet `n` rows down — cells with their styles, merged ranges, row heights,
	frozen panes, auto-filter, print titles / area, data validations, conditional formats, images and
	hyperlinks (openpyxl's insert_rows moves only the cells). The app's workbooks carry no formulas."""
	from openpyxl.formatting.formatting import ConditionalFormattingList
	from openpyxl.utils.cell import coordinate_from_string, range_boundaries
	from openpyxl.worksheet.cell_range import CellRange, MultiCellRange

	def shift_range(ref):
		parts = []
		for part in str(ref).split():
			cr = CellRange(part)
			cr.shift(row_shift=n)
			parts.append(cr.coord)
		return " ".join(parts)

	merged = [CellRange(r.coord) for r in ws.merged_cells.ranges]
	for r in merged:
		ws.unmerge_cells(r.coord)

	dims = {i: d for i, d in ws.row_dimensions.items()}
	ws.insert_rows(1, n)
	ws.row_dimensions.clear()
	for i, d in sorted(dims.items()):
		nd = copy(d)
		nd.index = i + n
		ws.row_dimensions[i + n] = nd

	for r in merged:
		r.shift(row_shift=n)
		ws.merge_cells(r.coord)

	for row in ws.iter_rows(min_row=n + 1):
		for c in row:
			if getattr(c, "hyperlink", None) is not None:
				c.hyperlink.ref = c.coordinate

	if ws.freeze_panes:
		col, row = coordinate_from_string(ws.freeze_panes)
		ws.freeze_panes = f"{col}{row + n}"
	if ws.auto_filter.ref:
		ws.auto_filter.ref = shift_range(ws.auto_filter.ref)
	try:
		if ws.print_title_rows:
			a, b = (int(x) for x in ws.print_title_rows.replace("$", "").split(":"))
			ws.print_title_rows = f"{a + n}:{b + n}"
		if ws.print_area:
			areas = ws.print_area if isinstance(ws.print_area, (list, tuple)) else str(ws.print_area).split(",")
			new = []
			for area in areas:
				area = str(area).split("!")[-1].replace("$", "")
				min_col, min_row, max_col, max_row = range_boundaries(area)
				new.append(CellRange(min_col=min_col, min_row=min_row + n, max_col=max_col, max_row=max_row + n).coord)
			ws.print_area = new
	except Exception:
		pass   # print setup only; never fail an export over it

	for dv in ws.data_validations.dataValidation:
		dv.sqref = MultiCellRange(shift_range(dv.sqref))

	old = list(ws.conditional_formatting)
	if old:
		ws.conditional_formatting = ConditionalFormattingList()
		for cf in old:
			for rule in cf.rules:
				ws.conditional_formatting.add(shift_range(cf.sqref), rule)

	for obj in list(getattr(ws, "_images", [])) + list(getattr(ws, "_charts", [])):
		anchor = obj.anchor
		if isinstance(anchor, str):
			col, row = coordinate_from_string(anchor)
			obj.anchor = f"{col}{row + n}"
		else:
			if getattr(anchor, "_from", None) is not None:
				anchor._from.row += n
			if getattr(anchor, "to", None) is not None:
				anchor.to.row += n


# ---------------------------------------------------------------- Frappe's report / list exports

def _filters_text_report(applied):
	"""Query report filters {fieldname: value} as 'From Date: 01-04-2026 · Company: …'."""
	try:
		applied = frappe.parse_json(applied) if isinstance(applied, str) else applied
	except Exception:
		return ""
	parts = []
	for k, v in (applied or {}).items():
		if v in (None, "", [], 0, "0"):
			continue
		parts.append(f"{_(frappe.unscrub(k))}: {_value_text(v)}")
	return (_("Filters") + ": " + " · ".join(parts)) if parts else ""


def _filters_text_list(doctype, filters):
	"""List / Report Builder filters as 'Status = Draft · Customer like abc'."""
	try:
		filters = frappe.parse_json(filters) if isinstance(filters, str) else filters
	except Exception:
		return ""
	if isinstance(filters, dict):
		filters = [[doctype, k, *(v if isinstance(v, (list, tuple)) and len(v) == 2 else ["=", v])]
			for k, v in filters.items()]
	parts = []
	for f in filters or []:
		if not isinstance(f, (list, tuple)) or len(f) < 3:
			continue
		dt, field, op, val = (f[0], f[1], f[2], f[3]) if len(f) >= 4 else (doctype, f[0], f[1], f[2])
		try:
			label = frappe.get_meta(dt).get_label(field) if field != "name" else _("ID")
		except Exception:
			label = frappe.unscrub(field)
		if dt and dt != doctype:
			label = f"{_(dt)} › {_(label)}"
		if field == "docstatus" and op in ("=", "!="):
			val = {"0": _("Draft"), "1": _("Submitted"), "2": _("Cancelled")}.get(cstr(val), val)
		parts.append(f"{_(label)} {op} {_value_text(val).strip('%')}")
	return (_("Filters") + ": " + " · ".join(parts)) if parts else ""


def _value_text(v):
	if isinstance(v, (list, tuple)):
		return ", ".join(_value_text(x) for x in v)
	v = cstr(v)
	if re.fullmatch(r"\d{4}-\d{2}-\d{2}", v):
		return formatdate(v)
	return v


@frappe.whitelist()
def query_report_export_query():
	"""Frappe's query / script report Export, with the letter head on the Excel file."""
	from frappe.desk import query_report

	fd = frappe.local.form_dict
	if cint(fd.get("export_in_background")):
		return _query_report_background()
	with xlsx_letter_head(*_query_report_heading(fd), header_after_blank=bool(cint(fd.get("include_filters")))):
		return query_report.export_query()


def _query_report_heading(params):
	info = [] if cint(params.get("include_filters")) else [_filters_text_report(params.get("applied_filters"))]
	return _(params.get("report_name") or ""), info


def _query_report_background():
	# frappe.desk.query_report.export_query's background branch, with this module's job
	from frappe.desk.query_report import clean_params, parse_json
	from frappe.desk.utils import pop_csv_params

	form_params = frappe._dict(frappe.local.form_dict)
	csv_params = pop_csv_params(form_params)
	clean_params(form_params)
	parse_json(form_params)
	frappe.permissions.can_export(
		frappe.get_cached_value("Report", form_params.report_name, "ref_doctype"), raise_exception=True)
	user_email = frappe.get_cached_value("User", frappe.session.user, "email")
	frappe.enqueue("erp_dacsinc_custom.export_letter_head.run_query_report_export_job",
		user_email=user_email, form_params=form_params, csv_params=csv_params, queue="long",
		now=frappe.flags.in_test)
	frappe.msgprint(_("Your report is being generated in the background. You will receive an email on {0} "
		"with a download link once it is ready.").format(user_email))


def run_query_report_export_job(user_email, form_params, csv_params):
	from frappe.desk.query_report import _export_query
	from frappe.desk.utils import send_report_email

	form_params = frappe._dict(form_params)
	with xlsx_letter_head(*_query_report_heading(form_params),
			header_after_blank=bool(cint(form_params.include_filters))):
		report_name, file_extension, content = _export_query(form_params, csv_params, populate_response=False)
	send_report_email(user_email, report_name, file_extension, content, attached_to_name=form_params.report_name)


@frappe.whitelist()
def reportview_export_query():
	"""Frappe's list / Report Builder Export, with the letter head on the Excel file."""
	from frappe.desk import reportview

	fd = frappe.local.form_dict
	doctype = fd.get("doctype")
	title = _(fd.get("title") or doctype or "")
	info = [_filters_text_list(doctype, fd.get("filters"))]
	if cint(fd.get("export_in_background")):
		return _reportview_background(title, info)
	with xlsx_letter_head(title, info):
		return reportview.export_query()


def _reportview_background(title, info):
	# frappe.desk.reportview.export_query's background branch, with this module's job
	from frappe.desk.reportview import get_form_params
	from frappe.desk.utils import pop_csv_params

	form_params = get_form_params()
	form_params["limit_page_length"] = None
	form_params["as_list"] = True
	csv_params = pop_csv_params(form_params)
	form_params.pop("export_in_background", None)
	user_email = frappe.get_cached_value("User", frappe.session.user, "email")
	frappe.enqueue("erp_dacsinc_custom.export_letter_head.run_report_view_export_job",
		user_email=user_email, form_params=form_params, csv_params=csv_params, title=title, info=info,
		queue="long", now=frappe.flags.in_test)
	frappe.msgprint(_("Your report is being generated in the background. You will receive an email on {0} "
		"with a download link once it is ready.").format(user_email))


def run_report_view_export_job(user_email, form_params, csv_params, title=None, info=None):
	from frappe.desk.reportview import _export_query
	from frappe.desk.utils import send_report_email

	with xlsx_letter_head(title, info):
		report_name, file_extension, content = _export_query(frappe._dict(form_params), csv_params, populate_response=False)
	send_report_email(user_email, report_name, file_extension, content, attached_to_name=report_name)
