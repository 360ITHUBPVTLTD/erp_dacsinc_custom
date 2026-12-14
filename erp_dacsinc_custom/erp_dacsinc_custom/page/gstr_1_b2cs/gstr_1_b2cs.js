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

		if ((!data.groups || !data.groups.length) && (!data.excluded_items || !data.excluded_items.length)) {
			$body.html('<p class="text-muted mt-3">No B2CS data found for the selected period.</p>');
			return;
		}

		var $nav     = $('<ul class="nav nav-tabs"></ul>');
		var $content = $('<div class="tab-content" style="border:1px solid #dee2e6;border-top:0;padding:16px;overflow-x:auto;"></div>');

		add_tab($nav, $content, "b2cs-summary", __("Summary"), summary_html(data), true);

		data.groups.forEach(function (g, i) {
			add_tab($nav, $content, "b2cs-g" + i, g.state_abbr + "-" + g.rate + "%", detail_html(g), false);
		});

		if (data.excluded_items && data.excluded_items.length) {
			var excl_invs = {};
			data.excluded_items.forEach(function (x) { excl_invs[x.invoice_no] = true; });
			add_tab($nav, $content, "b2cs-excluded", __("Excluded Items ({0})", [Object.keys(excl_invs).length]), excluded_html(data), false);
		}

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

	// Summary tab — one row per (place, rate) group + Invoices/CN breakup + GSTR-1 check
	function summary_html(data) {
		var st = data.sales_totals || {};
		var ct = data.cn_totals || {};
		var gt = data.grand_totals || {};

		var cards = '<div style="display:flex;flex-wrap:wrap;gap:10px;margin-bottom:14px;">' +
			stat_card(__("Sales Invoices ({0})", [st.count || 0]), currency(st.taxable_amount),
				__("Tax: {0}", [currency(st.total_tax)]), "#f0fdf4", "#bbf7d0", "#166534") +
			stat_card(__("Less: Credit Notes ({0})", [ct.count || 0]), currency(ct.taxable_amount),
				__("Tax: {0}", [currency(ct.total_tax)]), "#fef2f2", "#fecaca", "#991b1b") +
			stat_card(__("Net B2CS Taxable ({0} Docs)", [gt.invoice_count || 0]), currency(gt.taxable_amount),
				(gt.unique_invoice_count && gt.unique_invoice_count !== gt.invoice_count)
					? __("{0} unique invoices ({1} rate entries)", [gt.unique_invoice_count, gt.invoice_count])
					: __("Incl. Tax: {0}", [currency(gt.invoice_total)]), "#eff6ff", "#bfdbfe", "#1e3a8a") +
			stat_card(__("Total Tax (Books)"), currency(gt.total_tax),
				__("CGST {0} · SGST {1} · IGST {2}", [currency(gt.cgst), currency(gt.sgst), currency(gt.igst)]) +
				(Math.abs(gt.tax_diff_vs_rate || 0) >= 0.01
					? "<br>" + __("GSTR-1 Rate Tax: {0} (Diff: {1})", [currency(gt.gstr1_rate_tax), signed_currency(gt.tax_diff_vs_rate)])
					: ""),
				"#f8fafc", "#cbd5e1", "#0f172a") +
		'</div>';

		var hdr = [
			"#", __("Place of Supply"), __("State"), __("Rate"),
			__("Invoices"), __("Invoice Taxable"), __("CN"), __("CN Taxable"),
			__("Net Taxable"), __("Docs"),
			__("CGST"), __("SGST"), __("IGST"),
			__("Books Tax"), __("GSTR-1 Rate Tax"), __("Tax Diff")
		];
		var rows = data.groups.map(function (g, i) {
			var s = g.sales || {};
			var cn = g.credit_notes || {};
			var t = g.totals || {};
			var g1 = g.gstr1_totals || {};
			var tab_id = "b2cs-g" + i;
			var place_link = '<a href="#" class="b2cs-jump-tab" data-pane="' + tab_id + '" style="font-weight:600;">' +
				frappe.utils.escape_html(g.place) + "</a>";
			return tr([
				i + 1,
				place_link,
				frappe.utils.escape_html(g.state),
				g.rate + "%",
				s.count || 0,
				currency(s.taxable_amount),
				cn.count || 0,
				currency(cn.taxable_amount),
				"<b>" + currency(t.taxable_amount) + "</b>",
				g.invoice_count,
				currency(t.cgst),
				currency(t.sgst),
				currency(t.igst),
				"<b>" + currency(t.total_tax) + "</b>",
				currency(g1.rate_tax),
				signed_currency(g1.tax_diff_vs_rate),
			], "", [0, 3, 4, 6, 9]);
		});

		var tfoot = [
			tr([
				"", "", "", __("Grand Total"),
				st.count || 0, currency(st.taxable_amount),
				ct.count || 0, currency(ct.taxable_amount),
				currency(gt.taxable_amount), gt.invoice_count || 0,
				currency(gt.cgst), currency(gt.sgst), currency(gt.igst),
				currency(gt.total_tax), currency(gt.gstr1_rate_tax), signed_currency(gt.tax_diff_vs_rate),
			], "font-weight:700;background:#d6e4f0;", [0, 3, 4, 6, 9])
		];

		var notes = "";
		if (Math.abs(gt.rounding_diff_taxable || 0) >= 0.01) {
			notes += '<div class="text-muted small mt-2">' +
				__("GSTR-1 unrounded item-sum taxable value: <b>{0}</b> (paise rounding diff vs per-invoice sum: <b>{1}</b>).",
					[currency(gt.gstr1_taxable_amount), signed_currency(gt.rounding_diff_taxable)]) +
				"</div>";
		}
		if (gt.unique_invoice_count && gt.unique_invoice_count !== gt.invoice_count) {
			notes += '<div class="text-muted small mt-1">' +
				__("Note: {0} distinct invoice(s) generated {1} rate-wise rows because multi-rate invoices appear in more than one rate tab.",
					[gt.unique_invoice_count, gt.invoice_count]) +
				"</div>";
		}

		var recon = data.reconciliation || [];
		var recon_html = "";
		if (recon.length) {
			var rhdr = [__("Excluded / Reconciliation Category"), __("GSTR-1 Table"), __("Docs"), __("Value / Taxable"), __("Tax")];
			var rrows = recon.map(function (r) {
				var cat_html = (data.excluded_items && data.excluded_items.length)
					? '<a href="#" class="b2cs-jump-tab" data-pane="b2cs-excluded" style="font-weight:600;">' +
						frappe.utils.escape_html(r.category) + "</a>"
					: frappe.utils.escape_html(r.category);
				return tr([
					cat_html,
					frappe.utils.escape_html(r.gstr1_section),
					r.invoice_count,
					currency(r.taxable_amount),
					currency(r.total_tax),
				], "", [1, 2]);
			});
			var recon_tfoot = [
				tr([
					__("Total Excluded"), "",
					recon.reduce(function (s, r) { return s + (r.invoice_count || 0); }, 0),
					currency(recon.reduce(function (s, r) { return s + (parseFloat(r.taxable_amount) || 0); }, 0)),
					currency(recon.reduce(function (s, r) { return s + (parseFloat(r.total_tax) || 0); }, 0)),
				], "font-weight:700;background:#d6e4f0;", [1, 2])
			];
			recon_html = '<div class="mt-4"><div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:8px;">' +
				'<h6 style="font-weight:700;color:#1f4e78;margin:0;">' + __("Excluded from B2CS (Reconciliation Breakdown)") + "</h6>" +
				((data.excluded_items && data.excluded_items.length)
					? '<a href="#" class="b2cs-jump-tab small" data-pane="b2cs-excluded">' + __("View Invoice & Item Breakup →") + "</a>"
					: "") +
				"</div>" +
				table(rhdr, rrows, recon_tfoot) + "</div>";
		}

		setTimeout(function () {
			$body.find(".b2cs-jump-tab").off("click").on("click", function (e) {
				e.preventDefault();
				var pane = $(this).data("pane");
				$body.find('a.nav-link[data-pane="' + pane + '"]').trigger("click");
			});
		}, 0);

		return cards + table(hdr, rows, tfoot) + notes + recon_html;
	}

	// Detail tab — one row per invoice in this group + Sales / CN / Net breakup footer
	function detail_html(group) {
		var hdr = ["#", __("Invoice No"), __("Date"), __("Customer"), __("Type"),
			__("Taxable Value"), __("CGST"), __("SGST"), __("IGST"), __("Total Tax")];
		var rows = group.invoices.map(function (inv, i) {
			var row_style = inv.is_return ? "background:#fef2f2;" : "";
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
			], row_style, [0, 4]);
		});
		var s = group.sales || {};
		var cn = group.credit_notes || {};
		var t = group.totals || {};
		var g1 = group.gstr1_totals || {};
		var tfoot = [
			tr([
				"", "", "", __("Invoices Subtotal ({0})", [s.count || 0]), __("Regular/POS"),
				currency(s.taxable_amount), currency(s.cgst), currency(s.sgst), currency(s.igst), currency(s.total_tax),
			], "font-weight:600;background:#f2f6fa;", [0, 4]),
			tr([
				"", "", "", __("Less: Credit Notes ({0})", [cn.count || 0]), __("CN/POS-CN"),
				currency(cn.taxable_amount), currency(cn.cgst), currency(cn.sgst), currency(cn.igst), currency(cn.total_tax),
			], "font-weight:600;background:#fdf2f2;color:#991b1b;", [0, 4]),
			tr([
				"", "", "", __("Net B2CS Total ({0} Docs)", [group.invoice_count]), __("Net"),
				currency(t.taxable_amount), currency(t.cgst), currency(t.sgst), currency(t.igst), currency(t.total_tax),
			], "font-weight:700;background:#d6e4f0;", [0, 4]),
		];
		var note = "";
		if (Math.abs(g1.rounding_diff_taxable || 0) >= 0.01 || Math.abs(g1.tax_diff_vs_rate || 0) >= 0.01) {
			note = '<div class="text-muted small mt-2">' +
				__("GSTR-1 Rate Check ({0}%): Rate Tax = <b>{1}</b> vs Books Tax = <b>{2}</b> (Diff: <b>{3}</b>)",
					[group.rate, currency(g1.rate_tax), currency(t.total_tax), signed_currency(g1.tax_diff_vs_rate)]) +
				(Math.abs(g1.rounding_diff_taxable || 0) >= 0.01
					? " · " + __("Unrounded Taxable = <b>{0}</b> (Diff: {1})", [currency(g1.taxable_amount), signed_currency(g1.rounding_diff_taxable)])
					: "") +
				"</div>";
		}
		return table(hdr, rows, tfoot) + note;
	}

	// Excluded / Non-Taxable tab — every excluded invoice row with exact item details
	function excluded_html(data) {
		var items = data.excluded_items || [];
		var hdr = [
			"#", __("Category"), __("GSTR-1 Table"), __("Invoice No"), __("Date"),
			__("Customer"), __("Place of Supply"), __("Item"), __("GST Treatment"),
			__("Qty"), __("Value / Taxable"), __("Tax")
		];
		var inv_set = {};
		var tot_qty = 0, tot_val = 0, tot_tax = 0;
		var rows = items.map(function (it, i) {
			inv_set[it.invoice_no] = true;
			tot_qty += parseFloat(it.qty) || 0;
			tot_val += parseFloat(it.taxable_amount) || 0;
			tot_tax += parseFloat(it.total_tax) || 0;
			var item_html = "<b>" + frappe.utils.escape_html(it.item_code) + "</b>" +
				(it.item_name && it.item_name !== it.item_code
					? '<div class="text-muted" style="font-size:11px;">' + frappe.utils.escape_html(it.item_name) + "</div>"
					: "");
			var qty_txt = (Math.round((parseFloat(it.qty) || 0) * 1000) / 1000) + (it.uom ? " " + frappe.utils.escape_html(it.uom) : "");
			return tr([
				i + 1,
				frappe.utils.escape_html(it.category),
				frappe.utils.escape_html(it.gstr1_section),
				'<a href="/app/sales-invoice/' + encodeURIComponent(it.invoice_no) + '" target="_blank">' +
					frappe.utils.escape_html(it.invoice_no) + "</a>",
				it.posting_date,
				frappe.utils.escape_html(it.customer_name),
				frappe.utils.escape_html(it.place_of_supply),
				item_html,
				frappe.utils.escape_html(it.gst_treatment),
				'<span style="white-space:nowrap;">' + qty_txt + "</span>",
				currency(it.taxable_amount),
				currency(it.total_tax),
			], "", [0, 2, 8], [9]);
		});
		var inv_cnt = Object.keys(inv_set).length;
		var tfoot = [
			tr([
				"", __("Total"), "", __("{0} invoice(s) · {1} items", [inv_cnt, items.length]), "",
				"", "", "", "",
				Math.round(tot_qty * 1000) / 1000,
				currency(tot_val),
				currency(tot_tax),
			], "font-weight:700;background:#d6e4f0;", [0, 2, 8], [9])
		];
		return '<div class="text-muted small mb-2">' +
			__("Invoices and exact line items excluded from B2CS (e.g. Nil-Rated / Exempted items, B2C Large > ₹1L, or CDNR-UNREG).") +
			"</div>" + table(hdr, rows, tfoot);
	}

	function stat_card(label, value, sub, bg, border, color) {
		return '<div style="flex:1 1 210px;background:' + bg + ";border:1px solid " + border +
			';border-radius:8px;padding:10px 14px;">' +
			'<div style="font-size:11px;font-weight:600;color:' + color + ';opacity:0.85;">' + label + "</div>" +
			'<div style="font-size:17px;font-weight:700;color:' + color + ';margin:2px 0;">' + value + "</div>" +
			'<div style="font-size:11px;color:#475569;">' + sub + "</div></div>";
	}

	function table(headers, body_rows, tfoot_rows) {
		var th = headers.map(function (h) { return "<th>" + h + "</th>"; }).join("");
		var tf = (tfoot_rows && tfoot_rows.length) ? ("<tfoot>" + tfoot_rows.join("") + "</tfoot>") : "";
		return '<table class="table table-bordered table-sm" style="font-size:12.5px;margin-bottom:0;">' +
			"<thead><tr>" + th + "</tr></thead><tbody>" + body_rows.join("") + "</tbody>" + tf + "</table>";
	}

	function tr(cells, style, center_cols, right_cols) {
		center_cols = center_cols || [];
		right_cols = right_cols || [];
		var tds = cells.map(function (c, i) {
			var align = "";
			if (center_cols.indexOf(i) !== -1) {
				align = ' style="text-align:center;"';
			} else if (right_cols.indexOf(i) !== -1 || typeof c === "number" || (typeof c === "string" && (c.indexOf("₹") !== -1))) {
				align = ' style="text-align:right;white-space:nowrap;"';
			}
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

	function signed_currency(val) {
		var n = parseFloat(val) || 0;
		if (Math.abs(n) < 0.005) return "₹ 0.00";
		var sign = n > 0 ? "+" : "-";
		return sign + "₹ " + Math.abs(n).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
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
