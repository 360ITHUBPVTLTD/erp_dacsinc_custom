# Chart of accounts — corrections and rules

The company's chart came over from Tally with ledgers in the wrong groups, duplicates and vendor
names as expense ledgers. `patches/correct_chart_of_accounts.py` (in `patches.txt`, runs once on
migrate, idempotent; `execute(dry_run=1)` reports only) corrects it:

| Change | Accounts |
|---|---|
| Moved to **Tax Assets**, type Tax (claimed back, so an asset) | TDS Receivable, TCS Receivable A/c |
| Moved to **Loans and Advances (Assets)** (an advance is owed back, not an expense) | Salary Advance, Travelling Advance |
| Moved to **Loans (Liabilities)**, type Bank | Yes bank - 1445 - Bank O/D |
| Account Type **Tax** | TDS Payable, TDS on Contract / Commission / Interest / Labour / Professional / Purchases / Rent, TCS On Sales, TCS Payable A/c |
| Company **default bank** → `092484600001445 - YES BANK` (was the generic "Bank Account") | Company |
| POS Profile "Account for Change Amount" no longer the generic "Bank Account" (blank = company cash account) | JP Nagar |
| **Disabled, only when unused** (no GL Entry, no Link-to-Account field anywhere points at it) | duplicates (Bank Charges A/c, Round Off Account, jobwork expenses, Annual Subriciption, Misc Expenses, Sundry Exp, Expenses A/c, Telephone Charges, Travel Expenses, Computer Stationery & Printing / & Peripherals, Vehicle Maintainence, Car Maintainence, Office Maintenance Expenses, Commission on Sales, Business Promotion A/c, TDS, TDS on Labour Charges), EMI on Car, pre-GST (Entry Tax, Vat Audit Fees, TIN Regn (Deposit)), vendor-named ledgers (Pragathi Advertisers, Manibhadra Stationery World, Sravanya Foods, Textile Mirror, Creatives Geekz, East Exxim Agencies Ltd, Provab Techno Soft Pvt Ltd, RATHANAMMA, S.Square Solutions, K & N Associates, Service Invoice (Bhandari Ventures), SERVICE INVOICE (D.M& CO), Phone Pay / Phonepe Private Limited) |

An account still in use is kept and listed ("KEEP … in use"); the run's list goes to the Error Log
("Chart of accounts corrections"). Posted amounts never change — only groups, types and the
disabled flag.

## Rules from here

- **One ledger per kind of expense.** Kept: Bank Charges, Rounded Off, Job Work Charges, Annual
  Subscription, Miscellaneous Expenses, Telephone Expenses, Travelling Exp, Print and Stationery,
  Vehicle Repairs & Maintenance, Repairs & Maintainence, Commission Paid, Marketing Expenses.
- **Vendors are Suppliers**, never ledgers; their bills go to an expense by nature. The vendors
  above have no Supplier record yet — create them before their next bill.
- **TDS by section:** TDS on Contract (194C, jobbers), TDS on Professional (194J), TDS on Rent
  (194I), TDS on Commission (194H), TDS on Purchases (194Q); TDS Payable for anything else.
  Customers' TDS → TDS Receivable (asset). The Receive / Pay prompt follows this
  (`dashboard_payment._supplier_tds_account`) and refuses non-TDS / non-expense ledgers.
- **EMI**: principal to the loan (HDFC Car Loan), interest to Interest on Emi (Car Loan).
- **Job work (stitching) received but not billed** — a liability under Stock Liabilities, the job-work
  twin of Stock Received But Not Billed. **On live it is ERPNext's own "Service Received But Not Billed
  - IND"**, already set on Stitching Charges there; `patches/job_work_received_not_billed.py` creates
  "Job Work Received But Not Billed" only where the service item has no expense account (the local copy).
  Below, "Job Work Received But Not Billed" stands for whichever it is. It is the expense account of the
  job-work service item (Stitching Charges › Item Defaults),
  so ERPNext's Subcontracting Receipt credits the stitching it adds to the finished goods' stock value
  there, and the jobber's Purchase Invoice debits it:

  | Document | Dr | Cr |
  |---|---|---|
  | Send raw material to the jobber (Stock Entry) | — (VV Puram and Jobbers Warehouse are both Stock In Hand) | — |
  | Subcontracting Receipt (5 shirts: RM 643.75 + stitching 1,165) | Stock In Hand 1,808.75 | Stock In Hand 643.75 (RM used) · Job Work Received But Not Billed 1,165 |
  | Service Purchase Receipt (Stitching Charges) | — (a service: no stock, no warehouse) | — |
  | Jobber's Purchase Invoice | Job Work Received But Not Billed 1,165 · Input GST | Creditors |

  Its balance is job work received and not yet billed by the jobber — check it against Purchase
  Flow › To Bill. Before this, the service item had no expense account and both sides went to Cost of
  Goods Sold: profit looked higher and the amount owed to the jobber showed nowhere until the bill.
  Receipts made before keep COGS on their lines and their bills debit COGS, so they net to zero.
  `job_work.match_subcontracting_receipt_account` (Purchase Receipt before_validate) gives a service
  Purchase Receipt made from a Subcontracting Receipt the account that receipt actually credited —
  ERPNext copies it from the PO line, which on an older PO is COGS — so the bill always clears what the
  receipt booked. `job_work.clear_service_line_warehouse` (Purchase Receipt validate, after ERPNext's
  own fill-in) clears the warehouse on non-stock, non-asset lines — ERPNext fills it from the PO line /
  item default and then reported every such line as "No accounting entries for the following
  warehouses: VV Puram - IND". A new job-work service item needs the same expense account.

## POS collections: UPI / Card go to a clearing account, not the bank

UPI and Card POS receipts do **not** reach the bank per sale — the acquirer / UPI app settles them
in bulk at day or month end, and the accounts team passes the journal entry that moves the batch to
the bank. So their POS Modes of Payment post to a **clearing account** (Bank type, under Bank
Accounts), never the main bank `092484600001445 - YES BANK - IND`; that keeps the bank ledger equal
to the bank statement, with the money in transit sitting visibly in the clearing account until it lands.

- **UPI** (every store) → **`PhonePe Wallet 01445 - IND`** — the old `Phonepay Clearing 1445 - IND`, renamed.
- **Card Payment** (every store) → **`Card Wallet 01445 - IND`** — created for this.
- **NEFT / Cheque** stay on the main bank (they are a direct, immediate bank credit); **Cash** modes
  keep their cash accounts (store cash / Cash - HO).

One shared clearing account per channel (all stores), so one JE per channel clears each settlement.
Set up by `patches/pos_upi_card_clearing_accounts.py` (idempotent; dated audit comment on every account
and Mode of Payment it touches). This **supersedes** the earlier "card/UPI stay on Yes Bank" choice from
the store-cash-accounts work — only cash was split by store then; UPI/Card clearing is this change.

## Not changed (needs the CA)

VAT Refund 06-07 &09-10 (asset if still receivable, else written off); "Bank Account" (has a
posting, so kept enabled — no longer the default); staff loan ledgers per person; supplier
"advance / deposit" ledgers; whether "Yes bank - 1445 - Bank O/D" is the same bank account as
"092484600001445 - YES BANK"; the opening-balance problems (opening stock against Stock Adjustment,
fixed assets without cost, no opening balances).
