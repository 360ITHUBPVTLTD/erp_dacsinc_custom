// Jobber Tracker (docs/jobber-report.md): every open SCO PO with a stitching jobber — what is pending, the next step,
// and whether the raw material sent matches what the order needs. Same data as the daily Jobber Report email
// (jobber_report.get_tracker → build()), so the counts match it. Only SCO PO numbers are shown and linked.
// Names are prefixed JT_ / jt- because page scripts share one global scope with the Embroidery Tracker.

frappe.pages['jobber-tracker'].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({ parent: wrapper, title: __('Jobber Tracker'), single_column: true });
	const tracker = new JobberTracker(page);
	wrapper.on_page_show = () => tracker.load();
};

const JT_E = (s) => frappe.utils.escape_html(s == null ? '' : String(s));
const JT_N = (x) => {
	x = flt(x, 2);
	return x === Math.round(x) ? x.toLocaleString('en-IN') : x.toLocaleString('en-IN', { minimumFractionDigits: 2 });
};
const JT_SUM = (list, f) => list.reduce((a, r) => a + flt(r[f]), 0);

class JobberTracker {
	constructor(page) {
		this.page = page;
		this.view = 'open';
		this.filters = { q: '', jobber: '', stage: '', rm: '' };
		this.scope = { scope: 'open', from_date: '', to_date: '' };   // reloads from the server
		this.open_rows = new Set();
		page.set_primary_action(__('Refresh'), () => this.load(), 'refresh');
		page.add_inner_button(__('Download Excel'), () => {
			window.open('/api/method/erp_dacsinc_custom.jobber_report.tracker_excel');
		});
		this.$root = $('<div class="jt-root"></div>').appendTo(page.main);
		this.inject_css();
		this.bind();
	}

	load() {
		frappe.call({ method: 'erp_dacsinc_custom.jobber_report.get_tracker', args: this.scope, freeze: true })
			.then((r) => { this.data = r.message || {}; this.render(); });
	}

	// ---------------------------------------------------------------- cards: each count = the list it opens
	views() {
		const d = this.data, rows = d.rows || [], today = d.today || [];
		const V = {
			open: { title: { open: __('SCO POs open'), completed: __('SCO POs completed'), all: __('All SCO POs') }[d.scope] || __('SCO POs'),
				list: rows, color: 'var(--jt-accent)',
				sub: (l) => (d.scope === 'completed' ? __('{0} pcs received', [JT_N(JT_SUM(l, 'received'))])
					: __('{0} pcs pending', [JT_N(JT_SUM(l, 'pending'))])) },
		};
		Object.entries(d.stages || {}).forEach(([k, s]) => {
			V[k] = { title: s.title, list: rows.filter((r) => r.stage === k), color: s.color,
				sub: (l) => (k === 'done' ? s.hint : `${s.hint} · ${__('{0} pcs', [JT_N(JT_SUM(l, 'pending'))])}`) };
		});
		V.late = { title: __('Over {0} days', [d.late_days]), list: rows.filter((r) => r.late), color: 'var(--jt-red)',
			sub: () => __('raised more than {0} days ago, not fully back', [d.late_days]) };
		Object.entries(d.rm_flags || {}).forEach(([k, f]) => {
			V['rm_' + k] = { title: `${f.icon} ${f.title}`, list: rows.filter((r) => r.rm_flag === k), color: f.color, sub: () => f.hint };
		});
		V.t_rx = { today: 'rx', title: __('Received back today'), list: today.filter((t) => t.kind === 'rx'), color: 'var(--jt-green)',
			sub: (l) => __('SCO POs · {0} pcs received', [JT_N(JT_SUM(l, 'qty'))]) };
		V.t_new = { today: 'new', title: __('New SCO POs today'), list: today.filter((t) => t.kind === 'new'), color: 'var(--jt-blue)',
			sub: (l) => __('{0} pcs ordered', [JT_N(JT_SUM(l, 'qty'))]) };
		V.t_sent = { today: 'sent', title: __('Raw material sent today'), list: today.filter((t) => t.kind === 'sent'), color: 'var(--jt-amber)',
			sub: () => __('SCO POs that got raw material') };
		if ((d.no_sco || []).length) {
			V.no_sco = { no_sco: true, title: __('No Subcontracting Order yet'), list: d.no_sco, color: 'var(--jt-red)',
				sub: () => __('stitching cannot start') };
		}
		return V;
	}

