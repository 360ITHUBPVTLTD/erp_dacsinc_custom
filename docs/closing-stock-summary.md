# Closing Stock Summary (report)

`/app/query-report/Closing Stock Summary`: the closing quantity and amount for a period, warehouse › item group ›
item, with group and warehouse subtotals and a grand total. It is the layout the client knows from the old software
(MAXX, "Closing Stock Summary From … To …"). Code: `report/closing_stock_summary/`.

## Figures

- Quantity and value come from ERPNext's own **Stock Balance** report class (`StockBalanceReport`), so the two always
  agree. Value = the sum of the ledger entries' `stock_value_difference`, which is also what the accounts are posted
  with. **Don't use `tabBin.stock_value`**: it is wrong for an item while a value recalculation (Repost Item
  Valuation) is waiting.
- **Closing Amount = stock quantity × valuation rate**: the cost (FIFO, Stock Settings), never a selling price.
  Valuation Rate is shown as amount ÷ quantity.
- Stock Qty and Closing Amount are those at the end of the **To Date**. The **From Date** is in the title and decides
  Opening / In / Out; it doesn't change the closing figures.
- Quantity totals add pieces, pairs and metres together, as MAXX does. Only the amount total has a meaning.
- An item with no stock but a leftover value is listed, so the total equals the accounts.
- Warehouses: the default one (Stock Settings) first, then A–Z, and the jobbers' warehouse last as **With Jobbers (…)**.
  MAXX has no such location. The name shown is the Warehouse Name.

## On the screen

- Filters: From Date (default 1 April), To Date (default today), Warehouse and Item Group (several can be picked), Item,
  Item Wise / Group Wise, and **Show Opening, In and Out**. The last adds three quantity columns, and also lists items
  that moved in the period but have nothing left. An opening-stock entry counts as Opening, not In.
- A tree: warehouses and groups are open, items closed. Being a tree, it writes its own Grand Total row and has
  `add_total_row: 0` (docs/reports.md).
- Cards: Stock Qty and Closing Amount.
- Yellow notes, only when they apply (`notes`):
  - a warehouse whose Opening Stock was entered after the To Date (the stores 27-10-2026, VV Puram 31-10-2026): its
    stock is missing on that date. ERP has no movements before the opening, so April–October 2026 can't be shown;
  - POS bills not in a POS Closing yet: their stock goes out only with the closing, so it is still counted;
  - value recalculations still queued or failed;
  - items with a negative quantity or value, or a value without stock;
  - without filters, a closing amount ₹100 or more away from the Stock-type accounts' balance on the To Date.

## PDF and Excel buttons

Both show the same columns as the screen (`quantity_columns`), follow its filters, and carry the export letter head.
UOM and Valuation Rate belong to an item, so Group Wise leaves them out.

- **PDF** (`download_pdf`): A4; headings and "Page x of y" on every page. About 10,300 items = 265 pages, 20 seconds.
- **Excel** (`download_excel`): one sheet; items fold with Excel's outline buttons.
- The buttons need Print / Export on Journal Entry (the report's document type), like Frappe's own.

## Who can open it

System Manager, Admin, Accounts Manager, Accounts User, Accounts Executive, Finance Executive and Auditor, because it
shows cost values. This is checked in two places:

- the Report's roles;
- `ALLOWED_ROLES` in the Python. The access sheet adds to a report every role that can view its document type
  (`access_sync.apply_report_access`), so the Report's roles alone could be widened later. To give it to another role,
  add the role in both places.

The report's document type is **Journal Entry**, not Stock Ledger Entry, for the same reason: only accounts roles have
Report on it, while POS and merchandiser roles have it on the stock ledger. A user also needs Report on Journal Entry.
