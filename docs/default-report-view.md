# Report view by default

Sales Invoice, Purchase Invoice, Purchase Order, Delivery Note, Purchase Receipt and Item open in Report view
(`public/js/default_report_view.js`, called from each `*_list.js`), from the search bar, links and workspace shortcuts.

- **Columns:** `COLUMNS` in that file. Each user gets them once; after that their own column choice is kept.
  After a change there raise `version`: every user of that form gets the new columns once.
- A column the user may not read is left out. Saved reports keep their own columns.
- **List view** is still in the view menu; the next time the form's list opens in Report view again.
- Phones, and users without report rights on the form, keep List view.
- Cells can't be edited in this view, so nothing changes by a double click.
- No database change: nothing in Customize Form.
- **Item:** full Item Name (opens the item), Barcode, Valuation Rate, Sales Rate, POS Rate, GST, Item Group, Product Category, Brand, Status
  (Enabled / Disabled) and the ID at the end.
  - Sales Rate is the selling price list's rate (Selling Settings, Standard Selling); POS Rate is the stores' *POS Price* list, the
    same price without GST. Both are read from Item Price for the lines on the screen by `item_list_rates.get_rates` with the user's
    own rights. They are not fields of the list, so they can't be sorted, filtered or exported; price lists are taken out only by
    the roles in [master-data-protection.md](./master-data-protection.md).
  - Valuation Rate is the Item's own field. A store login with the limited item view gets no such column.
  - Enabled and disabled items are both listed (Status column). List view keeps its Disabled = 0 start filter (`item_list.js`).
