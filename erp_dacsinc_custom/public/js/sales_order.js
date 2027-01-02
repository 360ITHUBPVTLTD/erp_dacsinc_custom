// ================================================================
//  Sales Order — Client Script
//  File: erp_dacsinc_custom/public/js/sales_order.js
// ================================================================

// ================================================================
//  SECTION 1: FORM EVENT HANDLERS
// ================================================================

// The order's stage as on the Order Flow dashboard (so_stage.py), or who rejected it and why —
// in the form's headline, under the approval note. Drafts only get the rejection: the approval
// note above already says where a draft stands.
function so_stage_alert_html(st, frm) {
    if (!st) return '';
    const esc = frappe.utils.escape_html;
    const box = (bg, border, fg, body) => `<div style="font-size:13px; font-weight:500; color:${fg}; background-color:${bg};
        border:1px solid ${border}; padding:10px 14px; border-radius:6px; margin-bottom:15px;">${body}</div>`;
    if (st.workflow_state === 'Rejected') {
        const r = st.rejection || {};
        const who = [
            r.at ? __('at {0}', [__(r.at)]) : '',
            r.by ? __('by {0}', [esc(r.by)]) : '',
            r.on ? __('on {0}', [frappe.datetime.str_to_user(r.on)]) : '',
        ].filter(Boolean).join(' ');
        return box('#f8d7da', '#f5c6cb', '#721c24',
            `<i class="fa fa-times-circle"></i> <b>${__('Rejected')}</b> ${who}<br>`
            + `${__('Reason')}: ${r.reason ? esc(r.reason) : `<i>${__('not given')}</i>`}`);
    }
    // Bulk / make-to-stock order: the sales Order Stage (Draft Pick List, etc.) is meaningless here — show a
    // production-oriented line instead. The precise per-item production status is in the Item Plan below.
    if (frm.doc.custom_is_bulk_order) {
        const mode = frm.doc.custom_bulk_produce_mode === 'Only Shortfall' ? __('Only Shortfall') : __('Full Production');
        const msg = frm.doc.docstatus === 0 ? __('Bulk / Make-to-Stock Order — awaiting approval')
            : (['Closed', 'Completed'].includes(frm.doc.status) ? __('Bulk Production — produced into stock')
                : __('Bulk / Make-to-Stock Order — in production'));
        return box('#eef6ff', '#b6daff', '#1a4a6e',
            `<i class="fa fa-industry"></i> <b>${esc(msg)}</b> · ${esc(mode)}`
            + ` <span class="text-muted">— ${__('see the Item Stock & Action Plan below')}</span>`);
    }
    if (frm.doc.docstatus === 0 || !st.custom_order_stage) return '';
    const detail = st.custom_stage_detail && st.custom_stage_detail !== st.custom_order_stage
        ? ` <span class="text-muted">— ${esc(st.custom_stage_detail)}</span>` : '';
    const extra = [
        st.custom_needs_invoice && st.custom_order_stage !== 'Dispatched — Invoice Pending' ? __('Also needs invoice') : '',
        st.custom_rm_ready_for_sco ? __('RM ready — make Subcontract PO') : '',
    ].filter(Boolean).map(t => ` · <span style="color:var(--orange-600);">${t}</span>`).join('');
    return box('var(--fg-color)', 'var(--border-color)', 'var(--text-color)',
        `${__('Order Stage')}: <span class="indicator-pill ${st.color || 'gray'}">${esc(__(st.custom_order_stage))}</span>`
        + detail + extra);
}

frappe.ui.form.on('Sales Order', {
    // The top Delivery Date goes to every line. ERPNext fills only blank lines, and on save puts the latest line date back on
    // top, so a changed date was lost (and an old line date gave "Expected Delivery Date should be after Sales Order Date").
    // A line that needs its own date is changed after this.
    delivery_date: function (frm) {
        if (!frm.doc.delivery_date) return;
        const rows = (frm.doc.items || []).filter(d => d.delivery_date !== frm.doc.delivery_date);
        rows.forEach(d => { d.delivery_date = frm.doc.delivery_date; });
        if (!rows.length) return;
        frm.refresh_field('items');
        frappe.show_alert({ message: __('Delivery Date set on {0} item line(s).', [rows.length]), indicator: 'green' }, 4);
    },
    // Bulk / make-to-stock order: confirm "Bulk Approve" with a clear item breakdown — which items are produced
    // from a BOM (subcontract / in-house) and which are bought (Purchase Order). Returns a Promise; rejecting it
    // aborts the workflow transition. Only fires for the Bulk Approve action on a bulk order.
    before_workflow_action: function (frm) {
        if (frm.selected_workflow_action !== 'Bulk Approve' || !frm.doc.custom_is_bulk_order) return;
        return new Promise((resolve, reject) => {
            const items = frm.doc.items || [];
            const bom_n = items.filter(i => i.bom_no).length;
            const buy_n = items.length - bom_n;
            const rows = items.map((it, i) => `<tr>
                <td class="text-center">${i + 1}</td>
                <td style="text-align:left;">${esc(it.item_name || it.item_code)}<div class="so-micro">${esc(it.item_code)}</div></td>
                <td style="text-align:right;">${flt(it.qty)} <span class="so-micro">${esc(it.uom || it.stock_uom || '')}</span></td>
                <td style="text-align:left;">${it.bom_no
                    ? `<span class="so-chip so-chip--bom"><i class="fa fa-sitemap"></i> BOM</span> ${__('Produce — Subcontract / In-house')}`
                    : `<span class="text-muted"><i class="fa fa-shopping-cart"></i> ${__('Buy — Purchase Order')}</span>`}</td>
            </tr>`).join('');
            let settled = false;
            const d = new frappe.ui.Dialog({
                title: __('Approve Bulk Production Order — {0}', [frm.doc.name]), size: 'large',
                fields: [{
                    fieldtype: 'HTML', fieldname: 'b', options:
                        `<div class="text-muted" style="font-size:12px;margin-bottom:8px;">${__('Make-to-stock order — produced into stock, no delivery or invoice. Approving starts production for these items:')}</div>
                     <div style="margin-bottom:8px;font-size:13px;"><b>${items.length}</b> ${__('item(s)')} &middot; <b>${bom_n}</b> ${__('produced from a BOM')} &middot; <b>${buy_n}</b> ${__('bought (no BOM)')}.</div>
                     <table class="table table-bordered" style="font-size:12px;"><thead><tr>
                        <th class="text-center" style="width:36px;">#</th><th style="text-align:left;">${__('Item')}</th>
                        <th style="text-align:right;">${__('Qty')}</th><th style="text-align:left;">${__('Production Route')}</th></tr></thead>
                        <tbody>${rows || `<tr><td colspan="4" class="text-muted text-center">${__('No items.')}</td></tr>`}</tbody></table>`
                }],
                primary_action_label: __('Approve & Start Production'),
                // freeze again for Frappe's apply_workflow call (it unfreezes once that finishes)
                primary_action: () => { settled = true; frappe.dom.freeze(); resolve(); d.hide(); },
            });
            d.set_secondary_action_label(__('Cancel'));
            d.set_secondary_action(() => d.hide());
            d.onhide = () => { if (!settled) reject(); };
            // Frappe freezes the screen before before_workflow_action (form/workflow.js), so this dialog opened
            // under the grey layer and nothing could be clicked; Cancel left it frozen. Lift it while the dialog is open.
            frappe.dom.unfreeze();
            d.show();
        });
    },
    refresh: function (frm) {
        // On submitted SOs only the sales_team child table should be editable.
        // Lock every field with allow_on_submit=1 (standard + custom) except sales_team,
        // so workflow-state edit access doesn't bleed through to unrelated fields.
        if (frm.doc.docstatus === 1) {
            frm.meta.fields
                .filter(df => df.allow_on_submit && df.fieldname !== 'sales_team')
                .forEach(df => frm.set_df_property(df.fieldname, 'allow_on_submit', 0));
        }

        // --- Show Who Needs to Approve (Workflow Approver Indicator) ---
        if (!frm.is_new()) {
            frappe.call({
                method: 'erp_dacsinc_custom.order_flow_api.get_so_approvers',
                args: { sales_order: frm.doc.name }
            }).then(r => {
                const info = r.message;
                if (info) {
                    let html = '';
                    if (info.state === 'Pending Merchandiser Approval') {
                        if (info.merchandiser) {
                            html = `<div style="font-size: 13px; font-weight: 500; color: #721c24; background-color: #f8d7da; border-color: #f5c6cb; padding: 10px 14px; border-radius: 6px; border: 1px solid; margin-bottom: 15px;">
                                <i class="fa fa-info-circle"></i> ${__('Pending Merchandiser Approval. (Waiting for Merchandiser Approval: {0})', [info.merchandiser_fullname])}
                            </div>`;
                        } else {
                            html = `<div style="font-size: 13px; font-weight: 500; color: #856404; background-color: #fff3cd; border-color: #ffeeba; padding: 10px 14px; border-radius: 6px; border: 1px solid; margin-bottom: 15px;">
                                <i class="fa fa-exclamation-triangle"></i> ${__('Pending Merchandiser Approval. (Waiting for Merchandiser Approval - Unassigned)')}
                            </div>`;
                        }
                    } else if (info.state === 'Pending Final Approval') {
                        const list = info.final_approvers && info.final_approvers.length ? info.final_approvers.join(', ') : __('System Manager');
                        html = `<div style="font-size: 13px; font-weight: 500; color: #0c5460; background-color: #d1ecf1; border-color: #bee5eb; padding: 10px 14px; border-radius: 6px; border: 1px solid; margin-bottom: 15px;">
                            <i class="fa fa-info-circle"></i> ${__('Pending Final Approval. Allowed Approvers: {0}', [list])}
                        </div>`;

                        const is_final = info.final_users && info.final_users.includes(frappe.session.user);
                        const is_admin = frappe.user_roles.includes("System Manager") || frappe.session.user === "Administrator";
                        if (!is_final && !is_admin) {
                            if (frm.page.actions_btn_group) {
                                frm.page.actions_btn_group.hide();
                            }
                            frm.page.clear_actions_menu();
                        }
                    }

                    html += so_stage_alert_html(info.stage, frm);
                    // Frappe v15's set_headline APPENDS a block (layout.show_message) — refresh runs
                    // more than once (load, save, reload after an action), so clear first or the
                    // banner shows twice.
                    frm.dashboard.clear_headline();
                    if (html) {
                        frm.dashboard.set_headline(html);
                    } else {
                        frm.dashboard.clear_headline();
                    }
                }
            });
        }

        // --- Remove standard "Create" buttons outside our flow ---
        // Pick List / Delivery Note / Sales Invoice are made from the Item Stock & Action Plan
        // and the Order Flow dashboard; so is a Material Request (the widget's Request / Raise MR
        // asks only for what is short — Create › Material Request copied every line and confused
        // users). Our "Create Purchase Order" and Payment (advance against the order) stay. ERPNext
        // adds some of these late (after async calls), so the removal repeats — one pass at 500 ms
        // left them all showing.
        dacs_hide_create_buttons(frm, ['Maintenance Visit', 'Maintenance Schedule', 'Work Order', 'Purchase Order',
            'Project', 'Payment Request', 'Material Request', 'Request for Raw Materials', 'Pick List', 'Delivery Note',
            'Sales Invoice']);

        // --- Custom "Create Purchase Order" button (submitted docs only) ---
        // A bulk / make-to-stock order has no standard "Create" actions — production is raised from the Item
        // Stock & Action Plan below (Subcontract PO / Purchase Order / Raw Material MR). Hide the Create group.
        if (frm.doc.custom_is_bulk_order) {
            const hide_create = () => {
                if (frm.page && frm.page.inner_toolbar) {
                    frm.page.inner_toolbar.find('.inner-group-button[data-label="Create"]').hide();
                }
            };
            [0, 300, 800, 1500, 2500].forEach(d => setTimeout(hide_create, d));
        } else if (frm.doc.docstatus === 1) {
            frm.add_custom_button(__('Create Purchase Order'), function () {
                frappe.new_doc('Purchase Order', {});
            }, __('Create'));
        }

        // --- Clear all custom HTML sections before re-rendering ---
        const custom_fields_to_clear = [
            'custom_delivery_note_html',
            'custom_sales_invoice_html',
            'custom_stock_reservation_html',
            'custom_available_quantity_html',
            'custom_material_request_html'
        ];
        custom_fields_to_clear.forEach(fieldname => {
            if (frm.fields_dict[fieldname]) {
                frm.fields_dict[fieldname].$wrapper.html('');
            }
        });

        // --- No invoice / payment money for users without Sales Invoice access
        //     (e.g. Merchandiser User): Advance Paid and the Payment Terms schedule
        //     (amounts and due dates) are hidden; "% Amount Billed" stays as an
        //     indication (invoice_money.py, docs/merchandiser-purchase.md). ---
        if (!frappe.model.can_read('Sales Invoice')) {
            ['advance_paid', 'payment_terms_section', 'payment_terms_template', 'payment_schedule']
                .forEach(f => frm.fields_dict[f] && frm.toggle_display(f, false));
        }

        // --- Reset cached stock data ---
        frm.custom_stock_data = {};

        // --- Render tables ---
        generate_stock_overview_table(frm);

        if (!frm.is_new()) {
            generate_procurement_table(frm);
            generate_delivery_note_table(frm);
            generate_sales_invoice_table(frm);
        }

        // --- Print Sales Order button (only once submitted) ---
        frm.remove_custom_button(__('Print Sales Order'));
        if (frm.doc.docstatus === 1) {
            frm.add_custom_button(__('Print Sales Order'), () => {
                window.open(
                    `/api/method/frappe.utils.print_format.download_pdf?doctype=Sales%20Order&name=${frm.doc.name}&format=Sales%20Order%20Print%20Format%203&letterhead=DAC%20Letter%20Header`
                );
            }).css({
                'background-color': '#6c757d',
                'color': '#FFFFFF',
                'border-color': '#6c757d'
            });
        }
    },

    items_add: function (frm) {
        generate_stock_overview_table(frm);
    },

    items_remove: function (frm) {
        generate_stock_overview_table(frm);
    }
});

frappe.ui.form.on('Sales Order Item', {
    item_code: function (frm) {
        setTimeout(() => generate_stock_overview_table(frm), 300);
    },
    qty: function (frm) {
        setTimeout(() => generate_stock_overview_table(frm), 300);
    },
    warehouse: function (frm) {
        setTimeout(() => generate_stock_overview_table(frm), 300);
    }
});


// ================================================================
//  SECTION 2: STYLES
//  Injected once into <head>.
//  Palette = the original widget colours, kept as named variables so
//  every status, number and header pulls from one place.
//  Surfaces / text / borders use Frappe tokens so dark mode follows.
// ================================================================

function inject_so_styles() {
    // No-op. The so-* design system now ships globally via app_include_css
    // (public/css/so_design_system.css) so BOTH the Sales Order form and the Order Flow
    // dashboard's Bulk Production expand render the identical so-* markup. Kept as a
    // harmless no-op for its many existing callers; edit the rules in the .css file.
}


// ================================================================
//  SECTION 3: STOCK OVERVIEW TABLE
// ================================================================

// Shield bulk-production action buttons from the Order Flow dashboard's view-only button-stripper. That stripper
// deletes every .so-btn EXCEPT .so-btn--view (and the refresh button), so tag each action button with
// .so-btn--view (+ .so-keep, which restores the normal look via CSS). Idempotent; harmless on the form (no
// stripper there). Called after every render stage so async buttons are protected before the stripper runs.
function so_bulk_shield(container) {
    try {
        container.find('.so-btn:not(.so-btn--view):not(#btn-refresh-stock-table)').addClass('so-btn--view so-keep');
    } catch (e) { /* no-op */ }
}

function generate_stock_overview_table(frm, callback) {
    // Called from async command callbacks too, by which time the user may have
    // navigated away — never assume a live Sales Order form is still mounted.
    if (!frm || !frm.fields_dict || !frm.doc) return;

    const container = frm.fields_dict['custom_available_quantity_html']?.$wrapper;
    if (!container || !container.length) return;

    // Which Raw Material rows are open is tracked on the form (updated by the
    // toggle handler itself, see _wire_row_toggle_and_search) rather than read
    // off the DOM here — this function re-runs on far more than an explicit
    // refresh (every action button that creates a document calls it back, as
    // do item_code / qty / warehouse changes), and each render hides every RM
    // row. Scraping the DOM at render time would lose the set whenever two
    // renders overlap, which is exactly when it matters.
    frm._so_open_rows = frm._so_open_rows || [];

    // Bulk / make-to-stock order (bulk_order.py): the SAME widget, but production-only — the Pick List /
    // Delivery / Invoice side is hidden and each row produces the full Required (Full) or just the shortfall
    // vs current stock (Only Shortfall). An ordinary Sales Order has the flag 0 and is byte-identical below.
    const IS_BULK = !!frm.doc.custom_is_bulk_order;
    // The produce mode is stored on the order (custom_bulk_produce_mode: "Full" / "Only Shortfall") so it is
    // stable across reloads and the Subcontract PO / MR quantities are computed off the same basis every time.
    const bulk_mode = (IS_BULK && frm.doc.custom_bulk_produce_mode === 'Only Shortfall') ? 'shortfall' : 'full';

    inject_so_styles();

    // Show placeholder for new unsaved docs
    if (frm.is_new()) {
        container.html(`
            <div class="so-card">
                <div class="so-card__head">
                    <h4 class="so-card__title">Item Stock &amp; Action Plan</h4>
                </div>
                <div class="so-empty">
                    <i class="fa fa-save"></i>
                    Save the Sales Order to Enable Real-Time Stock Tracking.
                </div>
            </div>
        `);
        return;
    }

    // Render skeleton
    container.html(`
        <div class="so-card">
            <div class="so-card__head">
                <div>
                    <h4 class="so-card__title">Item Stock &amp; Action Plan</h4>
                    <span class="so-card__sub">Real-Time Availability and Procurement Status</span>
                </div>
                <div class="so-card__actions">
                    <span class="so-search">
                        <i class="fa fa-search"></i>
                        <input type="search" id="so-item-search" autocomplete="off"
                               placeholder="Search Item, Status, Supplier…">
                    </span>
                    <span class="so-micro" id="so-search-count"></span>
                    <button class="so-btn" id="btn-refresh-stock-table">
                        <i class="fa fa-refresh"></i> Refresh
                    </button>
                    <button class="so-btn so-btn--primary" onclick="so_show_order_status('${js_str(frm.doc.name)}')"
                            title="Where is every item of this order right now — from not started to delivered">
                        <i class="fa fa-map-signs"></i> Order Status
                    </button>
                    ${IS_BULK ? `
                        <span class="so-bulk-mode" title="${esc(__('Full: produce the whole required quantity. Only Shortfall: produce only what you are short of current stock.'))}">
                            <button class="so-bulk-mode-btn${bulk_mode === 'full' ? ' is-on' : ''}" data-mode="full">
                                <i class="fa fa-industry"></i> ${__('Full Production')}</button>
                            <button class="so-bulk-mode-btn${bulk_mode === 'shortfall' ? ' is-on' : ''}" data-mode="shortfall">
                                <i class="fa fa-balance-scale"></i> ${__('Only Shortfall')}</button>
                        </span>
                    ` : ''}
                    <span id="bulk-pick-action-btn"></span>
                </div>
            </div>
            <div id="so-next-actions-banner"></div>
            <div id="so-route-banner"></div>
            <div class="so-scroll-hint"><i class="fa fa-arrows-h"></i> ${__('Scroll sideways to see every column')}</div>
            <div class="so-scroll">
                <table class="so-table so-table--rows${IS_BULK ? ' so-table--bulk' : ''}">
                    <thead>
                        <tr>
                            <th style="width:4%;" title="Serial number">Sl No</th>
                            <th style="width:18%; min-width:190px;">Item</th>
                            <th style="width:7%;">Required</th>
                            <th class="so-col-delivered" style="width:7%;">Delivered</th>
                            <th style="width:11%;" title="${IS_BULK ? esc(__('Free unreserved stock of this item available in the main warehouse')) : esc('Stock of this row\'s own item (the finished good being sold) — not its raw material. A BOM item can show 0 here while its raw material is ready for a Subcontract PO; see the RM Ready indicator on the Sales Tracker.')}">${IS_BULK ? __('Free Stock (FG)') : 'Available Stock (FG)'}</th>
                            <th style="width:13%;" title="Pending Purchase Orders, Embroidery Work Orders and Material Requests">Incoming</th>
                            ${IS_BULK ? `<th style="width:9%;" title="Produced stock moved out to stores / warehouses (Material Transfers)">${__('Transferred')}</th>` : ''}
                            <th class="so-col-pick" style="width:9%;">Picked (This SO)</th>
                            <th class="so-col-pick" style="width:11%;">Picked (Others)</th>
                            <th style="width:9%;">Status</th>
                            <th style="width:17%; min-width:225px;">Next Action</th>
                        </tr>
                    </thead>
                    <tbody id="stock-tbody">
                        <tr><td colspan="${IS_BULK ? 11 : 10}" class="so-empty">
                            <i class="fa fa-spinner fa-spin"></i> Loading Stock Data…
                        </td></tr>
                    </tbody>
                </table>
            </div>
        </div>
    `);

    // Wire up refresh button
    container.find('#btn-refresh-stock-table').on('click', () => generate_stock_overview_table(frm));

    // Shield the skeleton's bulk buttons (Order Status, Full/Shortfall) from the dashboard stripper BEFORE it can
    // run (it runs right after this function returns). The async buttons are shielded again as they render below.
    if (IS_BULK) so_bulk_shield(container);

    // Bulk produce-mode toggle (Full / Only Shortfall) — persist on the order, then re-render on the new basis.
    // Locked once production has started (see the post-render lock below).
    if (IS_BULK) {
        container.find('.so-bulk-mode-btn').on('click', (e) => {
            const mode = $(e.currentTarget).data('mode');
            if (mode === bulk_mode) return;
            frappe.call({
                method: 'erp_dacsinc_custom.bulk_order.set_produce_mode',
                args: { sales_order: frm.doc.name, mode: mode }, freeze: true,
                callback: () => {
                    frm.doc.custom_bulk_produce_mode = (mode === 'shortfall') ? 'Only Shortfall' : 'Full';
                    generate_stock_overview_table(frm);
                }
            });
        });
    }

    const items = (frm.doc.items || []).filter(i => i.item_code);
    const tbody = container.find('#stock-tbody');

    if (!items.length) {
        tbody.html(`<tr><td colspan="${IS_BULK ? 11 : 10}" class="text-center text-muted" style="padding:20px;">Add Items to See Their Stock Status.</td></tr>`);
        return;
    }

    // Build item_bom_pairs exactly as the Python API expects: "ITEM_CODE||bom_no_or_no_bom".
    // The same item + BOM on more than one line gets one key PER LINE ("…||<SO Item row>"):
    // each row then shows its own qty, Pick Lists and share of the free stock (earliest
    // delivery date first) instead of the lines' total on every row. See so_stock_pair_key.
    const item_bom_pairs = [...new Set(items.map(i => so_stock_pair_key(frm, i)))];

    frappe.call({
        method: 'erp_dacsinc_custom.custom_script.get_item_stock_details_bulk',
        args: {
            item_bom_pairs: item_bom_pairs,
            sales_order_name: frm.doc.name
        },
        callback: (r) => {
            if (!r.message) {
                tbody.html(`<tr><td colspan="${IS_BULK ? 11 : 10}" class="text-center text-danger" style="padding:20px;">Error Loading Stock Details.</td></tr>`);
                return;
            }

            const dataMap = r.message;
            frm.custom_stock_data = dataMap;

            // SO-wide, not per-item — every item's entry carries the same
            // value (see custom_script.get_item_stock_details_bulk), so the
            // first one found is enough to gate/annotate the whole-order
            // Create DN / Create SI buttons below with it.
            const so_route_lock = Object.values(dataMap)[0]?.so_route_lock || '';
            const $route_banner = container.find('#so-route-banner');
            // Only one fulfillment route now: Pick List → Delivery Note →
            // Sales Invoice (from the DN). The "locked to DN / locked to SI
            // (Update Stock)" banner no longer has anything to explain.
            /*
            // ORIGINAL CODE (commented out as per requirement — SI with Update Stock is not used):
            if (so_route_lock === 'si') {
                $route_banner.html(`
                    <div class="so-hint" style="margin:0 16px 10px 16px; background:var(--so-blue-tint,rgba(52,152,219,0.08)); border-left:3px solid var(--so-blue);">
                        <i class="fa fa-lock"></i> ${__('This order is already on the <b>Sales Invoice (Update Stock)</b> route — no Delivery Note is needed or allowed for the remaining items.')}
                    </div>`);
            } else if (so_route_lock === 'dn') {
                $route_banner.html(`
                    <div class="so-hint" style="margin:0 16px 10px 16px; background:var(--so-blue-tint,rgba(52,152,219,0.08)); border-left:3px solid var(--so-blue);">
                        <i class="fa fa-lock"></i> ${__('This order is already on the <b>Delivery Note</b> route — a direct Sales Invoice (Update Stock) is not allowed for the remaining items.')}
                    </div>`);
            } else {
                $route_banner.html('');
            }
            */
            $route_banner.html('');

            let eligible_for_picking = false;
            let bulk_eligible_items = {};

            // Whole-order "what do I actually need to do next" — the table
            // below already answers this per line, but a merchandiser
            // scanning a multi-line order for the FIRST thing to act on
            // still has to read every row. Accumulated as three simple,
            // order-wide totals (never re-deriving the per-row logic below
            // — just reading the same numbers each row already computes)
            // and rendered as one short checklist above the table.
            const so_summary = { needs_invoice_qty: 0, ready_to_ship_qty: 0, shortfall_qty: 0 };

            let _slno = 0;
            const rows_html = items.map(item => {
                // The API key is "ITEM_CODE||bom_or_no_bom" (plus "||<line>" when the item is on several lines)
                const pair_key = so_stock_pair_key(frm, item);
                const d = dataMap[pair_key];
                if (!d) return '';
                const _sl = ++_slno;   // running Serial No, counted only for rows that actually render

                // ── BOM chip: compact pill, full ID on hover ──────────
                const bom_no = d.bom_no || item.bom_no || '';
                const bom_chip = d.is_bom_item
                    ? `<a class="so-chip so-chip--bom" href="/app/bom/${encodeURIComponent(bom_no)}"
                          target="_blank" title="Open BOM ${esc(bom_no)}">
                           <i class="fa fa-sitemap"></i> BOM</a>`
                    : '';

                // A single Delivery Note / Sales Invoice can carry more than
                // one item ROW against this same Sales Order line (one per
                // Pick List batch that fed it) — row_dns/row_sis are those
                // raw rows, so the SAME document name showed up once per
                // row instead of once per document (a DN picked in 5 batches
                // read as "DN: 00017, 00017, 00017, 00017, 00017"). De-dupe
                // by the parent document name before rendering.
                const _dedupe_by_parent = (rows) => {
                    const seen = new Set();
                    return (rows || []).filter(x => {
                        if (seen.has(x.parent)) return false;
                        seen.add(x.parent);
                        return true;
                    });
                };

                const _build_dn_si_row_links = (d) => {
                    let html = '';
                    // Real deliveries only — a Sales Return (is_return DN) comes in with negative qty; it
                    // is shown below as its own "returned" indication, never listed as a delivery.
                    const dns = _dedupe_by_parent((d.row_dns || []).filter(x => flt(x.qty) >= 0));
                    if (dns.length) {
                        const drafts = dns.filter(x => x.docstatus === 0);
                        const subms = dns.filter(x => x.docstatus === 1);
                        if (drafts.length) {
                            const links = drafts.map(x => `<a href="/app/delivery-note/${encodeURIComponent(x.parent)}" target="_blank" title="Draft Delivery Note: ${esc(x.parent)}"><b>${esc(x.parent.substring(x.parent.lastIndexOf('-') + 1))}</b></a>`).join(', ');
                            html += `<div class="so-micro" style="margin-top:2px; color:var(--so-orange);"><i class="fa fa-truck"></i> Draft: ${links}</div>`;
                        }
                        if (subms.length) {
                            const links = subms.map(x => `<a href="/app/delivery-note/${encodeURIComponent(x.parent)}" target="_blank" title="Delivery Note: ${esc(x.parent)}"><b>${esc(x.parent.substring(x.parent.lastIndexOf('-') + 1))}</b></a>`).join(', ');
                            html += `<div class="so-micro" style="margin-top:2px; color:var(--so-green);"><i class="fa fa-truck"></i> DN: ${links}</div>`;
                        }
                    }
                    const sis = _dedupe_by_parent(d.row_sis);
                    if (sis.length) {
                        const drafts = sis.filter(x => x.docstatus === 0);
                        const subms = sis.filter(x => x.docstatus === 1);
                        if (drafts.length) {
                            const links = drafts.map(x => `<a href="/app/sales-invoice/${encodeURIComponent(x.parent)}" target="_blank" title="Draft Sales Invoice: ${esc(x.parent)}"><b>${esc(x.parent.substring(x.parent.lastIndexOf('-') + 1))}</b></a>`).join(', ');
                            html += `<div class="so-micro" style="margin-top:2px; color:var(--so-orange);"><i class="fa fa-file-text-o"></i> Draft: ${links}</div>`;
                        }
                        if (subms.length) {
                            const links = subms.map(x => `<a href="/app/sales-invoice/${encodeURIComponent(x.parent)}" target="_blank" title="Sales Invoice: ${esc(x.parent)}"><b>${esc(x.parent.substring(x.parent.lastIndexOf('-') + 1))}</b></a>`).join(', ');
                            html += `<div class="so-micro" style="margin-top:2px; color:var(--so-green);"><i class="fa fa-file-text-o"></i> SI: ${links}</div>`;
                        }
                    }
                    // Delivered then RETURNED by the customer — a plain indication (qty + the Sales Return
                    // doc), NOT a shortfall and NOT an action: the goods were delivered, they just came back.
                    if (flt(d.returned_qty) > 0.001) {
                        const rdocs = (d.return_docs || []).map(n => `<a href="/app/delivery-note/${encodeURIComponent(n)}" target="_blank" title="Sales Return: ${esc(n)}"><b>${esc(n.substring(n.lastIndexOf('-') + 1))}</b></a>`).join(', ');
                        html += `<div class="so-micro" style="margin-top:2px; color:var(--so-orange);" title="Delivered, then returned by the customer (Sales Return / Credit Note) — shown for information, no action needed"><i class="fa fa-undo"></i> ${flt(d.returned_qty)} returned${rdocs ? ` (SR ${rdocs})` : ''}</div>`;
                    }
                    return html;
                };

                // ── Qty calculations ──────────────────────────────────
                const required = d.required_qty || 0;
                const delivered = d.delivered_qty || 0;
                const picked_submitted_undeliv = d.picked_submitted_undelivered_qty || 0;
                const picked_draft_so = d.picked_draft_qty_so || 0;
                const picked_for_others = d.picked_for_others_qty || 0;
                const draft_for_others = d.draft_qty_for_others || 0;
                const picked_submitted_other_rows = d.picked_submitted_other_rows || 0;
                const picked_draft_other_rows = d.picked_draft_other_rows || 0;
                const total_actual_stock = d.total_available_stock || 0;

                // Stock of this same item bought as RAW MATERIAL for a BOM
                // (this order's or another's). It is on the shelf, but a
                // Subcontract PO is waiting on it — picking it for a direct
                // sale of the same item starves that PO, and whichever action
                // happened first silently won. Reserved exactly like the pick
                // reservations beside it; see rm_earmarked_qty server-side.
                const rm_earmarked = d.rm_earmarked_qty || 0;
                // Sent to a Full Piece jobber straight from a Sales Order
                // (any order's): the EWO moves no stock, so it is still
                // counted on the shelf but is not there to pick. This
                // order's own share is already on its way to this line, the
                // same as a pick is — see so_embroidery / embroidery_held_qty.
                const embroidery_held = flt(d.embroidery_held_qty || 0);
                const at_embroidery = flt(d.embroidery_this_so_qty || 0);
                const all_reservation = picked_submitted_undeliv + picked_draft_so + picked_for_others + draft_for_others
                    + picked_submitted_other_rows + picked_draft_other_rows + rm_earmarked + embroidery_held
                    + flt(d.taken_by_earlier_lines || 0);   // same item on an earlier line (by delivery date) goes first
                const truly_available_stock = Math.max(0, total_actual_stock - all_reservation);

                const total_committed_pipeline = delivered + picked_submitted_undeliv;
                const total_planned_pipeline = total_committed_pipeline + picked_draft_so + at_embroidery;
                const remaining_to_plan = required - total_planned_pipeline;
                const needed_stock_qty = remaining_to_plan;
                const can_fulfill_qty = Math.min(needed_stock_qty, truly_available_stock);
                const shortage_qty = Math.max(0, needed_stock_qty - truly_available_stock);

                // Same three independent zones as the Next Action cell below
                // (billing / ship-what's-ready / source-the-shortfall) — see
                // the FG row's own Status/Next Action logic further down for
                // exactly how each is resolved into an actual action.
                if (flt(item.rate) > 0) {
                    const unbilled_qty = Math.max(0, flt(delivered) - (flt(item.billed_amt) / flt(item.rate)));
                    if (unbilled_qty > 0.01) so_summary.needs_invoice_qty += unbilled_qty;
                }
                if (picked_submitted_undeliv > 0) {
                    so_summary.ready_to_ship_qty += Math.min(picked_submitted_undeliv, Math.max(0, required - delivered));
                }
                if (needed_stock_qty > 0.01) {
                    so_summary.shortfall_qty += needed_stock_qty;
                }

                // ── Bulk pick eligibility ─────────────────────────────
                if (frm.doc.docstatus === 1 && can_fulfill_qty > 0) {
                    const line_unpicked = item.qty - (item.delivered_qty || 0);
                    if (!bulk_eligible_items[item.item_code]) {
                        bulk_eligible_items[item.item_code] = {
                            item_code: item.item_code,
                            warehouse: item.warehouse || frm.doc.set_warehouse,
                            stock_uom: item.stock_uom,
                            total_eligible_pick_qty: 0,
                            so_lines: []
                        };
                    }
                    bulk_eligible_items[item.item_code].total_eligible_pick_qty += can_fulfill_qty;
                    if (line_unpicked > 0) {
                        bulk_eligible_items[item.item_code].so_lines.push({
                            so_item_name: item.name,
                            line_qty: item.qty,
                            delivered_qty: item.delivered_qty,
                            // A line of an item that is on several lines asks only for its own share.
                            unpicked_qty: d.line_name ? Math.min(line_unpicked, can_fulfill_qty) : line_unpicked
                        });
                    }
                    eligible_for_picking = true;
                }

                // ── Status & Action HTML ──────────────────────────────
                // Every state offers the command that moves the line forward.
                const picks = d.picked_for_this_so_details || [];
                const draft_pl = (picks.find(p => flt(p.docstatus) === 0) || {}).pick_list_name || '';
                // The Delivery Note is mapped FROM one Pick List, so this must
                // be a Pick List that still has something left to deliver.
                // Taking merely the first SUBMITTED one handed the mapper a
                // fully-delivered Pick List whenever an earlier batch had
                // already shipped — every row mapped at qty 0 and ERPNext threw
                // "Quantity for Item ... cannot be zero", while the button next
                // to it correctly offered the qty still pending on the OTHER
                // pick lists. Confirmed live: an order with pick lists of
                // 90 (fully delivered), 10 and 10 offered "Create Delivery
                // Note (20)" and failed outright.
                const subm_pl = (picks.find(p => flt(p.docstatus) === 1
                    && flt(p.picked_qty) - flt(p.delivered_qty) > 0.001) || {}).pick_list_name || '';
                const so_nm = js_str(frm.doc.name);
                const ic_arg = js_str(item.item_code);
                const submitted = frm.doc.docstatus === 1;

                let status_html = '';
                let action_parts = [];

                if (IS_BULK) {
                    // Production-only: no pick / deliver / invoice. Status is driven by what has actually been
                    // PRODUCED (FG received against THIS order's own POs — completed_receipt_docs is SO-scoped),
                    // never by the sales pipeline. Target = the whole Required (Full) or the gap vs current FG
                    // stock (Only Shortfall); remaining = target − produced − on-order. The source helpers are
                    // the SO's own, so Subcontract PO / Request RM / buy behave exactly as on an ordinary order.
                    const produced = (d.completed_receipt_docs || []).reduce((a, r) => a + flt(r.received_qty), 0);
                    const on_order = flt(d.total_incoming_qty);
                    // Full: produce the whole Required, less what is already produced / on order. Only Shortfall:
                    // the gap vs current stock (total_actual_stock already includes any produced FG that landed
                    // here, so it is NOT subtracted again), less what is on order.
                    let target, remaining;
                    if (bulk_mode === 'shortfall') {
                        target = Math.max(0, required - truly_available_stock);
                        remaining = Math.max(0, target - on_order);
                    } else {
                        target = required;
                        remaining = Math.max(0, required - produced - on_order);
                    }
                    const mode_lbl = (bulk_mode === 'shortfall') ? __('Only shortfall') : __('Full production');

                    if (remaining > 0.001) {
                        const sf = so_shortfall_actions(d, so_nm, ic_arg, pair_key, remaining, submitted, true);
                        if (d.is_bom_item) {
                            // A BOM item is MADE via a Subcontract PO, which needs its raw material physically in
                            // stock first — so its status advances through the RM procurement stages (same as the
                            // Sales Order's own produce flow), never a flat "To Produce".
                            if (so_rm_physically_in_stock(d, remaining)) {
                                status_html = so_pill('ready', 'check', `${__('Ready — Subcontract PO')} (${flt(remaining)})`);
                            } else if (sf.rm_blocks_this) {
                                status_html = so_pill('blocked', 'flask', __('RM Needed'));   // short & not requested yet
                            } else {
                                status_html = so_pill('wait', 'clock-o', __('RM requested — waiting for stock'));
                            }
                        } else {
                            status_html = so_pill('draft', 'clock-o', `${__('To Produce')} (${flt(remaining)})`);
                        }
                        if (sf.status_note) status_html += sf.status_note;
                        sf.buttons.forEach(b => action_parts.push(b));
                    } else if (on_order > 0.001) {
                        status_html = so_pill('wait', 'cog', __('In Production'));
                        action_parts.push(so_cmd_btn(`show_details_modal('${js_str(pair_key)}','incoming_docs')`, 'eye', __('Track Incoming'), true));
                    } else if (target <= 0.001) {
                        status_html = so_pill('done', 'check-circle', __('In stock — nothing to produce'));
                    } else {
                        status_html = so_pill('done', 'check-circle', __('Produced'));
                    }
                    // Placeholder filled from get_transfer_status (only what was PRODUCED for this order and not yet
                    // transferred — never general available stock).
                    if (submitted) {
                        const init_btn = (produced > 0.001 && truly_available_stock > 0.001)
                            ? so_cmd_btn(`so_bulk_transfer_item('${so_nm}','${ic_arg}')`, 'exchange', __('Transfer Produced'), true)
                            : '';
                        action_parts.push(`<div class="so-bulk-row-tx" data-item="${esc(item.item_code)}">${init_btn}</div>`);
                    }
                    status_html += `<div class="so-micro" style="margin-top:4px;color:var(--so-info);">${mode_lbl}`
                        + `${produced > 0.001 ? ` · ${__('produced')} ${flt(produced)}` : (remaining > 0.001 ? ` · ${__('produce')} ${flt(remaining)}` : '')}</div>`;
                } else {

                    // A Delivery Note raised straight off the Sales Order does not close the
                    // Pick List, so the line can be delivered while a pick is still open.
                    const stale_qty = flt(d.stale_pick_qty || 0);
                    const stale_pl = ((d.stale_pick_lists || [])[0] || {}).pick_list_name || '';
                    // Stock held by a Pick List belonging to an order that is already
                    // delivered — ERPNext keeps it reserved, so picking here will fail.
                    const stale_blocked = flt(d.stale_blocked_qty || 0);

                    if (delivered >= required && required > 0) {
                        const is_fully_billed = flt(item.billed_amt) >= flt(item.amount) - 0.01;
                        if (is_fully_billed) {
                            // Fully delivered and fully billed — nothing left to do on this line.
                            status_html = so_pill('done', 'check-circle', 'Completed');
                        } else {
                            // Fully delivered but not fully billed.
                            status_html = so_pill('wait', 'file-text-o', 'SI Pending');
                            const dn_subms = (d.row_dns || []).filter(x => x.docstatus === 1);
                            if (dn_subms.length > 0) {
                                action_parts.push(so_cmd_btn(`so_make_sales_invoice_from_dn('${js_str(pair_key)}')`, 'file-text-o', 'Create Sales Invoice', true));
                            } else {
                                action_parts.push(so_cmd_btn(`so_make_sales_invoice('${so_nm}')`, 'file-text-o', 'Create Sales Invoice', true));
                            }
                        }
                        if (stale_qty > 0 && stale_pl) {
                            status_html += `<div class="so-micro" style="margin-top:4px;color:var(--so-orange);">
                            Pick List still open (${stale_qty})</div>`;
                            action_parts.push(so_cmd_btn(`so_open_doc('Pick List','${js_str(stale_pl)}')`, 'external-link', 'Close Pick List', true));
                        }

                    } else if (picked_submitted_undeliv >= (required - delivered)) {
                        // Fully picked → the next command is either a Delivery Note or a
                        // direct Sales Invoice with Update Stock — whichever route this
                        // Sales Order isn't already locked out of (so_route_lock).
                        // A draft DN/SI already built for this line: the document
                        // exists and the only thing left is to submit it and
                        // dispatch. "Create Delivery Note (5)" here is the same
                        // wrong prompt the tracker used to show — it invites a
                        // second document for stock the first one already holds
                        // (which is exactly how DN-26-00035/36 both happened).
                        // Same wording the tracker's Action Required and the
                        // Delivery column use, so all three agree.
                        const row_draft_dn = (d.row_dns || []).find(x => flt(x.docstatus) === 0);
                        const row_draft_si = (d.row_sis || []).find(x => flt(x.docstatus) === 0);
                        const pending_doc = row_draft_dn || row_draft_si;
                        const pending_doctype = row_draft_dn ? 'Delivery Note' : 'Sales Invoice';

                        status_html = so_pill('dn', 'cube', so_dn_si_status_label(d.so_route_lock));
                        if (pending_doc) {
                            status_html += `<div class="so-micro" style="margin-top:4px;color:var(--so-orange);font-weight:600;">
                            <i class="fa fa-truck"></i> ${__('To Be Dispatched')}</div>`;
                            action_parts.push(so_cmd_btn(
                                `so_open_doc('${pending_doctype}','${js_str(pending_doc.parent)}')`,
                                'truck', __('To Be Dispatched'), true));
                            if (subm_pl) {
                                action_parts.push(so_cmd_btn(`so_open_doc('Pick List','${js_str(subm_pl)}')`, 'external-link', 'Open Pick List'));
                            }
                        } else if (subm_pl) {
                            action_parts.push(so_cmd_btn(
                                `so_prompt_dn_or_si('${so_nm}','${js_str(item.name)}','${ic_arg}','${js_str(subm_pl)}',${flt(picked_submitted_undeliv)},'${d.so_route_lock || ''}','${js_str(pair_key)}')`,
                                'truck', so_dn_si_action_label(d.so_route_lock, required - delivered), true));
                            action_parts.push(so_cmd_btn(`so_open_doc('Pick List','${js_str(subm_pl)}')`, 'external-link', 'Open Pick List'));
                        } else {
                            action_parts.push(`<span class="so-action__note">Proceed from Pick List</span>`);
                        }

                    } else if (picked_draft_so > 0) {
                        // Draft pick list exists → submit it.
                        status_html = so_pill('draft', 'clock-o', 'Awaiting Pick');
                        if (draft_pl) {
                            // Every draft of THIS line, not only the first — a line with two drafts (10 + 4)
                            // submitted only 10 while the cell said 14 In Draft.
                            const line_drafts = [...new Set(picks.filter(p => flt(p.docstatus) === 0).map(p => p.pick_list_name))];
                            const line_label = d.line_name ? `${__('Line')} ${item.idx}` : '';
                            action_parts.push(so_cmd_btn(`so_confirm_submit_pick_list('${js_str(line_drafts.join(','))}','${js_str(line_label)}')`, 'check',
                                line_drafts.length > 1 ? `Submit ${line_drafts.length} Pick Lists` : 'Submit Pick List', true));
                            action_parts.push(so_cmd_btn(`so_open_doc('Pick List','${js_str(draft_pl)}')`, 'external-link', 'Open Pick List'));
                        }

                        if (can_fulfill_qty > 0 && needed_stock_qty > 0) {
                            const line_unpicked = item.qty - (item.delivered_qty || 0);
                            const line_pick_qty = Math.min(can_fulfill_qty, line_unpicked);
                            if (line_pick_qty > 0) {
                                status_html += `<div class="so-micro" style="margin-top:4px;">+${flt(line_pick_qty)} More Available</div>`;
                                if (submitted) {
                                    const bd = _build_pick_btn_data(item, line_pick_qty, frm, d);
                                    action_parts.push(`<button class="so-btn" onclick="create_pick_list_for_item(${bd})"><i class="fa fa-plus"></i> Pick ${flt(line_pick_qty)} more</button>`);
                                }
                            }
                        }
                        if (needed_stock_qty > 0 && shortage_qty > 0) {
                            // Submitting the Pick List and sourcing the balance are two
                            // independent jobs, not alternatives — this line is short
                            // whether or not that draft gets submitted. Stating the
                            // shortfall without offering its own next step (Material
                            // Request / Purchase Order / Order from MR) left the only
                            // actionable thing here as "Submit Pick List", with no way
                            // to act on the rest. '' keeps so_build_action_html from
                            // pairing the two groups as an "or".
                            const sf = so_shortfall_actions(d, so_nm, ic_arg, pair_key, shortage_qty, submitted, false);
                            action_parts.push('');
                            action_parts.push(so_shortfall(shortage_qty, sf.rm_blocks_this ? 0 : d.total_incoming_qty));
                            if (sf.status_note) status_html += sf.status_note;
                            sf.buttons.forEach(b => action_parts.push(b));
                        }
                        // A submitted Pick List can cover only PART of what's still
                        // required (picked_submitted_undeliv not reaching required -
                        // delivered up in the "fully picked" branch above) — but
                        // whatever it DOES cover is real, reserved stock sitting
                        // ready to ship right now. That must never be dropped just
                        // because the rest of the line still needs picking/sourcing —
                        // shipping what's ready and covering the remainder are two
                        // independent actions, not alternatives to choose between
                        // (the trailing '' entry keeps so_build_action_html from
                        // pairing this with whatever action follows it as an "or").
                        if (picked_submitted_undeliv > 0 && subm_pl) {
                            status_html = `<div class="so-micro" style="margin-bottom:4px;color:var(--so-green);font-weight:600;">
                            <i class="fa fa-check-circle"></i> ${flt(picked_submitted_undeliv)} Already Picked — Ready to Ship</div>` + status_html;
                            action_parts.unshift(so_cmd_btn(
                                `so_prompt_dn_or_si('${so_nm}','${js_str(item.name)}','${ic_arg}','${js_str(subm_pl)}',${flt(picked_submitted_undeliv)},'${d.so_route_lock || ''}','${js_str(pair_key)}')`,
                                'truck', so_dn_si_action_label(d.so_route_lock, picked_submitted_undeliv), true), '');
                        }

                    } else if (needed_stock_qty > 0) {
                        // Still needs picking
                        if (truly_available_stock > 0) {
                            const line_unpicked = item.qty - (item.delivered_qty || 0);
                            const line_pick_qty = Math.min(can_fulfill_qty, line_unpicked);

                            status_html = (truly_available_stock < needed_stock_qty)
                                ? so_pill('partial', 'adjust', 'Partial Stock')
                                : so_pill('ready', 'check', 'Ready to Pick');

                            if (line_pick_qty > 0) {
                                if (submitted) {
                                    if (stale_blocked > 0) {
                                        // ERPNext will refuse to allocate: a stale Pick List still
                                        // reserves this stock. Offer the repair, not a doomed Pick.
                                        action_parts.push(so_cmd_btn(`so_fix_stale_pick_lists('${ic_arg}')`,
                                            'wrench', 'Fix Stale Pick Lists', true));
                                        action_parts.push(`<span class="so-action__note">${flt(stale_blocked)} Held by a Closed Order</span>`);
                                    } else {
                                        const bd = _build_pick_btn_data(item, line_pick_qty, frm, d);
                                        action_parts.push(`<button class="so-btn so-btn--primary" onclick="create_pick_list_for_item(${bd})"><i class="fa fa-hand-paper-o"></i> Pick ${flt(line_pick_qty)}</button>`);
                                    }
                                } else {
                                    action_parts.push(`<span class="so-action__note">Submit the SO to Enable Picking</span>`);
                                }
                            } else {
                                action_parts.push(`<span class="so-action__note">Line Fulfilled / Planned</span>`);
                            }
                            if (shortage_qty > 0) {
                                action_parts.push(so_shortfall(shortage_qty, d.total_incoming_qty));
                                // Same reasoning as the "no stock at all" branch below: never
                                // offer to buy qty an existing incoming PO already covers.
                                const uncovered_by_incoming = Math.max(0, flt(shortage_qty) - flt(d.total_incoming_qty));
                                if (uncovered_by_incoming > 0.01 && submitted) {
                                    action_parts.push(...[so_buy_btn(d, so_nm, ic_arg, uncovered_by_incoming, undefined, pair_key), so_mr_btn(d, so_nm, pair_key)].filter(Boolean));
                                }
                            }

                        } else {
                            // No stock at all
                            if (picked_for_others > 0 || draft_for_others > 0) {
                                // Name the quantity that is actually stuck. A bare
                                // "Allocation Conflict" reads as if the whole line
                                // is blocked, which is confusing on a line that has
                                // already part-shipped — it sat next to "16
                                // Delivered — Needs Invoice" and looked like a
                                // contradiction, when only the REMAINING qty is
                                // held up. What is blocked is needed_stock_qty, not
                                // the ordered qty.
                                // Kept short: this column is narrow and the long
                                // form wrapped to three lines. "Short" matches the
                                // Shortfall language used elsewhere on this page;
                                // the full sentence lives in the tooltip.
                                status_html = so_pill('blocked', 'lock',
                                    `${flt(needed_stock_qty)} Short (Reserved)`,
                                    'This line still needs ' + flt(needed_stock_qty) + ', but every unit on the shelf is '
                                    + 'already picked or reserved for other Sales Orders. Anything already delivered or '
                                    + 'picked for this order is unaffected — only the remaining quantity is waiting.');
                                action_parts.push(so_cmd_btn(`show_picked_others_details_modal('${js_str(pair_key)}')`, 'eye', 'View', true));
                                if (submitted) action_parts.push(...[so_buy_btn(d, so_nm, ic_arg, needed_stock_qty, undefined, pair_key), so_mr_btn(d, so_nm, pair_key)].filter(Boolean));
                            } else {
                                const has_incoming = (flt(d.total_incoming_qty) > 0
                                    || flt(d.total_incoming_po_count) > 0
                                    || flt(d.total_incoming_ewo_count) > 0);
                                const mr_open = flt(d.total_mr_pending_qty || 0);

                                // Driven by the server's own rm_shortfall_exists (which already
                                // nets out RM still outstanding at a jobber, not just physical
                                // Bin stock) rather than has_incoming — "Incoming" can come from
                                // something entirely unrelated to this FG's own raw material need
                                // (an Embroidery Work Order, a different batch already in transit,
                                // or — the case that prompted this — stock that WAS fully received
                                // for this order and has since been used/diverted elsewhere), so a
                                // real RM shortfall for whatever THIS shortfall still needs to
                                // produce must keep showing, and driving the pill/action shown,
                                // even while something unrelated happens to be en route too.
                                const rm_shortfall_exists = !!(d.rm_procurement_status && d.rm_procurement_status.rm_shortfall_exists);
                                const rm_blocks_this = d.is_bom_item && rm_shortfall_exists;

                                status_html = (has_incoming && !rm_blocks_this)
                                    ? so_pill('wait', 'truck', 'Awaiting Stock')
                                    : rm_blocks_this
                                        ? so_pill('blocked', 'flask', 'RM Needed')
                                        : (mr_open > 0
                                            ? so_pill('planned', 'file-text-o', 'Requested')
                                            : so_pill('blocked', 'exclamation-triangle', 'Out of Stock'));
                                // The RM block itself is surfaced here through
                                // so_shortfall_actions' own status_note (appended below), which
                                // names the short materials — the same note the draft-Pick-List
                                // branch shows, so "why is there no PO button" reads identically
                                // whichever branch a line happens to be in.
                                // Incoming is only a real answer to THIS shortfall for a plain
                                // (non-BOM) item — for an RM-blocked BOM item, whatever's
                                // "Incoming" is unrelated (an EWO, a different batch), so it must
                                // never read as if it already covers this shortfall.
                                action_parts.push(so_shortfall(needed_stock_qty, rm_blocks_this ? 0 : d.total_incoming_qty));

                                // Which next step this shortfall actually calls for —
                                // RM pipeline / track incoming / order against an existing
                                // MR / buy it — lives in so_shortfall_actions, shared with
                                // the draft-Pick-List branch above so the two can never
                                // again offer different actions for the same situation.
                                const sf = so_shortfall_actions(d, so_nm, ic_arg, pair_key, needed_stock_qty, submitted, true);
                                if (sf.status_note) status_html += sf.status_note;
                                sf.buttons.forEach(b => action_parts.push(b));
                            }
                        }

                        // A submitted Pick List can cover only PART of what's still
                        // required — picked_submitted_undeliv not reaching required -
                        // delivered up in the "fully picked" branch above falls
                        // through to here instead, but whatever it DOES cover is
                        // real, reserved stock sitting ready to ship right now. That
                        // must never be dropped just because the REST of the line
                        // still shows "Out of Stock"/needs procuring — shipping
                        // what's ready and sourcing the remainder are independent
                        // actions, not alternatives (the trailing '' keeps
                        // so_build_action_html from pairing this with the shortfall's
                        // own action as an "or").
                        if (picked_submitted_undeliv > 0 && subm_pl) {
                            status_html = `<div class="so-micro" style="margin-bottom:4px;color:var(--so-green);font-weight:600;">
                            <i class="fa fa-check-circle"></i> ${flt(picked_submitted_undeliv)} Already Picked — Ready to Ship</div>` + status_html;
                            action_parts.unshift(so_cmd_btn(
                                `so_prompt_dn_or_si('${so_nm}','${js_str(item.name)}','${ic_arg}','${js_str(subm_pl)}',${flt(picked_submitted_undeliv)},'${d.so_route_lock || ''}','${js_str(pair_key)}')`,
                                'truck', so_dn_si_action_label(d.so_route_lock, picked_submitted_undeliv), true), '');
                        }

                    } else {
                        // Fully planned → open the pick list that covers it.
                        status_html = so_pill('planned', 'star', 'Fully Planned');
                        const pl = subm_pl || draft_pl;
                        const emb_ewo = (d.incoming_stock || []).find(x => x.is_so_direct);
                        if (!pl && at_embroidery > 0 && emb_ewo) {
                            // Covered only because the rest is out being
                            // embroidered — there is no Pick List to open yet.
                            status_html = so_pill('wait', 'magic', 'At Embroidery');
                            action_parts.push(so_cmd_btn(`so_show_embroidery_history('${so_nm}','${ic_arg}')`,
                                'external-link', 'Track Embroidery', true));
                        } else if (pl) {
                            action_parts.push(so_cmd_btn(`so_open_doc('Pick List','${js_str(pl)}')`, 'external-link', 'Open Pick List', true));
                            if (subm_pl) {
                                action_parts.push(so_cmd_btn(
                                    `so_prompt_dn_or_si('${so_nm}','${js_str(item.name)}','${ic_arg}','${js_str(subm_pl)}',${flt(picked_submitted_undeliv)},'${d.so_route_lock || ''}','${js_str(pair_key)}')`,
                                    'truck', so_dn_si_action_label(d.so_route_lock, picked_submitted_undeliv)));
                            }
                        } else {
                            action_parts.push(`<span class="so-action__note">Proceed from Pick List</span>`);
                        }
                    }

                    // A line delivered in more than one batch bills in more than
                    // one batch too — the branch above only owns billing once
                    // the WHOLE line has shipped (delivered >= required), with
                    // its own more precise DN-linked check. Every other branch
                    // above decides what to do with the REMAINING qty only, with
                    // no idea whether whatever's ALREADY out the door has been
                    // invoiced yet. A line 100-of-500 delivered must show "needs
                    // invoicing" for that 100 right now, not wait for the other
                    // 400 to ship first — so this runs independently of
                    // whichever branch fired, and is skipped entirely once the
                    // line is fully delivered (that case owns itself above).
                    if (delivered > 0 && delivered < required && flt(item.rate) > 0) {
                        const unbilled_delivered_qty = Math.max(0, flt(delivered) - (flt(item.billed_amt) / flt(item.rate)));
                        if (unbilled_delivered_qty > 0.01) {
                            status_html = `<div class="so-micro" style="margin-bottom:4px;color:var(--so-info);font-weight:600;">
                            <i class="fa fa-file-text-o"></i> ${flt(unbilled_delivered_qty)} Delivered — Needs Invoice</div>` + status_html;
                            const dn_subms = (d.row_dns || []).filter(x => x.docstatus === 1);
                            action_parts.unshift(dn_subms.length
                                ? so_cmd_btn(`so_make_sales_invoice_from_dn('${js_str(pair_key)}')`, 'file-text-o', `Create Sales Invoice (${flt(unbilled_delivered_qty)})`, true)
                                : so_cmd_btn(`so_make_sales_invoice('${so_nm}')`, 'file-text-o', `Create Sales Invoice (${flt(unbilled_delivered_qty)})`, true), '');
                        }
                    }

                    // Embroidery trips of this item — shown while out AND after
                    // they come back; click for the history and the Receive action.
                    const emb_hist = d.embroidery_history || [];
                    if (emb_hist.length) {
                        const sent = emb_hist.reduce((a, t) => a + flt(t.sent), 0);
                        const back = emb_hist.reduce((a, t) => a + flt(t.received), 0);
                        const out = Math.max(0, sent - back);
                        status_html += `<div style="margin-top:4px;">
                        <a href="#" onclick="so_show_embroidery_history('${so_nm}','${ic_arg}'); return false;"
                           class="so-chip" style="background:${out > 0.001 ? '#f3e8ff' : '#dcfce7'}; color:${out > 0.001 ? '#6b21a8' : '#166534'}; font-weight:600; text-decoration:none; white-space:normal; max-width:none; overflow:visible; text-overflow:clip; line-height:1.3; display:inline-block;"
                           title="${esc(__('Embroidery history — click to see every trip and receive what is still out'))}">
                           <i class="fa fa-${out > 0.001 ? 'magic' : 'check'}"></i>
                           ${out > 0.001 ? `${__('Embroidery')}: ${flt(out)} ${__('at jobber')}` : `${__('Embroidery')}: ${flt(sent)} ${__('sent · all back')}`}
                        </a></div>`;
                    }

                    // Returned goods — a plain count shown in the Next Action cell (not an action): this
                    // item was delivered and then came back on a Sales Return / Credit Note, so there is
                    // nothing to do, but the row is clearly flagged as the returned one with its qty and the
                    // Sales Return document (user, 04-12-2026).
                    if (flt(d.returned_qty) > 0.001) {
                        const rdocs = (d.return_docs || []).map(n => `<a href="/app/delivery-note/${encodeURIComponent(n)}" target="_blank" title="Sales Return: ${esc(n)}"><b>${esc(n.substring(n.lastIndexOf('-') + 1))}</b></a>`).join(', ');
                        action_parts.push(`<div class="so-micro" style="color:var(--so-orange);font-weight:600;" title="Delivered then returned by the customer (Sales Return / Credit Note) — no action needed"><i class="fa fa-undo"></i> ${flt(d.returned_qty)} returned${rdocs ? ` · SR ${rdocs}` : ''}</div>`);
                    }

                }   // end non-bulk status / action chain (IS_BULK handled above)

                const action_html = so_build_action_html(action_parts);

                // ── Incoming PO cell ──────────────────────────────────
                const incoming_html = _build_incoming_html(item, d, pair_key);

                // ── Available / Free stock cell ───────────────────────
                const is_subcon_rcpt = (d.completed_receipt_docs || []).some(doc => flt(doc.is_subcontracted) === 1);
                const has_rcvd_history = (d.completed_receipt_docs || []).filter(r => flt(r.received_qty) > 0).length > 0;
                let avail_html = `<div class="so-stack">`;
                if (IS_BULK) {
                    const free_fg = flt(truly_available_stock);
                    const bulk_wh = item.warehouse || frm.doc.set_warehouse || 'VV Puram - IND';
                    avail_html += so_qty(free_fg, free_fg > 0 ? 'pos' : null, 'lg')
                        + `<div class="so-micro">${esc(bulk_wh)}</div>`;
                    if (has_rcvd_history) {
                        avail_html += `<button class="so-btn so-btn--view" onclick="show_details_modal('${js_str(pair_key)}','stock_details')"><i class="fa fa-eye"></i> View</button>`;
                    }
                } else {
                    avail_html += so_qty(total_actual_stock, total_actual_stock > 0 ? 'pos' : null, 'lg');

                    if ((d.received_for_so_qty || 0) > 0) {
                        avail_html += `<div class="so-micro">
                            ${flt(d.received_for_so_qty)} For This SO
                            ${is_subcon_rcpt ? `<span class="so-chip so-chip--sc" title="Includes subcontracted receipts">SC</span>` : ''}
                            · ${flt(d.general_stock_qty || 0)} General
                        </div>`;
                    }
                    // Name the warehouse holding the biggest chunk so the number has context.
                    const top_wh = (d.warehouse_stock || [])[0];
                    if (top_wh && top_wh.warehouse) {
                        const extra_wh = (d.warehouse_stock || []).length - 1;
                        avail_html += `<div class="so-micro" title="Largest stocking warehouse">
                            ${esc(top_wh.warehouse)}${extra_wh > 0 ? ` +${extra_wh}` : ''}
                        </div>`;
                    }
                    if (embroidery_held > 0) {
                        avail_html += `<div class="so-micro" style="color:var(--so-purple, #805ad5);"
                            title="${esc(__('Still counted in stock, but out at a Full Piece embroidery jobber on a Sales Order\'s Embroidery Work Order — not available to pick'))}">
                            ${flt(embroidery_held)} ${__('out at Embroidery')}</div>`;
                    }
                    // Finished embroidery stays visible on the row: what came back, from which EWO(s).
                    const emb_done = (d.embroidery_history || []).filter(t => flt(t.received) > 0.001);
                    if (emb_done.length) {
                        const back_qty = emb_done.reduce((a, t) => a + flt(t.received), 0);
                        avail_html += `<div class="so-micro" style="color:#166534; font-weight:600; white-space:normal;">
                            <a href="#" style="color:#166534;" onclick="so_show_embroidery_history('${so_nm}','${ic_arg}'); return false;"
                               title="${esc(__('Embroidery history — every trip, sent and received'))}">
                               <i class="fa fa-check"></i> ${flt(back_qty)} ${__('embroidered · back')}</a>
                            <span style="font-weight:400;">(${emb_done.map(t => esc(t.ewo)).join(', ')})</span></div>`;
                    }
                    // Show View button ONLY if there are multiple warehouses or receipts history to explore in modal
                    const has_extra_wh_details = (d.warehouse_stock || []).length > 1;
                    if (has_extra_wh_details || has_rcvd_history) {
                        avail_html += `<button class="so-btn so-btn--view" onclick="show_details_modal('${js_str(pair_key)}','stock_details')"><i class="fa fa-eye"></i> View</button>`;
                    }
                }
                avail_html += `</div>`;

                // ── Picked (This SO) cell ─────────────────────────────
                const picked_sub_so = flt(d.picked_submitted_qty_so_actual || 0);
                const draft_shown = flt(d.picked_draft_qty_raw !== undefined
                    ? d.picked_draft_qty_raw : picked_draft_so);
                const pick_rows = d.picked_for_this_so_details || [];

                let picked_html = `<div class="so-stack">`
                    + so_qty(picked_sub_so, picked_sub_so > 0 ? 'info' : null);
                if (draft_shown > 0) {
                    // Spell out that a draft exists — a bare "0" hid the fact that a
                    // Pick List had already been raised against this order.
                    picked_html += `<div class="so-micro" style="color:var(--so-orange);">
                        ${draft_shown} In Draft</div>`;
                }
                if (flt(d.stale_pick_qty || 0) > 0) {
                    picked_html += `<div class="so-micro" style="color:var(--so-orange);"
                        title="Delivered without going through this Pick List — it is still open">
                        ${flt(d.stale_pick_qty)} Already Delivered</div>`;
                }
                if (pick_rows.length > 0) {
                    picked_html += `<div class="so-micro">${pick_rows.length} Pick List${pick_rows.length === 1 ? '' : 's'}</div>`;
                    picked_html += `<button class="so-btn so-btn--view" onclick="show_details_modal('${js_str(pair_key)}','picked')"><i class="fa fa-eye"></i> View</button>`;
                }
                picked_html += `</div>`;

                // ── Picked (Others) cell ──────────────────────────────
                // Counts RM-earmarked stock too: it is reserved against this
                // item just as firmly as another order's pick, and leaving it
                // out of the one "who else has a claim" column was why the
                // row could show stock as free to pick that a Subcontract PO
                // was already waiting on.
                const total_others = flt(picked_for_others) + flt(draft_for_others) + flt(rm_earmarked);
                let picked_others_html = `<div class="so-stack">`
                    + so_qty(total_others, total_others > 0 ? 'warn' : null);
                if (total_others > 0) {
                    const split = [];
                    if (flt(picked_for_others) > 0) split.push(`${flt(picked_for_others)} Submitted`);
                    if (flt(draft_for_others) > 0) split.push(`${flt(draft_for_others)} Draft`);
                    if (split.length) picked_others_html += `<div class="so-micro">${split.join(' · ')}</div>`;
                }
                if (flt(rm_earmarked) > 0) {
                    // Flagged separately from a pick: this is not staged for a
                    // delivery, it is material a BOM is waiting to consume.
                    const rm_orders = Object.keys(d.rm_earmarked_by || {});
                    const mine = flt(d.rm_earmarked_this_so || 0);
                    picked_others_html += `
                        <div class="so-micro" style="color:var(--so-purple, #805ad5); font-weight:600;"
                             title="${esc('Bought as raw material for a BOM' + (rm_orders.length
                        ? ' — ' + rm_orders.map(so => `${so} (${flt((d.rm_earmarked_by || {})[so], 2)})`).join(', ')
                        : '') + '. It is on the shelf, but a Subcontract PO needs it, so it is not available to pick for a direct sale of this same item.')}">
                            <span class="so-chip" style="background:var(--so-purple, #805ad5); color:#fff;">RM</span>
                            ${flt(rm_earmarked)} ${__('reserved as raw material')}${mine > 0 && mine < flt(rm_earmarked) ? ` (${flt(mine)} ${__('for this order')})` : ''}
                        </div>`;
                }
                if (Array.isArray(d.conflict_details) && d.conflict_details.length > 0) {
                    // Name the blocking orders inline — a bare count forces a click.
                    const blockers = [...new Set(d.conflict_details
                        .map(c => c.so_customer_name || c.customer_name || c.sales_order)
                        .filter(Boolean))];
                    if (blockers.length) {
                        picked_others_html += `<div class="so-meta so-truncate" style="max-width:140px;" title="${esc(blockers.join(', '))}">
                            ${esc(blockers[0])}${blockers.length > 1 ? ` +${blockers.length - 1}` : ''}
                        </div>`;
                    }
                    picked_others_html += `<button class="so-btn so-btn--view" onclick="show_picked_others_details_modal('${js_str(pair_key)}')"><i class="fa fa-eye"></i> View</button>`;
                }
                picked_others_html += `</div>`;

                // ── Final row HTML ────────────────────────────────────
                // The item name repeats the code in this dataset — only show it when it adds something.
                const item_name = item.item_name || d.item_name || '';
                const show_name = item_name && item_name !== item.item_code;
                const rm_row_html = get_rm_breakdown_html(d, frm.doc.name, frm.doc.docstatus, pair_key);

                // Rows with a Raw Material pipeline collapse by default; clicking
                // anywhere on the row opens it.
                const main_row = `
                    <tr class="so-row-main${rm_row_html ? ' is-toggleable' : ''}" data-pair-key="${esc(pair_key)}">
                        <td class="so-num so-slno">${_sl}</td>
                        <td>
                            <div class="so-stack">
                                <div>
                                    ${rm_row_html
                        ? `<i class="fa fa-caret-right so-caret" title="Show raw materials"></i>`
                        : ''}
                                    <a class="so-link" href="/app/item/${encodeURIComponent(item.item_code)}" target="_blank"
                                       title="Item: ${esc(item.item_code)}">${esc(item.item_code)}</a>
                                </div>
                                ${show_name ? `<div class="so-meta so-truncate" title="${esc(item_name)}">${esc(item_name)}</div>` : ''}
                                <div>${bom_chip}</div>
                                ${so_line_tag_html(frm, item, d)}
                            </div>
                        </td>
                        <td>
                            ${so_qty(item.qty || 0)}
                            <div class="so-micro">${esc(item.uom || item.stock_uom || '')}</div>
                        </td>
                        <td class="so-col-delivered">
                            <div class="so-stack">
                                ${so_qty(item.delivered_qty || 0, flt(item.delivered_qty) > 0 ? 'info' : null)}
                                ${_build_dn_si_row_links(d)}
                            </div>
                        </td>
                        <td>${avail_html}</td>
                        <td>${incoming_html}</td>
                        ${IS_BULK ? `<td class="so-bulk-tf" data-item="${esc(item.item_code)}"><span class="so-micro text-muted">—</span></td>` : ''}
                        <td class="so-col-pick">${picked_html}</td>
                        <td class="so-col-pick">${picked_others_html}</td>
                        <td>${status_html}</td>
                        <td>${action_html}</td>
                    </tr>`;

                return main_row + rm_row_html;
            }).join('');

            tbody.html(rows_html || `<tr><td colspan="${IS_BULK ? 11 : 10}" class="so-empty">No Valid Items Found.</td></tr>`);

            // The dashboard renders this exact widget but then runs a view-only "strip" that deletes .so-btn
            // actions (Order Status etc.) for merchandiser-type roles. This callback runs AFTER that strip, so
            // re-add the Order Status button here if it was removed — reliably, from the widget itself, so the
            // dashboard matches the form regardless of the dashboard page's JS version. The form never strips →
            // the button is already present → this is a harmless no-op there.
            if (IS_BULK && container.find('[onclick*="so_show_order_status"]').length === 0) {
                const $refresh = container.find('#btn-refresh-stock-table');
                if ($refresh.length) $refresh.after(
                    `<button class="so-btn so-btn--primary" onclick="so_show_order_status('${js_str(frm.doc.name)}')"
                             title="${esc(__('Where is every item of this order right now'))}">
                        <i class="fa fa-map-signs"></i> ${__('Order Status')}</button>`);
            }
            // Shield the per-item Transfer buttons + the re-added Order Status. Repeat shortly after, to catch the
            // toolbar buttons render_btn_row adds asynchronously and the dashboard stripper whenever it runs.
            if (IS_BULK) {
                so_bulk_shield(container);
                setTimeout(() => so_bulk_shield(container), 150);
                setTimeout(() => so_bulk_shield(container), 800);
            }

            // Bulk transfer status: fetched below so both the Transferred column and Transfer Produced buttons
            // reflect ONLY stock produced for this order and not yet transferred.
            let bulk_transfer_items = null;

            // Bulk order: once ANY production has started (something received, on order, or an MR raised) the
            // Full / Only-Shortfall choice is locked — switching the basis mid-production is what the user flagged
            // as confusing. Before anything is raised it stays switchable.
            if (IS_BULK) {
                const started = Object.values(dataMap || {}).some(x => x && (
                    (x.completed_receipt_docs || []).length > 0
                    || flt(x.total_incoming_qty) > 0
                    || (x.material_requests || []).length > 0));
                if (started) {
                    const $m = container.find('.so-bulk-mode');
                    $m.find('.so-bulk-mode-btn').prop('disabled', true).css('cursor', 'not-allowed').css('opacity', '0.75');
                    $m.attr('title', __('Production has started — the produce mode is locked for this order.'));
                    if (!$m.find('.so-bulk-lock').length) {
                        $m.append(`<span class="so-bulk-lock so-micro" style="padding:6px;color:var(--text-muted);" title="${esc(__('Locked — production has started'))}"><i class="fa fa-lock"></i></span>`);
                    }
                }
            }

            // Total row (item count + Required / Delivered totals) — display only, no flow change.
            const _tot_items = items.filter(it => dataMap[so_stock_pair_key(frm, it)]);
            if (_tot_items.length) {
                tbody.append(`<tr class="so-row-total" style="font-weight:700; background:var(--subtle-fg,#f5f7fa);">
                    <td></td>
                    <td class="text-right">${__('Total')} · ${_tot_items.length} ${__('items')}</td>
                    <td>${so_qty(_tot_items.reduce((s, it) => s + flt(it.qty), 0))}</td>
                    <td class="so-col-delivered">${so_qty(_tot_items.reduce((s, it) => s + flt(it.delivered_qty), 0))}</td>
                    <td colspan="${IS_BULK ? 7 : 6}"></td>
                </tr>`);
            }

            // One short checklist, aggregated across every line, so the very
            // first thing someone sees on opening this order is exactly
            // what's left to do — not something they have to find by
            // reading every row's own Next Action cell.
            const summary_parts = [];
            if (so_summary.needs_invoice_qty > 0.01) {
                summary_parts.push(`<span class="so-chip so-chip--warn"><i class="fa fa-file-text-o"></i> ${__('Invoice {0} delivered', [flt(so_summary.needs_invoice_qty)])}</span>`);
            }
            if (so_summary.ready_to_ship_qty > 0.01) {
                summary_parts.push(`<span class="so-chip so-chip--ok"><i class="fa fa-truck"></i> ${__('Ship {0} ready', [flt(so_summary.ready_to_ship_qty)])}</span>`);
            }
            if (so_summary.shortfall_qty > 0.01) {
                summary_parts.push(`<span class="so-chip so-chip--bad"><i class="fa fa-shopping-cart"></i> ${__('Source {0} shortfall', [flt(so_summary.shortfall_qty)])}</span>`);
            }
            container.find('#so-next-actions-banner').html(summary_parts.length ? `
                <div class="so-hint" style="margin:0 16px 10px 16px; display:flex; align-items:center; flex-wrap:wrap; gap:8px;">
                    <b>${__('To complete this order')}:</b> ${summary_parts.join(' ')}
                </div>` : '');

            _wire_row_toggle_and_search(container, tbody, frm);

            // ── Bulk Pick List button ─────────────────────────────────
            const bulk_items = Object.values(bulk_eligible_items).filter(x => x.so_lines.length > 0);
            const total_bulk_qty = bulk_items.reduce((t, x) => t + x.total_eligible_pick_qty, 0);
            eligible_for_picking = (frm.doc.docstatus === 1) && (total_bulk_qty > 0);

            const $bulk_btn = container.find('#bulk-pick-action-btn');
            // Filled in by the get_so_bom_items_for_spo call below, then the
            // button row is re-rendered. Deliberately the SERVER's list, not a
            // client-side per-row stock test — see so_show_spo_multi_prompt.
            // Holds EVERY pending BOM line; the button counts only the ones
            // actually raisable, but the prompt gets the blocked ones too so
            // it can explain them rather than silently omitting them.
            let spo_items = [];
            // Filled in by get_so_fp_embroidery_items below: every item with
            // what it can still send for Full Piece embroidery right now.
            let fp_emb = { items: [], can_create: false };
            // Pick Lists for this order: null until the fetch lands, [] when
            // there genuinely are none.
            //
            // This row used to be drawn by TWO functions — one for "no pick
            // lists yet", one inlined in the pick-list fetch — each firing
            // off its own async call, so whichever landed last decided what
            // the user saw. Guarding that with a flag stopped the flicker but
            // created a worse bug: the Subcontract PO button lives only in
            // the first layout, so the moment ANY Pick List existed it could
            // never appear at all. One renderer over shared state fixes both
            // — every button that applies is drawn, whichever call lands
            // first, and a later arrival simply re-renders with more known.
            let existing_pls = null;
            const render_btn_row = () => {
                const submitted = (frm.doc.docstatus === 1);
                const dn_names = so_get_all_submitted_dn_names(frm);
                const pending_rm_count = submitted ? so_collect_pending_rm(frm).length : 0;
                const pending_fg_count = submitted ? so_collect_pending_fg(frm).length : 0;
                // Bulk / make-to-stock: the bought (non-BOM) finished goods still TO PRODUCE, for the global
                // "Finished Item PO" button. Uses the bulk produce target (Full / Only Shortfall) — the sales
                // shortfall math (so_collect_pending_fg) reads 0 when stock is high, which is why the ordinary
                // Finished Item MR button is hidden on a bulk order even though there is production to raise.
                const bulk_fg_codes = (IS_BULK && submitted) ? [...new Set((frm.doc.items || []).filter(it => {
                    const d = frm.custom_stock_data[so_stock_pair_key(frm, it)];
                    if (!d || d.is_bom_item) return false;
                    const produced = (d.completed_receipt_docs || []).reduce((a, r) => a + flt(r.received_qty), 0);
                    const on_order = flt(d.total_incoming_qty);
                    const fg_free = d.rm_procurement_status && d.rm_procurement_status.fg_free_stock != null
                        ? flt(d.rm_procurement_status.fg_free_stock) : flt(d.total_available_stock);
                    const remaining = (bulk_mode === 'shortfall')
                        ? Math.max(0, flt(d.required_qty) - fg_free - on_order)
                        : Math.max(0, flt(d.required_qty) - produced - on_order);
                    return remaining > 0.001;
                }).map(it => it.item_code))] : [];
                // Only produced stock for this order that is not yet transferred and free on the shelf.
                const q2_btn = (v) => { const n = flt(v); return Number.isInteger(n) ? String(n) : String(Math.round(n * 100) / 100); };
                let bulk_transfer_count = 0, bulk_transfer_qty = 0;
                if (IS_BULK && submitted) {
                    if (bulk_transfer_items !== null) {
                        const ready = bulk_transfer_items.filter(x => flt(x.max_transferable) > 0.001);
                        bulk_transfer_count = ready.length;
                        bulk_transfer_qty = ready.reduce((a, x) => a + flt(x.max_transferable), 0);
                    } else {
                        const ready_rows = (frm.doc.items || []).filter(it => {
                            const d = frm.custom_stock_data[so_stock_pair_key(frm, it)];
                            if (!d) return false;
                            const prod = (d.completed_receipt_docs || []).reduce((a, r) => a + flt(r.received_qty), 0);
                            const fg_free = d.rm_procurement_status && d.rm_procurement_status.fg_free_stock != null
                                ? flt(d.rm_procurement_status.fg_free_stock) : flt(d.total_available_stock);
                            return prod > 0.001 && fg_free > 0.001;
                        });
                        bulk_transfer_count = [...new Set(ready_rows.map(it => it.item_code))].length;
                    }
                }
                // Counted on ready_qty, not the all-or-nothing `ready` flag:
                // a line with material for 5 of its 10 outstanding units can
                // have a real Subcontract PO raised today (see
                // _rm_ready_for_sco), and hiding the button until every unit
                // is covered is what made a freshly-purchased RM look like it
                // had changed nothing.
                const spo_ready = submitted ? spo_items.filter(x => flt(x.ready_qty) > 0.001) : [];
                // Offered when there is draft Pick List qty (or an extra piece
                // within the send allowance) to send, or a submitted Pick List (no Delivery Note yet) that the prompt
                // can bring back to draft first.
                const fp_sendable = (submitted && fp_emb.can_create)
                    ? fp_emb.items.filter(x => flt(x.can_send) > 0.001
                        || (x.submitted_pick_lists || []).some(p => !(p.blocked_by || []).length)) : [];

                const pls = existing_pls || [];
                const draft_count = pls.filter(x => flt(x.docstatus) === 0).length;
                const submitted_pls = pls.filter(x => flt(x.docstatus) === 1);
                // A Pick List already Completed has nothing left to deliver
                // or invoice — excluded. "Partly Delivered" still has a
                // remaining un-delivered balance on its line (picked_qty
                // minus what's already gone out), so it belongs in this
                // flow too; show_bulk_dn_si_modal and
                // create_dn_or_si_from_pick_lists both compute that
                // remainder rather than the full picked_qty, so only the
                // outstanding balance ever gets mapped into the new DN/SI.
                // "Open" is this doctype's own core status for "nothing
                // delivered yet" — there is no "Submitted" option here.
                const eligible_pls = submitted_pls.filter(x => ['Open', 'Partly Delivered'].includes(x.status || 'Open'));
                const already_processed_count = submitted_pls.length - eligible_pls.length;

                const unique_draft_dns = new Set();
                const unique_draft_sis = new Set();
                if (frm.custom_stock_data) {
                    Object.values(frm.custom_stock_data).forEach(d => {
                        (d.row_dns || []).forEach(dn => { if (dn.docstatus === 0) unique_draft_dns.add(dn.parent); });
                        (d.row_sis || []).forEach(si => { if (si.docstatus === 0) unique_draft_sis.add(si.parent); });
                    });
                }
                const show_dn_btn = eligible_pls.length > 0 && so_route_lock !== 'si';

                $bulk_btn.html(`
                    ${IS_BULK ? '' : pls.length > 0 ? `
                        <button class="so-btn so-btn--primary" id="btn-view-picklists">
                            <i class="fa fa-clipboard"></i> Pick Lists (${pls.length})
                            ${draft_count ? `<span class="so-chip">${draft_count} draft</span>` : ''}
                        </button>
                        ${eligible_for_picking ? `
                            <button class="so-btn" id="btn-create-bulk-picklist" style="margin-left:6px;"
                                    title="Pick the remaining qty">
                                <i class="fa fa-plus"></i> New${total_bulk_qty > 0 ? ` · ${Math.floor(total_bulk_qty)}` : ''}
                            </button>
                        ` : ''}
                    ` : `
                        <button class="so-btn so-btn--primary" id="btn-create-bulk-picklist" ${!eligible_for_picking ? 'disabled' : ''}
                                title="${eligible_for_picking ? 'Pick every pickable line' : 'Nothing pickable yet'}">
                            <i class="fa fa-clipboard"></i> Create Pick List${total_bulk_qty > 0 ? ` · ${Math.floor(total_bulk_qty)}` : ''}
                        </button>
                    `}
                    ${(!IS_BULK && show_dn_btn) ? `
                        <button class="so-btn so-btn--success" id="btn-bulk-create-dn" style="margin-left:6px;"
                                title="DN from Pick Lists">
                            <i class="fa fa-truck"></i> Create DN
                            ${unique_draft_dns.size ? `<span class="so-chip" style="background:var(--so-orange); margin-left:4px;">${unique_draft_dns.size} draft</span>` : ''}
                        </button>
                    ` : ''}
                    ${spo_ready.length > 0 ? `
                        <button class="so-btn so-btn--primary" id="btn-create-spo-all" style="margin-left:6px;"
                                title="BOM items whose raw material is on the shelf now — opens the picker with the qty each one can cover">
                            <i class="fa fa-cogs"></i> Subcontract PO · ${spo_ready.length}
                        </button>
                    ` : ''}
                    ${(IS_BULK && bulk_fg_codes.length > 0) ? `
                        <button class="so-btn so-btn--primary" id="btn-bulk-fg-po" style="margin-left:6px;"
                                title="Raise one Purchase Order to buy every finished (non-BOM) item still to produce on this order">
                            <i class="fa fa-shopping-cart"></i> Finished Item PO · ${bulk_fg_codes.length}
                        </button>
                    ` : ''}
                    ${(IS_BULK && bulk_transfer_count > 0) ? `
                        <button class="so-btn" id="btn-bulk-transfer-all" style="margin-left:6px;"
                                title="${esc(__('Transfer only stock produced for this order (never general available stock)'))}">
                            <i class="fa fa-exchange"></i> ${__('Transfer Produced')} · ${bulk_transfer_count}${bulk_transfer_qty > 0.001 ? ` (${q2_btn(bulk_transfer_qty)})` : ''}
                        </button>
                    ` : ''}
                    ${(!IS_BULK && fp_sendable.length > 0) ? `
                        <button class="so-btn so-btn--primary" id="btn-send-fp-embroidery" style="margin-left:6px;"
                                title="Send items in stock to a Full Piece embroidery jobber and track them back">
                            <i class="fa fa-magic"></i> Send to Embroidery · ${fp_sendable.length}
                        </button>
                    ` : ''}
                    ${pending_rm_count > 0 ? `
                        <button class="so-btn so-btn--warning" id="btn-create-mr-all-rm" style="margin-left:6px;"
                                title="Raw materials of the BOM items">
                            <i class="fa fa-flask"></i> Raw Material MR · ${pending_rm_count}
                        </button>
                    ` : ''}
                    ${pending_fg_count > 0 ? `
                        <button class="so-btn so-btn--warning" id="btn-create-mr-all-fg" style="margin-left:6px;"
                                title="Items bought, not made">
                            <i class="fa fa-cube"></i> Finished Item MR · ${pending_fg_count}
                        </button>
                    ` : ''}
                    ${(!IS_BULK && dn_names.length > 0 && flt(frm.doc.per_billed) < 99.99) ? `
                        <button class="so-btn so-btn--primary" id="btn-create-si-all-dns" style="margin-left:6px;"
                                title="One SI from all submitted DNs">
                            <i class="fa fa-file-text-o"></i> Create SI (All DNs)
                        </button>
                    ` : ''}
                `);
                // Shield these just-injected toolbar buttons from the dashboard stripper immediately.
                if (IS_BULK) so_bulk_shield(container);

                if (pls.length > 0) {
                    $bulk_btn.find('#btn-view-picklists').on('click', () => show_so_picklists_modal(frm, pls));
                }
                if (eligible_for_picking) {
                    $bulk_btn.find('#btn-create-bulk-picklist').on('click', () => {
                        create_pick_list_for_bulk(frm, bulk_items, total_bulk_qty);
                    });
                }
                if (show_dn_btn) {
                    $bulk_btn.find('#btn-bulk-create-dn').on('click', () => {
                        // Fetch what those drafts already contain, so the
                        // modal can say which rows would be duplicated rather
                        // than only that a draft exists. A failure here just
                        // falls back to the id-only warning.
                        frappe.call({
                            method: 'erp_dacsinc_custom.order_flow_api.get_draft_dn_si_for_so',
                            args: { sales_order: frm.doc.name }
                        }).then(r => {
                            const dd = (r.message || {}).draft_details || [];
                            show_bulk_dn_si_modal(frm, eligible_pls, 'Delivery Note', already_processed_count,
                                Array.from(unique_draft_dns), [], dd);
                        }).catch(() => {
                            show_bulk_dn_si_modal(frm, eligible_pls, 'Delivery Note', already_processed_count,
                                Array.from(unique_draft_dns));
                        });
                    });
                }
                // No bulk "Create SI from Pick Lists" button by requirement —
                // the DN route is the only one offered from here; an SI still
                // comes from a submitted DN (Create SI (All DNs)) or per row.
                if (spo_ready.length > 0) {
                    $bulk_btn.find('#btn-create-spo-all').on('click', () => {
                        window.so_show_spo_multi_prompt(frm.doc.name, spo_items);
                    });
                }
                if (IS_BULK && bulk_fg_codes.length > 0) {
                    // One Purchase Order for every finished (non-BOM) item still to produce — opens the draft.
                    $bulk_btn.find('#btn-bulk-fg-po').on('click', () => {
                        frappe.call({
                            method: 'erpnext.selling.doctype.sales_order.sales_order.make_purchase_order',
                            args: { source_name: frm.doc.name, selected_items: JSON.stringify(bulk_fg_codes.map(c => ({ item_code: c }))) },
                            freeze: true, freeze_message: __('Building the Purchase Order…'),
                            callback: (r) => {
                                if (!r.message) { frappe.msgprint(__('Could not build a Purchase Order for the finished items.')); return; }
                                const doc = frappe.model.sync(r.message)[0];
                                so_show_mapped_doc_preview(doc, { preview_title: __('Review Purchase Order'), confirm_label: __('Create Purchase Order') });
                            }
                        });
                    });
                }
                if (IS_BULK && bulk_transfer_count > 0) {
                    $bulk_btn.find('#btn-bulk-transfer-all').on('click', () => so_bulk_transfer_item(frm.doc.name, null));
                }
                if (fp_sendable.length > 0) {
                    $bulk_btn.find('#btn-send-fp-embroidery').on('click', () => {
                        window.so_show_fp_embroidery_prompt(frm.doc.name, fp_emb.items,
                            () => generate_stock_overview_table(frm), fp_emb.embroidery_send_allowance_percent);
                    });
                }
                if (pending_rm_count > 0) {
                    $bulk_btn.find('#btn-create-mr-all-rm').on('click', () => {
                        so_make_rm_material_request_all(frm);
                    });
                }
                if (pending_fg_count > 0) {
                    $bulk_btn.find('#btn-create-mr-all-fg').on('click', () => {
                        so_make_fg_material_request_all(frm);
                    });
                }
                if (dn_names.length > 0) {
                    $bulk_btn.find('#btn-create-si-all-dns').on('click', () => {
                        so_make_sales_invoice_from_all_dns(frm);
                    });
                }
            };

            // Which BOM items could go out on a Subcontract PO right now.
            // Fetched rather than derived client-side because the answer
            // depends on allocating one pool of raw material across every
            // competing line (see _rm_ready_for_sco). Re-renders the button
            // row on arrival; a failure just leaves that one button off
            // rather than blocking the rest of the widget.
            if (IS_BULK) {
                const q2_row = (v) => { const n = flt(v); return Number.isInteger(n) ? String(n) : String(Math.round(n * 100) / 100); };
                frappe.call({
                    method: 'erp_dacsinc_custom.bulk_order.get_transfer_status',
                    args: { sales_order: frm.doc.name },
                    callback: (r) => {
                        const list = (r.message || {}).items || [];
                        const by = {};
                        list.forEach(it => { by[it.item_code] = it; });
                        tbody.find('.so-bulk-tf').each(function () {
                            const ic = $(this).data('item'), t = by[ic];
                            if (t && flt(t.transfer_count) > 0) {
                                $(this).html(`<div class="so-val so-val--info">${flt(t.transferred)}</div>
                                    <div class="so-micro text-muted">${__('{0} transfer(s)', [t.transfer_count])}</div>
                                    <button class="so-btn so-btn--view" style="margin-top:4px;" onclick="so_show_bulk_transfers('${js_str(frm.doc.name)}','${js_str(ic)}')"><i class="fa fa-eye"></i> ${__('View')}</button>`);
                            } else {
                                $(this).html('<span class="so-micro text-muted">—</span>');
                            }
                        });
                        tbody.find('.so-bulk-row-tx').each(function () {
                            const ic = $(this).data('item'), t = by[ic];
                            if (t && flt(t.max_transferable) > 0.001) {
                                $(this).html(
                                    so_cmd_btn(`so_bulk_transfer_item('${js_str(frm.doc.name)}','${js_str(ic)}')`, 'exchange',
                                        __('Transfer Produced ({0})', [q2_row(t.max_transferable)]), true)
                                    + `<div class="so-micro text-muted">${__('of {0} produced', [q2_row(t.produced)])}${flt(t.transferred) > 0.001 ? ` · ${__('moved')} ${q2_row(t.transferred)}` : ''}</div>`
                                );
                            } else if (t && flt(t.transferred) > 0.001 && flt(t.remaining) <= 0.001) {
                                $(this).html(`<div class="so-micro" style="color:var(--so-green);font-weight:600;"><i class="fa fa-check"></i> ${__('Produced qty transferred ({0})', [q2_row(t.transferred)])}</div>`);
                            } else if ($(this).siblings().length === 0) {
                                $(this).html('<span class="so-action__note">—</span>');
                            } else {
                                $(this).empty();
                            }
                        });
                        bulk_transfer_items = list;
                        render_btn_row();
                        so_bulk_shield(container);
                    }
                });
            }

            if (frm.doc.docstatus === 1) {
                frappe.call({
                    method: 'erp_dacsinc_custom.order_flow_api.get_so_bom_items_for_spo',
                    args: { sales_order: frm.doc.name }
                }).then(r => {
                    spo_items = r.message || [];
                    render_btn_row();
                }).catch(() => { /* button simply stays off */ });

                frappe.call({
                    method: 'erp_dacsinc_custom.so_embroidery.get_so_fp_embroidery_items',
                    args: { sales_order: frm.doc.name }
                }).then(r => {
                    fp_emb = r.message || fp_emb;
                    render_btn_row();
                }).catch(() => { /* button simply stays off */ });
            }

            // This is the one place that manages picking for the whole order —
            // if Pick Lists already exist (from auto-creation on submit, or an
            // earlier click here), the button opens them for review instead of
            // only ever offering to create another one.
            frappe.call({
                method: 'erp_dacsinc_custom.order_flow_api.get_pick_lists_for_so',
                args: { sales_order: frm.doc.name }
            }).then(r => {
                existing_pls = r.message || [];
                render_btn_row();
                if (callback) callback();
            }).catch(() => {
                existing_pls = [];
                render_btn_row();
                if (callback) callback();
            });
        }
    });
}

// Every Pick List tied to this Sales Order (one per line — see
// custom_script._create_pick_lists_one_per_item), reviewed in one place: a
// draft's quantity can be edited and submitted right here, exactly like the
// per-item "Picked (This SO)" modal already does, just for the whole order
// rather than one line.
function show_so_picklists_modal(frm, pick_lists) {
    const by_pl = {};
    pick_lists.forEach(row => (by_pl[row.name] = by_pl[row.name] || []).push(row));

    const so_name = frm.doc.name;
    const customer_name = frm.doc.customer_name || frm.doc.customer || '';

    const rows_html = Object.entries(by_pl).map(([pl_name, rows]) => rows.map((row, idx) => {
        const is_draft = flt(row.docstatus) === 0;
        // Out at a Full Piece embroidery jobber (so_embroidery.py) — this
        // Pick List cannot be edited or submitted until it's received back;
        // the server's before_submit hook enforces the same thing, this is
        // just telling the user why instead of letting Submit fail.
        const held_qty = flt(row.embroidery_hold_qty);
        const is_held = held_qty > 0.001;
        const qty_cell = (is_draft && !is_held)
            ? `<input type="number" class="so-qty-in" min="0" max="${flt(row.qty || 0)}" step="any" value="${flt(row.qty || 0)}"
                    data-pick="${esc(pl_name)}" data-row="${esc(row.pick_list_item || '')}" data-item="${esc(row.item_code)}"
                    title="Edit the quantity to pick down, then Submit — it cannot go above ${flt(row.qty || 0)}, what was already picked">`
            : so_qty(row.qty || 0);
        const action_cell = idx > 0
            ? ''
            : (is_held
                ? _so_embroidery_hold_html(row)
                : is_draft
                    ? so_cmd_btn(`so_submit_pick_list('${js_str(pl_name)}','')`, 'check', 'Submit', true)
                    : row.revertable
                        ? so_cmd_btn(`so_revert_pick_list('${js_str(pl_name)}')`, 'undo', 'Revert to Draft')
                        : ((row.delivery_notes || []).length
                            ? `<span class="so-micro" title="${esc(__('A Delivery Note is made from this Pick List — it can no longer go back to draft.'))}"><i class="fa fa-lock"></i> On ${esc(row.delivery_notes.join(', '))}</span>`
                            : `<span class="so-micro">—</span>`));
        const status_cell = (is_draft ? so_pill('draft', 'clock-o', 'Draft') : so_pill('done', 'check-circle', row.status))
            + so_embroidery_history_html(row.embroidery_history);

        return `<tr>
            <td>${idx === 0 ? `<a href="/app/sales-order/${encodeURIComponent(so_name)}" target="_blank">${esc(so_name)}</a>` : ''}</td>
            <td>${idx === 0 ? esc(customer_name) : ''}</td>
            <td>${idx === 0 ? `<a href="/app/pick-list/${encodeURIComponent(pl_name)}" target="_blank">${esc(pl_name)}</a>` : ''}</td>
            <td>${so_item_cell(row.item_code, row.item_name)}</td>
            <td>${qty_cell}</td>
            <td>${esc(row.warehouse || '')}</td>
            <td>${status_cell}</td>
            <td>${action_cell}</td>
        </tr>`;
    }).join('')).join('');

    const table_html = `<div class="so-scroll"><table class="so-table">
        <thead><tr><th>Sales Order</th><th>Customer</th><th>Pick List</th><th>Item</th><th>Qty</th><th>Warehouse</th><th>Status</th><th></th></tr></thead>
        <tbody>${rows_html}</tbody>
        <tfoot><tr style="font-weight:700;"><td colspan="4" class="text-right">${__('Total')} · ${pick_lists.length} ${__('rows')}</td><td>${so_qty(pick_lists.reduce((s, r) => s + flt(r.qty), 0))}</td><td colspan="3"></td></tr></tfoot>
    </table></div>`;

    so_open_modal(`Pick Lists — ${frm.doc.name}`, table_html);
}

/**
 * Row expand/collapse + search over the stock table.
 *
 * The Raw Material pipeline starts collapsed — on a 20-line order it otherwise
 * doubles the height of the table. Clicking anywhere on a row that has one opens
 * it, except on a link, button or input, which keep their own behaviour.
 *
 * Search matches the row's own text AND its raw-material text, so typing a fabric
 * name finds the finished good that consumes it. An expanded row stays expanded
 * while filtering.
 */
function _wire_row_toggle_and_search(container, tbody, frm) {
    const $rows = tbody.find('tr.so-row-main');
    const open_keys = (frm && frm._so_open_rows) || [];

    // Cache the searchable text once, including the collapsed RM rows.
    $rows.each(function () {
        const rm = $(this).next('tr.so-rm-row');
        this._so_search = ((this.textContent || '') + ' ' + (rm.length ? rm.text() : ''))
            .toLowerCase().replace(/\s+/g, ' ');
    });

    // Collapse by default, then re-open whatever was open before this render.
    tbody.find('tr.so-rm-row').hide();
    if (open_keys.length) {
        $rows.each(function () {
            const key = String($(this).data('pairKey') || '');
            if (!key || open_keys.indexOf(key) === -1) return;
            const $rm = $(this).next('tr.so-rm-row');
            if (!$rm.length) return;
            $(this).addClass('is-open');
            $rm.show();
        });
    }

    tbody.on('click', 'tr.so-row-main.is-toggleable', function (e) {
        // Never swallow a click meant for a control inside the row — matches
        // any actual interactive element AND anything wired up with its own
        // onclick (a plain so-chip/so-micro span can still carry one), not
        // just the standard tag names, so a click on it can never also
        // toggle the row underneath it.
        if ($(e.target).closest('a, button, input, select, textarea, [onclick]').length) return;

        const $row = $(this);
        const $rm = $row.next('tr.so-rm-row');
        if (!$rm.length) return;

        const open = !$row.hasClass('is-open');
        $row.toggleClass('is-open', open);
        $rm.toggle(open);

        // Record it so the next render (which may be triggered by any action
        // on this row) restores it instead of collapsing it.
        if (frm) {
            const key = String($row.data('pairKey') || '');
            frm._so_open_rows = (frm._so_open_rows || []).filter(k => k !== key);
            if (open && key) frm._so_open_rows.push(key);
        }
    });

    const $search = container.find('#so-item-search');
    const $count = container.find('#so-search-count');

    const apply_filter = () => {
        const term = ($search.val() || '').trim().toLowerCase();
        const words = term ? term.split(/\s+/) : [];
        let shown = 0;

        $rows.each(function () {
            const search_text = (this._so_search || '').toLowerCase();
            const match = !term || words.every(word => search_text.indexOf(word) !== -1);
            const $row = $(this);
            $row.toggle(match);
            if (match) shown++;

            // A raw-material block is only visible when its row matches AND is open.
            const $rm = $row.next('tr.so-rm-row');
            if ($rm.length) $rm.toggle(match && $row.hasClass('is-open'));
        });

        $count.text(term ? `${shown} of ${$rows.length}` : '');
        tbody.find('tr.so-no-match').remove();
        if (term && shown === 0) {
            tbody.append(`<tr class="so-no-match"><td colspan="${frm.doc.custom_is_bulk_order ? 11 : 10}" class="so-empty">No Items Match “${esc(term)}”.</td></tr>`);
        }
    };

    $search.on('input search', apply_filter);
}

// Helper: build the argument string for onclick="create_pick_list_for_item(...)"
function _build_pick_btn_data(item, qty, frm, d) {
    const ic = js_str(item.item_code);
    const so = js_str(frm.doc.name);
    // Must stay the Customer *ID* — it is used as a Link value in the fallback new_doc().
    const cus = js_str(d.customer || frm.doc.customer);
    const wh = js_str(item.warehouse || frm.doc.set_warehouse);
    const sin = js_str(item.name);
    const uom = js_str(item.uom || item.stock_uom);
    return `'${ic}', ${flt(qty)}, '${so}', '${cus}', '${wh}', '${sin}', '${uom}'`;
}

// Subcontract POs → "In production (material with jobber) 40 · SCO not made yet 20" (qty per stage).
// production_stage comes from the server (_production_stage_by_po); display only.
function so_stage_summary(pos) {
    const by = {};
    pos.forEach(p => {
        const s = p.production_stage || __('SCO not made yet');
        by[s] = (by[s] || 0) + flt(p.pending_qty);
    });
    return Object.keys(by).map(s => `${esc(s)} ${flt(by[s])}`).join(' &middot; ');
}

function so_production_stage_line(pos) {
    const sc = (pos || []).filter(p => flt(p.is_subcontracted) === 1);
    return sc.length
        ? `<div class="so-brk__sub" style="color:var(--so-info);" title="Subcontracting Order stage"><i class="fa fa-cogs"></i> ${so_stage_summary(sc)}</div>`
        : '';
}

function so_sco_links(p) {
    return (p.scos || []).map(n => `<div class="so-micro">${link_id_name('Subcontracting Order', n)}</div>`).join('');
}

// Helper: build incoming PO HTML cell
function _build_incoming_html(item, d, pair_key) {
    let html = '<div class="so-stack">';

    const pending_stock = (d.incoming_stock || []).filter(doc => flt(doc.pending_qty) > 0);
    const pending_pos = pending_stock.filter(doc => doc.doc_type === 'Purchase Order');
    const pending_ewos = pending_stock.filter(doc => doc.doc_type === 'Embroidery Work Order');
    // Already-received history lives in its own payload key, not in incoming_stock.
    const completed_rcvd = d.completed_receipt_docs || [];

    const total_rcvd_qty = completed_rcvd.reduce((s, x) => s + flt(x.received_qty), 0);
    const total_pending_po_ewo = pending_stock.reduce((s, x) => s + flt(x.pending_qty), 0);

    // Material Requests are part of the same pipeline, one step earlier: requested but
    // not yet ordered. Because "pending" is qty - ordered_qty, an MR and the PO it
    // became can never double-count the same units.
    const mrs = d.material_requests || [];
    const mr_pending = flt(d.total_mr_pending_qty || 0);
    const total_pending_qty = total_pending_po_ewo + mr_pending;

    // The headline is what is STILL COMING — nothing else. Previously it fell back to
    // the received quantity when nothing was pending, so a fully-received PO showed a
    // green "50" here while the same 50 already sat in Available Stock. That read as
    // 100 units and is what made the column untrustworthy.
    html += so_qty(total_pending_qty, total_pending_qty > 0 ? 'warn' : null, 'lg');

    if (total_pending_qty > 0) {

        if (pending_pos.length > 0) {
            const po_qty = pending_pos.reduce((a, p) => a + flt(p.pending_qty), 0);
            const is_subcon = pending_pos.some(p => flt(p.is_subcontracted) === 1);
            // Name the supplier and the nearest expected date, not just a count.
            const suppliers = [...new Set(pending_pos.map(p => p.supplier_name || p.info || p.supplier).filter(Boolean))];
            const due_dates = pending_pos.map(p => p.expected_delivery_date).filter(Boolean).sort();

            // "1 PO · 300 pending" and "300 Received" (a separate footnote
            // further down, since received qty is already counted in
            // Available Stock, not incoming) used to read as two unrelated
            // facts — a reader had to do the arithmetic themselves to
            // realize the PO was actually for 600 and half of it had
            // already arrived. Spell that out directly wherever any of
            // these POs already has SOME of it received.
            const ordered_qty = pending_pos.reduce((a, p) => a + flt(p.ordered_qty || 0), 0);
            const received_qty = pending_pos.reduce((a, p) => a + flt(p.received_qty || 0), 0);
            const partial_note = received_qty > 0.001
                ? `<div class="so-brk__sub" style="color:var(--so-orange); font-weight:600;">
                       ${__('Partially Received ({0} of {1})', [flt(received_qty), flt(ordered_qty)])}
                   </div>`
                : '';

            html += `<div class="so-brk">
                <div class="so-brk__label">${pending_pos.length} PO · ${flt(po_qty)} ${__('pending')}${is_subcon ? ` <span class="so-chip so-chip--sc">SC</span>` : ''}</div>
                ${partial_note}
                ${so_production_stage_line(pending_pos)}
                ${suppliers.length ? `<div class="so-brk__sub so-truncate" style="max-width:140px;" title="${esc(suppliers.join(', '))}">${esc(suppliers[0])}${suppliers.length > 1 ? ` +${suppliers.length - 1}` : ''}</div>` : ''}
                ${due_dates.length ? `<div class="so-brk__sub">Due ${fmt_date(due_dates[0])}</div>` : ''}
            </div>`;
        }

        if (mr_pending > 0) {
            const open_mrs = mrs.filter(m => flt(m.pending_qty) > 0);
            const mr_dates = open_mrs.map(m => m.schedule_date).filter(Boolean).sort();
            html += `<div class="so-brk">
                <div class="so-brk__label" style="color:var(--so-purple);">
                    ${open_mrs.length} MR · ${mr_pending}
                </div>
                <div class="so-brk__sub">Requested, Not Ordered</div>
                ${mr_dates.length ? `<div class="so-brk__sub">By ${fmt_date(mr_dates[0])}</div>` : ''}
            </div>`;
        }

        if (pending_ewos.length > 0) {
            const ewo_qty = pending_ewos.reduce((a, e) => a + flt(e.pending_qty), 0);
            const stages = [...new Set(pending_ewos.map(e => e.stage).filter(Boolean))];
            const stage_text = stages.length > 0 ? stages.join(', ') : 'Processing';
            const jobbers = [...new Set(pending_ewos.map(e => e.jobber_name || e.info || e.jobber_id).filter(Boolean))];
            html += `<div class="so-brk">
                <div class="so-brk__label">${pending_ewos.length} EWO · ${flt(ewo_qty)}</div>
                <div class="so-brk__sub so-truncate" style="max-width:140px;" title="${esc(stage_text)}">${esc(stage_text)}</div>
                ${jobbers.length ? `<div class="so-brk__sub so-truncate" style="max-width:140px;" title="${esc(jobbers.join(', '))}">${esc(jobbers[0])}${jobbers.length > 1 ? ` +${jobbers.length - 1}` : ''}</div>` : ''}
            </div>`;
        }

    }

    // Draft POs/MRs commit nothing (not yet submitted), so they stay out of
    // total_pending_qty above — shown here only for reference so a draft
    // someone already raised isn't invisible while it waits to be submitted.
    const draft_pos = d.draft_purchase_orders || [];
    const draft_mrs = d.draft_material_requests || [];
    if (draft_pos.length > 0) {
        const draft_po_qty = draft_pos.reduce((a, p) => a + flt(p.qty), 0);
        html += `<div class="so-micro" style="color:var(--so-orange);" title="Not yet submitted — not counted above">
            <i class="fa fa-file-o"></i> ${draft_pos.length} PO In Draft · ${flt(draft_po_qty)}
        </div>`;
    }
    if (draft_mrs.length > 0) {
        const draft_mr_qty = draft_mrs.reduce((a, m) => a + flt(m.qty), 0);
        html += `<div class="so-micro" style="color:var(--so-orange);" title="Not yet submitted — not counted above">
            <i class="fa fa-file-o"></i> ${draft_mrs.length} MR In Draft · ${flt(draft_mr_qty)}
        </div>`;
    }

    // A draft Receipt has posted nothing to the stock ledger yet — goods may
    // physically be on the dock, but Available Stock (and total_rcvd_qty
    // below) only reflect what's actually submitted. Shown in a distinct
    // (blue) tone: further along than a draft PO/MR, but not yet real stock.
    const draft_receipts = d.draft_receipt_docs || [];
    if (draft_receipts.length > 0) {
        const draft_recv_qty = draft_receipts.reduce((s, r) => s + flt(r.qty), 0);
        html += `<div class="so-micro" style="color:var(--so-info);" title="Receipt drafted but not submitted — not yet posted to stock">
            <i class="fa fa-inbox"></i> ${draft_receipts.length} Receipt In Draft · ${flt(draft_recv_qty)}
        </div>`;
    }

    // Footnotes. "Received" is history — it is already counted in Available Stock,
    // so it is stated as such and never as an incoming quantity.
    if (total_rcvd_qty > 0) {
        html += `<div class="so-micro" title="Already received and counted in Available Stock">
            <i class="fa fa-check" style="color:var(--so-green);"></i> ${flt(total_rcvd_qty)} Received
        </div>`;
    }
    if (flt(d.total_other_po_qty) > 0) {
        // "Other PO" mixes two different things that used to look identical
        // at a glance: unclaimed general stock (no sales_order at all — could
        // still end up covering this order) versus a PO already earmarked
        // for a SPECIFIC different Sales Order (spoken for, not really up
        // for grabs). The View button's modal already tells them apart per
        // row (see other_rows in show_details_modal) — this line now does
        // too, so the reader doesn't have to click through just to find out
        // whether this number is worth chasing.
        const other_list = d.other_po_list || [];
        const other_general_qty = other_list.filter(p => !p.sales_order).reduce((s, p) => s + flt(p.pending_qty || 0), 0);
        const other_reserved_qty = Math.max(0, flt(d.total_other_po_qty) - other_general_qty);
        html += `<div class="so-micro" title="Neither figure counts toward this row's own need — general stock is unclaimed and could still help, reserved stock already belongs to a different Sales Order">
            +${flt(other_general_qty)} Unclaimed${other_reserved_qty > 0 ? ` &middot; +${flt(other_reserved_qty)} Reserved Elsewhere` : ''} (Other POs)
        </div>`;
        // Subcontract POs of the same item for other orders / stock: where the goods are now.
        const other_sc = other_list.filter(p => !p.is_draft && flt(p.is_subcontracted) === 1 && flt(p.pending_qty) > 0);
        const other_buy_qty = other_list.filter(p => !p.is_draft && flt(p.is_subcontracted) !== 1)
            .reduce((s, p) => s + flt(p.pending_qty || 0), 0);
        if (other_buy_qty > 0) {
            html += `<div class="so-micro" title="Normal POs buying this item ready-made, for other orders / stock — not counted for this row">
                <i class="fa fa-shopping-cart"></i> ${__('Purchase (ready-made)')} ${flt(other_buy_qty)}
            </div>`;
        }
        if (other_sc.length) {
            html += `<div class="so-micro" style="color:var(--so-info);" title="Subcontract POs of this item for other orders / stock — not counted for this row">
                <i class="fa fa-cogs"></i> ${so_stage_summary(other_sc)}
            </div>`;
        }
    }
    // A draft "other PO" (not yet submitted, so excluded from the count
    // above) still has its own View button showing via has_docs below —
    // without this line there was no visible sign of WHY, just an
    // otherwise-unexplained View button next to a flat 0.
    if (flt(d.total_other_po_qty_draft) > 0) {
        html += `<div class="so-micro" style="color:var(--so-orange);" title="Not yet submitted — not counted above">
            <i class="fa fa-file-o"></i> +${flt(d.total_other_po_qty_draft)} On Other POs In Draft
        </div>`;
    }

    // One entry point into the full document list, whatever produced the numbers above.
    // Draft POs/MRs/Receipts count too — the incoming_docs modal lists all
    // three in full (see show_details_modal), each linking straight to the
    // real document to review and submit. Missing this meant an item whose
    // ONLY incoming activity was a draft had no way to reach that detail at
    // all — no View button appeared.
    // Show View button only when there are actual active/pending/draft incoming documents or history to inspect
    const open_mrs = mrs.filter(m => flt(m.pending_qty) > 0);
    const active_other_pos = (d.other_po_list || []).filter(p => flt(p.pending_qty) > 0);
    const active_completed_rcvd = completed_rcvd.filter(r => flt(r.received_qty) > 0);

    const has_docs = (pending_stock.length > 0)
        || (active_other_pos.length > 0)
        || (open_mrs.length > 0)
        || (active_completed_rcvd.length > 0)
        || (draft_pos.filter(p => flt(p.qty) > 0).length > 0)
        || (draft_mrs.filter(m => flt(m.qty) > 0).length > 0)
        || (draft_receipts.filter(r => flt(r.qty) > 0).length > 0)
        || ((d.other_so_demand || []).some(r => flt(r.to_pick) > 0));

    if (has_docs) {
        html += `<button class="so-btn so-btn--view" onclick="show_details_modal('${js_str(pair_key)}','incoming_docs')"><i class="fa fa-eye"></i> View</button>`;
    }

    html += '</div>';
    return html;
}


// ================================================================
//  SECTION 4: RM BREAKDOWN HTML
// ================================================================

/**
 * Raw Material table under a BOM row. One rule, the same one every other
 * screen applies (PO dialogs, Sales Tracker, Subcontract PO, the transfer):
 * only THIS order's own raw material counts — its reserved stock plus
 * unclaimed stock. Stock reserved for another order, or picked for a
 * delivery, is on the shelf but NOT usable here, and no screen can override
 * that. Each raw material reads as exactly one of four statuses:
 *
 *   🟢 In Stock                  this order's own stock covers it → Subcontract PO can go ahead
 *   🔵 Requested                 an MR / PO / jobber transfer covers it → wait (or submit the draft MR)
 *   🔴 Short — Request RM        → [Request RM]; when the shelf holds stock bought for other
 *                                  orders, one grey line says so ("stays with them")
 *
 * "In Stock for this Order" is broken down the same way every screen words it (PO fetch
 * prompt, SCO dialog, their messages): bought for this order + free stock, then what an
 * earlier line of this order used, then "bought for SO-… — stays with that order".
 *
 * Server statuses are unchanged (get_item_stock_details_bulk); this only
 * decides how they read.
 */
// Stock details popup of an RM row's "In stock for this order" cell: the sum step by step, then every line of
// this order using the same raw material and every other order holding it — kept off the row itself.
const so_rm_details = {};
function so_rm_detail_key(so_name, pair_key, item) {
    return `${so_name}||${pair_key || ''}||${item.rm_code}`;
}
function so_rm_stock_popup(key) {
    const d = so_rm_details[key];
    if (!d) return;
    const q = (v) => flt(v || 0, 2).toFixed(2).replace(/\.00$/, '');
    const u = d.uom ? ` ${esc(d.uom)}` : '';
    const row = (k, v, cls) => `<tr class="${cls || ''}"><td>${k}</td><td style="text-align:right; white-space:nowrap;">${v}</td></tr>`;
    // a long list scrolls inside the popup instead of making it screens tall
    const table = (title, head, rows, total) => rows.length ? `<h6 style="margin:14px 0 6px;">${title} (${rows.length})</h6>
        <div style="max-height:260px; overflow:auto; border:1px solid var(--border-color); border-radius:6px;">
        <table class="table table-sm" style="margin:0;"><thead><tr><th>${head}</th><th style="text-align:right;">Qty</th></tr></thead>
        <tbody>${rows.join('')}</tbody></table></div>
        ${total != null ? `<div style="text-align:right; margin-top:4px;"><b>Total ${q(total)}${u}</b></div>` : ''}` : '';
    const used = (d.used_lines || []).map(l => row(esc(l.item_code), `${q(l.qty)}${u}`));
    const held = Object.keys(d.held_by || {}).sort((a, b) => d.held_by[b] - d.held_by[a])
        .map(h => row(`<a href="/app/sales-order/${encodeURIComponent(h)}" target="_blank">${esc(h)}</a>`, `${q(d.held_by[h])}${u}`));
    const picked = Object.keys(d.picked_docs || {}).map(pl => row(`<a href="/app/pick-list/${encodeURIComponent(pl)}" target="_blank">${esc(pl)}</a>`, `${q(d.picked_docs[pl])}${u}`));
    frappe.msgprint({
        title: __('Stock of {0}', [d.rm]),
        wide: true,
        message: `<div style="font-size:13px;">
            ${d.rm_name && d.rm_name !== d.rm ? `<div class="text-muted" style="margin-bottom:6px;">${esc(d.rm_name)} · for line ${esc(d.line)}</div>` : `<div class="text-muted" style="margin-bottom:6px;">for line ${esc(d.line)}</div>`}
            <table class="table table-sm" style="margin:0;"><tbody>
                ${row('Bought for this order', `${q(d.own_mark)}${u}`)}
                ${row('+ Free stock (bought for no order)', `${q(d.free_stock)}${u}`)}
                ${d.used_earlier > 0.005 ? row(`− Kept for ${used.length || ''} earlier line${used.length === 1 ? '' : 's'} of this order`, `${q(d.used_earlier)}${u}`) : ''}
                ${row('<b>= In stock for this line</b>', `<b style="color:var(--so-green);">${q(d.own)}${u}</b>`)}
                ${row('Needed by this line', `${q(d.need)}${u}`, 'text-muted')}
                ${d.reserved > 0.005 ? row('On the shelf for other orders (not usable here)', `${q(d.reserved)}${u}`, 'text-muted') : ''}
                ${d.picked > 0.005 ? row('Picked for a delivery (not usable here)', `${q(d.picked)}${u}`, 'text-muted') : ''}
            </tbody></table>
            ${table('Kept for earlier lines of this order', 'Line', used, d.used_earlier)}
            ${table('Bought for other orders — stays with them', 'Sales Order', held, d.reserved)}
            ${table('Picked for a delivery', 'Pick List', picked, d.picked)}
        </div>`,
    });
}
window.so_rm_stock_popup = so_rm_stock_popup;

function get_rm_breakdown_html(data, so_name, docstatus, pair_key) {
    if (!data.is_bom_item) return '';
    const submitted = (docstatus === 1);
    const rm = data.rm_procurement_status || { fg_shortfall: 0, rm_items_status: [] };
    const q = (v) => flt(v || 0, 2).toFixed(2).replace(/\.00$/, '');
    const doc_link = (doctype, name) =>
        `<a href="/app/${doctype.toLowerCase().replace(/ /g, '-')}/${encodeURIComponent(name)}" target="_blank">${esc(so_short(name))}</a>`;

    const view_of = (item) => {
        const need = flt(item.rm_needed_for_shortfall || 0);
        const short = flt(item.rm_shortfall_total || 0);
        if (need <= 0.005) return 'none';
        if (short > 0.0005) return 'short';   // one red state, whatever the shelf holds for others
        if (item.status === 'Covered') return 'ok';
        return 'req';   // Requested / MR in Draft / In Process at Jobber
    };

    const rows = (rm.rm_items_status || []).map(item => {
        const uom = item.rm_uom || '';
        const u = uom ? ` ${esc(uom)}` : '';
        const v = view_of(item);
        const need = flt(item.rm_needed_for_shortfall || 0);
        const need_total = flt(item.rm_required_total || 0);
        const own = flt(item.rm_available_stock || 0);
        const short = flt(item.rm_shortfall_total || 0);
        const picked = flt(item.rm_picked_elsewhere || 0);
        const reserved = flt(item.rm_on_shelf_held || 0);
        const used_earlier = flt(item.rm_used_by_other_lines || 0);
        const holders = Object.keys(item.rm_held_by || {});
        const holder_txt = holders.length ? holders.map(h => esc(so_short(h))).join(', ') : 'other orders';
        const own_mark = flt(item.rm_own_earmark || 0), free_stock = flt(item.rm_free_stock || 0);
        const n_used = (item.rm_used_by_lines || []).length;
        // everything behind the short lines above, for the Stock details popup
        so_rm_details[so_rm_detail_key(so_name, pair_key, item)] = {
            rm: item.rm_code, rm_name: item.rm_name || '', uom, line: data.item_code, need, own, own_mark, free_stock,
            used_earlier, used_lines: item.rm_used_by_lines || [], reserved, held_by: item.rm_held_by || {},
            picked, picked_docs: item.rm_picked_docs || {},
        };

        const mr_pending = flt(item.rm_pending_mr_total || 0);
        const mr_draft = flt(item.rm_draft_mr_total || 0);
        const po_pending = flt(item.rm_pending_so_linked_total || 0);
        const jobwork = flt(item.rm_transferred_to_sc_total || 0);
        const on_way = mr_pending + mr_draft + po_pending + jobwork;

        // A real, orange "sourcing" button — the same one for both red states.
        const request_btn = submitted && short > 0.005
            ? `<button class="so-btn so-btn--warning" style="margin-top:6px;"
                   title="Create a Material Request for ${q(short)}${u} of ${esc(item.rm_code)} against this Sales Order"
                   onclick="so_make_rm_material_request('${js_str(so_name)}','${js_str(item.rm_code)}',${flt(short)},'${js_str(uom)}','${js_str(data.warehouse || '')}')">
                   <i class="fa fa-plus"></i> Request RM (${q(short)}${u})</button>`
            : '';

        let status;
        if (v === 'none') {
            status = `${so_pill('ready', 'check', 'Not Needed')}
                      <div class="so-micro">Finished-good stock covers this order.</div>`;
        } else if (v === 'ok') {
            status = `${so_pill('ready', 'check', 'In Stock')}
                      <div class="so-micro">Ready — you can create the Subcontract PO.</div>`;
        } else if (v === 'short') {
            status = `${so_pill('blocked', 'times', `Short ${q(short)}${u} — Request RM`)}
                      ${reserved > 0.005 ? `<div class="so-micro" style="color:var(--text-muted);">${q(reserved)}${u} on the shelf was bought for ${holder_txt}; request your own so neither order runs short.</div>` : ''}
                      ${request_btn}`;
        } else {
            const draft_mr = (item.draft_mr_documents || []).filter(Boolean)[0];
            const mr = (item.mr_documents || []).filter(Boolean)[0];
            const po = (item.po_documents || []).filter(Boolean)[0];
            const sco = (item.transfer_documents || []).filter(Boolean)[0];
            let line = 'Wait for it to arrive.';
            let btn = '';
            if (item.status === 'MR in Draft' && draft_mr) {
                line = `${doc_link('Material Request', draft_mr)} is still a draft — submit it.`;
                btn = `<button class="so-btn so-btn--primary" style="margin-top:6px;" onclick="so_open_doc('Material Request','${js_str(draft_mr)}')"><i class="fa fa-check"></i> Submit MR</button>`;
            } else if (item.status === 'In Process at Jobber' && sco) {
                line = `Already with the jobber (${doc_link('Subcontracting Order', sco)}).`;
            } else if (po) {
                line = `Ordered on ${doc_link('Purchase Order', po)} — wait for it to arrive.`;
            } else if (mr) {
                line = `Requested on ${doc_link('Material Request', mr)} — waiting for a PO.`;
            }
            status = `${so_pill('dn', 'clock-o', 'Requested')}<div class="so-micro">${line}</div>${btn}`;
        }

        const doc_parts = [];
        if (mr_pending > 0.005) doc_parts.push(`<div class="so-micro"><i class="fa fa-file-text-o text-info"></i> MR ${(item.mr_documents || []).map(m => doc_link('Material Request', m)).join(', ')}: ${q(mr_pending)}${u}</div>`);
        if (mr_draft > 0.005) doc_parts.push(`<div class="so-micro" style="color:var(--so-orange);"><i class="fa fa-clock-o"></i> Draft MR ${(item.draft_mr_documents || []).map(m => doc_link('Material Request', m)).join(', ')}: ${q(mr_draft)}${u}</div>`);
        if (po_pending > 0.005) doc_parts.push(`<div class="so-micro"><i class="fa fa-shopping-cart text-primary"></i> PO ${(item.po_documents || []).map(p => doc_link('Purchase Order', p)).join(', ')}: ${q(po_pending)}${u}</div>`);
        if (jobwork > 0.005) doc_parts.push(`<div class="so-micro" style="color:var(--so-purple);"><i class="fa fa-cogs"></i> At jobber ${(item.transfer_documents || []).map(x => doc_link('Subcontracting Order', x)).join(', ')}: ${q(jobwork)}${u}</div>`);

        const rm_name = item.rm_name && item.rm_name !== item.rm_code ? item.rm_name : '';
        const per_fg = flt(item.rm_qty_per_fg || 0, 3);
        const picked_tip = Object.keys(item.rm_picked_docs || {}).map(pl => `${pl}: ${q(item.rm_picked_docs[pl])}`).join('\n');

        return `
            <tr>
                <td>
                    <a class="so-link" href="/app/item/${encodeURIComponent(item.rm_code)}" target="_blank">${esc(item.rm_code)}</a>
                    ${rm_name ? `<div class="so-micro so-truncate" title="${esc(rm_name)}">${esc(rm_name)}</div>` : ''}
                    <div class="so-micro" style="color:var(--text-muted);" title="BOM: raw material per 1 finished piece">${q(per_fg)}${u} per piece</div>
                </td>
                <td title="${esc(q(rm.fg_shortfall) + ' pieces to make × ' + q(per_fg) + u + ' = ' + q(need) + u + '\nWhole order (' + q(data.required_qty) + ' pieces): ' + q(need_total) + u)}">
                    <span class="so-val" style="font-weight:600;">${q(need)}</span>${u}
                    <div class="so-micro">for ${q(rm.fg_shortfall)} to make</div>
                </td>
                <td title="${esc('For this order = bought for this order + free stock (bought for no order) at VV Puram, less what earlier lines of this order use.' + (picked_tip ? '\n\nPicked for a delivery:\n' + picked_tip : ''))}" style="cursor:help;">
                    <span class="so-val" style="font-weight:600; color:${own + 0.0005 >= need ? 'var(--so-green)' : 'var(--so-red)'};">${q(own)}</span>${u}
                    <div class="so-micro" style="color:var(--text-muted);">bought for this order ${q(own_mark)} · free stock ${q(free_stock)}</div>
                    ${/* one short line each, only when it changes this line's picture; the lists are in the
                         Stock details popup (so_rm_stock_popup) — a line per earlier line / other order took
                         half the screen on a big order */ ''}
                    ${used_earlier > 0.005 && v !== 'none' ? `<div class="so-micro">${q(used_earlier)}${u} kept for ${n_used === 1 ? esc(item.rm_used_by_lines[0].item_code) : `${n_used || 'earlier'} earlier lines`} of this order</div>` : ''}
                    ${reserved > 0.005 && v !== 'none' ? `<div class="so-micro" style="color:var(--text-muted);"><i class="fa fa-info-circle"></i> ${q(reserved)}${u} on the shelf for ${holders.length === 1 ? esc(so_short(holders[0])) : `${holders.length || 'other'} other orders`} — stays with them</div>` : ''}
                    ${picked > 0.005 && v !== 'none' ? `<div class="so-micro" style="color:var(--text-muted);"><i class="fa fa-info-circle"></i> ${q(picked)}${u} picked for a delivery — stays with it</div>` : ''}
                    ${used_earlier > 0.005 || reserved > 0.005 || picked > 0.005
                ? `<a class="so-micro" style="cursor:pointer;" onclick="event.stopPropagation(); so_rm_stock_popup('${js_str(so_rm_detail_key(so_name, pair_key, item))}')"><i class="fa fa-list"></i> Stock details</a>` : ''}
                </td>
                <td>
                    ${on_way > 0.005
                ? `<span class="so-val" style="color:var(--so-blue); font-weight:600;">${q(on_way)}</span>${u}${doc_parts.join('')}`
                : `<span class="so-val so-val--zero">0</span>`}
                </td>
                <td>
                    ${short > 0.005
                ? `<span class="so-val so-val--bad" style="font-weight:700;">${q(short)}</span>${u}`
                : `<span class="so-val" style="color:var(--so-green); font-weight:600;">0</span>`}
                </td>
                <td>${status}</td>
            </tr>`;
    }).join('');

    // One header pill, worst first.
    const views = (rm.rm_items_status || []).map(view_of);
    const n_red = views.filter(v => v === 'short').length;
    const any_req = views.includes('req');
    const all_none = views.length > 0 && views.every(v => v === 'none');
    const header = n_red ? so_pill('blocked', 'times', `${n_red} RM short — Request RM before the Subcontract PO`)
        : any_req ? so_pill('dn', 'clock-o', 'RM requested — waiting')
            : all_none ? so_pill('ready', 'check', 'No raw material needed — finished stock covers it')
                : so_pill('ready', 'check', 'All RM in stock — ready for Subcontract PO');

    const fg_uom = esc(data.stock_uom || 'Pcs');
    const fg_shortfall = flt(rm.fg_shortfall || 0);
    const fg_free = rm.fg_free_stock != null ? flt(rm.fg_free_stock) : flt(data.total_available_stock || 0);
    const fg_to_cover = rm.fg_pending_to_cover != null ? flt(rm.fg_pending_to_cover) : fg_shortfall;
    const title = fg_shortfall <= 0
        ? `Nothing to make — finished stock covers this line`
        : `Raw material to make ${q(fg_shortfall)} ${fg_uom} of ${esc(data.item_code || '')}`;
    const sep = `<span style="color:var(--border-color);">|</span>`;

    return `
        <tr class="so-rm-row">
            <td colspan="10">
                <div class="so-rm">
                    <div class="so-rm__head" style="flex-direction:column; align-items:stretch; gap:8px;">
                        <div style="display:flex; align-items:center; gap:10px; flex-wrap:wrap; justify-content:space-between;">
                            <div style="display:flex; align-items:center; gap:8px; flex-wrap:wrap;">
                                <span class="so-rm__title" style="font-size:13px;"><i class="fa fa-sitemap"></i> ${title}</span>
                                ${header}
                            </div>
                            ${data.bom_no ? `<a class="so-chip so-chip--bom" href="/app/bom/${encodeURIComponent(data.bom_no)}" target="_blank" title="BOM: ${esc(data.bom_no)}"><i class="fa fa-sitemap"></i> ${esc(data.bom_no)}</a>` : ''}
                        </div>
                        <div style="display:flex; align-items:center; gap:10px; flex-wrap:wrap; padding:6px 10px; background:var(--card-bg, #fff); border:1px solid var(--border-color); border-radius:4px; font-size:11px;"
                             title="${esc('To Make = Still to Cover − Free Finished Stock. Still to Cover = Ordered − Delivered − already picked for this line − sent for embroidery from this order.')}">
                            <span>Ordered: <b>${q(data.required_qty)}</b></span>${sep}
                            <span>Delivered: <b>${q(data.delivered_qty)}</b></span>${sep}
                            <span>Still to Cover: <b>${q(fg_to_cover)}</b></span>${sep}
                            <span>Free Finished Stock: <b>${q(fg_free)}</b></span>${sep}
                            <span class="so-chip ${fg_shortfall > 0 ? 'so-chip--warn' : 'so-chip--ok'}" style="font-weight:600;">To Make: ${q(fg_shortfall)} ${fg_uom}</span>
                        </div>
                    </div>
                    <div class="so-scroll">
                    <table style="table-layout:fixed;">
                        <thead><tr>
                            <th style="width:17%;">Raw Material</th>
                            <th style="width:13%;" title="Raw material needed for the pieces still to make (hover a value for the whole-order total).">Needed</th>
                            <th style="width:20%;" title="This order's raw material at VV Puram: what was bought for this order plus free stock (bought for no order). Stock bought for other orders, or picked for a delivery, is listed under it — it stays with them.">In Stock for this Order</th>
                            <th style="width:16%;" title="Already requested or on its way: Material Requests, Purchase Orders, and material already sent to the jobber for this order.">Requested / On the Way</th>
                            <th style="width:11%;" title="Needed − In Stock − Requested. This is what still has to be requested.">To Request</th>
                            <th style="width:23%;">Status &amp; Next Step</th>
                        </tr></thead>
                        <tbody>${rows || '<tr><td colspan="6" class="so-empty">No raw material data.</td></tr>'}</tbody>
                    </table>
                    </div>
                </div>
            </td>
        </tr>`;
}


// ================================================================
//  SECTION 4b: PROCUREMENT TRAIL (MR → PO → Receipt)
//  What was requested, what was ordered and what arrived, for the
//  whole Sales Order rather than one line at a time.
// ================================================================

function generate_procurement_table(frm) {
    const container = frm.fields_dict['custom_material_request_html']?.$wrapper;
    if (!container || !container.length) return;

    inject_so_styles();
    container.html(`
        <div class="so-section">
            <h5 class="so-section__title"><i class="fa fa-shopping-cart"></i> Procurement — Requests, Orders &amp; Receipts</h5>
            <div id="proc-table-body" class="so-empty so-empty--sm"><i class="fa fa-spinner fa-spin"></i> Loading…</div>
        </div>
    `);

    frappe.call({
        method: 'erp_dacsinc_custom.custom_script.get_linked_procurement_docs',
        args: { sales_order_name: frm.doc.name },
        callback: (r) => {
            const $body = container.find('#proc-table-body');
            const data = r.message || {};
            const mrs = data.material_requests || [];
            const pos = data.purchase_orders || [];
            const prs = data.purchase_receipts || [];

            if (!mrs.length && !pos.length && !prs.length) {
                $body.attr('class', 'so-empty so-empty--sm')
                    .html('Nothing has been requested or ordered against this Sales Order yet.');
                return;
            }

            // ── Material Requests ─────────────────────────────────
            const mr_rows = mrs.map(m => {
                const pending = flt(m.qty) - flt(m.ordered_qty);
                return `
                <tr>
                    <td>${link_id_name('Material Request', m.name)}</td>
                    <td><span class="so-micro">${esc(m.material_request_type || '')}</span></td>
                    <td class="so-meta">${fmt_date(m.transaction_date)}</td>
                    <td class="so-meta">${fmt_date(m.schedule_date)}</td>
                    <td>${so_qty(flt(m.qty))}<div class="so-micro">${flt(m.item_count)} item${flt(m.item_count) === 1 ? '' : 's'}</div></td>
                    <td>${so_qty(flt(m.ordered_qty), flt(m.ordered_qty) > 0 ? 'info' : null)}</td>
                    <td>${so_qty(Math.max(0, pending), pending > 0 ? 'warn' : null)}</td>
                    <td>
                        ${so_doc_status(m.status)}
                        ${pending > 0 ? `<div style="margin-top:4px;">${so_cmd_btn(`so_make_po_from_mr('${js_str(m.name)}')`, 'shopping-cart', 'Order', true)}</div>` : ''}
                    </td>
                </tr>`;
            }).join('');

            // ── Purchase Orders ───────────────────────────────────
            const po_rows = pos.map(p => `
                <tr>
                    <td>
                        ${link_id_name('Purchase Order', p.name)}
                        ${flt(p.is_subcontracted) === 1 ? `<div style="margin-top:3px;"><span class="so-chip so-chip--sc">Subcontract</span></div>` : ''}
                    </td>
                    <td>${link_name_id('Supplier', p.supplier, p.supplier_name)}</td>
                    <td class="so-meta">${fmt_date(p.transaction_date)}</td>
                    <td class="so-meta">${fmt_date(p.schedule_date)}</td>
                    <td>${so_qty(flt(p.qty))}</td>
                    <td>
                        ${so_qty(flt(p.received_qty), flt(p.received_qty) > 0 ? 'pos' : null)}
                        <div class="so-micro">${flt(p.per_received || 0).toFixed(0)}%</div>
                    </td>
                    <td>${so_format_currency(p.amount, p.currency)}</td>
                    <td>${so_doc_status(p.status)}</td>
                </tr>`).join('');

            // ── Receipts ──────────────────────────────────────────
            const pr_rows = prs.map(p => `
                <tr>
                    <td>
                        ${link_id_name(p.doctype, p.name)}
                        ${flt(p.is_subcontracted) === 1 ? `<div style="margin-top:3px;"><span class="so-chip so-chip--sc">Subcontract</span></div>` : ''}
                    </td>
                    <td>${link_name_id('Supplier', p.supplier, p.supplier_name)}</td>
                    <td class="so-meta">${fmt_date(p.posting_date)}</td>
                    <td>${so_qty(flt(p.qty), flt(p.qty) > 0 ? 'pos' : null)}
                        <div class="so-micro">${flt(p.item_count)} item${flt(p.item_count) === 1 ? '' : 's'}</div></td>
                    <td>${so_format_currency(p.amount, p.currency)}</td>
                    <td>${so_doc_status(p.status)}</td>
                </tr>`).join('');

            const total_requested = mrs.reduce((s, m) => s + flt(m.qty), 0);
            const total_ordered = pos.reduce((s, p) => s + flt(p.qty), 0);
            const total_received = prs.reduce((s, p) => s + flt(p.qty), 0);

            $body.attr('class', 'so-card so-card--padded').html(
                so_stats([
                    { label: 'Requested', value: total_requested, tone: total_requested ? 'info' : null },
                    { label: 'Ordered', value: total_ordered, tone: total_ordered ? 'warn' : null },
                    { label: 'Received', value: total_received, tone: total_received ? 'pos' : null },
                    { label: 'Documents', value: mrs.length + pos.length + prs.length }
                ])
                + so_section('Material Requests', `
                    <table class="so-table">
                        <thead><tr><th>Material Request</th><th>Type</th><th>Date</th><th>Needed by</th><th>Requested</th><th>Ordered</th><th>Not ordered</th><th>Status</th></tr></thead>
                        <tbody>${mr_rows}</tbody>
                    </table>`, mr_rows)
                + so_section('Purchase Orders', `
                    <table class="so-table">
                        <thead><tr><th>Purchase Order</th><th>Supplier</th><th>Date</th><th>Expected</th><th>Ordered</th><th>Received</th><th>Amount</th><th>Status</th></tr></thead>
                        <tbody>${po_rows}</tbody>
                    </table>`, po_rows)
                + so_section('Receipts', `
                    <table class="so-table">
                        <thead><tr><th>Receipt</th><th>Supplier</th><th>Date</th><th>Received</th><th>Amount</th><th>Status</th></tr></thead>
                        <tbody>${pr_rows}</tbody>
                    </table>`, pr_rows)
            );
        }
    });
}


// ================================================================
//  SECTION 5: DELIVERY NOTE TABLE
// ================================================================

function generate_delivery_note_table(frm) {
    const container = frm.fields_dict['custom_delivery_note_html']?.$wrapper;
    if (!container || !container.length) return;

    inject_so_styles();
    container.html(`
        <div class="so-section">
            <h5 class="so-section__title"><i class="fa fa-truck"></i> Related Delivery Notes</h5>
            <div id="dn-table-body" class="so-empty so-empty--sm"><i class="fa fa-spinner fa-spin"></i> Loading…</div>
        </div>
    `);

    frappe.call({
        method: 'erp_dacsinc_custom.custom_script.get_linked_delivery_notes',
        args: { sales_order_name: frm.doc.name },
        callback: (r) => {
            const $body = container.find('#dn-table-body');
            const rows = r.message || [];
            if (!rows.length) {
                const msg = frm.doc.skip_delivery_note ? 'Delivery Note Skipped (Direct Billing).' : 'No Delivery Notes yet.';
                $body.attr('class', 'so-empty so-empty--sm').html(msg);
                return;
            }
            const total_value = rows.reduce((s, dn) => s + flt(dn.grand_total), 0);
            const rows_html = rows.map(dn => `
                <tr>
                    <td>${link_id_name('Delivery Note', dn.name)}</td>
                    <td>${link_name_id('Customer', dn.customer, dn.customer_name)}</td>
                    <td class="so-meta">${fmt_date(dn.posting_date)}</td>
                    <td>
                        ${so_doc_status(dn.status)}
                        ${dn.lr_no ? `<div class="so-micro">LR ${esc(dn.lr_no)}</div>` : ''}
                    </td>
                    <td>
                        <span class="so-val">${so_format_currency(dn.grand_total, dn.currency)}</span>
                        <div class="so-micro">${flt(dn.per_billed || 0).toFixed(0)}% billed</div>
                    </td>
                </tr>`).join('');
            $body.attr('class', 'so-card').html(`
                <div class="so-scroll"><table class="so-table">
                    <thead><tr>
                        <th>Delivery Note</th><th>Customer</th><th>Date</th><th>Status</th><th>Total</th>
                    </tr></thead>
                    <tbody>${rows_html}</tbody>
                    <tfoot><tr>
                        <td colspan="4" class="so-num">${rows.length} delivery note${rows.length === 1 ? '' : 's'}</td>
                        <td>${so_format_currency(total_value, rows[0].currency)}</td>
                    </tr></tfoot>
                </table></div>`);
        }
    });
}


// ================================================================
//  SECTION 6: SALES INVOICE TABLE
// ================================================================

function generate_sales_invoice_table(frm) {
    const container = frm.fields_dict['custom_sales_invoice_html']?.$wrapper;
    if (!container || !container.length) return;

    inject_so_styles();
    container.html(`
        <div class="so-section">
            <h5 class="so-section__title"><i class="fa fa-file-text-o"></i> Related Sales Invoices</h5>
            <div id="si-table-body" class="so-empty so-empty--sm"><i class="fa fa-spinner fa-spin"></i> Loading…</div>
        </div>
    `);

    frappe.call({
        method: 'erp_dacsinc_custom.custom_script.get_linked_sales_invoices',
        args: { sales_order_name: frm.doc.name },
        callback: (r) => {
            const $body = container.find('#si-table-body');
            const rows = r.message || [];
            if (!rows.length) {
                $body.attr('class', 'so-empty so-empty--sm').html('No Sales Invoices yet.');
                return;
            }
            // No Sales Invoice access (e.g. Merchandiser User): the server sends no amounts —
            // number, customer, date and status only (invoice_money.py).
            const no_money = rows[0].grand_total === undefined;
            if (no_money) {
                $body.attr('class', 'so-card').html(`
                    <div class="so-scroll"><table class="so-table">
                        <thead><tr><th>Invoice</th><th>Customer</th><th>Date</th><th>Status</th></tr></thead>
                        <tbody>${rows.map(si => `
                            <tr>
                                <td>${link_id_name('Sales Invoice', si.name)}</td>
                                <td>${link_name_id('Customer', si.customer, si.customer_name)}</td>
                                <td class="so-meta">${fmt_date(si.posting_date)}</td>
                                <td>${so_doc_status(si.status)}</td>
                            </tr>`).join('')}</tbody>
                        <tfoot><tr><td colspan="4" class="so-num">${rows.length} invoice${rows.length === 1 ? '' : 's'}</td></tr></tfoot>
                    </table></div>`);
                return;
            }
            const total_value = rows.reduce((s, si) => s + flt(si.grand_total), 0);
            const total_outstanding = rows.reduce((s, si) => s + flt(si.outstanding_amount), 0);
            const rows_html = rows.map(si => `
                <tr>
                    <td>${link_id_name('Sales Invoice', si.name)}</td>
                    <td>${link_name_id('Customer', si.customer, si.customer_name)}</td>
                    <td class="so-meta">
                        ${fmt_date(si.posting_date)}
                        ${si.due_date ? `<div class="so-micro">due ${fmt_date(si.due_date)}</div>` : ''}
                    </td>
                    <td>${so_doc_status(si.status)}</td>
                    <td>
                        <span class="so-val">${so_format_currency(si.grand_total, si.currency)}</span>
                        ${flt(si.outstanding_amount) > 0
                    ? `<div class="so-micro" style="color:var(--red-600);">${so_format_currency(si.outstanding_amount, si.currency)} due</div>`
                    : `<div class="so-micro" style="color:var(--green-600);">paid</div>`}
                    </td>
                </tr>`).join('');
            $body.attr('class', 'so-card').html(`
                <div class="so-scroll"><table class="so-table">
                    <thead><tr>
                        <th>Invoice</th><th>Customer</th><th>Date</th><th>Status</th><th>Total</th>
                    </tr></thead>
                    <tbody>${rows_html}</tbody>
                    <tfoot><tr>
                        <td colspan="4" class="so-num">
                            ${rows.length} invoice${rows.length === 1 ? '' : 's'}${total_outstanding > 0 ? ` · ${so_format_currency(total_outstanding, rows[0].currency)} outstanding` : ''}
                        </td>
                        <td>${so_format_currency(total_value, rows[0].currency)}</td>
                    </tr></tfoot>
                </table></div>`);
        }
    });
}


// ================================================================
//  SECTION 7: PICKLIST ACTIONS
// ================================================================

/**
 * Create a Pick List for a single item line on a Sales Order.
 * Called from inline onclick buttons in the stock table.
 */
function create_pick_list_for_item(item_code, qty, so_name, customer, warehouse, so_item_name, uom) {
    // Asks how many to pick: the full ready qty by default, less for a part pick, never more.
    const max_qty = flt(qty);
    const party = customer ? ` (${esc((cur_frm && cur_frm.doc && cur_frm.doc.customer_name) || customer)})` : '';
    const d = new frappe.ui.Dialog({
        title: __('Create Pick List'),
        fields: [
            {
                fieldtype: 'HTML', fieldname: 'info',
                options: `<div style="margin-bottom:8px;"><b>${esc(item_code)}</b> ${__('against')} <b>${esc(so_name)}</b>${party}`
                    + (warehouse ? `<div class="text-muted small">${__('Warehouse')}: ${esc(warehouse)}</div>` : '')
                    + `<div class="text-muted small">${__('Ready to pick')}: <b>${max_qty} ${esc(uom || '')}</b></div></div>`,
            },
            {
                fieldtype: 'Float', fieldname: 'qty', label: __('Qty to pick') + (uom ? ` (${uom})` : ''),
                reqd: 1, default: max_qty,
                description: __('Up to {0}. A draft Pick List is made without leaving the page.', [max_qty]),
            },
        ],
        primary_action_label: __('Create Pick List'),
        primary_action(values) {
            const q = flt(values.qty);
            if (q <= 0) {
                frappe.msgprint(__('Enter a qty more than 0.'));
                return;
            }
            if (q > max_qty) {
                frappe.msgprint(__('You can pick at most {0} {1}.', [max_qty, uom || '']));
                return;
            }
            d.hide();
            so_open_pick_list_draft(so_name, [{
                sales_order_item: so_item_name,
                item_code: item_code,
                qty: q
            }]);
        },
    });
    d.show();
    setTimeout(() => d.fields_dict.qty.$input && d.fields_dict.qty.$input.select(), 300);
}

/**
 * Release stock held by Pick Lists that never closed.
 * When a Delivery Note is raised straight off a Sales Order, the Pick List keeps
 * per_delivered = 0 and status "Open" — and ERPNext goes on reserving its quantity,
 * which blocks every later pick of that item. This recomputes the delivery status
 * from the Delivery Notes and closes the ones that are finished.
 */
function so_fix_stale_pick_lists(item_code) {
    const d = get_cached_stock_row(item_code + '||');
    const blockers = (d && d.stale_blockers) || [];

    if (!blockers.length) {
        frappe.msgprint(__('No stale Pick Lists found for this item.'));
        return;
    }

    const list = blockers.map(b =>
        `<li><b>${esc(b.pick_list)}</b> — holding ${flt(b.held_qty)} for `
        + `${esc(b.sales_order || '')} (already delivered ${flt(b.so_delivered)}/${flt(b.qty)})${so_pl_people_html(b)}</li>`
    ).join('');

    frappe.confirm(
        __('Close these Pick Lists and release the stock they are holding?')
        + `<ul style="margin-top:8px;font-size:12px;">${list}</ul>`
        + `<small class="text-muted">${__('Their delivery status is recalculated from the Delivery Notes. Nothing is cancelled and no stock moves.')}</small>`,
        () => {
            frappe.call({
                method: 'erp_dacsinc_custom.custom_script.reconcile_pick_lists',
                args: { pick_lists: blockers.map(b => b.pick_list) },
                freeze: true,
                freeze_message: __('Releasing reserved stock…'),
                callback: (r) => {
                    if (!r.message) return;
                    frappe.show_alert({
                        message: r.message.message,
                        indicator: (r.message.updated || []).length ? 'green' : 'orange'
                    }, 6);
                    if (typeof cur_frm !== 'undefined' && cur_frm) {
                        generate_stock_overview_table(cur_frm);
                    }
                }
            });
        }
    );
}

/**
 * Build a Pick List for the given Sales Order lines and open it UNSAVED.
 * ERPNext's mapper returns a draft document rather than inserting one, so it has
 * to be synced into the client cache before routing — setting a route straight to
 * the returned name lands on a document that does not exist yet.
 */
function so_open_pick_list_draft(so_name, line_items) {
    frappe.call({
        method: 'erp_dacsinc_custom.custom_script.create_pick_list_for_items',
        args: { sales_order: so_name, items: line_items || [] },
        freeze: true,
        freeze_message: __('Building Pick List…'),
        callback: (r) => {
            if (!r.message) return;   // server threw; Frappe has shown the reason

            if (r.message.created) {
                const links = r.message.created.map(n => `<a href="/app/pick-list/${encodeURIComponent(n)}" target="_blank"><b>${esc(n)}</b></a>`).join(', ');
                frappe.show_alert({
                    message: __('Pick List(s) created (Draft): {0}', [links]),
                    indicator: 'green'
                }, 7);
                if (typeof cur_frm !== 'undefined' && cur_frm) {
                    generate_stock_overview_table(cur_frm);
                }
                return;
            }

            frappe.model.sync(r.message);
            // Unsaved draft — only exists in this tab's client-side cache, so a
            // new browser tab has nothing to fetch and would render blank.
            frappe.set_route('Form', r.message.doctype, r.message.name);
            frappe.show_alert({
                message: __('Check the quantities, then save and submit.'),
                indicator: 'blue'
            }, 7);
        }
    });
}

/**
 * Next Action commands.
 * The functions below this one open an *unsaved* mapped draft so the user
 * reviews before committing — nothing is written to the database by clicking.
 * so_open_doc is the exception: it opens an ALREADY-EXISTING document by
 * name (a draft/submitted Pick List, an open Material Request), so — like
 * every other document reference in this widget (link_id_name, link_name_id)
 * — it opens in a new tab rather than navigating away from the Sales Order.
 */
function so_open_doc(doctype, name) {
    if (!name) return;
    window.open(frappe.utils.get_form_link(doctype, name), '_blank');
}

// Maps the requested doc (nothing saved yet), then shows exactly what it
// contains — item, qty, warehouse — before opening it, so "Create X?" is
// never just a bare text guess at what's about to happen. Cancelling
// discards the mapped draft having changed nothing.
function so_open_mapped_doc(opts) {
    return frappe.call({
        type: "POST",
        method: "frappe.model.mapper.make_mapped_doc",
        args: {
            method: opts.method,
            source_name: opts.source_name,
            selected_children: opts.selected_children || null,
            args: opts.args || null
        },
        freeze: true,
        freeze_message: opts.freeze_message || __("Mapping Document..."),
        callback: function (r) {
            if (r.exc || !r.message) return;
            // frappe.model.sync returns an ARRAY of every doc it synced into
            // the client-side cache (the mapped doc plus any children) — the
            // mapped doc itself is always the first one.
            const doc = frappe.model.sync(r.message)[0];
            if (opts.after_map) opts.after_map(doc);
            so_show_mapped_doc_preview(doc, opts);
        }
    });
}

// A draft made from the same source lines already exists (draft_guard.py):
// say so and offer it, instead of opening a new draft that can't be saved.
function so_show_mapped_doc_preview(doc, opts) {
    frappe.call({
        method: 'erp_dacsinc_custom.draft_guard.find_existing_drafts',
        args: { doc: doc },
        callback: (r) => {
            const found = r && r.message;
            if (!found) {
                so_show_mapped_doc_preview_now(doc, opts);
                return;
            }
            const d = new frappe.ui.Dialog({
                title: __('Draft already exists'),
                fields: [{ fieldtype: 'HTML', fieldname: 'msg' }],
                primary_action_label: found.drafts.length === 1 ? __('Open Draft') : __('Close'),
                primary_action: () => {
                    d.hide();
                    if (found.drafts.length === 1) frappe.set_route('Form', doc.doctype, found.drafts[0]);
                }
            });
            d.fields_dict.msg.$wrapper.html(`<div style="padding:4px 2px">${found.message}</div>`);
            d.show();
        }
    });
}

function so_show_mapped_doc_preview_now(doc, opts) {
    inject_so_styles();
    opts = opts || {};
    const items = doc.items || [];
    if (!items.length) {
        frappe.msgprint(__('Nothing to create — every line is already fully processed.'));
        return;
    }
    // Which source document each mapped line actually came from. Warehouse
    // used to sit in this column and told the reader nothing they needed at
    // this point — "which Delivery Note am I invoicing?" is the real
    // question when a Sales Invoice is being raised from one or more DNs,
    // and a bare item list can't answer it.
    // Precedence matters: a Purchase Order mapped FROM a Material Request
    // carries BOTH material_request and sales_order on every row, and the
    // document actually being created from — the one this dialog's links must
    // lead back to — is the Material Request. Ordering sales_order first sent
    // "Review Purchase Order — from Material Request" to the Sales Order
    // instead, so the MR it was raised from appeared nowhere.
    const source_field = items.some(it => it.material_request) ? 'material_request'
        : items.some(it => it.delivery_note) ? 'delivery_note'
            : items.some(it => it.purchase_receipt) ? 'purchase_receipt'
                : items.some(it => it.sales_order) ? 'sales_order'
                    : null;
    const SOURCE_DOCTYPE = {
        material_request: 'Material Request',
        delivery_note: 'Delivery Note',
        purchase_receipt: 'Purchase Receipt',
        sales_order: 'Sales Order',
    };
    const source_doctype = SOURCE_DOCTYPE[source_field] || null;
    const source_names = source_field
        ? [...new Set(items.map(it => it[source_field]).filter(Boolean))]
        : [];

    // Who the line is ultimately for. Shown whenever the rows carry a Sales
    // Order that ISN'T already the source column — on a PO raised from an MR
    // the source is the MR, and without this the customer the whole order
    // exists to serve appeared nowhere in the review.
    const show_customer = source_field !== 'sales_order' && items.some(it => it.sales_order);
    const customer_so_names = show_customer
        ? [...new Set(items.map(it => it.sales_order).filter(Boolean))]
        : [];

    // Choosing lines. With more than one line every row gets a tick box, grouped
    // by Sales Order (one box per order ticks its lines) under a "select all" box —
    // an MR often serves several orders and the user may order for some only.
    // opts.focus_so (the order the action was started from): only its lines start
    // ticked, the rest are shown for a deliberate choice.
    const selectable = items.length > 1;
    const so_of = it => it.sales_order || '';
    const grouped = selectable && items.some(it => it.sales_order) && new Set(items.map(so_of)).size > 1;
    const focus = opts.focus_so && items.some(it => it.sales_order === opts.focus_so) ? opts.focus_so : null;
    // opts.focus_line (pair key of the row clicked): that line first, highlighted and the only one ticked.
    const line_key = String(opts.focus_line || '').split('||');
    const is_clicked = it => !!opts.focus_line && it.item_code === line_key[0] && (!line_key[2] || it.sales_order_item === line_key[2]);
    const clicked = items.some(is_clicked);
    const checked = items.map(it => clicked ? is_clicked(it) : (!focus || it.sales_order === focus));
    const order = items.map((it, i) => i);
    if (clicked) order.sort((a, b) => is_clicked(items[b]) - is_clicked(items[a]) || a - b);
    // The order the action started from first, then the others by order number.
    const rank = i => (focus && so_of(items[i]) === focus ? '0' : '1') + so_of(items[i]);
    if (grouped) order.sort((a, b) => rank(a).localeCompare(rank(b)) || a - b);
    const ncols = 2 + (source_field ? 1 : 0) + (show_customer ? 1 : 0) + (selectable ? 1 : 0);
    const uom_of = it => it.uom || it.stock_uom || '';
    const qty_text = (list) => {
        const by = {};
        list.forEach(it => { by[uom_of(it)] = (by[uom_of(it)] || 0) + flt(it.qty); });
        return Object.keys(by).map(u => `${flt(by[u], 2)} ${esc(u)}`).join(' + ');
    };

    let last_so = null;
    const rows = order.map(i => {
        const it = items[i];
        const src = source_field ? (it[source_field] || '') : '';
        let head = '';
        if (grouped && so_of(it) !== last_so) {
            last_so = so_of(it);
            const lines = items.filter(x => so_of(x) === last_so);
            head = `<tr class="dp-grp-row"><td colspan="${ncols}">
                <label class="dp-grp-label"><input type="checkbox" class="dp-grp" data-grp="${esc(last_so)}">
                <b>${last_so ? esc(last_so) : __('No Sales Order')}</b>
                ${last_so ? `<span class="dp-grp-cust" data-so="${esc(last_so)}"></span>` : ''}
                <span class="text-muted">· ${lines.length} ${lines.length === 1 ? __('line') : __('lines')} · ${qty_text(lines)}</span>
                ${last_so && last_so === focus ? `<span class="dp-grp-tag">${__('this order')}</span>` : ''}
                </label></td></tr>`;
        }
        return head + `
        <tr class="dp-line-row${clicked && is_clicked(it) ? ' so-clicked-row' : ''}" data-i="${i}">
            ${selectable ? `<td class="dp-chk"><input type="checkbox" class="dp-line" data-i="${i}"></td>` : ''}
            <td>${esc(it.item_code || '')}${it.item_name && it.item_name !== it.item_code
                ? `<div class="doc-preview-item-name">${esc(it.item_name)}</div>` : ''}</td>
            <td class="text-right">${flt(it.qty, 2)} ${esc(uom_of(it))}</td>
            ${source_field ? `<td class="doc-preview-src" data-src="${esc(src)}">${src
                ? `<a class="so-link" href="/app/${doctype_route(source_doctype)}/${encodeURIComponent(src)}"
                       target="_blank">${esc(src)}</a>
                   <div class="doc-preview-src__meta"><i class="fa fa-spinner fa-spin"></i></div>`
                : em_dash()}</td>` : ''}
            ${show_customer ? `<td class="doc-preview-cust" data-so="${esc(it.sales_order || '')}">${it.sales_order
                ? `<div class="doc-preview-cust__name"><i class="fa fa-spinner fa-spin"></i></div>
                   <a class="so-link" href="/app/sales-order/${encodeURIComponent(it.sales_order)}"
                      target="_blank" style="font-size:11px;">${esc(it.sales_order)}</a>
                   <div class="doc-preview-cust__due"></div>`
                : em_dash()}</td>` : ''}
        </tr>`;
    }).join('');

    const confirm_label = opts.confirm_label || __('Create');
    const dialog = new frappe.ui.Dialog({
        title: opts.preview_title || __('Review before creating'),
        size: (show_customer || source_field) ? 'large' : undefined,
        fields: [{ fieldtype: 'HTML', fieldname: 'preview' }],
        primary_action_label: confirm_label,
        primary_action: () => {
            const keep = items.filter((it, i) => checked[i]);
            if (!keep.length) {
                frappe.show_alert({ message: __('Tick at least one line.'), indicator: 'orange' });
                return;
            }
            if (keep.length < items.length) {
                keep.forEach((r, ix) => { r.idx = ix + 1; });
                doc.items = keep;
            }
            dialog.hide();
            // The mapped doc is unsaved — it exists only in THIS tab's
            // client-side cache, which a new browser tab has no access to
            // (and there's nothing to fetch from the server for a doc that
            // was never inserted), so opening it in a new tab rendered a
            // blank form. Navigating in the same tab (frappe.set_route,
            // same as every other "Create mapped doc" action across
            // Frappe/ERPNext) is what actually opens it pre-filled.
            frappe.set_route('Form', doc.doctype, doc.name);
        },
        secondary_action_label: __('Cancel'),
        secondary_action: () => dialog.hide()
    });
    dialog.fields_dict.preview.$wrapper.html(`
        <style>
            .dp-sel-bar { display:flex; flex-wrap:wrap; gap:6px 14px; align-items:center; margin-bottom:8px; font-size:12.5px; }
            .dp-sel-bar b { font-weight:600; }
            .dp-sel-hint { color: var(--text-muted); font-size:12px; }
            .doc-preview-table td.dp-chk, .doc-preview-table th.dp-chk { width:30px; padding-right:0; }
            .dp-grp-row td { background: var(--subtle-fg); font-size:12.5px; padding-top:6px !important; padding-bottom:6px !important; }
            .dp-grp-label { margin:0; cursor:pointer; font-weight:normal; display:flex; flex-wrap:wrap; gap:6px; align-items:center; }
            .dp-grp-tag { background: var(--blue-100, #dbeafe); color: var(--blue-700, #1d4ed8); border-radius:8px; padding:0 7px; font-size:11px; }
            .dp-line-row.dp-off td { opacity:.45; }
            .doc-preview-cust__due { font-size:11px; }
        </style>
        ${selectable ? `<div class="dp-sel-bar"><span class="dp-sel-count"></span>
            <span class="dp-sel-hint">${focus
                ? __('Only the lines for {0} are ticked. Tick other orders to add them to the same {1}.', [esc(focus), __(doc.doctype)])
                : __('Untick the lines you don\'t want on this {0}.', [__(doc.doctype)])}</span></div>` : ''}
        <div class="doc-preview-wrap"><table class="doc-preview-table">
            <thead><tr>
                ${selectable ? `<th class="dp-chk"><input type="checkbox" class="dp-all" title="${__('Select all')}"></th>` : ''}
                <th>${__('Item')}</th><th class="text-right">${__('Qty')}</th>${source_field ? `<th>${__(source_doctype)}</th>` : ''}${show_customer ? `<th>${__('Customer')}</th>` : ''}
            </tr></thead>
            <tbody>${rows}</tbody>
            <tfoot class="dp-tfoot"></tfoot>
        </table></div>
        ${source_names.length ? `<div id="so-preview-source-note" class="doc-preview-note"></div>` : ''}
        <p class="doc-preview-hint">${__('This opens as a draft, not yet saved — you can still review or edit it before submitting.')
        }</p>`);
    dialog.show();

    const $w = dialog.fields_dict.preview.$wrapper;
    const refresh_selection = () => {
        const sel = items.filter((it, i) => checked[i]);
        $w.find('.dp-line').each((ix, el) => {
            const i = +$(el).data('i');
            el.checked = checked[i];
            $(el).closest('tr').toggleClass('dp-off', !checked[i]);
        });
        $w.find('.dp-grp').each((ix, el) => {
            const g = String($(el).data('grp') || '');
            const idx = items.map((it, i) => i).filter(i => so_of(items[i]) === g);
            const n = idx.filter(i => checked[i]).length;
            el.checked = n === idx.length;
            el.indeterminate = n > 0 && n < idx.length;
        });
        const all = $w.find('.dp-all')[0];
        if (all) {
            all.checked = sel.length === items.length;
            all.indeterminate = sel.length > 0 && sel.length < items.length;
        }
        const sos = new Set(sel.map(so_of).filter(Boolean));
        $w.find('.dp-sel-count').html(sel.length
            ? __('Selected: <b>{0}</b> of {1} lines', [sel.length, items.length])
            + (sos.size ? ` · <b>${sos.size}</b> ${sos.size === 1 ? __('Sales Order') : __('Sales Orders')}` : '')
            + ` · <b>${qty_text(sel)}</b>`
            : `<span style="color:var(--red-600,#dc2626)">${__('Nothing selected')}</span>`);
        $w.find('.dp-tfoot').html(`<tr>
            ${selectable ? '<td></td>' : ''}
            <td>${__('Total')} · ${sel.length} ${sel.length === 1 ? __('line') : __('lines')}</td>
            <td class="text-right">${sel.length ? qty_text(sel) : '0'}</td>
            ${source_field ? '<td></td>' : ''}
            ${show_customer ? '<td></td>' : ''}
        </tr>`);
        dialog.set_primary_action(selectable && sel.length < items.length
            ? `${confirm_label} (${sel.length} ${sel.length === 1 ? __('line') : __('lines')})` : confirm_label);
        dialog.get_primary_btn().prop('disabled', !sel.length);
        // Spell out what this document is actually doing relative to what was
        // already raised — "a Material Request already exists, this orders part
        // of it" — for the lines actually ticked.
        if (source_names.length) {
            const srcs = [...new Set(sel.map(it => it[source_field]).filter(Boolean))];
            const note = !sel.length ? __('Nothing selected.')
                : (source_doctype === 'Material Request')
                    ? __('{0} was already raised for this — this {1} orders {2} of what is still to order against it.',
                        [srcs.join(', '), __(doc.doctype), qty_text(sel)])
                    : __('Creating this {0} from {1}.', [__(doc.doctype), srcs.join(', ')]);
            $w.find('#so-preview-source-note').html(`<i class="fa fa-info-circle"></i> ${note}`);
        }
    };
    $w.on('change', '.dp-line', (e) => { checked[+$(e.currentTarget).data('i')] = e.currentTarget.checked; refresh_selection(); });
    $w.on('change', '.dp-grp', (e) => {
        const g = String($(e.currentTarget).data('grp') || '');
        items.forEach((it, i) => { if (so_of(it) === g) checked[i] = e.currentTarget.checked; });
        refresh_selection();
    });
    $w.on('change', '.dp-all', (e) => { items.forEach((it, i) => { checked[i] = e.currentTarget.checked; }); refresh_selection(); });
    refresh_selection();

    // The source documents' own dates/status aren't on the mapped doc — it
    // only carries their names — so they're fetched after the dialog is
    // already up rather than delaying it behind a round trip.
    if (source_names.length) {
        so_render_preview_sources(dialog, source_doctype, source_names);
    }
    if (customer_so_names.length) {
        so_render_preview_customers(dialog, customer_so_names);
    }
}

// Fills each source-document cell in the preview table with that document's
// own date and status. The mapped doc only carries the source NAMES, so the
// rest is fetched after the dialog is already open and dropped straight into
// the row it belongs to — no separate summary block above the table repeating
// what the column already says.
function so_render_preview_sources(dialog, doctype, names) {
    const $wrap = dialog.fields_dict.preview.$wrapper;

    // Field names differ per doctype and Frappe rejects the whole query with
    // "Field not permitted in query" for one that doesn't exist — a Material
    // Request is dated transaction_date (not posting_date) and has no
    // grand_total/currency at all, which broke this dialog outright the first
    // time a Purchase Order was previewed from one.
    const DATE_FIELD = {
        'Material Request': 'transaction_date',
        'Sales Order': 'transaction_date',
        'Delivery Note': 'posting_date',
        'Purchase Receipt': 'posting_date',
    };
    const HAS_TOTAL = {
        'Material Request': false,
        'Sales Order': true,
        'Delivery Note': true,
        'Purchase Receipt': true,
    };
    const date_field = DATE_FIELD[doctype] || 'posting_date';
    const has_total = HAS_TOTAL[doctype] !== false;
    const fields = ['name', date_field, 'status'].concat(has_total ? ['grand_total', 'currency'] : []);

    const fill = (name, html) => {
        $wrap.find('.doc-preview-src').filter((i, el) => $(el).data('src') === name)
            .find('.doc-preview-src__meta').html(html);
    };

    frappe.db.get_list(doctype, {
        filters: { name: ['in', names] },
        fields: fields,
        limit: names.length,
    }).then(docs => {
        const by_name = {};
        (docs || []).forEach(x => { by_name[x.name] = x; });
        // Every referenced name gets resolved one way or another — a source
        // the read couldn't return (permissions, or just deleted) still shows
        // its id, since silently blanking it would misrepresent what this
        // document covers.
        names.forEach(nm => {
            const x = by_name[nm];
            if (!x) return fill(nm, '');
            const bits = [];
            if (x[date_field]) bits.push(fmt_date(x[date_field]));
            if (x.status) bits.push(esc(x.status));
            if (x.grand_total != null) {
                // Plain string, not frappe.format's Currency HTML block —
                // see .doc-preview-src__meta in the stylesheet.
                const amt = (typeof format_currency === 'function')
                    ? format_currency(x.grand_total, x.currency)
                    : flt(x.grand_total, 2);
                bits.push(esc(amt));
            }
            fill(nm, bits.join('<span class="doc-preview-src__sep">·</span>'));
        });
    }).catch(() => {
        names.forEach(nm => fill(nm, ''));
    });
}

// Fills the Customer column with each row's Sales Order customer — the name,
// not just the code, since the code alone answers nothing at review time.
function so_render_preview_customers(dialog, so_names) {
    const $wrap = dialog.fields_dict.preview.$wrapper;
    const fill = (so, html) => {
        $wrap.find('.doc-preview-cust').filter((idx, el) => $(el).data('so') === so)
            .find('.doc-preview-cust__name').html(html);
    };

    frappe.db.get_list('Sales Order', {
        filters: { name: ['in', so_names] },
        fields: ['name', 'customer', 'customer_name', 'delivery_date', 'per_delivered', 'status'],
        limit: so_names.length,
    }).then(docs => {
        const by_name = {};
        (docs || []).forEach(x => { by_name[x.name] = x; });
        so_names.forEach(nm => {
            const x = by_name[nm];
            if (!x) return fill(nm, em_dash());
            fill(nm, `<a class="so-link" href="/app/customer/${encodeURIComponent(x.customer)}"
                         target="_blank">${esc(x.customer_name || x.customer)}</a>`);
            // When the order is due helps decide which lines to order first.
            const late = x.delivery_date && x.delivery_date < frappe.datetime.get_today() && flt(x.per_delivered) < 100;
            const due = x.delivery_date ? `<span style="color:${late ? 'var(--red-600,#dc2626)' : 'var(--text-muted)'}">${__('Due {0}', [moment(x.delivery_date).format('DD-MMM')])}${late ? ' · ' + __('overdue') : ''}</span>` : '';
            $wrap.find('.doc-preview-cust').filter((idx, el) => $(el).data('so') === nm).find('.doc-preview-cust__due').html(due);
            $wrap.find('.dp-grp-cust').filter((idx, el) => $(el).data('so') === nm)
                .html(`· ${esc(x.customer_name || x.customer)}${due ? ' · ' + due : ''}`);
        });
    }).catch(() => {
        so_names.forEach(nm => fill(nm, em_dash()));
    });
}

/**
 * "Which documents do you want to build this from?" — one shared picker for
 * every create-from-source action on this widget, so choosing Pick Lists for
 * a Delivery Note and choosing Delivery Notes for a Sales Invoice look and
 * behave the same way instead of each action inventing its own.
 *
 * opts:
 *   doctype       source doctype (Pick List / Delivery Note)
 *   names         source names to offer
 *   multi         true = checkboxes (build from several at once),
 *                 false = radios (the mapper only takes one)
 *   qty_by_name   optional {name: qty} shown as the row's pending/qty figure
 *   title/hint/confirm_label
 *   on_confirm(selected_names)
 *
 * A single option still opens the picker rather than silently auto-choosing:
 * seeing WHICH document is about to be used is the point of the step.
 */
function so_pick_source_docs(opts) {
    inject_so_styles();
    const names = opts.names || [];
    if (!names.length) {
        frappe.msgprint(__('Nothing available to create this from.'));
        return;
    }

    const input_type = opts.multi ? 'checkbox' : 'radio';
    // Only Pick Lists carry a per-document pending figure; a Delivery Note
    // picker would otherwise render an empty column under a "Pending" header.
    const has_pending_col = !!opts.qty_by_name && names.some(n => opts.qty_by_name[n] != null);
    const qty_of = (nm) => (opts.qty_by_name && opts.qty_by_name[nm] != null)
        ? flt(opts.qty_by_name[nm], 2) : null;

    // Plain rows with NATIVE checkboxes, in the same bordered table with the
    // blue header the rest of these dialogs use. A custom-styled box was tried
    // and reverted: it rendered unchecked while the count said everything was
    // selected, and a control whose appearance can disagree with its state is
    // worse than the default one.
    const rows_html = names.map((nm, i) => {
        const q = qty_of(nm);
        return `
        <tr>
            <td style="width:36px; text-align:center;">
                <input type="${input_type}" name="so-src-pick" class="so-src-pick" value="${esc(nm)}"
                       ${(opts.multi || i === 0) ? 'checked' : ''}>
            </td>
            <td>
                <a class="so-link" href="/app/${doctype_route(opts.doctype)}/${encodeURIComponent(nm)}"
                   target="_blank">${esc(nm)}</a>
                <div class="doc-preview-src__meta" data-src-meta="${esc(nm)}"><i class="fa fa-spinner fa-spin"></i></div>
                <div class="doc-preview-src__lines" data-src-lines="${esc(nm)}"></div>
            </td>
            ${has_pending_col ? `<td class="text-right" style="font-weight:700; white-space:nowrap;">${q != null ? `${q} <small style="font-weight:400;color:var(--text-muted);">${esc(opts.qty_label || __('pending'))}</small>` : ''
                }</td>` : ''}
        </tr>`;
    }).join('');

    const dialog = new frappe.ui.Dialog({
        title: opts.title || __('Select source documents'),
        size: 'large',
        fields: [{ fieldtype: 'HTML', fieldname: 'picker' }],
        primary_action_label: opts.confirm_label || __('Continue'),
        primary_action: () => {
            const selected = dialog.$wrapper.find('.so-src-pick:checked')
                .map((i, el) => $(el).val()).get();
            if (!selected.length) {
                frappe.msgprint(__('Select at least one {0}.', [__(opts.doctype)]));
                return;
            }
            dialog.hide();
            opts.on_confirm(selected);
        },
        secondary_action_label: __('Cancel'),
        secondary_action: () => dialog.hide()
    });

    dialog.fields_dict.picker.$wrapper.html(`
        ${opts.hint ? `<p class="doc-preview-hint" style="margin:0 2px 10px;">${opts.hint}</p>` : ''}
        ${opts.multi ? `<div class="so-pick-toolbar">
            <button class="so-btn so-btn--view" data-pick-all="1">${__('Select all')}</button>
            <button class="so-btn so-btn--view" data-pick-none="1">${__('Clear')}</button>
            <span class="so-pick-toolbar__count" id="so-pick-count"></span>
        </div>` : ''}
        <div class="doc-preview-wrap"><table class="doc-preview-table">
            <thead><tr>
                <th style="width:36px;"></th>
                <th>${__(opts.doctype)}</th>
                ${has_pending_col ? `<th class="text-right">${opts.qty_col_label || __('Pending')}</th>` : ''}
            </tr></thead>
            <tbody>${rows_html}</tbody>
            <tfoot class="so-src-tfoot"></tfoot>
        </table></div>`);
    dialog.show();

    // Live "what am I about to act on" readout — with several candidates each
    // carrying a qty, the sum of the ticked ones is the number that matters,
    // and adding it up by eye is where mistakes come from.
    const $wrap = dialog.fields_dict.picker.$wrapper;
    const update_count = () => {
        const $on = $wrap.find('.so-src-pick:checked');
        let total = 0, counted = 0;
        $on.each((i, el) => {
            const q = qty_of($(el).val());
            if (q != null) { total += q; counted++; }
        });
        const parts = [__('{0} of {1} selected', [$on.length, names.length])];
        if (has_pending_col && counted) {
            parts.push(`<b>${flt(total, 2)} ${esc(opts.qty_label || __('pending'))}</b>`);
        }
        $wrap.find('#so-pick-count').html(parts.join(' · '));
        $wrap.find('.so-src-tfoot').html(`<tr>
            <td></td>
            <td>${__('Total')} · ${$on.length} ${__('selected')}</td>
            ${has_pending_col ? `<td class="text-right">${counted ? `${flt(total, 2)}${opts.qty_label ? ` ${esc(opts.qty_label)}` : ''}` : '0'}</td>` : ''}
        </tr>`);
        dialog.get_primary_btn().prop('disabled', !$on.length);
    };
    $wrap.on('change', '.so-src-pick', update_count);
    $wrap.on('click', '[data-pick-all]', (e) => {
        e.preventDefault();
        $wrap.find('.so-src-pick').prop('checked', true);
        update_count();
    });
    $wrap.on('click', '[data-pick-none]', (e) => {
        e.preventDefault();
        $wrap.find('.so-src-pick').prop('checked', false);
        update_count();
    });
    update_count();

    // Same per-doctype date/total resolution the preview uses — a doctype
    // without grand_total must not be asked for one (see
    // so_render_preview_sources). No amount here: choosing WHICH documents to
    // build from is decided on dates, status and the item/qty lines.
    so_fill_source_meta($wrap, opts.doctype, names, { no_total: true });
    so_fill_source_lines($wrap, opts.doctype, names);
}


/**
 * The item lines inside each candidate document — what is actually IN the
 * Delivery Note / Pick List being ticked, and for a Delivery Note which Pick
 * List each line came from. Picking between documents by id and date alone
 * means guessing at their contents; this puts the contents on the row.
 */
// "Item name" with the code under it (just the code when there is no separate name).
function so_item_cell(code, name) {
    return name && name !== code
        ? `${esc(name)}<div class="so-micro text-muted">${esc(code)}</div>`
        : esc(code || '');
}

function so_fill_source_lines($wrap, doctype, names) {
    const CHILD = {
        'Delivery Note': {
            doctype: 'Delivery Note Item',
            fields: ['parent', 'item_code', 'item_name', 'qty', 'uom', 'against_pick_list'],
            source_label: (r) => r.against_pick_list,
        },
        'Pick List': {
            doctype: 'Pick List Item',
            fields: ['parent', 'item_code', 'item_name', 'qty', 'picked_qty', 'stock_uom'],
            source_label: () => null,
        },
    }[doctype];
    if (!CHILD) return;

    const fill = (nm, html) => $wrap.find('[data-src-lines]')
        .filter((i, el) => $(el).attr('data-src-lines') === nm).html(html);

    // frappe.client.get_list, NOT frappe.db.get_list: the latter routes to
    // frappe.desk.reportview.get_list, whose DatabaseQuery.execute() takes no
    // `parent` argument and throws outright on one — and `parent` is exactly
    // what a child-table read requires in order to resolve permissions
    // against the parent doctype.
    frappe.call({
        method: 'frappe.client.get_list',
        args: {
            doctype: CHILD.doctype,
            parent: doctype,
            filters: { parent: ['in', names] },
            fields: CHILD.fields,
            limit_page_length: 0,
        },
    }).then(r => {
        const rows = (r && r.message) || [];
        const by_parent = {};
        rows.forEach(r2 => {
            (by_parent[r2.parent] = by_parent[r2.parent] || []).push(r2);
        });
        names.forEach(nm => {
            const lines = by_parent[nm] || [];
            if (!lines.length) return fill(nm, '');
            fill(nm, lines.map(r => {
                const qty = flt(r.qty != null ? r.qty : r.picked_qty, 2);
                const src = CHILD.source_label(r);
                return `<div class="doc-preview-src__line">
                    <span class="doc-preview-src__item">${r.item_name && r.item_name !== r.item_code ? `${esc(r.item_name)} <span class="text-muted">(${esc(r.item_code)})</span>` : esc(r.item_code)}</span>
                    <span class="doc-preview-src__qty">${qty} ${esc(r.uom || r.stock_uom || '')}</span>
                    ${src ? `<span class="doc-preview-src__from">${__('from')} ${esc(src)}</span>` : ''}
                </div>`;
            }).join(''));
        });
    }).catch(() => names.forEach(nm => fill(nm, '')));
}

// Shared by the picker and the mapped-doc preview: fetch each source's own
// date/status/total and drop it into every [data-src-meta] slot for that name.
function so_fill_source_meta($wrap, doctype, names, meta_opts) {
    meta_opts = meta_opts || {};
    const DATE_FIELD = {
        'Material Request': 'transaction_date', 'Sales Order': 'transaction_date',
        'Delivery Note': 'posting_date', 'Purchase Receipt': 'posting_date',
        'Pick List': 'modified',
    };
    const NO_TOTAL = ['Material Request', 'Pick List'];
    const date_field = DATE_FIELD[doctype] || 'posting_date';
    const has_total = NO_TOTAL.indexOf(doctype) === -1 && !meta_opts.no_total;
    const fields = ['name', date_field, 'status'].concat(has_total ? ['grand_total', 'currency'] : []);

    const fill = (nm, html) => $wrap.find(`[data-src-meta]`)
        .filter((i, el) => $(el).attr('data-src-meta') === nm).html(html);

    frappe.db.get_list(doctype, {
        filters: { name: ['in', names] }, fields: fields, limit: names.length,
    }).then(docs => {
        const by_name = {};
        (docs || []).forEach(x => { by_name[x.name] = x; });
        names.forEach(nm => {
            const x = by_name[nm];
            if (!x) return fill(nm, '');
            const bits = [];
            if (x[date_field]) bits.push(fmt_date(x[date_field]));
            if (x.status) bits.push(esc(x.status));
            if (x.grand_total != null) {
                const amt = (typeof format_currency === 'function')
                    ? format_currency(x.grand_total, x.currency) : flt(x.grand_total, 2);
                bits.push(esc(amt));
            }
            fill(nm, bits.join('<span class="doc-preview-src__sep">·</span>'));
        });
    }).catch(() => names.forEach(nm => fill(nm, '')));
}

/**
 * Delivery Note from one or MORE Pick Lists.
 *
 * ERPNext's own create_delivery_note maps a single Pick List, which is why
 * this goes through create_dn_or_si_from_pick_lists instead — the same
 * server call the bulk "Create DN" button uses, and the only one that can
 * combine several Pick Lists into one Delivery Note. `all_pending` is every
 * Pick List that HAD outstanding qty, so anything left unticked can be
 * reported back as still outstanding rather than silently forgotten.
 */
function so_create_dn_from_pick_lists(so_name, selected, all_pending) {
    if (!selected || !selected.length) return;

    const left = (all_pending || []).filter(p => selected.indexOf(p.name) === -1);
    const left_qty = left.reduce((sum, p) => sum + flt(p.pending), 0);

    frappe.call({
        method: 'erp_dacsinc_custom.custom_script.create_dn_or_si_from_pick_lists',
        args: { sales_order: so_name, pick_lists: selected, doctype: 'Delivery Note' },
        freeze: true,
        freeze_message: __('Creating Delivery Note…'),
        callback: (r) => {
            if (!r.message) return;
            frappe.model.sync(r.message);
            if (left.length) {
                // Say what is still waiting, naming it — an unticked Pick List
                // is deferred, not done, and nothing else on this screen would
                // have told the user that after the redirect.
                frappe.show_alert({
                    message: __('{0} still outstanding on {1} — create another Delivery Note for {2} when ready.',
                        [flt(left_qty, 2), left.length === 1 ? left[0].name : __('{0} Pick Lists', [left.length]),
                        left.map(p => p.name).join(', ')]),
                    indicator: 'orange'
                }, 10);
            }
            // Unsaved draft — a new tab has no access to this tab's cache.
            frappe.set_route('Form', r.message.doctype, r.message.name);
        }
    });
}

// Deliberately removed: a Delivery Note is now always built through
// so_create_dn_from_pick_lists / create_dn_or_si_from_pick_lists, which can
// cover several Pick Lists at once. The old helper routed
// pick_list.create_delivery_note through the "preview, then confirm" flow —
// but that core function INSERTS the Delivery Note itself (verified: it
// returns a doc already in the database), so the preview was never a preview.
// Anything cancelled at that dialog had already created a real document.

/**
 * Once a line is picked, it can ship either via Delivery Note or directly via
 * a Sales Invoice with Update Stock — never both for the same order (see
 * guard_so_fulfillment_route_lock server-side). route_lock is 'dn'/'si'/''
 * from the bulk stock endpoint, pre-hiding whichever option this order has
 * already committed away from.
 */
function so_prompt_dn_or_si(so_name, sales_order_item, item_code, pick_list, picked_qty, route_lock, pair_key) {
    const cached = pair_key ? get_cached_stock_row(pair_key) : null;
    const pending_pls = ((cached && cached.picked_for_this_so_details) || [])
        .filter(p => flt(p.docstatus) === 1 && flt(p.picked_qty) - flt(p.delivered_qty) > 0.001)
        .map(p => ({ name: p.pick_list_name, pending: flt(p.picked_qty) - flt(p.delivered_qty) }));

    /*
    // ORIGINAL CODE (commented out as per requirement - always force Delivery Note creation):
    const options = [];
    if (route_lock !== 'si') options.push('Delivery Note');
    if (route_lock !== 'dn') options.push('Sales Invoice (Update Stock)');

    if (!options.length) {
        frappe.msgprint(__('This Sales Order is locked to a fulfillment route that conflicts with this line.'));
        return;
    }

    frappe.prompt([
        {
            fieldtype: 'Select', fieldname: 'route', label: __('Proceed with'),
            options: options, reqd: 1, default: options[0]
        },
        {
            fieldtype: 'Float', fieldname: 'qty', label: __('Quantity to fulfill now'),
            default: flt(picked_qty),
            depends_on: 'eval:doc.route!="Delivery Note"',
            description: __('Capped at the {0} already picked and submitted.', [flt(picked_qty)])
        }
    ], (values) => {
        if (values.route === 'Delivery Note') {
            const pl_names = pending_pls.length ? pending_pls.map(p => p.name)
                : (pick_list ? [pick_list] : []);
            const qty_by_name = {};
            pending_pls.forEach(p => { qty_by_name[p.name] = p.pending; });

            so_pick_source_docs({
                doctype: 'Pick List',
                names: pl_names,
                multi: true,
                qty_by_name: qty_by_name,
                title: __('Create Delivery Note — select Pick List(s)'),
                hint: __('{0} is picked in total across {1} Pick List(s), all selected. Untick any you want to leave for a later Delivery Note — whatever you leave out stays outstanding.',
                    [flt(picked_qty), pl_names.length]),
                confirm_label: __('Create Delivery Note'),
                on_confirm: (selected) => so_create_dn_from_pick_lists(so_name, selected, pending_pls),
            });
            return;
        }

        if (flt(values.qty) > flt(picked_qty)) {
            frappe.msgprint(__('Cannot fulfill more than {0} — that is all that was picked.', [flt(picked_qty)]));
            return;
        }
        so_make_sales_invoice_with_stock(so_name, sales_order_item, item_code, values.qty);
    }, __(so_dn_si_action_label(route_lock)), __('Continue'));
    */

    // Always create Delivery Note directly:
    const pl_names = pending_pls.length ? pending_pls.map(p => p.name)
        : (pick_list ? [pick_list] : []);
    const qty_by_name = {};
    pending_pls.forEach(p => { qty_by_name[p.name] = p.pending; });

    so_pick_source_docs({
        doctype: 'Pick List',
        names: pl_names,
        multi: true,
        qty_by_name: qty_by_name,
        title: __('Create Delivery Note — select Pick List(s)'),
        hint: __('{0} is picked in total across {1} Pick List(s), all selected. Untick any you want to leave for a later Delivery Note — whatever you leave out stays outstanding.',
            [flt(picked_qty), pl_names.length]),
        confirm_label: __('Create Delivery Note'),
        on_confirm: (selected) => so_create_dn_from_pick_lists(so_name, selected, pending_pls),
    });
}

// The direct-billing alternative to Delivery Note: a Sales Invoice with
// Update Stock, scoped to this one line and capped at what was picked.
function so_make_sales_invoice_with_stock(so_name, sales_order_item, item_code, qty) {
    frappe.confirm(
        __('Create a Sales Invoice (Update Stock) for {0} (Qty: {1})?', [esc(item_code), flt(qty)]),
        () => {
            frappe.call({
                method: 'erp_dacsinc_custom.custom_script.create_sales_invoice_for_item_with_stock',
                args: { sales_order: so_name, sales_order_item: sales_order_item, item_code: item_code, qty: qty },
                freeze: true,
                freeze_message: __('Building Sales Invoice…'),
                callback: (r) => {
                    if (!r.message) return;   // server threw; Frappe has shown the reason
                    frappe.model.sync(r.message);
                    // Unsaved draft — a new tab has no access to this tab's
                    // client-side cache and would render blank.
                    frappe.set_route('Form', r.message.doctype, r.message.name);
                }
            });
        }
    );
}

// Turn an existing Material Request into a Purchase Order, rather than raising a
// second request for the same shortfall.
function so_make_po_from_mr(mr_name) {
    if (!mr_name) {
        frappe.msgprint(__('No open Material Request for this line.'));
        return;
    }
    so_open_mapped_doc({
        method: 'erpnext.stock.doctype.material_request.material_request.make_purchase_order',
        source_name: mr_name,
        freeze_message: __('Creating Purchase Order from Material Request…'),
        preview_title: __('Review Purchase Order — from Material Request'),
        confirm_label: __('Create Purchase Order'),
        // From a Sales Order form: start with only this order's lines ticked.
        focus_so: (window.cur_frm && cur_frm.doctype === 'Sales Order') ? cur_frm.doc.name : null
    });
}

// The row's "Material Request": the same window as "Finished Item MR". It asks only for what is bought (a line with a BOM is
// made: its raw material is requested instead) and only for what is still short, so a covered line is not listed.
// ERPNext's own Sales Order → Material Request mapper, used before, took every line of the order.
// pair_key = the row clicked: its item comes first, highlighted and ticked, the others unticked.
function so_make_material_request(so_name, pair_key) {
    if (!window.cur_frm || !cur_frm.doc || cur_frm.doc.name !== so_name) return;
    if (cur_frm.doc.custom_is_bulk_order) return so_make_bulk_material_request(so_name, pair_key);
    so_make_fg_material_request_all(cur_frm, { required_by_delivery: true, pick: pair_key || null });
}

// Bulk / make-to-stock order: in Full mode it is produced whatever is in stock, so the qty is what is ordered less what is
// delivered or picked, not the shortfall. The made items (BOM on the line) and lines with nothing left are taken off.
function so_make_bulk_material_request(so_name, pair_key) {
    so_open_mapped_doc({
        method: 'erpnext.selling.doctype.sales_order.sales_order.make_material_request',
        source_name: so_name,
        freeze_message: __('Creating Material Request…'),
        preview_title: __('Review Material Request'),
        confirm_label: __('Create Material Request'),
        focus_line: pair_key || null,
        after_map: (doc) => {
            const made = new Set((cur_frm.doc.items || []).filter(i => i.bom_no).map(i => i.item_code));
            doc.items = (doc.items || []).filter(row => !made.has(row.item_code));
            doc.items.forEach(row => {
                // A line of an item that is on several lines has its own entry (so_stock_pair_key).
                const cached = (row.sales_order_item && (cur_frm.custom_stock_data || {})[`${row.item_code}||no_bom||${row.sales_order_item}`])
                    || get_cached_stock_row(`${row.item_code}||no_bom`);
                if (!cached) return;
                const needed = flt(cached.required_qty) - flt(cached.delivered_qty)
                    - flt(cached.picked_submitted_undelivered_qty) - flt(cached.picked_draft_qty_so);
                if (needed >= 0 && flt(row.qty) !== flt(needed)) {
                    row.qty = flt(needed);
                    if (row.conversion_factor) row.stock_qty = flt(needed) * flt(row.conversion_factor);
                }
            });
            doc.items = doc.items.filter(row => flt(row.qty) > 0.001);
        }
    });
}

function so_make_sales_invoice(so_name) {
    so_open_mapped_doc({
        method: 'erpnext.selling.doctype.sales_order.sales_order.make_sales_invoice',
        source_name: so_name,
        freeze_message: __('Creating Sales Invoice…'),
        preview_title: __('Review Sales Invoice'),
        confirm_label: __('Create Sales Invoice')
    });
}

// Invoices ONLY this one line's Delivery Note row(s) — never the rest of
// whatever Delivery Note(s) it happens to share with other lines. The
// generic ERPNext DN -> SI mapper has no per-item filter when called
// through the shared mapped-doc endpoint (see
// make_sales_invoice_from_dn_items on the server for why), so this calls
// the custom, item-scoped endpoint directly instead of so_open_mapped_doc.
function so_make_sales_invoice_from_dn(pair_key) {
    const d = get_cached_stock_row(pair_key);
    // Only rows with qty still to invoice — an already-billed row makes
    // ERPNext reject the whole invoice (see so_unbilled_dn_map).
    const dn_rows = ((d && d.row_dns) || []).filter(x =>
        x.docstatus === 1 && flt(x.unbilled_qty != null ? x.unbilled_qty : x.qty) > 0.001);

    if (!dn_rows.length) {
        const any_dn = ((d && d.row_dns) || []).some(x => x.docstatus === 1);
        frappe.msgprint(any_dn
            ? __('Every Delivery Note for this line is already fully invoiced — there is nothing left to bill.')
            : __('No submitted Delivery Note found for this line.'));
        return;
    }

    const build = (dn_item_names) => frappe.call({
        method: 'erp_dacsinc_custom.custom_script.make_sales_invoice_from_dn_items',
        args: { dn_item_names: dn_item_names },
        freeze: true,
        freeze_message: __('Creating Sales Invoice from Delivery Note…'),
        callback: (r) => {
            if (!r.message) return;
            const doc = frappe.model.sync(r.message)[0];
            so_show_mapped_doc_preview(doc, {
                preview_title: __('Review Sales Invoice — from Delivery Note'),
                confirm_label: __('Create Sales Invoice')
            });
        }
    });

    // Same select-your-sources step as everywhere else. This action works on
    // Delivery Note ITEM rows, so the picker offers the parent Delivery Notes
    // and the selection is mapped back to the rows belonging to them.
    const parents = [...new Set(dn_rows.map(x => x.parent).filter(Boolean))];
    if (parents.length <= 1) {
        build(dn_rows.map(x => x.name));
        return;
    }

    const unbilled_by_parent = {};
    dn_rows.forEach(x => {
        const q = flt(x.unbilled_qty != null ? x.unbilled_qty : x.qty);
        unbilled_by_parent[x.parent] = flt(unbilled_by_parent[x.parent] || 0) + q;
    });

    so_pick_source_docs({
        doctype: 'Delivery Note',
        names: parents,
        multi: true,
        qty_by_name: unbilled_by_parent,
        qty_label: __('to invoice'),
        qty_col_label: __('To Invoice'),
        title: __('Create Sales Invoice — select Delivery Notes'),
        hint: __('{0} Delivery Note(s) on this line still have qty to invoice, all selected. Fully-invoiced ones are not listed.', [parents.length]),
        confirm_label: __('Create Sales Invoice'),
        on_confirm: (selected) => build(
            dn_rows.filter(x => selected.indexOf(x.parent) !== -1).map(x => x.name)
        ),
    });
}

// Only Delivery Notes that still have qty left to invoice. A fully-billed one
// included here makes ERPNext reject the WHOLE attempt with "All these items
// have already been Invoiced/Returned", taking the genuinely unbilled ones
// down with it. Returns {name: unbilled_qty} so the picker can show how much
// each one still owes — partial billing included, since unbilled_qty is
// derived from billed_amt against the row's own amount (see
// get_item_stock_details_bulk).
function so_unbilled_dn_map(frm) {
    const map = {};
    if (!frm.custom_stock_data) return map;
    Object.values(frm.custom_stock_data).forEach(d => {
        (d.row_dns || []).forEach(dn => {
            if (dn.docstatus !== 1) return;
            const unbilled = flt(dn.unbilled_qty != null ? dn.unbilled_qty : dn.qty);
            if (unbilled <= 0.001) return;
            map[dn.parent] = flt(map[dn.parent] || 0) + unbilled;
        });
    });
    return map;
}

function so_get_all_submitted_dn_names(frm) {
    return Object.keys(so_unbilled_dn_map(frm));
}

function so_make_sales_invoice_from_all_dns(frm) {
    const unbilled = so_unbilled_dn_map(frm);
    const dn_names = Object.keys(unbilled);
    if (!dn_names.length) {
        frappe.msgprint(__('Every submitted Delivery Note on this order is already fully invoiced — there is nothing left to bill.'));
        return;
    }
    // Unlike a Delivery Note (one Pick List at a time), a Sales Invoice CAN
    // be built from several Delivery Notes at once — so these are checkboxes,
    // all ticked, and the user unticks whatever shouldn't be on this invoice.
    so_pick_source_docs({
        doctype: 'Delivery Note',
        names: dn_names,
        multi: true,
        qty_by_name: unbilled,
        qty_label: __('to invoice'),
        qty_col_label: __('To Invoice'),
        title: __('Create Sales Invoice — select Delivery Notes'),
        hint: __('Delivery Notes with qty still to invoice, all selected. Fully-invoiced ones are not listed. Untick any that should not be on this invoice.'),
        confirm_label: __('Create Sales Invoice'),
        on_confirm: (selected) => so_open_mapped_doc({
            method: 'erp_dacsinc_custom.custom_script.make_sales_invoice_from_multiple_delivery_notes',
            source_name: selected.join(','),
            freeze_message: __('Creating Sales Invoice from Delivery Notes…'),
            preview_title: __('Review Sales Invoice — from Delivery Note(s)'),
            confirm_label: __('Create Sales Invoice')
        }),
    });
}

/**
 * Material Request for ONE raw material row in the RM breakdown table.
 *
 * so_make_material_request() above maps straight from Sales Order Item, i.e.
 * the finished good on the SO — it has no notion of a BOM's raw materials at
 * all. Calling it from an RM row silently requested the finished good
 * instead of the shortfall material. This targets the RM item explicitly
 * via the same custom creator the "Get Item From SO" planner uses.
 */
/**
 * Every raw material still short across ALL BOM lines on this order, summed
 * per item — so one Material Request covers the order instead of one per RM
 * row. The same item needed by two different finished goods is ONE request
 * line for the combined qty, which is also what stops two part-requests being
 * raised for it by hand and then double-ordered.
 *
 * Returns [{item_code, item_name, qty, uom, warehouse, needed_by}].
 */
function so_collect_pending_rm(frm, only_pair_key) {
    const by_item = {};
    // `only_pair_key` narrows this to ONE finished-good row, for the
    // per-row "Request Raw Material" action — same collection and the same
    // combining rule, just scoped to that line's own BOM.
    Object.entries(frm.custom_stock_data || {}).forEach(([pair_key, d]) => {
        if (only_pair_key && pair_key !== only_pair_key) return;
        if (!d.is_bom_item) return;
        const rm = d.rm_procurement_status || {};
        (rm.rm_items_status || []).forEach(item => {
            // rm_shortfall_total is exactly what the row's own Shortfall
            // column shows and what its per-item Material Request button
            // requests — the two must never disagree about the qty.
            const short = flt(item.rm_shortfall_total);
            if (short <= 0.001) return;
            const key = `${item.rm_code}||${item.rm_uom || ''}||${d.warehouse || ''}`;
            if (!by_item[key]) {
                by_item[key] = {
                    item_code: item.rm_code,
                    item_name: item.rm_name || item.rm_code,
                    uom: item.rm_uom || '',
                    warehouse: d.warehouse || '',
                    qty: 0,
                    needed_by: [],
                    // Item-level figures, NOT summed: stock and pending
                    // MR/PO belong to the raw material itself, so adding them
                    // up once per finished good that consumes it would report
                    // several times the coverage that actually exists.
                    stock: flt(item.rm_available_stock),
                    pending_mr: flt(item.rm_pending_mr_total),
                    pending_po: flt(item.rm_pending_so_linked_total),
                    at_jobber: flt(item.rm_transferred_to_sc_total),
                    // Same reasoning as so_collect_pending_fg: this collector
                    // only ever gathers BOM raw material, so it says so rather
                    // than leaving it to inference.
                    custom_procurement_purpose: 'Raw Material',
                };
            }
            by_item[key].qty = flt(by_item[key].qty + short, 3);
            // How this qty was arrived at, per finished good: the FG qty still
            // to produce × this raw material's per-unit BOM factor. Shown in
            // the review dialog so the number can be checked rather than
            // taken on trust.
            by_item[key].needed_by.push({
                fg_item: d.item_code || '',
                fg_shortfall: flt(rm.fg_shortfall),
                qty_per_fg: flt(item.rm_qty_per_fg),
                needed: flt(item.rm_needed_for_shortfall),
                shortfall: short,
            });
        });
    });
    return Object.values(by_item).filter(x => x.item_code && x.qty > 0.001);
}

/**
 * One Material Request for every raw material still short on this order,
 * shown for review first — what is going to be requested, how much, and which
 * finished good needs it — since this creates a real document covering
 * several lines at once.
 */
/**
 * Finished goods on this order that are BOUGHT rather than made — no BOM, so
 * there is no raw-material tier and the thing to request IS the item itself.
 *
 * The qty is the same figure the row's own buy button uses: what is left to
 * plan, less stock genuinely free for this order, less what is already on a
 * PO/MR. Recomputed here from the identical fields rather than a second
 * formula, so the bulk action and the per-row action can never disagree about
 * how much is outstanding.
 */
// The one Sales Order line a widget row represents, or null when the row
// groups several (same item, same BOM, more than one line).
function so_resolve_single_so_line(frm, pair_key, d) {
    if (d && d.line_name) return d.line_name;   // the row is one line of an item on several lines
    const bom_key = String(pair_key || '').split('||')[1] || 'no_bom';
    const matches = (frm.doc.items || []).filter(i =>
        i.item_code === d.item_code && ((i.bom_no || 'no_bom') === bom_key));
    return matches.length === 1 ? matches[0].name : null;
}

// How much of a bought line (no BOM on it) is still to request: To Buy less what a PO / MR already covers; 0 for a made line.
// Used by the Finished Item MR window and by the row's Material Request button.
function so_fg_uncovered(d) {
    const none = { uncovered: 0, truly_available: 0 };
    // "Made" means this LINE has a BOM — exactly the test so_buy_btn uses
    // to choose between a Purchase Order and a Subcontract PO. The Item
    // master's own is_sub_contracted_item flag is NOT sufficient on its
    // own: it can be set on an item that is bought outright on this line
    // (confirmed live — "Item 1 without BOM" carries the flag with no
    // bom_no), and treating that as made skipped exactly the rows this
    // action exists for.
    const is_made = (d.is_sub_contracted_item || d.is_bom_item) && d.bom_no;
    if (is_made) return none;

    const required = flt(d.required_qty);
    const delivered = flt(d.delivered_qty);
    const picked_sub = flt(d.picked_submitted_undelivered_qty);
    const picked_draft = flt(d.picked_draft_qty_so);
    const all_reservation = picked_sub + picked_draft
        + flt(d.picked_for_others_qty) + flt(d.draft_qty_for_others)
        + flt(d.picked_submitted_other_rows) + flt(d.picked_draft_other_rows);

    const truly_available = Math.max(0, flt(d.total_available_stock) - all_reservation);
    const remaining_to_plan = required - (delivered + picked_sub + picked_draft);
    // The widget's own To Make/Buy (fg_shortfall) when present — it also
    // takes out stock reserved as raw material for a BOM and stock out at
    // embroidery, which this local formula does not know about.
    const rp = d.rm_procurement_status || {};
    const shortage = rp.fg_shortfall != null
        ? flt(rp.fg_shortfall)
        : Math.max(0, remaining_to_plan - truly_available);
    // total_incoming_qty covers SUBMITTED POs/EWOs only. A qty already
    // sitting on an open Material Request or a draft PO has been asked for
    // too — raising ANOTHER request for it is the duplicate this button
    // must not offer. total_paper_coverage_qty is that figure, already
    // de-duplicated server-side (a draft PO raised from an MR is the same
    // qty as that MR's open balance, not another one).
    const covered = flt(d.total_incoming_qty) + flt(d.total_paper_coverage_qty);
    const uncovered = Math.max(0, shortage - covered);
    return { uncovered: uncovered > 0.001 ? uncovered : 0, truly_available };
}

// The Delivery Date of the line a request serves; of an item on several lines, the earliest.
function so_line_delivery_date(frm, row) {
    const lines = (frm.doc.items || []).filter(i => row.sales_order_item ? i.name === row.sales_order_item
        : (i.item_code === row.item_code && !i.bom_no));
    return lines.map(i => i.delivery_date).filter(Boolean).sort()[0] || null;
}

function so_collect_pending_fg(frm) {
    const out = [];
    Object.entries(frm.custom_stock_data || {}).forEach(([pair_key, d]) => {
        const { uncovered, truly_available } = so_fg_uncovered(d);
        if (!uncovered) return;

        out.push({
            pair_key: pair_key,
            item_code: d.item_code,
            item_name: d.item_name || d.item_code,
            qty: flt(uncovered, 3),
            uom: d.stock_uom || '',
            warehouse: d.warehouse || '',
            required: flt(d.required_qty),
            delivered: flt(d.delivered_qty),
            stock: truly_available,
            incoming: flt(d.total_incoming_qty) + flt(d.total_paper_coverage_qty),
            // The Sales Order LINE this request serves — set only when the
            // widget row maps to exactly one line, since a row groups every
            // line sharing an item + BOM. Attributing a grouped row to one of
            // several lines would be a guess; leaving it unset means the
            // request still records its Sales Order, just not a single line.
            sales_order_item: so_resolve_single_so_line(frm, pair_key, d),
            // Stated, not left to be deduced. An item that is BOTH sold and
            // used as a BOM component (Fabric blue on SAL-ORD-2026-00131) is
            // genuinely ambiguous from the row alone, and when the row groups
            // several lines there is no sales_order_item to settle it — so
            // this collector, which only ever gathers finished goods, says so.
            custom_procurement_purpose: 'For Sale',
        });
    });
    return out;
}

/**
 * One Material Request for every non-BOM finished good still short on this
 * order — the counterpart of so_make_rm_material_request_all, which covers the
 * raw materials of the items that ARE made.
 */
// Tick boxes of the two Material Request windows: an unticked line's qty is switched off and is neither counted nor sent.
function so_wire_line_ticks(dialog, qty_input) {
    const $w = dialog.$wrapper;
    const refresh_ticks = () => {
        const $ticks = $w.find('.mr-pick'), n = $ticks.filter(':checked').length;
        $ticks.each(function () { $(this).closest('tr').find(qty_input).prop('disabled', !this.checked); });
        $w.find('.mr-pick-all').prop({ checked: n === $ticks.length, indeterminate: n > 0 && n < $ticks.length });
        $w.find('.mr-pick-count').text(__('{0} of {1} items', [n, $ticks.length]));
        $w.find(qty_input).first().trigger('input');
    };
    $w.on('change', '.mr-pick', refresh_ticks);
    $w.on('change', '.mr-pick-all', function () {
        $w.find('.mr-pick').prop('checked', this.checked);
        refresh_ticks();
    });
    refresh_ticks();
}

// opts.required_by_delivery: Required By = the line's Delivery Date (else today).
function so_make_fg_material_request_all(frm, opts) {
    inject_so_styles();
    const rows = so_collect_pending_fg(frm);
    if (!rows.length) {
        frappe.msgprint(__('No finished good without a BOM is short on this order — nothing to request.'));
        return;
    }

    const total_lines = rows.length;
    // Every line has a tick box. From a row (opts.pick) the clicked item is first, highlighted and the only one ticked; from the
    // order's own "Finished Item MR" button all are ticked.
    const pick = (opts && opts.pick) || null;
    const is_picked = r => !!pick && r.pair_key === pick;
    const found = rows.some(is_picked);
    if (found) rows.sort((a, b) => is_picked(b) - is_picked(a));
    const picked_name = pick ? String(pick).split('||')[0] : '';
    const pick_hint = !pick ? '' : `<p class="doc-preview-hint" style="margin:0 2px 10px;">${found
        ? __('{0} is ticked. Tick other items to add them to the same Material Request.', [`<b>${esc(picked_name)}</b>`])
        : __('{0} has nothing left to request. These other items of the order are short: tick what you want.', [`<b>${esc(picked_name)}</b>`])}</p>`;
    const body = `${pick ? pick_hint : `
        <p class="doc-preview-hint" style="margin:0 2px 10px;">
            ${__('One Material Request will be created for these {0} item(s) — finished goods that are bought rather than made, so the item itself is what gets requested.', [total_lines])}
        </p>`}
        <div class="doc-preview-wrap"><table class="doc-preview-table" style="table-layout:fixed;">
            <thead><tr>
                <th style="width:36px;"><input type="checkbox" class="mr-pick-all" title="${esc(__('Tick all'))}"></th>
                <th style="width:30%;">${__('Item')}</th>
                <th style="width:44%;">${__('How this qty is worked out')}</th>
                <th style="width:26%;" class="text-right">${__('Request')}</th>
            </tr></thead>
            <tbody>${rows.map((r, i) => `
                <tr class="${is_picked(r) ? 'so-clicked-row' : ''}">
                    <td><input type="checkbox" class="mr-pick" ${!pick || is_picked(r) ? 'checked' : ''}></td>
                    <td>
                        <b>${esc(r.item_code)}</b>${r.item_name && r.item_name !== r.item_code
            ? `<div class="doc-preview-item-name">${esc(r.item_name)}</div>` : ''}
                        <div class="doc-preview-item-name">${esc(r.warehouse || '—')}</div>
                    </td>
                    <td>
                        <div class="doc-preview-calc">
                            <div><span>${__('Ordered')}</span><span><b>${flt(r.required, 2)}</b></span></div>
                            ${flt(r.delivered) > 0.001 ? `<div><span>&minus; ${__('Delivered / picked')}</span><span>${flt(r.delivered, 2)}</span></div>` : ''}
                            ${flt(r.stock) > 0.001 ? `<div style="color:#059669;"><span>&minus; ${__('Free stock')}</span><span>${flt(r.stock, 2)}</span></div>` : ''}
                            ${flt(r.incoming) > 0.001 ? `<div style="color:#2563eb;"><span>&minus; ${__('Already on PO/MR')}</span><span>${flt(r.incoming, 2)}</span></div>` : ''}
                            <div class="is-total"><span>${__('Still short')}</span>
                                <span style="color:#dc2626;">${flt(r.qty, 2)}</span></div>
                        </div>
                    </td>
                    <td class="text-right" style="white-space:nowrap;">
                        <input type="number" class="form-control input-sm fg-req-qty"
                               data-idx="${i}" data-max="${flt(r.qty, 3)}"
                               value="${flt(r.qty, 2)}" min="0" max="${flt(r.qty, 3)}" step="any"
                               style="width:92px; display:inline-block; text-align:right; font-weight:700;">
                        <div class="doc-preview-item-name">${esc(r.uom)}</div>
                    </td>
                </tr>`).join('')}</tbody>
            <tfoot><tr>
                <td></td>
                <td>${__('Total')} · <span class="mr-pick-count">${rows.length} ${rows.length === 1 ? __('item') : __('items')}</span></td>
                <td></td>
                <td class="text-right"><span class="fg-req-total">${flt(rows.reduce((s, r) => s + flt(r.qty), 0), 2)}</span></td>
            </tr></tfoot>
        </table></div>
        <p class="doc-preview-hint" style="margin:10px 2px 0;">
            ${__('Request less than the full shortfall to take only part of it now — untick a line to leave it out.')}
            <br><b>${__('Submit the Material Request to have it counted.')}</b>
            ${__('It opens as a draft, and a draft commits nothing — the shortfall here only drops once it is submitted.')}
        </p>`;

    const dialog = new frappe.ui.Dialog({
        title: __('Finished Item MR — items bought, not made'),
        size: 'large',
        fields: [{ fieldtype: 'HTML', fieldname: 'preview' }],
        primary_action_label: __('Create Material Request'),
        primary_action: () => {
            const chosen = [];
            let over = null;
            dialog.$wrapper.find('.fg-req-qty').each(function () {
                const $inp = $(this);
                const row = rows[parseInt($inp.data('idx'), 10)];
                const max = flt($inp.data('max'));
                const val = flt($inp.val());
                if (!row || $inp.prop('disabled')) return;   // unticked
                if (val - max > 0.001) { over = { code: row.item_code, val: val, max: max, uom: row.uom }; return false; }
                if (val > 0.001) {
                    chosen.push({
                        item_code: row.item_code, qty: flt(val, 3),
                        uom: row.uom, warehouse: row.warehouse || undefined,
                        // Keep the Sales Order link so this request counts as
                        // coverage for the line, and stays inside the
                        // over-request cap (guard_mr_item_not_over_so_need).
                        sales_order_item: row.sales_order_item || undefined,
                        schedule_date: (opts && opts.required_by_delivery && so_line_delivery_date(frm, row)) || undefined,
                    });
                }
            });

            if (over) {
                frappe.msgprint({
                    title: __('More than is short'), indicator: 'red',
                    message: __('{0}: only {1} {2} is still short, but {3} was entered.',
                        [over.code, flt(over.max, 2), over.uom, flt(over.val, 2)])
                });
                return;
            }
            if (!chosen.length) {
                frappe.msgprint(__('Tick at least one item with a qty.'));
                return;
            }

            dialog.hide();
            frappe.call({
                method: 'erp_dacsinc_custom.custom_script.create_material_request_custom',
                args: { items: chosen, company: frm.doc.company, sales_order_name: frm.doc.name },
                freeze: true,
                freeze_message: __('Creating Material Request for {0} item(s)…', [chosen.length]),
                callback: (r) => {
                    if (!r.message) return;
                    window.open(frappe.utils.get_form_link('Material Request', r.message), '_blank');
                    frappe.show_alert({
                        message: __('Material Request {0} created for {1} item(s).', [r.message, chosen.length]),
                        indicator: 'green'
                    }, 7);
                    generate_stock_overview_table(frm);
                }
            });
        },
        secondary_action_label: __('Cancel'),
        secondary_action: () => dialog.hide()
    });
    dialog.fields_dict.preview.$wrapper.html(body);
    dialog.$wrapper.on('input change', '.fg-req-qty', () => {
        let tot = 0;
        dialog.$wrapper.find('.fg-req-qty:not(:disabled)').each(function () { tot += flt($(this).val()); });
        dialog.$wrapper.find('.fg-req-total').text(flt(tot, 2));
    });
    so_wire_line_ticks(dialog, '.fg-req-qty');
    dialog.show();
}

function so_make_rm_material_request_all(frm, only_pair_key) {
    inject_so_styles();
    const rows = so_collect_pending_rm(frm, only_pair_key);
    if (!rows.length) {
        frappe.msgprint(__('No raw material is short on this order — nothing to request.'));
        return;
    }

    const total_lines = rows.length;

    // Needed − what already covers it = what is actually requested. Same
    // subtraction the RM Pipeline row itself shows, spelled out here so the
    // requested qty is verifiable rather than a bare number.
    const coverage_row = (label, val, color) => flt(val) > 0.001
        ? `<div style="color:${color};"><span>&minus; ${label}</span><span>${flt(val, 2)}</span></div>`
        : '';

    const body = `
        <p class="doc-preview-hint" style="margin:0 2px 10px;">
            ${__('One Material Request will be created for these {0} raw material(s). A raw material needed by more than one finished good is combined into a single line.', [total_lines])}
        </p>
        <div class="doc-preview-wrap"><table class="doc-preview-table" style="table-layout:fixed;">
            <thead><tr>
                <th style="width:36px;"><input type="checkbox" class="mr-pick-all" title="${esc(__('Tick all'))}"></th>
                <th style="width:22%;">${__('Raw Material')}</th>
                <th style="width:28%;">${__('Needed by (finished good)')}</th>
                <th style="width:30%;">${__('How this qty is worked out')}</th>
                <th style="width:20%;" class="text-right">${__('Request')}</th>
            </tr></thead>
            <tbody>${rows.map((r, i) => `
                <tr>
                    <td><input type="checkbox" class="mr-pick" checked></td>
                    <td>
                        <b>${esc(r.item_code)}</b>${r.item_name && r.item_name !== r.item_code
            ? `<div class="doc-preview-item-name">${esc(r.item_name)}</div>` : ''}
                        <div class="doc-preview-item-name">${esc(r.warehouse || '—')}</div>
                    </td>
                    <td>
                        ${r.needed_by.map(n => `
                            <div class="doc-preview-src__line">
                                <span class="doc-preview-src__item">${esc(n.fg_item)}</span>
                                <div class="doc-preview-src__meta" style="margin:0;">
                                    ${__('{0} to produce', [flt(n.fg_shortfall, 2)])}
                                    &times; ${flt(n.qty_per_fg, 2)}/${__('unit')}
                                    = <b>${flt(n.needed, 2)} ${esc(r.uom)}</b>
                                </div>
                            </div>`).join('')}
                    </td>
                    <td>
                        <div class="doc-preview-calc">
                            <div><span>${__('Needed')}</span><span><b>${flt(r.needed_by.reduce((t, n) => t + flt(n.needed), 0), 2)}</b></span></div>
                            ${coverage_row(__('In stock'), r.stock, '#059669')}
                            ${coverage_row(__('Pending MR'), r.pending_mr, '#6366f1')}
                            ${coverage_row(__('Pending PO'), r.pending_po, '#2563eb')}
                            ${coverage_row(__('At jobber'), r.at_jobber, '#b45309')}
                            <div class="is-total"><span>${__('Still short')}</span>
                                <span style="color:#dc2626;">${flt(r.qty, 2)}</span></div>
                        </div>
                    </td>
                    <td class="text-right" style="white-space:nowrap;">
                        <input type="number" class="form-control input-sm rm-req-qty"
                               data-idx="${i}" data-max="${flt(r.qty, 3)}"
                               value="${flt(r.qty, 2)}" min="0" max="${flt(r.qty, 3)}" step="any"
                               style="width:92px; display:inline-block; text-align:right; font-weight:700;">
                        <div class="doc-preview-item-name">${esc(r.uom)}</div>
                        <div class="doc-preview-item-name rm-req-err" style="color:#dc2626; display:none;"></div>
                    </td>
                </tr>`).join('')}</tbody>
            <tfoot><tr>
                <td></td>
                <td>${__('Total')} · <span class="mr-pick-count"></span></td>
                <td colspan="2"></td>
                <td class="text-right"><span class="rm-req-total">${flt(rows.reduce((s, r) => s + flt(r.qty), 0), 2)}</span></td>
            </tr></tfoot>
        </table></div>
        <p class="doc-preview-hint" style="margin:10px 2px 0;">
            ${__('Request less than the full shortfall if you only want part of it now — untick a line to leave it out entirely; the rest stays short and can be requested later.')}
            <br><b>${__('Submit the Material Request to have it counted.')}</b>
            ${__('It opens as a draft, and a draft commits nothing — the shortfall here only drops (and stops being asked for again) once it is submitted, at which point it counts as Pending MR.')}
        </p>`;

    const dialog = new frappe.ui.Dialog({
        title: __('Raw Material MR — for the BOM items on this order'),
        // Four columns, one of them a calculation breakdown: the default
        // dialog width cut the Request column (and its qty input) clean off.
        size: 'extra-large',
        fields: [{ fieldtype: 'HTML', fieldname: 'preview' }],
        primary_action_label: __('Create Material Request'),
        primary_action: () => {
            // Read the per-line quantities the user actually wants now. A
            // line left at 0 is excluded; the rest of a reduced line simply
            // stays short and can be requested later (the shortfall recomputes
            // with this request counted as Pending MR, so it is never asked
            // for twice).
            const chosen = [];
            let over = null;
            dialog.$wrapper.find('.rm-req-qty').each(function () {
                const $inp = $(this);
                const idx = parseInt($inp.data('idx'), 10);
                const max = flt($inp.data('max'));
                const val = flt($inp.val());
                const row = rows[idx];
                if (!row || $inp.prop('disabled')) return;   // unticked
                if (val - max > 0.001) {
                    over = { code: row.item_code, val: val, max: max, uom: row.uom };
                    return false;
                }
                if (val > 0.001) {
                    chosen.push({
                        item_code: row.item_code, qty: flt(val, 3),
                        uom: row.uom, warehouse: row.warehouse || undefined
                    });
                }
            });

            if (over) {
                frappe.msgprint({
                    title: __('More than is short'),
                    indicator: 'red',
                    message: __('{0}: only {1} {2} is still short, but {3} was entered. Requesting more would over-procure — reduce it to {1} or less.',
                        [over.code, flt(over.max, 2), over.uom, flt(over.val, 2)])
                });
                return;
            }
            if (!chosen.length) {
                frappe.msgprint(__('Tick at least one raw material with a qty.'));
                return;
            }

            dialog.hide();
            frappe.call({
                method: 'erp_dacsinc_custom.custom_script.create_material_request_custom',
                args: {
                    items: chosen,
                    company: frm.doc.company,
                    sales_order_name: frm.doc.name
                },
                freeze: true,
                freeze_message: __('Creating Material Request for {0} raw material(s)…', [chosen.length]),
                callback: (r) => {
                    if (!r.message) return;
                    window.open(frappe.utils.get_form_link('Material Request', r.message), '_blank');
                    const left = total_lines - chosen.length;
                    frappe.show_alert({
                        message: left > 0
                            ? __('Material Request {0} created for {1} of {2} raw material(s) — the other {3} is still short.',
                                [r.message, chosen.length, total_lines, left])
                            : __('Material Request {0} created for {1} raw material(s).', [r.message, chosen.length]),
                        indicator: 'green'
                    }, 8);
                    generate_stock_overview_table(frm);
                }
            });
        },
        secondary_action_label: __('Cancel'),
        secondary_action: () => dialog.hide()
    });
    dialog.fields_dict.preview.$wrapper.html(body);
    dialog.$wrapper.on('input change', '.rm-req-qty', () => {
        let tot = 0;
        dialog.$wrapper.find('.rm-req-qty:not(:disabled)').each(function () { tot += flt($(this).val()); });
        dialog.$wrapper.find('.rm-req-total').text(flt(tot, 2));
    });
    so_wire_line_ticks(dialog, '.rm-req-qty');
    dialog.show();
}

function so_make_rm_material_request(so_name, item_code, qty, uom, warehouse) {
    frappe.confirm(
        __('Create a Material Request for Raw Material {0} (Qty: {1})?', [esc(item_code), flt(qty)]),
        () => {
            frappe.call({
                method: 'erp_dacsinc_custom.custom_script.create_material_request_custom',
                args: {
                    // Stated, not inferred: this is always a BOM raw material,
                    // and it's what marks the row for the RM coverage and the
                    // guard_mr_rm_not_over_so_shortfall cap.
                    items: [{
                        item_code: item_code, qty: qty, uom: uom, warehouse: warehouse || undefined,
                        custom_procurement_purpose: 'Raw Material'
                    }],
                    company: cur_frm.doc.company,
                    sales_order_name: so_name
                },
                freeze: true,
                freeze_message: __('Creating Material Request for {0}…', [item_code]),
                callback: (r) => {
                    if (!r.message) return;   // server threw; Frappe has shown the reason
                    window.open(frappe.utils.get_form_link('Material Request', r.message), '_blank');
                    frappe.show_alert({
                        message: __('Material Request {0} created for {1} (Draft) — submit it.', [r.message, item_code]),
                        indicator: 'green'
                    }, 7);
                    // Re-read the widget straight away: the new draft now
                    // counts as coverage, so this row turns "MR in Draft" and
                    // stops offering the same request a second time.
                    if (typeof cur_frm !== 'undefined' && cur_frm) generate_stock_overview_table(cur_frm);
                }
            });
        }
    );
}

/**
 * Multi-item Subcontract PO prompt — the common-button counterpart to
 * so_make_subcontract_po's single row.
 *
 * `items` comes from order_flow_api.get_rm_ready_bom_items, NEVER from a
 * client-side readiness check: so_rm_physically_in_stock tests one row at a
 * time against current stock, so two rows sharing a raw material would each
 * independently look ready off the same fabric. The server's list is
 * allocation-aware (see _rm_ready_for_sco) and is the same set the Sales
 * Tracker's "RM Ready" badge counts, so both surfaces offer exactly the
 * same items.
 *
 * Shared with the Order Flow dashboard, which frappe.require()s this file
 * and calls straight through — same reason so_show_mapped_doc_preview is
 * exposed the same way.
 */
window.so_show_spo_multi_prompt = function (sales_order, items, on_done) {
    items = (items || []).filter(it => flt(it.qty) > 0);
    if (!items.length) {
        frappe.msgprint({
            title: __('Nothing to subcontract'),
            message: __('No BOM item on this order still has quantity left to make.'),
            indicator: 'orange'
        });
        return;
    }
    // Ready first, then blocked — blocked lines are shown rather than hidden
    // so the user can see WHY an item they expected is not on offer.
    items = items.slice().sort((a, b) => (b.ready === false ? 0 : 1) - (a.ready === false ? 0 : 1));
    const ready_items = items.filter(it => it.ready !== false);

    const fmt = n => {
        const v = flt(n);
        return (Math.abs(v - Math.round(v)) < 0.0005) ? String(Math.round(v)) : v.toFixed(2);
    };

    // What a row may go up to: this order's OWN material only (ready_qty).
    // Stock bought for another order stays with it — no tick, no confirm.
    const cap_of = (it) => flt(it.ready_qty !== undefined ? it.ready_qty : it.qty);

    const row_html = (it, i) => {
        const uom = it.uom || '';
        // Blocked means "no material at all for this line right now" — NOT
        // "some of it is short". A line with material for 5 of its 10 units
        // is offered at 5, capped there, with the shortfall spelled out: a
        // partial subcontract PO is an ordinary thing to raise, and the rest
        // stays claimable once more material lands.
        const cap = flt(it.ready_qty !== undefined ? it.ready_qty : (it.ready === false ? 0 : it.qty));
        const blocked = !(cap > 0.0005);
        const partial = !blocked && cap < flt(it.qty) - 0.0005;
        // Everything already accounted for on this SO line, so the cap is
        // explainable rather than a number the user has to take on trust.
        const meta = [
            it.bom_no ? `${__('BOM')}: ${esc(it.bom_no)}` : '',
            `${__('Ordered')} ${fmt(it.so_qty)}`,
            flt(it.delivered_qty) > 0 ? `${__('delivered')} ${fmt(it.delivered_qty)}` : '',
            flt(it.already_qty) > 0 ? `${__('already on SCO')} ${fmt(it.already_qty)}` : ''
        ].filter(Boolean).join(' · ');

        const rm = (it.rm || []).map(r => {
            const short = flt(r.short) > 0.0005;
            const held = Object.keys(r.held_by || {});
            return `
            <div class="spo-rm-line">
                <span class="spo-rm-name">${esc(r.item_name || r.item_code)}</span>
                <span class="spo-rm-num">${fmt(r.qty_per_fg)} ${esc(r.uom || '')} / ${__('unit')}</span>
                <span class="spo-rm-num">${__('needs')} <b>${fmt(r.required)}</b></span>
                <span class="spo-rm-num ${short ? 'spo-bad' : 'spo-ok'}">
                    ${__('you may use')} ${fmt(r.available)}</span>
                ${short ? `<span class="spo-rm-num spo-bad"><b>${__('short')} ${fmt(r.short)}</b></span>` : ''}
                ${short && held.length ? `<span class="spo-rm-num" style="color:var(--text-muted);"><i class="fa fa-info-circle"></i> ${__('on the shelf, bought for')} ${held.map(so => `${esc(so)} (${fmt(r.held_by[so])})`).join(', ')} — ${__('stays with them')}</span>` : ''}
            </div>`;
        }).join('');

        // A blocked or partly-covered line names the material behind it right
        // on the row, so the reason is visible without expanding anything.
        const blocked_note = blocked ? `
            <div class="spo-blocked">
                <i class="fa fa-ban"></i>
                ${__('No raw material available yet')}${(it.blocked_on || []).length
                ? ' — ' + (it.blocked_on || []).map(esc).join(', ') : ''}
            </div>` : (partial ? `
            <div class="spo-blocked" style="color:var(--so-orange);">
                <i class="fa fa-exclamation-triangle"></i>
                ${__('Material on hand covers {0} of {1} — the rest stays claimable later',
                    [fmt(cap), fmt(it.qty)])}${(it.blocked_on || []).length
                        ? ' · ' + (it.blocked_on || []).map(esc).join(', ') : ''}
            </div>` : '');

        return `
        <tr data-i="${i}" class="${blocked ? 'spo-row-blocked' : ''}">
            <td class="spo-c">
                <input type="checkbox" class="spo-pick" data-i="${i}"
                       ${blocked ? 'disabled' : 'checked'}>
            </td>
            <td>
                <div class="spo-item">${esc(it.item_code)}</div>
                ${it.item_name && it.item_name !== it.item_code
                ? `<div class="spo-sub">${esc(it.item_name)}</div>` : ''}
                ${meta ? `<div class="spo-sub">${meta}</div>` : ''}
                ${blocked_note}
                ${rm ? `
                    <div class="spo-rm-toggle" data-i="${i}">
                        <i class="fa fa-flask"></i> ${__('Raw material')} (${(it.rm || []).length})
                        <i class="fa fa-caret-down"></i>
                    </div>
                    <div class="spo-rm" data-i="${i}" style="display:${blocked ? 'block' : 'none'};">${rm}</div>` : ''}
            </td>
            <td class="spo-r"><span class="spo-cap" data-i="${i}">${blocked ? '—' : fmt(cap)}</span>
                ${uom && !blocked ? `<div class="spo-sub">${esc(uom)}</div>` : ''}
                ${partial ? `<div class="spo-sub" title="${esc(__('Still outstanding on this line'))}">${__('of')} ${fmt(it.qty)}</div>` : ''}</td>
            <td class="spo-r">
                ${blocked ? `<span class="spo-sub">${__('blocked')}</span>` : `
                <input type="number" class="spo-qty" data-i="${i}"
                       value="${fmt(cap)}" min="0" max="${flt(cap)}" step="any">
                <div class="spo-err" data-i="${i}"></div>`}
            </td>
            <td class="spo-wh">${esc(it.warehouse || '')}</td>
        </tr>`;
    };

    const dialog = new frappe.ui.Dialog({
        title: __('Create Subcontract PO — {0}', [sales_order]),
        size: 'large',
        fields: [{ fieldtype: 'HTML', fieldname: 'picker' }],
        primary_action_label: __('Create Subcontract PO'),
        primary_action: () => {
            const chosen = [];
            let bad = false;
            dialog.$wrapper.find('.spo-pick:checked').each((n, el) => {
                const i = $(el).data('i');
                const it = items[i];
                const qty = flt(dialog.$wrapper.find(`.spo-qty[data-i="${i}"]`).val());
                const cap = cap_of(it);
                if (!(qty > 0) || qty > cap + 0.0005) { bad = true; return; }
                chosen.push({ item_code: it.item_code, qty: qty });
            });
            if (bad) {
                frappe.msgprint(__('Fix the highlighted quantities first.'));
                return;
            }
            if (!chosen.length) {
                frappe.msgprint(__('Select at least one item.'));
                return;
            }
            const create = () => {
                dialog.hide();
                frappe.call({
                    method: 'erp_dacsinc_custom.custom_script.make_subcontract_purchase_orders_bulk',
                    args: { sales_order: sales_order, items: chosen },
                    freeze: true,
                    freeze_message: __('Building Subcontract PO…'),
                    callback: (r) => {
                        if (!r.message) return;   // server threw; Frappe has shown the reason
                        frappe.model.sync(r.message);
                        // Unsaved draft — a new tab has no access to this tab's
                        // client-side cache and would render blank.
                        frappe.set_route('Form', r.message.doctype, r.message.name);
                        frappe.show_alert({
                            message: __('Pick the supplier, check the rates, then save.'),
                            indicator: 'blue'
                        }, 7);
                        if (on_done) on_done(r.message);
                    }
                });
            };
            create();
        },
        secondary_action_label: __('Cancel'),
        secondary_action: () => dialog.hide()
    });

    // Fully self-contained styling: this dialog opens from the Sales Order
    // form AND from the Order Flow dashboard, which load different
    // stylesheets — leaning on either page's table classes left it unstyled
    // on one and with unreadable headers on the other. Colours come from
    // Frappe's own desk variables so it follows the active theme.
    dialog.fields_dict.picker.$wrapper.html(`
        <style>
            .spo-wrap { font-size: 13px; color: var(--text-color, #1f272e); }
            .spo-note {
                display: flex; gap: 8px; align-items: flex-start;
                margin-bottom: 12px; padding: 10px 12px; border-radius: 8px;
                background: var(--bg-light-gray, #f4f5f6);
                color: var(--text-muted, #6c7680); line-height: 1.5; font-size: 12px;
            }
            .spo-card {
                border: 1px solid var(--border-color, #e2e6e9);
                border-radius: 8px; overflow: hidden;
            }
            .spo-tbl { width: 100%; border-collapse: collapse; }
            .spo-tbl th, .spo-tbl td { padding: 10px 12px; text-align: left; vertical-align: top; }
            .spo-tbl thead th {
                font-size: 11px; font-weight: 600; text-transform: uppercase;
                letter-spacing: .04em; white-space: nowrap;
                color: var(--text-muted, #6c7680);
                background: var(--bg-light-gray, #f4f5f6);
                border-bottom: 1px solid var(--border-color, #e2e6e9);
            }
            .spo-tbl tbody td { border-bottom: 1px solid var(--border-color, #e2e6e9); }
            .spo-tbl tbody tr:last-child td { border-bottom: 0; }
            .spo-tbl tbody tr:hover { background: var(--bg-light-gray, #fafbfc); }
            .spo-c { width: 42px; text-align: center !important; }
            .spo-r { text-align: right !important; white-space: nowrap; }
            th.spo-r { text-align: right !important; }
            .spo-wh { width: 170px; color: var(--text-muted, #6c7680); }
            .spo-item { font-weight: 600; }
            .spo-sub { font-size: 11px; color: var(--text-muted, #6c7680); margin-top: 3px; line-height: 1.45; }
            .spo-cap { font-weight: 600; }
            .spo-qty {
                width: 88px; text-align: right; padding: 5px 8px; font-size: 13px;
                border: 1px solid var(--border-color, #d1d8dd); border-radius: 6px;
                background: var(--control-bg, #fff); color: inherit;
            }
            .spo-qty:focus { outline: none; border-color: var(--primary, #2490ef); }
            .spo-qty.is-bad { border-color: var(--red-500, #e24c4c); background: var(--red-50, #fff5f5); }
            .spo-err { font-size: 10px; color: var(--red-500, #e24c4c); margin-top: 3px; min-height: 12px; }
            .spo-tbl input[type="checkbox"] { margin: 2px 0 0; cursor: pointer; }
            .spo-rm-toggle {
                display: inline-flex; gap: 5px; align-items: center; cursor: pointer;
                margin-top: 6px; font-size: 11px; font-weight: 600;
                color: var(--primary, #2490ef);
            }
            .spo-rm { margin-top: 6px; padding: 8px 10px; border-radius: 6px;
                      background: var(--bg-light-gray, #f7f8f9); }
            .spo-rm-line {
                display: flex; flex-wrap: wrap; gap: 10px; align-items: baseline;
                font-size: 11px; padding: 3px 0; color: var(--text-muted, #6c7680);
            }
            .spo-rm-name { min-width: 130px; font-weight: 600; color: var(--text-color, #1f272e); }
            .spo-rm-num { white-space: nowrap; }
            .spo-ok { color: var(--green-600, #28a745); }
            .spo-bad { color: var(--red-500, #e24c4c); }
            .spo-row-blocked { background: var(--bg-light-gray, #fbfbfc); }
            .spo-row-blocked .spo-item { color: var(--text-muted, #6c7680); }
            .spo-blocked {
                display: inline-flex; gap: 5px; align-items: center; margin-top: 5px;
                font-size: 11px; font-weight: 600; color: var(--red-500, #e24c4c);
            }
            .spo-foot {
                display: flex; justify-content: space-between; align-items: center;
                margin-top: 10px; font-size: 12px; color: var(--text-muted, #6c7680);
            }
            .spo-foot b { color: var(--text-color, #1f272e); }
        </style>
        <div class="spo-wrap">
            <div class="spo-note">
                <i class="fa fa-info-circle" style="margin-top:2px;"></i>
                <span>${__('Can Make is what the raw material on hand covers right now — the whole line where everything is in stock, a smaller batch where only part of it is. Lower a qty to order less; whatever is left stays claimable once more material arrives.')}</span>
            </div>
            <div class="spo-card">
                <table class="spo-tbl">
                    <thead><tr>
                        <th class="spo-c"><input type="checkbox" class="spo-pick-all" checked></th>
                        <th>${__('Item')}</th>
                        <th class="spo-r">${__('Can Make')}</th>
                        <th class="spo-r">${__('Qty to Order')}</th>
                        <th>${__('Warehouse')}</th>
                    </tr></thead>
                    <tbody>${items.map(row_html).join('')}</tbody>
                    <tfoot><tr style="font-weight:700;background:var(--bg-light-gray,#f4f5f6);">
                        <td></td>
                        <td>${__('Total')} · <span class="spo-tfoot-cnt"></span></td>
                        <td class="spo-r">${fmt(items.reduce((s, it) => s + cap_of(it), 0))}</td>
                        <td class="spo-r"><span class="spo-tfoot-qty"></span></td>
                        <td></td>
                    </tr></tfoot>
                </table>
            </div>
            <div class="spo-foot">
                <span>${__('Lower a qty for a partial Subcontract PO.')}</span>
                <span class="spo-summary"></span>
            </div>
        </div>`);

    const $w = dialog.$wrapper;
    const refresh_summary = () => {
        let n = 0, total = 0, bad = false;
        $w.find('.spo-pick:checked').each((i, el) => {
            const idx = $(el).data('i');
            const $q = $w.find(`.spo-qty[data-i="${idx}"]`);
            const qty = flt($q.val());
            // Cap on what material actually covers right now, not the full
            // outstanding qty — see ready_qty in _rm_ready_for_sco.
            const it = items[idx];
            const cap = cap_of(it);
            const invalid = !(qty > 0) || qty > cap + 0.0005;
            $q.toggleClass('is-bad', invalid);
            $w.find(`.spo-err[data-i="${idx}"]`).text(
                invalid ? (qty > cap ? __('max {0}', [fmt(cap)]) : __('must be > 0')) : '');
            if (invalid) bad = true; else { n += 1; total += qty; }
        });
        // Unchecked rows must never keep a stale error showing.
        $w.find('.spo-pick:not(:checked)').each((i, el) => {
            const idx = $(el).data('i');
            $w.find(`.spo-qty[data-i="${idx}"]`).removeClass('is-bad');
            $w.find(`.spo-err[data-i="${idx}"]`).text('');
        });
        $w.find('.spo-summary').html(n
            ? __('{0} item(s) · total qty <b>{1}</b>', [n, fmt(total)])
            : __('Nothing selected'));
        $w.find('.spo-tfoot-cnt').text(__('{0} item(s)', [n]));
        $w.find('.spo-tfoot-qty').text(fmt(total));
        dialog.get_primary_btn().prop('disabled', bad || n === 0);
    };

    $w.find('.spo-pick-all').on('change', function () {
        $w.find('.spo-pick:not(:disabled)').prop('checked', $(this).is(':checked'));
        refresh_summary();
    });
    $w.on('change input', '.spo-qty', refresh_summary);
    $w.on('change', '.spo-pick', refresh_summary);
    $w.on('click', '.spo-rm-toggle', function () {
        const i = $(this).data('i');
        $w.find(`.spo-rm[data-i="${i}"]`).toggle();
    });

    refresh_summary();
    dialog.show();
};


/**
 * Subcontracting Purchase Order for a BOM / job-work finished good.
 * The server builds it in the shape this company already uses (service item on the
 * row, finished good in fg_item) and hands back an unsaved draft to review.
 */
function so_make_subcontract_po(so_name, item_code, qty) {
    frappe.confirm(
        __('Create a Subcontracting Purchase Order for {0} (Qty: {1})?', [esc(item_code), flt(qty)]),
        () => {
            frappe.call({
                method: 'erp_dacsinc_custom.custom_script.make_subcontract_purchase_order',
                args: { sales_order: so_name, item_code: item_code, qty: qty },
                freeze: true,
                freeze_message: __('Building Subcontract PO…'),
                callback: (r) => {
                    if (!r.message) return;   // server threw; Frappe has shown the reason
                    frappe.model.sync(r.message);
                    // Unsaved draft — a new tab has no access to this tab's
                    // client-side cache and would render blank.
                    frappe.set_route('Form', r.message.doctype, r.message.name);
                    frappe.show_alert({
                        message: __('Review the supplier and rate, then save.'),
                        indicator: 'blue'
                    }, 7);
                }
            });
        }
    );
}

/**
 * Save any edited quantities on a DRAFT Pick List and submit it, straight from
 * the "Picked (This SO)" modal — saves opening the Pick List form.
 */
function so_submit_pick_list(pick_list, pair_key) {
    let invalid = false;
    const over_max = [];
    // Keyed by the Pick List Item row name, never a plain array: a Pick List
    // that was reviewed earlier (e.g. the per-item "Picked (This SO)" modal,
    // then again from the widget's "Pick Lists" button) can leave more than
    // one matching input in the DOM at once if a prior dialog wasn't fully
    // torn down — scoping to the CURRENTLY open dialog and deduplicating by
    // row is what keeps the submitted total from silently adding them up.
    const rows_by_item = new Map();

    const $scope = (so_active_dialog && so_active_dialog.$wrapper) ? so_active_dialog.$wrapper : $(document);
    $scope.find('.so-qty-in').each((i, inp) => {
        if (inp.dataset.pick !== pick_list) return;
        const qty = flt(inp.value);
        const max_qty = flt(inp.max);
        if (!(qty > 0)) invalid = true;
        // The qty a Pick List line was created with is the most that was ever
        // actually available/picked for it — a draft can only be reduced from
        // there, never raised, or the line would promise stock nothing behind
        // it reserved.
        if (max_qty && qty > max_qty) {
            over_max.push({ item: inp.dataset.item || inp.dataset.row, max: max_qty });
        }
        rows_by_item.set(inp.dataset.row, { pick_list_item: inp.dataset.row, qty: qty });
    });

    const rows = Array.from(rows_by_item.values());

    if (!rows.length) {
        frappe.msgprint(__('Nothing to submit on this Pick List.'));
        return;
    }
    if (invalid) {
        frappe.msgprint(__('Quantity must be greater than zero.'));
        return;
    }
    if (over_max.length) {
        const lines = over_max.map(o => `<li>${esc(o.item)} — max <b>${flt(o.max)}</b></li>`).join('');
        frappe.msgprint({
            title: __('Quantity too high'),
            indicator: 'red',
            message: __('You can only reduce a Pick List quantity, never raise it — it was already picked at this amount:')
                + `<ul style="margin-top:6px;">${lines}</ul>`
        });
        return;
    }

    const total = rows.reduce((s, r) => s + r.qty, 0);
    frappe.confirm(
        __('Submit Pick List <b>{0}</b>, picking a total of <b>{1}</b>?', [esc(pick_list), flt(total)])
        + `<br><small class="text-muted">${__('Submitting reserves this stock and cannot be undone without cancelling. Anything short of the allocated qty stays visible on the Pick List as picked-vs-allocated.')}</small>`,
        () => {
            frappe.call({
                method: 'erp_dacsinc_custom.custom_script.update_and_submit_pick_list',
                // The edited figure is what was PICKED: the line keeps its
                // allocated qty and picked_qty records the short pick, so
                // "88 allocated, 80 picked" survives on the document.
                args: { pick_list: pick_list, rows: rows, submit: 1, qty_means: 'picked' },
                freeze: true,
                freeze_message: __('Submitting Pick List…'),
                callback: (r) => {
                    if (!r.message) return;   // server threw; Frappe has shown the error
                    frappe.show_alert({
                        message: __('Pick List {0} submitted.', [r.message.name]),
                        indicator: 'green'
                    }, 5);
                    if (typeof cur_frm !== 'undefined' && cur_frm) {
                        generate_stock_overview_table(cur_frm, () => {
                            if (pair_key) {
                                show_details_modal(pair_key, 'picked');
                            } else {
                                frappe.call({
                                    method: 'erp_dacsinc_custom.order_flow_api.get_pick_lists_for_so',
                                    args: { sales_order: cur_frm.doc.name }
                                }).then(res => {
                                    show_so_picklists_modal(cur_frm, res.message || []);
                                });
                            }
                        });
                    }
                }
            });
        }
    );
}

// Submit a draft Pick List straight from its "Next Action" cell — a proper
// confirmation dialog, then submit in place, never a redirect away from the
// Sales Order. No qty edit here (rows: []) — open the Pick List itself first
// if the quantity needs adjusting before submitting.
// pick_lists: one Pick List name, or several joined by "," (every draft of one line).
function so_confirm_submit_pick_list(pick_lists, line_label) {
    const names = [...new Set(String(pick_lists || '').split(',').map(x => x.trim()).filter(Boolean))];
    if (!names.length) {
        frappe.msgprint(__('No draft Pick List found for this line.'));
        return;
    }
    // Show what is on them before asking — the items and quantities, not only the ids.
    Promise.all(names.map(n => frappe.call({
        method: 'erp_dacsinc_custom.order_flow_api.get_pick_list_rows',
        args: { pick_list: n },
    }).then(r => ({ name: n, lines: (r && r.message) || [] }), () => ({ name: n, lines: [] }))))
        .then(found => so_confirm_submit_pick_list_ask(found, line_label));
}

function so_confirm_submit_pick_list_ask(found, line_label) {
    const many = found.length > 1;
    const rows = [];
    let total = 0, uom = '';
    found.forEach(f => f.lines.forEach(l => {
        total += flt(l.qty);
        uom = uom || l.uom || l.stock_uom || '';
        rows.push(`<tr>
            ${many ? `<td>${esc(f.name)}</td>` : ''}
            <td>${so_item_cell(l.item_code, l.item_name)}</td>
            <td>${flt(l.qty)} ${esc(l.uom || l.stock_uom || '')}</td>
            <td>${esc(l.warehouse || '')}</td>
        </tr>`);
    }));
    const items_html = rows.length ? `
        <table class="so-table" style="margin-top:8px;">
            <thead><tr>${many ? `<th>${__('Pick List')}</th>` : ''}<th>${__('Item')}</th><th>${__('Qty')}</th><th>${__('Warehouse')}</th></tr></thead>
            <tbody>${rows.join('')}</tbody>
            ${many ? `<tfoot><tr><td colspan="2">${__('Total')}</td><td>${flt(total)} ${esc(uom)}</td><td></td></tr></tfoot>` : ''}
        </table>` : '';
    const names = found.map(f => f.name);
    const title = many
        ? __('Submit these {0} Pick Lists?', [names.length])
        : __('Submit Pick List <b>{0}</b>?', [esc(names[0])]);
    // Wrapped in .so-modal: the table header colours are defined there (white text on blue), so a
    // plain confirm box showed white on white.
    frappe.confirm(
        `<div class="so-modal">${title}${line_label ? ` <span class="so-chip">${esc(line_label)}</span>` : ''}`
        + items_html
        + `<br><small class="text-muted">${__('Submitting reserves the stock and cannot be undone without cancelling. Open the Pick List first if the quantity needs adjusting.')}</small></div>`,
        () => {
            const done = [];
            const next = (i) => {
                if (i >= names.length) {
                    if (done.length) frappe.show_alert({ message: __('Pick List {0} submitted.', [done.join(', ')]), indicator: 'green' }, 5);
                    if (typeof cur_frm !== 'undefined' && cur_frm) generate_stock_overview_table(cur_frm);
                    return;
                }
                frappe.call({
                    method: 'erp_dacsinc_custom.custom_script.update_and_submit_pick_list',
                    args: { pick_list: names[i], rows: [], submit: 1 },
                    freeze: true,
                    freeze_message: __('Submitting Pick List {0}…', [names[i]]),
                    callback: (r) => {
                        if (!r.message) return next(names.length);   // server threw; Frappe showed why — stop here
                        done.push(r.message.name);
                        next(i + 1);
                    },
                    error: () => next(names.length),
                });
            };
            next(0);
        }
    );
}

/**
 * make_purchase_order needs `selected_items` as a real argument; the generic
 * mapper endpoint drops it into frappe.flags, so call the method directly and
 * route to the returned draft ourselves.
 */
function so_make_purchase_order(so_name, item_code, qty) {
    frappe.call({
        method: 'erpnext.selling.doctype.sales_order.sales_order.make_purchase_order',
        args: {
            source_name: so_name,
            selected_items: [{ item_code: item_code }]
        },
        freeze: true,
        freeze_message: __('Creating Purchase Order…'),
        callback: (r) => {
            if (!r.message) {
                frappe.msgprint(__('Could not build a Purchase Order for {0}. Check that it is a purchase item with a pending quantity.', [item_code]));
                return;
            }
            const doc = frappe.model.sync(r.message)[0];

            // ERPNext's own mapper has no idea this item is already partly
            // covered by stock, a Pick List or a Delivery Note — it only
            // tracks "how much of this SO line has ever been put on a PO",
            // so a line nothing has been ordered for yet maps at its FULL
            // original qty even when most of it already shipped straight
            // from stock. Cap it back down to the shortfall this action was
            // actually raised for (only when there's exactly one mapped row
            // for this item — a split across warehouses/rates is ERPNext's
            // own call to make, not something to guess at by overwriting).
            const matches = (doc.items || []).filter(it => it.item_code === item_code);
            if (qty != null && matches.length === 1 && flt(matches[0].qty) !== flt(qty)) {
                const row = matches[0];
                row.qty = flt(qty);
                if (row.conversion_factor) row.stock_qty = flt(qty) * flt(row.conversion_factor);
                if (row.rate) row.amount = flt(qty) * flt(row.rate);
            }

            so_show_mapped_doc_preview(doc, {
                preview_title: __('Review Purchase Order'),
                confirm_label: __('Create Purchase Order')
            });
        }
    });
}

/**
 * Create a bulk Pick List covering multiple eligible items.
 */
function create_pick_list_for_bulk(frm, items, total_qty) {
    if (!items || !items.length) {
        frappe.msgprint(__('No eligible items for bulk Pick List.'));
        return;
    }

    const item_lines = items.map(x =>
        `<li>${esc(x.item_code)} — <b>${flt(x.total_eligible_pick_qty)}</b> ${esc(x.stock_uom || '')}`
        + `${x.warehouse ? ` <span class="text-muted">from ${esc(x.warehouse)}</span>` : ''}</li>`
    ).join('');

    // Every eligible Sales Order line, so the draft covers exactly what the button counted.
    const line_items = [];
    items.forEach(x => (x.so_lines || []).forEach(l => line_items.push({
        sales_order_item: l.so_item_name,
        item_code: x.item_code,
        qty: flt(l.unpicked_qty)
    })));

    frappe.confirm(
        `Create a bulk Pick List for <b>${Math.floor(total_qty)}</b> units across <b>${items.length}</b> item(s)`
        + ` on <b>${esc(frm.doc.name)}</b>?`
        + `<ul class="dacs-item-list" style="margin-top:8px; font-size:12px; max-height:180px; overflow:auto;">${item_lines}</ul>`
        + `<small class="text-muted">This will create draft Pick Lists immediately without leaving the page.</small>`,
        () => so_open_pick_list_draft(frm.doc.name, line_items)
    );
}


// ================================================================
//  SECTION 8: DETAIL MODALS
// ================================================================

/**
 * Generic detail modal — called from inline onclick buttons.
 * pair_key: the "ITEM_CODE||BOM" key of the cached row (a bare item_code also works).
 * type: 'stock_details' | 'incoming_docs' | 'picked' | 'rm_stock_details'
 * extra: for 'rm_stock_details', the raw material's item_code within this row's rm_items_status.
 */
function show_details_modal(pair_key, type, extra) {
    const d = get_cached_stock_row(pair_key);
    if (!d) {
        frappe.msgprint(__('Stock data not loaded yet. Please refresh the table.'));
        return;
    }

    const item_code = d.item_code || String(pair_key || '').split('||')[0];
    const heading = `${item_code}${d.item_name && d.item_name !== item_code ? ` — ${d.item_name}` : ''}`;

    let title = '';
    let body_html = '';

    if (type === 'stock_details') {
        title = `Stock Details — ${heading}`;

        const wh_rows = (d.warehouse_stock || []).map(w => `
            <tr>
                <td>${link_id_name('Warehouse', w.warehouse)}</td>
                <td>${so_qty(w.actual_qty, flt(w.actual_qty) > 0 ? 'pos' : null)}</td>
            </tr>`).join('');

        const rcpt_rows = (d.completed_receipt_docs || []).map(r => {
            const is_sc = flt(r.is_subcontracted) === 1;
            const rcpt_id = r.pr_name || r.sr_name;
            const rcpt_dt = r.pr_name ? 'Purchase Receipt' : 'Subcontracting Receipt';
            return `
            <tr>
                <td>${link_id_name(rcpt_dt, rcpt_id, r.item_name)}</td>
                <td class="so-meta">${fmt_date(r.posting_date)}</td>
                <td class="so-meta">${r.supplier ? esc(r.supplier) : em_dash()}</td>
                <td>${link_id_name('Purchase Order', r.po_name)}</td>
                <td class="so-meta">${r.warehouse ? esc(r.warehouse) : em_dash()}</td>
                <td>${so_qty(r.received_qty)}</td>
                <td>${is_sc ? `<span class="so-chip so-chip--sc">Subcontract</span>` : `<span class="so-micro">Standard</span>`}</td>
            </tr>`;
        }).join('');

        // Not yet posted to stock — explains a lower-than-expected Available
        // Stock when goods have physically shown up but the Receipt itself
        // is still a draft.
        const draft_rcpt_rows = (d.draft_receipt_docs || []).map(r => {
            const rcpt_id = r.pr_name || r.sr_name;
            const rcpt_dt = r.pr_name ? 'Purchase Receipt' : 'Subcontracting Receipt';
            return `
            <tr>
                <td>${link_id_name(rcpt_dt, rcpt_id)}</td>
                <td class="so-meta">${fmt_date(r.posting_date)}</td>
                <td class="so-meta">${r.supplier ? esc(r.supplier) : em_dash()}</td>
                <td>${link_id_name('Purchase Order', r.po_name)}</td>
                <td>${so_qty(r.qty)}</td>
                <td>${so_doc_status('Draft')}</td>
            </tr>`;
        }).join('');

        const is_bulk_ctx = !!(window.cur_frm && cur_frm.doc && cur_frm.doc.custom_is_bulk_order);
        const free_fg = d.rm_procurement_status && d.rm_procurement_status.fg_free_stock != null
            ? flt(d.rm_procurement_status.fg_free_stock) : flt(d.total_available_stock);
        const stats_list = is_bulk_ctx ? [
            { label: 'Free stock', value: free_fg, unit: d.stock_uom, tone: 'pos' },
        ] : [
            { label: 'Total available', value: flt(d.total_available_stock), unit: d.stock_uom },
            { label: 'For this SO', value: flt(d.received_for_so_qty || 0), tone: 'pos' },
            { label: 'General stock', value: flt(d.general_stock_qty || 0), tone: 'info' },
            { label: 'Reserved by others', value: flt(d.picked_for_others_qty || 0) + flt(d.draft_qty_for_others || 0) + flt(d.picked_submitted_other_rows || 0) + flt(d.picked_draft_other_rows || 0), tone: 'warn' }
        ];
        body_html = so_stats(stats_list)
            + (is_bulk_ctx ? '' : so_section('Warehouse stock', `
            <table class="so-table">
                <thead><tr><th>Warehouse</th><th>Qty</th></tr></thead>
                <tbody>${wh_rows}</tbody>
                ${wh_rows ? `<tfoot><tr><td class="so-num">Total · ${(d.warehouse_stock || []).length} warehouse(s)</td><td>${so_qty((d.warehouse_stock || []).reduce((s, w) => s + flt(w.actual_qty), 0))}</td></tr></tfoot>` : ''}
            </table>`, wh_rows))
            + so_section('Completed receipts against this SO', `
            <table class="so-table">
                <thead><tr><th>Receipt</th><th>Date</th><th>Supplier</th><th>Against PO</th><th>Warehouse</th><th>Qty</th><th>Type</th></tr></thead>
                <tbody>${rcpt_rows}</tbody>
                ${rcpt_rows ? `<tfoot><tr><td colspan="5" class="so-num">Total · ${(d.completed_receipt_docs || []).length} receipt(s)</td><td>${so_qty((d.completed_receipt_docs || []).reduce((s, r) => s + flt(r.received_qty), 0))}</td><td></td></tr></tfoot>` : ''}
            </table>`, rcpt_rows)
            + so_section('Draft receipts — not yet posted', `
            <table class="so-table">
                <thead><tr><th>Receipt</th><th>Date</th><th>Supplier</th><th>Against PO</th><th>Qty</th><th>Status</th></tr></thead>
                <tbody>${draft_rcpt_rows}</tbody>
                ${draft_rcpt_rows ? `<tfoot><tr><td colspan="4" class="so-num">Total · ${(d.draft_receipt_docs || []).length} draft(s)</td><td>${so_qty((d.draft_receipt_docs || []).reduce((s, r) => s + flt(r.qty), 0))}</td><td></td></tr></tfoot>` : ''}
            </table>`, draft_rcpt_rows, 'Goods may physically be on the dock — not counted in the stock above')
            + so_embroidery_trips_section(d, item_code);

    } else if (type === 'incoming_docs') {
        title = `Incoming Documents — ${heading}`;

        const docs = d.incoming_stock || [];
        const doc_rows = docs.map(doc => {
            const is_ewo = doc.doc_type === 'Embroidery Work Order';
            const party = is_ewo
                ? link_name_id('Supplier', doc.jobber_id, doc.jobber_name || doc.info)
                : link_name_id('Supplier', doc.supplier, doc.supplier_name || doc.info);
            const note = flt(doc.is_subcontracted) === 1
                ? `<div style="margin-top:4px;"><span class="so-chip so-chip--sc">Subcontract</span></div>
                   ${doc.production_stage ? `<div class="so-micro" style="color:var(--so-info);">${esc(doc.production_stage)}</div>` : ''}${so_sco_links(doc)}`
                : (is_ewo
                    ? `<div class="so-micro" style="margin-top:4px;">${esc(doc.stage || 'In process')}</div>`
                    : `<div class="so-micro" style="margin-top:4px;">Standard</div>`);
            return `
            <tr>
                <td><span class="so-micro">${esc(doc.doc_type || '—')}</span></td>
                <td>
                    ${link_id_name(doc.doc_type, doc.name, doc.item_name)}
                    ${doc.po_ref ? `<div class="so-micro">against ${link_id_name('Purchase Order', doc.po_ref)}</div>` : ''}
                </td>
                <td>${party}</td>
                <td>
                    ${so_qty(doc.pending_qty || 0, 'warn')}
                    ${doc.ordered_qty != null ? `<div class="so-micro" style="margin-top:2px;">${flt(doc.received_qty || 0)} of ${flt(doc.ordered_qty)} received</div>` : ''}
                </td>
                <td class="so-meta">${fmt_date(doc.expected_delivery_date || doc.date)}</td>
                <td class="so-meta">${doc.warehouse ? esc(doc.warehouse) : em_dash()}</td>
                <td>${so_doc_status(doc.status)}${note}</td>
            </tr>`;
        }).join('')
            // Draft POs for this SO commit nothing (not yet submitted, excluded
            // from total_incoming_qty), but belong in this same list so they are
            // never the only thing invisible here — the Draft pill is the
            // indication, same as every other row's real status.
            + (d.draft_purchase_orders || []).map(po => `
            <tr>
                <td><span class="so-micro">Purchase Order</span></td>
                <td>${link_id_name('Purchase Order', po.name)}</td>
                <td>${link_name_id('Supplier', po.supplier, po.supplier_name || po.info)}</td>
                <td>${so_qty(po.qty || 0)}</td>
                <td class="so-meta">${fmt_date(po.expected_delivery_date || po.date)}</td>
                <td class="so-meta">${po.warehouse ? esc(po.warehouse) : em_dash()}</td>
                <td>${so_doc_status('Draft')}</td>
            </tr>`).join('');

        // POs feeding general stock / other orders — same item, different demand.
        const other_rows = (d.other_po_list || []).map(po => `
            <tr>
                <td>${link_id_name('Purchase Order', po.name)}</td>
                <td>${link_name_id('Supplier', po.supplier, po.supplier_name || po.info)}</td>
                <td>${po.sales_order
                ? link_id_name('Sales Order', po.sales_order, po.so_customer_name)
                : `<span class="so-micro">General stock</span>`}</td>
                <td>
                    ${so_qty(po.pending_qty || 0)}
                    ${po.ordered_qty != null ? `<div class="so-micro" style="margin-top:2px;">${flt(po.received_qty || 0)} of ${flt(po.ordered_qty)} received</div>` : ''}
                </td>
                <td class="so-meta">${fmt_date(po.expected_delivery_date)}</td>
                <td>${so_doc_status(po.status)}${flt(po.is_subcontracted) === 1
                ? `<div style="margin-top:4px;"><span class="so-chip so-chip--sc">Subcontract</span></div>
                   ${po.production_stage ? `<div class="so-micro" style="color:var(--so-info);">${esc(po.production_stage)}</div>` : ''}${so_sco_links(po)}`
                : `<div class="so-micro" style="margin-top:4px;">${__('Purchase (ready-made)')}</div>`}</td>
            </tr>`).join('');

        const rcpt_rows = (d.completed_receipt_docs || []).map(r => `
            <tr>
                <td>${link_id_name(r.pr_name ? 'Purchase Receipt' : 'Subcontracting Receipt', r.pr_name || r.sr_name)}</td>
                <td class="so-meta">${r.supplier ? esc(r.supplier) : em_dash()}</td>
                <td>${link_id_name('Purchase Order', r.po_name)}</td>
                <td>${so_qty(r.received_qty, 'pos')}</td>
                <td class="so-meta">${fmt_date(r.posting_date)}</td>
            </tr>`).join('');

        // Material Requests: the step before a PO exists. This section's own
        // subtitle says "Requested but not yet on a Purchase Order" — an MR
        // that has since been fully ordered (pending_qty reaches 0, whatever
        // its own status now reads — Ordered, Partially Received, Received…)
        // has left that state, and its Purchase Order/receipt already has
        // its own row further down. Left unfiltered, a fully-received MR sat
        // here forever, e.g. MAT-MR-2026-00046: Requested 10, Ordered 10,
        // Not yet ordered 0, Status "Received" — a MR that is done, still
        // listed as if it were outstanding.
        const mr_rows = (d.material_requests || []).filter(m => flt(m.pending_qty) > 0.001).map(m => {
            const pending = flt(m.pending_qty);
            const ordered = flt(m.ordered_qty);
            return `
            <tr>
                <td>${link_id_name('Material Request', m.name)}</td>
                <td><span class="so-micro">${esc(m.material_request_type || '')}</span></td>
                <td>${so_qty(m.qty || 0)}</td>
                <td>${so_qty(ordered, ordered > 0 ? 'info' : null)}</td>
                <td>${so_qty(pending, pending > 0 ? 'warn' : null)}</td>
                <td class="so-meta">${fmt_date(m.schedule_date || m.date)}</td>
                <td>
                    ${so_doc_status(m.status)}
                    ${pending > 0
                    ? `<div style="margin-top:4px;">${so_cmd_btn(`so_make_po_from_mr('${js_str(m.name)}')`, 'shopping-cart', 'Order', true)}</div>`
                    : ''}
                </td>
            </tr>`;
        }).join('')
            // Draft MRs commit nothing (not yet submitted, excluded from
            // total_mr_pending_qty) — listed here too so the Draft pill is the
            // indication, not a separate hidden-away place.
            + (d.draft_material_requests || []).map(m => `
            <tr>
                <td>${link_id_name('Material Request', m.name)}</td>
                <td><span class="so-micro">${esc(m.material_request_type || '')}</span></td>
                <td>${so_qty(m.qty || 0)}</td>
                <td>${em_dash()}</td>
                <td>${so_qty(m.qty || 0, 'warn')}</td>
                <td class="so-meta">${fmt_date(m.schedule_date || m.date)}</td>
                <td>${so_doc_status('Draft')}</td>
            </tr>`).join('');

        // Other open orders still needing this item (custom_script._other_so_demand_by_item) — for
        // production planning: what they still want against what is on other POs. Display only.
        const demand = d.other_so_demand || [];
        const dem_to_pick = demand.reduce((s, r) => s + flt(r.to_pick), 0);
        const dem_picked = demand.reduce((s, r) => s + flt(r.picked) + flt(r.picked_draft), 0);
        const dem_pending = demand.reduce((s, r) => s + flt(r.pending), 0);
        const demand_rows = demand.map(r => `
            <tr>
                <td>${link_id_name('Sales Order', r.sales_order, r.customer_name)}
                    <div class="so-micro">${fmt_date(r.transaction_date)}</div>
                    ${so_pl_merch_html(r)}</td>
                <td class="so-meta">${fmt_date(r.delivery_date)}</td>
                <td>${so_qty(r.ordered)}</td>
                <td>${so_qty(r.delivered, flt(r.delivered) > 0 ? 'pos' : null)}</td>
                <td>${so_qty(flt(r.picked) + flt(r.picked_draft), (flt(r.picked) + flt(r.picked_draft)) > 0 ? 'info' : null)}
                    ${flt(r.picked_draft) > 0 ? `<div class="so-micro" style="color:var(--so-orange);">${flt(r.picked_draft)} ${__('on a draft Pick List')}</div>` : ''}
                    ${(r.pick_lists || []).map(pl => `<div style="margin-top:4px;">${link_id_name('Pick List', pl.name)}
                        <span class="so-micro">${flt(pl.qty)}${flt(pl.docstatus) === 0 ? ' · ' + __('draft') : ''}</span>${so_pl_people_html(pl, true)}</div>`).join('')}</td>
                <td>${so_qty(r.to_pick, flt(r.to_pick) > 0 ? 'warn' : null)}</td>
                <td>${so_doc_status(r.status)}</td>
            </tr>`).join('');
        const other_buy = (d.other_po_list || []).filter(p => !p.is_draft && flt(p.is_subcontracted) !== 1).reduce((s, p) => s + flt(p.pending_qty), 0);
        const other_make = (d.other_po_list || []).filter(p => !p.is_draft && flt(p.is_subcontracted) === 1).reduce((s, p) => s + flt(p.pending_qty), 0);
        const plan_note = demand.length
            ? `<div class="so-micro" style="margin:-4px 0 10px;font-size:12px;">
                <b>${__('Other orders still to pick')}: ${flt(dem_to_pick)}</b> ${d.stock_uom ? esc(d.stock_uom) : ''}
                (${demand.length === 1 ? __('1 order') : __('{0} orders', [demand.length])}, ${__('{0} not delivered, {1} already on a Pick List', [flt(dem_pending), flt(dem_picked)])})
                &middot; ${__('Coming on other POs')}: ${flt(other_buy)} ${__('ready-made')} + ${flt(other_make)} ${__('subcontract')}
               </div>`
            : '';

        // Planning sum for this item: what every open order still needs against what is free now and on
        // the way. fg_pending_to_cover / fg_free_stock already take picks and holds off the same way the
        // other orders' "still to pick" does, so the parts add up. Display only — the row's shortfall
        // and buttons use their own figures.
        const rps = d.rm_procurement_status || {};
        const need_this = flt(rps.fg_pending_to_cover || 0);
        const need_total = need_this + flt(dem_to_pick);
        const free_now = flt(rps.fg_free_stock || 0);
        const coming_this = flt(d.total_incoming_qty || 0);
        const coming_other = flt(d.total_other_po_qty || 0);
        const supply_total = free_now + coming_this + coming_other;
        const net = flt(supply_total - need_total, 3);
        const mr_open = flt(d.total_mr_pending_qty || 0);
        const drafts_qty = (d.draft_purchase_orders || []).reduce((s, p) => s + flt(p.qty), 0) + flt(d.total_other_po_qty_draft || 0);
        const uom = d.stock_uom ? ` ${esc(d.stock_uom)}` : '';
        const pl_line = (label, v, tone) => `<div style="display:flex;justify-content:space-between;gap:12px;padding:2px 0;">
            <span>${label}</span><b style="${tone ? `color:var(--so-${tone});` : ''}">${flt(v)}${uom}</b></div>`;
        const verdict = net < 0
            ? `<div style="background:#fdecea;color:#b42318;border-radius:6px;padding:8px 10px;font-weight:700;">
                 <i class="fa fa-exclamation-triangle"></i> ${__('Short by {0} — produce / buy {0} more', [`${flt(-net)}${uom}`])}
                 ${mr_open > 0 ? `<div class="so-micro" style="font-weight:400;color:inherit;">${__('{0} more is requested on a Material Request (not ordered yet)', [`${flt(mr_open)}${uom}`])}${mr_open >= -net ? ` — ${__('enough once it is ordered')}` : ''}</div>` : ''}
               </div>`
            : `<div style="background:#e7f6ec;color:#166534;border-radius:6px;padding:8px 10px;font-weight:700;">
                 <i class="fa fa-check-circle"></i> ${net > 0
                ? __('Covered — {0} left over after every open order', [`${flt(net)}${uom}`])
                : __('Exactly covered — nothing left over')}
                 <div class="so-micro" style="font-weight:400;color:inherit;">${__('No more production needed for the open orders')}</div>
               </div>`;
        const plan_box = `<div class="so-modal__section">
            <div class="so-modal__h">${__('Production plan for this item')} <small>${__('all open orders against stock and everything on the way')}</small></div>
            <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:12px;margin-bottom:10px;">
                <div style="border:1px solid var(--border-color,#e2e8f0);border-radius:6px;padding:8px 12px;">
                    <div class="so-micro" style="font-weight:700;margin-bottom:4px;">${__('NEEDED')}</div>
                    ${pl_line(__('This order — still to cover'), need_this)}
                    ${pl_line(__('Other orders — still to pick ({0})', [demand.length]), dem_to_pick)}
                    <div style="border-top:1px dashed var(--border-color,#cbd5e1);margin-top:4px;"></div>
                    ${pl_line(`<b>${__('Total needed')}</b>`, need_total, need_total > 0 ? 'orange' : null)}
                </div>
                <div style="border:1px solid var(--border-color,#e2e8f0);border-radius:6px;padding:8px 12px;">
                    <div class="so-micro" style="font-weight:700;margin-bottom:4px;">${__('AVAILABLE / COMING')}</div>
                    ${pl_line(__('Free stock now'), free_now)}
                    ${pl_line(__('Coming for this order (POs / EWOs)'), coming_this)}
                    ${pl_line(__('Coming on other POs ({0} ready-made + {1} subcontract)', [flt(other_buy), flt(other_make)]), coming_other)}
                    <div style="border-top:1px dashed var(--border-color,#cbd5e1);margin-top:4px;"></div>
                    ${pl_line(`<b>${__('Total available / coming')}</b>`, supply_total, 'green')}
                </div>
            </div>
            ${verdict}
            ${drafts_qty > 0 ? `<div class="so-micro" style="margin-top:6px;color:var(--so-orange);"><i class="fa fa-file-o"></i> ${__('{0} more on draft POs — not counted until submitted', [`${flt(drafts_qty)}${uom}`])}</div>` : ''}
        </div>`;

        body_html = so_stats([
            { label: 'Pending for this SO', value: flt(d.total_incoming_qty || 0), unit: d.stock_uom, tone: 'warn' },
            { label: 'Requested (MR)', value: flt(d.total_mr_pending_qty || 0) },
            { label: 'On other POs', value: flt(d.total_other_po_qty || 0) },
            { label: 'Other orders to pick', value: flt(dem_to_pick), tone: dem_to_pick > 0 ? 'warn' : null },
            { label: 'Already received', value: (d.completed_receipt_docs || []).reduce((s, r) => s + flt(r.received_qty), 0), tone: 'pos' }
        ])
            + plan_box
            + so_section('Material Requests', `
            <table class="so-table">
                <thead><tr><th>Material Request</th><th>Type</th><th>Requested</th><th>Ordered</th><th>Not yet ordered</th><th>Needed by</th><th>Status</th></tr></thead>
                <tbody>${mr_rows}</tbody>
                ${mr_rows ? (() => {
                    const open_mrs = (d.material_requests || []).filter(m => flt(m.pending_qty) > 0.001);
                    const draft_mrs = d.draft_material_requests || [];
                    const req_sum = open_mrs.reduce((s, m) => s + flt(m.qty), 0) + draft_mrs.reduce((s, m) => s + flt(m.qty), 0);
                    const ord_sum = open_mrs.reduce((s, m) => s + flt(m.ordered_qty), 0);
                    const pen_sum = open_mrs.reduce((s, m) => s + flt(m.pending_qty), 0) + draft_mrs.reduce((s, m) => s + flt(m.qty), 0);
                    return `<tfoot><tr><td colspan="2" class="so-num">Total · ${open_mrs.length + draft_mrs.length} MR(s)</td><td>${so_qty(req_sum)}</td><td>${so_qty(ord_sum)}</td><td>${so_qty(pen_sum)}</td><td colspan="2"></td></tr></tfoot>`;
                })() : ''}
            </table>`, mr_rows, 'Requested but not yet on a Purchase Order')
            + so_section('Pending for this Sales Order', `
            <table class="so-table">
                <thead><tr><th>Type</th><th>Document</th><th>Supplier / Jobber</th><th>Pending</th><th>Expected</th><th>Warehouse</th><th>Status</th></tr></thead>
                <tbody>${doc_rows || '<tr><td colspan="7" class="so-empty">Nothing on order for this Sales Order.</td></tr>'}</tbody>
                ${(docs.length + (d.draft_purchase_orders || []).length) ? `<tfoot><tr><td colspan="3" class="so-num">Total · ${docs.length + (d.draft_purchase_orders || []).length} document(s)</td><td>${so_qty(docs.reduce((s, x) => s + flt(x.pending_qty), 0) + (d.draft_purchase_orders || []).reduce((s, x) => s + flt(x.qty), 0))}</td><td colspan="3"></td></tr></tfoot>` : ''}
            </table>`, true)
            + so_section('Other &amp; general Purchase Orders', `
            <table class="so-table">
                <thead><tr><th>Purchase Order</th><th>Supplier</th><th>Reserved for</th><th>Pending</th><th>Expected</th><th>Status</th></tr></thead>
                <tbody>${other_rows}</tbody>
                ${other_rows ? `<tfoot><tr><td colspan="3" class="so-num">Total · ${(d.other_po_list || []).length} PO(s)</td><td>${so_qty((d.other_po_list || []).reduce((s, x) => s + flt(x.pending_qty), 0))}</td><td colspan="2"></td></tr></tfoot>` : ''}
            </table>`, other_rows, 'Not reserved for this order')
            + so_section('Other orders waiting for this item', plan_note + `
            <table class="so-table">
                <thead><tr><th>Sales Order</th><th>Delivery by</th><th>Ordered</th><th>Delivered</th><th>On Pick List</th><th>Still to pick</th><th>Status</th></tr></thead>
                <tbody>${demand_rows}</tbody>
                ${demand_rows ? `<tfoot><tr><td colspan="2" class="so-num">Total · ${demand.length} order(s)</td><td>${so_qty(demand.reduce((s, r) => s + flt(r.ordered), 0))}</td><td>${so_qty(demand.reduce((s, r) => s + flt(r.delivered), 0))}</td><td>${so_qty(dem_picked)}</td><td>${so_qty(dem_to_pick)}</td><td></td></tr></tfoot>` : ''}
            </table>`, demand_rows, 'Other open Sales Orders with this item — for planning production')
            + so_section('Already received against this SO', `
            <table class="so-table">
                <thead><tr><th>Receipt</th><th>Supplier</th><th>Against PO</th><th>Qty</th><th>Date</th></tr></thead>
                <tbody>${rcpt_rows}</tbody>
                ${rcpt_rows ? `<tfoot><tr><td colspan="3" class="so-num">Total · ${(d.completed_receipt_docs || []).length} receipt(s)</td><td>${so_qty((d.completed_receipt_docs || []).reduce((s, r) => s + flt(r.received_qty), 0))}</td><td></td></tr></tfoot>` : ''}
            </table>`, rcpt_rows)
            + so_embroidery_trips_section(d, item_code)
            + so_section('Draft receipts — not yet posted', `
            <table class="so-table">
                <thead><tr><th>Receipt</th><th>Supplier</th><th>Against PO</th><th>Qty</th><th>Date</th><th>Status</th></tr></thead>
                <tbody>${(d.draft_receipt_docs || []).map(r => `
                    <tr>
                        <td>${link_id_name(r.pr_name ? 'Purchase Receipt' : 'Subcontracting Receipt', r.pr_name || r.sr_name)}</td>
                        <td class="so-meta">${r.supplier ? esc(r.supplier) : em_dash()}</td>
                        <td>${link_id_name('Purchase Order', r.po_name)}</td>
                        <td>${so_qty(r.qty)}</td>
                        <td class="so-meta">${fmt_date(r.posting_date)}</td>
                        <td>${so_doc_status('Draft')}</td>
                    </tr>`).join('')}</tbody>
                ${(d.draft_receipt_docs || []).length ? `<tfoot><tr><td colspan="3" class="so-num">Total · ${(d.draft_receipt_docs || []).length} draft(s)</td><td>${so_qty((d.draft_receipt_docs || []).reduce((s, r) => s + flt(r.qty), 0))}</td><td colspan="2"></td></tr></tfoot>` : ''}
            </table>`, (d.draft_receipt_docs || []).length, 'Goods may physically be on the dock — not counted as incoming or received');

    } else if (type === 'picked') {
        title = `Pick Lists (This SO) — ${heading}`;

        const docs = d.picked_for_this_so_details || [];
        let has_draft = false;

        const doc_rows = docs.map(doc => {
            const submitted = flt(doc.docstatus) === 1;
            if (!submitted) has_draft = true;

            // Draft rows are editable in place: change the qty and submit without
            // leaving the Sales Order.
            const qty_cell = submitted
                ? so_qty(doc.qty || 0)
                : `<input type="number" class="so-qty-in" min="0" max="${flt(doc.qty || 0)}" step="any"
                          value="${flt(doc.qty || 0)}"
                          data-pick="${esc(doc.pick_list_name)}"
                          data-row="${esc(doc.pick_list_item || '')}"
                          data-item="${esc(item_code)}"
                          title="Edit the quantity to pick down, then Submit — it cannot go above ${flt(doc.qty || 0)}, what was already picked">`;

            // Submitted: Revert to Draft while no Delivery Note is made from it
            // (e.g. submitted by mistake, now needed for embroidery); once a DN
            // exists it says so. Draft held at an embroidery jobber: the big
            // AT JOBBER label instead of Submit.
            const held = flt(doc.embroidery_hold_qty) > 0.001;
            const action_cell = submitted
                ? (doc.revertable
                    ? so_cmd_btn(`so_revert_pick_list('${js_str(doc.pick_list_name)}')`, 'undo', 'Revert to Draft')
                    : ((doc.delivery_notes || []).length
                        ? `<span class="so-micro" title="${esc(__('A Delivery Note is made from this Pick List — it can no longer go back to draft.'))}"><i class="fa fa-lock"></i> On ${esc(doc.delivery_notes.join(', '))} — can't revert</span>`
                        : `<span class="so-micro">—</span>`))
                : (held
                    ? _so_embroidery_hold_html(doc)
                    : so_cmd_btn(`so_submit_pick_list('${js_str(doc.pick_list_name)}','${js_str(pair_key)}')`,
                        'check', 'Submit', true));

            const other_items = doc.other_items || [];
            // Submit acts on the whole Pick List document, not just this row —
            // whoever clicks Submit here must see every other item riding
            // along with it. The item this modal was opened for is tagged so
            // it's never ambiguous which row is "the one you're viewing" once
            // it's sitting in a list next to items that look just like it.
            const other_items_row = other_items.length > 0 ? `
            <tr>
                <td colspan="7" style="padding-top:0;">
                    <div class="so-hint" style="color:var(--so-orange); margin-top:0;">
                        <i class="fa fa-exclamation-triangle"></i>
                        This Pick List has ${other_items.length + 1} items — Submit acts on the whole document.
                        ${submitted ? '' : 'Adjust any quantity below before submitting:'}
                    </div>
                    <table class="so-table" style="margin-top:4px;">
                        <thead><tr><th>Item</th><th>Warehouse</th><th>Qty</th>${submitted ? '<th>Picked</th>' : ''}</tr></thead>
                        <tbody>
                            <tr class="is-highlighted">
                                <td>${link_id_name('Item', item_code, d.item_name)} <span class="so-chip so-chip--ok">Viewing this item</span></td>
                                <td class="so-meta">${doc.warehouse ? esc(doc.warehouse) : em_dash()}</td>
                                <td>${so_qty(doc.qty || 0)}</td>
                                ${submitted ? `<td>${so_qty(doc.picked_qty || 0, flt(doc.picked_qty) > 0 ? 'info' : null)}</td>` : ''}
                            </tr>
                            ${other_items.map(oi => {
                // Same edit-in-place pattern as this item's own Qty column
                // above — one Submit reads every .so-qty-in on the page for
                // this Pick List, so editing another item's qty here is
                // picked up by that same click, not a separate action.
                const oi_qty_cell = submitted
                    ? so_qty(oi.qty || 0)
                    : `<input type="number" class="so-qty-in" min="0" max="${flt(oi.qty || 0)}" step="any"
                                              value="${flt(oi.qty || 0)}"
                                              data-pick="${esc(doc.pick_list_name)}"
                                              data-row="${esc(oi.pick_list_item || '')}"
                                              data-item="${esc(oi.item_code)}"
                                              title="Edit the quantity to pick down, then Submit — it cannot go above ${flt(oi.qty || 0)}, what was already picked">`;
                return `
                                <tr>
                                    <td>${link_id_name('Item', oi.item_code, oi.item_name)}</td>
                                    <td class="so-meta">${oi.warehouse ? esc(oi.warehouse) : em_dash()}</td>
                                    <td>${oi_qty_cell}</td>
                                    ${submitted ? `<td>${so_qty(oi.picked_qty || 0, flt(oi.picked_qty) > 0 ? 'info' : null)}</td>` : ''}
                                </tr>`;
            }).join('')}
                        </tbody>
                    </table>
                </td>
            </tr>` : '';

            return `
            <tr>
                <td>${link_id_name('Pick List', doc.pick_list_name, doc.customer_name || doc.customer)}</td>
                <td>
                    <span class="so-pill ${submitted ? 'so-pill--dn' : 'so-pill--draft'}">
                        ${submitted ? 'Submitted' : 'Draft'}
                    </span>
                    ${doc.pick_status ? `<div class="so-micro">${esc(doc.pick_status)}</div>` : ''}
                </td>
                <td class="so-meta">${doc.warehouse ? esc(doc.warehouse) : em_dash()}</td>
                <td>${qty_cell}</td>
                <td>${so_qty(doc.picked_qty || 0, flt(doc.picked_qty) > 0 ? 'info' : null)}</td>
                <td>
                    <div class="so-meta">${esc(doc.delivery_status || '—')}</div>
                    <div class="so-micro">${flt(doc.per_delivered || 0).toFixed(0)}% delivered</div>
                </td>
                <td>${action_cell}</td>
            </tr>${other_items_row}`;
        }).join('');

        body_html = so_stats([
            { label: 'Submitted', value: flt(d.picked_submitted_qty_so_actual || 0), unit: d.stock_uom, tone: 'info' },
            { label: 'Draft', value: flt(d.picked_draft_qty_raw !== undefined ? d.picked_draft_qty_raw : d.picked_draft_qty_so || 0) },
            { label: 'Delivered', value: flt(d.delivered_qty || 0), tone: 'pos' },
            { label: 'Required', value: flt(d.required_qty || 0) }
        ])
            + (flt(d.stale_pick_qty || 0) > 0
                ? `<p class="so-hint" style="color:var(--so-orange);">
                 <i class="fa fa-exclamation-triangle"></i>
                 ${flt(d.stale_pick_qty)} of this line was delivered without going through the Pick List,
                 so the Pick List below is still open. Cancel or close it to release the reservation.
               </p>`
                : '')
            + so_section('Pick Lists on this Sales Order', `
            <table class="so-table">
                <thead><tr><th>Pick List</th><th>Status</th><th>Warehouse</th><th>Qty</th><th>Picked</th><th>Delivery</th><th>Action</th></tr></thead>
                <tbody>${doc_rows || '<tr><td colspan="7" class="so-empty">No pick lists found.</td></tr>'}</tbody>
                ${doc_rows ? `<tfoot><tr style="font-weight:700;"><td colspan="3" class="text-right">${__('Total')} · ${docs.length} ${__('pick lists')}</td><td>${so_qty(docs.reduce((s, x) => s + flt(x.qty), 0))}</td><td>${so_qty(docs.reduce((s, x) => s + flt(x.picked_qty), 0))}</td><td colspan="2"></td></tr></tfoot>` : ''}
            </table>`, true)
            + (has_draft
                ? `<p class="so-hint"><i class="fa fa-pencil"></i>
                 Edit a draft quantity above and hit Submit — no need to open the Pick List.</p>`
                : '')
            + so_embroidery_trips_section(d, item_code);

    } else if (type === 'rm_stock_details') {
        const rm_item = ((d.rm_procurement_status || {}).rm_items_status || []).find(r => r.rm_code === extra);
        if (!rm_item) {
            frappe.msgprint(__('Raw material stock data not loaded yet. Please refresh the table.'));
            return;
        }
        const rm_heading = `${rm_item.rm_code}${rm_item.rm_name && rm_item.rm_name !== rm_item.rm_code ? ` — ${rm_item.rm_name}` : ''}`;
        title = `Stock Details — ${rm_heading}`;

        const wh_rows = (rm_item.rm_stock_breakdown || []).map(w => `
            <tr>
                <td>${link_id_name('Warehouse', w.warehouse)}</td>
                <td>${so_qty(w.actual_qty, flt(w.actual_qty) > 0 ? 'pos' : null)}</td>
            </tr>`).join('');

        body_html = so_stats([
            { label: 'Counted (VV Puram - IND)', value: flt(rm_item.rm_available_stock || 0), unit: rm_item.rm_uom }
        ])
            + so_section('Warehouse stock (all locations)', `
            <table class="so-table">
                <thead><tr><th>Warehouse</th><th>Qty</th></tr></thead>
                <tbody>${wh_rows}</tbody>
                ${wh_rows ? `<tfoot><tr style="font-weight:700;"><td class="text-right">${__('Total')} · ${(rm_item.rm_stock_breakdown || []).length} ${__('warehouses')}</td><td>${so_qty((rm_item.rm_stock_breakdown || []).reduce((s, w) => s + flt(w.actual_qty), 0))}</td></tr></tfoot>` : ''}
            </table>`, wh_rows, 'Only the VV Puram - IND row above counts toward this order\'s Raw Material calculations.');
    }

    so_open_modal(title, body_html);
}

/**
 * Show conflict details modal for items picked by other Sales Orders.
 */
function show_picked_others_details_modal(pair_key) {
    const d = get_cached_stock_row(pair_key);

    if (!d) {
        frappe.msgprint(__('Stock data not loaded yet. Please refresh the table.'));
        return;
    }
    if (!Array.isArray(d.conflict_details) || !d.conflict_details.length) {
        frappe.msgprint(__('No conflict data available for this item.'));
        return;
    }

    const item_code = d.item_code || String(pair_key || '').split('||')[0];
    const heading = `${item_code}${d.item_name && d.item_name !== item_code ? ` — ${d.item_name}` : ''}`;

    const submitted_qty = flt(d.picked_for_others_qty || 0);
    const draft_qty = flt(d.draft_qty_for_others || 0);

    const rows = d.conflict_details.map(c => {
        const is_submitted = flt(c.docstatus) === 1;
        // held_qty is what the other order is still holding — already-delivered
        // quantity has been netted off server-side.
        const blocked_qty = flt(c.held_qty !== undefined ? c.held_qty
            : (is_submitted ? c.picked_qty : c.qty) || 0);
        return `
        <tr>
            <td>${link_id_name('Pick List', c.pick_list_name)}${so_pl_people_html(c)}</td>
            <td>${link_id_name('Sales Order', c.sales_order)}</td>
            <td>${link_name_id('Customer', c.so_customer || c.customer, c.so_customer_name || c.customer_name)}</td>
            <td class="so-meta">${fmt_date(c.so_delivery_date)}</td>
            <td class="so-meta">${c.warehouse ? esc(c.warehouse) : em_dash()}</td>
            <td>
                <span class="so-pill ${is_submitted ? 'so-pill--blocked' : 'so-pill--draft'}">
                    ${is_submitted ? 'Submitted' : 'Draft'}
                </span>
                ${c.pick_status ? `<div class="so-micro">${esc(c.pick_status)}</div>` : ''}
            </td>
            <td>${so_qty(blocked_qty, is_submitted ? 'bad' : 'warn')}</td>
        </tr>`;
    }).join('');

    const needed_here = flt(d.required_qty || 0) - flt(d.delivered_qty || 0);

    so_open_modal(`Stock Conflicts — ${heading}`,
        `<p class="so-modal__lead">These Pick Lists on other Sales Orders are holding the stock this order needs.</p>`
        + so_stats([
            { label: 'Total stock', value: flt(d.total_available_stock || 0), unit: d.stock_uom },
            { label: 'Held (submitted)', value: submitted_qty, tone: 'bad' },
            { label: 'Held (draft)', value: draft_qty, tone: 'warn' },
            { label: 'Needed here', value: needed_here }
        ])
        + so_section('Who is holding it', `
            <table class="so-table">
                <thead><tr>
                    <th>Pick List</th><th>Sales Order</th><th>Customer</th><th>Delivery date</th>
                    <th>Warehouse</th><th>Status</th><th>Held</th>
                </tr></thead>
                <tbody>${rows}</tbody>
                <tfoot><tr>
                    <td colspan="6" class="so-num">Total held</td>
                    <td>${submitted_qty + draft_qty}</td>
                </tr></tfoot>
            </table>`, true)
        + `<p class="so-hint"><i class="fa fa-lightbulb-o" style="margin-top:2px;"></i>
             <span>Cancel or reduce a draft Pick List above to release stock back to this order — ask a person shown under it.</span></p>`);
}


// ================================================================
//  SECTION 9: UTILITY
// ================================================================

// No local flt(): this file is loaded as a plain script (Sales Order form, Order Flow page),
// so a top-level `function flt` replaced Frappe's global flt for the whole desk. Frappe's
// flt(value, precision) takes the same arguments and also reads "42,784.00" correctly;
// a parseFloat copy turned it into 42 in every number field after this file loaded.

// Whom to ask about another order's Pick List (server: pick_people.py) — who made it, the
// order's merchandiser, and who can really reduce its qty / delete it (Frappe's own permission
// check per user, merchandiser scope included). `no_merch`: the merchandiser
// is already shown on the row (Other orders waiting).
function so_pl_people_html(r, no_merch) {
    if (!r || r.pl_created_by === undefined) return '';
    const bits = [];
    if (r.pl_created_by) bits.push(`${__('Created by')} <b>${esc(r.pl_created_by)}</b>`);
    if (!no_merch) bits.push(so_pl_merch_text(r));
    const ed = r.can_edit || [], dl = r.can_delete || [];
    // submitted: reducing means Revert to Draft / Cancel (cancel right), deleting means cancel + delete
    const ed_lbl = r.submitted ? __('Can revert & reduce qty') : __('Can reduce qty');
    const who = [ed.length ? `${ed_lbl}: ${ed.map(esc).join(', ')}` : '',
    dl.length ? `${__('Can delete')}: ${dl.map(esc).join(', ')}` : ''].filter(Boolean).join(' · ');
    return `<div class="so-micro" style="margin-top:2px;"><i class="fa fa-user"></i> ${bits.join(' · ')}</div>`
        + (who ? `<div class="so-micro text-muted">${who}</div>` : '');
}
function so_pl_merch_text(r) {
    return r.any_merchandiser
        ? `${__('Merchandiser')}: <i>${__('none assigned — any merchandiser can open it')}</i>`
        : `${__('Merchandiser')} <b>${esc(r.merchandiser)}</b>`;
}
function so_pl_merch_html(r) {
    return r && r.merchandiser !== undefined
        ? `<div class="so-micro"><i class="fa fa-user"></i> ${so_pl_merch_text(r)}</div>` : '';
}

function so_format_currency(val, currency) {
    if (val === undefined || val === null) return '--';
    return frappe.format(val, { fieldtype: 'Currency', options: currency || undefined });
}

// Escape a value for safe output inside HTML text / attributes.
function esc(val) {
    if (val === undefined || val === null) return '';
    return String(val)
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;')
        .replace(/'/g, '&#39;');
}

// Escape a value used as a single-quoted argument inside an inline onclick="".
// Two layers: JS string escaping first, then HTML attribute escaping — item codes
// here legitimately contain quotes, #, / and &.
function js_str(val) {
    return String(val === undefined || val === null ? '' : val)
        .replace(/\\/g, '\\\\')
        .replace(/'/g, "\\'")
        .replace(/&/g, '&amp;')
        .replace(/"/g, '&quot;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;');
}

function doctype_route(doctype) {
    return String(doctype || '').toLowerCase().trim().replace(/\s+/g, '-');
}

// Document reference: the ID is the link, the human-readable title sits under it.
// Use for transactions (PO / Pick List / Delivery Note / Receipt …).
function link_id_name(doctype, id, title) {
    if (!id) return em_dash();
    // Embroidery Work Orders are internal: shown by number, never linked.
    if (doctype === 'Embroidery Work Order') {
        const show_t = title && String(title).trim() && String(title).trim() !== String(id).trim();
        return `<b>${esc(id)}</b>` + (show_t ? `<div class="so-micro so-truncate" title="${esc(title)}">${esc(title)}</div>` : '');
    }
    const url = `/app/${doctype_route(doctype)}/${encodeURIComponent(id)}`;
    const show = title && String(title).trim() && String(title).trim() !== String(id).trim();
    return `<a class="so-link" href="${url}" target="_blank" title="${esc(doctype)}: ${esc(id)}">${esc(id)}</a>`
        + (show ? `<div class="so-micro so-truncate" title="${esc(title)}">${esc(title)}</div>` : '');
}

// Master reference: the readable name is the link text, the ID sits under it.
// Use for Customer / Supplier / Item / Warehouse.
function link_name_id(doctype, id, name) {
    if (!id && !name) return em_dash();
    if (!id) return esc(name);
    const url = `/app/${doctype_route(doctype)}/${encodeURIComponent(id)}`;
    const show = name && String(name).trim() && String(name).trim() !== String(id).trim();
    return `<a class="so-link so-truncate" href="${url}" target="_blank"
               title="${esc(doctype)}: ${esc(id)}">${esc(show ? name : id)}</a>`
        + (show ? `<div class="so-micro">${esc(id)}</div>` : '');
}

// Dates arriving from the server are raw (YYYY-MM-DD) — never print them unformatted.
// dd-mmm-yyyy everywhere in this dashboard (matches of_date in order_flow.js),
// regardless of the site's own date_format setting.
function fmt_date(val) {
    if (!val) return '--';
    try {
        const date_str = String(val).split(' ')[0];
        if (typeof moment !== 'undefined') {
            const d = moment(date_str);
            if (d.isValid()) return d.format('DD-MMM-YYYY');
        }
        return frappe.datetime.str_to_user(date_str) || '--';
    } catch (e) {
        return esc(val);
    }
}

function em_dash() {
    return '<span class="so-val--zero">—</span>';
}

// A quantity. Zero is always muted — a bright green 0 is noise, not information.
// tone: 'pos' | 'warn' | 'bad' | 'info' | null.   size: 'lg' | null.
function so_qty(val, tone, size) {
    const n = flt(val);
    const cls = ['so-val'];
    if (size === 'lg') cls.push('so-val--lg');
    if (!n) cls.push('so-val--zero');
    else if (tone) cls.push(`so-val--${tone}`);
    return `<div class="${cls.join(' ')}">${val === undefined || val === null ? 0 : val}</div>`;
}

// A Pick List row holding qty out at a Full Piece embroidery jobber — see
// so_embroidery.py / get_pick_lists_for_so's embroidery_hold_qty /
// embroidery_ewo. Shared by show_so_picklists_modal and the Order Flow
// dashboard's own picklist rendering (of_embroidery_hold_html), so the
// wording is identical everywhere a Pick List shows up.
function _so_embroidery_hold_html(row) {
    return `<div style="display:inline-block; background:#6b21a8; color:#fff; border-radius:6px; padding:6px 10px; font-weight:700; font-size:12px; line-height:1.35;"
                  title="Cannot submit until this comes back from the jobber.">
        <i class="fa fa-magic"></i> AT JOBBER — ${flt(row.embroidery_hold_qty)} sent for embroidery
        <div style="font-weight:500; font-size:11px;">Cannot submit until received back</div>
    </div>`;
}

// Submitted Pick List back to draft (cancel + amend) — offered only while no
// Delivery Note is made from it (see so_embroidery.revert_pick_list_to_draft).
window.so_revert_pick_list = function (pl) {
    frappe.confirm(__('Bring Pick List {0} back to draft? It is cancelled and amended as a new draft with the same qty.', [pl]), () => {
        frappe.call({
            method: 'erp_dacsinc_custom.so_embroidery.revert_pick_list_to_draft',
            args: { pick_list: pl }, freeze: true, freeze_message: __('Reverting Pick List…')
        }).then(r => {
            if (!r.message) return;
            frappe.show_alert({ message: __('{0} is back in draft as {1}', [pl, r.message]), indicator: 'green' }, 6);
            $('.modal:visible').modal('hide');
            if (typeof cur_frm !== 'undefined' && cur_frm && cur_frm.doctype === 'Sales Order') generate_stock_overview_table(cur_frm);
        });
    });
};

// Embroidery history for one Pick List row / one item: a flag
// ("Embroidery: sent 5 · back 3 · 2 at jobber") and one line per trip, kept
// after the goods come back so the Pick List always shows where its qty went.
// Rows come from so_embroidery._trip (embroidery_history).
function so_embroidery_history_html(hist) {
    hist = hist || [];
    if (!hist.length) return '';
    const sent = hist.reduce((a, t) => a + flt(t.sent), 0);
    const back = hist.reduce((a, t) => a + flt(t.received), 0);
    const out = Math.max(0, sent - back);
    const f = (n) => flt(n, 2).toFixed(2).replace(/\.00$/, '');
    const flag = out > 0.001
        ? `<span class="so-chip" style="background:#f3e8ff; color:#6b21a8; font-weight:600;"><i class="fa fa-magic"></i> Embroidery: sent ${f(sent)} · back ${f(back)} · ${f(out)} at jobber</span>`
        : `<span class="so-chip" style="background:#dcfce7; color:#166534; font-weight:600;"><i class="fa fa-check"></i> Embroidery: sent ${f(sent)} · all back</span>`;
    const lines = hist.map(t => `<div class="so-micro" style="margin-top:2px;">
            <b>${esc(t.ewo)}</b>
            ${t.date ? esc(frappe.datetime.str_to_user(t.date)) : ''}${t.jobber ? ` · ${esc(t.jobber)}` : ''}:
            sent ${f(t.sent)} → back ${f(t.received)}${flt(t.at_jobber) > 0.001 ? ` <b style="color:#6b21a8;">(${f(t.at_jobber)} at jobber)</b>` : ' ✓'}
            ${so_ewo_thumbs(t.attachments, t.ewo)}
        </div>`).join('');
    return `<div style="margin-top:4px;">${flag}${lines}</div>`;
}
window.so_embroidery_history_html = so_embroidery_history_html;

// Embroidery Work Order print (same print format the Order Flow dashboard uses).
window.so_print_ewo = function (names) {
    names = [].concat(names || []).filter(Boolean);
    if (!names.length) return;
    const common = `doctype=${encodeURIComponent('Embroidery Work Order')}`
        + `&format=${encodeURIComponent('Embroidery Work Order Print Format')}`
        + `&no_letterhead=1&letterhead=${encodeURIComponent('No Letterhead')}&_lang=${frappe.boot.lang}`;
    window.open(names.length === 1
        ? `/api/method/frappe.utils.print_format.download_pdf?${common}&name=${encodeURIComponent(names[0])}`
        : `/api/method/frappe.utils.print_format.download_multi_pdf?${common}&name=${encodeURIComponent(JSON.stringify(names))}`,
        '_blank');
};

// Receive (part of) one embroidery trip back — asks the qty, posts it through
// purchase_order.create_full_piece_receipt (which also releases the Pick
// List hold), then refreshes the widget.
// A line may come back with a few extra: up to sent + Admin Settings › Embroidery Receive Allowance %, the
// same rule as the other receive prompts (purchase_order.js po_ewo_rx_html). `on_done` runs after receiving.
window.so_receive_embroidery = function (ewo, ewo_item, max_qty, sales_order, on_done) {
    frappe.call({
        method: 'erp_dacsinc_custom.purchase_order.get_ewo_details', args: { name: ewo }, freeze: true
    }).then(res => {
        const m = res.message || {};
        const row = (m.items || []).find(x => x.name === ewo_item);
        if (!row) { frappe.msgprint(__('This line is no longer on {0}. Refresh and try again.', [ewo])); return; }
        const pct = flt(m.embroidery_receive_allowance_percent, 2);
        const sent = flt(row.ordered_qty), received = flt(row.received_qty);
        const cap = sent * (1 + pct / 100);
        const allowed = Number.isInteger(sent) ? Math.floor(cap + 1e-6) : flt(cap, 2);
        const at_jobber = flt(Math.max(0, sent - received), 3), can_receive = flt(Math.max(0, allowed - received), 3);
        const td = (v, bold) => `<td class="text-right"${bold ? ' style="font-weight:700;"' : ''}>${v}</td>`;
        const th = (v) => `<th class="text-right">${v}</th>`;
        const extra_html = (q) => q - at_jobber > 0.0005
            ? `<span style="color:#c2410c;font-weight:600;">${__('Receiving {0} more than was sent (within the allowance).', [flt(q - at_jobber, 2)])}</span>` : '';
        let d = null;   // read by onchange, which can fire while the prompt is being built
        d = frappe.prompt([{
            fieldtype: 'HTML', fieldname: 'info', options: `
                <div style="margin-bottom:8px;padding:8px 10px;border-radius:6px;background:#f4f5f7;font-size:12px;line-height:1.5;">${pct > 0
                    ? __('Receive allowance <b>{0}%</b> (Admin Settings › Embroidery Receive Allowance): the jobber may return up to {0}% more than was sent.', [pct])
                    : __('No receive allowance (Admin Settings › Embroidery Receive Allowance is 0) — at most what was sent can be received.')}</div>
                <table class="table table-sm table-bordered" style="font-size:12px;">
                    <thead><tr class="bg-light"><th>${__('Item')}</th>${th(__('Sent'))}${th(pct > 0 ? __('Allowed (+{0}%)', [pct]) : __('Allowed'))}${
                        th(__('Received'))}${th(__('At Jobber'))}${th(__('Can Receive'))}</tr></thead>
                    <tbody><tr><td>${esc(row.item_code)}</td>${td(sent)}${td(allowed)}${td(received)}${td(at_jobber, 1)}${td(can_receive)}</tr></tbody>
                </table>`
        }, {
            fieldtype: 'Float', fieldname: 'qty', label: __('Qty received back from the jobber'),
            default: at_jobber, reqd: 1, description: ' ',
            onchange: () => d && d.fields_dict.qty.set_description(extra_html(flt(d.get_value('qty'))))
        }],
        (v) => {
            if (!(flt(v.qty) > 0) || flt(v.qty) > can_receive + 0.0005) {
                frappe.msgprint(__('Receive between 0 and {0}.', [can_receive])); return;
            }
            frappe.call({
                method: 'erp_dacsinc_custom.purchase_order.create_full_piece_receipt',
                args: { ewo_name: ewo, items_data: JSON.stringify([{ name: ewo_item, qty: flt(v.qty) }]) },
                freeze: true, freeze_message: __('Receiving…')
            }).then(() => {
                frappe.show_alert({ message: __('{0} received back on {1}', [flt(v.qty), ewo]), indicator: 'green' });
                $('.modal:visible').modal('hide');
                if (typeof cur_frm !== 'undefined' && cur_frm && cur_frm.doc && cur_frm.doc.name === sales_order) generate_stock_overview_table(cur_frm);
                if (on_done) on_done();
            });
        }, __('Receive from Embroidery — {0}', [ewo]), __('Receive'));
    });
};

// "Embroidery — sent & received" section for the Incoming Documents dialog:
// every trip of this item on this order, finished ones included, each with
// Receive (while anything is out) and Print, plus Print All.
function so_embroidery_trips_section(d, item_code) {
    const hist = d.embroidery_history || [];
    if (!hist.length) return '';
    const f = (n) => flt(n, 2).toFixed(2).replace(/\.00$/, '');
    const all = hist.map(t => t.ewo);
    const rows = hist.map(t => `
        <tr>
            <td>${link_id_name('Embroidery Work Order', t.ewo)}${so_ewo_thumbs(t.attachments, t.ewo)}</td>
            <td class="so-meta">${t.jobber ? esc(t.jobber) : em_dash()}</td>
            <td class="so-meta">${t.date ? fmt_date(t.date) : em_dash()}</td>
            <td>${so_qty(t.sent)}</td>
            <td>${so_qty(t.received, 'pos')}</td>
            <td>${flt(t.at_jobber) > 0.001 ? `<b style="color:#6b21a8;">${f(t.at_jobber)}</b>` : so_pill('ready', 'check', 'All back')}</td>
            <td style="white-space:nowrap;">
                ${flt(t.at_jobber) > 0.001
            ? `<button class="so-btn so-btn--primary" onclick="so_receive_embroidery('${js_str(t.ewo)}','${js_str(t.ewo_item || '')}',${flt(t.at_jobber)},'${js_str(t.sales_order || '')}')"><i class="fa fa-download"></i> ${__('Receive')}</button>` : ''}
                <button class="so-btn" onclick="so_print_ewo('${js_str(t.ewo)}')"><i class="fa fa-print"></i> ${__('Print')}</button>
            </td>
        </tr>`).join('');
    return so_section('Embroidery — sent &amp; received', `
        <div style="text-align:right; margin-bottom:6px;">
            <button class="so-btn" onclick='so_print_ewo(${JSON.stringify(all).replace(/'/g, "&#39;")})'><i class="fa fa-print"></i> ${__('Print All')} (${all.length})</button>
        </div>
        <table class="so-table">
            <thead><tr><th>Embroidery Work Order</th><th>Jobber</th><th>Sent on</th><th>Sent</th><th>Received</th><th>At Jobber</th><th>Action</th></tr></thead>
            <tbody>${rows}</tbody>
            <tfoot><tr style="font-weight:700;">
                <td colspan="3" class="text-right">${__('Total')} · ${hist.length} ${__('trips')}</td>
                <td>${so_qty(hist.reduce((s, t) => s + flt(t.sent), 0))}</td>
                <td>${so_qty(hist.reduce((s, t) => s + flt(t.received), 0), 'pos')}</td>
                <td>${f(hist.reduce((s, t) => s + flt(t.at_jobber), 0))}</td>
                <td></td>
            </tr></tfoot>
        </table>`, true, 'Every trip for this item, including finished ones');
}

/**
 * Embroidery history for one item of one order: every Full Piece trip sent
 * from this order (EWO, date, jobber, sent, back, still at jobber), and — for
 * a trip still out — its next action right here: Receive (so_receive_embroidery), the
 * same purchase_order.create_full_piece_receipt the Job Work tab uses, which
 * also releases the Pick List hold. Finished trips stay listed as ✓ Received.
 */
window.so_show_embroidery_history = function (sales_order, item_code) {
    frappe.call({
        method: 'erp_dacsinc_custom.so_embroidery.get_so_fp_embroidery_items',
        args: { sales_order: sales_order }, freeze: true
    }).then(r => {
        const it = ((r.message || {}).items || []).find(x => x.item_code === item_code) || {};
        const hist = it.embroidery_history || [];
        const f = (n) => flt(n, 2).toFixed(2).replace(/\.00$/, '');
        const rows = hist.map((t, i) => `
            <tr>
                <td><b>${esc(t.ewo)}</b>
                    <div class="so-micro">${t.date ? esc(frappe.datetime.str_to_user(t.date)) : ''}${t.jobber ? ' · ' + esc(t.jobber) : ''}</div>
                    ${so_ewo_thumbs(t.attachments, t.ewo)}</td>
                <td class="text-right">${f(t.sent)}</td>
                <td class="text-right">${f(t.received)}</td>
                <td class="text-right" style="font-weight:700; color:${flt(t.at_jobber) > 0.001 ? '#6b21a8' : '#166534'};">${f(t.at_jobber)}</td>
                <td style="width:190px;">${flt(t.at_jobber) > 0.001
                ? `<div style="display:flex; gap:4px;">
                           <button class="so-btn so-btn--primary so-emb-recv-btn" data-i="${i}"><i class="fa fa-download"></i> ${__('Receive')}</button>
                       </div>`
                : `<span class="so-pill so-pill--ready"><i class="fa fa-check"></i> ${__('Received')}</span>`}
                    <button class="so-btn" style="margin-top:4px;" onclick="so_print_ewo('${js_str(t.ewo)}')"><i class="fa fa-print"></i> ${__('Print')}</button></td>
            </tr>`).join('');
        const sent = hist.reduce((a, t) => a + flt(t.sent), 0);
        const back = hist.reduce((a, t) => a + flt(t.received), 0);
        const d = new frappe.ui.Dialog({
            title: __('Embroidery History — {0} · {1}', [item_code, sales_order]),
            size: 'large',
            fields: [{
                fieldtype: 'HTML', fieldname: 'h', options: hist.length ? `
                <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:8px;">
                    <span class="so-micro">${__('Sent {0} · back {1} · {2} still at the jobber', [f(sent), f(back), f(Math.max(0, sent - back))])}</span>
                    <button class="so-btn" onclick='so_print_ewo(${JSON.stringify(hist.map(t => t.ewo)).replace(/'/g, "&#39;")})'><i class="fa fa-print"></i> ${__('Print All')} (${hist.length})</button>
                </div>
                <table class="table table-sm table-bordered" style="font-size:12px;">
                    <thead><tr class="bg-light"><th>${__('Embroidery Work Order')}</th><th class="text-right">${__('Sent')}</th>
                        <th class="text-right">${__('Received')}</th><th class="text-right">${__('At Jobber')}</th><th>${__('Next Action')}</th></tr></thead>
                    <tbody>${rows}</tbody>
                    <tfoot><tr style="font-weight:700;background:#f5f7fa;">
                        <td>${__('Total')} · ${hist.length} ${hist.length === 1 ? __('trip') : __('trips')}</td>
                        <td class="text-right">${f(sent)}</td>
                        <td class="text-right">${f(back)}</td>
                        <td class="text-right">${f(Math.max(0, sent - back))}</td>
                        <td></td>
                    </tr></tfoot>
                </table>` : `<div class="text-muted">${__('Nothing sent for embroidery for this item yet.')}</div>`
            }]
        });
        d.$wrapper.on('click', '.so-emb-recv-btn', function () {
            const t = hist[$(this).data('i')];
            window.so_receive_embroidery(t.ewo, t.ewo_item, t.at_jobber, sales_order,
                () => window.so_show_embroidery_history(sales_order, item_code));
        });
        d.show();
    });
};

function so_pill(kind, icon, label, title) {
    return `<span class="so-pill so-pill--${kind}"${title ? ` title="${esc(title)}"` : ''}><i class="fa fa-${icon}"></i> ${esc(label)}</span>`;
}

function so_shortfall(qty, incoming_qty) {
    let html = `<span class="so-shortfall">Shortfall: ${flt(qty)}</span>`;
    // A bare "Shortfall: 200" reads as if nothing has been done about it —
    // when a PO already covers some or all of it, say so right here rather
    // than leaving the reader to separately notice the Incoming column and
    // do that arithmetic themselves.
    const incoming = flt(incoming_qty);
    if (incoming > 0.01) {
        const covers_all = incoming >= flt(qty);
        html += `<div class="so-micro" style="margin-top:2px;color:${covers_all ? 'var(--so-green)' : 'var(--so-orange)'};font-weight:600;">
            ${covers_all
                ? `<i class="fa fa-check-circle"></i> ${incoming} Already on Order — Covers It`
                : `${incoming} Already on Order — ${flt(flt(qty) - incoming)} More Needed`}
        </div>`;
    }
    return html;
}

// Which procurement action(s) a shortfall of `qty` actually calls for.
//
// A shortfall is never just a number to report — it always has a specific
// next step, and which one depends on what already exists: raw material
// missing (go to the RM pipeline), a PO already on the way (track it, and
// only buy whatever that PO does NOT cover), an MR already raised (order
// against it rather than raising a second request for the same shortfall),
// or nothing at all yet (buy it / request it).
//
// Shared so every branch that reports a shortfall offers the SAME next steps.
// They used to diverge: the draft-Pick-List branch pushed only the bare
// "Shortfall: N" note with no action at all, so a line that was waiting on a
// Pick List submission AND genuinely short showed no way to source the
// balance — the shortfall was stated and then abandoned.
//
// `allow_primary` is false where the caller already has its own primary
// action (submitting the Pick List), so the cell never shows two primaries.
// Bulk / make-to-stock order: move an item's produced (free) stock out of the order's warehouse to another
// one, as a Material Transfer. Offered as the Next Action once a line is fully produced (bulk_order.transfer_stock
// clamps to the free stock actually on hand).
// The "View" button in the Item Plan's Transferred column — opens the full "what was transferred" table for a
// bulk order (every Material Transfer: Stock Entry, destination, items + quantities, date), optionally focused
// on one item. Same data on the form and the dashboard.
window.so_show_bulk_transfers = function (so_name, item_code) {
    const q2 = (v) => { const n = flt(v); return Number.isInteger(n) ? String(n) : String(Math.round(n * 100) / 100); };
    const d = new frappe.ui.Dialog({
        title: __('Transferred Stock — {0}', [so_name]), size: 'large',
        fields: [{ fieldtype: 'HTML', fieldname: 'body', options: `<div class="of-empty"><i class="fa fa-spinner fa-spin"></i> ${__('Loading…')}</div>` }]
    });
    d.show();
    frappe.call({
        method: 'erp_dacsinc_custom.bulk_order.get_transfers', args: { sales_order: so_name },
        callback: (r) => {
            let list = r.message || [];
            if (item_code) list = list.filter(t => (t.items || []).some(i => i.item_code === item_code));
            if (!list.length) {
                d.fields_dict.body.$wrapper.html(`<div class="text-muted" style="padding:12px;">${__('Nothing transferred to a store / warehouse yet.')}</div>`);
                return;
            }
            const total = list.reduce((a, t) => a + flt(t.total_qty), 0);
            const rows = list.map(t => `<tr>
                <td style="text-align:left;"><a href="/app/stock-entry/${encodeURIComponent(t.stock_entry)}" target="_blank"><b>${esc(t.stock_entry)}</b></a><div class="text-muted" style="font-size:11px;">${esc(t.posting_date || '')}</div></td>
                <td style="text-align:left;">${esc(t.to_warehouse || '')}</td>
                <td style="text-align:left;">${(t.items || []).map(i => `${esc(i.item_name || i.item_code)} <b>${q2(i.qty)}</b>`).join('<br>')}</td>
                <td style="text-align:right;"><b>${q2(t.total_qty)}</b></td></tr>`).join('');
            d.fields_dict.body.$wrapper.html(`<div class="bpt-intro">${__('{0} transfer(s) · {1} units moved to stores / warehouses.', [list.length, q2(total)])}${item_code ? ' · ' + __('Item: {0}', [esc(item_code)]) : ''}</div>
                <table class="bpt-table"><thead><tr>
                    <th>${__('Transfer (Stock Entry)')}</th><th>${__('To Warehouse')}</th>
                    <th>${__('Items')}</th><th style="text-align:right;">${__('Qty')}</th></tr></thead>
                    <tbody>${rows}</tbody>
                    <tfoot><tr style="font-weight:700;background:var(--subtle-fg,#f5f7fa);">
                        <td colspan="3">${__('Total')} · ${list.length} ${list.length === 1 ? __('transfer') : __('transfers')}</td>
                        <td style="text-align:right;">${q2(total)}</td>
                    </tr></tfoot>
                </table>`);
        }
    });
};

window.so_bulk_transfer_item = function (so_name, preselect_item) {
    const q2 = (v) => { const n = flt(v); return Number.isInteger(n) ? String(n) : String(Math.round(n * 100) / 100); };
    // Prompt showing every item of the order: transferable items (capped to remaining required & free stock),
    // items already transferred for this order, and any items not yet transferable with the reason why.
    const blocked_reason = (it, src) => {
        const wh = esc(it.warehouse || src || '');
        if (flt(it.remaining) <= 0.0001) {
            return __('Not produced for this order (produced {0} / {1})', [q2(it.produced), q2(it.qty)]);
        }
        if (flt(it.free) <= 0.0001) {
            return __('No free stock in {0}', [wh]);
        }
        return __('Not transferable right now');
    };
    const render = (items, src) => {
        items = items || [];
        const max_of = (it) => flt(it.max_transferable !== undefined ? it.max_transferable : it.free);
        const is_done = (it) => flt(it.remaining) <= 0.0001 && flt(it.transferred) > 0;
        const movable = items.filter(it => max_of(it) > 0.0001);
        const done = items.filter(it => max_of(it) <= 0.0001 && is_done(it));
        const blocked = items.filter(it => max_of(it) <= 0.0001 && !is_done(it));
        const pre_ok = preselect_item && movable.some(it => it.item_code === preselect_item);
        const pre_done = preselect_item && !pre_ok && items.some(it => it.item_code === preselect_item && max_of(it) <= 0.0001);
        const start_on = (it) => pre_ok ? (it.item_code === preselect_item) : true;

        const rows = movable.map((it) => {
            const max_tx = max_of(it), free = flt(it.free), on = start_on(it);
            const name = esc(it.item_name || it.item_code);
            const code = (it.item_code && it.item_code !== it.item_name) ? `<div class="so-micro">${esc(it.item_code)}</div>` : '';
            return `<tr data-item="${esc(it.item_code)}" data-max="${max_tx}" class="${on ? '' : 'bpt-off'}">
                <td><input type="checkbox" class="sbt-pick" ${on ? 'checked' : ''}></td>
                <td><b>${name}</b>${code}<div class="so-micro">${__('req')} ${q2(it.qty)} · ${__('produced')} ${q2(it.produced)}${flt(it.transferred) ? ' · ' + __('moved') + ' ' + q2(it.transferred) : ''}</div></td>
                <td><b>${q2(free)}</b> <span class="so-micro">${esc(it.uom || '')}</span></td>
                <td><b style="color:var(--so-green);">${q2(it.remaining)}</b> <span class="so-micro">${esc(it.uom || '')}</span></td>
                <td><input type="number" class="sbt-qty bpt-qtyin form-control input-sm" min="0" max="${max_tx}" step="any" value="${q2(max_tx)}"></td>
            </tr>`;
        }).join('');

        const blocked_html = blocked.length ? `<div class="bpt-done"><div class="bpt-done-title"><i class="fa fa-info-circle"></i> ${__('Not transferable right now')}</div>${blocked.map(it =>
            `<div class="bpt-done-row"><span>${esc(it.item_name || it.item_code)} <span class="so-micro">(${__('req')} ${q2(it.qty)})</span></span><span class="text-muted">${blocked_reason(it, src)}</span></div>`).join('')}</div>` : '';

        const done_html = done.length ? `<div class="bpt-done"><div class="bpt-done-title"><i class="fa fa-check-circle"></i> ${__('Already transferred')}</div>${done.map(it =>
            `<div class="bpt-done-row"><span>${esc(it.item_name || it.item_code)}</span><span><b>${q2(it.transferred)}</b> ${__('moved')} · ${__('{0} transfer(s)', [it.transfer_count || 0])}
                <a href="#" class="sbt-view" data-item="${esc(it.item_code)}">${__('View')}</a></span></div>`).join('')}</div>` : '';

        let intro;
        if (pre_done) intro = `<i class="fa fa-info-circle"></i> ${__('<b>{0}</b> has nothing left to transfer right now. Pick other items below to send.', [esc(preselect_item)])}`;
        else if (pre_ok) intro = __('Sending <b>{0}</b> from {1}. Tick more items below to send them together.', [esc(preselect_item), esc(src || '')]);
        else intro = __('Tick what to send from {0} — only free stock produced for this order can be transferred.', [esc(src || '')]);

        if (!movable.length) {
            const empty_msg = done.length && !blocked.length
                ? __('All produced stock for this order has already been transferred — nothing left to send.')
                : __('No produced stock is ready to transfer right now.');
            return `<div class="bpt-intro"><i class="fa fa-info-circle" style="color:var(--so-green);"></i> ${empty_msg}</div>${blocked_html}${done_html}`;
        }
        return `<div class="bpt-intro">${intro}</div>
            <table class="bpt-table"><thead><tr>
                <th><input type="checkbox" class="sbt-all" ${pre_ok ? '' : 'checked'}></th>
                <th>${__('Item')}</th><th>${__('Free Stock')}</th><th>${__('Produced Left')}</th><th>${__('Transfer Qty')}</th></tr></thead>
                <tbody>${rows}</tbody>
                <tfoot><tr style="font-weight:700;background:var(--subtle-fg,#f5f7fa);">
                    <td></td>
                    <td>${__('Total')} · <span class="sbt-tfoot-cnt"></span></td>
                    <td>${q2(movable.reduce((s, it) => s + flt(it.free), 0))}</td>
                    <td>${q2(movable.reduce((s, it) => s + flt(it.remaining), 0))}</td>
                    <td><span class="sbt-tfoot-qty"></span></td>
                </tr></tfoot>
            </table>
            <div class="sbt-summary bpt-summary-bar"></div>${blocked_html}${done_html}`;
    };
    const d = new frappe.ui.Dialog({
        title: __('Transfer Produced Stock — {0}', [so_name]), size: 'large',
        fields: [
            { fieldtype: 'HTML', fieldname: 'body' },
            { fieldtype: 'Link', fieldname: 'to_warehouse', label: __('Transfer To (destination warehouse)'), options: 'Warehouse', reqd: 1 },
        ],
        primary_action_label: __('Transfer Selected'),
        primary_action: (v) => {
            if (!v.to_warehouse) { frappe.msgprint(__('Pick a destination warehouse.')); return; }
            const items = [];
            d.fields_dict.body.$wrapper.find('tbody tr[data-item]').each(function () {
                const $r = $(this);
                if (!$r.find('.sbt-pick').prop('checked')) return;
                const qty = flt($r.find('.sbt-qty').val());
                if (qty > 0) items.push({ item_code: $r.data('item'), qty: qty });
            });
            if (!items.length) { frappe.msgprint(__('Tick at least one item with a quantity to transfer.')); return; }
            frappe.call({
                method: 'erp_dacsinc_custom.bulk_order.transfer_stock',
                args: { sales_order: so_name, to_warehouse: v.to_warehouse, items: JSON.stringify(items) }, freeze: true,
                callback: (r) => {
                    d.hide();
                    const n = ((r.message || {}).transferred || []).length;
                    frappe.show_alert({ message: __('{0} item(s) transferred', [n]), indicator: 'green' }, 5);
                    if (window.cur_frm) generate_stock_overview_table(window.cur_frm);
                }
            });
        },
    });
    const update_summary = () => {
        let n = 0, total = 0;
        d.fields_dict.body.$wrapper.find('tbody tr[data-item]').each(function () {
            const $r = $(this);
            if ($r.find('.sbt-pick').prop('checked')) { n += 1; total += flt($r.find('.sbt-qty').val()); }
        });
        d.fields_dict.body.$wrapper.find('.sbt-summary').toggleClass('is-empty', !n).html(n
            ? `<i class="fa fa-exchange"></i> ${__('Transferring {0} item(s), {1} units in total.', [n, q2(total)])}`
            : __('No items selected.'));
        d.fields_dict.body.$wrapper.find('.sbt-tfoot-cnt').text(__('{0} item(s)', [n]));
        d.fields_dict.body.$wrapper.find('.sbt-tfoot-qty').text(q2(total));
    };
    d.fields_dict.body.$wrapper.on('change', '.sbt-all', function () {
        d.fields_dict.body.$wrapper.find('.sbt-pick:not(:disabled)').prop('checked', $(this).prop('checked'));
        update_summary();
    });
    d.fields_dict.body.$wrapper.on('change input', '.sbt-pick, .sbt-qty', update_summary);
    d.fields_dict.body.$wrapper.on('change', '.sbt-qty', function () {
        const max_tx = flt($(this).closest('tr').data('max'));
        if (flt($(this).val()) > max_tx) $(this).val(q2(max_tx));
    });
    d.fields_dict.body.$wrapper.on('click', '.sbt-view', function (e) {
        e.preventDefault(); so_show_bulk_transfers(so_name, $(this).data('item'));
    });
    d.show();
    frappe.call({
        method: 'erp_dacsinc_custom.bulk_order.get_transfer_status', args: { sales_order: so_name },
        callback: (r) => { const m = r.message || {}; d.fields_dict.body.$wrapper.html(render(m.items, m.source_warehouse)); update_summary(); }
    });
};

function so_shortfall_actions(d, so_nm, ic_arg, pair_key, qty, submitted, allow_primary) {
    const primary = (allow_primary !== false);
    const has_incoming = (flt(d.total_incoming_qty) > 0
        || flt(d.total_incoming_po_count) > 0
        || flt(d.total_incoming_ewo_count) > 0);
    const mr_open = flt(d.total_mr_pending_qty || 0);
    const open_mr = (d.material_requests || []).find(m => flt(m.pending_qty) > 0) || {};
    const rm_shortfall_exists = !!(d.rm_procurement_status && d.rm_procurement_status.rm_shortfall_exists);
    const rm_blocks_this = d.is_bom_item && rm_shortfall_exists;

    const buttons = [];
    let status_note = '';

    if (rm_blocks_this) {
        // The RM block IS the headline for this line — it is why no
        // Subcontract PO button can appear, and it outranks everything else
        // the row could say. Name the materials, not just the fact: "RM not
        // in stock" alone still leaves the reader to go and find out which.
        const short_rms = ((d.rm_procurement_status || {}).rm_items_status || [])
            .filter(i => flt(i.rm_shortfall_total || 0) > 0);
        const names = short_rms.map(i => i.rm_code).filter(Boolean);
        const shown = names.slice(0, 2).join(', ') + (names.length > 2 ? ` +${names.length - 2} more` : '');
        status_note = `
            <div class="so-micro" style="margin-top:4px;color:var(--so-red);font-weight:600;"
                 title="${esc('A Subcontract PO cannot be raised until this BOM\'s raw material is physically in stock for this order. Request it below, or open the Raw Material Pipeline for the per-material breakdown.')}">
                <i class="fa fa-flask"></i> RM not in stock${names.length ? ` — ${names.length} material${names.length === 1 ? '' : 's'} short` : ''}
            </div>
            ${shown ? `<div class="so-micro so-truncate" title="${esc(names.join(', '))}">${esc(shown)}</div>` : ''}`;
        // Requesting the missing material is the actual next step — "View
        // Raw Materials" only navigates to where that decision is made, so
        // it is the follow-up here, not the headline action.
        if (submitted && names.length) {
            buttons.push(so_cmd_btn(`so_make_rm_material_request_all(cur_frm,'${js_str(pair_key)}')`,
                'flask', 'Request Raw Material', primary));
        }
        buttons.push(so_cmd_btn(`so_expand_rm_row('${js_str(pair_key)}')`, 'list-ul', 'View Raw Materials',
            primary && !(submitted && names.length)));
        if (has_incoming) {
            buttons.push(so_cmd_btn(`show_details_modal('${js_str(pair_key)}','incoming_docs')`, 'eye', 'Track Incoming'));
        }
    } else if (has_incoming) {
        const uncovered_by_incoming = Math.max(0, flt(qty) - flt(d.total_incoming_qty));
        if (uncovered_by_incoming > 0.01 && submitted) {
            buttons.push(...[so_buy_btn(d, so_nm, ic_arg, uncovered_by_incoming, primary, pair_key), so_mr_btn(d, so_nm, pair_key)].filter(Boolean));
        }
        buttons.push(so_cmd_btn(`show_details_modal('${js_str(pair_key)}','incoming_docs')`, 'eye', 'Track Incoming',
            primary && uncovered_by_incoming <= 0.01));
        if (mr_open > 0 && open_mr.name) {
            buttons.push(so_cmd_btn(`so_make_po_from_mr('${js_str(open_mr.name)}')`, 'shopping-cart', `Order ${flt(mr_open)} on MR`));
        }
    } else if (mr_open > 0 && open_mr.name) {
        status_note = `<div class="so-micro" style="margin-top:4px;">MR ${esc(open_mr.name)}</div>`;
        if (submitted) {
            buttons.push(so_cmd_btn(`so_make_po_from_mr('${js_str(open_mr.name)}')`, 'shopping-cart', 'Order from MR', primary));
            buttons.push(so_cmd_btn(`so_open_doc('Material Request','${js_str(open_mr.name)}')`, 'external-link', 'Open MR'));
        }
    } else if (submitted) {
        buttons.push(so_buy_btn(d, so_nm, ic_arg, qty, primary, pair_key));
        if (!d.is_bom_item) {
            buttons.push(so_cmd_btn(`so_make_material_request('${so_nm}','${js_str(pair_key || '')}')`, 'file-text-o', 'Material Request'));
        }
    }
    return { buttons, status_note, rm_blocks_this, has_incoming };
}

// Once a Sales Order has committed to a fulfillment route (a submitted DN,
// or a submitted "Update Stock" SI — see so_route_lock / guard_so_fulfillment_
// route_lock), calling the action "DN / SI" as if it were still an open
// choice is actively misleading: the choice was already made. Same idea as
// order_flow.js's own _compute_stage_info label (server-side) — kept as one
// small helper here so every place in this widget that names this action
// can never drift out of sync with what route is actually locked in.
function so_dn_si_action_label(route_lock, qty) {
    const suffix = (qty != null) ? ` (${flt(qty)})` : '';
    /*
    // ORIGINAL CODE (commented out as per requirement - always use Delivery Note):
    if (route_lock === 'dn') return `Create Delivery Note${suffix}`;
    if (route_lock === 'si') return `Create Sales Invoice (Update Stock)${suffix}`;
    return `Create DN / SI${suffix}`;
    */
    return `Create Delivery Note${suffix}`;
}

function so_dn_si_status_label(route_lock) {
    /*
    // ORIGINAL CODE (commented out as per requirement - always use Delivery Note):
    if (route_lock === 'dn') return 'Ready — Delivery Note';
    if (route_lock === 'si') return 'Ready — Sales Invoice';
    return 'Ready for DN / SI';
    */
    return 'Ready — Delivery Note';
}

// The row's "Material Request" beside "Purchase Order", wherever a bought line still has something to request.
function so_mr_btn(d, so_nm, pair_key) {
    return so_fg_uncovered(d).uncovered ? so_cmd_btn(`so_make_material_request('${so_nm}','${js_str(pair_key || '')}')`, 'file-text-o', 'Material Request') : '';
}

// A Next Action command button. `primary` marks the one step that moves
// this line forward; anything else is a secondary option.
function so_cmd_btn(onclick, icon, label, primary) {
    return `<button class="so-btn${primary ? ' so-btn--primary' : ''}" onclick="${onclick}">`
        + `<i class="fa fa-${icon}"></i> ${esc(label)}</button>`;
}

// Joins a Next Action cell's parts (buttons, shortfall/note spans) into the
// final markup. When a cell genuinely offers more than one real action —
// e.g. both "Purchase Order" and "Material Request" for the same shortfall —
// a plain vertical stack read as one primary button plus an unlabelled
// afterthought, with no visual cue that the second one is a real,
// independently clickable alternative rather than a detail of the first.
// Only kicks in with 2+ actual <button class="so-btn> entries — the common
// case of a single action (the overwhelming majority of cells) is untouched.
function so_build_action_html(action_parts) {
    if (!action_parts.length) return `<span class="so-action__note">—</span>`;
    const is_btn = (html) => /class="so-btn\b/.test(html);

    // "or"/"Recommended" only ever apply WITHIN a contiguous run of real
    // buttons — a note/shortfall span (or an explicit '' break, pushed
    // wherever a caller needs to keep two genuinely independent actions
    // from being read as alternatives) ends the run. Two buttons on
    // opposite sides of one of those are separate, both-may-be-needed
    // actions (e.g. "ship what's already picked" + "source the rest of
    // the shortfall"), never a choice between one or the other.
    const parts = [];
    let tagged = false;   // "Recommended" is emitted at most once per cell
    let i = 0;
    while (i < action_parts.length) {
        if (!is_btn(action_parts[i])) {
            parts.push(action_parts[i]);
            i++;
            continue;
        }
        let j = i;
        while (j < action_parts.length && is_btn(action_parts[j])) j++;
        const run = action_parts.slice(i, j);
        if (run.length > 1) {
            // One button per line, each with its own "or" above it, made this
            // cell three or four times taller than any other in the row —
            // every other column then sat in a sea of blank space. The
            // recommended action still gets its own line and its label,
            // because it is the one to reach for; the alternatives share a
            // single wrapped row underneath, with one "or" instead of one
            // per button.
            const primary_idx = run.findIndex(html => /so-btn--primary/.test(html));
            const alts = run.filter((_, k) => k !== primary_idx);
            // "Recommended" labels THE one action to reach for, so it is
            // emitted once per cell — a second one lower down (this cell can
            // hold two independent jobs, e.g. ship what's picked AND source
            // the shortfall) only raises "which of these two is it, then?".
            const label_primary = primary_idx >= 0 && !tagged;
            if (primary_idx >= 0) {
                if (label_primary) {
                    parts.push(`<span class="so-action__tag">${esc(__('Recommended'))}</span>`);
                    tagged = true;
                    parts.push(run[primary_idx]);
                }
            }
            const row = label_primary ? alts : run;
            if (row.length) {
                // One alternative needs no "or" — sitting directly under the
                // recommended action already reads as the other choice.
                if (label_primary && row.length > 1) {
                    parts.push(`<span class="so-action__or">${esc(__('or'))}</span>`);
                }
                parts.push(`<div class="so-action__alts">${row.join('')}</div>`);
            }
        } else {
            parts.push(run[0]);
        }
        i = j;
    }
    return `<div class="so-action">${parts.join('')}</div>`;
}

// Jumps straight to the Raw Material Pipeline sub-row for this item/BOM —
// used by the FG row's "View Raw Materials" Next Action so a real RM
// shortfall (which needs a Material Request, not just waiting) is one click
// away instead of requiring the user to find and click the row's own caret.
function so_expand_rm_row(pair_key) {
    const $row = $('tr.so-row-main').filter(function () {
        return $(this).data('pair-key') === pair_key;
    }).first();
    if (!$row.length) return;
    const $rm = $row.next('tr.so-rm-row');
    if (!$rm.length) return;
    $row.addClass('is-open');
    $rm.show();
    $rm[0].scrollIntoView({ behavior: 'smooth', block: 'center' });
}
// called from the "View Raw Materials" button's onclick: Frappe runs this file inside new Function(), so a plain
// function here is not global — "so_expand_rm_row is not defined" without this
window.so_expand_rm_row = so_expand_rm_row;

// True only when every raw material line of this BOM item is PHYSICALLY in
// stock right now (available >= needed) — a pending Material Request or
// Purchase Order for the shortfall does not count. Mirrors the server-side
// rule in custom_script.check_bom_raw_materials_in_stock, computed here from
// the same rm_items_status data get_rm_breakdown_html already renders, so
// the two never disagree. An item with no rm_items_status at all (lookup
// failed, or a BOM with no lines) fails open — nothing to block on.
//
// `qty`, when given, is the SPECIFIC fg qty the caller is actually about to
// raise a Subcontract PO for — NOT necessarily this row's own full,
// unmodified fg_shortfall. An earlier, partial Subcontract PO/SCO can
// already have committed raw material for PART of that shortfall (shown as
// "Outstanding at Jobber" further down) — rm_needed_for_shortfall keeps
// reflecting the FULL original shortfall regardless, so checking physical
// stock against that stale, too-large figure incorrectly blocked a second,
// smaller Subcontract PO for just the remaining balance even when there was
// exactly enough stock for THAT smaller amount (confirmed live: 200 fg
// shortfall committed 150 of it to an earlier SCO, leaving 50 genuinely
// remaining; stock physically covered that 50 exactly, but the check —
// comparing against RM needed for the full 200 — still said "not in
// stock"). check_bom_raw_materials_in_stock server-side already takes the
// real qty being ordered as its own parameter and gets this right; this
// mirrors that by recomputing "needed" from qty * rm_qty_per_fg per row
// when qty is passed, instead of trusting the row's own static figure.
// "SAL-ORD-2026-00122" -> "…00122". The RM table lists several holding
// orders side by side and the full names wrap the column into a wall of
// text; the full name stays in the cell's title attribute.
function so_short(name) {
    const s = String(name || '');
    const tail = s.split('-').pop();
    return (tail && tail !== s) ? '…' + tail : s;
}



function so_rm_physically_in_stock(d, qty) {
    const rm_items = ((d.rm_procurement_status || {}).rm_items_status) || [];
    // Compare at the same 2-decimal precision the RM Pipeline table itself
    // displays (Stock / Needed / Shortfall are all shown rounded to 2dp) —
    // a raw floating-point remainder like 13.999 vs a needed 14.0 (a UOM
    // conversion artifact, not a genuine shortage) used to read as "RM Not
    // in Stock" here while the table right below it showed a matching
    // Stock figure and a 0.00 Shortfall — two supposedly-agreeing checks
    // visibly disagreeing over a thousandth of a unit.
    if (qty == null) {
        return rm_items.every(rm => flt(rm.rm_available_stock, 2) >= flt(rm.rm_needed_for_shortfall, 2));
    }
    return rm_items.every(rm => {
        const needed_for_qty = flt(qty) * flt(rm.rm_qty_per_fg || 0);
        return flt(rm.rm_available_stock, 2) >= flt(needed_for_qty, 2);
    });
}

/**
 * The right way to buy this item.
 * A finished good with a BOM (or flagged as sub-contracted) is not bought off the
 * shelf here — it goes out as job work on a subcontracting PO. Offering a plain
 * Purchase Order for those items sends the user down the wrong path.
 */
function so_buy_btn(d, so_name_arg, item_arg, qty, primary, pair_key) {
    const subcontract = (d.is_sub_contracted_item || d.is_bom_item) && d.bom_no;
    if (!subcontract) {
        // A Merchandiser User raises only Subcontract POs (custom_script.guard_merchandiser_plain_po).
        // So does an Operations Manager without a purchase role (ops_manager.is_limited).
        if (so_is_scoped_merchandiser() || (frappe.boot.dacs_ops_limited || {})['Purchase Order']) {
            return `<div class="so-action__note" style="color:var(--text-muted);" title="${esc('A normal purchase PO is raised by the purchase team.')}">
                <i class="fa fa-shopping-cart"></i> ${__('Purchase team to order')}</div>`;
        }
        return so_cmd_btn(`so_make_purchase_order('${so_name_arg}','${item_arg}',${flt(qty)})`,
            'shopping-cart', 'Purchase Order', primary);
    }
    // Hard block, no override: raw materials must be physically in stock
    // before a Subcontract PO can be raised — see so_rm_physically_in_stock.
    // The server enforces this too (make_subcontract_purchase_order), so this
    // is about giving the user the right indication, not just UX polish.
    // Checked against THIS qty specifically (the amount this exact button
    // would raise a Subcontract PO for), not the row's full original
    // shortfall — see so_rm_physically_in_stock's own comment for why that
    // distinction matters once an earlier, partial Subcontract PO already
    // exists for part of it.
    if (!so_rm_physically_in_stock(d, qty)) {
        // Every material that is not on the shelf yet is already requested (MR / PO covers it —
        // the RM table's "Requested", nothing left To Request): say so instead of offering
        // "Request Raw Material" again. The Subcontract PO stays blocked until the stock arrives.
        const rm_rows = ((d.rm_procurement_status || {}).rm_items_status) || [];
        const missing = rm_rows.filter(rm => flt(rm.rm_available_stock, 2) < flt(flt(qty) * flt(rm.rm_qty_per_fg || 0), 2));
        if (missing.length && missing.every(rm => flt(rm.rm_shortfall_total || 0) <= 0.0005)) {
            return `<div class="so-action__note" style="color:var(--so-blue);font-weight:600;"
                title="${esc('All raw material for this line is requested (Material Request / Purchase Order) — nothing left to request. The Subcontract PO opens when it arrives in stock. See the Raw Material table below.')}">
                <i class="fa fa-clock-o"></i> RM requested — waiting for stock</div>
                <div class="so-action__note" style="color:var(--text-muted);font-size:11px;">${__('Subcontract PO when it arrives')}</div>`;
        }
        // "PO Blocked" on its own is a dead end — it says what cannot be done
        // and leaves the user to work out the next move. What actually
        // unblocks this line is requesting the missing raw material, so offer
        // that here as the row's real next action, scoped to just this
        // finished good's own shortfalls.
        const note = `<div class="so-action__note so-action__note--blocked" style="color:var(--so-red);font-weight:600;"
            title="${esc('Raw material for this BOM is not fully available to this order yet — some of the stock on hand belongs to other Sales Orders or is already picked. See the Raw Material Pipeline below for the per-material breakdown.')}">
            <i class="fa fa-ban"></i> RM Short — Subcontract PO Blocked</div>`;
        return note + so_cmd_btn(`so_make_rm_material_request_all(cur_frm,'${js_str(pair_key || '')}')`,
            'flask', 'Request Raw Material', primary);
    }
    // Opens the same multi-item picker the header button uses, rather than
    // creating a PO for this one line straight away. A subcontract PO almost
    // always wants every BOM item that is ready right now on the one
    // document (one supplier, one delivery), and the picker is also where
    // the qty can be dialled down — a per-row "create it now" button decided
    // both of those silently, for one item, with no way to review either.
    return so_cmd_btn(`so_open_spo_prompt('${so_name_arg}')`,
        'cogs', 'Subcontract PO', primary);
}

/**
 * Send this order's own stock to a Full Piece embroidery jobber — one
 * Embroidery Work Order against the Sales Order, received back later from
 * the Sales Tracker's Embroidery - FP subtab (or the Job Work tab) like any
 * other Full Piece job. `items` is get_so_fp_embroidery_items' list; each
 * line is offered at `sendable`: the lesser of its DRAFT Pick List qty and what the line
 * still has left once qty already sent from this order OR from its Purchase
 * Orders' own Full Piece dashboards is counted, so the same qty can never go
 * twice by different routes. On top, `extra_sendable` pieces from free stock
 * within Admin Settings › Embroidery Send Allowance (`allow_pct`); `can_send`
 * is the two together. The server re-checks the same cap on submit.
 *
 * Exposed on window because the Order Flow dashboard renders this widget.
 */
window.so_show_fp_embroidery_prompt = function (sales_order, items, on_done, allow_pct) {
    allow_pct = flt(allow_pct, 2);
    items = (items || []).slice().sort((a, b) => flt(b.can_send) - flt(a.can_send));
    const fmt = n => {
        const v = flt(n);
        return (Math.abs(v - Math.round(v)) < 0.0005) ? String(Math.round(v)) : v.toFixed(2);
    };

    const rows = items.map((it, i) => {
        const cap = flt(it.can_send), extra = flt(it.extra_sendable);
        const sent_bits = [
            flt(it.sent_from_so) > 0 ? `${fmt(it.sent_from_so)} ${__('from this SO')}` : '',
            flt(it.sent_from_po) > 0 ? `${fmt(it.sent_from_po)} ${__('from PO')}` : ''
        ].filter(Boolean).join(' · ');
        // One rule: only DRAFT Pick List qty can go. A submitted Pick List can
        // be reverted to draft here — unless a Delivery Note is already made
        // from it (then it is going to the customer, not the jobber).
        const subm = (it.submitted_pick_lists || []);
        const subm_html = subm.map(p => (p.blocked_by || []).length
            ? `<div class="so-micro" style="color:var(--so-red);"><i class="fa fa-lock"></i>
                   ${esc(p.pick_list)} (${fmt(p.qty)}) — ${__('on Delivery Note')} ${esc(p.blocked_by.join(', '))}: ${__('cannot send')}</div>`
            : `<div class="so-micro" style="margin-top:3px;">${esc(p.pick_list)} (${fmt(p.qty)}) ${__('is submitted')}
                   <button class="so-btn so-btn--warning so-fp-revert" data-pl="${esc(p.pick_list)}" style="margin-left:4px; padding:3px 7px;">
                       <i class="fa fa-undo"></i> ${__('Revert to Draft')}</button></div>`).join('');
        let why = '';
        if (!(cap > 0.0005)) {
            why = flt(it.remaining) <= 0.0005
                ? __('Nothing left to send on this line (already sent or delivered)')
                : (subm.length ? __('Only submitted Pick List qty — revert it to draft to send')
                    : __('No draft Pick List — create a Pick List first'));
        }
        return `
        <tr data-i="${i}" style="${cap > 0.0005 ? '' : 'opacity:.75;'}">
            <td class="text-center" style="width:32px;">${cap > 0.0005
                ? `<input type="checkbox" class="so-fp-pick" data-i="${i}" title="${esc(__('Tick to send this item'))}">` : ''}</td>
            <td><div style="font-weight:600;">${esc(it.item_code)}</div>
                ${it.item_name && it.item_name !== it.item_code ? `<div class="so-micro">${esc(it.item_name)}</div>` : ''}
                ${extra > 0.0005 && !(flt(it.sendable) > 0.0005) ? `<div class="so-micro" style="color:var(--so-orange);">${__('Ordered qty is already sent — only extra pieces can go')}</div>` : ''}
                ${why ? `<div class="so-micro" style="color:var(--so-orange);">${why}</div>` : ''}
                ${subm_html}
                ${so_embroidery_history_html(it.embroidery_history)}</td>
            <td class="text-right">${fmt(it.qty)}${flt(it.delivered_qty) > 0
                ? `<div class="so-micro">${fmt(it.delivered_qty)} ${__('delivered')}</div>` : ''}</td>
            <td class="text-right">${fmt(it.allowed_qty)}</td>
            <td class="text-right">${sent_bits || '—'}${flt(it.at_jobber) > 0
                ? `<div class="so-micro">${fmt(it.at_jobber)} ${__('still at jobber')}</div>` : ''}</td>
            <td class="text-right" title="${esc((it.draft_pick_lists || []).join(', '))}">${fmt(it.draft_pick_qty)}</td>
            <td class="text-right" style="font-weight:700;">${cap > 0.0005 ? fmt(cap) : '—'}${extra > 0.0005
                ? `<div class="so-micro" style="font-weight:400;">${fmt(it.sendable)} + ${fmt(extra)} ${__('extra')}</div>` : ''}</td>
            <td style="width:110px;">${cap > 0.0005
                ? `<input type="number" class="form-control form-control-sm text-right so-fp-qty" data-i="${i}"
                          value="${fmt(it.sendable)}" min="0" max="${cap}" step="any" disabled>`
                : ''}</td>
        </tr>`;
    }).join('');

    const dialog = new frappe.ui.Dialog({
        title: __('Send to Embroidery (Full Piece) — {0}', [sales_order]),
        size: 'large',
        fields: [
            {
                fieldtype: 'HTML', fieldname: 'picker', options: `
                <div class="so-micro" style="margin-bottom:8px;">
                    ${__('Only qty on a DRAFT Pick List of this order can be sent. That Pick List is then held — it cannot be submitted or deleted until the goods come back from the jobber. A submitted Pick List can be reverted to draft first; once a Delivery Note is made from it, it cannot be sent. No stock entry is posted.')}
                </div>
                <div class="so-micro" style="margin-bottom:8px;">${allow_pct > 0
                    ? __('Send allowance <b>{0}%</b> (Admin Settings › Embroidery Send Allowance): up to {0}% more than ordered may be sent, once the draft Pick Lists cover all that is left of the ordered qty. The extra pieces come from free stock, never from stock held for another order.', [allow_pct])
                    : __('No send allowance (Admin Settings › Embroidery Send Allowance is 0) — at most the ordered qty can be sent.')}</div>
                <div style="overflow-x:auto;"><table class="table table-sm table-bordered" style="font-size:12px;">
                    <thead><tr class="bg-light">
                        <th class="text-center"><input type="checkbox" class="so-fp-pick-all" title="${esc(__('Tick all'))}"></th>
                        <th>${__('Item')}</th><th class="text-right">${__('Ordered')}</th>
                        <th class="text-right">${allow_pct > 0 ? __('Allowed (+{0}%)', [allow_pct]) : __('Allowed')}</th>
                        <th class="text-right">${__('Already Sent')}</th><th class="text-right">${__('On Draft Pick List')}</th>
                        <th class="text-right">${__('Can Send')}</th><th>${__('Send Qty')}</th>
                    </tr></thead>
                    <tbody>${rows}</tbody>
                    <tfoot><tr class="bg-light" style="font-weight:700;">
                        <td></td>
                        <td class="text-right">${__('Total')} · ${items.length} ${__('items')}</td>
                        <td class="text-right">${fmt(items.reduce((s, x) => s + flt(x.qty), 0))}</td>
                        <td class="text-right">${fmt(items.reduce((s, x) => s + flt(x.allowed_qty), 0))}</td>
                        <td class="text-right">${fmt(items.reduce((s, x) => s + flt(x.sent_from_so) + flt(x.sent_from_po), 0))}</td>
                        <td class="text-right">${fmt(items.reduce((s, x) => s + flt(x.draft_pick_qty), 0))}</td>
                        <td class="text-right">${fmt(items.reduce((s, x) => s + flt(x.can_send), 0))}</td>
                        <td class="text-right cc-live-total" data-sum=".so-fp-qty" data-dp="2">0</td>
                    </tr></tfoot>
                </table></div>` },
            // Only suppliers marked as jobbers (Supplier → Is Jobber).
            {
                fieldtype: 'Link', fieldname: 'supplier', label: __('Full Piece Jobber'), options: 'Supplier', reqd: 1,
                get_query: () => ({ filters: { custom_is_jobber: 1, disabled: 0 } })
            },
            { fieldtype: 'Small Text', fieldname: 'notes', label: __('Dispatch Notes') },
            {
                fieldtype: 'Table', fieldname: 'attachments', label: __('Attachments'),
                fields: [{ fieldtype: 'Attach', fieldname: 'file', label: __('File'), in_list_view: 1 }]
            }
        ],
        primary_action_label: __('Send to Jobber'),
        primary_action: (v) => {
            const send = [];
            let bad = false;
            // Only the rows the user ticked — nothing is sent by default.
            dialog.$wrapper.find('.so-fp-pick:checked').each((n, chk) => {
                const el = dialog.$wrapper.find(`.so-fp-qty[data-i="${$(chk).data('i')}"]`)[0];
                const it = items[$(el).data('i')];
                const qty = flt($(el).val());
                $(el).removeClass('is-invalid');
                if (qty < 0 || qty > flt(it.can_send) + 0.0005) { bad = true; $(el).addClass('is-invalid'); return; }
                if (qty > 0) send.push({ item_code: it.item_code, qty: qty });
            });
            if (bad) { frappe.msgprint(__('A quantity is more than can be sent — fix the ones in red.')); return; }
            if (!send.length) { frappe.msgprint(__('Tick at least one item and enter a quantity greater than 0.')); return; }
            frappe.call({
                method: 'erp_dacsinc_custom.so_embroidery.create_so_fp_embroidery',
                args: {
                    sales_order: sales_order,
                    items: JSON.stringify(send),
                    supplier: v.supplier,
                    notes: v.notes || null,
                    attachment_urls: JSON.stringify((v.attachments || []).map(r => r.file).filter(Boolean))
                },
                freeze: true,
                freeze_message: __('Creating Embroidery Work Order…')
            }).then(r => {
                dialog.hide();
                frappe.show_alert({
                    message: __('Embroidery Work Order {0} sent to jobber', [r.message]),
                    indicator: 'green'
                });
                if (on_done) on_done(r.message);
                if (r.message && window.dacs_print_prompt) dacs_print_prompt('Embroidery Work Order', r.message, __('Embroidery Work Order'));
            });
        }
    });
    dialog.$wrapper.on('change', '.so-fp-pick', function () {
        dialog.$wrapper.find(`.so-fp-qty[data-i="${$(this).data('i')}"]`).prop('disabled', !$(this).is(':checked'));
    });
    dialog.$wrapper.on('change', '.so-fp-pick-all', function () {
        dialog.$wrapper.find('.so-fp-pick').prop('checked', $(this).is(':checked')).trigger('change');
    });
    dialog.$wrapper.on('click', '.so-fp-revert', function () {
        const pl = $(this).data('pl');
        frappe.confirm(__('Bring Pick List {0} back to draft so it can be sent for embroidery? (It is cancelled and amended as a new draft.)', [pl]), () => {
            frappe.call({
                method: 'erp_dacsinc_custom.so_embroidery.revert_pick_list_to_draft',
                args: { pick_list: pl }, freeze: true, freeze_message: __('Reverting Pick List…')
            }).then(() => frappe.call({
                method: 'erp_dacsinc_custom.so_embroidery.get_so_fp_embroidery_items',
                args: { sales_order: sales_order }
            })).then(r => {
                dialog.hide();
                window.so_show_fp_embroidery_prompt(sales_order, (r.message || {}).items || [], on_done,
                    (r.message || {}).embroidery_send_allowance_percent);
                if (on_done) on_done();
            });
        });
    });
    dialog.show();
};

/**
 * Fetches this order's pending BOM lines and opens the Subcontract PO
 * picker. Always a fresh fetch: raw material moves (another order's PO, a
 * pick) between rendering the row and clicking it, and the qty each line can
 * actually cover is allocation-dependent — see _rm_ready_for_sco.
 *
 * Exposed on window because the button is an inline onclick, and because the
 * Order Flow dashboard renders this same widget.
 */
window.so_open_spo_prompt = function (sales_order) {
    frappe.call({
        method: 'erp_dacsinc_custom.order_flow_api.get_so_bom_items_for_spo',
        args: { sales_order: sales_order },
        freeze: true,
        freeze_message: __('Checking raw material…')
    }).then(r => {
        const items = r.message || [];
        if (!items.length) {
            frappe.msgprint({
                title: __('Nothing to subcontract'),
                message: __('No BOM item on this order still has quantity left to make.'),
                indicator: 'orange'
            });
            return;
        }
        window.so_show_spo_multi_prompt(sales_order, items);
    });
};

// Map an ERPNext document status onto the pill palette.
function so_doc_status(status) {
    if (!status) return em_dash();
    const s = String(status).toLowerCase();
    let kind = 'draft';
    if (/(completed|closed|paid|delivered)/.test(s)) kind = 'ready';
    else if (/(overdue|cancelled|return|unpaid)/.test(s)) kind = 'blocked';
    else if (/(to deliver|to receive|to bill|partly)/.test(s)) kind = 'wait';
    else if (/(submitted|open|in progress|ordered)/.test(s)) kind = 'dn';
    return `<span class="so-pill so-pill--${kind}">${esc(status)}</span>`;
}

// Stat tiles for modal headers. items: [{label, value, unit, tone}]
function so_stats(items) {
    const tiles = items.map(s => {
        const n = flt(s.value);
        const tone = (!n || !s.tone) ? (n ? '' : 'so-val--zero') : `so-val--${s.tone}`;
        return `<div class="so-stat">
            <span class="so-stat__label">${esc(s.label)}</span>
            <div class="so-stat__value ${tone}">${s.value}${s.unit ? `<span class="so-stat__unit">${esc(s.unit)}</span>` : ''}</div>
        </div>`;
    }).join('');
    return `<div class="so-stats">${tiles}</div>`;
}

// A titled modal section. `show` may be a truthy flag or the rows string itself,
// so an empty table is dropped rather than rendered as an empty shell.
function so_section(title, table_html, show, note) {
    if (!show) return '';
    return `<div class="so-modal__section">
        <div class="so-modal__h">${title}${note ? ` <small>${note}</small>` : ''}</div>
        <div class="so-scroll-hint"><i class="fa fa-arrows-h"></i> ${__('Scroll sideways to see every column')}</div>
        <div class="so-scroll">${table_html}</div>
    </div>`;
}

// Held so in-modal commands (e.g. submitting a Pick List) can close the dialog.
let so_active_dialog = null;

function so_open_modal(title, body_html) {
    inject_so_styles();
    if (so_active_dialog && so_active_dialog.$wrapper && so_active_dialog.$wrapper.is(':visible')) {
        so_active_dialog.set_title(__(title));
        so_active_dialog.fields_dict.content.$wrapper.html(`<div class="so-modal">${body_html}</div>`);
    } else {
        const dialog = new frappe.ui.Dialog({
            title: __(title),
            size: 'extra-large',
            fields: [{ fieldtype: 'HTML', fieldname: 'content' }]
        });
        dialog.fields_dict.content.$wrapper.html(`<div class="so-modal">${body_html}</div>`);
        dialog.show();
        so_active_dialog = dialog;
    }
}

// Read a cached item payload by its "ITEM||BOM" key. Falls back to a prefix
// match so a bare item_code still resolves.
// Key of a line in the Item Stock & Action Plan: "ITEM||BOM", or "ITEM||BOM||<SO Item row>" when
// the same item + BOM is on more than one line of the order (each line then gets its own figures).
function so_stock_pair_key(frm, item) {
    const base = `${item.item_code}||${item.bom_no || 'no_bom'}`;
    const same = (frm.doc.items || []).filter(i => i.item_code && `${i.item_code}||${i.bom_no || 'no_bom'}` === base);
    return (same.length > 1 && item.name && !String(item.name).startsWith('new-')) ? `${base}||${item.name}` : base;
}

// "Line 2 · ₹450 · due 15-11-2026" under the item, only when the item is on several lines, plus
// how much of the free stock the earlier lines of the same item take first.
function so_line_tag_html(frm, item, d) {
    if (!d || !d.line_name) return '';
    const rate = flt(item.rate) ? ` &middot; ${format_currency(item.rate, frm.doc.currency)}` : '';
    const due = item.delivery_date ? ` &middot; ${__('due')} ${frappe.datetime.str_to_user(item.delivery_date)}` : '';
    let html = `<div class="so-micro" style="margin-top:2px;"><span class="so-chip">${__('Line')} ${item.idx}</span>${rate}${due}</div>`;
    const takes = d.earlier_line_takes || [];
    if (takes.length) {
        const txt = takes.map(t => `${flt(t.qty)} ${__('for line')} ${t.idx}`).join(', ');
        html += `<div class="so-micro" style="color:var(--so-orange,#d97706);" title="${esc(__('The same item is on an earlier line (earlier delivery date, then row order) — free stock goes to that line first.'))}">`
            + `<i class="fa fa-level-up"></i> ${__('Stock kept')}: ${esc(txt)}</div>`;
    }
    return html;
}

function get_cached_stock_row(pair_key) {
    const cache = (typeof cur_frm !== 'undefined' && cur_frm) ? cur_frm.custom_stock_data : null;
    if (!cache) return null;
    if (cache[pair_key]) return cache[pair_key];
    const prefix = String(pair_key || '').split('||')[0] + '||';
    for (const key of Object.keys(cache)) {
        if (key.startsWith(prefix)) return cache[key];
    }
    return null;
}


function show_bulk_dn_si_modal(frm, submitted_pls, doctype, already_processed_count, existing_drafts) {
    // arguments[5] = deferred Pick Lists, arguments[6] = what the existing
    // drafts already contain. Captured here, before the Pick-List picker's
    // early return, so both survive the re-entry below and neither depends
    // on `arguments` resolving correctly from inside a callback.
    const deferred_arg = arguments[5] || [];
    const draft_details = arguments[6] || [];

    // Where more than one Pick List still has qty to ship, choosing WHICH of
    // them this document covers comes first — the same select-your-sources
    // step every other create-from action uses. Without it this button
    // silently swept every eligible Pick List into one document, with no way
    // to ship some now and the rest later.
    const eligible = (submitted_pls || []).filter(
        p => flt(p.picked_qty != null ? p.picked_qty : p.qty) - flt(p.delivered_qty || 0) > 0.001);
    const eligible_names = [...new Set(eligible.map(p => p.name))];

    if (eligible_names.length > 1 && !show_bulk_dn_si_modal._picked) {
        const qty_by_name = {};
        eligible.forEach(p => {
            const rem = flt(p.picked_qty != null ? p.picked_qty : p.qty) - flt(p.delivered_qty || 0);
            qty_by_name[p.name] = flt(qty_by_name[p.name] || 0) + rem;
        });
        so_pick_source_docs({
            doctype: 'Pick List',
            names: eligible_names,
            multi: true,
            qty_by_name: qty_by_name,
            title: __('Create {0} — select Pick List(s)', [doctype]),
            hint: __('All {0} Pick Lists with qty still to ship are selected. Untick any to leave for a later {1} — whatever you leave out stays outstanding.',
                [eligible_names.length, doctype]),
            confirm_label: __('Continue'),
            on_confirm: (selected) => {
                const chosen = submitted_pls.filter(p => selected.indexOf(p.name) !== -1);
                const deferred = eligible_names.filter(n => selected.indexOf(n) === -1);
                // Re-enter with just the chosen Pick Lists; the guard stops
                // this branch running a second time on the same click.
                show_bulk_dn_si_modal._picked = true;
                try {
                    show_bulk_dn_si_modal(frm, chosen, doctype, already_processed_count,
                        existing_drafts, deferred, draft_details);
                } finally {
                    show_bulk_dn_si_modal._picked = false;
                }
            },
        });
        return;
    }
    // What each existing draft already covers, item by item (draft_details,
    // captured at the top). The id alone cannot answer the only question
    // worth asking here — "is the thing I am about to create the same as the
    // one I already have?" — which is exactly how two identical drafts got
    // raised for the same pick (DN-26-00035 / DN-26-00036). Optional: a
    // caller with no details just gets the plain id list it always showed.
    const deferred_pls = deferred_arg;
    // This dialog can be opened straight from the dashboard's top-level
    // "Create DN / SI" action (order_flow.js), with no Sales Order widget
    // ever rendered on the page first — so the shared .so-* stylesheet
    // (normally injected once by whichever widget loads first) may not
    // exist yet. inject_so_styles() is a no-op once it's already there.
    inject_so_styles();

    if (!submitted_pls || !submitted_pls.length) {
        frappe.msgprint(__('No submitted Pick Lists found.'));
        return;
    }
    existing_drafts = existing_drafts || [];
    const route_doctype = doctype === 'Delivery Note' ? 'delivery-note' : 'sales-invoice';

    // A "Partly Delivered" Pick List still has a remaining, un-delivered
    // balance on its line — picked_qty minus what's already gone out via an
    // earlier DN/SI — so that remainder, not the full picked_qty, is what
    // this preview (and the actual document the server builds) must use.
    const grouped = {};
    let any_partial = false;
    submitted_pls.forEach(p => {
        const remaining = flt(p.picked_qty != null ? p.picked_qty : p.qty) - flt(p.delivered_qty || 0);
        if (remaining <= 0) return;

        const is_partial = (p.status || 'Open') === 'Partly Delivered';
        if (is_partial) any_partial = true;

        const key = `${p.item_code}||${p.warehouse}`;
        if (!grouped[key]) {
            grouped[key] = {
                item_code: p.item_code,
                item_name: p.item_name || '',
                warehouse: p.warehouse,
                qty: 0,
                pick_lists: new Set(),
                partial_pick_lists: new Set()
            };
        }
        grouped[key].qty += remaining;
        grouped[key].pick_lists.add(p.name);
        if (is_partial) grouped[key].partial_pick_lists.add(p.name);
    });

    if (!Object.keys(grouped).length) {
        frappe.msgprint(__('Every selected Pick List line is already fully delivered or invoiced — nothing left to create.'));
        return;
    }

    // Which of the rows about to be created are ALREADY on a draft. The
    // server refuses outright when a draft covers the lot
    // (create_dn_or_si_from_pick_lists), and nets off the overlap when it
    // covers only part — this says so up front, on the row itself, instead
    // of letting the user press the button to find out.
    const on_draft_by_item = {};
    draft_details.forEach(dd => (dd.items || []).forEach(it => {
        const e = on_draft_by_item[it.item_code] || (on_draft_by_item[it.item_code] = { qty: 0, docs: [] });
        e.qty += flt(it.qty);
        if (e.docs.indexOf(dd.name) === -1) e.docs.push(dd.name);
    }));

    // Every row already sitting on a draft = pressing Create would build a
    // second document for stock the first one already covers. The server
    // refuses that outright (create_dn_or_si_from_pick_lists), but an error
    // AFTER the click is the wrong place to learn it — the prompt is where
    // the duplicate belongs, named and quantified, with the existing
    // document offered instead of a Create button that cannot work.
    const grouped_rows = Object.values(grouped);
    const dup_rows = grouped_rows.filter(g => {
        const e = on_draft_by_item[g.item_code];
        return e && flt(e.qty) >= flt(g.qty) - 0.0001;
    });
    const all_duplicate = grouped_rows.length > 0 && dup_rows.length === grouped_rows.length;
    const dup_doc_names = [...new Set(dup_rows.flatMap(g => (on_draft_by_item[g.item_code] || {}).docs || []))];

    const rows_html = grouped_rows.map(g => `
        <tr>
            <td><b>${esc(g.item_name && g.item_name !== g.item_code ? g.item_name : g.item_code)}</b>
                ${g.item_name && g.item_name !== g.item_code ? `<div class="so-micro text-muted">${esc(g.item_code)}</div>` : ''}
                ${on_draft_by_item[g.item_code] ? `
                    <div class="so-micro" style="color:var(--so-red);font-weight:600;margin-top:2px;"
                         title="${esc(__('Already mapped on an existing draft — creating this again would deliver the same stock twice. The server nets this off, and refuses outright when the draft already covers everything.'))}">
                        <i class="fa fa-exclamation-triangle"></i>
                        ${__('{0} already on {1}', [flt(on_draft_by_item[g.item_code].qty),
    on_draft_by_item[g.item_code].docs.join(', ')])}
                    </div>` : ''}
            </td>
            <td>${esc(g.warehouse || '—')}</td>
            <td>${so_qty(g.qty)}</td>
            <td class="so-meta">${Array.from(g.pick_lists).map(name =>
        g.partial_pick_lists.has(name) ? `${esc(name)} <span class="so-chip" style="background:var(--so-orange);">Partial — remaining only</span>` : esc(name)
    ).join(', ')}</td>
        </tr>
    `).join('');

    const body_html = `
        <div class="so-modal">
            ${all_duplicate ? `
                <div class="so-alert so-alert--danger" style="border-left:3px solid var(--so-red);">
                    <div class="so-alert__icon" style="color:var(--so-red);"><i class="fa fa-ban"></i></div>
                    <div class="so-alert__body">
                        <div class="so-alert__title" style="color:var(--so-red);">${__('This would be a duplicate {0}', [doctype])}</div>
                        <div class="so-alert__text">${__('Every item below is already on {0} for this order, for the same quantity. Creating another would deliver the same stock twice — open the existing document and submit it instead.',
        [dup_doc_names.map(esc).join(', ') || __('an existing draft')])}</div>
                        <div class="so-alert__actions">
                            ${dup_doc_names.map(name => `
                                <a class="so-draft-link" href="/app/${route_doctype}/${encodeURIComponent(name)}" target="_blank">
                                    <i class="fa fa-external-link"></i> ${esc(name)}
                                </a>
                            `).join('')}
                        </div>
                    </div>
                </div>
            ` : ''}
            ${existing_drafts.length ? `
                <div class="so-alert so-alert--warning">
                    <div class="so-alert__icon"><i class="fa fa-exclamation-triangle"></i></div>
                    <div class="so-alert__body">
                        <div class="so-alert__title">${__('{0} already in progress', [doctype])}</div>
                        <div class="so-alert__text">${__('This order already has a draft {0} below. Open it to continue working on it — only make a new one if you specifically mean to create a separate document.', [doctype])}</div>
                        <div class="so-alert__actions">
                            ${existing_drafts.map(name => `
                                <a class="so-draft-link" href="/app/${route_doctype}/${encodeURIComponent(name)}" target="_blank">
                                    <i class="fa fa-external-link"></i> ${esc(name)}
                                </a>
                            `).join('')}
                        </div>
                        ${draft_details.length ? `
                            <div class="so-micro" style="margin-top:8px;">
                                ${draft_details.map(dd => `
                                    <div style="margin-top:3px;">
                                        <b>${esc(dd.name)}</b>${__(' already has')}:
                                        ${(dd.items || []).map(it =>
            `<span class="so-chip" style="background:var(--so-orange);color:#fff;margin-left:4px;">${esc(it.item_name || it.item_code)} ${flt(it.qty)} ${esc(it.uom || '')}</span>`
        ).join('')}
                                    </div>`).join('')}
                            </div>` : ''}
                    </div>
                </div>
            ` : ''}
            <div class="so-alert so-alert--info">
                <div class="so-alert__icon"><i class="fa fa-info-circle"></i></div>
                <div class="so-alert__body">
                    <div class="so-alert__text">${__('Creating a draft <b>{0}</b> mapping the items and quantities picked below:', [doctype])}</div>
                </div>
            </div>
            ${deferred_pls.length ? `
            <div class="so-alert so-alert--warning">
                <div class="so-alert__icon"><i class="fa fa-clock-o"></i></div>
                <div class="so-alert__body">
                    <div class="so-alert__title">${__('{0} Pick List(s) left out — still outstanding', [deferred_pls.length])}</div>
                    <div class="so-alert__text">${__('Not included in this {0}. Create another one for these when ready:', [doctype])}</div>
                    <div class="so-alert__actions">
                        ${deferred_pls.map(name => `
                            <a class="so-draft-link" href="/app/pick-list/${encodeURIComponent(name)}" target="_blank">
                                <i class="fa fa-external-link"></i> ${esc(name)}
                            </a>
                        `).join('')}
                    </div>
                </div>
            </div>` : ''}
            ${already_processed_count > 0 ? `
                <div class="so-alert so-alert--muted">
                    <div class="so-alert__icon"><i class="fa fa-check-circle"></i></div>
                    <div class="so-alert__body">
                        <div class="so-alert__text">${__('{0} Pick List line(s) are already fully delivered/invoiced and are not shown here — only lines with something outstanding appear below.', [already_processed_count])}</div>
                    </div>
                </div>
            ` : ''}
            ${any_partial ? `
                <div class="so-alert so-alert--muted">
                    <div class="so-alert__icon"><i class="fa fa-exclamation-circle"></i></div>
                    <div class="so-alert__body">
                        <div class="so-alert__text">${__('One or more Pick Lists below are already Partly Delivered — only their remaining, not-yet-delivered balance is included in the quantities shown.')}</div>
                    </div>
                </div>
            ` : ''}
            <div class="so-scroll">
            <table class="so-table">
                <thead>
                    <tr>
                        <th>Item Code</th>
                        <th>Warehouse</th>
                        <th>Qty</th>
                        <th>Source Pick List(s)</th>
                    </tr>
                </thead>
                <tbody>
                    ${rows_html}
                </tbody>
                <tfoot><tr>
                    <td colspan="2" class="so-num">${__('Total')} · ${grouped_rows.length} ${grouped_rows.length === 1 ? __('item') : __('items')}</td>
                    <td>${so_qty(grouped_rows.reduce((s, g) => s + flt(g.qty), 0))}</td>
                    <td></td>
                </tr></tfoot>
            </table>
            </div>
        </div>
    `;

    const dialog = new frappe.ui.Dialog({
        title: all_duplicate ? __('{0} already exists', [doctype]) : __(`Create ${doctype}`),
        size: 'large',
        fields: [
            { fieldtype: 'HTML', fieldname: 'content' }
        ],
        // Nothing left to create — the only useful button is the one that
        // opens what already exists. Offering "Create" here would only lead
        // to the server's refusal.
        primary_action_label: all_duplicate
            ? __('Open {0}', [dup_doc_names[0] || doctype])
            : __(`Create ${doctype}`),
        primary_action: () => {
            if (all_duplicate) {
                dialog.hide();
                if (dup_doc_names[0]) {
                    window.open(frappe.utils.get_form_link(doctype, dup_doc_names[0]), '_blank');
                }
                return;
            }
            dialog.hide();
            const confirm_msg = existing_drafts.length
                ? __('A draft <b>{0}</b> ({1}) already exists for this order. Create ANOTHER one for customer <b>{2}</b> anyway?',
                    [doctype, existing_drafts.map(esc).join(', '), esc(frm.doc.customer_name || frm.doc.customer)])
                : __('Create a draft <b>{0}</b> for customer <b>{1}</b> from these Pick Lists?',
                    [doctype, esc(frm.doc.customer_name || frm.doc.customer)]);
            frappe.confirm(
                confirm_msg,
                () => {
                    const unique_pls = Array.from(new Set(submitted_pls.map(p => p.name)));
                    frappe.call({
                        method: 'erp_dacsinc_custom.custom_script.create_dn_or_si_from_pick_lists',
                        args: {
                            sales_order: frm.doc.name,
                            pick_lists: unique_pls,
                            doctype: doctype
                        },
                        freeze: true,
                        freeze_message: __(`Creating ${doctype}…`),
                        callback: (r) => {
                            if (!r.message) return;
                            frappe.model.sync(r.message);
                            // Unsaved draft — a new tab has no access to this tab's
                            // client-side cache and would render blank.
                            frappe.set_route('Form', r.message.doctype, r.message.name);
                        }
                    });
                }
            );
        }
    });
    dialog.fields_dict.content.$wrapper.html(body_html);
    dialog.show();
}

// ================================================================
//  SECTION 10: GLOBAL EXPORTS
//  Frappe loads doctype_js in a module scope — functions used in
//  onclick="" HTML attributes must be explicitly on window so that
//  dynamically-generated table buttons can call them.
// ================================================================

window.create_pick_list_for_item = create_pick_list_for_item;
window.create_pick_list_for_bulk = create_pick_list_for_bulk;
window.show_details_modal = show_details_modal;
window.show_picked_others_details_modal = show_picked_others_details_modal;
window.show_bulk_dn_si_modal = show_bulk_dn_si_modal;
// The Order Flow dashboard's "Submit Pick List" action opens this same
// review-and-submit table rather than redirecting to the Pick List form.
window.show_so_picklists_modal = show_so_picklists_modal;
// Used by the Order Flow dashboard too (it frappe.require()s this file), so
// its create-from actions get the same select-your-sources step and the same
// detailed preview instead of a second, thinner implementation of both.
window.so_pick_source_docs = so_pick_source_docs;
window.so_show_mapped_doc_preview = so_show_mapped_doc_preview;

// Next Action commands
window.so_open_doc = so_open_doc;
window.so_prompt_dn_or_si = so_prompt_dn_or_si;
window.so_make_sales_invoice_with_stock = so_make_sales_invoice_with_stock;
window.so_make_material_request = so_make_material_request;
window.so_make_sales_invoice = so_make_sales_invoice;
window.so_make_sales_invoice_from_dn = so_make_sales_invoice_from_dn;
window.so_make_sales_invoice_from_all_dns = so_make_sales_invoice_from_all_dns;
window.so_make_rm_material_request = so_make_rm_material_request;
// Reached from an inline onclick on the per-row "Request Raw Material"
// action (see so_buy_btn), so it has to live on window like the rest.
window.so_make_rm_material_request_all = so_make_rm_material_request_all;
window.so_make_po_from_mr = so_make_po_from_mr;
window.so_make_purchase_order = so_make_purchase_order;
window.so_make_subcontract_po = so_make_subcontract_po;
window.so_submit_pick_list = so_submit_pick_list;
window.so_confirm_submit_pick_list = so_confirm_submit_pick_list;
window.so_fix_stale_pick_lists = so_fix_stale_pick_lists;

// ================================================================
//  REALTIME: the Item Stock & Action Plan refreshes itself
//  Every document in the order flow (SO, MR, PO, PR, Pick List, DN, SI,
//  SCO, SCR, Stock Entry, Embroidery Work Order…) publishes
//  "order_flow_changed" with the Sales Orders and item codes it touches
//  (order_flow_api.broadcast_order_flow_change). An open Sales Order form
//  re-renders its widget when the change concerns this order, one of its
//  items, or one of their raw materials — whoever made it, from whichever
//  screen — so no manual reload is needed. Debounced (one action often
//  saves several documents), and deferred while a popup is open so the
//  table never changes under an open dialog.
// ================================================================
(function so_listen_realtime() {
    if (window.__so_realtime_bound || !frappe.realtime) return;
    window.__so_realtime_bound = true;
    let timer = null;
    const touches = (frm, msg) => {
        if ((msg.sales_orders || []).includes(frm.doc.name)) return true;
        const codes = new Set();
        Object.values(frm.custom_stock_data || {}).forEach(d => {
            codes.add(d.item_code);
            ((d.rm_procurement_status || {}).rm_items_status || []).forEach(r => codes.add(r.rm_code));
        });
        return (msg.item_codes || []).some(c => codes.has(c));
    };
    const run = (frm) => {
        if (window.cur_frm !== frm) return;
        if ($('.modal:visible').length) {
            // Wait for the open dialog to close, then refresh once.
            $(document).one('hidden.bs.modal', () => setTimeout(() => run(frm), 300));
            return;
        }
        generate_stock_overview_table(frm);
    };
    frappe.realtime.on('order_flow_changed', (msg) => {
        const frm = window.cur_frm;
        if (!frm || frm.doctype !== 'Sales Order' || frm.is_new() || !frm.custom_stock_data) return;
        if (!touches(frm, msg || {})) return;
        clearTimeout(timer);
        timer = setTimeout(() => run(frm), 1200);
    });
})();


// ================================================================
//  ORDER STATUS — "where is this order, exactly?"
//  Every line split across the steps (Not Started → Requested → On PO /
//  Being Made → In Stock → At Embroidery → Picking → Picked → To Be
//  Dispatched → Dispatched → Delivered), one sentence per line, and the
//  whole order's progress. Data: order_flow_api.get_so_overall_status (the
//  same figures as the Item Stock & Action Plan). Used by the Sales Order
//  form and the Order Flow dashboard.
// ================================================================
window.so_show_order_status = function (sales_order) {
    frappe.call({
        method: 'erp_dacsinc_custom.order_flow_api.get_so_overall_status',
        args: { sales_order: sales_order }, freeze: true, freeze_message: __('Reading order status…')
    }).then(r => {
        const st = r.message; if (!st) return;
        const e = (v) => frappe.utils.escape_html(v == null ? '' : String(v));
        const f = (n) => { const v = flt(n); return Math.abs(v - Math.round(v)) < 0.0005 ? String(Math.round(v)) : v.toFixed(2); };
        const color = { ready: '#16a34a', dn: '#2563eb', wait: '#f59e0b', planned: '#7c3aed', draft: '#94a3b8', info: '#0891b2', blocked: '#dc2626' };
        // Display order: left = furthest behind, right = done — reads like a road.
        const steps = st.steps.slice().reverse();
        const seg = (step, qty, total) => qty > 0.001
            ? `<div title="${e(step.label)}: ${f(qty)}" style="width:${(100 * qty / total).toFixed(2)}%; background:${color[step.tone]}; height:100%;"></div>` : '';
        const bar = (vals, total) => `<div style="display:flex; height:12px; border-radius:6px; overflow:hidden; background:#e5e7eb; min-width:140px;">
            ${steps.map(sp => seg(sp, flt(vals[sp.key]), total || 1)).join('')}</div>`;
        const legend = steps.filter(sp => flt(st.totals[sp.key]) > 0.001).map(sp =>
            `<span style="display:inline-flex; align-items:center; gap:4px; margin:0 10px 4px 0; font-size:11px;">
                <span style="width:10px; height:10px; border-radius:2px; background:${color[sp.tone]};"></span>${e(sp.label)} <b>${f(st.totals[sp.key])}</b></span>`).join('');
        const rows = st.lines.map(l => `
            <tr>
                <td><b>${e(l.item_code)}</b>${l.item_name && l.item_name !== l.item_code ? `<div class="text-muted" style="font-size:11px;">${e(l.item_name)}</div>` : ''}
                    ${l.bom_no ? `<div style="font-size:10px; color:#2563eb;"><i class="fa fa-sitemap"></i> ${e(l.bom_no)}</div>` : ''}</td>
                <td class="text-right" style="font-weight:600;">${f(l.ordered)} <span class="text-muted" style="font-size:10px;">${e(l.uom || '')}</span></td>
                <td style="min-width:160px;">${bar(l.steps, l.ordered)}</td>
                <td style="font-size:12px;">${l.done ? '<span style="color:#16a34a; font-weight:700;"><i class="fa fa-check-circle"></i> All delivered</span>' : e(l.where)}
                    ${l.note ? `<div style="font-size:11px; color:#dc2626; font-weight:600;">→ ${e(l.note)}</div>` : ''}</td>
            </tr>`).join('');
        const d = new frappe.ui.Dialog({
            title: __('Order Status — {0}', [st.sales_order]),
            size: 'extra-large',
            fields: [{
                fieldtype: 'HTML', fieldname: 'h', options: `
                <div style="display:flex; flex-wrap:wrap; gap:16px; align-items:center; margin-bottom:12px; font-size:12px;">
                    <div><b>${e(st.customer_name || st.customer)}</b><div class="text-muted">${__('Ordered')} ${e(frappe.datetime.str_to_user(st.transaction_date))}${st.delivery_date ? ' · ' + __('Due') + ' ' + e(frappe.datetime.str_to_user(st.delivery_date)) : ''} · ${e(st.status)}</div></div>
                    <div style="flex:1; min-width:220px;">
                        ${bar(st.totals, st.totals.ordered)}
                        <div style="margin-top:4px;"><b>${Math.round(flt(st.pct_delivered))}%</b> ${__('delivered')} · <b>${Math.round(flt(st.pct_dispatched))}%</b> ${__('dispatched')} · ${__('{0} of {1} items complete', [st.lines_done, st.lines_total])}</div>
                    </div>
                </div>
                <div style="margin-bottom:8px;">${legend}</div>
                <table class="table table-sm table-bordered" style="font-size:12px;">
                    <thead><tr class="bg-light"><th>${__('Item')}</th><th class="text-right">${__('Ordered')}</th><th>${__('Progress')}</th><th>${__('Where it is now')}</th></tr></thead>
                    <tbody>${rows}</tbody>
                    <tfoot><tr style="font-weight:700;background:#f5f7fa;">
                        <td>${__('Total')} · ${st.lines.length} ${st.lines.length === 1 ? __('item') : __('items')}</td>
                        <td class="text-right">${f(st.totals.ordered)}</td>
                        <td colspan="2"></td>
                    </tr></tfoot>
                </table>`
            }]
        });
        d.show();
    });
};

// Attached images / files of an Embroidery Work Order, as thumbnails:
// up to 4 small squares (click = full size in a popup), "+N" for more,
// a paper-clip + name for non-image files. Data: so_embroidery.ewo_attachments.
function so_ewo_thumbs(atts, ewo) {
    atts = atts || [];
    if (!atts.length) return '';
    const e = (v) => frappe.utils.escape_html(v == null ? '' : String(v));
    const shown = atts.slice(0, 4);
    const more = atts.length - shown.length;
    return `<div class="ewo-thumbs" style="display:flex; flex-wrap:wrap; gap:4px; margin-top:4px; align-items:center;">
        ${shown.map(a => a.is_image
        ? `<a href="#" onclick="so_view_attachment('${encodeURI(a.file_url)}', '${e(ewo || '').replace(/'/g, "&#39;")}'); return false;"
                  title="${e(a.file_name)}" style="display:inline-block; width:32px; height:32px; border:1px solid var(--border-color, #d1d8dd); border-radius:4px; overflow:hidden; background:#fff;">
                   <img src="${encodeURI(a.file_url)}" loading="lazy" style="width:100%; height:100%; object-fit:cover; display:block;"></a>`
        : `<a href="${encodeURI(a.file_url)}" target="_blank" title="${e(a.file_name)}" style="font-size:11px; max-width:120px; overflow:hidden; text-overflow:ellipsis; white-space:nowrap;">📎 ${e(a.file_name)}</a>`).join('')}
        ${more > 0 ? `<a href="#" data-atts="${encodeURIComponent(JSON.stringify(atts))}" onclick="so_ewo_gallery(this, '${e(ewo || '').replace(/'/g, "&#39;")}'); return false;" style="font-size:11px; font-weight:600;" title="${__('See all attachments')}">+${more}</a>` : ''}
    </div>`;
}
window.so_view_attachment = function (url, ewo) {
    const d = new frappe.ui.Dialog({
        title: ewo ? __('Embroidery — {0}', [ewo]) : __('Attachment'),
        size: 'large',
        fields: [{
            fieldtype: 'HTML', options: `<div style="text-align:center;">
            <img src="${url}" style="max-width:100%; max-height:70vh; border-radius:4px;">
            <div style="margin-top:8px;"><a href="${url}" target="_blank"><i class="fa fa-external-link"></i> ${__('Open in new tab')}</a></div></div>`
        }]
    });
    d.show();
};
window.so_ewo_thumbs = so_ewo_thumbs;

// All attachments of one work order in a popup (the "+N" on the thumbnails).
window.so_ewo_gallery = function (el, ewo) {
    let atts = [];
    try { atts = JSON.parse(decodeURIComponent(el.getAttribute('data-atts') || '[]')); } catch (e) { atts = []; }
    const e = (v) => frappe.utils.escape_html(v == null ? '' : String(v));
    const d = new frappe.ui.Dialog({
        title: ewo ? __('Embroidery — {0}', [ewo]) : __('Attachments'),
        size: 'large',
        fields: [{
            fieldtype: 'HTML', options: `<div style="display:flex; flex-wrap:wrap; gap:10px;">${atts.map(a => a.is_image
                ? `<a href="${encodeURI(a.file_url)}" target="_blank" title="${e(a.file_name)}"><img src="${encodeURI(a.file_url)}" style="width:160px; height:160px; object-fit:cover; border:1px solid #d1d8dd; border-radius:6px;"></a>`
                : `<a href="${encodeURI(a.file_url)}" target="_blank">📎 ${e(a.file_name)}</a>`).join('')}</div>`
        }]
    });
    d.show();
};


/**
 * Every embroidery trip of one Sales Order, all items together — what the
 * Sales Tracker opens for "Track Embroidery" / the Job count, instead of the
 * Embroidery Work Order form (kept internal). Receive, Print and images per
 * trip, like the per-item history.
 */
window.so_show_so_embroidery = function (sales_order) {
    frappe.call({
        method: 'erp_dacsinc_custom.so_embroidery.get_so_fp_embroidery_items',
        args: { sales_order: sales_order }, freeze: true
    }).then(r => {
        const items = ((r.message || {}).items || []).filter(it => (it.embroidery_history || []).length);
        const f = (n) => flt(n, 2).toFixed(2).replace(/\.00$/, '');
        const trips = [];
        items.forEach(it => (it.embroidery_history || []).forEach(t => trips.push({ ...t, item_code: it.item_code })));
        const rows = trips.map(t => `
            <tr>
                <td><b>${esc(t.item_code)}</b></td>
                <td><b>${esc(t.ewo)}</b><div class="so-micro">${t.date ? esc(frappe.datetime.str_to_user(t.date)) : ''}${t.jobber ? ' · ' + esc(t.jobber) : ''}</div>
                    ${so_ewo_thumbs(t.attachments, t.ewo)}</td>
                <td class="text-right">${f(t.sent)}</td><td class="text-right">${f(t.received)}</td>
                <td class="text-right" style="font-weight:700; color:${flt(t.at_jobber) > 0.001 ? '#6b21a8' : '#166534'};">${f(t.at_jobber)}</td>
                <td style="white-space:nowrap;">${flt(t.at_jobber) > 0.001
                ? `<button class="so-btn so-btn--primary" onclick="so_receive_embroidery('${js_str(t.ewo)}','${js_str(t.ewo_item || '')}',${flt(t.at_jobber)},'${js_str(sales_order)}')"><i class="fa fa-download"></i> ${__('Receive')}</button>`
                : `<span class="so-pill so-pill--ready"><i class="fa fa-check"></i> ${__('All back')}</span>`}
                    <button class="so-btn" onclick="so_print_ewo('${js_str(t.ewo)}')"><i class="fa fa-print"></i></button></td>
            </tr>`).join('');
        const d = new frappe.ui.Dialog({
            title: __('Embroidery — {0}', [sales_order]),
            size: 'extra-large',
            fields: [{
                fieldtype: 'HTML', options: trips.length ? `
                <div style="text-align:right; margin-bottom:6px;">
                    <button class="so-btn" onclick='so_print_ewo(${JSON.stringify([...new Set(trips.map(t => t.ewo))]).replace(/'/g, "&#39;")})'><i class="fa fa-print"></i> ${__('Print All')}</button></div>
                <table class="table table-sm table-bordered" style="font-size:12px;">
                    <thead><tr class="bg-light"><th>${__('Item')}</th><th>${__('Work Order')}</th><th class="text-right">${__('Sent')}</th>
                        <th class="text-right">${__('Received')}</th><th class="text-right">${__('At Jobber')}</th><th>${__('Action')}</th></tr></thead>
                    <tbody>${rows}</tbody>
                    <tfoot><tr style="font-weight:700;background:#f5f7fa;">
                        <td colspan="2">${__('Total')} · ${trips.length} ${trips.length === 1 ? __('trip') : __('trips')}</td>
                        <td class="text-right">${f(trips.reduce((a, t) => a + flt(t.sent), 0))}</td>
                        <td class="text-right">${f(trips.reduce((a, t) => a + flt(t.received), 0))}</td>
                        <td class="text-right">${f(trips.reduce((a, t) => a + flt(t.at_jobber), 0))}</td>
                        <td></td>
                    </tr></tfoot>
                </table>` : `<div class="text-muted">${__('Nothing sent for embroidery from this order yet.')}</div>`
            }]
        });
        d.show();
    });
};


// Merchandiser User who is not an admin (same rule as order_flow_api.is_scoped_merchandiser_for_doctype).
function so_is_scoped_merchandiser() {
    const r = frappe.user_roles || [];
    return r.includes('Merchandiser User') && frappe.session.user !== 'Administrator'
        && !['System Manager', 'Super Admin', 'Admin'].some((x) => r.includes(x));
}

// Remove standard buttons from a form's "Create" menu, repeating for 2 s because ERPNext adds
// some of them after its own async calls. Shared by sales_order.js, delivery_note.js and
// sales_invoice.js (defined here and in the other two only if missing).
function dacs_hide_create_buttons(frm, labels) {
    const remover = () => labels.forEach(l => frm.remove_custom_button(__(l), __('Create')));
    remover();
    [300, 800, 1500, 2500].forEach(delay => setTimeout(remover, delay));
}
