// Tax and Statutory Filing Tracker
// Dates are computed in Python from fixed compliance rules; no DB query.
// Each row shows what to file, days left, action required, and portal.
// KPI tiles filter via the hidden `bucket` filter. Row click = yellow highlight.

frappe.query_reports["Tax and Statutory Filing Tracker"] = {
    filters: [
        {
            fieldname: "from_date",
            label: __("From Date"),
            fieldtype: "Date",
            default: (function () {
                const d = frappe.datetime.get_today();
                const [y, m] = d.split("-").map(Number);
                const qm = m <= 3 ? 1 : m <= 6 ? 4 : m <= 9 ? 7 : 10;
                return `${y}-${String(qm).padStart(2, "0")}-01`;
            })(),
            reqd: 1,
        },
        {
            fieldname: "to_date",
            label: __("To Date"),
            fieldtype: "Date",
            default: frappe.datetime.add_months(frappe.datetime.get_today(), 6),
            reqd: 1,
        },
        {
            fieldname: "category",
            label: __("Category"),
            fieldtype: "Select",
            options: [{ value: "", label: __("Category: All") }, "GST", "TDS", "PF / ESI", "Professional Tax", "Income Tax", "MCA"],
        },
        {
            // Driven by tile clicks — not shown as a visible filter
            fieldname: "bucket",
            label: __("Filter"),
            fieldtype: "Select",
            options: [{ value: "", label: __("Filter: All") }, "Overdue", "Due This Week", "Due This Month", "Upcoming"],
            hidden: 1,
        },
    ],

    onload: function (report) {
        if (!document.getElementById("dac-row-hl-style")) {
            $("<style id='dac-row-hl-style'>" +
              ".dt-row.dac-row-hl .dt-cell { background-color: #fef9c3 !important; }" +
              "</style>").appendTo("head");
        }
        $(report.page.wrapper)
            .off("click.scc")
            .on("click.scc", ".scc-tile", function () {
                report.set_filter_value("bucket", $(this).attr("data-bucket") || "");
            });
    },

    after_datatable_render: function () {
        const curBucket = frappe.query_report.get_filter_value("bucket") || "";
        $(".scc-tile").each(function () {
            const active = curBucket !== "" && ($(this).attr("data-bucket") || "") === curBucket;
            $(this).css(
                "box-shadow",
                active
                    ? "0 0 0 2.5px #1F4E78, 0 4px 16px rgba(31,78,120,.18)"
                    : "0 2px 6px rgba(0,0,0,.07),0 5px 16px rgba(0,0,0,.08)"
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

        // Days Left — colour coded
        if (fn === "days_left") {
            const dl = typeof data.days_left === "number" ? data.days_left : null;
            if (dl === null) return value;
            if (dl < 0)        value = `<span style="color:#b91c1c;font-weight:700;">${dl}</span>`;
            else if (dl === 0) value = `<span style="color:#b45309;font-weight:700;">0</span>`;
            else if (dl <= 7)  value = `<span style="color:#b45309;font-weight:600;">${dl}</span>`;
            else if (dl <= 30) value = `<span style="color:#0e7490;">${dl}</span>`;
            else               value = `<span style="color:#9ca3af;">${dl}</span>`;
        }

        // Status badge — text derived from status key + days_left for detail
        if (fn === "status") {
            const dl  = typeof data.days_left === "number" ? data.days_left : 0;
            const cfg = {
                "Overdue":    { fg: "#b91c1c", bg: "#fef2f2", fw: "700",
                                text: `File Now · ${Math.abs(dl)}d overdue` },
                "Due Today":  { fg: "#b45309", bg: "#fffbeb", fw: "700",
                                text: "Due Today · Act Now" },
                "Urgent":     { fg: "#b45309", bg: "#fffbeb", fw: "700",
                                text: `In ${dl}d · Urgent` },
                "This Week":  { fg: "#0e7490", bg: "#ecfeff", fw: "600",
                                text: `In ${dl}d · This Week` },
                "This Month": { fg: "#0e7490", bg: "#ecfeff", fw: "500",
                                text: `In ${dl}d` },
                "Upcoming":   { fg: "#15803d", bg: "#f0fdf4", fw: "500",
                                text: `~${Math.round(dl / 7)}wks away` },
            }[data.status];
            if (cfg) {
                value = `<span style="color:${cfg.fg};background:${cfg.bg};font-size:0.76em;` +
                        `font-weight:${cfg.fw};border-radius:4px;padding:2px 7px;white-space:nowrap;">` +
                        `${frappe.utils.escape_html(cfg.text)}</span>`;
            }
        }

        // Category pill
        if (fn === "category") {
            const catMap = {
                "GST":              "#4338ca",
                "TDS":              "#0891b2",
                "PF / ESI":         "#7c3aed",
                "Professional Tax": "#b45309",
                "Income Tax":       "#15803d",
                "MCA":              "#374151",
            };
            const color = catMap[data.category];
            if (color) {
                value = `<span style="color:${color};background:${color}18;font-size:0.74em;` +
                        `font-weight:700;border-radius:4px;padding:2px 7px;white-space:nowrap;` +
                        `letter-spacing:.3px;">${frappe.utils.escape_html(data.category)}</span>`;
            }
        }

        // Portal badge
        if (fn === "portal" && data.portal) {
            const portalColors = {
                "GST Portal":          ["#4338ca", "#eef2ff"],
                "Income Tax e-Pay":    ["#15803d", "#f0fdf4"],
                "Income Tax Portal":   ["#15803d", "#f0fdf4"],
                "TRACES Portal":       ["#0891b2", "#ecfeff"],
                "EPFO Employer Portal":["#7c3aed", "#faf5ff"],
                "ESIC Portal":         ["#7c3aed", "#faf5ff"],
                "Karnataka e-Tax":     ["#b45309", "#fffbeb"],
                "MCA21 Portal":        ["#374151", "#f3f4f6"],
                "Internal / MCA21":    ["#6b7280", "#f9fafb"],
            };
            const pair = portalColors[data.portal] || ["#6b7280", "#f9fafb"];
            value = `<span style="color:${pair[0]};background:${pair[1]};font-size:0.74em;` +
                    `font-weight:600;border-radius:4px;padding:2px 7px;white-space:nowrap;">` +
                    `${frappe.utils.escape_html(data.portal)}</span>`;
        }

        return value;
    },
};
