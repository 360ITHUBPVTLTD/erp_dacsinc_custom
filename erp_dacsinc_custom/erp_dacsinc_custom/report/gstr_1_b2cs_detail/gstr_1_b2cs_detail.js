frappe.query_reports["GSTR-1 B2CS Detail"] = {
	filters: [
		{
			fieldname: "company",
			label: __("Company"),
			fieldtype: "Link",
			options: "Company",
			default: frappe.defaults.get_user_default("Company"),
		},
		{
			fieldname: "company_gstin",
			label: __("Company GSTIN"),
			fieldtype: "Autocomplete",
			reqd: 1,
			get_query: function () {
				const company = frappe.query_report.get_filter_value("company");
				return india_compliance.get_gstin_query(company);
			},
		},
		{
			fieldname: "from_date",
			label: __("From Date"),
			fieldtype: "Date",
			reqd: 1,
			default: india_compliance.last_month_start(),
		},
		{
			fieldname: "to_date",
			label: __("To Date"),
			fieldtype: "Date",
			reqd: 1,
			default: india_compliance.last_month_end(),
		},
	],
};
