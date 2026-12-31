# Print formats (Sales Invoice copies, orders, delivery notes, Credit / Debit Notes, receipts)

All of these are **app print formats** (`erp_dacsinc_custom/print_format/<name>/<name>.json`,
Standard = Yes): migrate loads a file whenever its `modified` is newer than the site's copy, so a
change reaches live with the code — change the file, bump its `modified`, never edit them only in
the desk.

| Format | For | What it prints |
|---|---|---|
| **Sales invoice Print Format 4** | Sales Invoice | the invoice layout (a builder format; its item table is a Custom HTML block that leaves out freight / packing / insurance lines — they print in the totals, `docs/charges.md`). Its file carries the site's version and its own `modified`, so migrate leaves the site copy as it is. |
| **Sales Invoice Multi Copy Master** | Sales Invoice | Format 4 once per copy with its label. A return hands over to Credit Note DAC. |
| **Credit Note DAC** / **Debit Note DAC** | Sales / Purchase Invoice returns | see `docs/returns.md` › Printing |
| **Purchase Invoice DAC** | Purchase Invoice (form › Print Purchase Invoice, with the copy choice; a return prints as Debit Note DAC) | the supplier's bill: supplier, their bill no. / date, due date, our PO and receipt numbers, items, GST summary, totals, remarks — the Debit Note's layout |
| **Payment Receipt DAC** | Payment Entry (default print format, `custom/payment_entry.json`) | Receipt Voucher / Payment Voucher / Contra Voucher ; notes "Part of Bulk Payment …" |
| **Bulk Payment Receipt** | Bulk Payment (default) | one Receipt / Payment Voucher for the whole amount: parties, invoices, set-off, Payment Entry per party — see `docs/bulk-payment.md` |
| **Sales Order Print Format 3** | Sales Order (default; form button with "DAC Letter Header") | Format 4's layout for an order; heading "No · Date · Delivery Date"; amount in words printed once as "Rupees … Only" (Frappe's "INR … only." wording stripped) |
| **Purchase Order Print Format** | Purchase Order (default; Print PO on a submitted PO and in Order Flow; no letter head) | its own company header (bordered box) + Format 4's layout. The document's Letter Head is hidden in its CSS, so the standard Print menu doesn't print two headers |
| **Subcontracting Order Print Format 3** | Subcontracting Order (Print SCO / Order Flow, no letter head) | Goods Issue Note: issue and receivable tables |
| **Proforma Invoice Quotation** | Quotation (default) | proforma invoice — the same body as the Quotation PDF (`templates/print/quotation_body.html`), titled PROFORMA INVOICE, no GSTIN line |
| **Delivery Note Version 3** / **Delivery Note Without Amount Version 3** | Delivery Note › Custom Print › With / Without Amount (`public/js/delivery_note.js`, document's letter head) | Format 4's layout, with / without rates and totals |
| **Delivery Note Print Format with Amount** / **without Amount** | Delivery Note (default in the Print menu, no letter head) | the older challan layout with its own header |
| **Embroidery Work Order Print Format** / **… 2** | Embroidery Work Order (format 1 from the buttons, no letter head) | jobber work order |
| **POS Invoice A4** / **POS Invoice A5** / **POS Invoice Version 2** | POS Invoice (POS Profile › Print Format) | the POS template (Version 2) on A4 / A5 with blank rows to the page bottom, or the roll receipt — `docs/pos-store-scope.md` › Print formats |

The Delivery Note buttons came from a DB Client Script "Delivery Note" whose two buttons both opened the
without-amount format; `patches/dn_print_buttons_to_app.py` disables it (only while its live code is just
those buttons). Letter head "DAC Letter Header" is put in the same bordered box as "DAC Letter Header
quotation" by `patches/letter_head_border.py` (styling only; its own text stays).

**Letter heads.** "DAC Letter Header quotation" is the default (new documents take it). The Sales Invoice has its
own, **"DAC Letter Header Sales Invoice"** (same box, accounts contact: Mob.No. 6364096611, accounts@dacsinc.in;
created by `patches/si_letter_head.py`, not default): Sales Invoice Multi Copy Master prints it as the page header on
every invoice, old ones too, whatever the invoice's Letter Head field says (the quotation one when it's missing or
disabled). Its text is edited in Letter Head itself. Format 4 opened straight from the Print menu still shows the
invoice's own Letter Head field. Report / list / dashboard exports (Excel, report Print / PDF, statement of account)
use one letter head of their own, Admin Settings › Letter Head on Exports ("DAC Letter Header") —
docs/export-letter-head.md; document prints are not affected by it.

