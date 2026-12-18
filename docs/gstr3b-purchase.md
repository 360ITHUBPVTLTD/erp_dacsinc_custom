# GSTR-3B Purchase Detail

The purchase side of GSTR-3B, document by document, the whole GSTR-3B form, every sales document behind its
outward rows (3.1, 3.1.1, 3.2), and every purchase document behind its ITC rows (3.1(d), 4, 5). India Compliance is not
changed; this page reuses its rules.

- Page: `/app/gstr-3b-purchase` (`page/gstr_3b_purchase/`). Roles: System Manager, Accounts Manager, Admin. The user
  also needs Purchase Invoice read.
- Server: `gstr3b_purchase.py` — `get_purchase_detail` (page data) and `get_purchase_detail_excel` (the workbook).
- GSTR 3B Report form: the "Purchase Detail" group has two buttons (`public/js/gstr3b_purchase_button.js`, wired in
  `hooks.py` `doctype_js`):
  - **View** opens the page for the form's Company / GSTIN / Year / Month or Quarter;
  - **Export Excel** downloads the same workbook.

## Opening and filters

- **Opening the page directly.** Company is the user's default. Company GSTIN is filled from the company's addresses by
  `get_company_gstins`, because `Company.gstin` can be blank. It does the same as India Compliance's `get_gstin_list`
  without that function's Company read check (the custom Admin role can't read Company), and stays behind this page's
  access check. The period is the **previous month**
  (December in January). The data loads straight away.
- **Settings from the URL.** When the page is opened from the form, the URL carries the form's values and they are
  used instead.
- **Server filters.** Company, GSTIN, Year and Month or Quarter reload the data from the server on change
  (debounced).
- **Browser filters.** Supplier, Category, GST Rate and Document (Invoice / Debit Note) filter the loaded data in the
  browser. The Python `apply_filters` does the same for the Excel.
- **What the filters never change.** The GSTR-3B Form, Purchase Rows Explained, and Journal Entries & BoE are always
  the whole period, because that is what is filed.

## Which documents are counted (same as the GSTR 3B Report)

A Purchase Invoice is counted when it is:

- submitted and not an opening entry;
- posted in the period;
- booked under the chosen company GSTIN;
- from a supplier whose GSTIN is not our own.

India Compliance's `IneligibleITC` gives the 17(5) and place-of-supply amounts. Journal Entries "Reversal Of ITC" /
"Reclaim of ITC Reversal" and Bills of Entry are counted as the form counts them.

The form's purchase rows are rebuilt per document:

| Row | What lands there |
|---|---|
| 3.1(d) | Reverse-charge purchase invoices |
| 4(A) | GST by the invoice's ITC Classification. Place-of-supply-restricted invoices are left out. |
| 4(B)(1) | 17(5)-ineligible lines, Bill of Entry 17(5) amounts, and "rules 42 & 43" reversal JEs |
| 4(B)(2) | Other reversal JEs |
| 4(C) | 4(A) minus 4(B) |
| 4(D)(1) | Reclaim JEs |
| 4(D)(2) | Place-of-supply-restricted invoices |
| 5 | Nil / exempt / composition lines, and Non-GST lines, split intra / inter by the supplier address state |

Every row equals the GSTR 3B Report for the same GSTIN and period. Test:
`.scratch/gstr3b-purchase/test_gstr3b_purchase.py` (rolled back).

## Segregation (the GSTR-1 B2CS Detail layout, for purchases)

**Supplier category** of each invoice, checked in this order:

1. **Reverse Charge** — the invoice is reverse charge.
2. **Import** — GST category Overseas.
3. **Composition** — GST category Registered Composition.
4. **Unregistered** — GST category Unregistered, or the invoice has no supplier GSTIN.
5. **Registered** — everything else.

**GST rate** of each line:

- the line's rate, e.g. "18%";
- or its treatment — Nil-Rated / Exempted / Non-GST;
- or "No GST" for a taxable line that carries no tax.

**Rate rows.** An invoice with lines at two rates gives one rate row per rate and appears in both rate groups. The
page notes this when it happens.

**ITC claimable** means the line counts in 4(A): the invoice has an ITC Classification, is not restricted by
place-of-supply rules, and the line is not a 17(5)-ineligible line. Other GST shows as "Not claimable".

## Tabs (and Excel sheets)

