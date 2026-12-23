// Debtors and Creditors Outstanding — pending balance per supplier / customer (docs/debtors-creditors-outstanding.md).

(function () {
	// Link search (parts of words, mobile, GSTIN) inside a multiselect. The control filters the server's answer again
	// by the typed text as one piece, which drops "mo ra" → "Mohan Raj": the text goes along in an HTML comment.
	const search = (doctype, group_field) => (txt) => {
		const group = frappe.query_report.get_filter_value(group_field);
		const filters = group ? { [group_field]: ["descendants of (inclusive)", group] } : {};
		return frappe.db.get_link_options(doctype, txt, filters).then((found) =>
			(found || []).map((o) => ({ ...o, description: `${o.description || ""}<!--${(txt || "").replace(/[<>]/g, "")}-->` })));
	};
	const supplier = "eval:doc.party_type!='Customer'", customer = "eval:doc.party_type=='Customer'";

	// Indian financial year: 1 April
	const fy_start = () => {
		const t = frappe.datetime.str_to_obj(frappe.datetime.get_today());
		return `${t.getMonth() >= 3 ? t.getFullYear() : t.getFullYear() - 1}-04-01`;
	};

	frappe.query_reports["Debtors and Creditors Outstanding"] = {
		filters: [
			{
				fieldname: "date_range", label: __("Date Range"), fieldtype: "DateRange",
				default: [fy_start(), frappe.datetime.get_today()],
			},
			{
				fieldname: "party_type", label: __("Party Type"), fieldtype: "Select", default: "Supplier", reqd: 1,
				options: [
					{ value: "Supplier", label: __("Supplier (Creditors)") },
					{ value: "Customer", label: __("Customer (Debtors)") },
				],
			},
			{
				fieldname: "supplier_group", label: __("Supplier Group"), fieldtype: "Link", options: "Supplier Group",
				depends_on: supplier,
			},
			{
				fieldname: "supplier", label: __("Supplier"), fieldtype: "MultiSelectList", options: "Supplier",
				depends_on: supplier, get_data: search("Supplier", "supplier_group"), placeholder: __("Supplier"),
			},
			{
				fieldname: "customer_group", label: __("Customer Group"), fieldtype: "Link", options: "Customer Group",
				depends_on: customer,
			},
			{
				fieldname: "customer", label: __("Customer"), fieldtype: "MultiSelectList", options: "Customer",
				depends_on: customer, get_data: search("Customer", "customer_group"), placeholder: __("Customer"),
			},
			{
				fieldname: "balance", label: __("Balance"), fieldtype: "Select",
				options: [{ value: "", label: __("Balance: All") }, "Dr only", "Cr only"],
			},
			{ fieldname: "show_movement", label: __("Show Opening and Period Entries"), fieldtype: "Check" },
		],

		formatter: function (value, row, column, data, default_formatter) {
			const out = default_formatter(value, row, column, data);
			if (!data || data.is_total_row) return out;
			if (column.fieldtype !== "Currency") return out;
			if (!flt(value)) return "";
			const fn = column.fieldname;
			if (fn !== "closing_dr" && fn !== "closing_cr") return out;
			// opens the party's General Ledger for the same dates
			const [from_date, to_date] = frappe.query_report.get_filter_value("date_range") || [];
			const query = new URLSearchParams({ party_type: data.party_type, party: data.party });
			if (from_date) query.set("from_date", from_date);
			if (to_date) query.set("to_date", to_date);
			return `<a href="/app/query-report/General Ledger?${query}" title="${__("Open the General Ledger")}"
				style="color:${fn === "closing_dr" ? "#15803d" : "#b91c1c"};font-weight:600;">${out}</a>`;
		},
	};
})();
