# Bank lines: loaded once, on the right side

`bank_line_guard.py`, hooked on Bank Transaction (`validate`), so it covers a statement upload, a line typed by hand and the API.
In an upload only the refused lines stay out; the import log shows why. Nobody can skip it.

| Case (same bank account) | Result |
|---|---|
| Same date, amount and reference number as a line that is there | **refused**, with a link to that line |
| Reference blank or spoiled by Excel (`1.12E+11`), same date, amount and description | **refused** |
| Same date and amount, other reference | saved: another payment |
| `NEFT / RTGS / IMPS Cr` in Withdrawal, `O/W` or cash withdrawal in Deposit | **refused** |

- Spaces, dashes and zeros in front of the reference are ignored: Excel turns `000000002150` into `2150`.
- Received and paid are compared apart: a returned NEFT has the same reference as the payment.
- Cancelled lines don't count, so a line can be entered again after it is cancelled. Drafts count.
- The side is checked only when the description is clear; returns and reversals are left alone.
- Lines there already are not touched, and matching them with payments is not checked.
- **Red Flags › Bank line on the wrong side** lists those loaded earlier. To correct one: undo its match, cancel it, enter it again.
