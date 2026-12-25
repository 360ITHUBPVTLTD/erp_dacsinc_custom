# Payment entered twice

`payment_duplicate.py`, hooked on Payment Entry (`validate`, `before_submit`), so it covers every screen that submits one: the
form, the Bank Reconciliation Tool, Order Flow, Group Outstanding and Bulk Payment.

Submitted entries of the same company and direction (Receive / Pay) with the same reference number are compared. Spaces,
dashes, zeros in front and upper / lower case are ignored (Excel drops the zeros), `1.12E+11` is no reference; references under 6 characters or without a digit are left alone.

| Case | On submit |
|---|---|
| Bank line there, all entries together within its amount (₹1 tolerance) | allowed (part entries) |
| Bank line there, together more than its amount | **blocked** |
| No bank line yet, same party and same amount | **blocked** |
| No bank line yet, other amount or party | allowed, notice when the draft is saved |
| Reference is in a submitted Journal Entry | allowed, notice when the draft is saved |

- The bank amount is the total of the Bank Transactions with that reference in that direction; a line uploaded twice counts once.
- References under 10 characters (cheque numbers) are compared within one party only: two parties can have the same number.
- The entries of one Bulk Payment share its reference on purpose: no notice among them.
- Saving a draft is never blocked. Internal Transfers and Journal Entries are not checked.
- **Red Flags › Payment entered twice** uses the same rule, plus same party, day and amount. Parts within the bank amount are left out.
