"""
Role-based tab visibility for the Order Flow dashboard.

One rule: a tab with no roles configured (in Admin Settings > Order Flow) is
visible to anyone who can open the page; the page can be opened by anyone who
can see at least one tab. Administrator and everyone in ADMIN_ROLES (System
Manager, Super Admin) always see every tab — that bypass is hard-coded here,
not configurable, so the dashboard can never become unadministrable.

"Empty tab = everyone" is deliberate, not just a convenient default: on first
deploy every tab field is empty, so behaviour is identical to before this
feature existed and nothing needs to be migrated. Configuring a tab only ever
narrows its audience from "everyone" down — the rollout is monotonic and each
step is independently reversible by clearing the field.

This module is the single source of truth for the tab list, referenced by
both order_flow_api.py and uniform_transfer_api.py (which is why it isn't
folded into the already large order_flow_api.py).
"""

import frappe
from frappe import _

# Ordered left-to-right exactly as the tab strip renders. The order is
# load-bearing: allowed_tabs[0] becomes the landing tab on the client.
#
# "accounts" was the original receivables/payables tab and is now labelled
# "Finance" (see OF_TAB_LABELS) — its key stays "accounts" so existing
# of_tab_accounts_roles configuration keeps applying unchanged. "billing" is
# a different tab, now labelled "Pending DN/SI" on the dashboard: Sales
# Orders that have a Delivery Note but still need to be billed (its key
# stays "billing" for the same reason — of_tab_billing_roles keeps applying
# unchanged even though the on-screen label has changed twice since).
OF_TABS = ("approval", "tracker", "picklist", "purchase", "jobwork", "stock", "billing", "accounts", "uniform", "logistics", "kit")

OF_TAB_LABELS = {
    "approval": "SO Approvals",
    "tracker": "Sales Tracker",
    "purchase": "Purchase Flow",
    "jobwork": "Job Work",
    "stock": "Stock Tracker",
    "picklist": "Pick Lists",
    "billing": "Pending DN/SI",
    "accounts": "Finance",
    "uniform": "Embroidery Transfers",
    "logistics": "Logistics",
    "kit": "Kits",
}

TAB_DOCTYPES = {
    "approval": ["Sales Order"],
    "tracker": ["Sales Order"],
    "purchase": ["Purchase Order", "Material Request"],
    "jobwork": ["Subcontracting Order", "Embroidery Work Order"],
    "stock": ["Stock Entry"],
    "picklist": ["Pick List"],
    "billing": ["Sales Invoice"],
    "accounts": ["Payment Entry", "Journal Entry", "Sales Invoice", "Purchase Invoice"],
    "uniform": ["Embroidery Work Order"],
    "logistics": ["Sales Invoice"],
    "kit": ["Stock Entry"],
}

# Roles a tab has while Admin Settings names none for it (kit_api.py, docs/kits.md): Kits is for
# Production Manager only (agreed 11-11-2026); admins always. Never "unconfigured" — an
# unconfigured tab would widen the Order Flow page to LEGACY_PAGE_ROLES (sync_order_flow_page_roles).
# The patch kits_tab_roles copies it into Admin Settings › Kits; the access sheet changes it from there.
DEFAULT_TAB_ROLES = {
    "kit": ["Production Manager"],
}


# The roles that could open the Order Flow page before this feature existed
# (order_flow.json's original static role list). Used only while at least one
# tab is still unconfigured, so that "the page opens for anyone who can see a
# tab" stays well-defined during a partial rollout — see
# sync_order_flow_page_roles().
LEGACY_PAGE_ROLES = (
    "Sales User", "Sales Manager",
    "Purchase User", "Purchase Manager",
    "Stock User", "Stock Manager",
    "System Manager",
)


def _tab_field(tab):
    return f"of_tab_{tab}_roles"


def _act_field(tab, sub=None):
    return f"of_sub_{tab}_{sub}_act_roles" if sub else f"of_tab_{tab}_act_roles"


