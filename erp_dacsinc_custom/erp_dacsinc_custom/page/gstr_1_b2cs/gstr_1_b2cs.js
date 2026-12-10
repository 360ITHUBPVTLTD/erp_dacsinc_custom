frappe.pages["gstr-1-b2cs"].on_page_load = function (wrapper) {
	// Capture URL params immediately (passed when opened in a new tab from GSTR-1)
	var url_params = new URLSearchParams(window.location.search);

	var ALLOWED_ROLES = ["System Manager", "Accounts Manager", "Admin"];
	if (!ALLOWED_ROLES.some(function (r) { return frappe.user.has_role(r); })) {
		frappe.show_not_permitted(wrapper);
		return;
	}

	var page = frappe.ui.make_app_page({
		parent: wrapper,
		title: __("GSTR-1 B2CS Detail"),
		single_column: true,
	});

	// ----- filter fields -----
	var F = {};

	F.company = page.add_field({
		fieldtype: "Link",
		options: "Company",
		label: __("Company"),
		fieldname: "company",
		default: frappe.defaults.get_user_default("Company"),
		change: function () {
			var co = F.company.get_value();
			if (co) {
				frappe.db.get_value("Company", co, "gstin", function (r) {
					if (r && r.gstin) F.company_gstin.set_value(r.gstin);
					else F.company_gstin.set_value("");
				});
			} else {
				F.company_gstin.set_value("");
			}
		},
	});

	F.company_gstin = page.add_field({
		fieldtype: "Data",
		label: __("Company GSTIN"),
		fieldname: "company_gstin",
	});

	F.from_date = page.add_field({
		fieldtype: "Date",
		label: __("From Date"),
		fieldname: "from_date",
		default: frappe.datetime.month_start(),
	});

	F.to_date = page.add_field({
		fieldtype: "Date",
		label: __("To Date"),
		fieldname: "to_date",
		default: frappe.datetime.month_end(),
	});

	// Auto-fetch GSTIN for the default company — the `default:` on a Link field
	// does not trigger the change callback, so we do it explicitly on page load.
	setTimeout(function () {
		var co = F.company.get_value();
		if (co && !F.company_gstin.get_value()) {
			frappe.db.get_value("Company", co, "gstin", function (r) {
				if (r && r.gstin) {
					F.company_gstin.set_value(r.gstin);
					setTimeout(load_data, 100);
				}
			});
		}
	}, 200);

	// ----- action buttons -----
	page.set_primary_action(__("Refresh"), load_data, "refresh");

	page.add_inner_button(__("Export Excel"), function () {
		var v = get_vals();
		if (!v.company_gstin || !v.from_date || !v.to_date) {
			frappe.msgprint({ message: __("Please fill Company GSTIN, From Date and To Date."), indicator: "orange" });
			return;
		}
		frappe.show_alert({ message: __("Building Excel…"), indicator: "blue" });
		frappe.call({
			method: "erp_dacsinc_custom.gstr1_b2cs.get_b2cs_excel",
			args: v,
			freeze: true,
			freeze_message: __("Building B2CS Excel…"),
			callback: function (r) {
				if (r.message && r.message.b64) {
					_download_b64(r.message.b64, r.message.filename);
					frappe.show_alert({ message: __("Downloaded: ") + r.message.filename, indicator: "green" });
				}
			},
		});
	});

	// ----- main container -----
	var $body = $('<div class="b2cs-page-body" style="padding:16px 20px;"></div>').appendTo(page.main);

	// ----- auto-load from URL params (new tab opened from GSTR-1 button) -----
	var p_from  = url_params.get("from_date");
	var p_to    = url_params.get("to_date");
	var p_gstin = url_params.get("company_gstin");
	var p_co    = url_params.get("company");

	if (p_from && p_to) {
		if (p_co)    F.company.set_value(p_co);
		if (p_from)  F.from_date.set_value(p_from);
		if (p_to)    F.to_date.set_value(p_to);

		if (p_gstin) {
			F.company_gstin.set_value(p_gstin);
			setTimeout(load_data, 200);
		} else if (p_co) {
			// Company GSTIN not in URL — fetch from company master then load
			frappe.db.get_value("Company", p_co, "gstin", function (r) {
				if (r && r.gstin) F.company_gstin.set_value(r.gstin);
				setTimeout(load_data, 100);
			});
		}
	}

	// ----- helpers -----
	function get_vals() {
		return {
			company:       F.company.get_value(),
			company_gstin: F.company_gstin.get_value(),
			from_date:     F.from_date.get_value(),
			to_date:       F.to_date.get_value(),
		};
	}

	function load_data() {
		var v = get_vals();
		if (!v.company_gstin || !v.from_date || !v.to_date) {
			frappe.msgprint({ message: __("Please fill Company GSTIN, From Date and To Date."), indicator: "orange" });
			return;
		}
		frappe.call({
			method: "erp_dacsinc_custom.gstr1_b2cs.get_b2cs_data",
			args: v,
			freeze: true,
			freeze_message: __("Loading B2CS data…"),
			callback: function (r) {
				if (r.message) render(r.message);
			},
		});
	}

	// ----- rendering -----
	function render(data) {
		$body.empty();

		if (!data.groups || !data.groups.length) {
			$body.html('<p class="text-muted mt-3">No B2CS data found for the selected period.</p>');
			return;
		}

		var $nav     = $('<ul class="nav nav-tabs"></ul>');
		var $content = $('<div class="tab-content" style="border:1px solid #dee2e6;border-top:0;padding:16px;overflow-x:auto;"></div>');

		add_tab($nav, $content, "b2cs-summary", __("Summary"), summary_html(data), true);

		data.groups.forEach(function (g, i) {
			add_tab($nav, $content, "b2cs-g" + i, g.state_abbr + "-" + g.rate + "%", detail_html(g), false);
		});

		$body.append($nav).append($content);

		// Tab click handler (works without Bootstrap JS)
		$nav.on("click", "a.nav-link", function (e) {
			e.preventDefault();
			var target = $(this).data("pane");
			$nav.find(".nav-link").removeClass("active");
			$(this).addClass("active");
			$content.find(".tab-pane").removeClass("active");
			$content.find("#" + target).addClass("active");
		});
	}

	function add_tab($nav, $content, id, label, html, active) {
		var cls = active ? " active" : "";
		$nav.append(
			'<li class="nav-item"><a class="nav-link' + cls + '" data-pane="' + id + '" href="#">' +
			frappe.utils.escape_html(label) + "</a></li>"
		);
		$content.append('<div class="tab-pane' + cls + '" id="' + id + '">' + html + "</div>");
	}

	// Summary tab — one row per (place, rate) group
	function summary_html(data) {
		var hdr = ["#", __("Place of Supply"), __("State"), __("GST Rate"), __("Taxable Value"), __("Invoices"), __("Total Tax")];
		var rows = data.groups.map(function (g, i) {
			return tr([
				i + 1,
				g.place,
				g.state,
				g.rate + "%",
				currency(g.totals.taxable_amount),
				g.invoice_count,
				currency(g.totals.total_tax),
			], "");
		});
		var gt = data.grand_totals;
		rows.push(tr(
			["", "", "", __("Grand Total"), currency(gt.taxable_amount), gt.invoice_count, currency(gt.total_tax)],
			"font-weight:600;background:#d6e4f0;"
		));
		return table(hdr, rows);
	}

	// Detail tab — one row per invoice in this group
	function detail_html(group) {
		var hdr = ["#", __("Invoice No"), __("Date"), __("Customer"), __("Type"),
			__("Taxable Value"), __("CGST"), __("SGST"), __("IGST"), __("Total Tax")];
		var rows = group.invoices.map(function (inv, i) {
			return tr([
				i + 1,
				'<a href="/app/sales-invoice/' + encodeURIComponent(inv.invoice_no) + '" target="_blank">' +
					frappe.utils.escape_html(inv.invoice_no) + "</a>",
				inv.posting_date,
				frappe.utils.escape_html(inv.customer_name),
				inv.invoice_type,
				currency(inv.taxable_amount),
				currency(inv.cgst),
				currency(inv.sgst),
				currency(inv.igst),
				currency(inv.total_tax),
			], "");
		});
		var t = group.totals;
		rows.push(tr(
			["", "", "", "", __("Total"), currency(t.taxable_amount), currency(t.cgst), currency(t.sgst), currency(t.igst), currency(t.total_tax)],
			"font-weight:600;background:#d6e4f0;"
		));
		return table(hdr, rows);
	}

	function table(headers, body_rows) {
		var th = headers.map(function (h) { return "<th>" + h + "</th>"; }).join("");
		return '<table class="table table-bordered table-sm" style="font-size:13px;">' +
			"<thead><tr>" + th + "</tr></thead><tbody>" + body_rows.join("") + "</tbody></table>";
	}

	function tr(cells, style) {
		var tds = cells.map(function (c, i) {
			var align = (i === 0 || i === cells.length - 5) ? "" : (typeof c === "number" || (typeof c === "string" && c.startsWith("₹"))) ? ' style="text-align:right;"' : "";
			return "<td" + align + ">" + c + "</td>";
		}).join("");
		return '<tr style="' + style + '">' + tds + "</tr>";
	}

	function currency(val) {
		var n = parseFloat(val) || 0;
		var abs = Math.abs(n);
		var fmt = "₹ " + abs.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
		return n < 0 ? "(" + fmt + ")" : fmt;
	}

	function _download_b64(b64, filename) {
		var bytes  = Uint8Array.from(atob(b64), function (c) { return c.charCodeAt(0); });
		var blob   = new Blob([bytes], { type: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" });
		var url    = URL.createObjectURL(blob);
		var a      = document.createElement("a");
		a.href = url; a.download = filename;
		document.body.appendChild(a); a.click();
		document.body.removeChild(a); URL.revokeObjectURL(url);
	}
};