	card(key, v) {
		if (!v) return '';
		const active = this.view === key ? ' is-active' : '';
		return `<button class="jt-card${active}" data-view="${key}" style="--c:${v.color}">
			<div class="jt-card-title">${JT_E(v.title)}</div>
			<div class="jt-card-num">${v.list.length}</div>
			<div class="jt-card-sub">${JT_E(v.sub(v.list))}</div>
			<div class="jt-card-hint">${active ? __('showing below') : __('click to see the list')}</div>
		</button>`;
	}

	// ---------------------------------------------------------------- render
	render() {
		const d = this.data, V = this.views();
		const stage_keys = Object.keys(d.stages || {}), rm_keys = Object.keys(d.rm_flags || {}).map((k) => 'rm_' + k);
		const rows = d.rows || [];
		this.$root.html(`
			<div class="jt-head">
				<div class="jt-h1">${__('Stitching Jobbers — {0}', [frappe.datetime.str_to_user(d.day)])}</div>
				<div class="jt-muted">${__('1 SCO PO = one stitching order to a jobber. Pending = ordered − received back.')}</div>
			</div>
			<div class="jt-scope">
				<div class="jt-seg">${[['open', __('Open SCO POs')], ['completed', __('Completed')], ['all', __('All')]].map(([k, t]) =>
					`<button class="btn btn-sm ${d.scope === k ? 'btn-primary' : 'btn-default'} jt-scope-btn" data-scope="${k}">${t}</button>`).join('')}</div>
				<div class="jt-daterange-wrap"></div>
				${d.from_date || d.to_date ? `<button class="btn btn-xs btn-default jt-date-clear">${__('Clear dates')}</button>` : ''}
				<span class="jt-muted">${d.scope === 'open' ? __('Open = same numbers as the daily email.') : __('Completed SCO POs are included to see overall which jobbers got raw material less / extra.')}</span>
			</div>
			<div class="jt-label">${d.scope === 'completed' ? __('STATUS') : __('NOW — NEXT STEP')}</div>
			<div class="jt-cards" style="--n:${2 + stage_keys.length}">${['open', ...stage_keys, 'late'].map((k) => this.card(k, V[k])).join('')}</div>
			<div class="jt-label">${__('RAW MATERIAL SENT TO JOBBERS — checked on all {0} {1} SCO POs', [rows.length, { open: __('open'), completed: __('completed'), all: __('open + completed') }[d.scope]])}</div>
			<div class="jt-cards" style="--n:${rm_keys.length}">${rm_keys.map((k) => this.card(k, V[k])).join('')}</div>
			${this.rm_by_jobber_html()}
			<div class="jt-label">${__('TODAY')}</div>
			<div class="jt-cards" style="--n:${V.no_sco ? 4 : 3}">${['t_rx', 't_new', 't_sent', 'no_sco'].map((k) => this.card(k, V[k])).join('')}</div>
			<div class="jt-showing"></div>
			<div class="jt-filters">
				<input class="form-control jt-q" placeholder="${__('Search SCO PO, Sales Order, customer, item…')}" value="${JT_E(this.filters.q)}">
				<select class="form-control jt-f" data-f="jobber"><option value="">${__('All jobbers')}</option>
					${[...new Set(rows.map((r) => r.jobber))].sort().map((j) => `<option ${this.filters.jobber === j ? 'selected' : ''}>${JT_E(j)}</option>`).join('')}</select>
				<select class="form-control jt-f" data-f="stage"><option value="">${__('Next step: all')}</option>
					${Object.entries(d.stages || {}).map(([k, s]) => `<option value="${k}" ${this.filters.stage === k ? 'selected' : ''}>${JT_E(s.title)}</option>`).join('')}</select>
				<select class="form-control jt-f" data-f="rm"><option value="">${__('Raw material: all')}</option>
					${Object.entries(d.rm_flags || {}).map(([k, f]) => `<option value="${k}" ${this.filters.rm === k ? 'selected' : ''}>${JT_E(f.icon + ' ' + f.title)}</option>`).join('')}</select>
			</div>
			<div class="jt-body"></div>`);
		this.mount_daterange(d.from_date, d.to_date);
		this.render_body();
	}

