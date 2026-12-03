// New-Address prompt: keep the enhanced address quick entry EXACTLY as it is (india_compliance's GSTIN
// autofill, the Link Document Type / Link Name fields, GST Category, state options — everything) and
// ONLY default the Address Title to the linked Customer / Supplier name. The user can still change it
// (e.g. add "(Person Name)"). We EXTEND the existing AddressQuickEntryForm rather than replace it, so
// nothing else about the prompt changes. The server hook (address_fields.set_title_from_party) is the
// backstop that corrects a blank / ID title on save regardless.
frappe.provide("frappe.ui.form");

(() => {
// india_compliance defines frappe.ui.form.AddressQuickEntryForm (GSTIN autofill); extend whatever is
// there so its behaviour is preserved, falling back to the plain form if the GST app is absent.
const _DacsAddressQEBase = frappe.ui.form.AddressQuickEntryForm || frappe.ui.form.QuickEntryForm;

frappe.ui.form.AddressQuickEntryForm = class AddressQuickEntryForm extends _DacsAddressQEBase {
	async render_dialog() {
		await super.render_dialog(); // build the full prompt first (GST autofill, links, everything)
		this.dacs_default_title();
	}

	dacs_default_title() {
		try {
			const dialog = this.dialog;
			if (!dialog || !dialog.fields_dict || !dialog.fields_dict.address_title) return;
			const link = this.dacs_party_link();
			if (!link) return;
			const cur = (dialog.get_value("address_title") || "").trim();
			// fill only a blank title, or one that is still just the party ID — never a typed title
			if (cur && cur !== link.link_name) return;
			const name_field = link.link_doctype === "Customer" ? "customer_name" : "supplier_name";
			frappe.db.get_value(link.link_doctype, link.link_name, name_field).then((r) => {
				const nm = r && r.message && r.message[name_field];
				const now = (dialog.get_value("address_title") || "").trim();
				if (nm && (!now || now === link.link_name)) {
					dialog.set_value("address_title", nm);
				}
			});
		} catch (e) {
			// non-fatal: the title is still corrected server-side on save
		}
	}

	dacs_party_link() {
		const ok = (dt) => dt === "Customer" || dt === "Supplier";
		const dlg = this.dialog;
		// india_compliance renders link_doctype / link_name as dialog fields
		const gv = (fn) => (dlg && dlg.fields_dict && dlg.fields_dict[fn] ? dlg.get_value(fn) : null);
		const ld = gv("link_doctype") || gv("link_document_type");
		const ln = gv("link_name");
		if (ln && ok(ld)) return { link_doctype: ld, link_name: ln };
		// fall back to the links table on the doc / dialog doc
		for (const d of [this.doc, dlg && dlg.doc]) {
			const found = ((d && d.links) || []).find((l) => ok(l.link_doctype) && l.link_name);
			if (found) return found;
		}
		return null;
	}
};
})();
