# Report view by default

Sales Invoice, Purchase Invoice, Purchase Order, Delivery Note, Purchase Receipt and Item open in Report view
(`public/js/default_report_view.js`, called from each `*_list.js`), from the search bar, links and workspace shortcuts.

- **Columns:** `COLUMNS` in that file. Each user gets them once; after that their own column choice is kept.
  After a change there raise `VERSION`: every user gets the new columns once.
- A column the user may not read is left out. Saved reports keep their own columns.
- **List view** is still in the view menu; the next time the form's list opens in Report view again.
- Phones, and users without report rights on the form, keep List view.
- Cells can't be edited in this view, so nothing changes by a double click.
- No database change: nothing in Customize Form.
- **Item:** full Item Name (opens the item), Barcode, Valuation Rate, Sales Rate, GST, Item Group, Product Category, Brand, Status
  (Enabled / Disabled) and the ID at the end.
  - Sales Rate is the selling price list's rate (Item Price), read for the lines on the screen by `item_list_rates.get_sales_rates`
    with the user's own rights. It is not a field of the Item (Standard Selling Rate there is 0), so it can't be sorted, filtered or
    exported; price lists are taken out only by the roles in [master-data-protection.md](./master-data-protection.md).
  - Valuation Rate is the Item's own field. A store login with the limited item view gets no such column.
  - Enabled and disabled items are both listed (Status column). List view keeps its Disabled = 0 start filter (`item_list.js`).
