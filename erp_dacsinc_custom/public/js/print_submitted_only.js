// Print only once SUBMITTED — for the sales / purchase transaction documents.
//
// These seven doctypes must not be printed while still a draft (or cancelled). The custom "Print …"
// buttons on their forms are already gated to docstatus === 1 at their source; this shows Frappe's
// STANDARD print affordance — the printer action icon and the "Print" menu item — only when submitted,
// for the same seven. Deliberately SCOPED to these seven: Quotation and every other submittable doctype
// keep their draft printing (we do NOT flip the global "Allow Print for Draft" setting).
//
// We TOGGLE visibility (not .remove()): submitting a document in place — without a page reload — fires
// refresh with docstatus === 1, and this brings the button straight back. We use inline display via
// .toggle() rather than Frappe's "hide" class, because toolbar.refresh() does print_icon.removeClass(
// "hide") on every saved doc and would otherwise undo us on a draft; inline display survives that, and
// is cleared again the moment the doc is submitted.
(function () {
	const DTS = [
		"Sales Order", "Sales Invoice", "Delivery Note",
		"Purchase Order", "Purchase Invoice", "Purchase Receipt", "Payment Entry",
	];

	function toggle_standard_print(frm) {
		const show = cint(frm.doc.docstatus) === 1;   // submitted → print; draft / cancelled → no print
		if (frm.toolbar && frm.toolbar.print_icon) frm.toolbar.print_icon.toggle(show);
		if (frm.page && frm.page.menu) frm.page.menu.find('[data-label="Print"]').toggle(show);
	}

	DTS.forEach(function (dt) {
		frappe.ui.form.on(dt, { refresh: toggle_standard_print });
	});
})();
