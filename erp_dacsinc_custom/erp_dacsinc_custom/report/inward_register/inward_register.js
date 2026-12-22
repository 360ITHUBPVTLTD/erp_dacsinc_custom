frappe.query_reports["Inward Register"] = {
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
            fieldname: "receipt_type",
            label: __("Receipt Type"),
            fieldtype: "Select",
            options: [{ value: "", label: __("Receipt Type: All") }, "Material Inward", "Job Work"],
        },
        {
            fieldname: "supplier",
            label: __("Supplier / Job Worker"),
            fieldtype: "Link",
            options: "Supplier",
        },
        {
            fieldname: "item_group",
            label: __("Item Group"),
            fieldtype: "Link",
            options: "Item Group",
        },
        {
            fieldname: "item_code",
            label: __("Item"),
            fieldtype: "Link",
            options: "Item",
        },
        {
            fieldname: "status",
            label: __("Status"),
            fieldtype: "Select",
            options: [{ value: "", label: __("Status: All") }, "Draft", "To Bill", "Completed", "Closed", "Return Issued"],
        },
        {
            // Driven by clicking a KPI tile; also usable as a normal dropdown.
            fieldname: "bucket",
            label: __("View"),
            fieldtype: "Select",
            options: [{ value: "", label: __("View: All") }, "Material Inward", "Job Work", "With Rejections", "High Value"],
        },
        {
            fieldname: "show_draft",
            label: __("Show Draft"),
            fieldtype: "Check",
            default: 0,
        },
    ],

    onload: function (report) {
        if (!document.getElementById("dac-row-hl-style")) {
            $("<style id='dac-row-hl-style'>" +
              ".dt-row.dac-row-hl .dt-cell { background-color: #fef9c3 !important; }" +
              "</style>").appendTo("head");
        }
        $(report.page.wrapper)
            .off("click.inw")
            .on("click.inw", ".inw-tile", function () {
                const b = $(this).attr("data-bucket") || "";
                report.set_filter_value("bucket", b);
            });
    },

    after_datatable_render: function () {
        const cur = (frappe.query_report.get_filter_value("bucket") || "");
        $(".inw-tile").each(function () {
            const active = cur !== "" && ($(this).attr("data-bucket") || "") === cur;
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
        const raw = value;   // Print's Total row passes row 1's data on Float cells — use the cell's own value
        // Total row (screen: no row data; Print: is_total_row, or row 1's data on Currency / Float):
        // a column not added up stays blank, and no row badge or link is drawn on the row.
        if (column.disable_total && value === "") return "";
        if (data && data.is_total_row) return default_formatter(value, row, column, data);
        value = default_formatter(value, row, column, data);
        if (!data) return value;
        const fn = column.fieldname;

        // PR No / SCR No — red left-border when there are rejections
        if ((fn === "pr_no" || fn === "scr_no") && value) {
            if (flt(data.rejected_qty) > 0) {
                value = `<div style="border-left:3px solid #dc2626;padding-left:6px;margin-left:-2px;">${value}</div>`;
            }
        }

        // Type badge
        if (fn === "receipt_type" && data.receipt_type) {
            const isMI = data.receipt_type === "Material Inward";
            const c  = isMI ? "#0891b2" : "#7c3aed";
            const bg = isMI ? "#ecfeff" : "#f5f3ff";
            value = `<span style="color:${c};background:${bg};font-weight:700;font-size:11px;
                border-radius:12px;padding:2px 8px;">${frappe.utils.escape_html(data.receipt_type)}</span>`;
        }

        // Supplier — hyperlink
        if (fn === "supplier_name" && data.supplier) {
            const url = `/app/supplier/${encodeURIComponent(data.supplier)}`;
            value = `<a href="${url}" style="text-decoration:none;color:#1F4E78;font-weight:500;"
                onclick="event.stopPropagation()">${frappe.utils.escape_html(data.supplier_name || data.supplier)}</a>`;
        }

        // PO / SCO Ref — hyperlink to correct doctype based on receipt type
        if (fn === "order_ref" && data.order_ref && data.order_ref !== "—") {
            const refs = data.order_ref.split(", ");
            const route = data.receipt_type === "Material Inward"
                ? "purchase-order"
                : "subcontracting-order";
            const first = refs[0];
            const extra = refs.length > 1 ? ` <span style="color:#9ca3af;font-size:11px;">+${refs.length - 1}</span>` : "";
            value = `<a href="/app/${route}/${encodeURIComponent(first)}"
                style="text-decoration:none;color:#1d4ed8;"
                onclick="event.stopPropagation()">${frappe.utils.escape_html(first)}</a>${extra}`;
        }

        // Rejected Qty — red when > 0
        if (fn === "rejected_qty") {
            const qty = flt(raw);
            value = qty > 0
                ? `<span style="color:#dc2626;font-weight:700;">${qty}</span>`
                : `<span style="color:#9ca3af;">0</span>`;
        }

        // Rejection % — colour-coded
        if (fn === "rejection_pct") {
            const pct = flt(data.rejection_pct);
            if (pct === 0) {
                value = `<span style="color:#9ca3af;">0%</span>`;
            } else if (pct <= 2) {
                value = `<span style="color:#f59e0b;font-weight:600;">${pct.toFixed(2)}%</span>`;
            } else {
                value = `<span style="color:#dc2626;font-weight:700;">${pct.toFixed(2)}%</span>`;
            }
        }

        // Value — bold and amber for high value (> 50k)
        if (fn === "grand_total") {
            const v = flt(data.grand_total);
            if (v > 50000) {
                value = `<strong style="color:#d97706;">${value}</strong>`;
            } else if (v > 0) {
                value = `<strong>${value}</strong>`;
            }
        }

        // Status badge
        if (fn === "status" && data.status) {
            const statusMap = {
                "Draft":          ["#6b7280", "#f9fafb"],
                "To Bill":        ["#f59e0b", "#fffbeb"],
                "Completed":      ["#16a34a", "#f0fdf4"],
                "Closed":         ["#16a34a", "#f0fdf4"],
                "Return Issued":  ["#7c3aed", "#f5f3ff"],
                "Cancelled":      ["#dc2626", "#fef2f2"],
            };
            const [c, bg] = statusMap[data.status] || ["#374151", "#f9fafb"];
            value = `<span style="color:${c};background:${bg};font-weight:700;font-size:11px;
                border-radius:12px;padding:2px 8px;">${frappe.utils.escape_html(data.status)}</span>`;
        }

        return value;
    },
};