	mount_daterange(from_date, to_date) {
		const $wrap = this.$root.find('.jt-daterange-wrap').empty();
		this.daterange_ctrl = frappe.ui.form.make_control({
			parent: $wrap,
			df: {
				fieldtype: 'DateRange',
				fieldname: 'date_range',
				placeholder: __('SCO PO date: from – to'),
				change: () => {
					const val = this.daterange_ctrl.get_value();
					const fd = Array.isArray(val) && val[0] ? val[0] : '';
					const td = Array.isArray(val) && val[1] ? val[1] : '';
					if (fd !== this.scope.from_date || td !== this.scope.to_date) {
						this.scope.from_date = fd;
						this.scope.to_date = td;
						this.view = 'open';
						this.load();
					}
				},
			},
			render_input: true,
		});
		if (from_date && to_date) {
			this.daterange_ctrl.set_value([from_date, to_date]);
		}
		$wrap.find('.frappe-control').css('margin-bottom', 0);
	}

	match_q(parts) {
		const q = this.filters.q.toLowerCase();
		return !q || parts.join(' ').toLowerCase().includes(q);
	}

	filtered(list) {
		const f = this.filters;
		return list.filter((r) => (!f.jobber || r.jobber === f.jobber) && (!f.stage || r.stage === f.stage) && (!f.rm || r.rm_flag === f.rm)
			&& this.match_q([r.ref, r.sales_order, r.customer, r.item_list, r.jobber, ...(r.lines || []).map((i) => i.item_code)]));
	}

	render_body() {
		const v = this.views()[this.view] || this.views().open, $b = this.$root.find('.jt-body');
		const any_filter = Object.values(this.filters).some(Boolean);
		if (v.today || v.no_sco) {
			const f = this.filters;
			const items = v.list.filter((t) => (!f.jobber || t.jobber === f.jobber)
				&& this.match_q([t.ref, t.sales_order, t.customer, t.jobber, t.details]));
			this.showing(v, items.length, v.list.length, any_filter);
			$b.html(v.today ? this.today_html(items) : this.no_sco_html(items));
			return;
		}
		const rows = this.filtered(v.list);
		this.showing(v, rows.length, v.list.length, any_filter);
		if (!rows.length) { $b.html(`<div class="jt-empty">${__('Nothing here.')}</div>`); return; }
		const by = {};
		rows.forEach((r) => (by[r.jobber] = by[r.jobber] || []).push(r));
		$b.html(Object.entries(by).sort((a, b) => JT_SUM(b[1], 'pending') - JT_SUM(a[1], 'pending'))
			.map(([j, rs]) => this.group(j, rs)).join(''));
	}

	showing(v, shown, total, any_filter) {
		this.$root.find('.jt-showing').html(`
			<span class="jt-chip" style="--c:${v.color}">${__('Showing')}: <b>${JT_E(v.title)}</b> — ${any_filter ? __('{0} of {1} (filters on)', [shown, total]) : __('{0} SCO POs', [shown])}</span>
			${this.view !== 'open' || any_filter ? `<button class="btn btn-xs btn-default jt-clear">${__('Clear — show all open SCO POs')}</button>` : ''}`);
	}

