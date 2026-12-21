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
		// Preview first: the mail exactly as it will go; it is sent only from the preview's Send button.
		frappe.call({
			method: "erp_dacsinc_custom.embroidery_report.preview",
			freeze: true,
			freeze_message: __("Building preview…"),
		}).then((r) => {
			const m = r.message || {};
			const d = new frappe.ui.Dialog({
				title: __("Preview — Daily Embroidery Pending Email"),
				size: "extra-large",
				fields: [{ fieldtype: "HTML", fieldname: "mail" }],
				primary_action_label: __("Send"),
				primary_action() {
					if (!m.recipients) {
						frappe.msgprint(__("Add at least one email ID under Send To and save first."));
						return;
					}
					frappe.call({
						method: "erp_dacsinc_custom.embroidery_report.send_now",
						freeze: true,
						freeze_message: __("Sending…"),
					}).then((res) => {
						d.hide();
						frappe.show_alert({ message: __("Sent to {0} email ID(s)", [res.message]), indicator: "green" });
					});
				},
			});
			d.set_secondary_action_label(__("Close"));
			d.set_secondary_action(() => d.hide());
			const $w = d.fields_dict.mail.$wrapper;
			$w.html(`<div style="margin-bottom:10px;line-height:1.7;">
				<div><b>${__("To")}:</b> ${frappe.utils.escape_html(m.recipients || __("(no email ID saved under Send To)"))}</div>
				<div><b>${__("Subject")}:</b> ${frappe.utils.escape_html(m.subject || "")}</div>
				<div class="text-muted small">${__("Attachment: Excel with every pending line.")}</div></div>
				<iframe style="width:100%;height:65vh;border:1px solid var(--border-color);border-radius:8px;background:#fff;"></iframe>`);
			// in an iframe so the desk's styles don't change how the mail looks
			$w.find("iframe")[0].srcdoc = m.html || "";
			d.show();
		});
	},
});
