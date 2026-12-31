// Print only once SUBMITTED, for the forms ticked in Admin Settings › Printing (frappe.boot.dacs_no_draft_print).
//
// The server refuses the print itself (draft_print.py); this only takes Frappe's printer icon and "Print" menu item off
// their drafts. Other forms (Quotation …) keep their draft printing: the global "Allow Print for Draft" stays on.
//
// We TOGGLE visibility (not .remove()): submitting a document in place, without a page reload, refreshes the form with
// docstatus 1 and brings the button back. Inline display via .toggle() rather than Frappe's "hide" class, because
// toolbar.refresh() does print_icon.removeClass("hide") on every saved document.
$(document).on("form-refresh", function (e, frm) {
	if (!frm || !(frappe.boot.dacs_no_draft_print || []).includes(frm.doctype)) return;
	const show = cint(frm.doc.docstatus) === 1;   // submitted → print; draft / cancelled → no print
	if (frm.toolbar && frm.toolbar.print_icon) frm.toolbar.print_icon.toggle(show);
	if (frm.page && frm.page.menu) frm.page.menu.find('[data-label="Print"]').toggle(show);
});