# Sub-tabs per tab, keyed as the page's data-subtab values. Each has an optional
# role list in Admin Settings (of_sub_<tab>_<key>_roles). Empty = everyone who
# can see the main tab — same "configuring only narrows" rule as the tabs.
OF_SUBTABS = {
    "approval": ("merchandiser", "unassigned", "other", "final", "rejected"),
    "tracker": ("so", "mr", "fp", "pn"),
    "purchase": ("po", "receipt", "bill"),
    "jobwork": ("po", "receipt", "fp", "pn"),
    "accounts": ("receivables", "supplier", "jobber", "notes"),
}


def get_allowed_subtabs(user=None, allowed_tabs=None):
    """{tab: [sub-tab key, ...]} the user may see, for each visible tab that has sub-tabs.

    Admins see every sub-tab. A broken Admin Settings read falls back to
    "all sub-tabs", matching get_tab_roles()' defensive default.
    """
    user = user or frappe.session.user
    tabs = allowed_tabs if allowed_tabs is not None else get_allowed_tabs(user)
    out = {t: list(subs) for t, subs in OF_SUBTABS.items() if t in tabs}
    if is_admin(user):
        return out
    if "tracker" in out and not frappe.has_permission("Sales Order", "read", user=user):
        out["tracker"] = ["mr"]  # the only Sales Tracker sub-tab not built on Sales Orders
    try:
        settings = frappe.get_cached_doc("Admin Settings")
    except Exception:
        return out
    roles = set(frappe.get_roles(user))
    for tab, subs in out.items():
        keep = []
        for sub in subs:
            try:
                allowed = [d.role for d in (settings.get(f"of_sub_{tab}_{sub}_roles") or []) if d.role]
            except Exception:
                allowed = []
            try:
                allowed = allowed and allowed + [d.role for d in (settings.get(f"of_sub_{tab}_{sub}_act_roles") or []) if d.role]
            except Exception:
                pass
            if not allowed or roles & set(allowed):
                keep.append(sub)
        out[tab] = keep
    return out


# Roles that bypass tab configuration entirely and see all six tabs. Kept as
# a tuple (not a single name) so a future "give this person everything but
# don't make them a System Manager" role can be added in one place.
#
# "Super Admin" and "Admin" are deliberately plain desk roles, not System
# Manager — they grant full Order Flow visibility without also granting
# System Manager's much broader powers (doctype customization, user
# management, etc.). See erp_dacsinc_custom.role_permission_matrix.
ADMIN_ROLES = ("System Manager", "Super Admin", "Admin")

# Bridges the Sales Order Workflow's "Pending Final Approval" transition
# (Frappe workflow transitions are gated by a Role, never by a list of
# individual users) to the actual source of truth for who may final-approve:
# Admin Settings > Sales Order Final Approval, a per-user list. Holding any
# other role — including a broad one like a future "Merchandiser Manager" —
# must never grant this on its own; only being named in that list (or being
# an admin, via ADMIN_ROLES/System Manager on the transition itself) does.
# See sync_sales_order_final_approver_role().
SALES_ORDER_FINAL_APPROVER_ROLE = "Sales Order Final Approver"


def is_admin(user=None):
    """
    True for Administrator or anyone holding one of ADMIN_ROLES.

    Administrator implicitly holds every role Frappe knows about
    (frappe.get_roles("Administrator") returns the full role list), so this
    check must be explicit rather than inferred from any single role name —
    the same reasoning documented on is_merchandiser_user() in
    order_flow_api.py.
    """
    user = user or frappe.session.user
    if user == "Administrator":
        return True
    return bool(set(frappe.get_roles(user)) & set(ADMIN_ROLES))


def get_tab_roles():
    """
    {tab: [role, ...]} as configured in Admin Settings.

    Defensive by design: a broken or missing Admin Settings record must never
    brick the dashboard, so any failure here is treated as "every tab
    unconfigured" (i.e. unrestricted), matching the empty-tab default.
    """
    try:
        settings = frappe.get_cached_doc("Admin Settings")
    except Exception:
        frappe.log_error(title="Order Flow: could not read tab role config",
                         message=frappe.get_traceback())
        return {tab: list(DEFAULT_TAB_ROLES.get(tab, [])) for tab in OF_TABS}

    roles = {}
    for tab in OF_TABS:
        try:
            roles[tab] = [d.role for d in (settings.get(_tab_field(tab)) or []) if d.role]
        except Exception:
            roles[tab] = []
        if not roles[tab] and tab in DEFAULT_TAB_ROLES:
            roles[tab] = list(DEFAULT_TAB_ROLES[tab])
    return roles


