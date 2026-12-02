"""POS UPI / Card clearing accounts (user, 02-12-2026).

UPI and Card POS receipts don't reach the bank per sale — they settle in bulk at day/month end
and the accounts team passes the journal entry — so their POS Modes of Payment must post to a
clearing account, not the main bank account (092484600001445 - YES BANK - IND), which was set as
their default by mistake. Holding UPI/Card in a clearing account keeps the bank ledger matching
the actual bank statement; the JE moves each channel's balance to the bank when the settlement lands.

The account names carry the bank's number (01445, from 092484600001445 - YES BANK) at the end so
staff can see at a glance which bank the clearing belongs to.

What this does (idempotent, safe to re-run; posted amounts are never changed — a rename carries its
own GL history with it):
  - Renames the existing 'Phonepay Clearing 1445 - IND' (Bank) -> 'PhonePe Wallet 01445 - IND' and
    points every UPI Mode of Payment (UPI, and the per-store UPI - <store>) at it.
  - Creates 'Card Wallet 01445 - IND' (Bank, under Bank Accounts) and points every Card Payment mode
    at it.
  - NEFT / Cheque (real, immediate bank credits) and all Cash modes are left exactly as they are.

One shared clearing account per channel (all stores share the UPI account and the Card account), so
the accounts team clears each with one JE per settlement.
"""
import frappe

COMPANY = "Dac's Inc"
PARENT_GROUP = "Bank Accounts - IND"

PHONEPE_WALLET = "PhonePe Wallet 01445 - IND"
PHONEPE_WALLET_NAME = "PhonePe Wallet 01445"
# names the UPI clearing may already carry — the original pre-patch account, and the intermediate
# name an earlier version of this patch used; checked so a re-run converges on the final name.
PHONEPE_PRIOR = ["PhonePe Wallet - IND", "Phonepay Clearing 1445 - IND"]

CARD_WALLET = "Card Wallet 01445 - IND"
CARD_WALLET_NAME = "Card Wallet 01445"
CARD_PRIOR = ["Card Wallet - IND"]

# Mode name prefix -> the clearing account it should post to.
CHANNELS = [("UPI", PHONEPE_WALLET), ("Card Payment", CARD_WALLET)]

STAMP = ("Set by the POS UPI/Card clearing patch on 02-12-2026 (dev@360ithub.com): UPI/Card settle "
         "in bulk at day/month end; the accounts team clears this to the bank by journal entry.")


def execute():
    phonepe = _ensure_clearing_account(PHONEPE_WALLET, PHONEPE_WALLET_NAME, PHONEPE_PRIOR)
    card = _ensure_clearing_account(CARD_WALLET, CARD_WALLET_NAME, CARD_PRIOR)
    targets = {"UPI": phonepe, "Card Payment": card}
    for prefix, _default in CHANNELS:
        for mode in _modes_for(prefix):
            _point_mode_account(mode, targets[prefix])


def _ensure_clearing_account(final_name, final_account_name, prior_names):
    """Return the clearing account at its final name: already there, or renamed from a prior name
    (rename_doc carries GL history and relinks everything that pointed at it), or created fresh."""
    if frappe.db.exists("Account", final_name):
        return final_name
    for old in prior_names:
        if frappe.db.exists("Account", old):
            frappe.rename_doc("Account", old, final_name, force=True)
            frappe.db.set_value("Account", final_name, "account_name", final_account_name)
            _comment("Account", final_name, f"Renamed from '{old}'. {STAMP}")
            return final_name
    acc = frappe.get_doc({
        "doctype": "Account",
        "account_name": final_account_name,
        "parent_account": PARENT_GROUP,
        "account_type": "Bank",
        "is_group": 0,
        "company": COMPANY,
    }).insert(ignore_permissions=True)
    _comment("Account", acc.name, f"Created as a POS clearing account. {STAMP}")
    return acc.name


def _modes_for(prefix):
    """Every Mode of Payment named exactly `prefix` or `prefix - <store>` — robust to new stores."""
    out = []
    for name in frappe.get_all("Mode of Payment", filters={"name": ["like", f"{prefix}%"]}, pluck="name"):
        if name == prefix or name.startswith(prefix + " -"):
            out.append(name)
    return out


def _point_mode_account(mode, account):
    doc = frappe.get_doc("Mode of Payment", mode)
    row = next((a for a in doc.accounts if a.company == COMPANY), None)
    current = row.default_account if row else None
    if current == account:
        return
    if row:
        row.default_account = account
    else:
        doc.append("accounts", {"company": COMPANY, "default_account": account})
    doc.save(ignore_permissions=True)
    _comment("Mode of Payment", mode,
             f"POS default account set to {account} (was {current or 'unset'}). {STAMP}")


def _comment(doctype, name, text):
    frappe.get_doc({
        "doctype": "Comment", "comment_type": "Comment",
        "reference_doctype": doctype, "reference_name": name, "content": text,
    }).insert(ignore_permissions=True)
