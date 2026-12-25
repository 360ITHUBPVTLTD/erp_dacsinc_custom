# POS stock through Transit: the POS Stock Requests & Transfers page (`pos_transit.py`, `pos_request.py`)

Every transfer of POS store stock — store → HO, store → store, HO → store — is ERPNext's **Add to Transit** pair of
Stock Entries, made only by `pos_transit.py`: the first leaves the sender at once into **In Transit - IND**, the second
moves it to where it was sent when the receiver accepts it.

**Why not a draft waiting to be accepted:** a draft moves nothing and holds nothing. The pieces stayed in the sender's
stock, could be sold or sent again, and accepting days later failed for the whole transfer.

## The page (`/app/pos-stock`, `pos_stock.py`)

Two tabs, because one mixed list of Material Requests and Stock Entries confused people. A document is in one tab only.

| Tab | Documents | Create buttons (only what the user may do) |
|---|---|---|
| **Stock Requests** | Material Request: a store asks HO | *New Request to HO* (`create_request`: sent to HO, or kept as a draft) |
| **Stock Transfers** | Stock Entry: store → store, store → HO, HO → store, old drafts | *Send to a Store*, *Send to HO* |

- The number on a tab is what needs this user there, or, while searching, what was found there.
- Each tab has **Your turn** (this user can do the next step), **Waiting for others**, **Finished** (30 days) and the store
  filter; transfers also To a store / To HO. Each card says who → who, its steps with the one it is at, one sentence for
  what happens next, and the buttons, the next step first.
- HO's transfer for a request is a transfer: it is accepted under Stock Transfers. The request only points to it
  (*See the transfer*), and so waits for others while it is on the way.
- A mail link (`?name=`) opens the tab of the document itself.

`pos_stock.py` adds no rules: what is listed and `can` be done comes from `pos_request.get_board` and `pos_transit.board`.
The dialogs and actions (`pos_transit.js`, `pos_requests_board.js`) are shared with the POS Requests Board on the POS /
POS Admin / POS HO workspaces and the Material Request / Stock Entry forms. Documents always open in a new tab.

**Search:** every typed word must be found in the record: number (transfer, receipt, request, purchase), item code / name /
barcode, store, sender / receiver, status, note, reason; finished ones of any age too (`pos_request._search_requests`,
`pos_transit._search`). Mail and bell links (`?name=`) use it.

**Who sees what:** a store its own, an approver of Send to HO their side, the approvers of requests / Warehouse Incharge /
POS Admin every store, admins all. Two only look, without buttons (`looks_at`): Production Assistant (requests
and transfers into a store) and a POS User who isn't a POS Store Manager (their store). Anyone else, and a login whose POS counters are
all switched off, is told the page isn't for them. The Page also has its own role list (Page › pos-stock, shipped with the
app): a role picked as approver in Admin Settings › POS must be on it too.

## Steps

| Step | Who | Stock Entry (submitted at once) | Transit Status |
|---|---|---|---|
| **Send stock** | a store: from its own; POS Admin, admins: from any store or HO; Warehouse Incharge: from HO | sender → In Transit | In Transit |
| **Send to store** on a request | the request approvers (`dispatch`) | VV Puram → In Transit | In Transit |
| **Check & accept / approve** | the receiver | In Transit → destination | Received, or Short when less arrived |
| **Reject** (reason) | the receiver | none | Rejected |
| **Take back** | the sender | In Transit → sender (Rejected or Short) | Taken Back / Settled |
| **Cancel, sent by mistake** | the sender, while In Transit | the sending entry is cancelled | Cancelled |
| **Change to Online / HO (Offline)** | its approver or the sender, while In Transit | none | In Transit |

- **Send To** (`custom_send_to`): *HO (Offline)* / *Online* — both arrive in the supply warehouse, so the stock left for
  Online can't be told apart there — or *Store*, with the store in `custom_transit_to`.
