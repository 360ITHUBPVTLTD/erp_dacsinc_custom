# GRN only from a Purchase Order

A GRN (Purchase Receipt) can't be saved if any **stock item** line has no Purchase Order (user, 21-12-2026). Every
receipt is then tied to an approved PO, so stock, its cost and the supplier's bill agree. No exception, no override.

- Code: `grn_po_guard.guard_grn_without_po` (Purchase Receipt › validate, `hooks.py`). The message lists the rows and
  says to make the GRN from its PO (Purchase Order › Create › Purchase Receipt, or Order Flow); with no PO yet, create
  and approve one first.
- **Not checked:** GRN returns (PRR); non-stock lines — Freight / Packing / Insurance charges ("Add charges",
  `docs/charges.md`) and the job-work Stitching Charges service lines, which never carry a PO; a line with a
  Subcontracting Receipt reference. A GRN built from a Subcontracting Receipt already has the PO on every line, and the
  "extra FG" service rows it gets are non-stock.
- **Why not ERPNext's setting** (Buying Settings › Purchase Order Required for Purchase Receipt = Yes): the same
  setting also refuses every Purchase Invoice without a PO (rent, courier, PhonePe charges …), and it checks every line,
  so charge lines would fail too.
- Existing GRNs are not changed. When the rule came in, live had 109 of 687 submitted GRNs with a stock line without a
  PO (29 in November, 77 in December 2026).
