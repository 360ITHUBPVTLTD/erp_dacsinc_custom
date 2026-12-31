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
		// Printing › forms that can be a draft
		frm.set_query("document_type", "draft_print_block", () => ({ filters: { is_submittable: 1, istable: 0 } }));
	},
	// Daily Embroidery Pending Email › Send Now (docs/embroidery-pending-report.md)
	ewo_report_send_now(frm) {
		dacs_report_preview(frm, "erp_dacsinc_custom.embroidery_report", __("Daily Embroidery Pending Email"));
	},
	// Daily Jobber Report Email › Send Now (docs/jobber-report.md)
	jobber_report_send_now(frm) {
		dacs_report_preview(frm, "erp_dacsinc_custom.jobber_report", __("Daily Jobber Report Email"));
	},
	// Weekly emails › Send Now (docs/report-emails.md)
	ewo_weekly_send_now(frm) {
		dacs_report_preview(frm, "erp_dacsinc_custom.weekly_report", __("Weekly Embroidery Report Email"), { report: "embroidery" });
	},
	jobber_weekly_send_now(frm) {
		dacs_report_preview(frm, "erp_dacsinc_custom.weekly_report", __("Weekly Jobber Report Email"), { report: "jobber" });
	},
});

// Send Now on a report email: preview first — the mail exactly as it will go (To, Subject, body in an iframe so the
// desk's styles don't change it); it is sent only from the preview's Send button. `module` has preview() / send_now().
function dacs_report_preview(frm, module, title, args = {}) {
	if (frm.is_dirty()) {
		frappe.msgprint(__("Save first, then Send Now."));
		return;
	}
	frappe.call({ method: `${module}.preview`, args, freeze: true, freeze_message: __("Building preview…") }).then((r) => {
		const m = r.message || {};
		const d = new frappe.ui.Dialog({
			title: __("Preview — {0}", [title]),
			size: "extra-large",
			fields: [{ fieldtype: "HTML", fieldname: "mail" }],
			primary_action_label: __("Send"),
			primary_action() {
				if (!m.recipients) {
					frappe.msgprint(__("Add at least one email ID under Send To and save first."));
					return;
				}
				frappe.call({ method: `${module}.send_now`, args, freeze: true, freeze_message: __("Sending…") }).then((res) => {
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
			<div class="text-muted small">${__("Attachment: Excel with every line.")}</div></div>
			<iframe style="width:100%;height:65vh;border:1px solid var(--border-color);border-radius:8px;background:#fff;"></iframe>`);
		$w.find("iframe")[0].srcdoc = m.html || "";
		d.show();
	});
}