def can_export(user=None):
    """
    Whether `user` may use the "Export to Excel" button on the dashboard tables.

    Gated by Admin Settings › of_export_roles. Empty (or unreadable, or the
    field not yet migrated) means Admins only — a deliberate conservative
    default for a button that pulls every matching row to a file. Admins always
    have it, like every other tab gate here.
    """
    if is_admin(user):
        return True
    user = user or frappe.session.user
    try:
        settings = frappe.get_cached_doc("Admin Settings")
        allowed = [d.role for d in (settings.get("of_export_roles") or []) if d.role]
    except Exception:
        return False
    if not allowed:
        return False
    return bool(set(frappe.get_roles(user)) & set(allowed))


def can_view_tab(tab, user=None, tab_roles=None):
    """
    Whether `user` (session user by default) may see `tab`.

    An explicit role list in Admin Settings is authoritative — that's the
    whole point of configuring it. A role named there is never silently
    overridden by whether it also happens to have doctype-level read access
    to that tab's underlying data (TAB_DOCTYPES) — an admin naming a role
    here is a deliberate decision, and second-guessing it made the config
    field lie: a role could be added to e.g. of_tab_billing_roles and the
    tab would still not appear, with no error or indication why. The
    TAB_DOCTYPES check only ever applies to the *unconfigured* fallback
    below, so a tab nobody has explicitly opened up still doesn't leak to a
    role with zero access to what it would display.
    """
    if is_admin(user):
        return True

    user = user or frappe.session.user
    # SO Approvals and Pending DN/SI are Sales Orders: no tab without reading them. The
    # Sales Tracker without it can only show its Material Requests sub-tab.
    if tab in ("approval", "billing", "tracker") and not frappe.has_permission("Sales Order", "read", user=user):
        if tab != "tracker" or not _sub_visible("tracker", "mr", user):
            return False
    allowed = (tab_roles or get_tab_roles()).get(tab) or []

    if allowed:
        # A role that may act from the tab also sees it (Admin Settings › Tab Actions).
        return bool(set(frappe.get_roles(user)) & (set(allowed) | set(_role_list(_act_field(tab)))))

    # Unconfigured: everyone who has doctype read access, not truly everyone.
    if tab in TAB_DOCTYPES:
        return any(frappe.has_permission(dt, "read", user=user) for dt in TAB_DOCTYPES[tab])
    return True



def is_scoped_to_own_customers(tab, user=None, tab_roles=None):
    """
    True if `user` is scoped to their own work on `tab`: they hold
    Merchandiser User and are not an admin.

    A merchandiser sees the orders of the customers assigned to them, plus
    the orders they raised themselves — never the whole company's book. The
    callers add both halves of that (`custom_merchandiser_user = me OR
    so.owner = me`); this function only answers whether to scope at all.

    This used to be narrower: any OTHER role that also granted the tab
    switched scoping off, on the reasoning that a combined operational role
    needs company-wide visibility. In practice that cancelled the scoping
    for every real merchandiser, because the roles one must hold to do the
    job (Sales User, DAC CRM, and the peer role Junior Merchandiser) all
    grant the underlying doctypes — confirmed live: the site's one
    fully-set-up merchandiser saw all 28 Sales Orders. A genuine
    operational user who must see everything gets an admin role, which is
    still exempt here.
    """
    user = user or frappe.session.user
    if is_admin(user):
        return False
    return "Merchandiser User" in set(frappe.get_roles(user))


def _sub_visible(tab, sub, user):
    view = _role_list(f"of_sub_{tab}_{sub}_roles")
    if not view:
        return True
    return bool(set(frappe.get_roles(user)) & (set(view) | set(_role_list(f"of_sub_{tab}_{sub}_act_roles"))))


def _role_list(field):
    try:
        return [d.role for d in (frappe.get_cached_doc("Admin Settings").get(field) or []) if d.role]
    except Exception:
        return []