- **Summary.** Five cards:
  - Purchase Invoices;
  - Less: Debit Notes;
  - Net Taxable;
  - Total GST, split CGST / SGST / IGST and claimable / not;
  - Net ITC 4(C) to file. This card is checked against the saved GSTR 3B Report, if one exists.

  Below the cards:
  - a category × rate table with a Grand Total;
  - a Debit Notes (purchase returns) table by category × rate, with a total;
  - "Purchases outside ITC (Reconciliation Breakdown)", always shown, also in the Excel Summary sheet: the Table 5
    purchases (nil / exempt / composition, and Non-GST) and the "Not in GSTR-3B" documents by reason, each with docs,
    value and GST, plus a total.

  To fit a laptop screen, the page tables show a Cess column only when some purchase has cess. They show
  ITC Claimable / Not Claimable only when some GST is not claimable; otherwise all GST is claimable, as the Total GST
  card says. "Against Invoice" on the Debit Notes tab shows only when some debit note has one. The Excel always has
  every column.
- **GSTR-3B Form.** The whole return: 3.1, 3.1.1, 3.2 (with state names), 4 and 5, laid out and worded like the
  return. It comes from India Compliance's own `GSTR3BReport.get_data()`, run in memory (`gstr3b_form`). Nothing is
  saved.
  - The doc gets a made-up name (`gstr3b-purchase-preview-…`). `get_data()` ends with a realtime "report rebuilt"
    event for its name. Without a name, that event goes to the whole site and reloads every open GSTR 3B Report form.
  - It needs Sales Invoice read, because 3.1 and 3.2 are sales. Without it the tab is not shown.
  - If India Compliance fails, the error is shown in the tab and the rest of the page still loads.
  - Invoices with no place of supply are listed: the form leaves them out.
  - Every row opens its documents: a purchase row (3.1(d), 4, 5) on ITC & Purchases, an outward row (3.1, 3.1.1,
    3.2) on Outward Supplies, with that row picked.
  - The layout (`_form_sections`) is built once in Python and drawn by both the page and the Excel.
