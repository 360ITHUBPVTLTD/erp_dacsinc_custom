// Copyright (c) 2025, Pankaj and contributors
// For license information, please see license.txt

frappe.ui.form.on("Admin Settings", {
	setup(frm) {
		// Customer › who may change POS Store / Industry / Merchandiser User: Access Sheet roles (and Admin) only
		frm.set_query("customer_protected_field_roles", () => ({
			query: "erp_dacsinc_custom.erp_dacsinc_custom.doctype.admin_settings.admin_settings.access_role_query",
		}));
		// POS › who approves store Material Requests: Access Sheet roles (and Admin) only
		frm.set_query("pos_request_approver_roles", () => ({
			query: "erp_dacsinc_custom.erp_dacsinc_custom.doctype.admin_settings.admin_settings.access_role_query",
		}));
	},
	// Daily Embroidery Pending Email › Send Now (docs/embroidery-pending-report.md)
	ewo_report_send_now(frm) {
		if (frm.is_dirty()) {
			frappe.msgprint(__("Save first, then Send Now."));
			return;
		}
		frappe.call({
			method: "erp_dacsinc_custom.embroidery_report.send_now",
			freeze: true,
			freeze_message: __("Sending…"),
		}).then((r) => frappe.show_alert({ message: __("Sent to {0} email ID(s)", [r.message]), indicator: "green" }));
	},
});
