frappe.query_reports["Finance Billing and Collections"] = {
    filters: [
        // ── Date range (optional — blank = all time) ──────────────────────
        {
            fieldname: "date_range",
            label: __("Date Range"),
            fieldtype: "DateRange",
        },
        // ── Side toggle ───────────────────────────────────────────────────
        {
            fieldname: "side",
            label: __("Side"),
            fieldtype: "Select",
            options: "Sales\nPurchase",
            default: "Sales",
        },
        // ── Doc Type (Sales) — "Doc Type: All" (blank) = invoices and credit notes together ──
        {
            fieldname: "doc_type",
            label: __("Doc Type"),
            fieldtype: "Select",
            options: [{ value: "", label: __("Doc Type: All") }, "Invoice", "Credit Note"],
            default: "Invoice",
            depends_on: "eval:doc.side!='Purchase'",
        },
        // ── Doc Type (Purchase) — blank = bills and debit notes together ──
        {
            fieldname: "doc_type_pi",
            label: __("Doc Type"),
            fieldtype: "Select",
            options: [{ value: "", label: __("Doc Type: All") }, "Invoice", "Debit Note"],
            default: "Invoice",
            depends_on: "eval:doc.side=='Purchase'",
        },
        // ── Invoice Type (Sales; with Doc Type: All also the credit note types) ──
        {
            fieldname: "invoice_type",
            label: __("Invoice Type"),
            fieldtype: "MultiSelectList",
            depends_on: "eval:doc.side!='Purchase' && doc.doc_type!='Credit Note'",
            get_data: function (txt) {
                const all = !frappe.query_report.get_filter_value("doc_type");
                return ["Normal", "POS"].concat(all ? ["CN · Regular", "CN · POS"] : []).filter(v =>
                    !txt || v.toLowerCase().includes(txt.toLowerCase())
                ).map(v => ({ value: v, description: "" }));
            },
        },
        // ── Payment Status ────────────────────────────────────────────────
        {
            fieldname: "payment_status",
            label: __("Payment Status"),
            fieldtype: "MultiSelectList",
            get_data: function (txt) {
                return ["Paid", "Partly Paid", "Unpaid"].filter(v =>
                    !txt || v.toLowerCase().includes(txt.toLowerCase())
                ).map(v => ({ value: v, description: "" }));
            },
        },
        // ── Sales-side party filters ──────────────────────────────────────
        {
            fieldname: "customer",
            label: __("Customer"),
            fieldtype: "Link",
            options: "Customer",
            depends_on: "eval:doc.side!='Purchase'",
        },
        {
            fieldname: "customer_group",
            label: __("Customer Group"),
            fieldtype: "Link",
            options: "Customer Group",
            depends_on: "eval:doc.side!='Purchase'",
        },
        {
            fieldname: "merchandiser",
            label: __("Merchandiser"),
            fieldtype: "Link",
            options: "User",
            depends_on: "eval:doc.side!='Purchase'",
            get_query: function () {
                return {
                    query: "erp_dacsinc_custom.erp_dacsinc_custom.report.order_fulfilment_and_on_time_delivery.order_fulfilment_and_on_time_delivery.merchandiser_query",
                };
            },
        },
        {
            fieldname: "sales_person",
            label: __("Sales Person"),
            fieldtype: "Link",
            options: "Sales Person",
            depends_on: "eval:doc.side!='Purchase'",
        },
        // ── Purchase-side party filters ───────────────────────────────────
        {
            fieldname: "supplier",
            label: __("Supplier"),
            fieldtype: "Link",
            options: "Supplier",
            depends_on: "eval:doc.side=='Purchase'",
        },
        {
            fieldname: "supplier_group",
            label: __("Supplier Group"),
            fieldtype: "Link",
            options: "Supplier Group",
            depends_on: "eval:doc.side=='Purchase'",
        },
        // ── Reference / GSTIN search ──────────────────────────────────────
        {
            fieldname: "po_no",
            label: __("Customer PO No"),
            fieldtype: "Data",
            depends_on: "eval:doc.side!='Purchase'",
        },
        {
            fieldname: "customer_gstin",
            label: __("Customer GSTIN"),
            fieldtype: "Data",
            depends_on: "eval:doc.side!='Purchase'",
        },
        {
            fieldname: "no_gstin",
            label: __("No GSTIN only"),
            fieldtype: "Check",
        },
        {
            fieldname: "bill_no",
            label: __("Supplier Invoice No"),
            fieldtype: "Data",
            depends_on: "eval:doc.side=='Purchase'",
        },
        {
            fieldname: "supplier_gstin",
            label: __("Supplier GSTIN"),
            fieldtype: "Data",
            depends_on: "eval:doc.side=='Purchase'",
        },
    ],

    onload: function (report) {
        if (!document.getElementById("dac-fbc-hl-style")) {
            $("<style id='dac-fbc-hl-style'>" +
              ".dt-row.dac-row-hl .dt-cell { background-color: #fef9c3 !important; }" +
              "</style>").appendTo("head");
        }

        const $wrap = $(report.page.wrapper);

        // Credit Note popup
        $wrap.off("click.fbc-cn").on("click.fbc-cn", ".fbc-cn-btn", function (e) {
            e.stopPropagation();
            const cns = ($(this).attr("data-cns") || "").split("|||").filter(Boolean);
            const list = cns.map(c =>
                `<li style="padding:3px 0;"><a href="/app/sales-invoice/${encodeURIComponent(c)}"
                    style="color:#1d4ed8;" onclick="event.stopPropagation()">${
                    frappe.utils.escape_html(c)}</a></li>`
            ).join("");
            frappe.msgprint({
                title: __("Linked Credit Notes"),
                message: `<ul style="margin:4px 0 0;padding-left:18px;font-size:13px;">${list}</ul>`,
                indicator: "blue",
            });
        });

        // Debit Note popup
        $wrap.off("click.fbc-dn").on("click.fbc-dn", ".fbc-dn-btn", function (e) {
            e.stopPropagation();
            const dns = ($(this).attr("data-dns") || "").split("|||").filter(Boolean);
            const list = dns.map(d =>
                `<li style="padding:3px 0;"><a href="/app/purchase-invoice/${encodeURIComponent(d)}"
                    style="color:#1d4ed8;" onclick="event.stopPropagation()">${
                    frappe.utils.escape_html(d)}</a></li>`
            ).join("");
            frappe.msgprint({
                title: __("Linked Debit Notes"),
                message: `<ul style="margin:4px 0 0;padding-left:18px;font-size:13px;">${list}</ul>`,
                indicator: "blue",
            });
        });

        // Address popup
        $wrap.off("click.fbc-addr").on("click.fbc-addr", ".fbc-addr-btn", function (e) {
            e.stopPropagation();
            const title    = $(this).attr("data-addr-title") || __("Address");
            const full     = ($(this).attr("data-addr-full") || "").replace(/\\n/g, "\n");
            const lines    = full.split("\n").filter(Boolean).map(l =>
                `<div style="padding:2px 0;">${frappe.utils.escape_html(l)}</div>`
            ).join("");
            frappe.msgprint({
                title,
                message: lines || __("No address details available"),
                indicator: "blue",
            });
        });
    },

    after_datatable_render: function () {
        const $dt = $(frappe.query_report.datatable.wrapper);

        // MOP detail popup
        $dt.off("click.fbc-mop").on("click.fbc-mop", ".fbc-mop-detail", function (e) {
            e.stopPropagation();
            const raw   = $(this).attr("data-mop") || "";
            const pairs = raw.split("~~").map(p => {
                const sep = p.indexOf("::");
                return sep > -1
                    ? { mode: p.slice(0, sep).trim(), amt: parseFloat(p.slice(sep + 2)) || 0 }
                    : null;
            }).filter(Boolean);
            const totalAmt = pairs.reduce((s, p) => s + p.amt, 0);
            const fmt = v => frappe.format_value
                ? frappe.format_value(v, { fieldtype: "Currency" })
                : "₹" + v.toLocaleString("en-IN", { minimumFractionDigits: 2 });
            const body = pairs.map(p =>
                `<div style="display:flex;justify-content:space-between;padding:7px 0;
                             border-bottom:1px solid #f3f4f6;">
                    <span style="color:#374151;">• ${frappe.utils.escape_html(p.mode)}</span>
                    <strong style="margin-left:24px;color:#1d4ed8;">${fmt(p.amt)}</strong>
                 </div>`
            ).join("") +
            `<div style="display:flex;justify-content:space-between;padding:8px 0 2px;
                         font-weight:700;color:#374151;">
                <span>${__("Total")}</span><span style="color:#15803d;">${fmt(totalAmt)}</span>
             </div>`;
            frappe.msgprint({ title: __("Modes of Payment"), message: body, indicator: "blue" });
        });

        // Row click highlight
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

        // ── Customer link ─────────────────────────────────────────────────
        if (fn === "customer_name" && data.customer) {
            const enc = encodeURIComponent(data.customer);
            return `<a href="/app/customer/${enc}" style="color:#1F4E78;font-weight:500;
                       text-decoration:none;" onclick="event.stopPropagation()">${
                       frappe.utils.escape_html(data.customer_name || data.customer)}</a>`;
        }

        // ── Supplier link ─────────────────────────────────────────────────
        if (fn === "supplier_name" && data.supplier) {
            const enc = encodeURIComponent(data.supplier);
            return `<a href="/app/supplier/${enc}" style="color:#1F4E78;font-weight:500;
                       text-decoration:none;" onclick="event.stopPropagation()">${
                       frappe.utils.escape_html(data.supplier_name || data.supplier)}</a>`;
        }

        // ── Invoice Type badge ────────────────────────────────────────────
        if (fn === "invoice_type" && data.invoice_type) {
            const map = {
                "Normal":        ["#0e7490", "#ecfeff"],
                "POS":           ["#4338ca", "#eef2ff"],
                "CN · Regular":  ["#6b7280", "#f3f4f6"],
                "CN · POS":      ["#374151", "#f9fafb"],
            };
            const [fg, bg] = map[data.invoice_type] || ["#6b7280", "#f3f4f6"];
            return `<span style="color:${fg};background:${bg};font-size:0.76em;font-weight:600;
                        border-radius:4px;padding:2px 7px;white-space:nowrap;">${
                        frappe.utils.escape_html(data.invoice_type)}</span>`;
        }

        // ── Payment Status ────────────────────────────────────────────────
        if (fn === "payment_status" && data.payment_status) {
            const map = {
                "Paid":        ["#15803d", "normal"],
                "Partly Paid": ["#f59e0b", "600"],
                "Unpaid":      ["#dc2626", "700"],
                "Return":      ["#6b7280", "normal"],
            };
            const cfg = map[data.payment_status];
            if (cfg) return `<span style="color:${cfg[0]};font-weight:${cfg[1]};">${
                frappe.utils.escape_html(data.payment_status)}</span>`;
        }

        // ── Outstanding (red if > 0) ──────────────────────────────────────
        if (fn === "outstanding_amount" && (parseFloat(data.outstanding_amount) || 0) > 0) {
            return `<span style="color:#dc2626;">${value}</span>`;
        }

        // ── Mode of Payment ───────────────────────────────────────────────
        if (fn === "mode_of_payment" && data) {
            const raw   = (data.mode_of_payment_raw || "").trim();
            const pairs = raw ? raw.split("~~").map(p => {
                const sep = p.indexOf("::");
                return sep > -1 ? { mode: p.slice(0, sep).trim() } : null;
            }).filter(Boolean) : [];
            const peNames = (data.payment_entry || "").trim();

            if (pairs.length > 1) {
                return `<span class="fbc-mop-detail" data-mop="${frappe.utils.escape_html(raw)}"
                    style="color:#4338ca;cursor:pointer;font-weight:600;
                           text-decoration:underline dotted;white-space:nowrap;"
                    title="${__("Click to see payment breakdown")}">${pairs.length} modes ↗</span>`;
            } else if (pairs.length === 1 && peNames) {
                const firstName = peNames.split(",")[0].trim();
                return `<a href="/app/payment-entry/${encodeURIComponent(firstName)}"
                    style="color:#4338ca;font-weight:600;text-decoration:none;"
                    onclick="event.stopPropagation()">${frappe.utils.escape_html(pairs[0].mode)} ↗</a>`;
            }
        }

        // ── Credit Notes (Sales) ──────────────────────────────────────────
        if (fn === "linked_credit_notes" && data) {
            if (!data.linked_credit_notes || data.linked_credit_notes === "—")
                return `<span style="color:#9ca3af;">—</span>`;
            const cns = (data.linked_cn_raw || "").split("|||").filter(Boolean);
            if (cns.length === 1)
                return `<a href="/app/sales-invoice/${encodeURIComponent(cns[0])}"
                    style="color:#1d4ed8;font-weight:500;" onclick="event.stopPropagation()">${
                    frappe.utils.escape_html(cns[0])}</a>`;
            return `<span class="fbc-cn-btn" data-cns="${frappe.utils.escape_html(data.linked_cn_raw)}"
                style="color:#4338ca;cursor:pointer;font-weight:600;text-decoration:underline dotted;"
                title="${__("Click to see credit notes")}">${
                frappe.utils.escape_html(data.linked_credit_notes)}</span>`;
        }

        // ── Debit Notes (Purchase) ────────────────────────────────────────
        if (fn === "linked_debit_notes" && data) {
            if (!data.linked_debit_notes || data.linked_debit_notes === "—")
                return `<span style="color:#9ca3af;">—</span>`;
            const dns = (data.linked_dn_raw || "").split("|||").filter(Boolean);
            if (dns.length === 1)
                return `<a href="/app/purchase-invoice/${encodeURIComponent(dns[0])}"
                    style="color:#1d4ed8;font-weight:500;" onclick="event.stopPropagation()">${
                    frappe.utils.escape_html(dns[0])}</a>`;
            return `<span class="fbc-dn-btn" data-dns="${frappe.utils.escape_html(data.linked_dn_raw)}"
                style="color:#4338ca;cursor:pointer;font-weight:600;text-decoration:underline dotted;"
                title="${__("Click to see debit notes")}">${
                frappe.utils.escape_html(data.linked_debit_notes)}</span>`;
        }

        // ── Addresses (title shown, full address in popup) ─────────────────
        if ((fn === "billing_address" || fn === "shipping_address") && data) {
            const title   = data[fn];
            const fullKey = fn === "billing_address" ? "billing_addr_full" : "shipping_addr_full";
            const full    = (data[fullKey] || "").trim();
            if (!title) return "";
            const esc     = frappe.utils.escape_html(title);
            const escFull = frappe.utils.escape_html(full).replace(/\n/g, "\\n");
            const label   = fn === "billing_address" ? __("Billing Address") : __("Shipping Address");
            return `<span class="fbc-addr-btn"
                data-addr-title="${label}: ${esc}"
                data-addr-full="${escFull}"
                style="color:#1d4ed8;cursor:pointer;text-decoration:underline dotted;font-size:12px;"
                title="${__("Click to see full address")}">${esc} ↗</span>`;
        }

        // ── SO No — link(s) ───────────────────────────────────────────────
        if (fn === "so_no" && data.so_no && data.so_no !== "—") {
            const sos = data.so_no.split(", ").filter(Boolean);
            if (sos.length === 1)
                return `<a href="/app/sales-order/${encodeURIComponent(sos[0])}"
                    style="color:#1d4ed8;font-weight:500;" onclick="event.stopPropagation()">${
                    frappe.utils.escape_html(sos[0])}</a>`;
            return `<span title="${frappe.utils.escape_html(data.so_no)}" style="color:#374151;">${
                sos.length} SOs</span>`;
        }

        // ── Remarks — truncate long text with tooltip ─────────────────────
        if (fn === "remarks" && data.remarks) {
            const r = data.remarks;
            if (r.length > 60)
                return `<span title="${frappe.utils.escape_html(r)}" style="color:#374151;">${
                    frappe.utils.escape_html(r.slice(0, 58))}…</span>`;
            return `<span style="color:#374151;">${frappe.utils.escape_html(r)}</span>`;
        }

        // ── Overdue days (red) ───────────────────────────────────────────
        if (fn === "overdue_days") {
            const n = parseInt(data.overdue_days) || 0;
            return n > 0 ? `<span style="color:#dc2626;font-weight:600;">${n}</span>` : "";
        }

        // ── e-Invoice status ─────────────────────────────────────────────
        if (fn === "einvoice_status" && data.einvoice_status) {
            const s = data.einvoice_status;
            const color = /generated/i.test(s) ? "#15803d" : /cancel|fail/i.test(s) ? "#dc2626"
                : /pending|retry/i.test(s) ? "#b45309" : "#6b7280";
            return `<span style="color:${color};font-weight:600;">${frappe.utils.escape_html(s)}</span>`;
        }

        // ── Customer / Supplier GSTIN ─────────────────────────────────────
        if (fn === "customer_gstin" || fn === "supplier_gstin") {
            const g = (data[fn] || "").trim();
            if (!g) return `<span style="color:#f59e0b;font-size:11px;font-weight:600;">No GSTIN</span>`;
            return `<span style="font-family:monospace;font-size:12px;color:#374151;">${frappe.utils.escape_html(g)}</span>`;
        }

        return value;
    },
};