def can_act_tab(tab, sub=None, user=None):
    """
    Whether `user` may ACT from `tab` (and `sub`-tab): use its create / submit /
    approve buttons — the sheet's "A" (can view and act), as opposed to "✓" (view).

    Admin Settings › Tab Actions / Sub-tab Actions (of_tab_<tab>_act_roles,
    of_sub_<tab>_<sub>_act_roles). A sub-tab with no list follows its tab's; a tab
    with no list lets everyone who sees it act (so a site that never configured
    actions works as before). Admins always may. Seeing the tab is required, and
    the document permissions still apply on top — this only narrows.
    """
    user = user or frappe.session.user
    if is_admin(user):
        return True
    if not can_view_tab(tab, user):
        return False
    allowed = (_role_list(_act_field(tab, sub)) if sub else []) or _role_list(_act_field(tab))
    if not allowed:
        return True
    return bool(set(frappe.get_roles(user)) & set(allowed))


def guard_act(tab, sub=None):
    """Raise PermissionError unless the session user may act from `tab` / `sub`."""
    if not can_act_tab(tab, sub):
        label = _(OF_TAB_LABELS.get(tab, tab))
        frappe.throw(_("You can view the {0} tab of Order Flow, but not act from it.").format(label),
                     frappe.PermissionError)


def get_allowed_act(user=None, allowed_tabs=None, allowed_subtabs=None):
    """{"tabs": {tab: bool}, "subtabs": {tab: [sub, ...]}} — where the user may act."""
    user = user or frappe.session.user
    tabs = allowed_tabs if allowed_tabs is not None else get_allowed_tabs(user)
    subs = allowed_subtabs if allowed_subtabs is not None else get_allowed_subtabs(user, tabs)
    return {
        "tabs": {t: can_act_tab(t, user=user) for t in tabs},
        "subtabs": {t: [s for s in keys if can_act_tab(t, s, user)] for t, keys in subs.items()},
    }


def get_allowed_tabs(user=None):
    """Tabs `user` may see, in tab-strip order."""
    tab_roles = get_tab_roles()
    return [t for t in OF_TABS if can_view_tab(t, user, tab_roles)]


def guard_tab(tab):
    """
    Raise PermissionError unless the session user may see `tab`.

    Deliberately checks ONLY tab access — not Sales Order read permission,
    which the callers already enforce separately via _guard(). Keeping the
    two independent matters for the "uniform" tab: Uniform Embroidery
    Transfer carries no Sales Order link, so a Sales-Order-read requirement
    would wrongly exclude a Stock User who has no reason to read Sales
    Orders at all.
    """
    if not can_view_tab(tab):
        frappe.throw(
            _("You are not permitted to view the {0} tab of Order Flow.").format(
                _(OF_TAB_LABELS.get(tab, tab))
            ),
            frappe.PermissionError,
        )


# Order Flow for a scoped Merchandiser User: by default only the Sales Orders they created;
# with "Show my customers' orders" on, also the orders of customers assigned to them
# (Customer › Merchandiser User), whoever created them. Kept per user (a user default),
# so every tab and every reload follows it. Their right to open other orders (Sales Order
# list, links) is not changed by this.
# On unless the user turned it off (a merchandiser's dashboard opens with their customers' orders).
# A new key: under the old one ("of_show_my_customers") off was the default, and a stored "0" from
# then would keep a user off without them ever choosing it.
MY_CUSTOMERS_KEY = "of_show_my_customers_v2"


def show_my_customers(user=None):
    return frappe.defaults.get_user_default(MY_CUSTOMERS_KEY, user or frappe.session.user) != "0"


@frappe.whitelist(methods=["POST"])
def set_show_my_customers(value):
    frappe.defaults.set_user_default(MY_CUSTOMERS_KEY, "1" if frappe.utils.cint(value) else "0")
    return {"show_my_customers": show_my_customers()}


# POS documents (POS Sales Invoices, stores' stock requests) are left out of the dashboard
# by default; "Show POS documents" brings them in. Kept per user, like the switch above.
SHOW_POS_KEY = "of_show_pos"


def show_pos_docs(user=None):
    return frappe.defaults.get_user_default(SHOW_POS_KEY, user or frappe.session.user) == "1"


@frappe.whitelist(methods=["POST"])
def set_show_pos_docs(value):
    frappe.defaults.set_user_default(SHOW_POS_KEY, "1" if frappe.utils.cint(value) else "0")
    return {"show_pos_docs": show_pos_docs()}


