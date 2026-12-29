# Report view by default

Sales Invoice, Purchase Invoice, Purchase Order, Delivery Note and Purchase Receipt open in Report view
(`public/js/default_report_view.js`, called from each `*_list.js`), from the search bar, links and workspace shortcuts.

- **Columns:** `COLUMNS` in that file. Each user gets them once; after that their own column choice is kept.
  After a change there raise `VERSION`: every user gets the new columns once.
- A column the user may not read is left out. Saved reports keep their own columns.
- **List view** is still in the view menu; the next time the form's list opens in Report view again.
- Phones, and users without report rights on the form, keep List view.
- Cells can't be edited in this view, so nothing changes by a double click.
- No database change: nothing in Customize Form.