	group(jobber, rows) {
		rows = rows.slice().sort((a, b) => (a.date < b.date ? -1 : a.date > b.date ? 1 : a.ref < b.ref ? -1 : 1));
		const flags = Object.entries(this.data.rm_flags).filter(([k]) => k !== 'ok')
			.map(([k, f]) => [f, rows.filter((r) => r.rm_flag === k).length]).filter(([, n]) => n)
			.map(([f, n]) => `<span style="color:${f.color}">${f.icon} ${n}</span>`).join(' · ');
		return `<div class="jt-group-title">${JT_E(jobber)} — ${__('{0} SCO POs, {1} pcs pending', [rows.length, JT_N(JT_SUM(rows, 'pending'))])}
				<span class="jt-muted">(${__('oldest {0} days', [Math.max(...rows.map((r) => r.days))])}${flags ? ' · ' + __('raw material') + ': ' + flags : ''})</span></div>
			<div class="jt-table-wrap"><table class="jt-table">
				<thead><tr><th></th><th>${__('SCO PO')}</th><th>${__('Item')}</th>
					<th class="r">${__('Ordered')}</th><th class="r">${__('Received')}</th><th class="r">${__('Pending')}</th>
					<th>${__('Next step')}</th><th>${__('Raw material sent')}</th><th>${__('Since')}</th><th>${__('Action')}</th></tr></thead>
				<tbody>${rows.map((r) => this.row_html(r)).join('')}</tbody></table></div>`;
	}

	rm_by_jobber_html() {
		// overall per jobber: how many SCO POs got raw material less / extra (click a number to list them)
		const d = this.data, rows = d.rows || [], keys = Object.keys(d.rm_flags || {});
		if (!rows.length) return '';
		const by = {};
		rows.forEach((r) => {
			const j = (by[r.jobber] = by[r.jobber] || { n: 0 });
			j.n += 1;
			j[r.rm_flag] = (j[r.rm_flag] || 0) + 1;
		});
		const cell = (jobber, k, n) => (n ? `<a class="jt-rmj" data-jobber="${JT_E(jobber)}" data-rm="${k}" style="color:${d.rm_flags[k].color}"><b>${n}</b></a>` : '<span class="jt-muted">0</span>');
		const list = Object.entries(by).sort((a, b) => ((b[1].less || 0) + (b[1].extra || 0) + (b[1].both || 0))
			- ((a[1].less || 0) + (a[1].extra || 0) + (a[1].both || 0)) || b[1].n - a[1].n);
		const open = this.show_rmj;
		return `<div class="jt-rmj-head"><a class="jt-rmj-toggle">${open ? '▾' : '▸'} ${__('Raw material by jobber — who got less / extra')}</a>
				<span class="jt-muted">${__('click a number to see those SCO POs')}</span></div>
			${open ? `<div class="jt-table-wrap" style="margin-top:6px"><table class="jt-table"><thead><tr><th>${__('Jobber')}</th><th class="r">${__('SCO POs')}</th>
				${keys.map((k) => `<th class="r" style="color:${d.rm_flags[k].color}">${JT_E(d.rm_flags[k].icon + ' ' + d.rm_flags[k].title)}</th>`).join('')}</tr></thead>
				<tbody>${list.map(([j, c]) => `<tr><td><b>${JT_E(j)}</b></td><td class="r">${c.n}</td>${keys.map((k) => `<td class="r">${cell(j, k, c[k] || 0)}</td>`).join('')}</tr>`).join('')}
				<tr class="jt-total"><td><b>${__('Total')}</b></td><td class="r"><b>${rows.length}</b></td>${keys.map((k) => `<td class="r"><b>${rows.filter((r) => r.rm_flag === k).length}</b></td>`).join('')}</tr>
				</tbody></table></div>` : ''}`;
	}