def _get_si_return_approver_flag(admin):
    from erp_dacsinc_custom.si_return_approval import _is_approver
    return _is_approver()


@frappe.whitelist()
def get_order_flow_permissions():
    """
    Everything the client needs to gate the tab strip and the SO Approval
    sub-tabs, in one call.

    Returns both a dense map (`tabs`) for point lookups and an ordered list
    (`allowed_tabs`) for the landing tab and the unread-badge loop — deriving
    one from the other client-side would just reintroduce the tab ordering
    as a second list in JavaScript.
    """
    roles = frappe.get_roles()
    admin = is_admin()

    tab_roles = get_tab_roles()
    tabs = {t: can_view_tab(t, tab_roles=tab_roles) for t in OF_TABS}
    allowed_tabs = [t for t in OF_TABS if tabs[t]]
    allowed_subtabs = get_allowed_subtabs(allowed_tabs=allowed_tabs)

    final_users = []
    try:
        settings = frappe.get_cached_doc("Admin Settings")
        final_users = [d.user for d in (settings.get("sales_order_final_approval") or []) if d.user]
    except Exception:
        frappe.log_error(title="Order Flow: could not read final approvers",
                         message=frappe.get_traceback())

    return {
        "user": frappe.session.user,
        "is_admin": admin,
        # Whether the "Export to Excel" button is shown on every dashboard table
        # (Admin Settings › of_export_roles; empty = admins only). The server
        # re-checks this in export_table_to_excel, so a forged client can't export.
        "can_export": can_export(),
        "is_merchandiser": "Merchandiser User" in roles,
        # scoped merchandiser: own SOs by default, "Show my customers' orders" adds their customers'
        "scoped_merchandiser": is_scoped_to_own_customers("tracker"),
        "show_my_customers": show_my_customers(),
        "show_pos_docs": show_pos_docs(),
        # False: the page skips what is built on Sales Orders (activity, filters, tracker tiles)
        "reads_sales_orders": admin or bool(frappe.has_permission("Sales Order", "read")),
        # Admins keep access so the approval workflow is never unadministrable.
        "is_final_approver": bool(admin or frappe.session.user in final_users),
        "final_approvers": final_users,
        "is_si_return_approver": _get_si_return_approver_flag(admin),
        "tabs": tabs,
        "allowed_tabs": allowed_tabs,
        # {tab: [sub-tab keys]} — the page hides every other sub-tab button.
        "allowed_subtabs": allowed_subtabs,
        # Where the user may act (create / submit / approve), not only view — the
        # sheet's "A". The page hides action buttons elsewhere; guard_act() checks
        # the same on the server.
        "act": get_allowed_act(allowed_tabs=allowed_tabs, allowed_subtabs=allowed_subtabs),
        # Single source of truth for "does this user see only their own
        # customers' orders on the Tracker tab, with no action buttons" —
        # get_sales_tracker() filters by this same function, so the client's
        # button-hiding and the server's row-scoping can never disagree.
        "tracker_scoped_to_own_customers": is_scoped_to_own_customers("tracker", tab_roles=tab_roles),
        # Same idea for SO Approvals: get_pending_approvals() gates its own
        # SQL scoping on this exact function, so the client's sub-tab
        # bucketing (Pending Approval / mine vs. Other Merchandisers'
        # Orders / everyone else's) can never disagree with what the server
        # actually sent back.
        "approval_scoped_to_own_customers": is_scoped_to_own_customers("approval", tab_roles=tab_roles),
    }


