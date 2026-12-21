// Embroidery Work Order list: "Send Pending Email" — sends today's Daily Embroidery Pending Email now, to the
// email IDs typed in the box, for testing (embroidery_report.py; Admin / System Manager only, checked on the server).
frappe.listview_settings["Embroidery Work Order"] = Object.assign(frappe.listview_settings["Embroidery Work Order"] || {}, {
	onload(listview) {
		const roles = frappe.user_roles || [];
		if (!(["Admin", "Super Admin", "System Manager"].some((x) => roles.includes(x)) || frappe.session.user === "Administrator")) return;
		listview.page.add_inner_button(__("Send Pending Email"), () => {
			frappe.call("erp_dacsinc_custom.embroidery_report.saved_recipients").then((r) => {
				const d = new frappe.ui.Dialog({
					title: __("Send Embroidery Pending Email (test)"),
					fields: [
						{ fieldname: "recipients", fieldtype: "Small Text", label: __("Send To"), reqd: 1,
						  default: r.message || frappe.session.user_email,
						  description: __("Email IDs separated by commas. Sends today's email now, with the Excel.") },
					],
					primary_action_label: __("Send"),
					primary_action(v) {
						frappe.call({
							method: "erp_dacsinc_custom.embroidery_report.send_now",
							args: { recipients: v.recipients },
							freeze: true,
							freeze_message: __("Sending…"),
						}).then((res) => {
							d.hide();
							frappe.show_alert({ message: __("Sent to {0} email ID(s)", [res.message]), indicator: "green" });
						});
					},
				});
				d.show();
			});
		});
	},
});
