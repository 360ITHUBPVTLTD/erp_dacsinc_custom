// Previously Supplied Rate: under the items table of SO / SI / DN (customer) and PO (supplier),
// the last 3 rates per item for that party (billed on Sales Invoices / ordered on Purchase Orders), with history.
(function () {
    if (window.dacs_rate_history) return;

    const FIELD = 'custom_prev_rate_html';
    const PARTY = {
        'Sales Order': ['Customer', 'customer'],
        'Sales Invoice': ['Customer', 'customer'],
        'Delivery Note': ['Customer', 'customer'],
        'Purchase Order': ['Supplier', 'supplier'],
    };
    const esc = (v) => frappe.utils.escape_html(v == null ? '' : String(v));
    const money = (v, cur) => frappe.format(v, { fieldtype: 'Currency', options: cur || undefined }, { inline: true });
    const qtyf = (v) => frappe.format(v, { fieldtype: 'Float' }, { inline: true });
    const dt = (d) => frappe.datetime.str_to_user(d);
    const slug = (doctype) => frappe.router.slug(doctype);

    const W = {
        Customer: { never: __('Never billed'), last3: __('last 3 billed to'), doc: __('Invoice'), lines: __('invoice line(s)'), none: __('Never billed to this party.') },
        Supplier: { never: __('Never ordered'), last3: __('last 3 ordered from'), doc: __('Purchase Order'), lines: __('PO line(s)'), none: __('Never ordered from this supplier.') },
    };

    function party_of(frm) {
        const p = PARTY[frm.doctype];
        return p ? { type: p[0], name: frm.doc[p[1]] } : null;
    }

    function refresh(frm) {
        const f = frm.fields_dict[FIELD];
        if (!f) return;
        const $w = f.$wrapper;
        const party = party_of(frm);
        const items = [...new Set((frm.doc.items || []).map((i) => i.item_code).filter(Boolean))];
        if (!party || !party.name || !items.length || frm.doc.is_return) { $w.empty(); return; }

        frappe.call({
            method: 'erp_dacsinc_custom.item_rate_history.get_recent_rates',
            args: { party_type: party.type, party: party.name, items: JSON.stringify(items), exclude: frm.doc.name },
        }).then((r) => {
            const res = (r && r.message) || {};
            if (!res.allowed) { $w.empty(); return; }
            $w.html(render(frm, party, items, res));
            $w.off('click.prh').on('click.prh', '.prh-open', function () {
                show_history(frm, party, $(this).attr('data-item'));
            });
            $w.off('input.prh').on('input.prh', '.prh-search', function () {
                frm.__prh_q = $(this).val();
                apply_search($w, frm.__prh_q);
            });
            if (frm.__prh_q) { $w.find('.prh-search').val(frm.__prh_q); apply_search($w, frm.__prh_q); }
        }).catch(() => $w.empty());
    }

    // every typed word must appear somewhere in the item code or name ("ol gr xl" finds OLIVE GREEN … XL)
    function apply_search($w, q) {
        const words = (q || '').toLowerCase().split(/\s+/).filter(Boolean);
        let shown = 0;
        $w.find('tbody tr[data-search]').each(function () {
            const hay = this.getAttribute('data-search');
            const ok = words.every((w) => hay.includes(w));
            this.style.display = ok ? '' : 'none';
            if (ok) shown++;
        });
        $w.find('.prh-none').toggle(!shown);
    }

    function render(frm, party, items, res) {
        const names = {};
        (frm.doc.items || []).forEach((i) => { if (i.item_code && !names[i.item_code]) names[i.item_code] = i.item_name; });
        const body = items.map((code) => {
            const h = res.rows[code];
            const cells = [0, 1, 2].map((k) => {
                const x = h && h.rates[k];
                return x
                    ? `<td class="text-right"><b>${money(x.rate, x.currency)}</b>${x.uom ? ` <span class="text-muted">/ ${esc(x.uom)}</span>` : ''}
                       <div class="text-muted" style="font-size:11px;">${dt(x.date)} · ${esc(x.invoice)}</div></td>`
                    : `<td class="text-right text-muted">—</td>`;
            }).join('');
            const more = h ? `<button type="button" class="btn btn-xs btn-primary prh-open" data-item="${esc(code)}">${__('View all')}</button>`
                : `<span class="text-muted">${W[party.type].never}</span>`;
            return `<tr data-search="${esc((code + ' ' + (names[code] || '')).toLowerCase())}">
                <td><a href="/app/item/${encodeURIComponent(code)}" target="_blank"><b>${esc(code)}</b></a>
                    ${names[code] && names[code] !== code ? `<div class="text-muted" style="font-size:11px;">${esc(names[code])}</div>` : ''}</td>
                ${cells}<td class="text-right">${more}</td></tr>`;
        }).join('');
        return `<div style="margin-top:8px;">
            <div style="font-weight:600;margin-bottom:6px;">${__('Previously Supplied Rate')}
                <span class="text-muted" style="font-weight:400;font-size:12px;">— ${W[party.type].last3} ${esc(party.name)}
                (${__('submitted {0}s', [__(res.invoice_doctype)])})</span></div>
            <input type="text" class="form-control input-xs prh-search" style="max-width:320px;margin-bottom:6px;"
                placeholder="${__('Search item code / name…')}">
            <div class="prh-scroll" style="max-height:320px;overflow:auto;"><table class="table table-sm table-bordered prh-tbl" style="font-size:12px;margin-bottom:0;">
                <thead><tr><th>${__('Item')}</th><th class="text-right">${__('Last')}</th>
                    <th class="text-right">${__('2nd last')}</th><th class="text-right">${__('3rd last')}</th><th></th></tr></thead>
                <tbody>${body}<tr class="prh-none" style="display:none;"><td colspan="5" class="text-center text-muted">${__('No item matches the search.')}</td></tr></tbody></table></div></div>`;
    }

    function show_history(frm, party, item_code) {
        frappe.call({
            method: 'erp_dacsinc_custom.item_rate_history.get_rate_history',
            args: { party_type: party.type, party: party.name, item_code, exclude: frm.doc.name },
            freeze: true,
        }).then((r) => {
            const res = (r && r.message) || {};
            const rows = res.rows || [];
            const route = slug(res.invoice_doctype || 'Sales Invoice');
            const first = rows[0] || {};
            const body = rows.map((x) => `<tr>
                <td>${dt(x.posting_date)}</td>
                <td><a href="/app/${route}/${encodeURIComponent(x.invoice)}" target="_blank">${esc(x.invoice)}</a></td>
                <td class="text-right">${qtyf(x.qty)} ${esc(x.uom || '')}</td>
                <td class="text-right">${money(x.price_list_rate, x.currency)}</td>
                <td class="text-right">${flt(x.discount_percentage) ? qtyf(x.discount_percentage) + '%' : (flt(x.discount_amount) ? money(x.discount_amount, x.currency) : '—')}</td>
                <td class="text-right"><b>${money(x.rate, x.currency)}</b></td>
                <td class="text-right">${money(x.amount, x.currency)}</td></tr>`).join('');
            const html = `<div class="text-muted" style="margin-bottom:8px;">
                    ${esc(party.type)}: <b>${esc(first.party_name || party.name)}</b> · ${__('Item')}: <b>${esc(item_code)}</b>
                    ${first.item_name ? ' — ' + esc(first.item_name) : ''} · ${rows.length} ${W[party.type].lines}</div>
                <div style="max-height:60vh;overflow:auto;"><table class="table table-sm table-bordered prh-tbl" style="font-size:12px;">
                <thead><tr><th>${__('Date')}</th><th>${W[party.type].doc}</th><th class="text-right">${__('Qty')}</th>
                    <th class="text-right">${__('Price List Rate')}</th><th class="text-right">${__('Discount')}</th>
                    <th class="text-right">${__('Rate')}</th><th class="text-right">${__('Amount')}</th></tr></thead>
                <tbody>${body || `<tr><td colspan="7" class="text-center text-muted">${W[party.type].none}</td></tr>`}</tbody>
                </table></div>`;
            const d = new frappe.ui.Dialog({
                title: __('Rate History — {0}', [item_code]),
                size: 'extra-large',
                fields: [{ fieldtype: 'HTML', fieldname: 'h', options: html }],
            });
            d.show();
        });
    }

    const schedule = (frm) => {
        clearTimeout(frm.__prh_timer);
        frm.__prh_timer = setTimeout(() => refresh(frm), 400);
    };
    if (!document.getElementById('prh-style')) {
        $('<style id="prh-style">').text(`
            .prh-tbl thead th { position: sticky; top: 0; z-index: 1; background: #dbeafe; color: #1e3a8a;
                box-shadow: inset 0 -1px 0 #bfdbfe; }
        `).appendTo('head');
    }
    window.dacs_rate_history = { refresh, schedule };

    Object.keys(PARTY).forEach((dt_) => {
        const party_field = PARTY[dt_][1];
        frappe.ui.form.on(dt_, {
            refresh: schedule,
            [party_field]: schedule,
            items_remove: schedule,
        });
        frappe.ui.form.on(dt_ + ' Item', { item_code: (frm) => schedule(frm) });
    });
})();