## Copies (Original / Duplicate / Triplicate / Quadruplicate)

URL parameters on `download_pdf`: a draft always prints **DRAFT COPY**; `print_all=1` → all four;
`print_all=3` → Original, Duplicate, Triplicate (Sales Invoice Multi Copy Master only);
`copy_name=Duplicate` → that one; nothing → Original. The choice comes from
`public/js/print_prompt.js › dacs_print_copies` (Original … Quadruplicate, **All 4 copies**, and on a Sales
Invoice that isn't a return **3 copies (Original, Duplicate, Triplicate)**), used by
the Sales Invoice form's **Print Sales Invoice** button (Print Credit Note on a return), every Order
Flow › Finance row and the "print it now?" question after submit.

**Why the master rewrites Format 4's header:** Format 4 is a builder format, so Frappe wraps its
letter head and heading (with the copy chip) in `<div id="header-html">`. In a PDF, Frappe takes the
*first* `#header-html` as the page header for **every** page and deletes the others
(`frappe/utils/pdf.py › prepare_header_footer`) — so all four pages read "ORIGINAL". The master
renames that block to `class="dacs-copy-head"` so each copy keeps its own header in the page body.

## Print only once submitted (Admin Settings › Printing)

A draft of the forms in **Admin Settings › Printing › Forms** (table `draft_print_block`, child doctype *Draft Print Block*:
Form + Block Draft Print) can't be printed by anyone. It starts with SO, SI, DN, PO, PI, PR and PE; the patch
`set_draft_print_block` adds them once, and rows changed later are never put back.

- **Server:** `draft_print.guard`, hooked on `before_print` of every doctype, so it covers the Print page, a PDF link, several
  documents at once and an email's PDF. Message: "… is a draft. Please submit it before printing."
  Printing several from a list leaves the drafts out.
- **Buttons:** `public/js/print_submitted_only.js` hides Frappe's Print icon and menu item on those drafts and shows them
  again when the document is submitted. The app's own Print buttons are for submitted documents only; Order Flow hides
  Print on a draft PO.
- Only forms with Submit can be added, each once. The new list reaches a browser when it is refreshed; the server uses it at once.
- Frappe's own *Allow Print for Draft* stays ON: it is for all forms, and draft Quotations are printed.

## Uniform layout (all the formats above)

**Sizes:** heading strip 12pt title + 9pt No / Date (the copy chip on the right where there is one),
party / header details 8.5pt, items and totals 9pt, grand total 10pt, amount in words 8.5pt, bank line
8pt, terms 7.5pt, signature 8.5pt with a ~11 mm signing gap (Sales Invoice Format 4: ~26 mm).

**Item columns:** Price List Rate and Discount (Credit / Debit Note: List Rate, Disc.) print only when the
document has a discount — a line with a discount amount, or a rate below its price list rate; otherwise the
table shows only Rate. A markup (rate above the list price) is not a discount. Each item table starts with
`dacs_disc` (Jinja) and, without a discount, carries class `dacs-nodisc`, which hides the `.dacs-d` header,
value and `<col>` cells — in the blank rows too (their cell count drops by the same number). All amounts are
right-aligned. POS Invoice Version 2 (and the A4 / A5 bills built from it) has always worked this way.

**Page margins:** wkhtmltopdf takes the page margins from a `.print-format { … }` rule
(`frappe/utils/pdf.py › get_print_format_styles`); the Print Format's Margin fields are used only by
WeasyPrint. With the page-number footer present and no bottom margin set, wkhtmltopdf drops the top
margin (content at the page edge), so formats that draw their header in the page body (Format 4, Credit
/ Debit Note, the challans, receipts, Embroidery 1) set **both** top and bottom (10 mm), with a
`@media print` rule keeping that margin off the page's own box. **Builder formats** whose letter head /
heading is the PDF page header (Sales Order 3, Purchase Order, Subcontracting Order 3, Proforma,
Delivery Note Version 3, Embroidery 2) must **not** carry that rule — it squeezes the page header out
(no letter head on the PDF). The letter head's own gaps are tightened in CSS (the Letter Head record is
shared). Terms written in the editor carry Quill's `height: 100%`, padding and scroll bars; every format
resets them (`.ql-editor`), or the terms box stretches to the page and shows scroll arrows.