def sync_order_flow_page_roles(doc=None, method=None):
    # doc/method accepted (and ignored) so this can be wired both as an
    # Admin Settings on_update doc_event (called as (doc, method)) and as an
    # after_migrate hook (called with no arguments).
    """
    Regenerate the Custom Role that gates the Order Flow Page itself, from
    the union of the six tab configs.

    Why a Custom Role rather than editing order_flow.json's roles directly:
    order_flow.json is a "standard" Page — bench migrate re-imports it from
    disk, so any DB-side edit to its roles would be silently overwritten on
    the next migrate. A Custom Role is a plain, non-standard DocType record
    that migrate never touches, and it is exactly the mechanism Frappe core
    already provides for overriding a Page's roles (Page.is_permitted() adds
    get_custom_allowed_roles() to the static list).

    Rule: while any tab is still unconfigured, the page stays open to
    whoever could open it before this feature existed (LEGACY_PAGE_ROLES),
    unioned with whatever has been configured so far. Once every tab has an
    explicit role list, the page's audience becomes exactly the union of
    those six lists. Either way ADMIN_ROLES are always included, and the
    record is never saved empty — Page.is_permitted() treats "no roles at
    all" as "visible to everyone", so an empty Custom Role would be a
    fail-open, and a Custom Role with an empty child table is additionally
    known to hide the page from every user in the desk sidebar/awesomebar
    listing (frappe.boot.get_user_pages_or_reports excludes any page that
    HAS a Custom Role record from its "no restrictions" query, then finds no
    matching role in the empty one).
    """
    # When this runs as Admin Settings' own on_update hook, it is called
    # DURING that same save — Document.run_post_save_methods() fires
    # on_update before it clears the document cache, so a cached read here
    # would still see the pre-save values. Force a fresh read explicitly
    # rather than depend on that ordering (verified against
    # frappe/model/document.py: db write -> on_update -> clear_cache).
    frappe.clear_document_cache("Admin Settings", "Admin Settings")
    tab_roles = get_tab_roles()
    any_unconfigured = any(not roles for roles in tab_roles.values())

    page_roles = set()
    if any_unconfigured:
        page_roles.update(LEGACY_PAGE_ROLES)
    for roles in tab_roles.values():
        page_roles.update(roles)
    for tab in OF_TABS:  # roles that may act from a tab also see it
        page_roles.update(_role_list(_act_field(tab)))

    # Union with all roles that have read access to any tab's primary doctypes
    all_doctypes = []
    for dts in TAB_DOCTYPES.values():
        all_doctypes.extend(dts)
    page_roles.update(get_roles_with_read_access(all_doctypes))

    page_roles.update(ADMIN_ROLES)

    # Drop roles that no longer exist, so a renamed/deleted Role can't leave
    # a dangling Link on the Custom Role's child table.
    page_roles = {r for r in page_roles if frappe.db.exists("Role", r)}

    existing_name = frappe.db.get_value("Custom Role", {"page": "order-flow"}, "name")

    if not page_roles:
        # Cannot happen (ADMIN_ROLES are always added above) — kept as a
        # hard stop rather than ever writing an empty Custom Role.
        if existing_name:
            frappe.delete_doc("Custom Role", existing_name, ignore_permissions=True)
        frappe.db.commit()
        return

    if existing_name:
        custom_role = frappe.get_doc("Custom Role", existing_name)
        custom_role.set("roles", [])
    else:
        custom_role = frappe.new_doc("Custom Role")
        custom_role.page = "order-flow"

    for role in sorted(page_roles):
        custom_role.append("roles", {"role": role})

    custom_role.flags.ignore_permissions = True
    custom_role.save(ignore_permissions=True)
    frappe.db.commit()

    # has_role:Page and the allowed-pages list are both cached per user; a
    # targeted invalidation can't reach every affected session, and this
    # runs rarely enough (an Admin Settings save, or a migrate) that a full
    # clear is the right trade-off.
    frappe.clear_cache()


def get_sales_order_final_approvers():
    """Users listed in Admin Settings > Sales Order Final Approval."""
    try:
        settings = frappe.get_cached_doc("Admin Settings")
        return [d.user for d in (settings.get("sales_order_final_approval") or []) if d.user]
    except Exception:
        frappe.log_error(title="Order Flow: could not read final approvers",
                         message=frappe.get_traceback())
        return []


