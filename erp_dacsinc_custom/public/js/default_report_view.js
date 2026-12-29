// Sales Invoice, Purchase Invoice, Purchase Order, Delivery Note and Purchase Receipt open in Report view with the
// columns below (docs/default-report-view.md). Wired per doctype by its *_list.js: dacs_default_report_view(doctype).
// List view stays in the view menu. Not on a phone, and not for users without report rights: they keep the list.
(() => {
	const COLUMNS = {
		"Sales Invoice": ["status", "posting_date", "customer_name", "po_no", "net_total", "total_taxes_and_charges", "grand_total",
			"outstanding_amount", "due_date", "einvoice_status", "ewaybill", "is_return"],
		"Purchase Invoice": ["status", "posting_date", "supplier_name", "bill_no", "bill_date", "net_total", "total_taxes_and_charges",
			"grand_total", "outstanding_amount", "due_date", "is_subcontracted", "is_return"],
		"Purchase Order": ["status", "transaction_date", "supplier_name", "schedule_date", "total_qty", "net_total",
			"total_taxes_and_charges", "grand_total", "per_received", "per_billed", "is_subcontracted"],
		"Delivery Note": ["status", "posting_date", "customer_name", "po_no", "set_warehouse", "total_qty", "grand_total", "per_billed",
			"transporter_name", "lr_no", "is_return"],
		"Purchase Receipt": ["status", "posting_date", "supplier_name", "custom_supplier_invoice_no", "custom_supplier_invoice_date",
			"set_warehouse", "total_qty", "grand_total", "per_billed", "is_subcontracted", "is_return"],
	};
	const VERSION = 1;   // raise it when COLUMNS changes: every user gets the new columns once

	const WIDTHS = { name: 165, status: 140, customer_name: 230, supplier_name: 230, posting_date: 105, transaction_date: 105, due_date: 105 };

	const wanted = (doctype) => COLUMNS[doctype] && !frappe.is_mobile() && frappe.model.can_get_report(doctype);

	function set_columns(lv) {
		if (cint((lv.user_settings || {}).dacs_report_columns) >= VERSION) return;   // the user's own choice from here on
		lv.fields = ["name", "docstatus"].concat(COLUMNS[lv.doctype].filter((f) => {
			const df = frappe.meta.get_docfield(lv.doctype, f);
			return df && !df.report_hide && frappe.perm.has_perm(lv.doctype, df.permlevel, "read");
		})).map((f) => [f, lv.doctype]);
		frappe.model.user_settings.save(lv.doctype, "dacs_report_columns", VERSION);
	}

	window.dacs_default_report_view = function (doctype) {
		if (wanted(doctype)) frappe.get_meta(doctype).default_view = "Report";
		const s = (frappe.listview_settings[doctype] = frappe.listview_settings[doctype] || {});
		if (s.__dacs_report_view) return;
		s.__dacs_report_view = true;
		const prev = s.onload;
		s.onload = function (lv) {
			// before the first read; a saved report (it has a name) keeps its own columns
			if (lv.view_name === "Report" && !lv.report_name && wanted(doctype)) {
				set_columns(lv);
				const build = lv.build_column;
				lv.build_column = function (c) {
					const column = build.call(this, c);
					if (column && !column.width && WIDTHS[column.id]) column.width = WIDTHS[column.id];
					return column;
				};
				lv.is_editable = () => false;   // no change by a double click on a cell: open the document for that
			}
			if (prev) prev.apply(this, arguments);
		};
	};

	// Workspace shortcuts of these forms say "List": they open the default view too
	const original = frappe.utils.generate_route;
	frappe.utils.generate_route = function (item) {
		const doctype = item && item.type && item.type.toLowerCase() === "doctype" && !item.route && !item.link && item.doc_view === "List" && item.name;
		if (doctype && wanted(doctype)) {
			if (item.filters) frappe.route_options = item.filters;
			item = Object.assign({}, item, { doc_view: "" });
		}
		return original.call(this, item);
	};
})();
