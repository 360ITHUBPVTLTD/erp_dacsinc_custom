// Sales Invoice, Purchase Invoice, Purchase Order, Delivery Note, Purchase Receipt and Item open in Report view with the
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
		"Item": ["item_name", "custom_barcode", "valuation_rate", "custom_tax_rate", "item_group", "custom_product_category", "brand", "disabled"],
	};
	// raise it when COLUMNS changes: every user of that form gets the new columns once
	const version = (doctype) => doctype === "Item" ? 2 : 1;

	const WIDTHS = { name: 165, status: 140, customer_name: 230, supplier_name: 230, posting_date: 105, transaction_date: 105, due_date: 105 };
	// the client wants the full name with its size: it gets the room, Status may need a small scroll
	const ITEM_WIDTHS = { item_name: 410, custom_barcode: 100, valuation_rate: 90, custom_tax_rate: 56, item_group: 106, custom_product_category: 94,
		brand: 104, disabled: 101, name: 200 };

	const wanted = (doctype) => COLUMNS[doctype] && !frappe.is_mobile() && frappe.model.can_get_report(doctype);

	function set_columns(lv) {
		const saved = (lv.view_user_settings || {}).fields || [];
		// the user's own choice from here on. Without saved columns (the two saves of a first visit can cross) ours are given again
		if (saved.length && cint((lv.user_settings || {}).dacs_report_columns) >= version(lv.doctype)) {
			// Frappe puts ID and docstatus before the saved columns; on Item they stay as saved (the ID is needed for the links)
			if (lv.doctype === "Item") lv.fields = saved.some((f) => f[0] === "name" && f[1] === "Item") ? saved.slice() : saved.concat([["name", "Item"]]);
			return;
		}
		const columns = COLUMNS[lv.doctype].filter((f) => {
			const df = frappe.meta.get_docfield(lv.doctype, f);
			return df && !df.report_hide && frappe.perm.has_perm(lv.doctype, df.permlevel, "read")
				&& !(f === "valuation_rate" && frappe.boot.pos_limited_item_view);   // a store login sees no cost (pos_item_view.py)
		});
		// Item: the full name comes first and the ID last, as both are mostly the same text
		const order = lv.doctype === "Item" ? columns.concat("name") : ["name", "docstatus"].concat(columns);
		lv.fields = order.map((f) => [f, lv.doctype]);
		frappe.model.user_settings.save(lv.doctype, "dacs_report_columns", version(lv.doctype));
	}

	// Item: Disabled shown as Status (Enabled / Disabled), the name opens the item, and the Sales Rate and POS Rate columns. A rate is not a
	// field of the Item: it is read from Item Price for the lines on the screen, with the user's own right to see prices
	// (item_list_rates.py), so they can't be sorted, filtered or exported here.
	const RATES = [["dacs_sales_rate", "Sales Rate"], ["dacs_pos_rate", "POS Rate"]];   // in the order of get_rates

	function item_columns(lv) {
		const esc = frappe.utils.escape_html;
		const build = lv.build_column;
		lv.build_column = function (c) {
			const column = build.call(this, c);
			if (!column) return column;
			if (!column.width && ITEM_WIDTHS[column.id]) column.width = ITEM_WIDTHS[column.id];
			if (column.field === "disabled") {
				column.name = column.content = __("Status");
				column.align = "left";
				column.format = (value) => cint(value) ? `<span class="indicator-pill gray">${__("Disabled")}</span>` : `<span class="indicator-pill green">${__("Enabled")}</span>`;
			} else if (column.field === "custom_tax_rate") {
				column.name = column.content = __("GST");
				// "GST 5% - IND" → "5%"
				column.format = (value) => esc((value || "").replace(/^GST\s+/, "").replace(/\s+-\s+\S+$/, ""));
			} else if (column.field === "valuation_rate") {
				column.name = column.content = __("Valuation");
			} else if (column.field === "custom_product_category") {
				column.name = column.content = __("Category");
			} else if (column.field === "item_name") {
				column.format = (value, row) => {
					const id = Array.isArray(row) && row.find((cell) => cell && cell.column && cell.column.id === "name");
					const text = esc(value || "");
					return id && id.content ? `<a href="/app/item/${encodeURIComponent(id.content)}" title="${text}">${text}</a>` : text;
				};
			}
			return column;
		};
		if (!frappe.model.can_read("Item Price")) return;

		const setup = lv.setup_columns;
		lv.setup_columns = function () {
			const widths = this.datatable ? this.get_column_widths() : {};
			setup.call(this);
			if (this.group_by) return;
			const columns = RATES.map(([id, label]) => {
				const docfield = { fieldname: id, fieldtype: "Currency", label: __(label), parent: this.doctype };
				return this.columns_map[id] = { id, field: id, name: docfield.label, content: docfield.label, docfield, width: widths[id] || 101, editable: false,
					align: "right", dropdown: false, format: (value) => value === undefined || value === null || value === "" ? "" : frappe.format(value, docfield, { always_show_decimals: true }) };
			});
			const after = this.columns.findIndex((c) => c.id === "valuation_rate");
			this.columns.splice(after >= 0 ? after + 1 : Math.min(2, this.columns.length), 0, ...columns);
		};
		// these columns are not fields of the view
		["switch_column", "remove_column_from_datatable"].forEach((f) => {
			const original_fn = lv[f];
			lv[f] = function (...columns) {
				if (columns.some((c) => c && RATES.some(([id]) => id === c.field))) return this.render(true);
				return original_fn.apply(this, columns);
			};
		});
		const rates = {};
		const render = lv.render;
		const fill = (data) => data.forEach((d) => { if (d.name in rates) RATES.forEach(([id], i) => { d[id] = rates[d.name][i]; }); });
		lv.render = function (...args) {
			fill(this.data);
			render.apply(this, args);
			if (this.group_by) return;
			const missing = this.data.map((d) => d.name).filter((n) => n && !(n in rates));
			if (!missing.length) return;
			frappe.call({ method: "erp_dacsinc_custom.item_list_rates.get_rates", type: "POST", args: { items: missing } }).then((r) => {
				missing.forEach((n) => { rates[n] = ((r && r.message) || {})[n] || []; });
				fill(this.data);
				render.call(this);
			});
		};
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
				if (doctype === "Item") {
					item_columns(lv);
				} else {
					const build = lv.build_column;
					lv.build_column = function (c) {
						const column = build.call(this, c);
						if (column && !column.width && WIDTHS[column.id]) column.width = WIDTHS[column.id];
						return column;
					};
				}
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