	po_cell(r, date, with_jobber) {
		// SCO PO (the only link), date, stitching jobber, then Sales Order · customer when the PO is linked to one
		return `<a href="${r.url}" target="_blank" class="jt-ref">${JT_E(r.ref)}</a>
			${date ? `<div class="jt-sub">${frappe.datetime.str_to_user(date)}</div>` : ''}
			${with_jobber && r.jobber ? `<div class="jt-so"><span class="jt-muted">${__('Jobber')}:</span> <b>${JT_E(r.jobber)}</b></div>` : ''}
			${r.sales_order ? `<div class="jt-so"><span class="jt-muted">${__('SO')}:</span> <b>${JT_E(r.sales_order)}</b></div>` : ''}
			${r.customer ? `<div class="jt-so"><span class="jt-muted">${__('Customer')}:</span> <b>${JT_E(r.customer)}</b></div>` : ''}`;
	}

	rm_html(r, full) {
		const f = this.data.rm_flags[r.rm_flag];
		let html = `<div style="color:${f.color}" class="nw"><b>${f.icon} ${JT_E(f.title)}</b></div>`;
		if (r.rm_flag === 'none' || r.rm_flag === 'ok') return html;
		const tol = this.data.rm_tol, less = r.rm.filter((m) => m.diff < -tol), extra = r.rm.filter((m) => m.diff > tol);
		[[less, '▼', this.data.rm_flags.less.color, __('less')], [extra, '▲', this.data.rm_flags.extra.color, __('extra')]].forEach(([g, ic, c, w]) => {
			(full ? g : g.slice(0, 2)).forEach((m) => {
				html += `<div class="jt-rm"><span style="color:${c}">${ic}</span> ${JT_E(m.item_code)}: ${__('sent {0} of {1} {2}', [JT_N(m.sent), JT_N(m.required), JT_E(m.uom || '')])}
					<b style="color:${c}">(${JT_N(Math.abs(m.diff))} ${w})</b></div>`;
			});
			if (!full && g.length > 2) html += `<div class="jt-sub">${__('+ {0} more — click the row', [g.length - 2])}</div>`;
		});
		return html;
	}

	row_html(r) {
		const open = this.open_rows.has(r.ref), s = this.data.stages[r.stage];
		const back = r.received > 0.001 ? `<span style="color:var(--jt-blue)"><b>${JT_N(r.received)}</b></span>` : '0';
		const today = (r.today || []).map((k) => ({ new: [__('new today'), 'blue'], rx: [__('received today'), 'green'], sent: [__('material sent today'), 'orange'] }[k]))
			.map(([t, c]) => `<span class="indicator-pill ${c} jt-pill">${t}</span>`).join(' ');
		return `<tr class="jt-row${r.late ? ' is-late' : ''}" data-ref="${JT_E(r.ref)}">
			<td class="jt-tog"><i class="fa fa-chevron-${open ? 'down' : 'right'}"></i></td>
			<td>${this.po_cell(r, r.date, true)}${today ? `<div>${today}</div>` : ''}</td>
			<td>${JT_E(r.item_list)}${r.lines.length > 1 ? `<div class="jt-sub">${__('{0} item lines', [r.lines.length])}</div>` : ''}</td>
			<td class="r">${JT_N(r.ordered)}</td><td class="r">${back}</td><td class="r"><b>${JT_N(r.pending)}</b></td>
			<td class="nw" style="color:${s.color}"><b>${r.stage === 'done' ? '✓' : '→'} ${JT_E(s.title)}</b></td>
			<td>${this.rm_html(r, false)}</td>
			<td class="nw ${r.late ? 'jt-red' : ''}">${r.stage === 'done' ? frappe.datetime.str_to_user(r.date) : r.days + ' ' + __('days')}</td>
			<td class="nw"><a class="btn btn-xs btn-default jt-act" href="${r.url}" target="_blank" title="${__('Open the SCO PO')}">${__('Open')}</a></td>
		</tr>${open ? this.detail_html(r) : ''}`;
	}

