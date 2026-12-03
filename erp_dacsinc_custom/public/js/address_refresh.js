// A small ↻ refresh icon placed next to a field, for any field whose value is FETCHED from another
// record and can go stale when that record is edited. erp_dacsinc.add_field_refresh is the common
// helper; configure a field + a fetch function and it drops the icon beside that field's label.
// Used here for the address-display fields (re-pull the address text after the Address was edited);
// reuse it for any other "depend on another field" value (contact, GSTIN, …).
frappe.provide("erp_dacsinc");

// ---- common helper -----------------------------------------------------------------------------
// Puts a clearly-visible little "↻ Refresh" pill button beside a field's label. opts: {label, title}.
erp_dacsinc.add_field_refresh = function (frm, fieldname, fetch, opts) {
	opts = opts || {};
	const label = opts.label || __("Refresh");
	const title = opts.title || label;
	const field = frm.fields_dict && frm.fields_dict[fieldname];
	if (!field || !field.$wrapper) return;
	const $label = field.$wrapper.find(".control-label").first();
	if (!$label.length || $label.find(".dacs-refresh-btn").length) return; // not twice
	const idle = "background:var(--fg-color,#fff);color:var(--primary);";
	const $btn = $(
		`<span class="dacs-refresh-btn" role="button" title="${frappe.utils.escape_html(title)}"
		 style="margin-left:8px;padding:0 8px;border:1px solid var(--primary);border-radius:12px;
		 font-size:11px;font-weight:600;line-height:1.7;display:inline-flex;align-items:center;gap:4px;
		 vertical-align:middle;cursor:pointer;${idle}">
		 <i class="fa fa-refresh"></i> ${frappe.utils.escape_html(label)}</span>`
	);
	$btn.on("mouseenter", () => $btn.attr("style", $btn.attr("style").replace(idle, "background:var(--primary);color:#fff;")));
	$btn.on("mouseleave", () => $btn.attr("style", $btn.attr("style").replace("background:var(--primary);color:#fff;", idle)));
	$btn.on("click", (e) => {
		e.stopPropagation();
		e.preventDefault();
		$btn.find("i").addClass("fa-spin");
		Promise.resolve(fetch(frm)).finally(() => $btn.find("i").removeClass("fa-spin"));
	});
	$label.append($btn);
};

// ---- addresses ---------------------------------------------------------------------------------
// address link field -> the display field it fills (sales + purchase documents)
erp_dacsinc.address_pairs = [
	["customer_address", "address_display"],
	["supplier_address", "address_display"],
	["shipping_address_name", "shipping_address"],
	["shipping_address", "shipping_address_display"],
	["company_address", "company_address_display"],
	["dispatch_address_name", "dispatch_address_display"],
];

erp_dacsinc.refresh_one_address = function (frm, link, display) {
	if (!(frm.fields_dict[link] && frm.doc[link] && frm.fields_dict[display])) return Promise.resolve();
	return frappe
		.call({
			method: "frappe.contacts.doctype.address.address.get_address_display",
			args: { address_dict: frm.doc[link] },
		})
		.then((r) => {
			const html = r && r.message;
			if (html == null || html === frm.doc[display]) {
				frappe.show_alert({ message: __("Address is already up to date"), indicator: "blue" });
				return;
			}
			frm.set_value(display, html);
			// save it straight away so the user doesn't have to
			return frm.save().then(() => {
				frappe.show_alert({ message: __("Address refreshed and saved"), indicator: "green" });
			});
		});
};

["Quotation", "Sales Order", "Delivery Note", "Sales Invoice", "Purchase Order",
	"Purchase Invoice", "Purchase Receipt"].forEach((dt) => {
	frappe.ui.form.on(dt, {
		refresh(frm) {
			if (frm.doc.docstatus !== 0) return; // drafts only — a submitted doc's address is historical
			erp_dacsinc.address_pairs.forEach(([link, display]) => {
				if (frm.fields_dict[link] && frm.fields_dict[display] && frm.doc[link]) {
					erp_dacsinc.add_field_refresh(
						frm,
						display,
						(f) => erp_dacsinc.refresh_one_address(f, link, display),
						{ label: __("Refresh"), title: __("Re-pull this address from the saved Address") }
					);
				}
			});
		},
	});
});
