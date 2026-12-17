// Customer / Supplier "Overview" tab (last tab) — a financial dashboard modelled on ERPNext v16's party overview
// (position cards, billed-vs-paid trend, ageing, open pipeline, recent transactions), rebuilt for v15 (v16's
// frappe.ui.stat_cards / desk_charts island APIs don't exist here). Self-contained: only this file + its backend
// party_overview.py; no other code touched. Data: erp_dacsinc_custom.party_overview.get_party_overview (reuses
// party_balance.get_party_summary). Finance-role gated server-side.
(function () {
	if (window.dacs_party_overview) return;
	window.dacs_party_overview = true;

	const CSS = `
	.dpo { font-size: 13px; color: var(--text-color); padding: 2px 2px 18px; }
	.dpo-top { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; margin-bottom: 14px; }
	.dpo-top select { border: 1px solid var(--border-color); border-radius: 6px; padding: 5px 10px; font-size: 12.5px; background: var(--control-bg); }
	.dpo-top .dpo-range { color: var(--text-muted); font-size: 12px; margin-left: auto; }
	.dpo-cards { display: grid; grid-template-columns: repeat(auto-fit, minmax(190px, 1fr)); gap: 12px; margin-bottom: 18px; }
	.dpo-card { border: 1px solid var(--border-color); border-radius: 10px; padding: 14px 16px; background: var(--card-bg, #fff); box-shadow: 0 1px 3px rgba(16,24,40,.05); }
	.dpo-card__lbl { font-size: 12px; font-weight: 600; color: var(--text-muted); }
	.dpo-card__amt { font-size: 23px; font-weight: 800; line-height: 1.2; margin-top: 4px; font-variant-numeric: tabular-nums; }
	.dpo-card__sub { font-size: 12px; color: var(--text-muted); margin-top: 3px; }
	.dpo-card.is-due .dpo-card__amt { color: #c0392b; }
	.dpo-card.is-cr .dpo-card__amt { color: #1e8449; }
	.dpo-two { display: grid; grid-template-columns: 1fr 1fr; gap: 16px; margin-bottom: 18px; }
	@media (max-width: 900px) { .dpo-two { grid-template-columns: 1fr; } }
	.dpo-sec { border: 1px solid var(--border-color); border-radius: 10px; background: var(--card-bg, #fff); margin-bottom: 18px; box-shadow: 0 1px 3px rgba(16,24,40,.05); }
	.dpo-two .dpo-sec { margin-bottom: 0; }
	.dpo-sec__head { padding: 12px 16px 2px; }
	.dpo-sec__title { font-size: 14px; font-weight: 700; }
	.dpo-sec__sub { font-size: 12px; color: var(--text-muted); }
	.dpo-age { padding: 8px 16px 16px; }
	.dpo-age__row { display: flex; align-items: center; gap: 10px; margin: 7px 0; font-size: 12.5px; }
	.dpo-age__lbl { width: 88px; color: var(--text-muted); flex: none; }
	.dpo-age__bar { flex: 1; height: 15px; border-radius: 8px; background: var(--subtle-fg); overflow: hidden; }
	.dpo-age__fill { height: 100%; border-radius: 8px; }
	.dpo-age__amt { width: 120px; text-align: right; flex: none; font-variant-numeric: tabular-nums; font-weight: 600; }
	.dpo-pipe { display: grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); gap: 12px; padding: 4px 16px 16px; }
	.dpo-pipe__i { border: 1px solid var(--border-color); border-radius: 8px; padding: 11px 13px; }
	.dpo-pipe__lbl { font-size: 11.5px; color: var(--text-muted); font-weight: 600; }
	.dpo-pipe__amt { font-size: 18px; font-weight: 700; margin-top: 3px; font-variant-numeric: tabular-nums; }
	.dpo-pipe__sub { font-size: 11.5px; color: var(--text-muted); margin-top: 2px; }
	.dpo-tbl { width: 100%; font-size: 12.5px; border-collapse: collapse; }
	.dpo-tbl th { background: #3498DB; color: #fff; font-size: 11px; text-transform: uppercase; letter-spacing: .04em; padding: 8px 14px; text-align: left; }
	.dpo-tbl th.r, .dpo-tbl td.r { text-align: right; }
	.dpo-tbl td { padding: 8px 14px; border-top: 1px solid var(--border-color); }
	.dpo-tbl tr:nth-child(even) td { background: #f8fbfe; }
	.dpo-pill { display: inline-block; font-size: 10.5px; font-weight: 600; border-radius: 10px; padding: 1px 8px; background: var(--subtle-fg); color: var(--text-muted); }
	.dpo-pill.is-due { background: #fdecea; color: #b03a2e; } .dpo-pill.is-paid { background: #e8f6ee; color: #1e8449; }
	.dpo-empty { padding: 16px; color: var(--text-muted); text-align: center; font-size: 12.5px; }
	.dpo-chart { padding: 0 6px 6px; }
	`;

	const esc = (s) => frappe.utils.escape_html(String(s == null ? '' : s));
	const money = (v, cur) => format_currency(flt(v), cur);
	const PILL_DUE = ['Unpaid', 'Overdue', 'To Deliver and Bill', 'To Bill', 'To Receive and Bill', 'To Receive', 'To Deliver'];
	const PILL_OK = ['Paid', 'Completed', 'Receive', 'Pay'];
	const pill = (s) => `<span class="dpo-pill${PILL_DUE.includes(s) ? ' is-due' : PILL_OK.includes(s) ? ' is-paid' : ''}">${esc(s || '')}</span>`;

	function render(d, party_type) {
		const cust = party_type === 'Customer';
		const cur = d.currency;
		const periods = (d.periods || []).map(([v, l]) => `<option value="${v}"${v === d.period ? ' selected' : ''}>${esc(l)}</option>`).join('');
		const top = `<div class="dpo-top">
			<select class="dpo-period">${periods}</select>
			<span class="dpo-range">${frappe.datetime.str_to_user(d.period_from)} – ${frappe.datetime.str_to_user(d.period_to)}</span></div>`;

		const cards = `<div class="dpo-cards">
			<div class="dpo-card"><div class="dpo-card__lbl">${cust ? __('Net Sales') : __('Net Purchases')}</div>
				<div class="dpo-card__amt">${money(d.billed_period, cur)}</div>
				<div class="dpo-card__sub">${cint(d.bills_n)} ${cust ? __('invoice(s)') : __('bill(s)')}</div></div>
			<div class="dpo-card${flt(d.outstanding) > 0 ? ' is-due' : ''}"><div class="dpo-card__lbl">${cust ? __('Receivable') : __('Payable')}</div>
				<div class="dpo-card__amt">${money(d.outstanding, cur)}</div>
				<div class="dpo-card__sub">${flt(d.drafts) ? __('{0} draft(s)', [cint(d.drafts)]) : __('Outstanding now')}</div></div>
			<div class="dpo-card${flt(d.overdue) > 0 ? ' is-due' : ''}"><div class="dpo-card__lbl">${__('Overdue')}</div>
				<div class="dpo-card__amt">${money(d.overdue, cur)}</div>
				<div class="dpo-card__sub">${flt(d.overdue) > 0 ? __('{0} overdue', [cint(d.overdue_count)]) : __('Nothing overdue')}</div></div>
			<div class="dpo-card${flt(d.to_pay_back) > 0 ? ' is-cr' : ''}"><div class="dpo-card__lbl">${cust ? __('Advances') : __('Advances Paid')}</div>
				<div class="dpo-card__amt">${money(d.to_pay_back, cur)}</div>
				<div class="dpo-card__sub">${flt(d.to_pay_back) > 0 ? __('Unapplied credit') : __('No unapplied payments')}</div></div>
		</div>`;

		const chart = `<div class="dpo-sec"><div class="dpo-sec__head"><div class="dpo-sec__title">${cust ? __('Sales vs Payments') : __('Purchases vs Payments')}</div>
			<div class="dpo-sec__sub">${__('Billed and received each month (last 12)')}</div></div><div class="dpo-chart"></div></div>`;

		const age = d.ageing || {};
		const age_rows = [[__('Not due'), 'not_due', '#95a5a6'], [__('0–30 days'), 'd30', '#f39c12'],
			[__('31–60 days'), 'd60', '#e67e22'], [__('61–90 days'), 'd90', '#d35400'], [__('90+ days'), 'd90p', '#c0392b']];
		const age_max = Math.max(1, ...age_rows.map(([, k]) => flt(age[k])));
		const ageing = `<div class="dpo-sec"><div class="dpo-sec__head"><div class="dpo-sec__title">${cust ? __('Receivables Ageing') : __('Payables Ageing')}</div>
			<div class="dpo-sec__sub">${flt(d.outstanding) > 0 ? __('Outstanding by due date') : __('Nothing outstanding')}</div></div>
			<div class="dpo-age">${age_rows.map(([lbl, k, col]) => {
				const v = flt(age[k]);
				return `<div class="dpo-age__row"><span class="dpo-age__lbl">${lbl}</span>
					<span class="dpo-age__bar"><span class="dpo-age__fill" style="width:${Math.round((v / age_max) * 100)}%;background:${col};"></span></span>
					<span class="dpo-age__amt">${v ? money(v, cur) : '—'}</span></div>`;
			}).join('')}</div></div>`;

		const pipeline = `<div class="dpo-sec"><div class="dpo-sec__head"><div class="dpo-sec__title">${__('Open Pipeline')}</div></div>
			<div class="dpo-pipe">${(d.pipeline || []).map(p => `<div class="dpo-pipe__i">
				<div class="dpo-pipe__lbl">${esc(__(p.label))}</div>
				<div class="dpo-pipe__amt">${flt(p.amount) ? money(p.amount, cur) : cint(p.count)}</div>
				<div class="dpo-pipe__sub">${cint(p.count) ? __('{0} open', [cint(p.count)]) : __(p.empty)}</div></div>`).join('')}</div></div>`;

		const txns = d.transactions || [];
		const types = [...new Set(txns.map(t => t.type))];
		const typeOpts = `<option value="">${__('All Document Types')}</option>` + types.map(t => `<option value="${esc(t)}">${esc(t)}</option>`).join('');
		const recent = `<div class="dpo-sec"><div class="dpo-sec__head" style="display:flex;justify-content:space-between;align-items:center;">
				<div class="dpo-sec__title">${__('Recent Transactions')}</div>
				<select class="dpo-txntype" style="border:1px solid var(--border-color);border-radius:6px;padding:4px 8px;font-size:12px;">${typeOpts}</select></div>
			${txns.length ? `<table class="dpo-tbl"><thead><tr><th>${__('Document')}</th><th>${__('Type')}</th><th>${__('Date')}</th><th>${__('Status')}</th><th class="r">${__('Amount')}</th><th class="r">${cust ? __('Receivable') : __('Payable')}</th></tr></thead>
			<tbody>${txns.map(t => `<tr data-type="${esc(t.type)}">
				<td><a href="/app/${frappe.router.slug(t.doctype)}/${encodeURIComponent(t.name)}">${esc(t.name)}</a></td>
				<td>${esc(t.type)}</td><td>${frappe.datetime.str_to_user(t.date)}</td><td>${pill(t.status)}</td>
				<td class="r">${money(t.amount, cur)}</td><td class="r">${flt(t.outstanding) ? money(t.outstanding, cur) : '—'}</td></tr>`).join('')}</tbody></table>`
			: `<div class="dpo-empty">${__('No transactions yet.')}</div>`}</div>`;

		return `<style>${CSS}</style><div class="dpo">${top}${cards}
			<div class="dpo-two">${chart}${ageing}</div>${pipeline}${recent}</div>`;
	}

	function draw_chart($wrap, d) {
		const m = d.monthly || {};
		const el = $wrap.find('.dpo-chart').get(0);
		if (!el || !(m.labels || []).length || typeof frappe.Chart === 'undefined') return;
		// frappe-charts renders broken if the element has zero width (the Overview tab is hidden on load), and it
		// does NOT auto-resize afterwards — so draw only once the container is actually visible.
		const make = () => {
			if (el.dataset.drawn || !el.offsetWidth) return;
			el.dataset.drawn = '1';
			try {
				new frappe.Chart(el, {
					type: 'bar', height: 240, colors: ['#3498DB', '#27ae60'],
					data: { labels: m.labels, datasets: [{ name: __('Billed'), values: m.billed || [] }, { name: __('Paid'), values: m.paid || [] }] },
					barOptions: { spaceRatio: 0.45 },
					axisOptions: { xIsSeries: true, shortenYAxisNumbers: 1 },
					tooltipOptions: { formatTooltipY: (v) => money(v, d.currency) },
				});
			} catch (e) { /* chart lib hiccup — cards / ageing / pipeline / table still render */ }
		};
		make();   // draws now if the tab is already open
		if (!el.dataset.drawn && 'IntersectionObserver' in window) {
			const io = new IntersectionObserver(() => { make(); if (el.dataset.drawn) io.disconnect(); });
			io.observe(el);
		}
	}

	function wire(frm, party_type, fd) {
		fd.$wrapper.find('.dpo-period').on('change', function () {
			frm.__dpo_period = this.value;
			go(frm, party_type, fd);
		});
		fd.$wrapper.find('.dpo-txntype').on('change', function () {
			const t = this.value;
			fd.$wrapper.find('.dpo-tbl tbody tr').each(function () {
				$(this).toggle(!t || $(this).attr('data-type') === t);
			});
		});
	}

	function go(frm, party_type, fd) {
		fd.$wrapper.html('<div class="dpo-empty"><i class="fa fa-spinner fa-spin"></i> ' + __('Loading overview…') + '</div>');
		frappe.call({ method: 'erp_dacsinc_custom.party_overview.get_party_overview',
			args: { party_type: party_type, party: frm.doc.name, period: frm.__dpo_period || 'fy' } }).then(r => {
			const d = r.message;
			if (!d || !Object.keys(d).length) {
				fd.$wrapper.html(`<div class="dpo-empty">${__('Financial overview is available to accounts roles only.')}</div>`);
				return;
			}
			fd.$wrapper.html(render(d, party_type));
			draw_chart(fd.$wrapper, d);
			wire(frm, party_type, fd);
		});
	}

	function load(frm, party_type) {
		const fd = frm.fields_dict.custom_overview_html;
		if (!fd) return;
		if (frm.is_new()) { fd.$wrapper.html(''); return; }
		if (frm.__dpo_name === frm.doc.name) return;   // once per form load
		frm.__dpo_name = frm.doc.name;
		frm.__dpo_period = 'fy';
		go(frm, party_type, fd);
	}

	frappe.ui.form.on('Customer', { refresh: (frm) => load(frm, 'Customer') });
	frappe.ui.form.on('Supplier', { refresh: (frm) => load(frm, 'Supplier') });
})();