def sync_sales_order_final_approver_role(doc=None, method=None):
    # doc/method accepted (and ignored) so this can be wired both as an
    # Admin Settings on_update doc_event and as an after_migrate hook, same
    # as sync_order_flow_page_roles above.
    """
    Keep the Sales Order Final Approver role assigned to exactly the users
    listed in Admin Settings > Sales Order Final Approval — no more, no less.

    This role exists solely to satisfy the Sales Order Workflow's
    role-gated "Pending Final Approval" transition; it is never assigned by
    hand and grants nothing beyond passing that one gate (System Manager /
    Administrator can always pass it too, via a separate transition row —
    see setup_sales_order_workflow in order_flow_api.py).
    """
    if not frappe.db.exists("Role", SALES_ORDER_FINAL_APPROVER_ROLE):
        return

    frappe.clear_document_cache("Admin Settings", "Admin Settings")
    wanted = {u for u in get_sales_order_final_approvers() if frappe.db.exists("User", u)}

    has_role = set(frappe.get_all(
        "Has Role",
        filters={"role": SALES_ORDER_FINAL_APPROVER_ROLE, "parenttype": "User"},
        pluck="parent",
    ))

    changed = False
    blocked_by_role_profile = []
    for user in wanted - has_role:
        user_doc = frappe.get_doc("User", user)
        if user_doc.role_profile_name:
            # User.validate() unconditionally repopulates `roles` from the
            # Role Profile on every save (populate_role_profile_roles) — a
            # role added here would be silently wiped out by that same
            # save, not just at some later, unrelated save. Adding it to the
            # Role Profile instead would grant it to every OTHER user on
            # that profile too, which is a decision for a human to make
            # explicitly, not something this sync should do on its own.
            blocked_by_role_profile.append((user, user_doc.role_profile_name))
            continue
        user_doc.add_roles(SALES_ORDER_FINAL_APPROVER_ROLE)
        changed = True

    if blocked_by_role_profile:
        frappe.log_error(
            title="Order Flow: final approver role blocked by Role Profile",
            message="Could not grant {0} to: {1}. Each has a Role Profile "
                    "(User.roles is fully repopulated from it on every save), "
                    "so either add the role to that profile directly or remove "
                    "the user's Role Profile.".format(
                        SALES_ORDER_FINAL_APPROVER_ROLE,
                        ", ".join(f"{u} ({p})" for u, p in blocked_by_role_profile),
                    ),
        )

    for user in has_role - wanted:
        frappe.db.delete("Has Role", {
            "role": SALES_ORDER_FINAL_APPROVER_ROLE, "parent": user, "parenttype": "User",
        })
        changed = True

    if changed:
        frappe.db.commit()
        frappe.clear_cache()


def get_roles_with_read_access(doctypes):
    """
    Get all roles that have read access to at least one of the specified doctypes
    by checking both Custom DocPerm and standard DocPerm rows.
    """
    roles = set()
    for dt in doctypes:
        if not frappe.db.exists("DocType", dt):
            continue
        # Check Custom DocPerm
        custom_roles = frappe.get_all("Custom DocPerm", filters={"parent": dt, "read": 1}, pluck="role")
        roles.update(custom_roles)
        # Check standard DocPerm (stored in DocType.permissions)
        meta = frappe.get_meta(dt)
        for p in meta.permissions:
            if p.read:
                roles.add(p.role)
    return sorted(roles)


def sync_admin_settings_tab_roles():
    """
    Suggest, additively, every role that has read access to each tab's main
    doctype(s) — merged into whatever is already configured, never replacing
    it. This used to clear and rebuild each field from scratch, which
    silently deleted any role an admin had deliberately added by hand (e.g.
    Merchandiser User on of_tab_billing_roles, which has no Sales Invoice
    read access and would keep getting dropped every time this ran) — the
    exact same "admin's explicit choice must be authoritative" principle
    can_view_tab() enforces now. See docs/order-flow-dashboard.md.
    """
    settings = frappe.get_doc("Admin Settings")
    changed = False

    for tab, doctypes in TAB_DOCTYPES.items():
        fieldname = f"of_tab_{tab}_roles"
        if not settings.meta.has_field(fieldname):
            continue
        if tab in DEFAULT_TAB_ROLES:
            # Kits: its own default roles (or the access sheet), never "everyone who reads
            # Stock Entry" — that would hand it to merchandisers (docs/kits.md)
            continue

        roles = get_roles_with_read_access(doctypes)
        # Exclude system-internal roles
        roles = [r for r in roles if r not in ("Guest", "Administrator")]

        existing = {d.role for d in (settings.get(fieldname) or [])}
        for role in roles:
            if role in existing:
                continue
            settings.append(fieldname, {"role": role})
            changed = True

    if changed:
        settings.flags.ignore_permissions = True
        settings.save(ignore_permissions=True)
        frappe.db.commit()
        frappe.clear_document_cache("Admin Settings", "Admin Settings")
