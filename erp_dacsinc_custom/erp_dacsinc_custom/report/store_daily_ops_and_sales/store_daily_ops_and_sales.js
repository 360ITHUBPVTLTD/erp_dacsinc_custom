frappe.query_reports["Store Daily Ops and Sales"] = {
    filters: [
        {
            fieldname: "date_range",
            label: __("Date Range"),
            fieldtype: "DateRange",
        },
        {
            fieldname: "store",
            label: __("Store"),
            fieldtype: "Link",
            options: "POS Profile",
        },
        {
            fieldname: "closing_status",
            label: __("Closing Status"),
            fieldtype: "Select",
            options: [{ value: "", label: __("Closing Status: All") }, "Open", "Closed"],
        },
        {
            fieldname: "cash_status",
            label: __("Cash Status"),
            fieldtype: "Select",
            options: [{ value: "", label: __("Cash Status: All") }, "Short", "Extra", "Clean"],
        },
        {
            fieldname: "closed_by",
            label: __("Closed By"),
            fieldtype: "Link",
            options: "User",
        },
    ],

    onload: function (report) {
        // Inject row-highlight style once
        if (!document.getElementById("dac-sdos-hl-style")) {
            $("<style id='dac-sdos-hl-style'>" +
              ".dt-row.dac-row-hl .dt-cell { background-color: #fef9c3 !important; }" +
              "</style>").appendTo("head");
        }

        // Global bills-popup function called from cell HTML onclick
        window.dacSdosShowBills = function (posting_date, pos_profile) {
            frappe.call({
                method: "erp_dacsinc_custom.erp_dacsinc_custom.report.store_daily_ops_and_sales.store_daily_ops_and_sales.get_invoices_for_day",
                args: { posting_date: posting_date, pos_profile: pos_profile },
                callback: function (r) {
                    const rows = r.message || [];
                    if (!rows.length) {
                        frappe.msgprint(__("No invoices found for this shift."));
                        return;
                    }

                    let total_sales = 0, total_ret = 0;
                    let tbody = rows.map(function (si, i) {
                        const is_ret  = cint(si.is_return);
                        const bg      = i % 2 === 0 ? "#fff" : "#f8fafc";
                        const type_c  = is_ret ? "#b91c1c" : "#4338ca";
                        const type_bg = is_ret ? "#fef2f2" : "#eef2ff";
                        const amt     = flt(si.grand_total);
                        if (is_ret) total_ret += Math.abs(amt); else total_sales += amt;
                        const url = `/app/sales-invoice/${encodeURIComponent(si.name)}`;
                        return `<tr style="background:${bg};">
                            <td style="padding:5px 8px;color:#9ca3af;font-size:11px;">${i+1}</td>
                            <td style="padding:5px 8px;">
                                <a href="${url}" target="_blank"
                                   style="color:#1d4ed8;font-weight:600;text-decoration:none;">
                                   ${frappe.utils.escape_html(si.name)}</a></td>
                            <td style="padding:5px 8px;">${frappe.utils.escape_html(si.customer_name || "—")}</td>
                            <td style="padding:5px 8px;text-align:right;color:${is_ret ? "#b91c1c" : "inherit"};">
                                ${format_currency(Math.abs(amt))}</td>
                            <td style="padding:5px 8px;">
                                <span style="color:${type_c};background:${type_bg};font-size:10px;
                                    font-weight:700;border-radius:4px;padding:2px 6px;">
                                    ${is_ret ? "Return" : "POS"}</span></td>
                            <td style="padding:5px 8px;">${frappe.utils.escape_html(si.mop || "—")}</td>
                        </tr>`;
                    }).join("");

                    const net = total_sales - total_ret;
                    tbody += `<tr style="background:#f0fdf4;font-weight:700;">
                        <td colspan="3" style="padding:7px 8px;text-align:right;color:#15803d;">Net Sales</td>
                        <td style="padding:7px 8px;text-align:right;color:#15803d;">${format_currency(net)}</td>
                        <td colspan="2"></td>
                    </tr>`;

                    const th_s = "padding:8px 10px;background:#1d4ed8;color:#fff;font-weight:600;"
                        + "font-size:11px;letter-spacing:.4px;text-transform:uppercase;";
                    const html =
                        `<div style="max-height:420px;overflow-y:auto;overflow-x:auto;">
                        <table style="border-collapse:collapse;width:100%;font-size:12px;">
                        <thead><tr>
                            <th style="${th_s}">#</th>
                            <th style="${th_s}">Invoice</th>
                            <th style="${th_s}">Customer</th>
                            <th style="${th_s}text-align:right;">Amount</th>
                            <th style="${th_s}">Type</th>
                            <th style="${th_s}">Payment</th>
                        </tr></thead>
                        <tbody>${tbody}</tbody>
                        </table></div>`;

                    frappe.msgprint({
                        title: __(`Bills — ${pos_profile} — ${posting_date} (${rows.length})`),
                        message: html,
                        wide: true,
                    });
                },
            });
        };
    },

    after_datatable_render: function () {
        const $dt = $(frappe.query_report.datatable.wrapper);
        $dt.off("click.row-hl").on("click.row-hl", ".dt-row", function () {
            const already = $(this).hasClass("dac-row-hl");
            $dt.find(".dt-row.dac-row-hl").removeClass("dac-row-hl");
            if (!already) $(this).addClass("dac-row-hl");
        });
    },

    formatter: function (value, row, column, data, default_formatter) {
        // Total row (screen: no row data; Print: is_total_row, or row 1's data on Currency / Float):
        // a column not added up stays blank, and no row badge or link is drawn on the row.
        if (column.disable_total && value === "") return "";
        if (data && data.is_total_row) return default_formatter(value, row, column, data);
        value = default_formatter(value, row, column, data);
        if (!data) return value;

        const fn = column.fieldname;

        // Store — hyperlink to POS Profile
        if (fn === "pos_profile" && data.pos_profile) {
            const url = `/app/pos-profile/${encodeURIComponent(data.pos_profile)}`;
            value = `<a href="${url}" style="text-decoration:none;color:#1d4ed8;font-weight:500;"
                        onclick="event.stopPropagation()">${frappe.utils.escape_html(data.pos_profile)}</a>`;
        }

        // Bills count — clickable popup
        if (fn === "bills_count" && data.posting_date && data.pos_profile) {
            const cnt = cint(data.bills_count);
            const pd  = frappe.utils.escape_html(data.posting_date);
            const pp  = frappe.utils.escape_html(data.pos_profile).replace(/'/g, "\\'");
            value = `<span onclick="dacSdosShowBills('${pd}', '${pp}')"
                style="cursor:pointer;color:#1d4ed8;font-weight:700;text-decoration:underline;">${cnt}</span>`;
        }

        // Closing status badge
        if (fn === "closing_status" && data.closing_status) {
            const isClosed = data.closing_status === "✓ Closed";
            const color = isClosed ? "#15803d" : "#b45309";
            const bg    = isClosed ? "#f0fdf4"  : "#fffbeb";
            value = `<span style="color:${color};background:${bg};
                font-size:11px;font-weight:700;border-radius:12px;padding:2px 9px;white-space:nowrap;">
                ${frappe.utils.escape_html(data.closing_status)}</span>`;
        }

        // Closing Entry — hyperlink
        if (fn === "closing_entry" && data.closing_entry) {
            const url = `/app/pos-closing-entry/${encodeURIComponent(data.closing_entry)}`;
            value = `<a href="${url}" style="text-decoration:none;color:#1d4ed8;font-weight:500;"
                        onclick="event.stopPropagation()">${frappe.utils.escape_html(data.closing_entry)}</a>`;
        }

        // Opening Entry — hyperlink
        if (fn === "opening_entry" && data.opening_entry) {
            const url = `/app/pos-opening-entry/${encodeURIComponent(data.opening_entry)}`;
            value = `<a href="${url}" style="text-decoration:none;color:#1d4ed8;font-weight:500;"
                        onclick="event.stopPropagation()">${frappe.utils.escape_html(data.opening_entry)}</a>`;
        }

        // Cash JE — hyperlink
        if (fn === "cash_journal_entry" && data.cash_journal_entry) {
            const url = `/app/journal-entry/${encodeURIComponent(data.cash_journal_entry)}`;
            value = `<a href="${url}" style="text-decoration:none;color:#1d4ed8;font-weight:500;"
                        onclick="event.stopPropagation()">${frappe.utils.escape_html(data.cash_journal_entry)}</a>`;
        }

        // Short / Extra — red if short, green if extra
        if (fn === "cash_short_extra") {
            const v = flt(data.cash_short_extra);
            if (v < 0) {
                value = `<span style="color:#b91c1c;font-weight:700;">${value}</span>`;
            } else if (v > 0) {
                value = `<span style="color:#15803d;font-weight:700;">${value}</span>`;
            }
        }

        // Cash — green tint when non-zero
        if (fn === "cash_amount" && flt(data.cash_amount) > 0) {
            value = `<span style="color:#15803d;font-weight:600;">${value}</span>`;
        }

        // Card — blue tint when non-zero
        if (fn === "card_amount" && flt(data.card_amount) > 0) {
            value = `<span style="color:#1d4ed8;font-weight:600;">${value}</span>`;
        }

        // UPI — indigo tint when non-zero
        if (fn === "upi_amount" && flt(data.upi_amount) > 0) {
            value = `<span style="color:#4338ca;font-weight:600;">${value}</span>`;
        }

        // Returns count — red when > 0
        if (fn === "returns_count") {
            const v = cint(data.returns_count);
            if (v > 0) value = `<span style="color:#b91c1c;font-weight:700;">${v}</span>`;
        }

        // Returns amount — red when > 0
        if (fn === "returns_amount" && flt(data.returns_amount) > 0) {
            value = `<span style="color:#b91c1c;">${value}</span>`;
        }

        // Net Sales — bold
        if (fn === "net_sales") {
            value = `<span style="font-weight:700;">${value}</span>`;
        }

        return value;
    },
};
