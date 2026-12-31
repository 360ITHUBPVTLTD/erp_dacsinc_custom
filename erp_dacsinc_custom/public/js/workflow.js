class WorkflowOverride extends frappe.ui.form.States {
    show_actions() {
        // console.log("WorkflowOverride: show_actions() executed"); // Add log
        let added = false;
        const me = this;

        if (this.frm.doc.__unsaved === 1) {
            // console.log("Document is unsaved, skipping workflow actions.");
            return;
        }

        frappe.workflow.get_transitions(this.frm.doc).then((transitions) => {
            // console.log("Available transitions:", transitions);
            this.frm.page.clear_actions_menu();
            transitions.forEach((d) => {

                // console.log("Checking transition:", d.action);
                if (frappe.user_roles.includes(d.allowed)) {
                    // console.log("User has access to transition:", d.action);
                    added = true;
                    me.frm.page.add_action_item(__(d.action), function wf_action() {
                        // console.log("Workflow action triggered:", d.action);
                        if (me.frm.doc.doctype === "Lead") {
                            frappe.confirm(
                                __(`Are you sure you want to proceed with ${d.action}?`),
                                () => {
                                    // console.log("User confirmed:", d.action);
                                    
                                 



                                    if (d.action === "Move to Order") {
                                        let p = frappe.prompt([ 
                                            {
                                                fieldtype: 'Currency',
                                                label: __('PO Value'),
                                                fieldname: 'po_value',
                                                reqd: 1
                                            },
                                           
                                        ], function (values) {
                                            let lead_id = me.frm.doc.name; // Get current Lead ID

                                            me.frm.set_value('custom_po_value', values.po_value);
                                            me.frm.set_value('custom_lead_type', 'WON');
                                            me.frm.save().then(() => {
                                                me.apply_workflow_action(d);
                                               

                                            });

                                        }, __('Enter PO Value'));
                                        if (p && p.$wrapper) {
                                            p.$wrapper.addClass('dac-wide-modal');
                                        }    // Title for the prompt
                                    }





                                    else if (d.action === "Lost Enquiry") {
                                        let p = frappe.prompt([
                                            {
                                                fieldtype: 'Link',
                                                options: 'Lost Enquiry Reasons',  // Corrected from 'Option' to 'options'
                                                label: __('Reason for Unqualified Lead'),
                                                fieldname: 'lost_reason',
                                                reqd: 1
                                            },
                                            {
                                                fieldtype: 'Text',
                                                label: __('Reason for Unqualified Lead Description'),
                                                fieldname: 'lost_reason_description',
                                                reqd: 1
                                            }
                                        ], function (values) {
                                            let lead_id = me.frm.doc.name; // Get current Lead ID

                                            me.frm.set_value('custom_lost_enquiry_reason', values.lost_reason);
                                            me.frm.set_value('custom_lost_enquiry_description', values.lost_reason_description);
                                            me.frm.set_value('custom_lead_type', 'LOST');
                                            me.frm.save().then(() => {
                                                me.apply_workflow_action(d);
                                               

                                            });

                                        }, __('Enter Lost Enquiry Reason'));
                                        if (p && p.$wrapper) {
                                            p.$wrapper.addClass('dac-wide-modal');
                                        }  // Title for the prompt
                                    }
   
                                    else if (d.action === "Lost Pipeline") {
                                        let p = frappe.prompt([
                                            {
                                                fieldtype: 'Link',
                                                options: 'Quotation Lost Reason',  // Corrected from 'Option' to 'options'
                                                label: __('Reason for Lost'),
                                                fieldname: 'lost_reason',
                                                reqd: 1
                                            },
                                            {
                                                fieldtype: 'Text',
                                                label: __('Reason for Lost Description'),
                                                fieldname: 'lost_reason_description',
                                                reqd: 1
                                            }
                                        ], function (values) {
                                            let lead_id = me.frm.doc.name; // Get current Lead ID

                                            me.frm.set_value('custom_lost_pipeline_reason', values.lost_reason);
                                            me.frm.set_value('custom_lost_pipeline_description', values.lost_reason_description);
                                            me.frm.set_value('custom_lead_type', 'LOST');
                                            me.frm.save().then(() => {
                                                me.apply_workflow_action(d);
                                                

                                            });

                                        }, __('Enter Lost Pipeline'));
                                        if (p && p.$wrapper) {
                                            p.$wrapper.addClass('dac-wide-modal');
                                        }  // Title for the prompt
                                    }
                                    

                                    else if (d.action === "Reset Lead Status") {
                                        // Clear the specific fields
                                        me.frm.set_value('custom_po_value', '');
                                        me.frm.set_value('custom_lost_pipeline_reason', '');
                                        me.frm.set_value('custom_lost_pipeline_description', '');
                                        me.frm.set_value('custom_lost_enquiry_reason', '');
                                        me.frm.set_value('custom_lost_enquiry_description', '');

                                        // Save the document first
                                        me.frm.save().then(() => {
                                            // Then apply the workflow action
                                            me.apply_workflow_action(d);
                                        });
                                    }


                                    else {
                                        me.apply_workflow_action(d);
                                    }
                                },
                                () => {
                                    // console.log("Workflow action cancelled by the user.");
                                }
                            );
                        } 
                       
                        
                        
                        else if (me.frm.doc.doctype === "Sales Order") {
                            // Final approval: the one-step Final Approve dialog (items & prices, BOM check, customer
                            // details) — the same as the Order Flow page's Final Approve.
                            if (d.action === "Approve" && me.frm.doc.workflow_state === "Pending Final Approval") {
                                dacs_final_approve_dialog(me.frm.doc.name, { on_done: () => me.frm.reload_doc() });
                                return;
                            }
                            if (d.action === "Reject" || d.action.toLowerCase().includes("reject")) {
                                frappe.prompt([
                                    {
                                        fieldtype: 'Small Text',
                                        fieldname: 'comment',
                                        label: __('Reason for Rejection'),
                                        reqd: 1
                                    }
                                ], (values) => {
                                    frappe.call({
                                        method: 'erp_dacsinc_custom.order_flow_api.reject_sales_orders',
                                        args: {
                                            sales_orders: [me.frm.doc.name],
                                            comment: values.comment
                                        }
                                    }).then(() => {
                                        frappe.show_alert({message: __('Sales Order Rejected successfully'), color: 'green'});
                                        me.frm.reload_doc();
                                    });
                                }, __('Enter Rejection Comment'));
                            } else if (d.action === "Approve" || (d.action === "Submit for Merchandiser Approval" && (frappe.user_roles.includes("Merchandiser User") || frappe.user_roles.includes("Operations Manager")))) {
                                if (me.frm.doc.workflow_state === "Draft" || me.frm.doc.workflow_state === "Rejected" || me.frm.doc.workflow_state === "Pending Merchandiser Approval" || me.frm.doc.workflow_state === "Pending Final Approval") {
                                    frappe.call({
                                        method: 'erp_dacsinc_custom.order_flow_api.verify_customer_details',
                                        args: { sales_order: me.frm.doc.name }
                                    }).then(r => {
                                        const res = r.message;
                                        if (!res) {
                                            me.apply_workflow_action(d);
                                            return;
                                        }
                                        
                                        const fields = wf_customer_verify_fields(res, () => dialog);
                                        // Rate vs last bill, under the customer notice (dacs_rate_compare)
                                        fields.splice(1, 0, { fieldtype: 'HTML', fieldname: 'rate_cmp' });

                                        // No "Skip Delivery Note (Direct Billing)" control here —
                                        // same reasoning as the Order Flow page's copy of this
                                        // dialog: approval verifies the customer, it does not decide
                                        // how the order ships or bills. The argument is not sent
                                        // either, so an order that already carries the flag keeps it
                                        // through approval rather than being reset by an absent
                                        // checkbox.

                                         const dialog = new frappe.ui.Dialog({
                                             title: __('Verify Customer Details'),
                                             size: 'large',
                                             fields: fields,
                                             primary_action_label: __('Update Customer & Approve SO'),
                                             primary_action: (values) => {
                                                 const btn_primary = dialog.get_primary_btn();
                                                 const btn_secondary = dialog.get_secondary_btn();
                                                 if (btn_primary) btn_primary.attr("disabled", true).addClass("disabled");
                                                 if (btn_secondary) btn_secondary.attr("disabled", true).addClass("disabled");

                                                 const enable_buttons = () => {
                                                     if (btn_primary) btn_primary.attr("disabled", false).removeClass("disabled");
                                                     if (btn_secondary) btn_secondary.attr("disabled", false).removeClass("disabled");
                                                 };

                                                 if (values.skip_comment && values.skip_comment.trim()) {
                                                     frappe.call({
                                                         method: 'erp_dacsinc_custom.order_flow_api.approve_sales_order_with_comment',
                                                         args: {
                                                             sales_order: me.frm.doc.name,
                                                             comment: values.skip_comment
                                                         },
                                                         error: enable_buttons
                                                     }).then(() => {
                                                         dialog.hide();
                                                         frappe.show_alert({message: __('Sales Order approved with comment successfully'), color: 'green'});
                                                         me.frm.reload_doc();
                                                     });
                                                     return;
                                                 }
                                                 
                                                 let contact_data = null;
                                                 if (values.contact_first_name) {
                                                     contact_data = JSON.stringify({
                                                         first_name: values.contact_first_name,
                                                         mobile_no: values.contact_mobile_no,
                                                         email: values.contact_email
                                                     });
                                                 }

                                                 wf_check_billing_gst(me.frm.doc.name, values).then((go_on) => {
                                                 if (!go_on) return enable_buttons();
                                                 frappe.call({
                                                     method: 'erp_dacsinc_custom.order_flow_api.save_and_approve_sales_order',
                                                     args: {
                                                         sales_order: me.frm.doc.name,
                                                         gstin: values.gstin || null,
                                                         gst_category: values.gst_category || null,
                                                         tax_category: values.tax_category || null,
                                                         billing_address: values.billing_address || null,
                                                         shipping_address: values.shipping_address || null,
                                                         contact_data: contact_data
                                                     },
                                                     error: enable_buttons
                                                 }).then(() => {
                                                     dialog.hide();
                                                     frappe.show_alert({message: __('Customer details updated and Sales Order approved'), color: 'green'});
                                                     me.frm.reload_doc();
                                                 });
                                                 });
                                             },
                                             secondary_action_label: __('Skip & Approve'),
                                             secondary_action: () => {
                                                 const values = dialog.get_values();
                                                 if (!values || !values.skip_comment || !values.skip_comment.trim()) {
                                                     frappe.msgprint(__('Please enter a comment in the field below first.'));
                                                     return;
                                                 }
                                                 const btn_primary = dialog.get_primary_btn();
                                                 const btn_secondary = dialog.get_secondary_btn();
                                                 if (btn_primary) btn_primary.attr("disabled", true).addClass("disabled");
                                                 if (btn_secondary) btn_secondary.attr("disabled", true).addClass("disabled");

                                                 const enable_buttons = () => {
                                                     if (btn_primary) btn_primary.attr("disabled", false).removeClass("disabled");
                                                     if (btn_secondary) btn_secondary.attr("disabled", false).removeClass("disabled");
                                                 };

                                                 frappe.call({
                                                     method: 'erp_dacsinc_custom.order_flow_api.approve_sales_order_with_comment',
                                                     args: {
                                                         sales_order: me.frm.doc.name,
                                                         comment: values.skip_comment
                                                     },
                                                     error: enable_buttons
                                                 }).then(() => {
                                                     dialog.hide();
                                                     frappe.show_alert({message: __('Sales Order approved with comment successfully'), color: 'green'});
                                                     me.frm.reload_doc();
                                                 });
                                             }
                                         });

                                        wf_enable_new_address_customer_prefill(dialog, res.customer);
                                        dialog.show();
                                        dacs_rate_compare(dialog.fields_dict.rate_cmp.$wrapper, me.frm.doc.name);
                                    });
                                } else {
                                    me.apply_workflow_action(d);
                                }
                            } else {
                                me.apply_workflow_action(d);
                            }
                        }
                        else {
                            me.apply_workflow_action(d);
                        }
                    });
                }
            });

            this.setup_btn(added);
        });
    }

    apply_workflow_action(transition) {
        const me = this;
        
     
        
        return new Promise((resolve, reject) => {
            frappe.dom.freeze();
            me.frm.selected_workflow_action = transition.action;

            me.frm.script_manager.trigger("before_workflow_action").then(() => {
                frappe
                    .xcall("frappe.model.workflow.apply_workflow", {
                        doc: me.frm.doc,
                        action: transition.action
                    })
                    .then((doc) => {
                        frappe.model.sync(doc);
                        me.frm.refresh();
                        me.frm.selected_workflow_action = null;
                        me.frm.script_manager.trigger("after_workflow_action");
                        resolve();
                    })
                    .catch((error) => {
                        console.error(error);
                        reject(error);
                    })
                    .finally(() => {
                        frappe.dom.unfreeze();
                    });
            });
        });
    }
}


