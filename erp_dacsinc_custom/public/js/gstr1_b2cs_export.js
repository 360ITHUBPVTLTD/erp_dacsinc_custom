// GSTR-1 → "Export B2CS Excel" button  (erp_dacsinc_custom)
//
// Lifecycle (from query_report.js):
//   load_report()
//     → page.clear_inner_toolbar()
//     → frappe.run_serially([
//         get_report_settings(),
//         ...
//         refresh_report()   ← onload() runs INSIDE this step (line 408)
//         add_chart_buttons_to_toolbar(),
//         add_card_button_to_toolbar(),
//       ])
//
// We patch refresh_report so our button is added right after onload() fires.
// get_inner_group_button("Export") guards against duplicates when the same
// report refreshes (filter change) without clear_inner_toolbar running again.

(function () {
	if (window.__dacs_gstr1_b2cs_wired) return;
	window.__dacs_gstr1_b2cs_wired = true;

	const B2CS_ROLES = ["System Manager", "Accounts Manager", "Admin"];

	function has_access() {
		return B2CS_ROLES.some(function (r) { return frappe.user.has_role(r); });
	}

	function add_b2cs_button(report) {
		if (!report || !report.page || report.report_name !== "GSTR-1") return;
		if (!has_access()) return;

		// Skip if our "Export" group is already in the toolbar
		// (happens on filter-change refresh; load_report calls clear_inner_toolbar first)
		var existing = report.page.get_inner_group_button(__("Export"));
		if (existing && existing.length) return;

		report.page.add_inner_button(
			__("B2CS Invoice Excel"),
			function () { export_b2cs_excel(report); },
			__("Export")
		);

		report.page.add_inner_button(
			__("B2CS Detail Report"),
			function () { open_b2cs_detail(report); },
			__("Export")
		);
	}

	function open_b2cs_detail(report) {
		var vals   = report.get_filter_values();
		var params = new URLSearchParams();
		if (vals.company)       params.set("company",       vals.company);
		if (vals.company_gstin) params.set("company_gstin", vals.company_gstin);
		if (vals.from_date)     params.set("from_date",     vals.from_date);
		if (vals.to_date)       params.set("to_date",       vals.to_date);
		window.open("/app/gstr-1-b2cs?" + params.toString(), "_blank");
	}

	function patch_query_report() {
		if (!frappe.views || !frappe.views.QueryReport) return false;
		if (frappe.views.QueryReport.prototype.__dacs_b2cs_patched) return true;
		frappe.views.QueryReport.prototype.__dacs_b2cs_patched = true;

		var orig = frappe.views.QueryReport.prototype.refresh_report;
		frappe.views.QueryReport.prototype.refresh_report = function (route_options) {
			var self = this;
			var ret  = orig.apply(this, arguments);
			// refresh_report returns a Promise from frappe.run_serially
			if (ret && typeof ret.then === "function") {
				return ret.then(function () { add_b2cs_button(self); });
			}
			add_b2cs_button(self);
			return ret;
		};
		return true;
	}

	// Wire whatever GSTR-1 report is CURRENTLY on screen. The prototype patch only catches FUTURE
	// refresh_report calls; in dev (unbundled assets) the report's first load can finish before the
	// patch lands, so the button is missed until a filter change. This catches that first load
	// directly off frappe.query_report (the active instance, set in query_report.js). Idempotent.
	function wire_current() {
		add_b2cs_button(frappe.query_report);
	}

	function try_patch() {
		if (patch_query_report()) {
			wire_current();
		} else {
			setTimeout(try_patch, 200);
		}
	}

	$(document).ready(try_patch);

	// Re-wire whenever we navigate onto the GSTR-1 report (SPA route change), polling briefly until it
	// has rendered — so the buttons are reliable on a direct open / hard reload too, not just after a
	// filter change. All idempotent (add_b2cs_button skips when the "Export" group already exists).
	if (frappe.router && frappe.router.on) {
		frappe.router.on("change", function () {
			var route = frappe.get_route() || [];
			if (route[0] !== "query-report" || route[1] !== "GSTR-1") return;
			var tries = 0;
			(function poll() {
				patch_query_report();
				wire_current();
				var r = frappe.query_report;
				var done = r && r.page && r.report_name === "GSTR-1"
					&& (r.page.get_inner_group_button(__("Export")) || []).length;
				if (!done && tries++ < 30) setTimeout(poll, 200);
			})();
		});
	}

	// ---------------------------------------------------------------------------
	// Export logic
	// ---------------------------------------------------------------------------

	function export_b2cs_excel(report) {
		var vals = report.get_filter_values();
		var company_gstin = vals.company_gstin;
		var from_date     = vals.from_date;
		var to_date       = vals.to_date;
		var company       = vals.company;

		if (!company_gstin || !from_date || !to_date) {
			frappe.msgprint({
				title:     __("Missing Filters"),
				message:   __("Please set Company GSTIN, From Date, and To Date before exporting."),
				indicator: "orange",
			});
			return;
		}

		frappe.show_alert({ message: __("Generating B2CS Excel…"), indicator: "blue" });

		frappe.call({
			method:         "erp_dacsinc_custom.gstr1_b2cs.get_b2cs_excel",
			args:           { company_gstin: company_gstin, from_date: from_date, to_date: to_date, company: company },
			freeze:         true,
			freeze_message: __("Building B2CS Excel…"),
			callback: function (r) {
				if (!r.message || !r.message.b64) {
					frappe.msgprint({ title: __("Error"), message: __("No data returned."), indicator: "red" });
					return;
				}
				download_b64(r.message.b64, r.message.filename);
				frappe.show_alert({ message: __("Downloaded: ") + r.message.filename, indicator: "green" });
			},
		});
	}

	function download_b64(b64, filename) {
		var bytes  = Uint8Array.from(atob(b64), function (c) { return c.charCodeAt(0); });
		var blob   = new Blob([bytes], { type: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" });
		var url    = URL.createObjectURL(blob);
		var anchor = document.createElement("a");
		anchor.href     = url;
		anchor.download = filename;
		document.body.appendChild(anchor);
		anchor.click();
		document.body.removeChild(anchor);
		URL.revokeObjectURL(url);
	}
})();
