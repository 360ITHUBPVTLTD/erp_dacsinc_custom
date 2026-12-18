frappe.query_reports["Order Fulfilment and On-Time Delivery"] = {
    filters: [
        // ── Date range (optional — blank = all time) ──────────────────────
        {
            fieldname: "date_range",
            label: __("Order Date Range"),
            fieldtype: "DateRange",
        },
        {
            fieldname: "committed_date_range",
            label: __("Committed Delivery Range"),
            fieldtype: "DateRange",
        },
        // ── Party filters ─────────────────────────────────────────────────
        {
            fieldname: "sales_order",
            label: __("Sales Order"),
            fieldtype: "Link",
            options: "Sales Order",
        },
        {
            fieldname: "customer",
            label: __("Customer"),
            fieldtype: "Link",
            options: "Customer",
        },
        {
            fieldname: "sales_person",
            label: __("Sales Person"),
            fieldtype: "Link",
            options: "Sales Person",
        },
        {
            fieldname: "merchandiser",
            label: __("Merchandiser"),
            fieldtype: "Link",
            options: "User",
            get_query: function () {
                return {
                    query: "erp_dacsinc_custom.erp_dacsinc_custom.report.order_fulfilment_and_on_time_delivery.order_fulfilment_and_on_time_delivery.merchandiser_query",
                };
            },
        },
        // ── Category & Status — MultiSelectList ───────────────────────────
        {
            fieldname: "order_category",
            label: __("Order Category"),
            fieldtype: "MultiSelectList",
            get_data: function (txt) {
                return ["Corporate", "School"].filter(v =>
                    !txt || v.toLowerCase().includes(txt.toLowerCase())
                ).map(v => ({ value: v, description: "" }));
            },
        },
        // ── On-Time filter — MultiSelectList ─────────────────────────────
        {
            fieldname: "on_time_filter",
            label: __("On-Time Status"),
            fieldtype: "MultiSelectList",
            get_data: function (txt) {
                return ["On time", "Delayed", "Overdue", "In progress", "Closed"]
                    .filter(v => !txt || v.toLowerCase().includes(txt.toLowerCase()))
                    .map(v => ({ value: v, description: "" }));
            },
        },
        // ── Fulfilment Stage — MultiSelectList ────────────────────────────
        {
            fieldname: "stage_filter",
            label: __("Fulfilment Stage"),
            fieldtype: "MultiSelectList",
            get_data: function (txt) {
                return [
                    "Delivered & Billed",
                    "Delivered (to bill)",
                    "Partially Dispatched",
                    "In Production / Pending",
                    "Closed (Delivered)",
                    "Closed (Partial Dispatch)",
                    "Closed (No Dispatch)",
                ].filter(v => !txt || v.toLowerCase().includes(txt.toLowerCase()))
                 .map(v => ({ value: v, description: "" }));
            },
        },
        // ── Dispatch Status — MultiSelectList ─────────────────────────────
        {
            fieldname: "dispatch_status",
            label: __("Dispatch Status"),
            fieldtype: "MultiSelectList",
            get_data: function (txt) {
                return ["Fully Dispatched", "Partially Dispatched", "Not Dispatched"]
                    .filter(v => !txt || v.toLowerCase().includes(txt.toLowerCase()))
                    .map(v => ({ value: v, description: "" }));
            },
        },
        // ── Billing Status — MultiSelectList ──────────────────────────────
        {
            fieldname: "billing_status",
            label: __("Billing Status"),
            fieldtype: "MultiSelectList",
            get_data: function (txt) {
                return ["Fully Billed", "Partially Billed", "Not Billed"]
                    .filter(v => !txt || v.toLowerCase().includes(txt.toLowerCase()))
                    .map(v => ({ value: v, description: "" }));
            },
        },
        // ── Item ──────────────────────────────────────────────────────────
        {
            fieldname: "item_code",
            label: __("Item"),
            fieldtype: "Link",
            options: "Item",
        },
        // ── Bulk orders toggle ────────────────────────────────────────────
        {
            fieldname: "show_bulk_orders",
            label: __("Show Bulk Production Orders"),
            fieldtype: "Check",
            default: 0,
        },
    ],

    onload: function (report) {
        if (!document.getElementById("dac-ofotd-hl-style")) {
            $("<style id='dac-ofotd-hl-style'>" +
              ".dt-row.dac-row-hl .dt-cell { background-color: #fef9c3 !important; }" +
              "</style>").appendTo("head");
        }
    },

    after_datatable_render: function () {
        // Row click highlight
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

        // Customer — clickable link
        if (fn === "customer_name" && data.customer) {
            const enc = encodeURIComponent(data.customer);
            value = `<a href="/app/customer/${enc}"
                        style="color:#1d4ed8;text-decoration:none;font-weight:500;"
                        onclick="event.stopPropagation()">
                        ${frappe.utils.escape_html(data.customer_name || "")}
                     </a>`;
        }

        // Category badge
        if (fn === "order_category" && data.order_category) {
            const cfg = {
                "Corporate": ["#4338ca", "#eef2ff"],
                "School":    ["#15803d", "#f0fdf4"],
            }[data.order_category] || ["#6b7280", "#f3f4f6"];
            value = `<span style="background:${cfg[1]};color:${cfg[0]};font-weight:700;
                        font-size:11px;padding:2px 8px;border-radius:12px;letter-spacing:.2px;">
                        ${frappe.utils.escape_html(data.order_category)}</span>`;
        }

        // On-Time badge
        if (fn === "on_time" && data.on_time) {
            const cfg = {
                "On time":    ["#15803d", "#dcfce7"],
                "Delayed":    ["#b91c1c", "#fef2f2"],
                "Overdue":    ["#b91c1c", "#fef2f2"],
                "In progress":["#6b7280", "#f3f4f6"],
                "Closed":     ["#374151", "#f3f4f6"],
            }[data.on_time] || ["#6b7280", "#f3f4f6"];
            value = `<span style="background:${cfg[1]};color:${cfg[0]};font-weight:700;
                        font-size:11px;padding:2px 8px;border-radius:12px;">
                        ${frappe.utils.escape_html(data.on_time)}</span>`;
        }

        // Fulfilment Stage badge
        if (fn === "stage" && data.stage) {
            const cfg = {
                "Delivered & Billed":        ["#15803d", "#dcfce7"],
                "Delivered (to bill)":       ["#0e7490", "#ecfeff"],
                "Partially Dispatched":      ["#1d4ed8", "#dbeafe"],
                "In Production / Pending":   ["#6366f1", "#eef2ff"],
                "Closed (Delivered)":        ["#374151", "#f3f4f6"],
                "Closed (Partial Dispatch)": ["#374151", "#f3f4f6"],
                "Closed (No Dispatch)":      ["#374151", "#f3f4f6"],
            }[data.stage] || ["#6b7280", "#f3f4f6"];
            value = `<span style="background:${cfg[1]};color:${cfg[0]};font-weight:600;
                        font-size:11px;padding:2px 8px;border-radius:12px;white-space:nowrap;">
                        ${frappe.utils.escape_html(data.stage)}</span>`;
            if (data.is_bulk_order) {
                value += ` <span style="background:#fef9c3;color:#b45309;font-size:10px;
                            font-weight:700;padding:1px 5px;border-radius:4px;">BPO</span>`;
            }
        }

        // Dispatch Status badge
        if (fn === "dispatch_status" && data.dispatch_status) {
            const cfg = {
                "Fully Dispatched":    ["#15803d", "#dcfce7"],
                "Partially Dispatched":["#1d4ed8", "#dbeafe"],
                "Not Dispatched":      ["#b91c1c", "#fef2f2"],
            }[data.dispatch_status] || ["#6b7280", "#f3f4f6"];
            value = `<span style="background:${cfg[1]};color:${cfg[0]};font-weight:600;
                        font-size:11px;padding:2px 8px;border-radius:12px;white-space:nowrap;">
                        ${frappe.utils.escape_html(data.dispatch_status)}</span>`;
        }

        // Billing Status badge
        if (fn === "billing_status" && data.billing_status) {
            const cfg = {
                "Fully Billed":    ["#15803d", "#dcfce7"],
                "Partially Billed":["#b45309", "#fef3c7"],
                "Not Billed":      ["#b91c1c", "#fef2f2"],
            }[data.billing_status] || ["#6b7280", "#f3f4f6"];
            value = `<span style="background:${cfg[1]};color:${cfg[0]};font-weight:600;
                        font-size:11px;padding:2px 8px;border-radius:12px;white-space:nowrap;">
                        ${frappe.utils.escape_html(data.billing_status)}</span>`;
        }

        // Days Late / Early
        if (fn === "delay_days") {
            const d = data.delay_days;
            if (d === null || d === undefined || d === "") return `<span style="color:#9ca3af;">—</span>`;
            const ot = data.on_time;
            if (ot === "Overdue")
                value = `<span style="color:#b91c1c;font-weight:700;">${d}d overdue</span>`;
            else if (ot === "Delayed")
                value = `<span style="color:#dc2626;font-weight:700;">${d}d late</span>`;
            else if (ot === "On time" && d < 0)
                value = `<span style="color:#15803d;font-weight:600;">${Math.abs(d)}d early</span>`;
            else if (ot === "On time")
                value = `<span style="color:#15803d;font-weight:600;">On time</span>`;
        }

        // % Delivered — coloured, 2 decimal places
        if (fn === "per_delivered") {
            const pct = parseFloat(data.per_delivered || 0);
            const color = pct >= 100 ? "#15803d" : pct >= 50 ? "#b45309" : "#b91c1c";
            value = `<span style="color:${color};font-weight:600;">${pct.toFixed(2)}%</span>`;
        }

        // % Billed — coloured, 2 decimal places
        if (fn === "per_billed") {
            const pct = parseFloat(data.per_billed || 0);
            const color = pct >= 100 ? "#15803d" : pct >= 50 ? "#b45309" : "#b91c1c";
            value = `<span style="color:${color};font-weight:600;">${pct.toFixed(2)}%</span>`;
        }

        return value;
    },
};
