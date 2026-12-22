// GSTR 3B Report › "Purchase Detail": View (the GSTR-3B Purchase Detail page for this report's company, GSTIN,
// year and month / quarter) and Export Excel. Added next to India Compliance's own buttons, which are left as
// they are (docs/gstr3b-purchase.md).

frappe.ui.form.on("GSTR 3B Report", {
	refresh(frm) {
		if (frm.is_new()) return;
		if (!["System Manager", "Accounts Manager", "Admin"].some((r) => frappe.user.has_role(r))) return;

		const args = () => ({
			company: frm.doc.company, company_gstin: frm.doc.company_gstin,
			year: frm.doc.year, month_or_quarter: frm.doc.month_or_quarter,
		});
		const group = __("Purchase Detail");

		frm.add_custom_button(__("View"), () => {
			window.open("/app/gstr-3b-purchase?" + new URLSearchParams(args()).toString(), "_blank");
		}, group);

		frm.add_custom_button(__("Export Excel"), () => {
			frappe.call({
				method: "erp_dacsinc_custom.gstr3b_purchase.get_purchase_detail_excel",
				args: args(),
				freeze: true,
				freeze_message: __("Building Excel…"),
				callback: (r) => {
					if (!(r.message && r.message.b64)) return;
					const bytes = Uint8Array.from(atob(r.message.b64), (c) => c.charCodeAt(0));
					const href = URL.createObjectURL(new Blob([bytes], {
						type: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
					}));
					const a = document.createElement("a");
					a.href = href; a.download = r.message.filename;
					document.body.appendChild(a); a.click();
					document.body.removeChild(a); URL.revokeObjectURL(href);
				},
			});
		}, group);
	},
});
