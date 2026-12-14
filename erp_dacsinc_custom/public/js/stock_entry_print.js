// Stock Entry → one-click print of a Material Transfer in the "Material Transfer DAC" format.
//
// "Material Transfer DAC" is a custom Stock Entry print format (a transfer challan). Without a shortcut a
// user has to open Print and switch the format by hand every time. This adds a "Material Transfer Challan"
// button on a SUBMITTED Material Transfer that opens that exact format in a new tab, ready to print.
frappe.ui.form.on("Stock Entry", {
	refresh(frm) {
		// A draft has no final challan to print; and the format only fits a Material Transfer.
		const type = frm.doc.stock_entry_type || frm.doc.purpose;
		if (frm.doc.docstatus !== 1 || type !== "Material Transfer") return;

		frm.add_custom_button(__("Material Transfer Challan"), () => {
			const qs = new URLSearchParams({
				doctype: "Stock Entry",
				name: frm.doc.name,
				format: "Material Transfer DAC",
				no_letterhead: 0,
			}).toString();
			window.open(`/printview?${qs}`, "_blank");
		});
	},
});
