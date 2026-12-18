// GSTR-3B Purchase Detail — the purchase side of GSTR-3B in the GSTR-1 B2CS Detail layout: cards, a summary by
// supplier category × GST rate with one tab per group, every invoice / item, the GSTR-3B figures to file, and
// "Check Before Filing". Opens on the previous month and reloads on every filter change; Export Excel gives the
// same sheets. Server: erp_dacsinc_custom.gstr3b_purchase (docs/gstr3b-purchase.md).

frappe.pages["gstr-3b-purchase"].on_page_load = function (wrapper) {
	const url = new URLSearchParams(window.location.search);
	const ROLES = ["System Manager", "Accounts Manager", "Admin"];
	if (!ROLES.some((r) => frappe.user.has_role(r))) {
		frappe.show_not_permitted(wrapper);
		return;
	}
	const PERIODS = ["Apr - Jun", "Jul - Sep", "Oct - Dec", "Jan - Mar", "January", "February", "March", "April",
		"May", "June", "July", "August", "September", "October", "November", "December"];
	const MONTHS = PERIODS.slice(4);
	const today = frappe.datetime.str_to_obj(frappe.datetime.get_today());
	const prev = new Date(today.getFullYear(), today.getMonth() - 1, 1); // previous month (December in January)
	const years = [0, 1, 2].map((n) => String(today.getFullYear() - n));
	const CAT = {
		"Registered": { short: "Reg", fg: "#166534", bg: "#f0fdf4", bd: "#bbf7d0" },
		"Reverse Charge": { short: "RCM", fg: "#6b21a8", bg: "#faf5ff", bd: "#e9d5ff" },
		"Composition": { short: "Comp", fg: "#92400e", bg: "#fffbeb", bd: "#fde68a" },
		"Unregistered": { short: "Unreg", fg: "#9a3412", bg: "#fff7ed", bd: "#fed7aa" },
		"Import": { short: "Import", fg: "#1e3a8a", bg: "#eff6ff", bd: "#bfdbfe" },
	};

	const page = frappe.ui.make_app_page({ parent: wrapper, title: __("GSTR-3B Purchase Detail"), single_column: true });
	let ready = false, DATA = null, timer = null, SHOW = { cess: false, itc: false };
	const F = {};
	F.company = page.add_field({
		fieldtype: "Link", options: "Company", label: __("Company"), fieldname: "company",
		default: frappe.defaults.get_user_default("Company"), change: () => ready && fill_gstin(),
	});
	F.company_gstin = page.add_field({
		fieldtype: "Select", label: __("Company GSTIN"), fieldname: "company_gstin", options: [""],
		change: () => ready && load(),
	});
	F.year = page.add_field({
		fieldtype: "Select", label: __("Year"), fieldname: "year", options: years, default: String(prev.getFullYear()),
		change: () => ready && load(),
	});
	F.month_or_quarter = page.add_field({
		fieldtype: "Select", label: __("Month or Quarter"), fieldname: "month_or_quarter", options: PERIODS,
		default: MONTHS[prev.getMonth()], change: () => ready && load(),
	});
	F.supplier = page.add_field({
		fieldtype: "Link", options: "Supplier", label: __("Supplier"), fieldname: "supplier", change: () => ready && render(),
	});
	F.category = page.add_field({
		fieldtype: "Select", label: __("Category"), fieldname: "category", change: () => ready && render(),
		options: [{ value: "", label: __("Category: All") }].concat(Object.keys(CAT).map((c) => ({ value: c, label: __(c) }))),
	});
	F.rate = page.add_field({
		fieldtype: "Select", label: __("GST Rate"), fieldname: "rate", change: () => ready && render(),
		options: [{ value: "", label: __("GST Rate: All") }],
	});
	F.document = page.add_field({
		fieldtype: "Select", label: __("Document"), fieldname: "document", change: () => ready && render(),
		options: [{ value: "", label: __("Document: All") }, { value: "Invoice", label: __("Invoice") }, { value: "Debit Note", label: __("Debit Note") }],
	});

	page.set_primary_action(__("Refresh"), () => load(true), "refresh");
	page.add_inner_button(__("Export Excel"), () => export_excel());

	const $body = $('<div class="g3p" style="padding:12px 16px;"></div>').appendTo(page.main);
	if (!document.getElementById("g3p-style")) {
		$('<style id="g3p-style">').text(`.g3p-sticky thead th { position: sticky; top: 0; z-index: 2; box-shadow: inset 0 -1px 0 #bfdbfe; }
			.g3p-sticky tfoot td { position: sticky; bottom: 0; z-index: 1; background: #d6e4f0; }
			.g3p-sticky td, .g3p-sticky th { white-space: nowrap; }
			.g3p-sticky tbody tr:hover td { background: #f0f9ff; }`).appendTo("head");
	}
	$body.html(`<p class="text-muted">${__("Loading…")}</p>`);

	// first load: the form's values when opened from GSTR 3B Report › Purchase Detail, else the previous month
	(async () => {
		if (url.get("company")) F.company.set_value(url.get("company"));
		if (url.get("year")) {
			if (!years.includes(url.get("year"))) { F.year.df.options = [url.get("year")].concat(years); F.year.refresh(); }
			F.year.set_value(url.get("year"));
		}
		if (url.get("month_or_quarter")) F.month_or_quarter.set_value(url.get("month_or_quarter"));
		await fill_gstin(url.get("company_gstin"), true);
		ready = true;
		load(true);
	})();

	async function fill_gstin(wanted, quiet) {
		const co = F.company.get_value();
		let list = [];
		if (co) list = (await frappe.xcall("erp_dacsinc_custom.gstr3b_purchase.get_company_gstins", { company: co })) || [];
		if (wanted && !list.includes(wanted)) list.unshift(wanted);
		F.company_gstin.df.options = list.length ? list : [""];
		F.company_gstin.refresh();
		F.company_gstin.set_value(wanted || list[0] || "");
		if (!quiet && ready) load();
	}

	function args() {
		return {
			company: F.company.get_value(), company_gstin: F.company_gstin.get_value(),
			year: F.year.get_value(), month_or_quarter: F.month_or_quarter.get_value(),
		};
	}
	function filters() {
		return { supplier: F.supplier.get_value() || "", category: F.category.get_value() || "",
			rate: F.rate.get_value() || "", document: F.document.get_value() || "" };
	}

	function load(now) {
		clearTimeout(timer);
		timer = setTimeout(() => {
			const a = args();
			if (!(a.company && a.company_gstin && a.year && a.month_or_quarter)) {
				$body.html(`<p class="text-muted">${__("Choose Company, Company GSTIN, Year and Month or Quarter.")}</p>`);
				return;
			}
			frappe.call({
				method: "erp_dacsinc_custom.gstr3b_purchase.get_purchase_detail", args: a,
				freeze: true, freeze_message: __("Loading purchases…"),
				callback: (r) => {
					if (!r.message) return;
					DATA = r.message;
					set_rate_options();
					render();
				},
			});
		}, now ? 0 : 300);
	}

	function set_rate_options() {
		const seen = {};
		DATA.rate_rows.forEach((r) => { seen[r.rate] = r.rate_sort; });
		const rates = Object.keys(seen).sort((a, b) => seen[a] - seen[b]);
		const cur = F.rate.get_value();
		F.rate.df.options = [{ value: "", label: __("GST Rate: All") }].concat(rates.map((r) => ({ value: r, label: r })));
		F.rate.refresh();
		F.rate.set_value(rates.includes(cur) ? cur : "");
	}

	function export_excel() {
		const a = args();
		if (!(a.company && a.company_gstin && a.year && a.month_or_quarter)) return;
		frappe.call({
			method: "erp_dacsinc_custom.gstr3b_purchase.get_purchase_detail_excel", args: Object.assign(a, filters()),
			freeze: true, freeze_message: __("Building Excel…"),
			callback: (r) => {
				if (r.message && r.message.b64) {
					download_b64(r.message.b64, r.message.filename);
					frappe.show_alert({ message: __("Downloaded {0}", [r.message.filename]), indicator: "green" });
				}
			},
		});
	}

	// ------------------------------------------------------------------ filtering (same as apply_filters in Python)
	function view() {
		const f = filters(), d = DATA;
		const ok = (r, with_rate) => (!f.supplier || r.supplier === f.supplier) && (!f.category || r.category === f.category)
			&& (!f.document || r.doc_type === __(f.document)) && (!with_rate || !f.rate || r.rate === f.rate);
		const rate_rows = d.rate_rows.filter((r) => ok(r, true));
		const keep = new Set(rate_rows.map((r) => r.name));
		return {
			filtered: !!(f.supplier || f.category || f.rate || f.document),
			rate_rows,
			invoices: d.invoices.filter((r) => keep.has(r.name)),
			items: d.items.filter((i) => keep.has(i.name) && (!f.rate || i.rate === f.rate)),
			checks: d.checks.filter((c) => keep.has(c.name)),
			excluded: d.excluded.filter((e) => (!f.supplier || e.supplier === f.supplier) && (!f.document || e.doc_type === __(f.document))),
		};
	}

	function groups_of(rows) {
		const order = Object.keys(CAT), map = {};
		rows.forEach((r) => {
			const k = r.category + "||" + r.rate;
			(map[k] = map[k] || { category: r.category, rate: r.rate, rate_sort: r.rate_sort, rows: [] }).rows.push(r);
		});
		const out = Object.values(map).sort((a, b) => (order.indexOf(a.category) - order.indexOf(b.category)) || (a.rate_sort - b.rate_sort));
		out.forEach((g) => {
			g.rows.sort((a, b) => (a.posting_date || "").localeCompare(b.posting_date || "") || a.name.localeCompare(b.name));
			g.inv = sum(g.rows.filter((r) => !r.is_return));
			g.dn = sum(g.rows.filter((r) => r.is_return));
			g.net = sum(g.rows);
		});
		return out;
	}

	function sum(rows) {
		const t = { taxable: 0, cgst: 0, sgst: 0, igst: 0, cess: 0, total_tax: 0, itc: 0, no_itc: 0 };
		rows.forEach((r) => Object.keys(t).forEach((k) => { t[k] += flt(r[k]); }));
		t.count = new Set(rows.map((r) => r.name)).size;
		t.rows = rows.length;
		return t;
	}

	// ------------------------------------------------------------------ rendering
	function render() {
		if (!DATA) return;
		const d = DATA, v = view();
		SHOW = { cess: d.rate_rows.some((r) => Math.abs(flt(r.cess)) > 0.005), itc: d.rate_rows.some((r) => Math.abs(flt(r.no_itc)) > 0.005) };
		const groups = groups_of(v.rate_rows);
		$body.empty();
		const saved = d.saved_form;
		$body.append(`<div class="text-muted" style="margin-bottom:10px;">
			<b>${esc(d.company)}</b> · ${esc(d.company_gstin)} · <b>${esc(d.month_or_quarter)} ${esc(d.year)}</b>
			(${date(d.from_date)} – ${date(d.to_date)})
			${v.filtered ? ` · <span style="color:#b45309;font-weight:600;">${__("Filtered")}</span>` : ""}</div>`);

		const errors = v.checks.filter((c) => c.severity === __("Error")).length;
		const dn_groups = groups.filter((g) => g.dn.count);
		const tabs = [["sum", __("Summary"), summary_html(v, groups)]];
		if (d.form) tabs.push(["frm", __("GSTR-3B Form"), form_html(), "#1e3a8a"]);
		if (d.outward) tabs.push(["out", __("Outward Supplies 3.1 / 3.2 ({0})", [d.outward.documents]), outward_html(), "#0f766e"]);
		if (d.itc_rows) tabs.push(["itc", __("ITC & Purchases — Table 4 / 5 ({0})", [new Set(d.itc_rows.map((r) => r.doctype + r.name)).size]), itc_html(), "#7c2d12"]);
		groups.forEach((g, i) => tabs.push(["g" + i, `${CAT[g.category] ? CAT[g.category].short : g.category} ${g.rate}`, group_html(g)]));
		if (dn_groups.length) tabs.push(["dn", __("Debit Notes ({0})", [new Set(v.rate_rows.filter((r) => r.is_return).map((r) => r.name)).size]), debit_notes_html(v, dn_groups), "#991b1b"]);
		tabs.push(["inv", __("All Invoices ({0})", [v.invoices.length]), invoices_html(v)]);
		tabs.push(["itm", __("Items ({0})", [v.items.length]), items_html(v)]);
		tabs.push(["fig", __("Purchase Rows Explained"), figures_html(v)]);
		if (v.checks.length) tabs.push(["chk", __("Check Before Filing ({0})", [v.checks.length]), checks_html(v), errors ? "#b91c1c" : "#b45309"]);
		if (d.others.length) tabs.push(["oth", __("Journal Entries & BoE ({0})", [d.others.length]), others_html()]);
		if (v.excluded.length) tabs.push(["exc", __("Not in GSTR-3B ({0})", [v.excluded.length]), excluded_html(v)]);

		const $nav = $('<ul class="nav nav-tabs" style="flex-wrap:wrap;"></ul>');
		const $content = $('<div style="border:1px solid #dee2e6;border-top:0;padding:14px;overflow-x:auto;"></div>');
		tabs.forEach(([id, label, html, color], i) => {
			$nav.append(`<li class="nav-item"><a class="nav-link${i ? "" : " active"}" data-pane="${id}" href="#"
				style="${color ? `color:${color};font-weight:600;` : ""}">${esc(label)}</a></li>`);
			$content.append(`<div class="g3p-pane" data-pane="${id}" style="${i ? "display:none;" : ""}">${html}</div>`);
		});
		$body.append($nav).append($content);
		$nav.on("click", "a.nav-link", function (e) { e.preventDefault(); show($(this).data("pane")); });
		$content.on("click", ".g3p-jump", function (e) {
			e.preventDefault();
			const sec = $(this).data("sec"), osec = $(this).data("osec");
			if (sec) { $content.find(".g3p-inv-sec").val(sec); draw_invoices(v); }
			if (osec !== undefined) { $content.find(".g3p-of").val(""); $content.find(".g3p-of-sec").val(osec); draw_outward(); }
			const isec = $(this).data("isec");
			if (isec !== undefined) { $content.find(".g3p-if").val(""); $content.find(".g3p-if-sec").val(isec); draw_itc(); }
			show($(this).data("pane"));
		});
		$content.on("input change", ".g3p-inv-sec, .g3p-inv-q", () => draw_invoices(v));
		$content.on("input", ".g3p-itm-q", () => draw_items(v));
		$content.on("input change", ".g3p-of", () => draw_outward());
		$content.on("click", ".g3p-of-reset", (e) => { e.preventDefault(); $content.find(".g3p-of").val(""); draw_outward(); });
		draw_invoices(v);
		draw_items(v);
		draw_outward();
		$content.on("input change", ".g3p-if", () => draw_itc());
		$content.on("click", ".g3p-if-reset", (e) => { e.preventDefault(); $content.find(".g3p-if").val(""); draw_itc(); });
		draw_itc();

		function show(id) {
			$nav.find(".nav-link").removeClass("active");
			$nav.find(`[data-pane="${id}"]`).addClass("active");
			$content.find(".g3p-pane").hide();
			$content.find(`.g3p-pane[data-pane="${id}"]`).show();
		}
	}

	function summary_html(v, groups) {
		const d = DATA, inv = sum(v.rate_rows.filter((r) => !r.is_return)), dn = sum(v.rate_rows.filter((r) => r.is_return)), net = sum(v.rate_rows);
		const s4c = d.summary.find((s) => s.key === "4C") || {};
		const net_itc = ["iamt", "camt", "samt", "csamt"].reduce((a, k) => a + flt(s4c[k]), 0);
		const fig = d.saved_form && d.saved_form.figures && d.saved_form.figures["4C"];
		const match = fig ? Object.keys(fig).every((k) => Math.abs(flt(s4c[k]) - flt(fig[k])) <= 0.01) : null;
		const cards = '<div style="display:flex;flex-wrap:wrap;gap:10px;margin-bottom:14px;">' +
			card(__("Purchase Invoices ({0})", [inv.count]), money(inv.taxable), __("GST: {0}", [money(inv.total_tax)]), "#f0fdf4", "#bbf7d0", "#166534") +
			card(__("Less: Debit Notes ({0})", [dn.count]), money(dn.taxable), __("GST: {0}", [money(dn.total_tax)]), "#fef2f2", "#fecaca", "#991b1b") +
			card(__("Net Taxable ({0} Docs)", [net.count]), money(net.taxable),
				net.rows !== net.count ? __("{0} documents ({1} rate entries)", [net.count, net.rows]) : __("Purchases before GST"), "#eff6ff", "#bfdbfe", "#1e3a8a") +
			card(__("Total GST (Books)"), money(net.total_tax),
				__("CGST {0} · SGST {1} · IGST {2}", [money(net.cgst), money(net.sgst), money(net.igst)]) + "<br>" +
				__("ITC claimable {0} · not claimable {1}", [money(net.itc), money(net.no_itc)]), "#f8fafc", "#cbd5e1", "#0f172a") +
			card(__("Net ITC 4(C) — to file"), money(net_itc),
				(match === null ? __("No saved GSTR-3B form to compare") : match ? "✓ " + __("Matches the saved GSTR-3B form") : "✗ " + __("Saved GSTR-3B form differs: save it again")) +
				(v.filtered ? "<br>" + __("Whole period (filters not applied)") : ""), "#eef2ff", "#c7d2fe", "#3730a3") +
			"</div>";

		const hdr = ["#", __("Category"), __("GST Rate"), __("Invoices"), __("Invoice Taxable"), __("Debit Notes"), __("Debit Note Taxable"),
			__("Net Taxable")].concat(tax_hdr());
		const rows = groups.map((g, i) => tr([
			i + 1, `<a href="#" class="g3p-jump" data-pane="g${i}" style="font-weight:600;">${chip(g.category)}</a>`, `<b>${esc(g.rate)}</b>`,
			g.inv.count, money(g.inv.taxable), g.dn.count, money(g.dn.taxable), `<b>${money(g.net.taxable)}</b>`,
		].concat(tax_cells(g.net, true)), "", [0, 2, 3, 5]));
		const foot = [tr(["", "", __("Grand Total"), inv.count, money(inv.taxable), dn.count, money(dn.taxable), money(net.taxable)]
			.concat(tax_cells(net)), "font-weight:700;background:#d6e4f0;", [0, 2, 3, 5])];
		let notes = "";
		if (net.rows !== net.count) {
			notes += `<div class="text-muted small mt-2">${__("Note: {0} document(s) give {1} rate-wise rows because an invoice with lines at two GST rates is in both rate groups.", [net.count, net.rows])}</div>`;
		}
		// debit notes on their own, by category × rate
		const dn_groups = groups.filter((g) => g.dn.count);
		if (dn_groups.length) {
			const dh = [__("Category"), __("GST Rate"), __("Debit Notes"), __("Taxable Value")].concat(tax_hdr());
			const drows = dn_groups.map((g) => tr([chip(g.category), `<b>${esc(g.rate)}</b>`, g.dn.count, money(g.dn.taxable)].concat(tax_cells(g.dn, true)), "", [1, 2]));
			const dfoot = [tr([__("Total Debit Notes"), "", dn.count, money(dn.taxable)].concat(tax_cells(dn)), "font-weight:700;background:#fbe3e3;color:#991b1b;", [2])];
			notes += section_title(__("Debit Notes (Purchase Returns) — less from purchases"), "#991b1b",
				`<a href="#" class="g3p-jump" data-pane="dn">${__("View all debit notes →")}</a>`) + table(dh, drows, dfoot);
		}
		notes += reconciliation_html(v);
		const errs = v.checks.filter((c) => c.severity === __("Error")).length;
		if (v.checks.length) {
			notes += `<div style="margin-top:12px;padding:10px 14px;border-radius:8px;background:${errs ? "#fef2f2" : "#fffbeb"};border:1px solid ${errs ? "#fecaca" : "#fde68a"};">
				<b style="color:${errs ? "#991b1b" : "#92400e"};">⚠ ${__("{0} thing(s) to correct before filing ({1} error(s), {2} warning(s))", [v.checks.length, errs, v.checks.length - errs])}</b>
				· <a href="#" class="g3p-jump" data-pane="chk">${__("View →")}</a></div>`;
		}
		notes += `<div style="margin-top:12px;display:flex;justify-content:space-between;align-items:center;">
			<span class="text-muted small">${__("Registered = supplier with GSTIN · RCM = we pay the GST (reverse charge) · Comp = composition supplier (no GST) · Unreg = no GSTIN · Import = overseas. Debit notes count as minus.")}</span>
			<a href="#" class="g3p-jump small" data-pane="${d.form ? "frm" : "fig"}" style="font-weight:600;white-space:nowrap;">${__("GSTR-3B Form to file →")}</a></div>`;
		return cards + section_title(__("Purchases by Supplier Category and GST Rate"), "#1e3a8a") + table(hdr, rows, foot) + notes;
	}

	// purchases whose GST is not claimed in 4(A): Table 5 (no GST) and what GSTR-3B leaves out, by reason
	function reconciliation_html(v) {
		const rows = [], t = { docs: 0, value: 0, gst: 0 };
		const add = (label, where, docs, value, gst, color, pane) => {
			if (!docs) return;
			rows.push(tr([`<span style="color:${color};font-weight:600;">${esc(label)}</span>`, where, docs, money(value), money(gst),
				pane ? `<a href="#" class="g3p-jump small" data-pane="${pane.p}" ${pane.s ? `data-sec="${pane.s}"` : ""}>${__("View →")}</a>` : ""], "", [1, 2, 5]));
			t.docs += docs; t.value += value; t.gst += gst;
		};
		const nil = v.invoices.filter((r) => r.sections && r.sections["5GST"]);
		const non = v.invoices.filter((r) => r.sections && r.sections["5NONGST"]);
		add(__("Nil-rated / exempt / composition purchases"), __("Table 5"), nil.length, nil.reduce((a, r) => a + flt(r.nil_exempt), 0), 0,
			"#1e3a8a", { p: "inv", s: "5GST" });
		add(__("Non-GST purchases"), __("Table 5"), non.length, non.reduce((a, r) => a + flt(r.non_gst), 0), 0, "#1e3a8a", { p: "inv", s: "5NONGST" });
		const by = {};
		v.excluded.forEach((e) => {
			const b = (by[e.reason] = by[e.reason] || { docs: 0, value: 0, gst: 0 });
			b.docs += 1; b.value += flt(e.invoice_total); b.gst += flt(e.total_gst);
		});
		Object.keys(by).forEach((k) => add(k, __("Not in GSTR-3B"), by[k].docs, by[k].value, by[k].gst, "#92400e", { p: "exc" }));
		if (!rows.length) {
			rows.push(`<tr><td colspan="6" class="text-muted">${__("Nothing outside ITC: every purchase document is in GSTR-3B table 4(A).")}</td></tr>`);
		}
		return section_title(__("Purchases outside ITC (Reconciliation Breakdown)"), "#1f4e78") +
			table([__("Category"), __("GSTR-3B Table"), __("Docs"), __("Value / Taxable"), __("GST"), ""], rows,
				t.docs ? [tr([__("Total"), "", t.docs, money(t.value), money(t.gst), ""], "font-weight:700;background:#d6e4f0;", [1, 2])] : []);
	}

	// CGST / SGST / IGST, Cess only when some purchase has cess, Total GST, and ITC claimable / not only when some GST
	// is not claimable — so the tables fit a laptop screen
	function tax_hdr() {
		return [__("CGST"), __("SGST"), __("IGST")].concat(SHOW.cess ? [__("Cess")] : []).concat([__("Total GST")])
			.concat(SHOW.itc ? [__("ITC Claimable"), __("Not Claimable")] : []);
	}
	function tax_cells(s, bold) {
		return [money(s.cgst), money(s.sgst), money(s.igst)].concat(SHOW.cess ? [money(s.cess)] : [])
			.concat([bold ? `<b>${money(s.total_tax)}</b>` : money(s.total_tax)]).concat(SHOW.itc ? [money(s.itc), money(s.no_itc)] : []);
	}

	function section_title(text, color, right) {
		return `<div style="display:flex;justify-content:space-between;align-items:flex-end;margin:18px 0 6px;">
			<b style="color:${color};font-size:13px;">${text}</b>${right ? `<span class="small" style="font-weight:600;">${right}</span>` : ""}</div>`;
	}

	// the whole GSTR-3B form (sales and purchase side) as India Compliance works it out — whole period
	function form_html() {
		const f = DATA.form;
		if (f.error) {
			return `<div style="padding:10px 14px;border-radius:8px;background:#fef2f2;border:1px solid #fecaca;color:#991b1b;">
				${__("The GSTR-3B form could not be worked out")}: ${esc(f.error)}</div>`;
		}
		const has_docs = (key) => DATA.invoices.some((r) => r.sections && r.sections[key]);
		const has_others = (key) => DATA.others.some((o) => o.section === key);
		let html = `<div style="text-align:center;margin-bottom:4px;"><b style="font-size:16px;color:#1e3a8a;">${__("GSTR-3B Form")}</b></div>
			<div style="display:flex;justify-content:space-between;flex-wrap:wrap;gap:6px;margin-bottom:6px;">
				<span><b>${__("GSTIN")}:</b> ${esc(DATA.company_gstin)}</span>
				<span><b>${__("Period")}:</b> ${esc(DATA.month_or_quarter)} ${esc(DATA.year)} (${esc(f.ret_period)})</span></div>
			<div class="text-muted small" style="margin-bottom:8px;">${__("Worked out now with India Compliance's GSTR 3B Report rules, for the whole period (nothing saved; the filters above don't change it). Grey cells are not asked on the form. Click a row to see its documents.")}</div>`;
		if (f.missing && f.missing.length) {
			html += `<div style="margin-bottom:10px;padding:8px 12px;border-radius:8px;background:#fef2f2;border:1px solid #fecaca;color:#991b1b;">
				<b>${__("Left out of the form — Place of Supply missing ({0})", [f.missing.length])}:</b> ${f.missing.map((m) => link(m.doctype, m.name)).join(", ")}</div>`;
		}
		f.sections.forEach((s) => {
			html += section_title(`${esc(s.no)}&nbsp;&nbsp;${esc(s.title)}`, "#1e3a8a");
			const rows = s.rows.map((row) => {
				let label = esc(row.label);
				if (row.key && label && DATA.itc_rows && ITC_KEYS.includes(row.key)) {
					label = `<a href="#" class="g3p-jump" data-pane="itc" data-isec="${row.key}">${label}</a>`;
				} else if (row.key && label && DATA.outward && OUT_KEYS.includes(row.key)) {
					label = `<a href="#" class="g3p-jump" data-pane="out" data-osec="${row.key}">${label}</a>`;
				} else if (row.key && row.key !== "4C" && (has_docs(row.key) || has_others(row.key))) {
					label = `<a href="#" class="g3p-jump" data-pane="${has_docs(row.key) ? "inv" : "oth"}" data-sec="${row.key}">${label}</a>`;
				}
				if (row.head || row.total) label = `<b>${label}</b>`;
				const style = row.total ? "background:#d6e4f0;font-weight:700;" : row.head ? "background:#f2f6fa;" : "";
				const cells = row.cells.map((c) => c === null ? { grey: 1 } : (typeof c === "number" ? money(c) : esc(c)));
				return `<tr style="${style}"><td style="${row.indent ? "padding-left:22px;" : ""}">${label}</td>` + cells.map((c) => c && c.grey
					? '<td style="background:#d9d9d9;"></td>'
					: `<td style="text-align:right;white-space:nowrap;">${c}</td>`).join("") + "</tr>";
			});
			const th = s.headers.map((h, i) => `<th style="${i ? "text-align:right;width:15%;" : ""}white-space:nowrap;background:#e8f0fa;color:#1e3a8a;">${esc(h)}</th>`).join("");
			html += `<table class="table table-bordered table-sm" style="font-size:12.5px;margin-bottom:4px;"><thead><tr>${th}</tr></thead><tbody>${rows.join("")}</tbody></table>`;
		});
		return html;
	}

	// ------------------------------------------------------------------ outward supplies (3.1 / 3.1.1 / 3.2)
	const OUT_KEYS = ["3.1(a)", "3.1(b)", "3.1(c)", "3.1(e)", "3.1.1(ii)", "3.2"];
	const OUT_TYPES = ["Invoice", "POS Day-Close", "POS Invoice", "Debit Note", "Credit Note", "Advance received", "Advance adjusted"];
	const OSUM = (rows) => {
		const t = { txval: 0, iamt: 0, camt: 0, samt: 0, csamt: 0, total_gst: 0, inv: 0 };
		rows.forEach((r) => { Object.keys(t).forEach((k) => { t[k] += flt(k === "inv" ? r.invoice_value_once : r[k]); }); });
		t.docs = new Set(rows.map((r) => r.doctype + r.name)).size;
		return t;
	};
	const in_sec = (r, sec) => sec === "3.2" ? r.in_32 : r.section === sec;
	const OUT_LABELS = {
		"3.1(a)": __("3.1(a) Sales with GST"),
		"3.1(b)": __("3.1(b) Export / SEZ sales (zero rated)"),
		"3.1(c)": __("3.1(c) Sales with no GST (nil rated / exempt)"),
		"3.1(e)": __("3.1(e) Non-GST sales"),
		"3.1.1(ii)": __("3.1.1(ii) Sales through e-commerce operator"),
		"3.2": __("3.2 Other-state sales to customers without GSTIN (already inside 3.1(a))"),
	};
	const OUT_HELP = {
		"3.1(a)": __("Invoices + POS day-close − credit notes + advances"),
		"3.1(b)": __("Lines marked Zero-Rated"),
		"3.1(c)": __("Lines marked Nil-Rated or Exempted"),
		"3.1(e)": __("Lines marked Non-GST"),
		"3.1.1(ii)": __("Reverse-charge sales via an e-commerce operator"),
		"3.2": __("Shown separately on the return, not added again"),
	};

	const OUT_TAX_NAME = { txval: __("Taxable"), iamt: __("IGST"), camt: __("CGST"), samt: __("SGST"), csamt: __("Cess") };

	function outward_html() {
		const o = DATA.outward, ft = (DATA.form && DATA.form.outward_totals) || {};
		const labels = OUT_LABELS;
		const ok = (sec, t) => {
			const f = ft[sec];
			if (!f) return "";
			const bad = Object.keys(f).filter((k) => Math.abs(flt(t[k]) - flt(f[k])) > 0.05);
			return bad.length ? `<span style="color:#991b1b;font-weight:600;">✗ ${__("No — return shows")} ${bad.map((k) => `${OUT_TAX_NAME[k]} ${money(f[k])}`).join(", ")}</span>`
				: `<span style="color:#166534;font-weight:600;">✓ ${__("Yes")}</span>`;
		};
		const srows = OUT_KEYS.map((sec) => {
			const t = OSUM(o.rows.filter((r) => in_sec(r, sec)));
			return tr([`<a href="#" class="g3p-jump" data-pane="out" data-osec="${sec}" style="font-weight:600;">${esc(labels[sec])}</a>`
				+ `<div class="text-muted" style="font-size:11px;">${esc(OUT_HELP[sec])}</div>`,
				t.docs, money(t.txval), money(t.iamt), money(t.camt), money(t.samt), money(t.csamt), ok(sec, t),
				t.docs ? `<a href="#" class="g3p-jump" data-pane="out" data-osec="${sec}">${__("See invoices ↓")}</a>` : ""], "", [1]);
		});
		// what each row is made of, by document type
		const mrows = [];
		Object.keys(labels).filter((s) => s !== "3.2").forEach((sec) => {
			const rs = o.rows.filter((r) => r.section === sec);
			if (!rs.length) return;
			OUT_TYPES.concat([...new Set(rs.map((r) => r.doc_type))].filter((x) => !OUT_TYPES.includes(x))).forEach((ty) => {
				const t = OSUM(rs.filter((r) => r.doc_type === __(ty) || r.doc_type === ty));
				if (!t.docs) return;
				mrows.push(tr([esc(labels[sec]), esc(__(ty)), t.docs, money(t.txval), money(t.iamt), money(t.camt), money(t.samt), money(t.csamt)], "", [2]));
			});
			const t = OSUM(rs);
			mrows.push(tr([`<b>${esc(labels[sec])}</b>`, `<b>${__("Total")}</b>`, t.docs, money(t.txval), money(t.iamt), money(t.camt), money(t.samt), money(t.csamt)],
				"font-weight:700;background:#ecfdf5;", [2]));
		});
		const opts = (cls, all, vals) => `<select class="form-control input-xs g3p-of ${cls}" style="max-width:220px;">
			<option value="">${esc(all)}</option>${vals.map((x) => `<option value="${esc(x.v != null ? x.v : x)}">${esc(x.l != null ? x.l : x)}</option>`).join("")}</select>`;
		const uniq = (k) => [...new Set(o.rows.map((r) => r[k]).filter(Boolean))].sort();
		const rates = [...new Set(o.rows.map((r) => r.rate))].sort((a, b) => {
			const sa = (o.rows.find((r) => r.rate === a) || {}).rate_sort, sb = (o.rows.find((r) => r.rate === b) || {}).rate_sort;
			return sa - sb;
		});
		const step = (n, head, sub, right) => step_head(n, head, sub, right, "#0f766e");
		return `<div style="padding:10px 14px;border-radius:8px;background:#f0fdfa;border:1px solid #99f6e4;color:#115e59;">
				<b>${__("Sales side of GSTR-3B — where each amount comes from")}</b>
				<ul style="margin:6px 0 0 18px;padding:0;">
					<li>${__("Counted: submitted sales invoices, POS day-close invoices and credit notes of this month, for this GSTIN.")}</li>
					<li>${__("Credit notes are <b>minus</b> (shown in red). Advances received are plus, advances adjusted are minus.")}</li>
					<li>${__("Each line goes to a row by its GST Treatment on the invoice: Taxable → 3.1(a), Zero-Rated → 3.1(b), Nil-Rated / Exempted → 3.1(c), Non-GST → 3.1(e).")}</li>
					<li>${__("Always the whole month. The Supplier / Category / Rate filters at the top are for purchases and do not change this tab.")}</li>
				</ul></div>`
			+ step(1, __("The amounts on the return"), __("Each row of GSTR-3B 3.1 / 3.2, worked out from the invoices, and whether it equals the return."))
			+ table([__("GSTR-3B Row"), __("No. of Docs"), __("Taxable Value"), __("IGST"), __("CGST"), __("SGST"), __("Cess"), __("Same as the return?"), ""], srows, [])
			+ step(2, __("What each amount is made of"), __("Each row split by the kind of document: invoices, POS day-close, credit notes, advances."))
			+ table([__("GSTR-3B Row"), __("Document Type"), __("No. of Docs"), __("Taxable Value"), __("IGST"), __("CGST"), __("SGST"), __("Cess")], mrows, [])
			+ step(3, __("Every invoice behind the amounts"), __("Pick a filter to see only what you need. The total row at the bottom always follows the filters."),
				`<a href="#" class="g3p-of-reset">${__("Clear filters")}</a>`)
			+ `<div style="display:flex;gap:8px;margin-bottom:8px;flex-wrap:wrap;">
				${opts("g3p-of-sec", __("GSTR-3B Row: All"), OUT_KEYS.map((k) => ({ v: k, l: labels[k] })))}
				${opts("g3p-of-type", __("Document Type: All"), [...new Set(o.rows.map((r) => r.doc_type))])}
				${opts("g3p-of-cat", __("Customer Type: All"), uniq("gst_category"))}
				${opts("g3p-of-rate", __("GST %: All"), rates)}
				${opts("g3p-of-supply", __("Same / Other State: All"), [{ v: __("Intra-State"), l: __("Same state (Intra-State)") }, { v: __("Inter-State"), l: __("Other state (Inter-State)") }])}
				${opts("g3p-of-pos", __("State: All"), uniq("place_of_supply"))}
				${opts("g3p-of-src", __("Store / HO: All"), uniq("source"))}
				${opts("g3p-of-einv", __("e-Invoice: All"), [{ v: "yes", l: __("e-Invoice: IRN generated") }, { v: "no", l: __("e-Invoice: no IRN") }])}
				<input type="date" class="form-control input-xs g3p-of g3p-of-from" style="max-width:150px;" title="${__("From date")}">
				<input type="date" class="form-control input-xs g3p-of g3p-of-to" style="max-width:150px;" title="${__("To date")}">
				<input class="form-control input-xs g3p-of g3p-of-cust" style="max-width:220px;" placeholder="${__("Customer name / ID")}">
				<input class="form-control input-xs g3p-of g3p-of-q" style="max-width:280px;" placeholder="${__("Search invoice, GSTIN, against, HSN, IRN")}">
			</div><div class="g3p-out-table g3p-sticky" style="max-height:65vh;overflow:auto;border:1px solid #dee2e6;"></div>`;
	}

	function draw_outward() {
		const $p = $body.find(".g3p-out-table");
		if (!$p.length || !DATA.outward) return;
		const val = (c) => ($body.find(".g3p-of-" + c).val() || "").trim();
		const f = { sec: val("sec"), type: val("type"), cat: val("cat"), rate: val("rate"), supply: val("supply"), pos: val("pos"),
			src: val("src"), einv: val("einv"), from: val("from"), to: val("to"), cust: val("cust").toLowerCase(), q: val("q").toLowerCase() };
		const words = (s) => s.split(/\s+/).filter(Boolean);
		const rows = DATA.outward.rows.filter((r) => (!f.sec || in_sec(r, f.sec)) && (!f.type || r.doc_type === f.type)
			&& (!f.cat || r.gst_category === f.cat) && (!f.rate || r.rate === f.rate) && (!f.supply || r.supply === f.supply)
			&& (!f.pos || r.place_of_supply === f.pos) && (!f.src || r.source === f.src)
			&& (!f.einv || (f.einv === "yes" ? !!r.irn : !r.irn)) && (!f.from || r.posting_date >= f.from) && (!f.to || r.posting_date <= f.to)
			&& words(f.cust).every((w) => `${r.customer} ${r.customer_name}`.toLowerCase().includes(w))
			&& words(f.q).every((w) => [r.name, r.gstin, r.return_against, r.hsn, r.irn].join(" ").toLowerCase().includes(w)));
		const t = OSUM(rows);
		// amounts first (right after the customer), the details after them
		const hdr = ["#", __("Return Row"), __("Invoice No."), __("Type"), __("Date"), __("Customer"),
			__("Taxable Value"), __("IGST"), __("CGST"), __("SGST"), __("Cess"), __("Total GST"), __("Invoice Value"),
			__("GST %"), __("Customer GSTIN"), __("Customer Type"), __("State (Place of Supply)"), __("Same / Other State"),
			__("Store / HO"), __("Against Invoice"), __("HSN/SAC"), __("Lines"), __("e-Invoice"), __("Note")];
		const MAX = 3000;
		const body = rows.slice(0, MAX).map((r, i) => tr([
			i + 1, nw(esc(r.section)) + (r.in_32 ? ` <span title="${esc(__("Also in 3.2"))}" style="font-size:10px;color:#0f766e;font-weight:700;">+3.2</span>` : ""),
			link(r.doctype, r.name), r.txval < 0 ? `<span style="color:#991b1b;font-weight:600;">${esc(r.doc_type)}</span>` : esc(r.doc_type),
			nw(date(r.posting_date)),
			`<div style="max-width:260px;overflow:hidden;text-overflow:ellipsis;" title="${esc(r.customer_name || r.customer)}">${esc(r.customer_name || r.customer)}</div>${r.customer && r.customer_name && r.customer !== r.customer_name ? `<div class="text-muted" style="font-size:11px;">${esc(r.customer)}</div>` : ""}`,
			money(r.txval), money(r.iamt), money(r.camt), money(r.samt), money(r.csamt), `<b>${money(r.total_gst)}</b>`,
			r.invoice_value_once ? money(r.invoice_value_once) : (r.invoice_total ? `<span class="text-muted" title="${esc(__("Same invoice as the row above (another GST rate)"))}">〃</span>` : ""),
			nw(esc(r.rate)), nw(esc(r.gstin)), esc(r.gst_category), nw(esc(r.place_of_supply)), nw(esc(r.supply)), esc(r.source),
			r.return_against ? link("Sales Invoice", r.return_against) : "", esc(r.hsn), r.lines,
			r.irn ? `<span style="color:#166534;" title="${esc(r.irn)}">✓ IRN</span>` : "",
			r.note ? `<span style="color:#b45309;">${esc(r.note)}</span>` : "",
		], r.txval < 0 ? "background:#fef2f2;" : "", [0, 13, 21]));
		const foot = [tr(["", __("Total"), "", "", "", __("{0} documents ({1} rows)", [t.docs, rows.length]),
			money(t.txval), money(t.iamt), money(t.camt), money(t.samt), money(t.csamt), money(t.total_gst), money(t.inv),
			"", "", "", "", "", "", "", "", "", "", ""], "font-weight:700;background:#d6e4f0;", [0])];
		$p.html((rows.length > MAX ? `<div class="text-muted small mb-1">${__("Showing the first {0} of {1} rows; the totals are for all of them. Narrow with the filters, or Export Excel.", [MAX, rows.length])}</div>` : "")
			+ table(hdr, body, foot));
	}

	function step_head(n, head, sub, right, color) {
		return `<div style="display:flex;justify-content:space-between;align-items:flex-end;margin:20px 0 6px;gap:8px;">
			<div><span style="display:inline-block;background:${color};color:#fff;border-radius:50%;width:22px;height:22px;text-align:center;line-height:22px;font-weight:700;margin-right:6px;">${n}</span>
			<b style="font-size:14px;color:${color};">${head}</b>
			<div class="text-muted" style="font-size:12px;margin:2px 0 0 30px;">${sub}</div></div>${right ? `<span class="small" style="font-weight:600;white-space:nowrap;">${right}</span>` : ""}</div>`;
	}

	// ------------------------------------------------------------------ ITC & purchases (3.1(d), Table 4, Table 5)
	const ITC_KEYS = ["3.1(d)", "4A1", "4A2", "4A3", "4A4", "4A5", "4B1", "4B2", "4C", "4D1", "4D2", "5GST", "5NONGST"];
	const ITC_COLOR = "#7c2d12";
	const ISUM = (rows) => {
		const t = { value: 0, intra: 0, inter: 0, iamt: 0, camt: 0, samt: 0, csamt: 0, total: 0 };
		rows.forEach((r) => Object.keys(t).forEach((k) => { t[k] += flt(r[k]); }));
		t.docs = new Set(rows.map((r) => r.doctype + r.name)).size;
		return t;
	};
	const is_value_row = (k) => k === "3.1(d)" || k.startsWith("5");
	const is_5 = (k) => k.startsWith("5");

	function itc_html() {
		const d = DATA, rows = d.itc_rows, ft = (d.form && d.form.inward_totals) || {};
		const labels = {};
		rows.forEach((r) => { labels[r.section] = r.section_label; });
		d.summary.forEach((s) => { labels[s.key] = (d.itc_labels || {})[s.key] || labels[s.key] || s.label; });
		const ok = (key, s) => {
			const f = ft[key];
			if (!f) return "";
			const bad = Object.keys(f).filter((k) => Math.abs(flt(s[k]) - flt(f[k])) > 0.05);
			return bad.length ? `<span style="color:#991b1b;font-weight:600;">✗ ${__("No — return shows")} ${bad.map((k) => `${ITC_TAX_NAME[k] || k} ${money(f[k])}`).join(", ")}</span>`
				: `<span style="color:#166534;font-weight:600;">✓ ${__("Yes")}</span>`;
		};
		const srows = d.summary.map((s) => {
			const k = s.key, net = k === "4C", has = rows.some((r) => r.section === k);
			const val = k === "3.1(d)" ? s.txval : is_5(k) ? flt(s.intra) + flt(s.inter) : null;
			const val_html = val === null ? "" : money(val) + (is_5(k) && val ? `<div class="text-muted" style="font-size:11px;">${__("Same state {0} · Other state {1}", [money(s.intra), money(s.inter)])}</div>` : "");
			return tr([
				(has ? `<a href="#" class="g3p-jump" data-pane="itc" data-isec="${k}" style="font-weight:600;">${esc(labels[k])}</a>` : `<span style="font-weight:600;">${esc(labels[k])}</span>`)
				+ `<div class="text-muted" style="font-size:11px;">${esc(s.help || "")}</div>`,
				net ? "" : s.docs, val_html,
				is_5(k) ? "" : money(s.iamt), is_5(k) ? "" : money(s.camt), is_5(k) ? "" : money(s.samt), is_5(k) ? "" : money(s.csamt),
				ok(k, s), has ? `<a href="#" class="g3p-jump" data-pane="itc" data-isec="${k}">${__("See bills ↓")}</a>` : "",
			], net ? "font-weight:700;background:#fff7ed;" : "", [1]);
		});
		// what each row is made of: document type × supplier type
		const mrows = [];
		ITC_KEYS.filter((k) => k !== "4C").forEach((k) => {
			const rs = rows.filter((r) => r.section === k);
			if (!rs.length) return;
			const groups = {};
			rs.forEach((r) => { const g = r.doc_type + "||" + (r.category || ""); (groups[g] = groups[g] || []).push(r); });
			Object.keys(groups).sort().forEach((g) => {
				const [ty, cat] = g.split("||"), t = ISUM(groups[g]);
				mrows.push(tr([esc(labels[k]), esc(ty), cat ? chip(cat) : "", t.docs, is_value_row(k) ? money(t.value) : "",
					money(t.iamt), money(t.camt), money(t.samt), money(t.csamt)], "", [3]));
			});
			const t = ISUM(rs);
			mrows.push(tr([`<b>${esc(labels[k])}</b>`, `<b>${__("Total")}</b>`, "", t.docs, is_value_row(k) ? money(t.value) : "",
				money(t.iamt), money(t.camt), money(t.samt), money(t.csamt)], "font-weight:700;background:#fff7ed;", [3]));
		});
		if (!mrows.length) mrows.push(`<tr><td colspan="9" class="text-muted">${__("No purchase documents in GSTR-3B for this period.")}</td></tr>`);

		const opts = (cls, all, vals) => `<select class="form-control input-xs g3p-if ${cls}" style="max-width:240px;">
			<option value="">${esc(all)}</option>${vals.map((x) => `<option value="${esc(x.v != null ? x.v : x)}">${esc(x.l != null ? x.l : x)}</option>`).join("")}</select>`;
		const uniq = (k) => [...new Set(rows.map((r) => r[k]).filter(Boolean))].sort();
		const used = ITC_KEYS.filter((k) => rows.some((r) => r.section === k));
		return `<div style="padding:10px 14px;border-radius:8px;background:#fff7ed;border:1px solid #fed7aa;color:#7c2d12;">
				<b>${__("Purchase side of GSTR-3B — where each amount comes from")}</b>
				<ul style="margin:6px 0 0 18px;padding:0;">
					<li>${__("Counted: submitted purchase bills of this month booked under this GSTIN, from suppliers whose GSTIN is not ours; ITC reversal / reclaim journal entries; Bills of Entry.")}</li>
					<li>${__("4(A)(5) is the GST on ordinary purchase bills (ITC Classification \"All Other ITC\"): IGST from other-state suppliers, CGST + SGST from Karnataka suppliers. Debit notes (purchase returns) are <b>minus</b>, shown in red.")}</li>
					<li>${__("4(C) = 4(A) − 4(B) is the ITC you can set off against the GST on sales. Table 5 is purchases with no GST (nil / exempt / composition / unregistered).")}</li>
					<li>${__("Always the whole month. The Supplier / Category / Rate filters at the top don't change this tab.")}</li>
				</ul></div>`
			+ step_head(1, __("The amounts on the return"), __("Each purchase row of GSTR-3B (3.1(d), 4 and 5), worked out from the bills, and whether it equals the return."), "", ITC_COLOR)
			+ table([__("GSTR-3B Row"), __("No. of Docs"), __("Value"), __("IGST"), __("CGST"), __("SGST"), __("Cess"), __("Same as the return?"), ""], srows, [])
			+ step_head(2, __("What each amount is made of"), __("Each row split by document type (invoice, debit note, journal entry, bill of entry) and supplier type."), "", ITC_COLOR)
			+ table([__("GSTR-3B Row"), __("Document Type"), __("Supplier Type"), __("No. of Docs"), __("Value"), __("IGST"), __("CGST"), __("SGST"), __("Cess")], mrows, [])
			+ step_head(3, __("Every bill behind the amounts"), __("Pick a filter to see only what you need. The total row at the bottom always follows the filters. A bill in two rows (e.g. 4(A)(5) and 5) shows once per row."),
				`<a href="#" class="g3p-if-reset">${__("Clear filters")}</a>`, ITC_COLOR)
			+ `<div style="display:flex;gap:8px;margin-bottom:8px;flex-wrap:wrap;">
				${opts("g3p-if-sec", __("GSTR-3B Row: All"), used.map((k) => ({ v: k, l: labels[k] })))}
				${opts("g3p-if-type", __("Document Type: All"), uniq("doc_type"))}
				${opts("g3p-if-cat", __("Supplier Type: All"), uniq("category"))}
				${opts("g3p-if-gcat", __("GST Category: All"), uniq("gst_category"))}
				${opts("g3p-if-itc", __("ITC Classification: All"), uniq("itc_classification"))}
				${opts("g3p-if-tax", __("Tax: All"), [{ v: "igst", l: __("With IGST (other state)") }, { v: "cgst", l: __("With CGST + SGST (same state)") }, { v: "none", l: __("No GST") }])}
				<input type="date" class="form-control input-xs g3p-if g3p-if-from" style="max-width:150px;" title="${__("From date")}">
				<input type="date" class="form-control input-xs g3p-if g3p-if-to" style="max-width:150px;" title="${__("To date")}">
				<input class="form-control input-xs g3p-if g3p-if-sup" style="max-width:220px;" placeholder="${__("Supplier name / ID")}">
				<input class="form-control input-xs g3p-if g3p-if-q" style="max-width:280px;" placeholder="${__("Search bill, supplier bill no, GSTIN, against")}">
			</div><div class="g3p-itc-table g3p-sticky" style="max-height:65vh;overflow:auto;border:1px solid #dee2e6;"></div>`;
	}

	const ITC_TAX_NAME = { txval: __("Value"), iamt: __("IGST"), camt: __("CGST"), samt: __("SGST"), csamt: __("Cess"), intra: __("Same state"), inter: __("Other state") };

	function draw_itc() {
		const $p = $body.find(".g3p-itc-table");
		if (!$p.length || !DATA.itc_rows) return;
		const val = (c) => ($body.find(".g3p-if-" + c).val() || "").trim();
		const f = { sec: val("sec"), type: val("type"), cat: val("cat"), gcat: val("gcat"), itc: val("itc"), tax: val("tax"),
			from: val("from"), to: val("to"), sup: val("sup").toLowerCase(), q: val("q").toLowerCase() };
		const words = (s) => s.split(/\s+/).filter(Boolean);
		const rows = DATA.itc_rows.filter((r) => (!f.sec || r.section === f.sec) && (!f.type || r.doc_type === f.type)
			&& (!f.cat || r.category === f.cat) && (!f.gcat || r.gst_category === f.gcat) && (!f.itc || r.itc_classification === f.itc)
			&& (!f.tax || (f.tax === "igst" ? Math.abs(flt(r.iamt)) > 0.004 : f.tax === "cgst" ? Math.abs(flt(r.camt) + flt(r.samt)) > 0.004 : Math.abs(flt(r.total)) <= 0.004))
			&& (!f.from || r.posting_date >= f.from) && (!f.to || r.posting_date <= f.to)
			&& words(f.sup).every((w) => `${r.supplier} ${r.supplier_name}`.toLowerCase().includes(w))
			&& words(f.q).every((w) => [r.name, r.bill_no, r.supplier_gstin, r.return_against].join(" ").toLowerCase().includes(w)));
		const t = ISUM(rows);
		const hdr = ["#", __("Return Row"), __("Document"), __("Type"), __("Date"), __("Supplier"), __("Supplier Bill No."),
			__("Value (3.1(d) / 5)"), __("IGST"), __("CGST"), __("SGST"), __("Cess"), __("Total GST"),
			__("Supplier GSTIN"), __("Supplier Type"), __("State (Place of Supply)"), __("ITC Classification"), __("Bill Date"), __("Against"), __("Note")];
		const body = rows.map((r, i) => {
			const neg = flt(r.total) < -0.004 || flt(r.value) < -0.004;
			return tr([
				i + 1, nw(esc(r.section_label.split(" ")[0])), link(r.doctype, r.name),
				neg ? `<span style="color:#991b1b;font-weight:600;">${esc(r.doc_type)}</span>` : esc(r.doc_type), nw(date(r.posting_date)),
				`<div style="max-width:260px;overflow:hidden;text-overflow:ellipsis;" title="${esc(r.supplier_name)}">${esc(r.supplier_name)}</div>${r.supplier && r.supplier !== r.supplier_name ? `<div class="text-muted" style="font-size:11px;">${esc(r.supplier)}</div>` : ""}`,
				esc(r.bill_no), is_value_row(r.section) ? money(r.value) : "",
				money(r.iamt), money(r.camt), money(r.samt), money(r.csamt), `<b>${money(r.total)}</b>`,
				nw(esc(r.supplier_gstin)), r.category ? chip(r.category) : "", nw(esc(r.place_of_supply)), esc(r.itc_classification),
				nw(date(r.bill_date)), r.return_against ? link("Purchase Invoice", r.return_against) : "",
				r.note ? `<span style="color:#b45309;">${esc(r.note)}</span>` : "",
			], neg ? "background:#fef2f2;" : "", [0]);
		});
		const foot = [tr(["", __("Total"), "", "", "", __("{0} documents ({1} rows)", [t.docs, rows.length]), "", money(t.value),
			money(t.iamt), money(t.camt), money(t.samt), money(t.csamt), money(t.total), "", "", "", "", "", "", ""],
			"font-weight:700;background:#d6e4f0;", [0])];
		$p.html(table(hdr, body.length ? body : [`<tr><td colspan="${hdr.length}" class="text-muted">${__("No bills match.")}</td></tr>`], foot));
	}

	// every debit note on its own, a subtotal per category × rate
	function debit_notes_html(v, dn_groups) {
		const dn_rows = v.rate_rows.filter((r) => r.is_return);
		const against = dn_rows.some((r) => r.return_against);
		const lead = ["#", __("Debit Note"), __("Date")].concat(against ? [__("Against Invoice")] : [])
			.concat([__("Supplier"), __("Supplier GSTIN"), __("Bill No"), __("GST Rate")]);
		const hdr = lead.concat([__("Taxable Value")]).concat(tax_hdr());
		const span = lead.length, money_cells = (s) => [money(s.taxable)].concat(tax_cells(s));
		const right = (cells) => cells.map((c) => `<td style="text-align:right;white-space:nowrap;">${c}</td>`).join("");
		const rows = [];
		let n = 0;
		dn_groups.forEach((g) => {
			rows.push(`<tr style="background:#f8fafc;"><td colspan="${hdr.length}">${chip(g.category)} <b style="margin-left:6px;">${esc(g.rate)}</b></td></tr>`);
			g.rows.filter((r) => r.is_return).forEach((r) => rows.push(tr([++n, link("Purchase Invoice", r.name), nw(date(r.posting_date))]
				.concat(against ? [link("Purchase Invoice", r.return_against)] : [])
				.concat([esc(r.supplier_name), nw(esc(r.supplier_gstin)), nw(esc(r.bill_no)), nw(esc(r.rate))])
				.concat(money_cells(r)), "", [0, span - 1])));
			rows.push(`<tr style="font-weight:600;background:#fbe3e3;color:#991b1b;"><td colspan="${span}">${esc(__("{0} {1} — {2} debit note(s)", [__(g.category), g.rate, g.dn.count]))}</td>`
				+ right(money_cells(g.dn)) + "</tr>");
		});
		const all = sum(dn_rows);
		const foot = [`<tr style="font-weight:700;background:#d6e4f0;"><td colspan="${span}">${esc(__("Total debit notes ({0})", [all.count]))}</td>`
			+ right(money_cells(all)) + "</tr>"];
		return `<div class="text-muted small mb-2">${__("Purchase returns booked as debit notes: they reduce purchases and ITC (amounts in brackets are minus). Use the Document filter above to see only invoices or only debit notes everywhere.")}</div>` + table(hdr, rows, foot);
	}

	function group_html(g) {
		const lead = ["#", __("Purchase Invoice"), __("Date"), __("Supplier"), __("Supplier GSTIN"), __("Bill No"), __("Bill Date"), __("Type")];
		const hdr = lead.concat([__("Taxable Value")]).concat(tax_hdr());
		const rows = g.rows.map((r, i) => tr([
			i + 1, link("Purchase Invoice", r.name), nw(date(r.posting_date)), esc(r.supplier_name), nw(esc(r.supplier_gstin)),
			nw(esc(r.bill_no)), nw(date(r.bill_date)), r.is_return ? `<span style="color:#991b1b;font-weight:600;">${esc(r.doc_type)}</span>` : esc(r.doc_type),
			money(r.taxable),
		].concat(tax_cells(r, true)), r.is_return ? "background:#fef2f2;" : "", [0]));
		const t = (label, s, style) => `<tr style="${style}"><td colspan="${lead.length}">${esc(label)}</td>`
			+ [money(s.taxable)].concat(tax_cells(s)).map((c) => `<td style="text-align:right;white-space:nowrap;">${c}</td>`).join("") + "</tr>";
		const foot = [
			t(__("Invoices ({0})", [g.inv.count]), g.inv, "font-weight:600;background:#f2f6fa;"),
			t(__("Less: Debit Notes ({0})", [g.dn.count]), g.dn, "font-weight:600;background:#fdf2f2;color:#991b1b;"),
			t(__("Net ({0} documents)", [g.net.count]), g.net, "font-weight:700;background:#d6e4f0;"),
		];
		return `<div style="margin-bottom:8px;">${chip(g.category)} <b style="margin-left:6px;">${esc(g.rate)}</b></div>` + table(hdr, rows, foot);
	}

	function invoices_html(v) {
		const used = DATA.summary.filter((s) => v.invoices.some((r) => r.sections && r.sections[s.key]));
		return `<div style="display:flex;gap:8px;margin-bottom:8px;flex-wrap:wrap;">
			<select class="form-control input-xs g3p-inv-sec" style="max-width:360px;">
				<option value="">${__("GSTR-3B Row: All")}</option>
				${used.map((s) => `<option value="${s.key}">${esc(s.label)}</option>`).join("")}
			</select>
			<input class="form-control input-xs g3p-inv-q" style="max-width:300px;" placeholder="${__("Search invoice, supplier, GSTIN, bill no")}">
		</div><div class="g3p-inv-table"></div>`;
	}

	function draw_invoices(v) {
		const $p = $body.find(".g3p-inv-table");
		if (!$p.length) return;
		const sec = $body.find(".g3p-inv-sec").val() || "";
		const q = ($body.find(".g3p-inv-q").val() || "").toLowerCase().trim();
		const rows = v.invoices.filter((r) => (!sec || (r.sections && r.sections[sec])) &&
			(!q || [r.name, r.supplier, r.supplier_name, r.supplier_gstin, r.bill_no].join(" ").toLowerCase().includes(q)));
		const keys = ["taxable_value", "camt", "samt", "iamt", "csamt", "total_gst", "invoice_total"];
		const tot = Object.fromEntries(keys.map((k) => [k, rows.reduce((a, r) => a + flt(r[k]), 0)]));
		const hdr = ["#", __("Purchase Invoice"), __("Date"), __("Category"), __("Supplier"), __("Supplier GSTIN"), __("Bill No"), __("Bill Date"),
			__("Type"), __("Place of Supply"), __("Taxable Value"), __("CGST"), __("SGST"), __("IGST"), __("Cess"), __("Total GST"),
			__("Invoice Value"), __("GSTR-3B Rows"), __("Note")];
		const body = rows.map((r, i) => tr([
			i + 1, link("Purchase Invoice", r.name), nw(date(r.posting_date)), chip(r.category), esc(r.supplier_name), nw(esc(r.supplier_gstin)),
			nw(esc(r.bill_no)), nw(date(r.bill_date)), r.doc_type === __("Debit Note") ? `<span style="color:#991b1b;font-weight:600;">${esc(r.doc_type)}</span>` : esc(r.doc_type),
			nw(esc(r.place_of_supply)), money(r.taxable_value), money(r.camt), money(r.samt), money(r.iamt), money(r.csamt),
			`<b>${money(r.total_gst)}</b>`, money(r.invoice_total), nw(esc(r.section_labels)),
			r.note ? `<span style="color:#b45309;">${esc(r.note)}</span>` : "",
		], r.doc_type === __("Debit Note") ? "background:#fef2f2;" : "", [0]));
		const foot = [tr(["", __("Total ({0})", [rows.length]), "", "", "", "", "", "", "", "", money(tot.taxable_value), money(tot.camt), money(tot.samt),
			money(tot.iamt), money(tot.csamt), money(tot.total_gst), money(tot.invoice_total), "", ""], "font-weight:700;background:#d6e4f0;", [0])];
		$p.html(table(hdr, body, foot));
	}

	function items_html() {
		return `<input class="form-control input-xs g3p-itm-q" style="max-width:320px;margin-bottom:8px;"
			placeholder="${__("Search invoice, supplier, item, HSN")}"><div class="g3p-itm-table"></div>`;
	}

	function draw_items(v) {
		const $p = $body.find(".g3p-itm-table");
		if (!$p.length) return;
		const q = ($body.find(".g3p-itm-q").val() || "").toLowerCase().trim();
		const rows = v.items.filter((r) => !q || [r.name, r.supplier_name, r.item_code, r.item_name, r.hsn, r.bill_no].join(" ").toLowerCase().includes(q));
		const keys = ["taxable_value", "camt", "samt", "iamt", "csamt"];
		const tot = Object.fromEntries(keys.map((k) => [k, rows.reduce((a, r) => a + flt(r[k]), 0)]));
		const hdr = ["#", __("Purchase Invoice"), __("Date"), __("Supplier"), __("Item"), __("HSN/SAC"), __("Qty"), __("Rate"),
			__("Taxable Value"), __("GST Rate"), __("CGST"), __("SGST"), __("IGST"), __("Cess"), __("ITC"), __("Expense Account")];
		const body = rows.map((r, i) => tr([
			i + 1, link("Purchase Invoice", r.name), nw(date(r.posting_date)), esc(r.supplier_name),
			`<b>${esc(r.item_code)}</b>${r.item_name && r.item_name !== r.item_code ? `<div class="text-muted" style="font-size:11px;">${esc(r.item_name)}</div>` : ""}`,
			nw(esc(r.hsn)), nw(`${format_number(flt(r.qty), null, 3)} ${esc(r.uom || "")}`), money(r.rate_value), money(r.taxable_value), nw(esc(r.rate)),
			money(r.camt), money(r.samt), money(r.iamt), money(r.csamt),
			r.itc ? `<span style="color:#166534;">${__("Yes")}</span>` : `<span style="color:#991b1b;">${__("No")}</span>`, esc(r.expense_account),
		], "", [0, 9, 14], [6]));
		const foot = [tr(["", __("Total ({0} lines)", [rows.length]), "", "", "", "", "", "", money(tot.taxable_value), "", money(tot.camt),
			money(tot.samt), money(tot.iamt), money(tot.csamt), "", ""], "font-weight:700;background:#d6e4f0;", [0])];
		$p.html(table(hdr, body, foot));
	}

	function figures_html(v) {
		const d = DATA, fig = (d.saved_form && d.saved_form.figures) || {};
		const hdr = [__("GSTR-3B Row"), __("What it is"), __("Docs"), __("Taxable Value"), __("Integrated Tax"), __("Central Tax"),
			__("State/UT Tax"), __("Cess"), __("Intra-State"), __("Inter-State")].concat(d.saved_form ? [__("Saved GSTR-3B Form")] : []);
		const rows = d.summary.map((s) => {
			const is5 = s.key.startsWith("5"), net = s.key === "4C";
			const label = s.docs && !net ? `<a href="#" class="g3p-jump" data-pane="${d.invoices.some((r) => r.sections && r.sections[s.key]) ? "inv" : "oth"}" data-sec="${s.key}" style="font-weight:600;">${esc(s.label)}</a>` : esc(s.label);
			return tr([label, `<span class="text-muted">${esc(s.help || "")}</span>`, net ? "" : s.docs, s.key === "3.1(d)" ? money(s.txval) : "",
				is5 ? "" : money(s.iamt), is5 ? "" : money(s.camt), is5 ? "" : money(s.samt), is5 ? "" : money(s.csamt),
				is5 ? money(s.intra) : "", is5 ? money(s.inter) : ""].concat(d.saved_form ? [check(s, fig[s.key])] : []),
			net ? "font-weight:700;background:#d6e4f0;" : "", [2]);
		});
		return `<div style="margin-bottom:10px;padding:10px 14px;border-radius:8px;background:#eff6ff;border:1px solid #bfdbfe;color:#1e3a8a;">
			${__("The purchase rows of the GSTR-3B form (3.1(d), 4 and 5) in plain words, with how many documents are behind each — click a row to see them. Same rules as the GSTR 3B Report form; always the whole period (the filters above don't change them).")}
			${d.saved_form ? `<br>${__("Compared with the saved form")} ${link("GSTR 3B Report", d.saved_form.name)}.` : `<br>${__("No GSTR 3B Report is saved for this period yet: create one (GST India › GSTR 3B Report) to compare.")}`}
			<br>${__("Whether each supplier has filed the bill is checked against GSTR-2B in India Compliance's Purchase Reconciliation Tool.")}</div>` + table(hdr, rows, []);
	}

	function check(s, f) {
		if (!f) return "";
		const diff = Object.keys(f).filter((k) => Math.abs(flt(s[k]) - flt(f[k])) > 0.01);
		if (!diff.length) return `<span style="color:#166534;font-weight:600;">✓ ${__("Matches")}</span>`;
		return `<span style="color:#991b1b;" title="${esc(__("Save the GSTR-3B form again to rebuild it"))}">✗ ${__("Form")}: ${diff.map((k) => `${k} ${money(f[k])}`).join(", ")}</span>`;
	}

	function checks_html(v) {
		const hdr = ["#", __("Severity"), __("Check"), __("Purchase Invoice"), __("Date"), __("Supplier"), __("Supplier GSTIN"), __("Bill No"),
			__("Category"), __("GST"), __("What to do")];
		const rows = v.checks.map((c, i) => {
			const err = c.severity === __("Error");
			return tr([i + 1, `<span style="color:${err ? "#991b1b" : "#92400e"};background:${err ? "#fee2e2" : "#fef3c7"};font-size:11px;font-weight:700;border-radius:4px;padding:2px 7px;">${esc(c.severity)}</span>`,
				`<b>${esc(c.check)}</b>`, link("Purchase Invoice", c.name), nw(date(c.posting_date)), esc(c.supplier_name), nw(esc(c.supplier_gstin)),
				nw(esc(c.bill_no)), chip(c.category), flt(c.amount) ? money(c.amount) : "", esc(c.detail)], "", [0, 1]);
		});
		return `<div class="text-muted small mb-2">${__("Things to correct on the invoices before filing. Nothing here is changed automatically. Errors change what can be claimed; warnings stop the bill matching GSTR-2B or are worth a look.")}</div>` + table(hdr, rows, []);
	}

	function others_html() {
		const hdr = [__("GSTR-3B Row"), __("Document"), __("Date"), __("Voucher Type"), __("Reason"), __("IGST"), __("CGST"), __("SGST"), __("Cess"), __("Remarks")];
		const rows = DATA.others.map((o) => tr([nw(esc(o.section_label)), link(o.doctype, o.name), nw(date(o.posting_date)), esc(o.voucher_type),
			esc(o.reason), money(o.iamt), money(o.camt), money(o.samt), money(o.csamt), esc(o.remarks)], "", []));
		return table(hdr, rows, []);
	}

	function excluded_html(v) {
		const hdr = ["#", __("Purchase Invoice"), __("Type"), __("Date"), __("Supplier"), __("Supplier GSTIN"), __("Company GSTIN on Invoice"),
			__("Bill No"), __("Total GST"), __("Invoice Value"), __("Why")];
		const rows = v.excluded.map((e, i) => tr([i + 1, link("Purchase Invoice", e.name), esc(e.doc_type), nw(date(e.posting_date)), esc(e.supplier_name),
			nw(esc(e.supplier_gstin)), nw(esc(e.company_gstin)), nw(esc(e.bill_no)), e.total_gst == null ? "" : money(e.total_gst), money(e.invoice_total),
			`<span style="color:#b45309;font-weight:600;">${esc(e.reason)}</span>`], "", [0]));
		return `<div class="text-muted small mb-2">${__("Submitted Purchase Invoices of the period that the GSTR-3B form leaves out, or whose GST it leaves out, and why.")}</div>` + table(hdr, rows, []);
	}

	// ------------------------------------------------------------------ helpers (same look as GSTR-1 B2CS Detail)
	function esc(x) { return frappe.utils.escape_html(x == null ? "" : String(x)); }
	function date(x) { return x ? frappe.datetime.str_to_user(x) : ""; }
	function nw(x) { return `<span style="white-space:nowrap;">${x}</span>`; }
	function link(dt, n) { return n ? `<a href="/app/${frappe.router.slug(dt)}/${encodeURIComponent(n)}" target="_blank" style="white-space:nowrap;">${esc(n)}</a>` : ""; }
	function chip(cat) {
		const c = CAT[cat];
		if (!c) return esc(cat || "");
		return `<span style="color:${c.fg};background:${c.bg};border:1px solid ${c.bd};font-size:11px;font-weight:700;border-radius:4px;padding:1px 7px;white-space:nowrap;">${esc(__(cat))}</span>`;
	}
	function card(label, value, sub, bg, border, color) {
		return `<div style="flex:1 1 210px;background:${bg};border:1px solid ${border};border-radius:8px;padding:10px 14px;">
			<div style="font-size:11px;font-weight:600;color:${color};opacity:0.85;">${label}</div>
			<div style="font-size:17px;font-weight:700;color:${color};margin:2px 0;">${value}</div>
			<div style="font-size:11px;color:#475569;">${sub}</div></div>`;
	}
	function table(headers, rows, foot) {
		const th = headers.map((h) => `<th style="white-space:nowrap;background:#e8f0fa;color:#1e3a8a;">${h}</th>`).join("");
		return `<table class="table table-bordered table-sm" style="font-size:12.5px;margin-bottom:0;">
			<thead><tr>${th}</tr></thead><tbody>${rows.join("")}</tbody>${foot && foot.length ? `<tfoot>${foot.join("")}</tfoot>` : ""}</table>`;
	}
	function tr(cells, style, center, right) {
		center = center || []; right = right || [];
		return `<tr style="${style || ""}">` + cells.map((c, i) => {
			let a = "";
			if (center.includes(i)) a = ' style="text-align:center;white-space:nowrap;"';
			else if (right.includes(i) || typeof c === "number" || (typeof c === "string" && c.indexOf("₹") !== -1)) a = ' style="text-align:right;white-space:nowrap;"';
			return `<td${a}>${c == null ? "" : c}</td>`;
		}).join("") + "</tr>";
	}
	function money(x) {
		const n = flt(x), fmt = "₹ " + Math.abs(n).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
		return n < -0.004 ? `<span style="color:#991b1b;">(${fmt})</span>` : fmt;
	}
	function download_b64(b64, filename) {
		const bytes = Uint8Array.from(atob(b64), (c) => c.charCodeAt(0));
		const href = URL.createObjectURL(new Blob([bytes], { type: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" }));
		const a = document.createElement("a");
		a.href = href; a.download = filename;
		document.body.appendChild(a); a.click();
		document.body.removeChild(a); URL.revokeObjectURL(href);
	}
};
