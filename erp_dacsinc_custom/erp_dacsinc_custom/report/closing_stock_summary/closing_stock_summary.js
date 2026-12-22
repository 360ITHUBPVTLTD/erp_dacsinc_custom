// Closing Stock Summary — closing quantity and value: warehouse > item group > item (docs/closing-stock-summary.md).

(function () {
	const MODULE = "erp_dacsinc_custom.erp_dacsinc_custom.report.closing_stock_summary.closing_stock_summary";
	const REF = "Journal Entry"; // the report's ref_doctype: its Export / Print permission decides the two buttons

	function download(method, message, mime) {
		frappe.call({
			method: `${MODULE}.${method}`,
			args: { filters: frappe.query_report.get_filter_values(true) },
			freeze: true,
			freeze_message: message,
			callback: (r) => {
				if (!r.message) return;
				const bytes = Uint8Array.from(atob(r.message.b64), (c) => c.charCodeAt(0));
				const href = URL.createObjectURL(new Blob([bytes], { type: mime }));
				const a = $("<a>").attr({ href, download: r.message.filename }).appendTo("body");
				a[0].click();
				a.remove();
				setTimeout(() => URL.revokeObjectURL(href), 10000);
			},
		});
	}

	// Indian financial year: 1 April
	const fy_start = () => {
		const t = frappe.datetime.str_to_obj(frappe.datetime.get_today());
		return `${t.getMonth() >= 3 ? t.getFullYear() : t.getFullYear() - 1}-04-01`;
	};

	const options = (doctype, extra) => function (txt) {
		return frappe.db.get_link_options(doctype, txt, extra ? extra() : {});
	};

	frappe.query_reports["Closing Stock Summary"] = {
		tree: true,
		name_field: "name",
		parent_field: "parent_name",
		initial_depth: 1,

		filters: [
			{
				fieldname: "company", label: __("Company"), fieldtype: "Link", options: "Company", reqd: 1,
				default: frappe.defaults.get_user_default("Company"),
			},
			{
				fieldname: "from_date", label: __("From Date"), fieldtype: "Date", reqd: 1,
				default: fy_start(),
			},
			{
				fieldname: "to_date", label: __("To Date"), fieldtype: "Date", reqd: 1,
				default: frappe.datetime.get_today(),
			},
			{
				fieldname: "warehouse", label: __("Warehouse"), fieldtype: "MultiSelectList", options: "Warehouse",
				get_data: options("Warehouse", () => ({ company: frappe.query_report.get_filter_value("company"), is_group: 0 })),
			},
			{
				fieldname: "item_group", label: __("Item Group"), fieldtype: "MultiSelectList", options: "Item Group",
				get_data: options("Item Group"),
			},
			{ fieldname: "item_code", label: __("Item"), fieldtype: "Link", options: "Item" },
			{
				fieldname: "view", label: __("Show"), fieldtype: "Select", default: "Item Wise",
				options: ["Item Wise", "Group Wise"],
			},
			{ fieldname: "show_movement", label: __("Show Opening, In and Out"), fieldtype: "Check" },
		],

		onload: function (report) {
			if (frappe.model.can_print(REF)) {
				report.page.add_inner_button(__("PDF"), () =>
					download("download_pdf", __("Preparing the PDF. All items take up to a minute."), "application/pdf"));
			}
			if (frappe.model.can_export(REF)) {
				report.page.add_inner_button(__("Excel"), () =>
					download("download_excel", __("Preparing the Excel file"),
						"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"));
			}
		},

		after_datatable_render: function () {
			// Groups start open and items closed, where Frappe offers only Collapse All: show both buttons.
			setTimeout(() => {
				const footer = frappe.query_report.$tree_footer;
				if (footer) footer.find("button").show();
			}, 0);
		},

		formatter: function (value, row, column, data, default_formatter) {
			if (!data) return default_formatter(value, row, column, data);
			const fn = column.fieldname;
			if (data.kind !== "item" && ["uom", "rate"].includes(fn)) return "";
			let out = default_formatter(value, row, column, data);
			if (fn === "name" && data.kind === "item") {
				return `<a href="/app/item/${encodeURIComponent(data.item_code)}" title="${frappe.utils.escape_html(data.item_code)}">${
					frappe.utils.escape_html(data.name)}</a>`;
			}
			if (["opening", "qty", "rate", "amount"].includes(fn) && flt(data[fn]) < 0) out = `<span style="color:#c00000;">${out}</span>`;
			const color = { store: "#1f4e78", group: "#374151", total: "#92400e" }[data.kind];
			return color ? `<span style="font-weight:${data.kind === "group" ? 600 : 700};color:${color};">${out}</span>` : out;
		},
	};
})();