	detail_html(r) {
		const txt = (label, val) => (val ? `<div><span class="jt-muted">${label}:</span> ${JT_E(val)}</div>` : '');
		const tol = this.data.rm_tol;
		return `<tr class="jt-detail"><td></td><td colspan="9">
			<div class="jt-detail-grid">
				<div>
					<div><span class="jt-muted">${__('SCO PO')}:</span> <a href="${r.url}" target="_blank">${JT_E(r.ref)}</a></div>
					${txt(__('Sales Order'), r.sales_order)}${txt(__('Customer'), r.customer)}
				</div>
				<div>
					${txt(__('Stitching jobber'), r.jobber)}${txt(__('SCO PO date'), frappe.datetime.str_to_user(r.date))}${txt(__('Raised by'), r.created_by)}
				</div>
			</div>
			<div class="jt-label">${__('ITEMS TO COME BACK')}</div>
			<table class="jt-table jt-lines"><thead><tr><th>${__('Item')}</th><th>${__('UOM')}</th>
				<th class="r">${__('Ordered')}</th><th class="r">${__('Received')}</th><th class="r">${__('Pending')}</th></tr></thead>
				<tbody>${r.lines.map((i) => `<tr><td>${JT_E(i.item_code)}${i.item_name && i.item_name !== i.item_code ? `<div class="jt-sub">${JT_E(i.item_name)}</div>` : ''}</td>
					<td>${JT_E(i.uom)}</td><td class="r">${JT_N(i.ordered)}</td><td class="r">${JT_N(i.received)}</td><td class="r"><b>${JT_N(i.pending)}</b></td></tr>`).join('')}</tbody></table>
			<div class="jt-label">${__('RAW MATERIAL SENT TO THE JOBBER')}</div>
			<table class="jt-table jt-lines"><thead><tr><th>${__('Raw material')}</th><th>${__('UOM')}</th>
				<th class="r">${__('Needed')}</th><th class="r">${__('Sent (net)')}</th><th class="r">${__('Difference')}</th><th>${__('This item')}</th></tr></thead>
				<tbody>${r.rm.map((m) => {
					const k = m.diff < -tol ? 'less' : m.diff > tol ? 'extra' : 'ok', f = this.data.rm_flags[k];
					const word = k === 'less' ? __('Sent less') : k === 'extra' ? __('Sent extra') : __('As needed');
					return `<tr><td>${JT_E(m.item_code)}</td><td>${JT_E(m.uom)}</td><td class="r">${JT_N(m.required)}</td><td class="r">${JT_N(m.sent)}</td>
						<td class="r" style="color:${f.color}"><b>${m.diff > tol ? '+' : ''}${k === 'ok' ? '0' : JT_N(m.diff)}</b></td>
						<td style="color:${f.color}" class="nw"><b>${f.icon} ${word}</b></td></tr>`;
				}).join('') || `<tr><td colspan="6" class="jt-muted">${__('No raw material on this order.')}</td></tr>`}</tbody></table>
		</td></tr>`;
	}

	today_html(items) {
		if (!items.length) return `<div class="jt-empty">${__('Nothing today.')}</div>`;
		const pill = { rx: [__('Received back'), 'green'], new: [__('New SCO PO'), 'blue'], sent: [__('Raw material sent'), 'orange'] };
		return `<div class="jt-table-wrap"><table class="jt-table"><thead><tr><th>${__('What')}</th><th>${__('SCO PO / Sales Order · Customer')}</th>
			<th>${__('Jobber')}</th><th>${__('Details')}</th><th class="r">${__('Qty')}</th></tr></thead>
			<tbody>${items.map((t) => `<tr><td class="nw"><span class="indicator-pill ${pill[t.kind][1]}">${pill[t.kind][0]}</span></td>
				<td>${this.po_cell(t)}</td><td>${JT_E(t.jobber)}</td><td>${JT_E(t.details)}</td><td class="r"><b>${t.qty == null ? '' : JT_N(t.qty)}</b></td></tr>`).join('')}</tbody></table></div>`;
	}

