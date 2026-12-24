# Limited item view for store logins (`pos_item_view.py`)

A store login sees an item's selling side and its own store's stock, never cost.

- **Who**: roles in Admin Settings › POS › **Limited Item View — Roles** (`pos_limited_item_roles`; a patch fills POS Store
  Manager and POS User once; empty = nobody). A second role (e.g. Sales User) does **not** lift it. POS Admin and the
  admins (`order_flow_permissions.is_admin`) are never limited.
- **No role permission is changed.** Everything asks `is_limited()` first and does nothing for anyone else.

| They see | They don't |
|---|---|
| Code, name, picture, brand, group, barcode, UOM, HSN, GST rate, POS Price | Cost, last purchase rate, buying prices, suppliers, accounts, BOM |
| Stock of their own store(s) | Stock of HO and of other stores (also not in Ask HO for stock) |
| One Details page with two cards (`item_card`) | The other tabs, dashboard, buttons, print, mail, history |

## Where it is enforced

- `before_request`: cost fields are taken out of what is asked; filtering or sorting by cost is refused, since it would
  answer "is the cost above 100?"; Item / Item Price / Bin / Stock Ledger Entry can't be printed or mailed.
- `after_request`: every JSON answer is cleaned at any depth (`COST`, `ITEM_KEEP`, `STOCK_OF`, `EMPTY`). If cleaning
  fails, the answer is refused, never sent uncleaned.
- Permission hooks: Bin and Stock Ledger Entry for their warehouses only, Item Price without buying prices.
- Reports (`pos_report_scope.py`): cost columns dropped, `REPORTS_BLOCKED` refused.
- `pos_scope.get_scope` keeps their Item / Warehouse scope even with a second role.
- `public/js/pos_item_view.js` only hides what would be empty; it is not the protection.

**When you add** a whitelisted method that returns a cost under a new key, or another warehouse's stock, add the key to
`COST` or the method to `STOCK_OF` / `EMPTY`.
