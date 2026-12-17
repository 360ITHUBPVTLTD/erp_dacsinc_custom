import frappe
from frappe import _
from frappe.utils import cint


def _get_approvers():
    """Return users configured in Admin Settings > si_return_approval."""
    try:
        return [
            r.user
            for r in frappe.get_all(
                "Multiselect User",
                filters={"parenttype": "Admin Settings", "parentfield": "si_return_approval"},
                fields=["user"],
            )
        ]
    except Exception:
        return []


def _is_approver(user=None):
    """Return True if the user is in Admin Settings › SI Return Approval, or is Administrator / System Manager."""
    user = user or frappe.session.user
    if user == "Administrator":
        return True
    if "System Manager" in set(frappe.get_roles(user)):
        return True
    return user in _get_approvers()


def extend_bootinfo(bootinfo):
    bootinfo.si_return_approver = _is_approver()


def set_si_return_approval_status(doc, method):
    """validate: stamp 'Pending Approval' on a draft non-POS return when approvers are configured."""
    if not (cint(doc.is_return) and not cint(doc.is_pos)):
        return
    if doc.docstatus != 0:
        return
    approvers = _get_approvers()
    if not approvers:
        return
    if not doc.custom_si_return_approval_status:
        doc.custom_si_return_approval_status = "Pending Approval"


def guard_si_return_approval(doc, method):
    """before_submit: block non-POS SI returns unless submitter is a configured approver."""
    if not (cint(doc.is_return) and not cint(doc.is_pos)):
        return
    approvers = _get_approvers()
    if not approvers:
        return  # no approvers configured — anyone with Submit perm can proceed
    if _is_approver():
        doc.custom_si_return_approval_status = "Approved"
        return
    against = f" (against {doc.return_against})" if doc.get("return_against") else ""
    customer = doc.get("customer_name") or doc.get("customer") or ""
    approver_names = frappe.db.sql("""
        SELECT COALESCE(u.full_name, mu.user) AS name
        FROM `tabMultiselect User` mu
        LEFT JOIN `tabUser` u ON u.name = mu.user
        WHERE mu.parenttype = 'Admin Settings' AND mu.parentfield = 'si_return_approval'
    """, as_list=1)
    approver_list = ", ".join(r[0] for r in approver_names) if approver_names else "—"
    frappe.throw(
        _(
            "Credit Note {0} — Customer: {1}{2} — cannot be submitted.<br>"
            "Approval required from: <b>{3}</b>"
        ).format(doc.name, customer, against, approver_list),
        frappe.PermissionError,
    )


def _pending_si_returns():
    """Non-POS SI returns in draft state awaiting approval, with their items."""
    rows = frappe.db.sql("""
        SELECT si.name, si.posting_date, si.customer, cust.customer_name,
               si.return_against, si.owner,
               IF(IFNULL(si.rounded_total, 0) = 0, si.grand_total, si.rounded_total) AS grand_total,
               si.currency,
               COALESCE(si.custom_si_return_approval_status, '') AS approval_status
        FROM `tabSales Invoice` si
        LEFT JOIN `tabCustomer` cust ON cust.name = si.customer
        WHERE si.docstatus = 0
          AND IFNULL(si.is_return, 0) = 1
          AND IFNULL(si.is_pos, 0) = 0
        ORDER BY si.posting_date DESC, si.name DESC
    """, as_dict=1)

    if not rows:
        return rows

    names = [r.name for r in rows]
    items = frappe.db.sql("""
        SELECT parent, item_code, item_name, qty, rate, amount, uom
        FROM `tabSales Invoice Item`
        WHERE parent IN %(names)s
        ORDER BY parent, idx
    """, {"names": names}, as_dict=1)

    item_map = {}
    for it in items:
        item_map.setdefault(it.parent, []).append(it)
    for r in rows:
        r["items"] = item_map.get(r.name, [])

    return rows


@frappe.whitelist()
def approve_si_return(name):
    """Approve and submit a pending non-POS Sales Invoice return."""
    if not _is_approver():
        frappe.throw(_("Not permitted to approve SI returns."), frappe.PermissionError)
    doc = frappe.get_doc("Sales Invoice", name)
    if not (cint(doc.is_return) and not cint(doc.is_pos)):
        frappe.throw(_("Not a non-POS Sales Invoice return."))
    if doc.docstatus != 0:
        frappe.throw(_("This return has already been submitted or cancelled."))
    doc.custom_si_return_approval_status = "Approved"
    doc.submit()
    return {"name": name, "status": "Approved"}
