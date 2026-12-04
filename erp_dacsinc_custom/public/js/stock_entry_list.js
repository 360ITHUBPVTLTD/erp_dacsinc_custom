// Stock Entry list: no "Add Stock Entry" button for:
//  - a Merchandiser User (docs/merchandiser-purchase.md) or an Operations Manager kept to jobber
//    transfers (docs/operations-manager.md) — they only make jobber transfers from the SO / Order Flow;
//  - a POS cashier (POS User role, admins excluded) — they never create stock entries. POS Store Manager
//    / POS Admin KEEP the button: they make store transfers from this form.
// Administrator / System Manager / Super Admin / Admin always keep it. ERPNext's own list settings are kept.
(() => {
    const ADMINS = ['System Manager', 'Super Admin', 'Admin'];
    const has_admin = () => frappe.session.user === 'Administrator' || ADMINS.some((x) => (frappe.user_roles || []).includes(x));
    const is_merchandiser = () => {
        const r = frappe.user_roles || [];
        return (r.includes('Merchandiser User') && frappe.session.user !== 'Administrator'
            && !ADMINS.some((x) => r.includes(x)))
            // Operations Manager kept to jobber transfers (ops_manager.is_limited, sent at boot)
            || !!(frappe.boot.dacs_ops_limited || {})['Stock Entry'];
    };
    // A POS cashier: holds POS User but NOT POS Store Manager / POS Admin (who make transfers), not an admin.
    const is_pos_cashier = () => {
        const r = frappe.user_roles || [];
        return r.includes('POS User') && !r.includes('POS Store Manager') && !r.includes('POS Admin') && !has_admin();
    };
    const settings = (frappe.listview_settings['Stock Entry'] = frappe.listview_settings['Stock Entry'] || {});
    const base_onload = settings.onload;
    settings.onload = function (listview) {
        if (base_onload) base_onload.apply(this, arguments);
        if (!is_merchandiser() && !is_pos_cashier()) return;
        listview.can_create = false;            // set_primary_action skips it, also after a selection is cleared
        listview.page.clear_primary_action();
    };
})();
