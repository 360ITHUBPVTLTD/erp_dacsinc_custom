// Limited item view for store logins (pos_item_view.py, docs/pos-item-view.md). The server already leaves out cost,
// suppliers, accounts, BOM and other warehouses' stock; this only takes the empty boxes, tabs and buttons off the Item
// form and shows the selling price and the store's own stock instead. Nothing here runs for any other user.
(function () {
	if (!frappe.boot || !frappe.boot.pos_limited_item_view) return;
	const SHOW = ["item_code", "item_name", "item_group", "brand", "description", "image", "stock_uom", "sales_uom", "uoms", "disabled",
		"gst_hsn_code", "custom_tax_rate", "custom_barcode", "barcodes", "custom_item_type", "custom_product_category", "variant_of", "attributes"];
	const esc = (v) => frappe.utils.escape_html(v == null ? "" : String(v));

	function limit(frm) {
		if (!frappe.boot.pos_limited_item_view || frm.is_new()) return;
		const breaks = ["Tab Break", "Section Break", "Column Break"];
		frm.meta.fields.forEach((f) => {
			if (!breaks.includes(f.fieldtype) && !SHOW.includes(f.fieldname)) frm.set_df_property(f.fieldname, "hidden", 1);
		});
		frm.dashboard && frm.dashboard.hide();
		frm.page.clear_inner_toolbar();
		frm.clear_custom_buttons();
		frm.page.hide_menu();
		// one plain page: only the first tab has anything for them
		const tabs = frm.layout.tabs || [];
		if (tabs.length && !tabs[0].is_active()) tabs[0].set_active();
		frm.layout.wrapper.find(".form-tabs-list").hide();
		frm.page.wrapper.find(".page-icon-group button[data-original-title='" + __("Print") + "'], .page-icon-group button:has(use[href='#icon-printer'])").hide();
		frm.page.wrapper.find(".form-links, .form-dashboard, .form-sidebar .form-assignments, .form-sidebar .form-shared, .new-timeline, .comment-box, .timeline-actions").hide();
		card(frm);
	}

	function card(frm) {
		if (frm.__pos_card === frm.doc.name && frm.layout.wrapper.find(".pos-item-card").length) return;
		frm.__pos_card = frm.doc.name;
		frappe.call({ method: "erp_dacsinc_custom.pos_item_view.item_card", args: { item_code: frm.doc.name } }).then((r) => {
			const d = r.message;
			if (!d || frm.doc.name !== frm.__pos_card) return;
			frm.layout.wrapper.find(".pos-item-card").remove();
			$(`<div class="pos-item-card" style="display:flex;flex-wrap:wrap;gap:12px;margin:0 0 16px">
				<div style="flex:1;min-width:180px;border:1px solid var(--border-color);border-radius:10px;padding:12px 16px"><div class="text-muted small">${__("Selling price")}</div>
					<div style="font-size:20px;font-weight:700">${d.price ? format_currency(d.price.price_list_rate, d.price.currency) : "—"}</div></div>
				${d.stock.map((s) => `<div style="flex:1;min-width:180px;border:1px solid var(--border-color);border-radius:10px;padding:12px 16px"><div class="text-muted small">${__("Stock in {0}", [esc(s.store)])}</div>
					<div style="font-size:20px;font-weight:700">${format_number(s.qty, null, s.qty % 1 ? 2 : 0)} <span class="text-muted" style="font-size:13px;font-weight:400">${esc(d.uom)}</span></div></div>`).join("")}
			</div>`).prependTo(frm.layout.wrapper);
		});
	}

	frappe.ui.form.on("Item", {
		// after ERPNext's own refresh has added its buttons and stock dashboard
		refresh(frm) { limit(frm); setTimeout(() => limit(frm), 400); setTimeout(() => limit(frm), 1500); },
	});
})();
