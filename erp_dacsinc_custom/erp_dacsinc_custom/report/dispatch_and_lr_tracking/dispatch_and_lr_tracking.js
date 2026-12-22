// Toggle filters that only apply to one LR type (PO or SI).
function _dlt_sync_filters(report) {
    const isPO = (report.get_filter_value("lr_type") || "PO") === "PO";
    (report.filters || []).forEach(function (f) {
        if (!f || !f.df) return;
        const fn = f.df.fieldname;
        const $w = $(f.wrapper || f.$wrapper || "");
        if (!$w.length) return;
        // SI-only filters
        if (fn === "customer" || fn === "invoice_type") {
            $w.toggle(!isPO);
            if (isPO && f.set_value) f.set_value("");
        }
        // PO-only filters
        if (fn === "supplier") {
            $w.toggle(isPO);
            if (!isPO && f.set_value) f.set_value("");
        }
    });
}

frappe.query_reports["Dispatch and LR Tracking"] = {
    filters: [
        {
            fieldname: "date_range",
            label: __("Date Range"),
            fieldtype: "DateRange",
            default: [
                frappe.datetime.add_months(frappe.datetime.get_today(), -3),
                frappe.datetime.get_today(),
            ],
        },
        {
            fieldname: "lr_type",
            label: __("LR Type"),
            fieldtype: "Select",
            options: "PO\nSI",
            default: "PO",
            onchange: function () {
                _dlt_sync_filters(frappe.query_report);
            },
        },
        {
            // SI only — hidden when LR Type = PO
            fieldname: "customer",
            label: __("Customer"),
            fieldtype: "Link",
            options: "Customer",
        },
        {
            // PO only — hidden when LR Type = SI
            fieldname: "supplier",
            label: __("Supplier"),
            fieldtype: "Link",
            options: "Supplier",
        },
        {
            // SI only — hidden when LR Type = PO
            fieldname: "invoice_type",
            label: __("Invoice Type"),
            fieldtype: "Select",
            options: [{ value: "", label: __("Invoice Type: All") }, "Normal", "POS"],
        },
        {
            fieldname: "has_lr",
            label: __("LR Status"),
            fieldtype: "Select",
            options: [{ value: "", label: __("LR Status: All") }, "Yes", "No"],
        },
    ],
    onload: function (report) {
        if (!document.getElementById("dac-row-hl-style")) {
            $("<style id='dac-row-hl-style'>" +
              ".dt-row.dac-row-hl .dt-cell { background-color: #fef9c3 !important; }" +
              "</style>").appendTo("head");
        }
        // Apply initial filter visibility after the filter bar has rendered
        setTimeout(function () { _dlt_sync_filters(report); }, 100);

        $(report.page.wrapper)
            .off("click.dlt")
            .on("click.dlt", ".dlt-tile", function () {
                const v = $(this).attr("data-has-lr") || "";
                report.set_filter_value("has_lr", v);
            });
    },
    after_datatable_render: function () {
        const cur = (frappe.query_report.get_filter_value("has_lr") || "");
        $(".dlt-tile").each(function () {
            const active = cur !== "" && ($(this).attr("data-has-lr") || "") === cur;
            $(this).css(
                "box-shadow",
                active
                    ? "0 0 0 2.5px #1F4E78, 0 4px 16px rgba(31,78,120,.18)"
                    : "0 1px 3px rgba(0,0,0,.06),0 4px 14px rgba(0,0,0,.04)"
            );
        });
        const $dt = $(frappe.query_report.datatable.wrapper);
        $dt.off("click.row-hl").on("click.row-hl", ".dt-row", function () {
            const already = $(this).hasClass("dac-row-hl");
            $dt.find(".dt-row.dac-row-hl").removeClass("dac-row-hl");
            if (!already) $(this).addClass("dac-row-hl");
        });
    },
    formatter: function (value, row, column, data, default_formatter) {
        value = default_formatter(value, row, column, data);
        if (!data) return value;
        const fn = column.fieldname;

        // Doc No — hyperlink to PO or SI; red left-border when LR is missing
        if (fn === "doc_no" && data.doc_no) {
            const route = data.doc_type === "PO"
                ? `/app/purchase-order/${encodeURIComponent(data.doc_no)}`
                : `/app/sales-invoice/${encodeURIComponent(data.doc_no)}`;
            const link = `<a href="${route}" style="text-decoration:none;color:#1d4ed8;font-weight:600;"
                onclick="event.stopPropagation()">${frappe.utils.escape_html(data.doc_no)}</a>`;
            value = data.lr_no
                ? link
                : `<div style="border-left:3px solid #dc2626;padding-left:6px;margin-left:-2px;">${link}</div>`;
        }

        // Type badge: PO = amber, SI = purple
        if (fn === "doc_type" && data.doc_type) {
            const isPO = data.doc_type === "PO";
            const c  = isPO ? "#d97706" : "#7c3aed";
            const bg = isPO ? "#fffbeb" : "#f5f3ff";
            value = `<span style="color:${c};background:${bg};font-weight:800;font-size:11px;
                border-radius:12px;padding:2px 8px;">${data.doc_type}</span>`;
        }

        // Party — hyperlink to Supplier or Customer
        if (fn === "party_name" && data.party) {
            const route = data.doc_type === "PO"
                ? `/app/supplier/${encodeURIComponent(data.party)}`
                : `/app/customer/${encodeURIComponent(data.party)}`;
            value = `<a href="${route}" style="text-decoration:none;color:#1F4E78;font-weight:500;"
                onclick="event.stopPropagation()">${frappe.utils.escape_html(data.party_name || data.party)}</a>`;
        }

        // Doc Value — bold
        if (fn === "doc_value" && flt(data.doc_value) > 0) {
            value = `<strong>${value}</strong>`;
        }

        // LR Status badge
        if (fn === "lr_status" && data.lr_status) {
            const ok = data.lr_status === "✓ Filled";
            const c  = ok ? "#16a34a" : "#dc2626";
            const bg = ok ? "#f0fdf4" : "#fef2f2";
            value = `<span style="color:${c};background:${bg};font-weight:700;font-size:11px;
                border-radius:12px;padding:2px 8px;">${data.lr_status}</span>`;
        }

        // Doc Status badge
        if (fn === "status" && data.status) {
            const statusMap = {
                "To Receive and Bill": "#dc2626",
                "To Bill":             "#f59e0b",
                "To Receive":          "#f59e0b",
                "Completed":           "#16a34a",
                "Closed":              "#6b7280",
                "Cancelled":           "#6b7280",
                "Unpaid":              "#dc2626",
                "Partly Paid":         "#f59e0b",
                "Paid":                "#16a34a",
                "Return":              "#6b7280",
                "Credit Note Issued":  "#7c3aed",
            };
            const c = statusMap[data.status] || "#374151";
            value = `<span style="color:${c};font-weight:600;font-size:11px;">
                ${frappe.utils.escape_html(data.status)}</span>`;
        }

        return value;
    },
};