	no_sco_html(items) {
		if (!items.length) return `<div class="jt-empty">${__('Nothing here.')}</div>`;
		return `<div class="jt-muted" style="margin-bottom:6px">${__('These SCO POs have no Subcontracting Order yet, so the jobber cannot start stitching.')}</div>
			<div class="jt-table-wrap"><table class="jt-table"><thead><tr><th>${__('SCO PO / Sales Order · Customer')}</th><th>${__('Jobber')}</th>
			<th>${__('Date')}</th><th class="r">${__('Qty')}</th></tr></thead>
			<tbody>${items.map((p) => `<tr><td>${this.po_cell(p)}</td><td>${JT_E(p.jobber)}</td><td class="nw">${frappe.datetime.str_to_user(p.date)}</td>
				<td class="r">${JT_N(p.qty)}</td></tr>`).join('')}</tbody></table></div>`;
	}

	// ---------------------------------------------------------------- events
	bind() {
		this.$root.on('click', '.jt-card', (e) => {
			this.view = $(e.currentTarget).data('view');
			this.$root.find('.jt-card').each((i, el) => {
				const on = $(el).data('view') === this.view;
				$(el).toggleClass('is-active', on).find('.jt-card-hint').text(on ? __('showing below') : __('click to see the list'));
			});
			this.render_body();
		});
		this.$root.on('click', '.jt-scope-btn', (e) => { this.scope.scope = $(e.currentTarget).data('scope'); this.view = 'open'; this.load(); });
		this.$root.on('click', '.jt-date-clear', () => { this.scope.from_date = ''; this.scope.to_date = ''; this.load(); });
		this.$root.on('click', '.jt-rmj-toggle', () => { this.show_rmj = !this.show_rmj; this.render(); });
		this.$root.on('click', '.jt-rmj', (e) => {
			const $a = $(e.currentTarget);
			this.view = 'open';
			this.filters = { q: '', jobber: String($a.data('jobber')), stage: '', rm: String($a.data('rm')) };
			this.render();
			this.$root.find('.jt-showing')[0].scrollIntoView({ behavior: 'smooth', block: 'start' });
		});
		this.$root.on('click', '.jt-clear', () => {
			this.view = 'open';
			this.filters = { q: '', jobber: '', stage: '', rm: '' };
			this.render();
		});
		this.$root.on('input', '.jt-q', frappe.utils.debounce((e) => { this.filters.q = e.target.value.trim(); this.render_body(); }, 250));
		this.$root.on('change', '.jt-f', (e) => { this.filters[$(e.currentTarget).data('f')] = e.target.value; this.render_body(); });
		this.$root.on('click', 'tr.jt-row', (e) => {
			if ($(e.target).closest('a').length) return;
			const ref = String($(e.currentTarget).data('ref'));
			this.open_rows.has(ref) ? this.open_rows.delete(ref) : this.open_rows.add(ref);
			this.render_body();
		});
	}