**Description (Sales Order 3, Purchase Order):** a **Description** column after Item Code (8.5pt), shown only
when at least one line's description says more than its item code / name (`dacs_desc` macro); a line whose
description only repeats the name has an empty cell, and a document with no such line keeps the old layout
(Item Code at full width). Item Code gives up part of its width to it (PO 44% → 24% + 24%, SO 30% → 19% + 19%).
Descriptions are what the user types: the app no longer writes its own ("Source Trace: MR …" from the PO's
Material Request fetch, "Requirement for SAL-ORD-…" on Material Requests from a Sales Order, "Manufacturing: …
Ref SO: …" on subcontract PO rows) — a new line keeps the item's own description. Those notes on older
documents are left out of the print. In the fit estimate a row with the column is as tall as its longer cell
(item code ~30 / 26 characters a line, description ~32 / 28); the item-line limit counts the code lines, the
extra lines a description adds have their own cap (5).

**Heading dates:** the strip under the title shows No | Date | **Required By** (PO, `schedule_date`) or
**Delivery** (SO, `delivery_date`).

**Purchase Order items:** no Item Tax Template column (the GST breakup under the items shows the tax); Item
Code takes its width.

**Terms (Purchase Order):** amount in words / bank, then one box: the terms on the left (7.2pt, line height
1.05, 78% wide) and, behind a partition line, the signature column on the right — "For Dac's Inc" at its top,
Authorised Signatory at its bottom (absolutely positioned, so the signing space is the terms' full height; the
box is at least 22 mm tall). The terms may continue on the next page. Before, terms and signature were one
table row that moved whole to page 2 and left page 1 half empty. The GST breakup table's own bottom margin is
removed (it left a gap above the amount in words). The fit estimate counts terms by lines (paragraphs / list
items, +1 per 140 characters): 3.8 mm a line less 10.4 mm (short terms fit in the 22 mm), measured; at most
16 lines get the page box. Measured 30-Oct-2026: the 20 recent POs are one page each; PO-00131 (5 items, 16
terms lines) prints without the box, 18 mm above the footer.

**Header details (Format 4):** only the detail rows with a value print (a pair keeps its filled half; an
empty row is left out), so the header box is as tall as what it holds. **L.R. No.** is the exception: always
printed, blank when not set, for writing in by hand. **Delivery At** (when the invoice has a shipping address) has the customer's name in
bold next to its label, on the same line; the address follows as before.

## e-Invoice and e-Way Bill

**Print (Format 4, so Multi Copy Master too):** an invoice with an IRN prints an **E-Invoice** strip under the header box —
IRN, Ack No., Ack Date and the signed QR code (India Compliance's `get_qr_code`, 22 mm), read from its e-Invoice Log by
the IRN ("(IRN cancelled)" when the log says so). The **Eway Bill No.** is a header detail row (shown when set). An
invoice without an IRN prints exactly as before. An e-invoiced bill always prints as **plain flow** (no page box, no blank
rows): the box's fixed height was measured without the strip, and on live (03-11-2026, 36871 / 36872/26-27) it squeezed
the items under the totals.

**Form:** Sales Invoice › its own full-width section **e-Invoice / e-Way Bill** at the top, right after the customer /
date section (`custom_einvoice_section` + `custom_einvoice_ewaybill_html`, shown when the invoice has an IRN or an e-way bill;
`public/js/sales_invoice.js` › `dacs_einvoice_box`, data from `einvoice_info.get_einvoice_ewaybill`). One compact row: the
QR; e-Invoice — status, IRN, Ack No / Date, seller / buyer GSTIN, place of supply, invoice value; e-Way Bill — status, number,
generated, valid upto, mode, vehicle no. / type, distance, LR no. / date, transporter. A cancelled IRN or e-way bill shows red
with the cancel date (and reason).

## Font

Every format loads **Liberation Sans** (Arial's letter widths; SIL Open Font License, `public/fonts`, licence beside
it) under the name "Arial" from the site's own `/assets` URL (`frappe.utils.get_url()`), and prints all text in it.
Without this each server used whatever it had: locally "Arial" became Nimbus Sans, on live the wider DejaVu Sans —
lines wrapped more on live, so a page measured locally overflowed there. DejaVu still appears for the ₹ sign
(not in Liberation Sans); both servers have it. `print_check.py` reports the fonts a print embeds — Liberation
missing means the server cannot fetch its own `/assets` URL.

## Page header and page numbers

Every format prints its letter head (the POS bills: the store header with bill no. / date) as the **PDF page
header**, so it repeats on every page, and "Page X of Y" in the footer. Builder formats do it by themselves
(Frappe's `#header-html`); the Jinja formats put the letter head in a `<div id="header-html">` and the footer in
`<div id="footer-html">` once, before the copies. Sales Invoice Multi Copy Master hides Format 4's own letter head
and footer in each copy and prints the letter head once as the page header; each copy keeps its own heading strip (TAX INVOICE, No, Date,
label) in its body. Credit / Debit Note and
Purchase Invoice DAC do the same. From page 2 on, a small "… No: … | Date: … (continued)" line prints at the top
right, above the letter head (positioned absolutely, so it takes no room; hidden on page 1 by the page number the
PDF engine passes to the header). In Sales Invoice Multi Copy Master's several-copy PDF the line shows only on a
copy's 2nd page onwards: every copy has the same page count, so pages per copy = total pages / copies, and a copy's
first page (Duplicate, Triplicate …) is not "continued". Page numbers print only when the invoice continues: per copy
("Page 1 of 2", "Page 2 of 2" in each copy), none on a one-page invoice (single copy or several); the item table's column headings repeat on the next page as well. Proforma
Invoice Quotation and the Quotation PDF print the same line from their `print_heading_template` block (builder
formats render it inside the page header) via `templates/print/quotation_contd.html`. A format with a page header must not carry a `.print-format { margin-top }` rule — it squeezes the
header out. The challans and Embroidery Work Order 1 draw their own header on every chunked page.

## Margins

Every format: the page header (letter head, or the format's own company / store header) starts **10mm** from the
top of the paper, left and right margins 15mm (wkhtmltopdf's), "Page X of Y" at the bottom. Frappe's PDF header
template pulls a letter head to the paper's edge (`.letter-head { margin-top: -15mm }`); the font block of each
format sets `body[onload] .wrapper > :first-child { margin-top: -7.5mm }` (only the header / footer pages have
`body onload`), POS Invoice A5 −1.7mm. Each fixed page height is the local measurement **less ~13mm**, so a bill
that fills page 1 locally still fits on live (a print on live came out a few mm taller: last terms line on page 2).

## Blank rows instead of empty space

The item table is followed by a `.dacs-fill-wrap`: a table of 60 empty rows with the same columns, clipped, hidden
in HTML previews. In the PDF it is made as tall as the room left on the page, so the item table runs down to the
totals whatever the header, address, items or terms take. No JavaScript runs in the PDF, so the room is found one of
two ways — never with a stretching page box any more (see the traps below):

**Measured (`pdf_fill.py`)** — Delivery Note Version 3 and Without Amount Version 3, Sales Order Print Format 3,
Purchase Order Print Format, Embroidery Work Order Print Format 2, POS Invoice A4 / A5, the quotation formats
(`templates/print/quotation_body.html`). The block carries `data-dacs-fill`. Every PDF goes through
`pdfkit.from_string`; for such a page the app makes it twice: first with the block at 0 height and two invisible 1px
markers (where the block is, and the end of its document — its `.page-break`, one per copy), then with the block as
tall as the room under that last line, when it is on the block's page (else 0), less 3 mm. The page's last line may
go down to 15 mm above the paper edge (A4, measured; wkhtmltopdf's own 10 mm default is too low with frappe's
footer), or the format's own value on the marker — `data-dacs-fill="25"` on POS Invoice A5 (measured: 24.5 mm). If
the second PDF has more pages, it is tried once 6 mm shorter, then printed without the block: the blank space can
never push anything to another page or squeeze it. A print takes two (sometimes three) PDF runs.
Measured 06-11-2026 on recent live documents (40 Delivery Notes ×2 formats, 30 Sales Orders, 30 Purchase Orders,
13 Embroidery Work Orders, 30 POS bills ×2, 30 Quotations): every page count unchanged, 1-page documents end at the
same place (A4 ~12 mm above the footer line). A multi-page document fills only the page its item table ends on, and
only when its totals end on that page too.

**Estimated in the template** — Format 4 and the Goods Issue Note (below), done first.

**Format 4 (Sales Invoice) has no page box.** The box fills by *shrinking* an oversized items section, and its
items section also holds the totals (Block 7): when the content was taller than the box, the item rows slid under
the totals (live 36880/26-27, 05-11-2026); and in Sales Invoice Multi Copy Master the box ended ~50 mm above the
page bottom. Instead the page is plain flow and `.dacs-fill-wrap` gets a **fixed height: the estimated free space,
less 2.5 mm** — nothing can be squeezed, and it is the same in Format 4 and in the copies. The estimate adds the
measured height of each part (mm, heading to last line; a page holds 232 of it in plain flow):
- header block, the taller of its columns, plus 27 for the e-Invoice strip (IRN, Ack, QR) on an e-invoiced bill:
  - left: 47 for 6 address lines and no Delivery At; +3.9 per address line beyond 6 (a line over 54 letters wraps),
    +4.5 + 3.9 a line for the Delivery At address, +4.5 for a customer name over 45 letters, +3.9 for a mobile;
  - right: 18.6 + 6.3 per row of Block 3's list (Order No / D.C. / Boxes, Due Date / L.R. / Transport / Transport
    Details / Transporter / e-Way Bill), +3.6 per wrapped line (a value wider than 6 em in a two-pair row, 22 em alone);
- items: 8.2 + per item 3.4 + 3.97 a line, the item name wrapped word by word by its **letter widths** (Arial, in em)
  in the Item Name column (19.5 em of 9pt text; 14.8 when the Price List Rate / Discount columns print);
- totals: the larger of 23.6 + 6.6 per right-side line (tax, charge, line / overall discount, round off) and
  26.2 + 4.6 per HSN code;
- terms: 53 (the signature column) up to 8 lines of terms (95 letters a line), then 4.2 a line; +4 per 100 letters of remarks.

When the content is clearly over a page (free space below −12) and the terms go to the next page, the blank rows
fill page 1 down to its bottom instead (free space + terms). A closer call prints plain: the header estimate can be
a few mm high, and filling page 1 would then push the terms of a 1-page bill on to a second page. Not with notes /
supplied items (not measured). An invoice whose item rows themselves run past page 1 prints plain.

Measured 05-11-2026 on the 16 live invoices of 02–05 Nov (their e-Invoice Logs copied to the local site for the
QR), the local invoices and generated ones (1–9 items, short / 2-line names): within ~1 mm for item rows, totals
and terms, a few mm high for some headers; every invoice keeps its page count, 1-page ones end 2–8 mm above the
footer. Rejected (they fail in this PDF engine): a `min-height` on the items section (it stops the blank rows from
growing); a `min-height` page box; blank rows in their own section; the page as a CSS table (the engine moves a
table row to the next page even with 40 mm to spare).

The stretching page box (the page a `-webkit-box` of fixed height, the items section flexing) was dropped
everywhere: in this PDF engine it fills by *shrinking* an oversized items section, so when the estimate that switched
it on was wrong the item rows slid under the totals; it ignored `min-height` on some documents; it ended early in
multi-copy prints; and its fitted estimates switched it off on documents outside their measured range (empty space
left at the bottom). Credit / Debit Note DAC, Purchase Invoice DAC and the two older Delivery Note challans still use
`min-height` boxes, which can't squeeze anything (a Credit Note ends ~24 mm above the footer).

**Credit Note DAC, long notes** (the same line count that drops its page box, `fu.n > 11`): the item rows use the
format's own 2px / 3px padding with `!important`, because Frappe's print style forces 6px and line height 1.8 on every
cell, and the totals, amount in words and Remarks / signature are wrapped in `.rn-tail` (`page-break-inside: avoid`).
Before, a 13-line note put the Remarks / signature box alone on page 2 under a repeated header. The wrapper is
written only for long notes: inside the short notes' `-webkit-box` page it stopped the blank rows filling to the totals.
Short notes print as before (pixel-identical on 21 live notes).

Subcontracting Order Print Format 3 (Goods Issue Note): the issue table (Sn., Issue Item Details, UOM, Qty, Total
Issued Qty) is plain; the space is under the **Receivable Product Summary** (Sn., Item to be Received, Qty, and an
empty **Remark** column for the user to write in — same column widths as the issue table). It is **empty space with
column lines only** (`.dacs-fill-wrap td` without top / bottom lines): the space left rarely ends on a row line, and
ruled blank rows left a cut row with its own line just above the total. The receivable rows, the space and the Total
Qty row are pulled up 1px each (`margin-top: -1px`) so the lines where they meet are one line, in the PDF and the preview.
It has **no page box** (as Format 4): the old one switched off on orders with many address lines (it counted every
address field on the order, not the printed supplier address — SCO/26-27/00099) and, when on, stopped ~30 mm above
the page bottom. The space is a fixed height = 236 − 2 − the estimated content (mm, heading to the signature line),
measured 06-11-2026 on the 60 recent live orders: header 27.9 + 4.5 a line on the supplier side (name + printed
address lines, at least 2); issue table 20.1 + 7.9 a row; receivable table 15.9 + 7.9 a row; remarks + signatures
52.2; a wrapped line +4.5 (letter widths, as Format 4). All 60 stay one page and end at the same place.

The form button used to come from a DB Client Script "sales invoice Form new" (no All 4 choice);
`patches/si_print_button_to_app.py` disables that script (only while its sole live code is that
button) and the button now lives in `public/js/sales_invoice.js`.

## Checking a site (`print_check.py`)

After a deploy: `bench --site <site> execute erp_dacsinc_custom.print_check.run` (read-only). It lists every
print format shipped in this app — OK when the site's copy is the app's version (its `modified` not older than
the file's), OLD / MISSING otherwise, with the markup it carries (blank rows, discount columns, margins) —
prints the latest documents of each format to count their pages, and reports the "DAC Letter Header" box, the
old Delivery Note Client Script and whether the two print patches ran (a patch run by hand, not by migrate,
shows NOT RUN). A format left OLD is loaded with `frappe.reload_doc('erp_dacsinc_custom', 'print_format',
'<folder>', force=1)`. Print formats that live only in the database (not in this app) are not checked or changed.

## Payment Receipt DAC

One Payment Entry, however many invoices it settles:

- **RECEIPT VOUCHER** (Receive, "Received with thanks from"), **PAYMENT VOUCHER** (Pay, "Paid to"),
  **CONTRA VOUCHER** (Internal Transfer, from / to account); chip RECEIVED / PAID / DRAFT / CANCELLED.
- Company letter head; party with GSTIN; mode of payment, cheque / ref. no. and date, our bank account.
- The invoices / bills settled: no., supplier bill no. (voucher), date, total, **amount set off**.
  (No "due before / balance": ERPNext stores a reference's outstanding as it was when the entry was
  last validated, which after submit is not the figure before the payment.)
- How the money and the deductions make up what was set off: on a receipt, TDS the customer
  deducted and bank charges **add** to the bank amount; on a voucher a negative deduction (TDS we
  deducted, write-off) adds and a positive one (bank charges) is extra paid; any **advance / on
  account** left unallocated.
- Amount in words, Remarks (only what the user typed — Custom Remarks; the Order Flow payment
  prompt ticks it), "Subject to realisation" for cheques, customer / receiver and authorised signatures.

Printed from the Payment Entry form (default format) and from the 🖨 in the "N payments" window of an
invoice on Order Flow › Finance.

## Quotation PDF ("Quotation print format 7Apr")

DB-only print format (not shipped in the app) used by `custom_script.download_quotation_pdf`, with letter
head "DAC Letter Header quotation". Its one Custom HTML block only sets the title (QUOTATION) and the GSTIN line
and includes **`templates/print/quotation_body.html`** — the body it shares with Proforma Invoice Quotation, so a
layout change is made in that app file for both (the DB record itself was switched over once by
`patches/quotation_print_format_7apr_header.py`, which also labels its section "Items" for the page box).

The shared body: plain centred title with No | Date, uniform sizes and font, Tax% the item's GST rate
(`igst_rate` or `cgst_rate + sgst_rate`, else the Item Tax Template's `gst_rate` — not the template's name),
tax rows only when not 0, and blank item rows down to the totals (page box, 224mm) when its estimate says the
quotation surely fits one page. The estimate counts item lines **per line break** (descriptions are often a list,
one entry per line), plus items, HSN codes and address lines, with weights fitted on 45 quotations of both
formats; 24 of the 27 one-page ones get blank rows, the rest end 7–19mm above the footer. From page 2 on the
page header carries "Quotation / Proforma Invoice No | Date (continued)", the footer "Page X of Y".

Keep no empty HTML block after the body, in either format: an empty block still renders a row — a quotation
that just filled page 1 got a second page holding only the letter head
(`patches/quotation_print_format_blank_page.py` removed it from 7Apr) — and inside the page box it takes the
spare height itself: the Terms were pushed to the page bottom with no blank rows (Proforma, SAL-QTN-2026-00658).

## Tax / charge rows only when not 0

Every DAC print format prints a tax or charge row (SGST, Freight and Forwarding, Packing Charges, …)
only when its amount is not 0: `{% for tax in doc.taxes if tax.tax_amount %}`, or an `if` on
`tax_amount` inside the loop. Keep this in new formats. ERPNext's own "Return POS Invoice" and
"Point of Sale" formats are left as shipped.