frappe.ui.form.States = WorkflowOverride;

// Same formatted-address preview shown beneath Sales Order's own address
// Link fields — kept in sync with the order_flow.js dashboard's equivalent
// (of_refresh_address_preview), duplicated here under a wf_ prefix since
// both files load together on the desk. Uses set_value (not raw HTML) so
// the preview renders inside the same read-only "boxed" control Sales
// Order itself uses for address_display.
function wf_refresh_address_preview(dialog, link_fieldname, preview_fieldname) {
    const address_name = dialog.get_value(link_fieldname);
    if (!address_name) {
        dialog.set_value(preview_fieldname, '');
        return;
    }
    frappe.xcall('frappe.contacts.doctype.address.address.get_address_display', { address_dict: address_name })
        .then(address_display => {
            dialog.set_value(preview_fieldname, address_display || '');
        });
}

// Same GST Category helpers as order_flow.js's of_gst_category_options /
// of_guess_gst_category / of_sync_gst_category — see that file's comments.
function wf_gst_category_options() {
    const docfield = frappe.meta.get_docfield('Customer', 'gst_category');
    return (docfield && docfield.options)
        || 'Registered Regular\nRegistered Composition\nUnregistered\nSEZ\nOverseas\nDeemed Export\nUIN Holders\nTax Deductor\nTax Collector\nInput Service Distributor';
}

