# Debtors and Creditors Outstanding (report)

`/app/query-report/Debtors and Creditors Outstanding`: what is pending with each supplier or customer on a date, in
a **Closing Dr** or a **Closing Cr** column. It is the layout of the client's old "Sundry Creditors" list
(Account Name, Closing Dr, Closing Cr). Code: `report/debtors_and_creditors_outstanding/`.

## What the amounts are

- The balance comes from the ledger (GL Entry) on Receivable / Payable accounts: every entry of the party **up to
  the To date**, so invoices, notes, payments, advances and journals are all in. It is one net amount per party.
- The **From date doesn't change the closing balance**. It only splits it into opening and period entries when
  *Show Opening and Period Entries* is ticked.
- Opening entries (`is_opening`, the go-live balances of 31-10-2026) always count as opening, even inside the range.
- Parties with nothing pending are left out (with the entries shown, those that moved are listed).
- Supplier: Cr = to pay, Dr = advance / to get back. Customer: Dr = to receive, Cr = advance / to give back.
- With every party listed, the line above the table compares the list with the Creditors / Debtors account. Red
  means the account has entries without that kind of party.
- POS bills are not in the ledger until their POS Closing, so an unpaid one is not here before that.

## Filters

Date Range, Party Type, then that type's own Group and party (several; the group narrows the list), Balance
(All / Dr only / Cr only). Choosing the top group means every party, including those without a group.
Clicking a closing amount opens the party's General Ledger for the same dates.

## Access

System Manager, Admin and the accounts roles, checked in the code too (`ALLOWED_ROLES`), because the access sheet
adds roles to reports by document type.

## Checked against

The client's list of 31-10-2026 (155 suppliers, Dr 86,61,605.66, Cr 4,89,86,420.75: every amount equal) and ERPNext's
Trial Balance for Party.
