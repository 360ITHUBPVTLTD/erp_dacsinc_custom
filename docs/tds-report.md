# TDS Register (`report/tds_register/`)

The report for TDS we deduct from suppliers and others, and pay to the government. It is a Script Report
(Accounts › TDS Register) for System Manager, Admin, Accounts Manager and Accounts User. POS logins
can't run it, because `pos_report_scope` lets them run only Stock / Selling reports.

## Why not ERPNext's TDS reports

ERPNext's "Tax Withholding Details" and "TDS Computation Summary" only read ledgers that are attached to a
**Tax Withholding Category**. Ours aren't attached: no supplier has a category, and TDS is booked by hand.
So both reports stop with *"No Tax Withholding Accounts found for this company"*.

## Where the rows come from

Every **GL Entry on a TDS ledger** we owe is read, so nothing is missed however the TDS was booked.
A TDS ledger is a liability account named "…TDS…", or any account attached to a Tax Withholding Category.
TDS Receivable (customers' TDS, an asset) is left out. Each GL row is then filled in from its document,
using one batch query per document type (no joins that repeat rows).

| Booked as | Entry | Deductee / amount paid or credited |
|---|---|---|
| Purchase Invoice, "Deduct" row on a TDS ledger (e.g. TDS on Contract 1% on Net Total) | Deducted; a debit note gives **Reversed** (negative) | The supplier. Base = TDS ÷ row rate, i.e. the net total without GST. A row with no rate ("Actual") uses the net total, and the rate is worked out. With ERPNext's own TDS (`apply_tds`), the base is the tax-withholding net total |
| Payment Entry, TDS deduction (the Receive / Pay prompt, `dashboard_payment._supplier_tds_account`) | Deducted | The party. Base = the bills' share settled, without GST (allocated × net ÷ grand total). The bills paid are shown |
| Journal Entry crediting a TDS ledger (rent, remuneration…) | Deducted | The entry's party. With no party, the other ledger is named (e.g. a partner's capital account) and the row is flagged **No PAN**. Base = the expense booked in the same entry; else the bills its lines reference (Reference Type = Purchase Invoice); else blank, never guessed |
| Journal Entry / Payment Entry debiting a TDS ledger with a bank / cash line | **Deposited** (the challan payment) | — |
| Any other debit | Reversed | as above |

Opening entries (the trial-balance load, `is_opening = Yes`) are part of **Opening**, never Deducted.

- **Type** (column and filter): **Invoice**, **Debit Note** (a Purchase Invoice with `is_return`), **Payment**
  (Payment Entry) or **JV** (Journal Entry).
- **Against Account**: the ledger the TDS was cut against or paid from.

  | Type | Against Account |
  |---|---|
  | Invoice / Debit Note | the bill's expense account(s), from its item lines |
  | Payment | the party's ledger (`paid_to` when paying, e.g. Creditors) |
  | JV | the entry's other lines, leaving out TDS and bank / cash (e.g. Creditors, Rent, a partner's capital account) |
  | Deposited | the bank / cash ledger the challan was paid from |

- **PAN**: from the Supplier / Customer (`pan`), or the Employee (`pan_number`). When blank, it is taken from
  characters 3–12 of the GSTIN. Missing → red **No PAN** (TDS is due at a higher rate without one).
- **Deductee type**: from the PAN's 4th character (P Individual, C Company, H HUF, F Firm / LLP…).
- **Section**, from `SECTION_BY_LEDGER` (the mapping in `docs/chart-of-accounts.md`):
  - Contract 194C, Professional 194J, Rent 194I, Commission 194H, Purchases 194Q;
  - a ledger attached to a Tax Withholding Category takes its category's section;
  - other ledgers show "—". These are Labour, Labour Charges, Interest, Remuneration and TDS Payable. Their
    section is the accountant's call; add it to `SECTION_BY_LEDGER`.

## Views and filters

- **Deductions** (default): one row per GL movement. Columns: date, Type, voucher, Entry, deductee, PAN,
  deductee type, ledger, section, Against Account, amount paid / credited, rate, TDS, deposited,
  bill no / date, bill total, remarks.
- **By Ledger**: Opening, Deducted, Reversed, Deposited, Payable for each ledger. **Payable equals the
  ledger's GL balance at To Date**, which the tests check against ERPNext's `get_balance_on`.
- **By Month**: per ledger and month: Deducted (net of reversals), Deposited, Payable at month end, and
  **Deposit Due By**. That is the 7th of the next month, or 30 April for March. The status is Overdue / Due /
  Deposited from the month-end balance.
- **By Supplier**: deductee-wise totals per ledger (amount paid / credited, TDS, rate). This is the shape of
  the 26Q deductee details.
- **Filters**:
  - Company, View.
  - Period: This / Last Month, This / Last Quarter (Apr–Jun, Jul–Sep, Oct–Dec, Jan–Mar), This / Last FY,
    Custom. It only sets From / To.
  - Type: All / Invoice / Debit Note / Payment / JV. These are the same values as the Type column, and the
    filter works in every view.
  - TDS Ledger (several), Supplier.
  - Entry: All / Deducted / Reversed / Deposited. This is for the Deductions view only. Other views ignore
    it, because its box is hidden there but its value is still sent.
  - No PAN only.
  - With Type, Entry, Supplier or No PAN only set, Opening / Payable (tiles, By Ledger, By Month's
    month-end balance and status) are left out. The opening covers the whole ledger, so set against only
    part of it the payable would be wrong. For example, opening + invoice TDS with no deposits overstates
    what is owed (`_partial`).
- **Tiles**: Opening Payable, TDS Deducted, Deposited, Payable at To Date, Deductions without PAN.
- **Totals row**: blank for Rate, Bill Total and the month-end balance, where a sum means nothing.

## Booking TDS so the report is complete

- **On the bill**: add a row in Purchase Taxes and Charges with Add / Deduct = **Deduct**, the section's
  TDS ledger, On Net Total and the rate (as on PI 1910). This gives the base, rate and bill details in one row.
- **When paying**: use the TDS box in the Pay prompt.
- **A separate Journal Entry** (e.g. rent TDS after the bill): put the supplier as party on the creditor line,
  and set Reference Type = Purchase Invoice with the bill. Without the reference, the amount paid / credited
  stays blank.

Test: bench `.scratch/tds-register/test_tds_register.py`. It makes a bill with 1% TDS, its debit note, a
no-PAN bill with an Actual-amount row, and a payment with TDS, all in a rolled-back transaction. It then
checks:
- every view, the Type and Against Account values (including November's rent, deposit and
  remuneration JVs);
- that each Type filter value returns exactly that Type's rows;
- that Opening / Payable are hidden under a partial filter;
- the GL tie-out.
