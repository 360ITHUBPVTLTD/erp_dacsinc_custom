frappe.query_reports["Purchase Order and Vendor Performance"] = {
    filters: [
        {
            fieldname: "date_range",
            label: __("Order Date Range"),
            fieldtype: "DateRange",
            default: [
                frappe.datetime.add_months(frappe.datetime.get_today(), -3),
                frappe.datetime.get_today(),
            ],
        },
        {
            fieldname: "due_date_range",
            label: __("Due Date Range"),
            fieldtype: "DateRange",
        },
        {
            fieldname: "po_type",
            label: __("PO Type"),
            fieldtype: "Select",
            options: [{ value: "", label: __("PO Type: All") }, "Subcontracting", "Normal"],
        },
        {
            fieldname: "supplier",
            label: __("Supplier / Job Worker"),
            fieldtype: "Link",
            options: "Supplier",
        },
        {
            fieldname: "item_code",
            label: __("Item"),
            fieldtype: "Link",
            options: "Item",
        },
        {
            fieldname: "sales_order",
            label: __("Sales Order"),
            fieldtype: "Link",
            options: "Sales Order",
        },
        {
            fieldname: "status",
            label: __("PO Status"),
            fieldtype: "MultiSelectList",
            get_data: function (txt) {
                return ["To Receive and Bill", "To Bill", "Completed", "Closed"]
                    .filter(v => !txt || v.toLowerCase().includes(txt.toLowerCase()))
                    .map(v => ({ value: v, description: "" }));
            },
        },
        {
            fieldname: "receipt_status",
            label: __("Receipt Status"),
            fieldtype: "MultiSelectList",
            get_data: function (txt) {
                return ["Fully Received", "Partially Received", "Not Received"]
                    .filter(v => !txt || v.toLowerCase().includes(txt.toLowerCase()))
                    .map(v => ({ value: v, description: "" }));
            },
        },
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
        {
            fieldname: "timeline_filter",
            label: __("Timeline"),
            fieldtype: "MultiSelectList",
            get_data: function (txt) {
                return ["On Time", "Late", "Overdue", "Due Today", "In Progress", "Received", "Completed", "Closed"]
                    .filter(v => !txt || v.toLowerCase().includes(txt.toLowerCase()))
                    .map(v => ({ value: v, description: "" }));
            },
        },
        {
            fieldname: "sco_status",
            label: __("SCO Status"),
            fieldtype: "Select",
            options: [{ value: "", label: __("SCO Status: All") }, "SCO Created", "No SCO"],
            depends_on: "eval:doc.po_type !== 'Normal'",
        },
        {
            fieldname: "so_linked",
            label: __("SO Link"),
            fieldtype: "Select",
            options: [{ value: "", label: __("SO Link: All") }, "Against SO", "Not Against SO"],
        },
    ],

    onload: function (report) {
        if (!document.getElementById("dac-pst-hl-style")) {
            $("<style id='dac-pst-hl-style'>" +
              ".dt-row.dac-row-hl .dt-cell { background-color: #fef9c3 !important; }" +
              "</style>").appendTo("head");
        }
        // FG items popup
        $(report.page.wrapper)
            .off("click.pst-fg")
            .on("click.pst-fg", ".pst-fg-btn", function (e) {
                e.stopPropagation();
                const raw   = $(this).attr("data-items") || "";
                const items = raw.split("|||").filter(Boolean);
                const list  = items.map(i =>
                    `<li style="padding:3px 0;">${frappe.utils.escape_html(i)}</li>`
                ).join("");
                frappe.msgprint({
                    title: __("Items"),
                    message: `<ul style="margin:4px 0 0;padding-left:20px;font-size:13px;">${list}</ul>`,
                    indicator: "blue",
                });
            });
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

        // PO Type badge
        if (fn === "po_type_label" && data.po_type_label) {
            const isSco = data.is_subcontracted;
            const cfg = isSco
                ? ["#1d4ed8", "#dbeafe", "Subcontracting"]
                : ["#374151", "#f3f4f6", "Normal PO"];
            value = `<span style="background:${cfg[1]};color:${cfg[0]};font-weight:700;
                        font-size:11px;padding:2px 9px;border-radius:12px;white-space:nowrap;">
                        ${cfg[2]}</span>`;
        }

        // Supplier — clickable link
        if (fn === "supplier_name" && data.supplier) {
            const sup = encodeURIComponent(data.supplier);
            value = `<a href="/app/supplier/${sup}"
                        style="color:#1d4ed8;text-decoration:none;font-weight:500;"
                        onclick="event.stopPropagation()">
                        ${frappe.utils.escape_html(data.supplier_name || "")}
                     </a>`;
        }

        // Items — single name or clickable count badge
        if (fn === "item_names") {
            const count = data.fg_item_count || 0;
            if (count > 1) {
                const esc = frappe.utils.escape_html(data.fg_items_full || "");
                value = `<span class="pst-fg-btn" data-items="${esc}"
                    style="color:#1d4ed8;cursor:pointer;font-weight:600;font-size:12px;
                    border-bottom:1px dashed #1d4ed8;white-space:nowrap;">
                    ${count} items ↗</span>`;
            }
        }

        // Status badge
        if (fn === "status") {
            const s = data.status || "";
            const cfg = {
                "Completed":           ["#15803d", "#dcfce7"],
                "Closed":              ["#374151", "#f3f4f6"],
                "To Receive and Bill": ["#1d4ed8", "#dbeafe"],
                "To Bill":             ["#b45309", "#fef9c3"],
            }[s] || ["#6b7280", "#f3f4f6"];
            value = `<span style="background:${cfg[1]};color:${cfg[0]};font-weight:600;
                        font-size:11px;padding:2px 8px;border-radius:12px;">
                        ${frappe.utils.escape_html(s)}</span>`;
        }

        // Receipt Status badge
        if (fn === "receipt_status" && data.receipt_status) {
            const cfg = {
                "Fully Received":    ["#15803d", "#dcfce7"],
                "Partially Received":["#1d4ed8", "#dbeafe"],
                "Not Received":      ["#b91c1c", "#fef2f2"],
            }[data.receipt_status] || ["#6b7280", "#f3f4f6"];
            value = `<span style="background:${cfg[1]};color:${cfg[0]};font-weight:600;
                        font-size:11px;padding:2px 8px;border-radius:12px;white-space:nowrap;">
                        ${frappe.utils.escape_html(data.receipt_status)}</span>`;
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

        // % Received — coloured
        if (fn === "pct_received") {
            const raw = parseFloat((data.pct_received || "0").replace("%", ""));
            const color = raw >= 100 ? "#15803d" : raw >= 50 ? "#b45309" : "#b91c1c";
            value = `<span style="color:${color};font-weight:700;">${frappe.utils.escape_html(data.pct_received || "")}</span>`;
        }

        // % Billed — coloured
        if (fn === "pct_billed") {
            const raw = parseFloat((data.pct_billed || "0").replace("%", ""));
            const color = raw >= 100 ? "#15803d" : raw >= 50 ? "#b45309" : "#b91c1c";
            value = `<span style="color:${color};font-weight:700;">${frappe.utils.escape_html(data.pct_billed || "")}</span>`;
        }

        // Timeline (on_time)
        if (fn === "on_time") {
            const t = data.on_time || "";
            let color = "#6b7280", fw = "500";
            if (t === "✓ On Time")           { color = "#15803d"; fw = "700"; }
            else if (t.startsWith("⚠ Late")) { color = "#b45309"; fw = "700"; }
            else if (t === "✓ Completed")    { color = "#15803d"; fw = "600"; }
            else if (t === "✓ Received")     { color = "#15803d"; fw = "600"; }
            else if (t === "✓ Closed")       { color = "#374151"; fw = "600"; }
            else if (t === "⚠ Overdue")      { color = "#b91c1c"; fw = "700"; }
            else if (t === "Due Today")      { color = "#b45309"; fw = "700"; }
            else if (t.startsWith("Due in")) { color = "#1d4ed8"; fw = "500"; }
            value = `<span style="color:${color};font-weight:${fw};">${frappe.utils.escape_html(t)}</span>`;
        }

        // PO Value — formatted currency
        if (fn === "grand_total" && data.grand_total != null) {
            value = `<span style="font-weight:600;">${value}</span>`;   // value: also the Print total
        }

        // SCO Status badge
        if (fn === "sco_status" && data.sco_status && data.sco_status !== "—") {
            const cfg = {
                "SCO Created": ["#15803d", "#dcfce7"],
                "No SCO":      ["#b91c1c", "#fef2f2"],
            }[data.sco_status] || ["#6b7280", "#f3f4f6"];
            value = `<span style="background:${cfg[1]};color:${cfg[0]};font-weight:600;
                        font-size:11px;padding:2px 8px;border-radius:12px;white-space:nowrap;">
                        ${frappe.utils.escape_html(data.sco_status)}</span>`;
        }

        // Delay days — red when positive
        if (fn === "delay_days" && typeof data.delay_days === "number" && data.delay_days > 0) {
            value = `<span style="color:#b91c1c;font-weight:700;">${data.delay_days}</span>`;
        }

        return value;
    },
};
