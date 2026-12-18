# Letter head on exports (`export_letter_head.py`, `public/js/export_letter_head.js`)

Every report / list / dashboard export carries the company letter head: Excel files and report / list
Print and PDF. Document prints (Sales Invoice, Sales Order, PO, SCO …) are not touched; their print formats
have their own header (docs/print-formats.md).

## Which letter head

**Admin Settings › General › Exports › Letter Head on Exports** (`export_letter_head`). Empty → the company's
default letter head → the site's default Letter Head (`is_default`, today "DAC Letter Header quotation").
`patches/set_export_letter_head.py` starts it at **"DAC Letter Header"** (accounts@dacsinc.in contact, agreed
for reports) when the site has that letter head and nothing is chosen yet. Change the text in the Letter Head
record itself; every export follows.

## Where it is put

| Export | How |
| --- | --- |
| Any report — Menu › Export › Excel (query / script reports, also "Export in background", e-mailed) | `frappe.desk.query_report.export_query` overridden → `query_report_export_query` (hooks `override_whitelisted_methods`) |
| Any list / Report Builder — Menu › Export › Excel (also in background) | `frappe.desk.reportview.export_query` overridden → `reportview_export_query` |
| Order Flow › every table's Export | `order_flow_api.export_table_to_excel` |
| CRM: Lead Performance, Team Overview, Leads table, DAC CRM report (download and e-mail) | `custom_lead.py` → `add_to_workbook` |
| POS closing Excel (closing e-mail) | `pos_notify.closing_excel` → `add_to_workbook` |
| GSTR-1 › B2CS Invoice Excel | `gstr1_b2cs.get_b2cs_excel` → `add_to_workbook` |
| Report / Report Builder / tree **Print** and **PDF** | the print settings dialog opens with **With Letter head** ticked and this letter head (`export_letter_head.js`); untick it for a plain page |
| Statement of account PDF, Group Outstanding Print | `party_statement.statement_pdf`, `party_group._letter_head_html` → `letter_head_html()` |
| Item Stock Ledger Print, CRM lead / follow-up PDF | `frappe.boot.dacs_export_letter_head` / `letter_head_html()` |

**CSV stays plain data** (header rows would break re-use and imports). Data Import templates and Frappe's
Data Export tool are not touched.

## The Excel layout

The logo (the letter head's first `<img>`, a file of this site) at A1; to its right the letter head's text as
lines — company name (bold, 14 pt), address, contacts, and the short GST / PAN / MSME lines side by side
(`text_lines`: tags dropped, an address line ending in a comma runs on into the next); a rule under it; then the
title (report / doctype / table name), the filters (Frappe exports; "Document Status = Submitted"), "Generated on
… by …", one empty row, and the data. On Frappe and Order Flow exports the column-header row is bold on grey and
columns are widened to their header / values (never narrower than Frappe's widths — its date-time columns showed
as ###). Letter head rows have fixed heights so the logo fits in any viewer. Every sheet of a workbook gets it.

## How (and why this way)

- **Frappe's exports and Order Flow**: `with xlsx_letter_head(title, info): … make_xlsx(…)`. On first use
  `frappe.utils.xlsxutils.make_xlsx` is wrapped once per process; the wrapper acts only inside that block
  (`frappe.local.dacs_xlsx_ctx`, per request / job) and only on the block's first file, and writes the letter
  head rows **while** Frappe writes the file (write-only workbook, the logo added to the sheet Frappe just
  created). Everything else calling `make_xlsx` — Data Import, Auto Email Report — gets the plain function.
  Reopening a finished 50,000-row file to add rows cost ~30 s; written in one pass it costs nothing. Call
  `xlsxutils.make_xlsx` inside the block (a `from … import make_xlsx` taken before the block would bind the
  unwrapped function).
- **Report Total row in Excel**: Frappe's server-side total row (`frappe.desk.query_report.add_total_row`,
  used by the export) adds up every number column. The screen, however, leaves a column marked `disable_total`
  blank. `xlsx_letter_head` also wraps that function once per process (`_install_total_row_hook`). The
  wrapper blanks those cells and rounds float noise (6826207.499999999 → 6826207.5), so the file's Total row
  matches the screen. Frappe drops the Total row from the file when the column filter boxes hide rows.
- **The app's own workbooks** (styled, merged cells, frozen panes): `add_to_workbook(wb, title, info)` before
  saving. `_shift_down` moves the whole sheet down — cells with styles, merged ranges, row heights, frozen panes,
  auto-filter, print titles / area, validations, conditional formats, images, hyperlinks (openpyxl's
  `insert_rows` moves only cells). No workbook of the app uses formulas; a new one with formulas would need them
  shifted too.
- **Report Print / PDF**: Frappe's dialog starts unticked with the company's default letter head (empty here).
  The boot carries the letter head's HTML (`extend_bootinfo` → `dacs_export_letter_head`), because
  `frappe.boot.letter_heads` is empty for users who can't read Letter Head and a ticked box would then print
  nothing. A report with its own letter head keeps it.
- The overrides only add the letter head: permissions, the master guard / user scope (they key on the request's
  method name, unchanged) and Frappe's background export work as before.
