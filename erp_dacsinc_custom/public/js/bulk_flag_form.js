// Prominent "BULK / Make-to-Stock Production" flag on every document that belongs to a bulk order —
// the Sales Order itself and every purchase document raised for it (Material Request, Purchase Order,
// Purchase Receipt, Purchase Invoice, Subcontracting Order) plus Delivery Note / Sales Invoice.
//
// The flag always derives from the customer's custom_is_bulk_production (via the order's custom_is_bulk_order),
// so an ordinary document never shows it. To keep normal forms fast, the server is only asked when the document
// could be bulk: a Sales Order reads its own flag with no round-trip; every other document is checked only if a
// line actually links a Sales Order / Purchase Order.

frappe.provide('erp_dacsinc');

erp_dacsinc.show_bulk_flag = function (frm, is_bulk) {
	if (!is_bulk) return;
	// Big flag in the form headline.
	try { frm.dashboard.add_indicator(__('BULK PRODUCTION'), 'purple'); } catch (e) { /* ignore */ }
	// Banner (not on the Sales Order — it already shows its own bulk production line).
	if (frm.doctype === 'Sales Order' || frm.__bulk_flag_banner) return;
	frm.__bulk_flag_banner = true;
	const $b = $(`<div class="bulk-flag-banner" style="margin:0 0 10px;padding:10px 14px;border-radius:6px;
		background:#f3e8ff;border:1px solid #c084fc;color:#6b21a8;font-weight:700;font-size:13px;line-height:1.5;">
		<i class="fa fa-industry"></i> ${__('BULK / Make-to-Stock Production')}
		<span style="font-weight:500;"> — ${__('this document belongs to a bulk production order (produced into stock, not sold).')}</span>
	</div>`);
	const $layout = frm.$wrapper.find('.form-layout').first();
	($layout.length ? $layout : frm.$wrapper).prepend($b);
};

erp_dacsinc.check_bulk_flag = function (frm) {
	// Clear any banner from a previous doc shown in the same form wrapper.
	frm.$wrapper.find('.bulk-flag-banner').remove();
	frm.__bulk_flag_banner = false;
	if (frm.is_new()) return;

	if (frm.doctype === 'Sales Order') {
		erp_dacsinc.show_bulk_flag(frm, !!frm.doc.custom_is_bulk_order);
		return;
	}
	// Only bother the server when a line links back to a Sales Order / Purchase Order.
	const rows = frm.doc.items || [];
	const linked = frm.doctype === 'Subcontracting Order'
		|| rows.some(r => r.sales_order || r.against_sales_order || r.purchase_order);
	if (!linked) return;
	frappe.call({
		method: 'erp_dacsinc_custom.bulk_order.doc_is_bulk',
		args: { doctype: frm.doctype, name: frm.doc.name },
		callback: (r) => erp_dacsinc.show_bulk_flag(frm, !!(r && r.message)),
	});
};

['Sales Order', 'Material Request', 'Purchase Order', 'Purchase Receipt', 'Purchase Invoice',
	'Subcontracting Order', 'Delivery Note', 'Sales Invoice'].forEach((dt) => {
	frappe.ui.form.on(dt, { refresh: (frm) => erp_dacsinc.check_bulk_flag(frm) });
});

// A new Sales Order: tick Bulk / Make-to-Stock as soon as the customer is a Bulk Production one (the server sets it
// again on save, set_bulk_flag), and give it a delivery date 30 days on when it has none. Other customers: nothing.
erp_dacsinc.set_new_bulk = function (frm) {
	const customer = frm.doc.customer || '';
	if (!frm.is_new() || frm.__bulk_customer === customer) return;
	frm.__bulk_customer = customer;
	if (!customer) return;
	frappe.xcall('erp_dacsinc_custom.bulk_order.customer_is_bulk', { customer }).then((bulk) => {
		if (!frm.is_new() || frm.doc.customer !== customer) return;   // changed meanwhile
		if (!!frm.doc.custom_is_bulk_order !== !!bulk) frm.set_value('custom_is_bulk_order', bulk ? 1 : 0);
		if (bulk && !frm.doc.delivery_date) frm.set_value('delivery_date', frappe.datetime.add_days(frm.doc.transaction_date, 30));
	});
};

frappe.ui.form.on('Sales Order', {
	onload: (frm) => { frm.__bulk_customer = null; },
	refresh: (frm) => erp_dacsinc.set_new_bulk(frm),
	customer: (frm) => erp_dacsinc.set_new_bulk(frm),
});
