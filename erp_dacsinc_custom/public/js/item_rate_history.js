// Previously Supplied Rate: under the items table of SO / SI / DN (customer) and PO (supplier),
// the last 3 rates per item for that party (billed on Sales Invoices / ordered on Purchase Orders), with history.
// The Sales Order approval dialogs show it as one line + "Compare rates" and, in Final Approve, a Last bill column
// (order_compare, via workflow.js dacs_rate_compare). An app_include_js (hooks.py, raise its ?v= with every change):
// loaded once on every desk page, its form handlers registered for all four doctypes.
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
        Customer: { never: __('Never billed'), last3: __('last 3 billed to'), doc: __('Invoice'), lines: __('invoice line(s)'), none: __('Never billed to this party.'), lastmixed: __('last invoice had several rates') },
        Supplier: { never: __('Never ordered'), last3: __('last 3 ordered from'), doc: __('Purchase Order'), lines: __('PO line(s)'), none: __('Never ordered from this supplier.'), lastmixed: __('last PO had several rates') },
    };
    // Column heading for the open document's own rate.
    const THIS = { 'Sales Order': __('This order'), 'Sales Invoice': __('This invoice'), 'Delivery Note': __('This delivery'), 'Purchase Order': __('This PO') };
    // Which way is "worse": selling (customer side) cheaper than last time, or buying (supplier side) dearer.
    const RED = '#b91c1c', GREEN = '#15803d';

    function party_of(frm) {
        const p = PARTY[frm.doctype];
        return p ? { type: p[0], name: frm.doc[p[1]] } : null;
    }

    function item_codes(frm) {
        return [...new Set((frm.doc.items || []).map((i) => i.item_code).filter(Boolean))];
    }

    function refresh(frm) {
        const f = frm.fields_dict[FIELD];
        if (!f) return;
        const $w = f.$wrapper;
        const party = party_of(frm);
        const items = item_codes(frm);
        if (!party || !party.name || !items.length || frm.doc.is_return) { frm.__prh_last = null; $w.empty(); return; }

        frappe.call({
            method: 'erp_dacsinc_custom.item_rate_history.get_recent_rates',
            args: { party_type: party.type, party: party.name, items: JSON.stringify(items), exclude: frm.doc.name },
        }).then((r) => {
            const res = (r && r.message) || {};
            if (!res.allowed) { frm.__prh_last = null; $w.empty(); return; }
            // kept so a rate / qty / UOM change on a line repaints from it without asking the server again
            frm.__prh_last = { party_key: party.type + '|' + party.name, items, res };
            paint(frm, party, items, res);
        }).catch(() => $w.empty());
    }

    function paint(frm, party, items, res) {
        const $w = frm.fields_dict[FIELD].$wrapper;
        $w.html(render(frm, party, items, res));
        wire($w, frm, party);
    }

    // View all (history) and the search box of a rendered table; `frm` may be a form or an approval dialog's order.
    function wire($w, frm, party) {
        $w.off('click.prh').on('click.prh', '.prh-open', function () {
            show_history(frm, party, $(this).attr('data-item'));
        });
        $w.off('input.prh').on('input.prh', '.prh-search', function () {
            frm.__prh_q = $(this).val();
            apply_search($w, frm.__prh_q);
        });
        if (frm.__prh_q) { $w.find('.prh-search').val(frm.__prh_q); apply_search($w, frm.__prh_q); }
    }

    // A line's rate / qty / UOM changed: redraw the comparison from the history already loaded. Only a new
    // item or another party needs the server (then it falls back to a full refresh).
    function repaint(frm) {
        clearTimeout(frm.__prh_rp);
        frm.__prh_rp = setTimeout(() => {
            const last = frm.__prh_last;
            const party = party_of(frm);
            const items = item_codes(frm);
            if (!frm.fields_dict[FIELD] || !last || !party || !party.name
                || last.party_key !== party.type + '|' + party.name || items.some((c) => !last.items.includes(c))) {
                schedule(frm);
                return;
            }
            paint(frm, party, items, last.res);
        }, 150);
    }

    // This document's own lines per item: qty, amount and each distinct rate + UOM.
    function current_lines(frm) {
        const out = {};
        (frm.doc.items || []).forEach((i) => {
            if (!i.item_code) return;
            const o = out[i.item_code] || (out[i.item_code] = { qty: 0, amount: 0, uom: i.uom || '', rates: [] });
            o.qty += flt(i.qty);
            o.amount += flt(i.amount);
            const rate = flt(i.rate, 2), uom = i.uom || '';
            if (!o.rates.some((x) => x.rate === rate && x.uom === uom)) o.rates.push({ rate, uom });
        });
        return out;
    }

    // This document's rate against the last one: new / same / up / down, or why they can't be compared.
    function compare(cur, last, currency) {
        if (!cur || !cur.rates.length) return { kind: 'none' };
        if (!last) return { kind: 'new' };
        if (cur.rates.length > 1) return { kind: 'mixed' };
        const c = cur.rates[0];
        if (!c.rate) return { kind: 'unpriced' };
        if ((c.uom || '') !== (last.uom || '')) return { kind: 'uom', uom: c.uom, last_uom: last.uom };
        if (last.currency && currency && last.currency !== currency) return { kind: 'currency' };
        const diff = flt(c.rate - flt(last.rate), 2);
        if (Math.abs(diff) < 0.005) return { kind: 'same' };
        const pct = flt(last.rate) ? flt((diff / flt(last.rate)) * 100, 1) : null;
        return { kind: diff > 0 ? 'up' : 'down', diff, pct };
    }

    // Against the last invoice / PO when that one carried the item at several rates (one entry per rate in
    // `entries`, all of the same document): "same" if this document's rate is one of them, else no difference.
    function compare_last(cur, entries, currency) {
        const cmp = compare(cur, entries[0], currency);
        if (entries.length < 2 || !['up', 'down', 'same'].includes(cmp.kind)) return cmp;
        const c = cur.rates[0];
        return entries.some((x) => flt(x.rate, 2) === c.rate && (x.uom || '') === (c.uom || ''))
            ? { kind: 'same' } : { kind: 'lastmixed' };
    }

    // The last invoice / PO's entries of an item (one per rate + UOM; history rows come newest first).
    const last_entries = (h) => h.rates.filter((x) => x.invoice === h.rates[0].invoice);

    // Every item of this document against its last rate, and how many are up / down / same / new.
    function compare_items(frm, items, res) {
        const cur = current_lines(frm), currency = frm.doc.currency;
        const cmp = {}, count = { up: 0, down: 0, same: 0, new: 0 };
        items.forEach((code) => {
            const h = res.rows[code];
            const c = h ? compare_last(cur[code], last_entries(h), currency) : compare(cur[code], null, currency);
            cmp[code] = c;
            if (count[c.kind] !== undefined) count[c.kind]++;
        });
        return { cur, cmp, count };
    }

    function summary_chips(count, party) {
        const selling = party.type === 'Customer';
        const chip = (n, txt, color) => n ? `<span style="margin-right:12px;${color ? `color:${color};` : ''}"><b>${n}</b> ${txt}</span>` : '';
        return chip(count.up, '▲ ' + __('above last'), selling ? GREEN : RED)
            + chip(count.down, '▼ ' + __('below last'), selling ? RED : GREEN)
            + chip(count.same, __('same as last'), '')
            + chip(count.new, __('new (no earlier rate)'), '');
    }

    function this_cell(cur, currency) {
        if (!cur || !cur.rates.length) return `<td class="text-right text-muted">—</td>`;
        const rs = cur.rates.map((x) => x.rate);
        const lo = Math.min(...rs), hi = Math.max(...rs);
        const rate_html = cur.rates.length > 1
            ? `<b>${money(lo, currency)} – ${money(hi, currency)}</b>`
            : `<b>${money(lo, currency)}</b>${cur.uom ? ` <span class="text-muted">/ ${esc(cur.uom)}</span>` : ''}`;
        return `<td class="text-right prh-this">${rate_html}
            <div class="text-muted" style="font-size:11px;">${__('Qty')} ${qtyf(cur.qty)} · ${money(cur.amount, currency)}</div></td>`;
    }

    // The difference shown for a compare() result. Coloured for the side: selling cheaper / buying dearer
    // than before is red (prh-bad), the other way green (prh-good). `muted` = nothing to colour.
    function diff_parts(cmp, party, currency) {
        switch (cmp.kind) {
            case 'none': return { muted: '—' };
            case 'new': return { html: `<span class="prh-new">${__('New')}</span>` };
            case 'same': return { muted: `= ${__('same')}` };
            case 'mixed': return { muted: __('several rates on this document') };
            case 'unpriced': return { muted: __('no rate yet') };
            case 'uom': return { muted: __('UOM differs ({0} vs {1})', [esc(cmp.uom || '—'), esc(cmp.last_uom || '—')]) };
            case 'currency': return { muted: __('currency differs') };
            case 'lastmixed': return { muted: W[party.type].lastmixed };
        }
        const selling = party.type === 'Customer';
        const bad = selling ? cmp.kind === 'down' : cmp.kind === 'up';
        const up = cmp.kind === 'up';
        const sign = up ? '+' : '−';
        return {
            cls: bad ? 'prh-bad' : 'prh-good',
            up, sign,
            title: up ? (selling ? __('Higher — selling dearer') : __('Higher — paying more'))
                : (selling ? __('Lower — selling cheaper') : __('Lower — paying less')),
            html: `<b>${up ? '▲' : '▼'} ${sign}${money(Math.abs(cmp.diff), currency)}</b>`
                + (cmp.pct != null ? `<div style="font-size:11px;">${sign}${Math.abs(cmp.pct)}%</div>` : ''),
        };
    }

    function diff_cell(cmp, party, currency) {
        const p = diff_parts(cmp, party, currency);
        if (p.muted != null) return `<td class="text-right text-muted" style="font-size:11px;">${p.muted}</td>`;
        return `<td class="text-right ${p.cls || ''}"${p.title ? ` title="${esc(p.title)}"` : ''}>${p.html}</td>`;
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
        const currency = frm.doc.currency;
        const { cur, cmp: cmps, count } = compare_items(frm, items, res);
        const body = items.map((code) => {
            const h = res.rows[code];
            const cmp = cmps[code];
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
                ${this_cell(cur[code], currency)}${diff_cell(cmp, party, currency)}
                ${cells}<td class="text-right">${more}</td></tr>`;
        }).join('');
        const summary = summary_chips(count, party);
        return `<div style="margin-top:8px;">
            <div style="font-weight:600;margin-bottom:6px;">${__('Previously Supplied Rate')}
                <span class="text-muted" style="font-weight:400;font-size:12px;">— ${W[party.type].last3} ${esc(party.name)}
                (${__('submitted {0}s', [__(res.invoice_doctype)])})</span></div>
            <div style="display:flex;flex-wrap:wrap;align-items:center;gap:6px 16px;margin-bottom:6px;">
                <input type="text" class="form-control input-xs prh-search" style="max-width:320px;"
                    placeholder="${__('Search item code / name…')}">
                ${summary ? `<div style="font-size:12px;">${__('This document vs last rate:')} ${summary}</div>` : ''}
            </div>
            <div class="prh-scroll" style="max-height:320px;overflow:auto;"><table class="table table-sm table-bordered prh-tbl" style="font-size:12px;margin-bottom:0;">
                <thead><tr><th>${__('Item')}</th><th class="text-right prh-this">${THIS[frm.doctype] || __('This document')}</th>
                    <th class="text-right">${__('vs Last')}</th><th class="text-right">${__('Last')}</th>
                    <th class="text-right">${__('2nd last')}</th><th class="text-right">${__('3rd last')}</th><th></th></tr></thead>
                <tbody>${body}<tr class="prh-none" style="display:none;"><td colspan="7" class="text-center text-muted">${__('No item matches the search.')}</td></tr></tbody></table></div></div>`;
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
            // a role allowed only by Admin Settings may not be able to open the invoice: number without a link
            const can_open = frappe.model.can_read(res.invoice_doctype || 'Sales Invoice');
            const first = rows[0] || {};
            const currency = frm.doc.currency;
            const this_label = THIS[frm.doctype] || __('This document');
            const cur = current_lines(frm)[item_code];
            // one priced rate on this document → every line gets a difference; several rates → no differences
            const single = cur && cur.rates.length === 1 && cur.rates[0].rate ? cur.rates[0] : null;

            // Rate changes are between documents, never between two lines of one document (an SCO can carry
            // Stitching Charges at a different rate per finished good). Lines come newest first, one document's
            // lines together; each document keeps its distinct rate + UOM entries.
            const docs = [], doc_of = [], first_of_key = [];
            const key = (x) => flt(x.rate, 2) + '|' + (x.uom || '');
            rows.forEach((x, k) => {
                let g = docs[docs.length - 1];
                if (!g || g.invoice !== x.invoice) docs.push(g = { invoice: x.invoice, keys: new Set(), entries: [] });
                doc_of[k] = docs.length - 1;
                first_of_key[k] = !g.keys.has(key(x));
                if (first_of_key[k]) { g.keys.add(key(x)); g.entries.push(x); }
            });
            // a line changed when its rate / UOM is not on the previous (older) document at all → the older rate(s)
            const before = rows.map((x, k) => {
                const prev = docs[doc_of[k] + 1];
                return prev && first_of_key[k] && !prev.keys.has(key(x)) ? prev.entries : null;
            });
            const n_changes = before.filter(Boolean).length;
            // a Discount column only when a line had one
            const has_disc = rows.some((x) => flt(x.discount_percentage) || flt(x.discount_amount));

            const body = rows.map((x, k) => {
                const ps = before[k];
                const p = ps && ps[0];
                const arrow = !p ? '' : ps.length > 1 || (p.uom || '') !== (x.uom || '') ? '⇄'
                    : flt(x.rate) > flt(p.rate) ? '▲' : '▼';
                const chg = p ? `<div class="prh-chg">${arrow} ${__('changed from {0}', [ps.map((e) => money(e.rate, e.currency)
                    + ((e.uom || '') !== (x.uom || '') ? ' / ' + esc(e.uom || '—') : '')).join(', ')])}</div>` : '';
                // the oldest line starts the first rate, so "only rate changes" keeps it too
                const keep = p || k === rows.length - 1;
                return `<tr${p ? ' class="prh-chg-row"' : ''} data-keep="${keep ? 1 : 0}">
                <td>${dt(x.posting_date)}</td>
                <td>${can_open ? `<a href="/app/${route}/${encodeURIComponent(x.invoice)}" target="_blank">${esc(x.invoice)}</a>` : esc(x.invoice)}</td>
                <td class="text-right">${qtyf(x.qty)} ${esc(x.uom || '')}</td>
                <td class="text-right">${money(x.price_list_rate, x.currency)}</td>
                ${has_disc ? `<td class="text-right">${flt(x.discount_percentage) ? qtyf(x.discount_percentage) + '%' : (flt(x.discount_amount) ? money(x.discount_amount, x.currency) : '—')}</td>` : ''}
                <td class="text-right"><b>${money(x.rate, x.currency)}</b>${chg}</td>
                ${single ? diff_cell(compare(cur, x, currency), party, currency) : ''}
                <td class="text-right">${money(x.amount, x.currency)}</td></tr>`;
            }).join('');

            // summary cards: this document, last, lowest, highest, qty-weighted average — each against this document
            const basis_uom = single ? single.uom : (first.uom || '');
            const same_uom = rows.filter((x) => (x.uom || '') === basis_uom);
            let lo = null, hi = null, q = 0, val = 0;
            same_uom.forEach((x) => {     // newest first: a tie keeps the latest line
                if (!lo || flt(x.rate) < flt(lo.rate)) lo = x;
                if (!hi || flt(x.rate) > flt(hi.rate)) hi = x;
                q += flt(x.qty); val += flt(x.rate) * flt(x.qty);
            });
            const avg = q ? { rate: flt(val / q, 2), uom: basis_uom, currency: (same_uom[0] || {}).currency } : null;
            const versus = (x) => {
                if (!single) return '';
                const c = compare(cur, x, currency);
                if (c.kind === 'same') return `<div class="prh-card-d text-muted">= ${__('same as {0}', [this_label])}</div>`;
                const p = diff_parts(c, party, currency);
                if (p.muted != null) return `<div class="prh-card-d text-muted">${p.muted}</div>`;
                return `<div class="prh-card-d ${p.cls}" title="${esc(p.title)}">${p.up ? '▲' : '▼'} ${esc(this_label)}
                    ${p.up ? __('higher by') : __('lower by')} <b>${money(Math.abs(c.diff), currency)}</b>${c.pct != null ? ` (${Math.abs(c.pct)}%)` : ''}</div>`;
            };
            const card = (title, x, sub, extra) => x ? `<div class="prh-card${extra ? ' ' + extra : ''}">
                <div class="prh-card-t">${title}</div>
                <div class="prh-card-v">${money(x.rate, x.currency || currency)}${x.uom ? ` <span class="text-muted">/ ${esc(x.uom)}</span>` : ''}</div>
                ${sub ? `<div class="prh-card-s text-muted">${sub}</div>` : ''}
                ${extra === 'prh-card-this' ? '' : versus(x)}</div>` : '';
            const at = (x) => `${dt(x.posting_date)} · ${esc(x.invoice)}`;

            let this_card;
            if (!cur || !cur.rates.length) this_card = '';
            else if (cur.rates.length > 1) {
                const rs = cur.rates.map((x) => x.rate);
                this_card = `<div class="prh-card prh-card-this"><div class="prh-card-t">${esc(this_label)}</div>
                    <div class="prh-card-v">${money(Math.min(...rs), currency)} – ${money(Math.max(...rs), currency)}</div>
                    <div class="prh-card-s text-muted">${__('several rates on this document — differences not shown')}</div></div>`;
            } else if (!single) {
                this_card = `<div class="prh-card prh-card-this"><div class="prh-card-t">${esc(this_label)}</div>
                    <div class="prh-card-v text-muted">${__('no rate yet')}</div></div>`;
            } else {
                this_card = card(esc(this_label), { rate: single.rate, uom: single.uom, currency },
                    `${__('Qty')} ${qtyf(cur.qty)} · ${money(cur.amount, currency)}`, 'prh-card-this');
            }
            let cards = this_card;
            if (rows.length && docs[0].entries.length > 1) {
                // the last invoice / PO carried the item at several rates
                const rs = docs[0].entries.map((x) => flt(x.rate));
                const cmp = single ? compare_last(cur, docs[0].entries, currency) : null;
                cards += `<div class="prh-card"><div class="prh-card-t">${__('Last')}</div>
                    <div class="prh-card-v">${money(Math.min(...rs), first.currency)} – ${money(Math.max(...rs), first.currency)}</div>
                    <div class="prh-card-s text-muted">${at(first)} · ${__('{0} rates', [rs.length])}</div>
                    ${!cmp ? '' : cmp.kind === 'same' ? `<div class="prh-card-d text-muted">= ${__('{0} matches one of them', [esc(this_label)])}</div>`
                        : `<div class="prh-card-d text-muted">${diff_parts(cmp, party, currency).muted || ''}</div>`}</div>`;
            } else if (rows.length) {
                cards += card(__('Last'), first, at(first));
            }
            if (rows.length) {
                // (one line only: the Last card says it all)
                if (same_uom.length > 1 && flt(lo.rate, 2) === flt(hi.rate, 2)) {
                    cards += card(__('Same rate on all {0} lines', [same_uom.length]), lo, __('from {0}', [dt(same_uom[same_uom.length - 1].posting_date)]));
                } else if (same_uom.length > 1) {
                    cards += card(__('Lowest'), lo, at(lo)) + card(__('Highest'), hi, at(hi))
                        + card(__('Average'), avg, __('qty-weighted, {0} lines', [same_uom.length]));
                }
            } else if (single) {
                cards += `<div class="prh-card"><div class="prh-card-t">${__('Earlier')}</div>
                    <div class="prh-card-v"><span class="prh-new">${__('New')}</span></div>
                    <div class="prh-card-s text-muted">${W[party.type].none}</div></div>`;
            }
            const uom_note = rows.length && same_uom.length < rows.length
                ? `<div class="text-muted" style="font-size:11px;margin-top:-4px;margin-bottom:8px;">${__('Lowest / highest / average use only the {0} lines in {1}.', [same_uom.length, esc(basis_uom || '—')])}</div>` : '';
            const legend = single && rows.length
                ? `<div class="text-muted" style="font-size:11px;">${__('Difference = {0} rate {1} − the line\'s rate.', [esc(this_label), money(single.rate, currency) + (single.uom ? ' / ' + esc(single.uom) : '')])}
                    <span class="prh-good" style="padding:0 4px;">${party.type === 'Customer' ? __('green: selling dearer') : __('green: paying less')}</span>
                    <span class="prh-bad" style="padding:0 4px;">${party.type === 'Customer' ? __('red: selling cheaper') : __('red: paying more')}</span></div>` : '';
            const changes = rows.length > 1
                ? (n_changes
                    ? `<label style="font-size:12px;margin:0;font-weight:400;"><input type="checkbox" class="prh-only-chg"> ${__('Only lines where the rate changed')}
                        <span class="text-muted">(${__('{0} change(s) in {1} lines', [n_changes, rows.length])})</span></label>`
                    : `<span class="text-muted" style="font-size:12px;">${__('Same rate and UOM on every line')}</span>`)
                : '';

            const html = `<div class="text-muted" style="margin-bottom:8px;">
                    ${esc(party.type)}: <b>${esc(first.party_name || party.name)}</b> · ${__('Item')}: <b>${esc(item_code)}</b>
                    ${first.item_name ? ' — ' + esc(first.item_name) : ''} · ${rows.length} ${W[party.type].lines}</div>
                ${cards ? `<div class="prh-cards">${cards}</div>${uom_note}` : ''}
                <div style="display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;gap:4px 16px;margin-bottom:6px;">
                    ${changes}${legend}</div>
                <div style="max-height:55vh;overflow:auto;"><table class="table table-sm table-bordered prh-tbl" style="font-size:12px;">
                <thead><tr><th>${__('Date')}</th><th>${W[party.type].doc}</th><th class="text-right">${__('Qty')}</th>
                    <th class="text-right">${__('Price List Rate')}</th>${has_disc ? `<th class="text-right">${__('Discount')}</th>` : ''}
                    <th class="text-right">${__('Rate')}</th>${single ? `<th class="text-right prh-this">${__('Difference')}</th>` : ''}
                    <th class="text-right">${__('Amount')}</th></tr></thead>
                <tbody>${body || `<tr><td colspan="${(single ? 8 : 7) - (has_disc ? 0 : 1)}" class="text-center text-muted">${W[party.type].none}</td></tr>`}</tbody>
                </table></div>`;
            const d = new frappe.ui.Dialog({
                title: __('Rate History — {0}', [item_code]),
                size: 'extra-large',
                fields: [{ fieldtype: 'HTML', fieldname: 'h', options: html }],
            });
            d.$wrapper.on('change', '.prh-only-chg', function () {
                const on = this.checked;
                d.$wrapper.find('tbody tr[data-keep]').each(function () {
                    this.style.display = on && this.getAttribute('data-keep') !== '1' ? 'none' : '';
                });
            });
            d.show();
        });
    }

    const schedule = (frm) => {
        clearTimeout(frm.__prh_timer);
        frm.__prh_timer = setTimeout(() => refresh(frm), 400);
    };

    // Sales Order approval dialogs (Verify Customer Details, Final Approve): one short line —
    // "Rate vs last bill: 2 ▼ below last · 1 ▲ above last … [Compare rates]" — and the full table above on the button.
    // Fills $wrap and resolves a controller, or null (may not see the customer rates, no lines, an error) with $wrap empty.
    function order_compare($wrap, so) {
        $wrap.empty();
        return frappe.call({
            method: 'erp_dacsinc_custom.item_rate_history.get_order_rate_comparison',
            args: { sales_order: so },
        }).then((r) => {
            const res = (r && r.message) || {};
            const o = res.order;
            if (!res.allowed || !o || !(o.items || []).length) return null;
            const party = { type: 'Customer', name: o.customer };
            const codes = [...new Set(o.items.map((i) => i.item_code))];
            // stands in for the form: render() / show_history() read doctype and doc.name / currency / items
            const frm = { doctype: 'Sales Order', doc: { name: o.name, customer: o.customer, currency: o.currency, items: o.items } };
            const draw = () => {
                const { count } = compare_items(frm, codes, res);
                const chips = summary_chips(count, party);
                $wrap.html(`<div class="prh-approval${count.down ? ' prh-approval-warn' : ''}">
                    <span><b>${__('Rate vs last bill')}:</b> ${chips || `<span class="text-muted">${__('nothing to compare')}</span>`}</span>
                    <button type="button" class="btn btn-xs btn-default prh-compare">${__('Compare rates')}</button></div>`);
            };
            $wrap.off('click.prhc').on('click.prhc', '.prh-compare', () => open_compare(frm, party, codes, res));
            draw();
            return {
                // the dialog's own (edited) lines [{name, rate, amount}]: redrawn from the rates already loaded
                update(lines) {
                    const by = {};
                    (lines || []).forEach((l) => { by[l.name] = l; });
                    frm.doc.items = o.items.map((i) => (by[i.name] ? { ...i, rate: by[i.name].rate, amount: by[i.name].amount } : i));
                    draw();
                },
                // one line against its item's last bill, short: "▼ −₹20.00 (−5%) vs last ₹400.00"
                line: (l) => line_badge(l, res, frm.doc.currency, party),
                // Final Approve's Last bill cell: rate, date, this line against it, "All dates" (.prh-open → history)
                cell: (l) => last_bill_cell(l, res, frm.doc.currency, party),
                history: (code) => show_history(frm, party, code),
            };
        }).catch(() => { $wrap.empty(); return null; });
    }

    function last_bill_cell(l, res, currency, party) {
        if (!l || !l.item_code) return '';
        const h = res.rows[l.item_code];
        if (!h) return `<span class="prh-new" title="${esc(W[party.type].never)}">${__('New')}</span>`;
        const ents = last_entries(h), first = ents[0];
        const rs = ents.map((x) => flt(x.rate));
        const rate_html = ents.length > 1
            ? `${money(Math.min(...rs), first.currency)} – ${money(Math.max(...rs), first.currency)}`
            : money(first.rate, first.currency)
                + ((first.uom || '') !== (l.uom || '') ? ` <span class="text-muted">/ ${esc(first.uom || '—')}</span>` : '');
        return `<div><b>${rate_html}</b> <span class="text-muted small">${__('on {0}', [dt(first.date)])}</span></div>
            <div>${line_badge(l, res, currency, party, true)}</div>
            <button type="button" class="btn btn-xs btn-default prh-open" data-item="${esc(l.item_code)}" style="margin-top:3px;">${__('All dates')}</button>`;
    }

    // `short`: without "vs last ₹X" (the Last bill cell shows that rate above it)
    function line_badge(l, res, currency, party, short) {
        if (!l || !l.item_code) return '';
        const h = res.rows[l.item_code];
        const rate = flt(l.rate, 2), uom = l.uom || '';
        const cur = { qty: flt(l.qty), amount: flt(l.amount), uom, rates: [{ rate, uom }] };
        const c = h ? compare_last(cur, last_entries(h), currency) : compare(cur, null, currency);
        if (c.kind === 'new') return `<span class="prh-new">${__('New')}</span>`;
        if (c.kind === 'same') return `<span class="text-muted">= ${__('last bill')}</span>`;
        const p = diff_parts(c, party, currency);
        if (p.muted != null) return `<span class="text-muted">${p.muted}</span>`;
        const last = h.rates[0];
        return `<span class="prh-line ${p.cls}" title="${esc(p.title)}">${p.up ? '▲' : '▼'} ${p.sign}${money(Math.abs(c.diff), currency)}`
            + `${c.pct != null ? ` (${p.sign}${Math.abs(c.pct)}%)` : ''}${short ? '' : ' ' + __('vs last {0}', [money(last.rate, last.currency)])}</span>`;
    }

    function open_compare(frm, party, codes, res) {
        const d = new frappe.ui.Dialog({
            title: __('Rate vs last bill — {0}', [frm.doc.name]),
            size: 'extra-large',
            fields: [{ fieldtype: 'HTML', fieldname: 'h' }],
        });
        // the items that differ first: below last, above last, can't compare, same, new
        const RANK = { down: 0, up: 1, same: 3, new: 4, none: 5 };
        const { cmp } = compare_items(frm, codes, res);
        const rank = (c) => (RANK[cmp[c].kind] != null ? RANK[cmp[c].kind] : 2);
        const sorted = codes.map((c, i) => [c, i]).sort((a, b) => rank(a[0]) - rank(b[0]) || a[1] - b[1]).map((x) => x[0]);
        const $w = d.fields_dict.h.$wrapper;
        $w.html(render(frm, party, sorted, res));
        $w.find('.prh-scroll').css('max-height', '65vh');
        wire($w, frm, party);
        d.show();
    }
    if (!document.getElementById('prh-style')) {
        $('<style id="prh-style">').text(`
            .prh-tbl thead th { position: sticky; top: 0; z-index: 1; background: #dbeafe; color: #1e3a8a;
                box-shadow: inset 0 -1px 0 #bfdbfe; }
            .prh-tbl thead th.prh-this { background: #fef3c7; color: #92400e; }
            .prh-tbl td.prh-this { background: #fffbeb; }
            .prh-new { display: inline-block; padding: 1px 8px; border-radius: 10px; font-size: 11px; font-weight: 600;
                background: #e0e7ff; color: #3730a3; }
            .prh-bad, .prh-tbl td.prh-bad { color: ${RED}; background: #fef2f2; }
            .prh-good, .prh-tbl td.prh-good { color: ${GREEN}; background: #f0fdf4; }
            .prh-tbl tr.prh-chg-row td:first-child { box-shadow: inset 3px 0 0 #f59e0b; }
            .prh-chg { font-size: 11px; font-weight: 600; color: #b45309; }
            .prh-cards { display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 10px; }
            .prh-card { flex: 1 1 150px; max-width: 240px; border: 1px solid #e5e7eb; border-radius: 6px; padding: 6px 10px; font-size: 12px; }
            .prh-card-this { background: #fffbeb; border-color: #fcd34d; }
            .prh-card-t { color: #6b7280; font-size: 11px; text-transform: uppercase; letter-spacing: .02em; }
            .prh-card-v { font-size: 15px; font-weight: 700; }
            .prh-card-s { font-size: 11px; }
            .prh-card-d { margin-top: 4px; padding: 1px 6px; border-radius: 4px; font-size: 11px; }
            .prh-approval { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 4px 12px;
                padding: 6px 10px; margin-bottom: 10px; border: 1px solid #bfdbfe; border-radius: 6px; background: #eff6ff;
                color: #1f2937; font-size: 12px; }
            .prh-approval-warn { border-color: #fecaca; background: #fef2f2; }
            .prh-line { display: inline-block; margin-top: 2px; padding: 0 4px; border-radius: 3px; font-size: 11px; white-space: nowrap; }
        `).appendTo('head');
    }
    window.dacs_rate_history = { refresh, schedule, order_compare };

    Object.keys(PARTY).forEach((dt_) => {
        const party_field = PARTY[dt_][1];
        frappe.ui.form.on(dt_, {
            refresh: schedule,
            [party_field]: schedule,
            items_remove: schedule,
        });
        frappe.ui.form.on(dt_ + ' Item', {
            item_code: (frm) => schedule(frm),
            // the comparison follows this document's own lines as they change (no server call)
            rate: (frm) => repaint(frm),
            price_list_rate: (frm) => repaint(frm),
            discount_percentage: (frm) => repaint(frm),
            discount_amount: (frm) => repaint(frm),
            qty: (frm) => repaint(frm),
            uom: (frm) => repaint(frm),
        });
    });
})();