- **Outward Supplies 3.1 / 3.2** (needs Sales Invoice read; Excel sheet "Outward Supplies"). Every document
  behind 3.1(a), (b), (c), (e), 3.1.1(ii) and 3.2, built by `outward()` with the GSTR 3B Report's own rules
  (`set_outward_taxable_supplies`, `set_reverse_charge_supply_through_ecomm_operators`,
  `set_advances_received_or_adjusted`), so each row's total equals the form — the tab shows ✓ / ✗ per row against
  the form's figures (`outward_totals`, from the same in-memory `get_data()`). Whole period; the purchase filters
  don't apply.
  - **Which documents:** submitted Sales Invoices posted in the period, this company GSTIN, not opening, customer
    GSTIN not our own. That includes HO invoices, POS day-close invoices, Credit Notes (minus) and Debit Notes.
  - **Which row:** each line by its GST Treatment — Taxable → 3.1(a), Zero-Rated → 3.1(b), Nil-Rated / Exempted →
    3.1(c), Non-GST → 3.1(e). A reverse-charge invoice gives taxable value only; with an e-commerce GSTIN its taxable
    lines are 3.1.1(ii), not 3.1(a). Taxable inter-State lines to Unregistered / Composition / UIN customers are also
    3.2 (marked "+3.2"). 3.1(b) carries IGST / cess only, 3.1(c) / (e) taxable value only, as the form.
  - **Advances:** one row per Payment Entry — advance received (GSTR-1 11A, plus) and advance adjusted (11B, minus),
    from India Compliance's own `GSTR11A11BData` queries; intra-State tax split half CGST / half SGST.
  - **One row per document × GST treatment × rate** (an invoice at 5% and 18% gives two rows; Invoice Value is
    counted once, 〃 on the second row). Lines, HSN codes and quantity are summed per row.
  - **Page, written for a non-accountant:** a short "where each amount comes from" box, then three numbered steps
    with plain row names ("3.1(a) Sales with GST", "3.1(c) Sales with no GST (nil rated / exempt)", "3.2 Other-state
    sales to customers without GSTIN (already inside 3.1(a))") and a one-line hint under each. Step 3's table scrolls
    in its own box with the light-blue header and the Total row fixed; cells stay on one line (long customer names cut,
    full name on hover); the amount columns come right after Customer, the details after them.
  - **Steps:** (1) the rows of the form with "Same as the return?" ✓ / ✗; (2) "What each amount is made of" (by document type: Invoice, POS
    Day-Close, Credit Note, Debit Note, advances); (3) every invoice, with filters — GSTR-3B row, document type,
    GST category, GST rate, intra / inter, place of supply, source (POS profile / Head Office / Advance),
    e-Invoice (IRN or not), from / to date, customer, and a search (invoice, GSTIN, against, HSN, IRN). Totals
    follow the filters. Over 3,000 rows only the first 3,000 are drawn (totals still cover all).
  - **Excel:** the row summary (with the form's taxable value and "Same as the return?" Yes / No — check), then
    every document with Excel column filters.
- **ITC & Purchases — Table 4 / 5** (Excel sheet "ITC Table 4 & 5"). Every document behind 3.1(d), 4(A)(1)–(5),
  4(B), 4(D) and 5, laid out like Outward Supplies (info box, three numbered steps, sticky table). Whole period; the
  purchase filters don't apply.
  - **Rows:** `itc_rows()` — one row per document × GSTR-3B row, straight from each invoice's `sections` (the same
    amounts `summarise()` adds up), plus the ITC reversal / reclaim Journal Entries and Bills of Entry. So a bill in
    both 4(A)(5) and 5 shows once in each. Debit notes are minus. 4(C) has no documents of its own: it is 4(A) − 4(B).
  - **Check:** step 1 shows each row's totals from `summary` and "Same as the return?" against `inward_totals`
    (`_inward_figures` of the in-memory `get_data()`, the same reader the saved-form comparison uses).
  - **Value column:** taxable value for 3.1(d), same-state + other-state value for 5 (the form's only value
    columns); blank for Table 4, which is tax only.
  - **Steps:** (1) the rows with ✓ / ✗ and "See bills ↓"; (2) what each row is made of — by document type
    (Invoice, Debit Note, Journal Entry, Bill of Entry) and supplier category; (3) every document, with filters —
    GSTR-3B row, document type, supplier category, GST category, ITC Classification, tax (IGST / CGST+SGST / none),
    from / to date, supplier, and a search (document, supplier bill no, GSTIN, against).
  - **Excel:** the row summary with "Same as the return?", then every document (with same-state / other-state value,
    bill no / date, ITC Classification) and a Total row.
- **One tab per category × rate** (e.g. "Reg 18%"). Each lists its invoices and debit notes, then the rows
  Invoices, Less: Debit Notes, and Net.
- **Debit Notes.** Every purchase return with its Against Invoice (blank for a stand-alone debit note), grouped by
  category × rate. Each group ends in a red subtotal, then a grand total. Amounts in brackets are minus.
- **All Invoices.** Search box and a "GSTR-3B Row" picker.
- **Items.** Every line, with HSN, rate, GST and expense account.
- **Purchase Rows Explained.** Each purchase row of the form in plain words, with its document count. It is
  checked against the saved form. "Differs" means the saved form is older than the books: save it again.
- **Check Before Filing.** Listed, never changed. Errors first, then warnings.
  - **Errors:**
    - GST charged by an unregistered supplier;
    - supplier GSTIN missing;
    - supplier GSTIN invalid;
    - IGST on an in-state purchase;
    - CGST + SGST on an out-of-state purchase.
  - **Warnings:**
    - a taxable line with no GST from a registered supplier;
    - bill no or bill date missing;
    - ITC Classification blank, so the invoice's GST is not in 4(A);
    - place of supply missing;
    - the same supplier bill no on another invoice.
- **Journal Entries & BoE.** ITC reversals and reclaims, and imports.
- **Not in GSTR-3B.** Submitted invoices of the period that the form leaves out, and why:
  - opening entry;
  - company GSTIN blank, or booked under another GSTIN;
  - supplier GSTIN is our own;
  - ITC Classification blank.

  In the Excel this sheet is grouped by reason, with subtotals.

**About the Excel.**

- The sheets follow the tabs, with the letter head on top (`export_letter_head`).
- Amounts are real numbers, shown as ₹. Minus amounts show in red brackets.
- Each sheet has frozen headers, landscape fit-to-width, and coloured subtotal rows. Total labels are merged so they
  read in one line.
- The file is named `GSTR3B_Purchase_<period>_<year>_<gstin>.xlsx`.

**Not covered here.** Whether each supplier has filed the bill is matched against GSTR-2B in India Compliance's
Purchase Reconciliation Tool.
