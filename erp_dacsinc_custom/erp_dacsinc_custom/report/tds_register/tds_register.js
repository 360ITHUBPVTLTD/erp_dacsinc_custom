// TDS Register — every TDS deducted (bills, payments, journal entries) and deposited, by ledger / section,
// month and deductee (docs/tds-report.md).

(function () {
	// Indian financial year runs April–March; its quarters are Apr–Jun, Jul–Sep, Oct–Dec, Jan–Mar.
	const ymd = (d) => frappe.datetime.obj_to_str(d);
	const period_dates = (p) => {
		const t = frappe.datetime.str_to_obj(frappe.datetime.get_today());
		const y = t.getFullYear(), m = t.getMonth();
		const fy = m >= 3 ? y : y - 1;
		const q = Math.floor(((m + 9) % 12) / 3); // 0 = Apr–Jun of the FY
		const q_start = (fy_year, qi) => new Date(fy_year + (qi === 3 ? 1 : 0), (3 + qi * 3) % 12, 1);
		const end_of = (start, months) => new Date(start.getFullYear(), start.getMonth() + months, 0);
		switch (p) {
			case "This Month": return [new Date(y, m, 1), new Date(y, m + 1, 0)];
			case "Last Month": return [new Date(y, m - 1, 1), new Date(y, m, 0)];
			case "This Quarter": { const s = q_start(fy, q); return [s, end_of(s, 3)]; }
			case "Last Quarter": {
				const s = q === 0 ? q_start(fy - 1, 3) : q_start(fy, q - 1);
				return [s, end_of(s, 3)];
			}
			case "This FY": return [new Date(fy, 3, 1), new Date(fy + 1, 2, 31)];
			case "Last FY": return [new Date(fy - 1, 3, 1), new Date(fy, 2, 31)];
		}
		return null;
	};

	frappe.query_reports["TDS Register"] = {
		filters: [
			{
				fieldname: "company", label: __("Company"), fieldtype: "Link", options: "Company", reqd: 1,
				default: frappe.defaults.get_user_default("Company"),
			},
			{
				fieldname: "view", label: __("View"), fieldtype: "Select", default: "Deductions",
				options: ["Deductions", "By Ledger", "By Month", "By Supplier"],
			},
			{
				// Sets From / To; the report itself reads only the dates.
				fieldname: "period", label: __("Period"), fieldtype: "Select", default: "This FY",
				options: ["Custom", "This Month", "Last Month", "This Quarter", "Last Quarter", "This FY", "Last FY"],
				on_change: function () {
					const d = period_dates(frappe.query_report.get_filter_value("period"));
					if (!d) return;
					frappe.query_report.set_filter_value({ from_date: ymd(d[0]), to_date: ymd(d[1]) });
				},
			},
			{
				fieldname: "from_date", label: __("From Date"), fieldtype: "Date", reqd: 1,
				default: ymd(period_dates("This FY")[0]),
			},
			{
				fieldname: "to_date", label: __("To Date"), fieldtype: "Date", reqd: 1,
				default: frappe.datetime.get_today(),
			},
			{
				// Same values as the Type column. Debit Note = a purchase return's TDS reversal.
				fieldname: "doc_type", label: __("Type"), fieldtype: "Select",
				options: [{ value: "", label: __("Type: All") }, "Invoice", "Debit Note", "Payment", "JV"],
			},
			{
				fieldname: "tds_account", label: __("TDS Ledger"), fieldtype: "MultiSelectList",
				get_data: function (txt) {
					return frappe.db.get_link_options("Account", txt, {
						company: frappe.query_report.get_filter_value("company"),
						root_type: "Liability", is_group: 0, account_name: ["like", "%TDS%"],
					});
				},
			},
			{ fieldname: "supplier", label: __("Supplier"), fieldtype: "Link", options: "Supplier" },
			{
				fieldname: "entry", label: __("Entry"), fieldtype: "Select",
				options: [{ value: "", label: __("Entry: All") }, "Deducted", "Reversed", "Deposited"],
				depends_on: "eval:doc.view=='Deductions'",
			},
			{ fieldname: "no_pan_only", label: __("No PAN only"), fieldtype: "Check" },
		],

		formatter: function (value, row, column, data, default_formatter) {
			// Total row (no data): a column with disable_total gets "" — keep it blank, not "₹ 0.00".
			if (!data && value === "") return "";
			// Total row (screen: no row data; Print: is_total_row, or row 1's data on Currency / Float):
			// a column not added up stays blank, and no row badge or link is drawn on the row.
			if (column.disable_total && value === "") return "";
			if (data && data.is_total_row) return default_formatter(value, row, column, data);
			value = default_formatter(value, row, column, data);
			if (!data) return value;
			const fn = column.fieldname;
			const chip = (text, fg, bg) => `<span style="color:${fg};background:${bg};font-size:0.78em;font-weight:600;
				border-radius:4px;padding:2px 7px;white-space:nowrap;">${frappe.utils.escape_html(text)}</span>`;

			if (fn === "doc_type" && data.doc_type) {
				const map = {
					Invoice: ["#0e7490", "#ecfeff"], "Debit Note": ["#6b7280", "#f3f4f6"],
					Payment: ["#7c3aed", "#f5f3ff"], JV: ["#b45309", "#fffbeb"],
				};
				const [fg, bg] = map[data.doc_type] || ["#374151", "#f9fafb"];
				return chip(data.doc_type, fg, bg);
			}
			if (fn === "against_account" && data.against_account) {
				return `<span title="${frappe.utils.escape_html(data.against_account)}">${frappe.utils.escape_html(data.against_account)}</span>`;
			}
			if (fn === "entry" && data.entry) {
				const map = { Deducted: ["#1d4ed8", "#eff6ff"], Reversed: ["#6b7280", "#f3f4f6"], Deposited: ["#15803d", "#f0fdf4"] };
				const [fg, bg] = map[data.entry] || ["#374151", "#f9fafb"];
				return chip(data.entry, fg, bg);
			}
			if (fn === "status" && data.status) {
				const map = { Overdue: ["#b91c1c", "#fef2f2"], Due: ["#b45309", "#fffbeb"], Deposited: ["#15803d", "#f0fdf4"] };
				const [fg, bg] = map[data.status] || ["#374151", "#f9fafb"];
				return chip(data.status, fg, bg);
			}
			if (fn === "pan" && (data.party || data.party_name) && data.entry !== "Deposited") {
				if (!data.pan) return chip(__("No PAN"), "#b91c1c", "#fef2f2");
				return `<span style="font-family:monospace;font-size:12px;">${frappe.utils.escape_html(data.pan)}</span>`;
			}
			if (fn === "section" && data.tds_account && !data.section) {
				return `<span style="color:#9ca3af;" title="${__("No section set for this ledger")}">—</span>`;
			}
			if (fn === "closing" && (parseFloat(data.closing) || 0) > 0.5) {
				return `<span style="color:#b91c1c;font-weight:600;">${value}</span>`;
			}
			if (fn === "remarks" && data.remarks && data.remarks.length > 60) {
				return `<span title="${frappe.utils.escape_html(data.remarks)}">${frappe.utils.escape_html(data.remarks.slice(0, 58))}…</span>`;
			}
			return value;
		},
	};
})();