function wf_guess_gst_category(gstin) {
    if (typeof india_compliance === 'undefined' || !india_compliance.guess_gst_category) return '';
    return india_compliance.guess_gst_category((gstin || '').trim(), undefined) || '';
}

function wf_sync_gst_category(dialog) {
    const guessed = wf_guess_gst_category(dialog.get_value('gstin'));
    if (guessed) dialog.set_value('gst_category', guessed);
}

function wf_esc(v) {
    if (v === undefined || v === null) return '';
    return String(v).replace(/&/g, '&amp;').replace(/</g, '&lt;')
        .replace(/>/g, '&gt;').replace(/"/g, '&quot;').replace(/'/g, '&#39;');
}

// Same scoped make_quick_entry patch as order_flow.js's
// of_enable_new_address_customer_prefill — see that function's comment for
// why cur_frm-based guessing can't be relied on here either (the Sales
// Order form IS the cur_frm at this point, but without this override its
// own doctype/name would be guessed instead of the Customer).
function wf_enable_new_address_customer_prefill(dialog, customer_name) {
    const original_make_quick_entry = frappe.ui.form.make_quick_entry;
    frappe.ui.form.make_quick_entry = function (doctype, after_insert, init_callback, doc, force) {
        if (doctype !== 'Address') {
            return original_make_quick_entry(doctype, after_insert, init_callback, doc, force);
        }
        const wrapped_init_callback = (qe_dialog) => {
            if (init_callback) init_callback(qe_dialog);
            qe_dialog.set_value('link_doctype', 'Customer').then(() => {
                return qe_dialog.set_value('link_name', customer_name);
            }).then(() => {
                qe_dialog.set_df_property('link_doctype', 'read_only', 1);
                qe_dialog.set_df_property('link_name', 'read_only', 1);
            });
        };
        return original_make_quick_entry(doctype, after_insert, wrapped_init_callback, doc, force);
    };
    const existing_onhide = dialog.onhide;
    dialog.onhide = () => {
        frappe.ui.form.make_quick_entry = original_make_quick_entry;
        existing_onhide && existing_onhide();
    };
}

// Before a Sales Order's FINAL approval (Sales Order form and the Order Flow page): show
// which rows carry a BOM — they go to a Subcontract PO — and which are normal items, and
// let the approver go on only after ticking that they checked it. After final approval a
// normal row can't become a BOM row (or the other way round). Resolves true to approve.
window.dacs_confirm_bom_split = function (sales_orders) {
    const esc = (t) => frappe.utils.escape_html(String(t == null ? "" : t));
    return new Promise((resolve) => {
        frappe.call({
            method: "erp_dacsinc_custom.order_flow_api.get_bom_split",
            args: { sales_orders: sales_orders },
        }).then((r) => {
            const data = r.message || {};
            let bom_total = 0, plain_total = 0;
            const table = (rows, with_bom) => rows.length
                ? `<table class="table table-bordered table-condensed" style="margin:4px 0 10px;font-size:12px;">
                    <thead><tr><th style="width:40px;">#</th><th>${__("Item")}</th><th style="width:110px;text-align:right;">${__("Qty")}</th>
                    ${with_bom ? `<th>${__("BOM")}</th>` : ""}</tr></thead>
                    <tbody>${rows.map((x) => `<tr><td>${x.idx}</td><td><b>${esc(x.item_code)}</b>${x.item_name && x.item_name !== x.item_code ? `<br><span class="text-muted">${esc(x.item_name)}</span>` : ""}</td>
                    <td style="text-align:right;">${esc(x.qty)} ${esc(x.uom)}</td>${with_bom ? `<td>${esc(x.bom_no)}</td>` : ""}</tr>`).join("")}</tbody>
                    <tfoot><tr style="font-weight:700;background:#f5f7fa;"><td></td><td style="text-align:right;">${__("Total")} · ${rows.length}</td><td style="text-align:right;">${flt(rows.reduce((s, x) => s + flt(x.qty), 0), 2)}</td>${with_bom ? "<td></td>" : ""}</tr></tfoot></table>`
                : `<div class="text-muted" style="margin:2px 0 10px;font-size:12px;">${__("None")}</div>`;
            const body = Object.entries(data).map(([so, v]) => {
                const bom = v.rows.filter((x) => x.bom_no), plain = v.rows.filter((x) => !x.bom_no);
                bom_total += bom.length; plain_total += plain.length;
                return `<div style="border:1px solid var(--border-color);border-radius:8px;padding:10px 12px;margin-bottom:12px;">
                    <div style="font-weight:700;margin-bottom:6px;">${esc(so)} <span class="text-muted" style="font-weight:400;">· ${esc(v.customer)}</span></div>
                    <div style="color:var(--orange-600);font-weight:700;"><i class="fa fa-industry"></i> ${__("Has a BOM — goes to a Subcontract PO")} (${bom.length})</div>
                    ${table(bom, true)}
                    <div style="color:var(--green-600);font-weight:700;"><i class="fa fa-cube"></i> ${__("No BOM — normal item")} (${plain.length})</div>
                    ${table(plain, false)}</div>`;
            }).join("");
            if (!body) { resolve(false); return; }
            let done = false;
            const d = new frappe.ui.Dialog({
                title: __("Check BOM and normal items before final approval"),
                size: "large",
                fields: [
                    { fieldtype: "HTML", fieldname: "intro", options: `<div class="alert alert-warning" style="margin-bottom:12px;">
                        ${__("Rows with a BOM go to a Subcontract PO; rows without one are normal items. <b>After final approval this can't be changed.</b> If a row is wrong, cancel and correct the Sales Order first.")}
                        <div style="margin-top:6px;font-weight:700;">${__("{0} row(s) with a BOM · {1} normal row(s)", [bom_total, plain_total])}</div></div>` },
                    { fieldtype: "HTML", fieldname: "body", options: body },
                    { fieldtype: "Check", fieldname: "checked",
                      label: __("I have checked which rows have a BOM (Subcontract PO) and which are normal items") },
                ],
                primary_action_label: __("Final Approve"),
                primary_action: (v) => {
                    if (!v.checked) return;
                    done = true; d.hide(); resolve(true);
                },
            });
            d.onhide = () => { if (!done) resolve(false); };
            const btn = d.get_primary_btn();
            btn.prop("disabled", true);
            d.fields_dict.checked.$input.on("change", function () { btn.prop("disabled", !this.checked); });
            d.show();
        });
    });
};

// Rate vs last bill in the Sales Order approval dialogs (merchandiser Approve, Final Approve): one short line with a
// "Compare rates" button, filled into $wrap after the dialog opens (item_rate_history.js order_compare — an
// app_include_js like this file, each with its own ?v= in hooks.py). Resolves its controller, or null — $wrap left
// empty — for a user who may not see the customer rates (the server decides, the same rule as the form's Previously
// Supplied Rate; docs/item-rate-history.md), an order without lines, or an error.
window.dacs_rate_compare = function ($wrap, so) {
    const rh = window.dacs_rate_history;
    if (!$wrap || !so || !rh || !rh.order_compare) return Promise.resolve(null);
    return rh.order_compare($wrap, so);
};

// Before an approval window saves: the order takes its GST number from the billing address. When the customer has one and
// the address doesn't, the approval fills it in from the customer; only where it can't (another state) this stops or asks
// (order_flow_api._billing_gst_check). Resolves true to go on, false to stay in the window.
window.wf_check_billing_gst = function (sales_order, values) {
    if (!(values.gstin || '').trim()) return Promise.resolve(true);
    return new Promise((resolve) => {
        frappe.call({
            method: 'erp_dacsinc_custom.order_flow_api.check_billing_gst',
            args: { sales_order, gstin: values.gstin, billing_address: values.billing_address || null },
            error: () => resolve(false)
        }).then((r) => {
            const found = (r && r.message) || {};
            if (found.level === 'block') {
                frappe.msgprint({ title: __('Billing Address needed'), message: found.message, indicator: 'orange' });
                resolve(false);
            } else if (found.level === 'ask') {
                frappe.confirm(found.message, () => resolve(true), () => resolve(false));
            } else {
                if (found.message) frappe.show_alert({ message: found.message, indicator: 'orange' }, 12);
                resolve(true);
            }
        });
    });
};

// The Verify Customer Details fields (GSTIN, GST / Tax Category, addresses, contact, skip comment), shared by the
// Sales Order form's customer dialog and the one-step Final Approve dialog (dacs_final_approve_dialog).
// get_dialog() returns the dialog they end up in (their onchange handlers need it).
window.wf_customer_verify_fields = function (res, get_dialog) {
    const contact_details = res.contact_details || {};
    const address_query = () => ({
        query: 'frappe.contacts.doctype.address.address.address_query',
        filters: { link_doctype: 'Customer', link_name: res.customer }
    });
    const customer_link_html = `<a href="${frappe.utils.get_form_link('Customer', res.customer)}" target="_blank">${wf_esc(res.customer_display_name || res.customer)} (${wf_esc(res.customer)})</a>`;
    const customer_label_html = contact_details.first_name
        ? `${customer_link_html} <span style="color:var(--text-muted);">(${wf_esc(contact_details.first_name)})</span>`
        : customer_link_html;

    const fields = [
        {
            fieldtype: 'HTML',
            fieldname: 'notice',
            options: `
                <div class="alert alert-warning" style="margin-bottom: 15px;">
                    <i class="fa fa-warning"></i> ${__('Customer {0} details. Fill or correct them below to save to master, or enter a comment to skip.', [`<b>${customer_label_html}</b>`])}
                </div>
            `
        },
        {
            fieldtype: 'Section Break',
            label: __('Customer Profile')
        },
        {
            fieldtype: 'Data',
            fieldname: 'gstin',
            label: __('GSTIN / UIN'),
            default: res.gstin || '',
            onchange: () => wf_sync_gst_category(get_dialog())
        },
        {
            fieldtype: 'Column Break'
        },
        {
            fieldtype: 'Select',
            fieldname: 'gst_category',
            label: __('GST Category'),
            options: wf_gst_category_options(),
            default: res.gst_category || wf_guess_gst_category(res.gstin) || '',
            // description: __("Guessed from the GSTIN above — override if it's wrong.")
        },
        {
            fieldtype: 'Column Break'
        },
        {
            fieldtype: 'Link',
            options: 'Tax Category',
            fieldname: 'tax_category',
            label: __('Tax Category'),
            default: res.tax_category || ''
        },
        {
            fieldtype: 'Section Break',
            label: __('Billing & Shipping Address')
        },
        {
            fieldtype: 'Link',
            options: 'Address',
            fieldname: 'billing_address',
            label: __('Billing Address'),
            default: res.billing_address || '',
            description: __('Pick one of this customer\'s existing addresses, or use "Create a New Address" — applies to this Sales Order only.'),
            get_query: address_query,
            onchange: () => wf_refresh_address_preview(get_dialog(), 'billing_address', 'billing_address_display')
        },
        {
            fieldtype: 'Small Text',
            fieldname: 'billing_address_display',
            label: __('Address Preview'),
            read_only: 1,
            default: res.billing_address_display || ''
        },
        {
            fieldtype: 'Column Break'
        },
        {
            fieldtype: 'Link',
            options: 'Address',
            fieldname: 'shipping_address',
            label: __('Shipping Address'),
            default: res.shipping_address || '',
            description: __('Pick one of this customer\'s existing addresses, or use "Create a New Address" — applies to this Sales Order only.'),
            get_query: address_query,
            onchange: () => wf_refresh_address_preview(get_dialog(), 'shipping_address', 'shipping_address_display')
        },
        {
            fieldtype: 'Small Text',
            fieldname: 'shipping_address_display',
            label: __('Address Preview'),
            read_only: 1,
            default: res.shipping_address_display || ''
        },
        {
            fieldtype: 'Section Break',
            label: __('Primary Contact Details')
        },
        {
            fieldtype: 'Data',
            fieldname: 'contact_first_name',
            label: __('First Name'),
            default: contact_details.first_name || ''
        },
        {
            fieldtype: 'Column Break'
        },
        {
            fieldtype: 'Data',
            fieldname: 'contact_mobile_no',
            label: __('Mobile Number'),
            default: contact_details.mobile_no || ''
        },
        {
            fieldtype: 'Data',
            fieldname: 'contact_email',
            label: __('Email ID'),
            default: contact_details.email || ''
        },
        {
            fieldtype: 'Section Break',
            label: __('Skip Verification')
        },
        {
            fieldtype: 'Small Text',
            fieldname: 'skip_comment',
            label: __('Or Approve with Comment (Will notify in dashboard)'),
            placeholder: __('Enter comment if you wish to skip validations...')
        }
    ];
    return fields;
};

// Final Approve of ONE Sales Order — one dialog, the same on the Sales Order form (workflow Approve at Pending Final
// Approval) and on the Order Flow page (SO Approvals › Final Approve) (user, 18-11-2026; was three dialogs: items &
// prices, BOM check, customer details). It shows the lines with their Price List Rate (editable — Rate stays
// read-only), discount, Rate, Amount and BOM / normal; the "I have checked the BOM and normal rows" tick; the
// customer's details; the skip comment. One click runs, in this order: changed prices saved
// (so_price_edit.save_price_lines — ERPNext's own rate / GST / totals), then the same calls as before:
// save_and_approve_sales_order (customer details) or approve_sales_order_with_comment. A step that fails stops the
// rest and shows its message. opts.on_done runs after the approval (and after a refusal that came once prices were
// saved, so the screen shows the order as it now is). Bulk Final Approve keeps dacs_confirm_bom_split.
window.dacs_final_approve_dialog = function (so, opts) {
    opts = opts || {};
    const done = () => opts.on_done && opts.on_done();
    Promise.all([
        frappe.call({ method: "erp_dacsinc_custom.so_price_edit.get_price_lines", args: { sales_order: so } }),
        frappe.call({ method: "erp_dacsinc_custom.order_flow_api.get_bom_split", args: { sales_orders: [so] } }),
        frappe.call({ method: "erp_dacsinc_custom.order_flow_api.verify_customer_details", args: { sales_order: so } }),
    ]).then(([p, b, v]) => {
        const d0 = p.message, res = v.message;
        if (!d0 || !res) return;
        const bom_rows = ((b.message || {})[so] || {}).rows || [];
        const cur = d0.currency;
        const money = (x) => format_currency(x, cur);
        const num = (x) => (Math.round(flt(x) * 100) / 100).toString();
        const bom_of = {};
        bom_rows.forEach((x) => { bom_of[x.idx] = x.bom_no || ""; });
        const n_bom = d0.rows.filter((x) => bom_of[x.idx]).length;
        const rows_html = d0.rows.map((x) => `
            <tr data-row="${wf_esc(x.name)}">
                <td>${x.idx}</td>
                <td><b>${wf_esc(x.item_code)}</b>${x.item_name && x.item_name !== x.item_code ? `<div class="text-muted small">${wf_esc(x.item_name)}</div>` : ""}</td>
                <td class="text-right">${flt(x.qty)} ${wf_esc(x.uom || "")}</td>
                <td class="text-right"><input type="number" min="0" step="0.01" class="form-control input-xs text-right ofp-plr" value="${num(x.price_list_rate)}" style="width:110px;margin-left:auto">${flt(x.discount_percentage) ? `<div class="text-muted small">${__("less {0}% discount", [num(x.discount_percentage)])}</div>` : ""}</td>
                <td class="text-right"><span class="ofp-rate">${money(x.rate)}</span>${x.margin ? `<div class="text-muted small">${__("with margin")}</div>` : ""}</td>
                <td class="ofp-last" style="display:none;min-width:150px;"></td>
                <td class="text-right ofp-amt">${money(x.amount)}</td>
                <td>${bom_of[x.idx]
                    ? `<span class="indicator-pill orange" title="${wf_esc(bom_of[x.idx])}">${__("BOM → Subcontract PO")}</span>`
                    : `<span class="indicator-pill green">${__("Normal item")}</span>`}</td>
            </tr>`).join("");
        let dialog;
        const go = (values, skip, gst_checked) => {
            if (!values.bom_checked) {
                frappe.msgprint(__('Tick "I have checked which rows have a BOM…" first.'));
                return;
            }
            const comment = (values.skip_comment || "").trim();
            if (skip && !comment) {
                frappe.msgprint(__("Please enter a comment in the field below first."));
                return;
            }
            buttons(false);
            if (!comment && !gst_checked) {
                // before the prices are saved
                wf_check_billing_gst(so, values).then((go_on) => go_on ? go(values, skip, true) : buttons(true));
                return;
            }
            const prices = changed();
            let prices_saved = false;
            const save_prices = prices.length
                ? frappe.call({ method: "erp_dacsinc_custom.so_price_edit.save_price_lines",
                                args: { sales_order: so, rows: JSON.stringify(prices), modified: d0.modified },
                                freeze: true, freeze_message: __("Saving prices…") })
                : Promise.resolve();
            save_prices.then(() => {
                prices_saved = prices.length > 0;
                if (comment) {
                    return frappe.call({ method: "erp_dacsinc_custom.order_flow_api.approve_sales_order_with_comment",
                                         args: { sales_order: so, comment: comment }, freeze: true })
                        .then(() => __("Sales Order approved with comment successfully"));
                }
                let contact_data = null;
                if (values.contact_first_name) {
                    contact_data = JSON.stringify({ first_name: values.contact_first_name, mobile_no: values.contact_mobile_no, email: values.contact_email });
                }
                return frappe.call({ method: "erp_dacsinc_custom.order_flow_api.save_and_approve_sales_order",
                    args: { sales_order: so, gstin: values.gstin || null, gst_category: values.gst_category || null,
                            tax_category: values.tax_category || null, billing_address: values.billing_address || null,
                            shipping_address: values.shipping_address || null, contact_data: contact_data },
                    freeze: true }).then(() => __("Customer details updated and Sales Order approved"));
            }).then((msg) => {
                dialog.hide();
                frappe.show_alert({ message: (prices.length ? __("Prices saved on {0} line(s). ", [prices.length]) : "") + msg, indicator: "green" });
                done();
            }).catch(() => {
                // A step was refused (its message is shown): nothing after it ran. Prices already saved stay saved —
                // open Final Approve again to go on with the order as it is now.
                buttons(true);
                if (prices_saved) { dialog.hide(); done(); }
            });
        };
        dialog = new frappe.ui.Dialog({
            title: __("Final Approve {0}", [so]),
            size: "extra-large",
            fields: [
                { fieldtype: "HTML", fieldname: "items_html" },
                { fieldtype: "Check", fieldname: "bom_checked",
                  label: __("I have checked which rows have a BOM (Subcontract PO) and which are normal items — this can't be changed after final approval") },
                ...wf_customer_verify_fields(res, () => dialog),
            ],
            primary_action_label: __("Update & Final Approve"),
            primary_action: (values) => go(values, false),
            secondary_action_label: __("Skip & Approve"),
            secondary_action: () => go(dialog.get_values(true) || {}, true),
        });
        const $w = dialog.fields_dict.items_html.$wrapper;
        const init_amt = d0.rows.reduce((s, x) => s + flt(x.amount), 0);
        const init_net = flt(d0.net_total);
        const init_grand = flt(d0.rounded_total || d0.grand_total);
        $w.html(`
            <div class="text-muted small" style="margin-bottom:6px;">${__("Change a line's Price List Rate if needed — the Rate is worked out from it and the line's discount, as on the Sales Order form. {0} row(s) with a BOM · {1} normal row(s).", [n_bom, d0.rows.length - n_bom])}</div>
            <div class="ofp-prh"></div>
            <div style="overflow-x:auto;"><table class="table table-bordered table-condensed" style="font-size:12.5px;margin-bottom:6px;">
                <thead><tr><th>#</th><th>${__("Item")}</th><th class="text-right">${__("Qty")}</th><th class="text-right">${__("Price List Rate")}</th>
                    <th class="text-right">${__("Rate")}</th><th class="ofp-last" style="display:none;">${__("Last bill")}</th>
                    <th class="text-right">${__("Amount")}</th><th>${__("BOM")}</th></tr></thead>
                <tbody>${rows_html}</tbody>
                <tfoot><tr style="font-weight:700;background:#f5f7fa;"><td></td><td class="text-right">${__("Total")} · ${d0.rows.length}</td><td class="text-right">${flt(d0.rows.reduce((s, x) => s + flt(x.qty), 0), 2)}</td><td colspan="2"></td><td class="ofp-last" style="display:none;"></td><td class="text-right ofp-amt-total">${money(init_amt)}</td><td></td></tr></tfoot>
            </table></div>
            <div class="text-right" style="font-size:13px;">${__("Net Total")}: <b class="ofp-net-total">${money(init_net)}</b> &nbsp;·&nbsp; ${__("Grand Total")}: <b class="ofp-grand-total">${money(init_grand)}</b>
                <div class="text-muted small ofp-note" style="display:none;">${__("Prices changed: taxes and totals are worked out again when you approve.")}</div></div>`);
        const changed = () => d0.rows.map((x) => ({ x, v: flt($w.find(`tr[data-row="${CSS.escape(x.name)}"] .ofp-plr`).val()) }))
            .filter(({ x, v }) => Math.abs(v - flt(x.price_list_rate)) >= 0.005)
            .map(({ x, v }) => ({ name: x.name, price_list_rate: v }));
        let preview_timer = null, preview_seq = 0;
        $w.on("input", ".ofp-plr", (e) => {
            const $tr = $(e.target).closest("tr");
            const x = d0.rows.find((y) => y.name === $tr.data("row"));
            if (x && !x.margin) {
                const rate = flt($(e.target).val()) * (1 - flt(x.discount_percentage) / 100);
                $tr.find(".ofp-rate").text(money(rate));
                $tr.find(".ofp-amt").text(money(rate * flt(x.qty)));
            }
            let sum_amt = 0;
            d0.rows.forEach((y) => {
                if (y.margin) { sum_amt += flt(y.amount); }
                else {
                    const plr = flt($w.find(`tr[data-row="${CSS.escape(y.name)}"] .ofp-plr`).val());
                    sum_amt += plr * (1 - flt(y.discount_percentage) / 100) * flt(y.qty);
                }
            });
            $w.find(".ofp-amt-total").text(money(sum_amt));
            const ch = changed();
            $w.find(".ofp-note").toggle(!!ch.length);
            paint_vs();
            clearTimeout(preview_timer);
            const my_seq = ++preview_seq;
            if (!ch.length) {
                $w.find(".ofp-net-total").text(money(init_net));
                $w.find(".ofp-grand-total").text(money(init_grand));
                return;
            }
            const factor = init_amt > 0 ? sum_amt / init_amt : 1;
            $w.find(".ofp-net-total").text(money(init_amt > 0 ? init_net * factor : init_net + (sum_amt - init_amt)));
            $w.find(".ofp-grand-total").text(money(init_amt > 0 ? init_grand * factor : init_grand + (sum_amt - init_amt)));
            if (ch.some((c) => flt(c.price_list_rate) < 0)) return;
            preview_timer = setTimeout(() => {
                frappe.call({
                    method: "erp_dacsinc_custom.so_price_edit.preview_price_totals",
                    args: { sales_order: so, rows: JSON.stringify(ch) },
                    silent: true,
                }).then((r) => {
                    if (my_seq !== preview_seq || !r || !r.message) return;
                    const t = r.message;
                    $w.find(".ofp-net-total").text(money(t.net_total));
                    $w.find(".ofp-grand-total").text(money(t.rounded_total || t.grand_total));
                }).catch(() => {});
            }, 250);
        });
        // Rate vs last bill: the summary line above the table and the Last bill column (last billed rate, its date,
        // this line against it, "All dates" → the item's history), following the Price List Rates typed here (a line
        // left alone keeps its saved Rate; a margin line's Rate isn't worked out). Hidden from a user who may not see rates.
        let prh = null;
        const live_lines = () => d0.rows.map((x) => {
            const plr = flt($w.find(`tr[data-row="${CSS.escape(x.name)}"] .ofp-plr`).val());
            const edited = !x.margin && Math.abs(plr - flt(x.price_list_rate)) >= 0.005;
            const rate = edited ? plr * (1 - flt(x.discount_percentage) / 100) : flt(x.rate);
            return { name: x.name, item_code: x.item_code, qty: x.qty, uom: x.uom, rate,
                     amount: edited ? rate * flt(x.qty) : flt(x.amount) };
        });
        const paint_vs = () => {
            if (!prh) return;
            const lines = live_lines();
            prh.update(lines);
            $w.find(".ofp-last").show();
            lines.forEach((l) => $w.find(`tr[data-row="${CSS.escape(l.name)}"] td.ofp-last`).html(prh.cell(l)));
        };
        $w.on("click", ".prh-open", function () { prh && prh.history($(this).attr("data-item")); });
        const buttons = (on) => [dialog.get_primary_btn(), dialog.get_secondary_btn()].forEach((btn) => btn && btn.prop("disabled", !on).toggleClass("disabled", !on));
        wf_enable_new_address_customer_prefill(dialog, res.customer);
        dialog.show();
        dacs_rate_compare($w.find(".ofp-prh"), so).then((c) => { prh = c; paint_vs(); });
    });
};