	inject_css() {
		if (document.getElementById('jt-css')) return;
		$('<style id="jt-css">').text(`
			.jt-root { --jt-accent:#3730a3; --jt-red:#b91c1c; --jt-amber:#b45309; --jt-green:#047857; --jt-blue:#1d4ed8; padding-bottom:40px; }
			.jt-head { margin:6px 0 4px; } .jt-h1 { font-size:20px; font-weight:700; }
			.jt-muted { color:var(--text-muted); font-size:12.5px; font-weight:400; }
			.jt-label { margin:16px 0 6px; font-size:12px; font-weight:700; letter-spacing:.05em; color:var(--text-muted); }
			.jt-cards { display:grid; grid-template-columns:repeat(var(--n, 4), minmax(0,1fr)); gap:10px; }
			@media (max-width: 900px) { .jt-cards { grid-template-columns:repeat(2, minmax(0,1fr)); } }
			.jt-card { text-align:left; background:var(--card-bg); border:1px solid var(--border-color); border-top:4px solid var(--c);
				border-radius:8px; padding:10px 12px; cursor:pointer; transition:box-shadow .15s; }
			.jt-card:hover { box-shadow:var(--shadow-md); }
			.jt-card.is-active { box-shadow:0 0 0 2px var(--c); }
			.jt-card-title { font-size:12.5px; font-weight:700; color:var(--text-muted); }
			.jt-card-num { font-size:30px; font-weight:700; color:var(--c); line-height:1.2; }
			.jt-card-sub { font-size:12px; color:var(--text-muted); }
			.jt-card-hint { font-size:11px; color:var(--c); margin-top:4px; font-weight:600; }
			.jt-showing { margin:16px 0 8px; display:flex; gap:10px; align-items:center; flex-wrap:wrap; }
			.jt-chip { border-left:4px solid var(--c); background:var(--control-bg); padding:5px 10px; border-radius:6px; font-size:13px; }
			.jt-filters { display:grid; grid-template-columns:2fr 1fr 1fr 1fr; gap:8px; margin-bottom:6px; }
			@media (max-width: 900px) { .jt-filters { grid-template-columns:1fr; } }
			.jt-group-title { margin:16px 0 5px; font-weight:700; font-size:13.5px; }
			.jt-table-wrap { overflow:auto; max-height:70vh; border:1px solid var(--border-color); border-radius:10px; box-shadow:0 1px 3px rgba(0,0,0,.04); }
			.jt-table { width:100%; border-collapse:separate; border-spacing:0; font-size:12.5px; background:var(--card-bg); }
			.jt-table thead th { position:sticky; top:0; z-index:2; background:var(--subtle-fg); color:var(--text-muted); font-weight:700; padding:9px 10px; text-align:left; white-space:nowrap; border-bottom:2px solid var(--border-color); }
			.jt-table .jt-lines thead th { position:static; }
			.jt-table td { padding:8px 10px; border-bottom:1px solid var(--border-color); vertical-align:top; }
			.jt-table .r { text-align:right; } .jt-table .nw, .jt-table td .nw { white-space:nowrap; }
			.jt-row { cursor:pointer; } .jt-row:hover td { background:var(--subtle-accent); }
			.jt-row.is-late td { background:rgba(254,226,226,.45); }
			.jt-tog { width:18px; color:var(--text-muted); }
			.jt-ref { font-weight:600; white-space:nowrap; } .jt-sub { font-size:11px; color:var(--text-muted); }
			.jt-so { font-size:11.5px; margin-top:2px; } .jt-so .jt-muted { font-size:11px; } .jt-rm { font-size:11.5px; margin-top:2px; }
			.jt-red { color:var(--jt-red); }
			.jt-pill { font-size:10.5px; margin-top:3px; }
			.jt-detail td { background:var(--subtle-fg); }
			.jt-detail-grid { display:grid; grid-template-columns:1fr 1fr; gap:4px 24px; margin:4px 0 6px; line-height:1.7; }
			.jt-lines { max-width:900px; border:1px solid var(--border-color); }
			.jt-scope { display:flex; flex-wrap:wrap; gap:10px; align-items:center; margin:12px 0 4px; padding:10px 12px; background:var(--card-bg); border:1px solid var(--border-color); border-radius:10px; }
			.jt-daterange-wrap { width:250px; }
			.jt-daterange-wrap .frappe-control, .jt-daterange-wrap .form-group { margin:0; }
			.jt-daterange-wrap .clearfix, .jt-daterange-wrap .help-box { display:none; }
			.jt-seg { display:inline-flex; gap:4px; }
			.jt-rmj-head { margin:8px 0 0; } .jt-rmj-toggle { font-weight:700; cursor:pointer; margin-right:8px; }
			.jt-rmj { cursor:pointer; text-decoration:underline; }
			.jt-total td { background:var(--subtle-fg); }
			.jt-empty { padding:20px; text-align:center; color:var(--text-muted); border:1px dashed var(--border-color); border-radius:8px; }
		`).appendTo('head');
	}
}