- **Receiver**: for HO (Offline) / Online the roles in Admin Settings › POS › Send to HO — Approvers
  (`pos_transit_ho_roles`, `pos_transit_online_roles`; empty = admins; patches fill each
  once, only when empty: Admin, Production Manager, Warehouse Incharge, POS Admin, and for HO (Offline) also Warhouse
  Executive; `START_ROLES`). These roles also get the mails. For a store: its
  POS Store Managers, POS Admin or Warehouse Incharge. Nobody receives what they sent, except admins and, into a store,
  POS Admin / Warehouse Incharge.
- **Admins** (System Manager, Super Admin, Admin) may do every step, their own transfers included.
- **What can be sent** (`available`): from a store, on hand less what its POS bills of a shift still open already sold;
  from HO, what is free there (not held for Sales Orders, `pos_request._free_at`).
- **Short**: the rest stays in Transit until the receiver gets it (Receive the rest), or the sender finds it (Take back). There is
  no write off here: a lost piece is taken back, then corrected in the sender's stock. Quantities never exceed what is left in Transit (`_move_out`, under a row lock).
- `custom_transit_status` is computed from the submitted entries against the sending one (`compute_status`), so
  cancelling a receipt from the form puts it back. Rows link by `against_stock_entry` / `ste_detail`.
- The entries are written with ignore_permissions after these checks.
- **Every action asks first** (`erp_pos_transit.ask`): what moves, from where to where, and a button that says it. The two
  board files are `app_include_js`: raise their `?v=` in hooks.py with every change, or browsers keep the old copy.

## A store's request

- HO's sending entry carries the request in `custom_pos_request` (rows: `custom_pos_request_item`), **not** in ERPNext's
  Material Request link: ERPNext counts every submitted entry with that link as transferred, so the request would read
  complete on sending, and a take-back followed by a second sending would be refused as too much. The **receipt** carries
  the ERPNext link, so the request counts what reached the store.
- POS Request Status: In Transit while anything is in Transit for it; Partly Received when some arrived and nothing is on
  its way; what was taken back can be sent again (`_moved_by_row`, `refresh_status`).
- **POS Admin and admins raise requests too**, for the store they pick. A Material Request of theirs from the
  supply warehouse to POS stores only takes the approval path (`_is_store_request`); their Submit on it is send + approve.

## No other way in or out

`guard_entry` (Stock Entry before_validate, admins too, since a draft would bring the old problem back):
- an entry touching the Transit warehouse that this module didn't make is refused (also ERPNext's End Transit and
  Material Request › In Transit);
- a **new** Material Transfer between POS stores, or between a store and the supply warehouse, is refused and points to
  the page. Other warehouses are not affected.

The other POS guards (`enforce_se_warehouses`, `guard_pos_transfer_submit`, `guard_pos_approval`,
`guard_transfer_submit`, `mail_store_on_transfer`) step aside for `doc.flags.pos_transit`.

## Drafts made before this

They can still be finished the old way. They show as *Old draft*. **Move to Transit** (`move_drafts`) is for
whoever made the draft, the store it is sent from, and admins (`movable_drafts`); **Delete draft** is an admin's. Moving gives the same Stock Entry, submitted into Transit, keeping its number, sender and date of making. Pieces the
sender no longer has are taken off and written in a comment; a draft with nothing left stays a draft and is listed.
Everything for HO becomes HO (Offline) (Change to Online if needed). Nobody gets a mail. Nothing moves on migrate.

## Notifications (`_notify` → `_deliver`: bell + mail, after the change is saved)

- To the receivers (for a store also whoever raised the request; the Admin role when there is nobody): sent, cancelled,
  taken back.
- To the sender: received, received less than sent, rejected.
- 10 AM daily (`remind_daily`): one mail per person with what has waited 2 days or more (`LATE_DAYS`).

## Setup

`pos_transit.setup` (after_migrate): the Stock Entry fields, and one warehouse of type Transit on the supply
warehouse's stock account, saved as Admin Settings › POS › Transit Warehouse. Same account = no ledger effect on sending
and receiving.

Reject never makes a Stock Entry. If a take back is cancelled, the pieces are in Transit
again and the transfer is Rejected / Short as before.
