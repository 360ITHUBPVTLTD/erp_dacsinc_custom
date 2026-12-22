// Embroidery Tracker (docs/embroidery-pending-report.md): every open Embroidery Work Order, where the goods are and
// what has to happen next. Same data as the daily email (embroidery_report.get_tracker → build()), so the counts
// match it. Cards filter the list; each row opens its details; the action button opens the Order Flow dashboard on
// that job, where the step is done.

frappe.pages['embroidery-tracker'].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({ parent: wrapper, title: __('Embroidery Tracker'), single_column: true });
	const tracker = new EmbroideryTracker(page);
	wrapper.on_page_show = () => tracker.load();
};

const ET_E = (s) => frappe.utils.escape_html(s == null ? '' : String(s));
const ET_N = (x) => {
	x = flt(x, 2);
	return x === Math.round(x) ? x.toLocaleString('en-IN') : x.toLocaleString('en-IN', { minimumFractionDigits: 2 });
};

class EmbroideryTracker {
	constructor(page) {
		this.page = page;
		this.view = 'open';            // card filter: open | us | jobber | late | done | sent | all_rx | part_rx | update
		this.filters = { q: '', jobber: '', source: '', stage: '' };
		this.scope = { scope: 'open', from_date: '', to_date: '' };
		this.open_rows = new Set();
		page.set_primary_action(__('Refresh'), () => this.load(), 'refresh');
		page.add_inner_button(__('Download Excel'), () => {
			window.open('/api/method/erp_dacsinc_custom.embroidery_report.tracker_excel');
		});
		this.$root = $('<div class="et-root"></div>').appendTo(page.main);
		this.inject_css();
		this.bind();
	}

	load() {
		frappe.call({ method: 'erp_dacsinc_custom.embroidery_report.get_tracker', args: this.scope, freeze: !this.data })
			.then((r) => { this.data = r.message || {}; this.render(); });
	}

	// ---------------------------------------------------------------- counts (cards)
	views() {
		const d = this.data, rows = d.rows || [], moved = d.moved || [];
		const names = (kind) => [...new Set(moved.filter((m) => m.kind === kind).map((m) => m.name))];
		const scopeLabel = { open: __('Jobs open'), completed: __('Jobs completed'), all: __('All jobs') }[d.scope || 'open'];
		return {
			open: { title: scopeLabel, list: rows, color: 'var(--et-accent)',
				sub: () => d.scope === 'completed'
					? __('{0} pcs received back', [ET_N(rows.reduce((a, r) => a + r.received, 0))])
					: __('{0} with us + {1} at jobbers{2}', [rows.filter((r) => r.who === 'us').length, rows.filter((r) => r.who === 'jobber').length,
						d.scope === 'all' ? ` + ${rows.filter((r) => r.who === 'done').length} done` : '']) },
			us: { title: __('We must send'), list: rows.filter((r) => r.who === 'us'), color: 'var(--et-red)',
				sub: (l) => __('goods with us · {0} pcs', [ET_N(l.reduce((a, r) => a + r.with_us, 0))]) },
			jobber: { title: __('Waiting for embroidery jobber'), list: rows.filter((r) => r.who === 'jobber'), color: 'var(--et-amber)',
				sub: (l) => __('{0} pcs at jobbers', [ET_N(l.reduce((a, r) => a + r.pending, 0))]) },
			late: { title: __('Late'), list: rows.filter((r) => r.late), color: 'var(--et-red)',
				sub: () => __('sent more than {0} days ago, not finished', [d.late_days]) },
			done: { title: __('Completed'), list: rows.filter((r) => r.who === 'done'), color: 'var(--et-green)',
				sub: (l) => __('{0} pcs received back', [ET_N(l.reduce((a, r) => a + r.received, 0))]) },
			sent: { today: true, title: __('Sent today'), list: d.created || [], color: 'var(--et-blue)',
				sub: (l) => __('{0} pcs sent to embroidery', [ET_N(l.reduce((a, r) => a + r.ordered, 0))]) },
			all_rx: { today: true, kind: 'all', title: __('All received today'), list: names('all'), color: 'var(--et-green)', sub: () => __('fully back from embroidery') },
			part_rx: { today: true, kind: 'part', title: __('Part received today'), list: names('part'), color: 'var(--et-amber)', sub: () => __('rest still at jobber') },
			update: { today: true, kind: 'update', title: __('Other updates today'), list: names('update'), color: 'var(--et-grey)', sub: () => __('e.g. sent to jobber, returned to stitcher') },
		};
	}

	card(key, v) {
		const active = this.view === key ? ' is-active' : '';
		return `<button class="et-card${active}" data-view="${key}" style="--c:${v.color}">
			<div class="et-card-title">${ET_E(v.title)}</div>
			<div class="et-card-num">${v.list.length}</div>
			<div class="et-card-sub">${ET_E(v.sub(v.list))}</div>
			<div class="et-card-hint">${active ? __('showing below') : __('click to see the list')}</div>
		</button>`;
	}

	// ---------------------------------------------------------------- render
	render() {
		const d = this.data, V = this.views();
		const day = frappe.datetime.str_to_user(d.day);
		this.$root.html(`
			<div class="et-head">
				<div><div class="et-h1">${__('Embroidery — {0}', [day])}</div>
				<div class="et-muted">${__('1 job = 1 Embroidery Work Order = one lot of goods sent to an embroidery jobber.')}</div></div>
			</div>
			<div class="et-scope">
				<div class="et-seg">${[['open', __('Open Jobs')], ['completed', __('Completed')], ['all', __('All')]].map(([k, t]) =>
					`<button class="btn btn-sm ${(d.scope || 'open') === k ? 'btn-primary' : 'btn-default'} et-scope-btn" data-scope="${k}">${t}</button>`).join('')}</div>
				<div class="et-daterange-wrap"></div>
				${d.from_date || d.to_date ? `<button class="btn btn-xs btn-default et-date-clear">${__('Clear dates')}</button>` : ''}
				<span class="et-muted">${(d.scope || 'open') === 'open' ? __('Open = same numbers as the daily email.') : d.scope === 'completed' ? __('Finished Embroidery Work Orders only.') : __('Open and finished Embroidery Work Orders.')}</span>
			</div>
			<div class="et-label">${d.scope === 'completed' ? __('STATUS') : __('NOW')}</div>
			<div class="et-cards" style="--n:${d.scope === 'all' ? 5 : 4}">${(d.scope === 'completed' ? ['open', 'done'] : d.scope === 'all' ? ['open', 'us', 'jobber', 'late', 'done'] : ['open', 'us', 'jobber', 'late']).map((k) => this.card(k, V[k])).join('')}</div>
			<div class="et-label">${__('TODAY')}</div>
			<div class="et-cards">${['sent', 'all_rx', 'part_rx', 'update'].map((k) => this.card(k, V[k])).join('')}</div>
			<div class="et-showing"></div>
			<div class="et-filters">
				<input class="form-control et-q" placeholder="${__('Search Ref No., embroidery no., customer, item, notes…')}" value="${ET_E(this.filters.q)}">
				<select class="form-control et-f" data-f="jobber"><option value="">${__('All embroidery jobbers')}</option>
					${[...new Set((d.rows || []).map((r) => r.jobber))].sort().map((j) => `<option ${this.filters.jobber === j ? 'selected' : ''}>${ET_E(j)}</option>`).join('')}</select>
				<select class="form-control et-f" data-f="source"><option value="">${__('Came from: all')}</option>
					${Object.entries(d.sources || {}).map(([k, v]) => `<option value="${k}" ${this.filters.source === k ? 'selected' : ''}>${ET_E(v)}</option>`).join('')}</select>
				<select class="form-control et-f" data-f="stage"><option value="">${__('Stage: all')}</option>
					${Object.entries(d.stages || {}).map(([k, v]) => `<option value="${k}" ${this.filters.stage === k ? 'selected' : ''}>${ET_E(v.where)}</option>`).join('')}</select>
			</div>
			<div class="et-body"></div>`);
		this.mount_daterange(d.from_date, d.to_date);
		this.render_body();
	}

	mount_daterange(from_date, to_date) {
		const $wrap = this.$root.find('.et-daterange-wrap').empty();
		this.daterange_ctrl = frappe.ui.form.make_control({
			parent: $wrap,
			df: {
				fieldtype: 'DateRange',
				fieldname: 'date_range',
				placeholder: __('Embroidery date: from – to'),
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

	filtered(list) {
		const f = this.filters, q = f.q.toLowerCase();
		return list.filter((r) => (!f.jobber || r.jobber === f.jobber) && (!f.source || r.source === f.source)
			&& (!f.stage || r.stage_key === f.stage)
			&& (!q || [r.ref, r.name, r.customer, r.notes, r.item_list, r.jobber, r.stitch_jobber, r.sales_order, r.purchase_order, r.sco]
				.join(' ').toLowerCase().includes(q)));
	}

	render_body() {
		const V = this.views(), v = V[this.view], $b = this.$root.find('.et-body');
		const any_filter = Object.values(this.filters).some(Boolean);
		if (v.today) {
			const items = this.today_items(v);
			this.showing(v, items.length, v.list.length, any_filter);
			$b.html(this.today_html(items));
			return;
		}
		const rows = this.filtered(v.list);
		this.showing(v, rows.length, v.list.length, any_filter);
		if (!rows.length) { $b.html(`<div class="et-empty">${__('Nothing here.')}</div>`); return; }
		const us = rows.filter((r) => r.who === 'us'), at = rows.filter((r) => r.who === 'jobber'), done = rows.filter((r) => r.who === 'done');
		let html = '';
		if (us.length) {
			html += this.section(__('WE MUST SEND — {0} jobs', [us.length]), __('the goods are with us'), 'var(--et-red)');
			Object.entries(this.data.stages).filter(([, s]) => s.side === 'us').forEach(([k, s]) => {
				const rs = us.filter((r) => r.stage_key === k);
				if (rs.length) html += this.group(`${ET_E(s.where)} → <b style="color:var(--et-red)">${ET_E(s.next)}</b> — ${rs.length}`, '', rs);
			});
		}
		if (at.length) {
			html += this.section(__('WAITING FOR EMBROIDERY JOBBER — {0} jobs, {1} pcs', [at.length, ET_N(at.reduce((a, r) => a + r.pending, 0))]),
				__('the goods are at the jobber, to be received back'), 'var(--et-amber)');
			const by = {};
			at.forEach((r) => (by[r.jobber] = by[r.jobber] || []).push(r));
			Object.entries(by).sort((a, b) => b[1].reduce((s, r) => s + r.pending, 0) - a[1].reduce((s, r) => s + r.pending, 0))
				.forEach(([j, rs]) => {
					html += this.group(`${ET_E(j)} — ${__('{0} jobs, {1} pcs still there', [rs.length, ET_N(rs.reduce((a, r) => a + r.pending, 0))])}`,
						__('oldest {0} days', [Math.max(...rs.map((r) => r.days))]), rs);
				});
		}
		if (done.length) {
			html += this.section(__('COMPLETED — {0} jobs, {1} pcs received', [done.length, ET_N(done.reduce((a, r) => a + r.received, 0))]),
				__('fully finished embroidery work orders'), 'var(--et-green)');
			html += this.group(__('Completed Embroidery Jobs — {0}', [done.length]), '', done);
		}
		$b.html(html);
	}

	showing(v, shown, total, any_filter) {
		this.$root.find('.et-showing').html(`
			<span class="et-chip" style="--c:${v.color}">${__('Showing')}: <b>${ET_E(v.title)}</b> — ${any_filter ? __('{0} of {1} jobs (filters on)', [shown, total]) : __('{0} jobs', [shown])}</span>
			${this.view !== 'open' || any_filter ? `<button class="btn btn-xs btn-default et-clear">${__('Clear — show all open jobs')}</button>` : ''}`);
	}

	section(title, note, color) {
		return `<div class="et-section" style="--c:${color}"><div class="et-section-title">${title}</div><div class="et-muted">${ET_E(note)}</div></div>`;
	}

	group(title, note, rows) {
		rows = rows.slice().sort((a, b) => (a.date < b.date ? -1 : a.date > b.date ? 1 : a.name < b.name ? -1 : 1));
		return `<div class="et-group-title">${title} ${note ? `<span class="et-muted">(${ET_E(note)})</span>` : ''}</div>
			<div class="et-table-wrap"><table class="et-table">
				<thead><tr><th></th><th>${__('Ref No.')}</th><th>${__('Came from')}</th><th>${__('Customer / Notes')}</th><th>${__('Item')}</th>
					<th class="r">${__('Sent')}</th><th class="r">${__('Back')}</th><th class="r">${__('Still there')}</th><th>${__('Since')}</th>
					<th>${__('Stage now → next')}</th><th>${__('Action')}</th></tr></thead>
				<tbody>${rows.map((r) => this.row_html(r)).join('')}</tbody></table></div>`;
	}

	action_label(r) {
		return { to_return: __('Return to stitcher'), to_send: __('Send to embroidery'), not_started: __('Open panel steps'),
			at_jobber: __('Receive'), part: __('Receive the rest') }[r.stage_key] || __('Open');
	}

	row_html(r) {
		const open = this.open_rows.has(r.name);
		const back = r.received > 0.001 && r.received < r.ordered - 0.001 ? `<span class="et-amber"><b>${ET_N(r.received)}</b></span>` : ET_N(r.received);
		const us = r.who === 'us';
		const today = (r.today || []).map((k) => ({ sent: [__('sent today'), 'blue'], all: [__('all received today'), 'green'],
			part: [__('part received today'), 'orange'], update: [__('updated today'), 'gray'] }[k])).filter(Boolean)
			.map(([t, c]) => `<span class="indicator-pill ${c} et-pill">${t}</span>`).join(' ');
		const isDone = r.who === 'done';
		return `<tr class="et-row${r.late ? ' is-late' : ''}" data-name="${ET_E(r.name)}">
			<td class="et-tog"><i class="fa fa-chevron-${open ? 'down' : 'right'}"></i></td>
			<td class="nw"><a href="${r.ref_url}" target="_blank" class="et-ref">${ET_E(r.ref)}</a>
				${r.ref !== r.name ? `<div class="et-sub">${ET_E(r.name)}</div>` : ''}
				${r.sales_order ? `<div class="et-sub">${__('SO')}: <b>${ET_E(r.sales_order)}</b></div>` : ''}
				${today ? `<div>${today}</div>` : ''}</td>
			<td class="nw">${ET_E(r.came_from)}<div class="et-sub">${ET_E(r.type)}</div></td>
			<td>${r.customer ? `<div><b>${ET_E(r.customer)}</b></div>${r.notes ? `<div class="et-sub">${ET_E(r.notes)}</div>` : ''}` : ET_E(r.notes || '—')}</td>
			<td>${ET_E(r.item_list)}</td>
			<td class="r">${ET_N(r.ordered)}</td><td class="r">${back}</td>
			<td class="r"><b>${ET_N(us || isDone ? 0 : r.pending)}</b></td>
			<td class="nw ${r.late ? 'et-red' : ''}">${isDone ? frappe.datetime.str_to_user(r.date) : `${r.days} ${__('days')}<div class="et-sub">${frappe.datetime.str_to_user(r.date)}</div>`}</td>
			<td><div>${__('Step {0}/{1}', [r.step_no, r.step_total])} · ${ET_E(r.stage)}</div>
				<div class="${isDone ? 'et-green' : us ? 'et-red' : 'et-amber'}"><b>${isDone ? '✓ ' + __('Done') : '→ ' + ET_E(r.next_step) + (us ? ' (' + __('our move') + ')' : '')}</b></div></td>
			<td class="nw"><a class="btn btn-xs ${isDone ? 'btn-default' : us ? 'btn-danger' : 'btn-warning'} et-act" href="${r.action_url}" target="_blank"
				title="${__('Opens the Order Flow dashboard on this job, where the step is done')}">${ET_E(this.action_label(r))}</a></td>
		</tr>${open ? this.detail_html(r) : ''}`;
	}

	detail_html(r) {
		const link = (label, url, val) => (val ? `<div><span class="et-muted">${label}:</span> <a href="${url}" target="_blank">${ET_E(val)}</a></div>` : '');
		const txt = (label, val) => (val ? `<div><span class="et-muted">${label}:</span> ${ET_E(val)}</div>` : '');
		return `<tr class="et-detail"><td></td><td colspan="10">
			<div class="et-detail-grid">
				<div>
					${link(__('Embroidery Work Order'), r.ewo_url, r.name)}
					${link(__('SCO PO'), r.po_url, r.group === 'panel' || r.group === 'fp_sco' ? r.purchase_order : '')}
					${link(__('Subcontracting Order'), r.sco_url, r.sco)}
					${link(__('Purchase Order'), r.po_url, r.group === 'fp_po' ? r.purchase_order : '')}
					${link(__('Sales Order'), r.so_url, r.sales_order)}
					${txt(__('Customer'), r.customer)}
				</div>
				<div>
					${txt(__('Embroidery jobber'), r.jobber)}
					${txt(__('Stitching jobber'), r.stitch_jobber)}
					${txt(__('Sent from'), r.from_warehouse)}
					${txt(__('Stock Entry'), r.stock_entry)}
					${txt(__('Sent by'), r.created_by)}
					${txt(__('Notes'), r.notes)}
				</div>
			</div>
			<table class="et-table et-lines"><thead><tr><th>${__('Item sent')}</th><th>${__('Comes back as')}</th><th>${__('UOM')}</th>
				<th class="r">${__('Sent')}</th><th class="r">${__('Back')}</th><th class="r">${__('Still at jobber')}</th></tr></thead>
				<tbody>${(r.lines || []).map((i) => `<tr><td>${ET_E(i.item_code)}${i.item_name && i.item_name !== i.item_code ? `<div class="et-sub">${ET_E(i.item_name)}</div>` : ''}</td>
					<td>${ET_E(i.comes_back_as)}</td><td>${ET_E(i.uom)}</td><td class="r">${ET_N(i.sent)}</td>
					<td class="r">${ET_N(i.back)}</td><td class="r"><b>${ET_N(i.at_jobber)}</b></td></tr>`).join('')}</tbody></table>
		</td></tr>`;
	}

	// ---------------------------------------------------------------- today lists
	today_items(v) {
		const q = this.filters.q.toLowerCase();
		let items;
		if (this.view === 'sent') {
			items = this.filtered(v.list).map((r) => ({ kind: 'sent', ref: r.ref, ref_url: r.ref_url, name: r.name, type: r.type,
				what: __('{0} pcs sent to {1}', [ET_N(r.ordered), r.jobber]), sub: `${r.item_list} · ${__('by')} ${r.created_by}` }));
		} else {
			items = (this.data.moved || []).filter((m) => m.kind === v.kind)
				.filter((m) => !q || [m.ref, m.name, m.jobber, m.what].join(' ').toLowerCase().includes(q))
				.map((m) => ({ kind: m.kind, ref: m.ref, ref_url: m.ref_url, name: m.name, type: m.type, what: m.what,
					sub: [m.jobber, m.time].filter(Boolean).join(' · ') }));
		}
		return items;
	}

	today_html(items) {
		if (!items.length) return `<div class="et-empty">${__('Nothing today.')}</div>`;
		const pill = { sent: [__('Sent'), 'blue'], all: [__('All received'), 'green'], part: [__('Part received'), 'orange'], update: [__('Updated'), 'gray'] };
		return `<div class="et-table-wrap"><table class="et-table"><thead><tr><th>${__('What')}</th><th>${__('Ref No.')}</th><th>${__('Type')}</th><th>${__('Details')}</th></tr></thead>
			<tbody>${items.map((m) => `<tr><td class="nw"><span class="indicator-pill ${pill[m.kind][1]}">${pill[m.kind][0]}</span></td>
				<td class="nw"><a href="${m.ref_url}" target="_blank" class="et-ref">${ET_E(m.ref)}</a>${m.ref !== m.name ? `<div class="et-sub">${ET_E(m.name)}</div>` : ''}</td>
				<td class="nw">${ET_E(m.type)}</td><td>${ET_E(m.what)}<div class="et-sub">${ET_E(m.sub)}</div></td></tr>`).join('')}</tbody></table></div>`;
	}

	// ---------------------------------------------------------------- events
	bind() {
		this.$root.on('click', '.et-card', (e) => {
			this.view = $(e.currentTarget).data('view');
			this.$root.find('.et-card').each((i, el) => {
				const on = $(el).data('view') === this.view;
				$(el).toggleClass('is-active', on).find('.et-card-hint').text(on ? __('showing below') : __('click to see the list'));
			});
			this.render_body();
		});
		this.$root.on('click', '.et-scope-btn', (e) => { this.scope.scope = $(e.currentTarget).data('scope'); this.view = 'open'; this.load(); });
		this.$root.on('click', '.et-date-clear', () => { this.scope.from_date = ''; this.scope.to_date = ''; this.load(); });
		this.$root.on('click', '.et-clear', () => {
			this.view = 'open';
			this.filters = { q: '', jobber: '', source: '', stage: '' };
			this.render();
		});
		this.$root.on('input', '.et-q', frappe.utils.debounce((e) => { this.filters.q = e.target.value.trim(); this.render_body(); }, 250));
		this.$root.on('change', '.et-f', (e) => { this.filters[$(e.currentTarget).data('f')] = e.target.value; this.render_body(); });
		this.$root.on('click', 'tr.et-row', (e) => {
			if ($(e.target).closest('a').length) return;
			const name = String($(e.currentTarget).data('name'));
			this.open_rows.has(name) ? this.open_rows.delete(name) : this.open_rows.add(name);
			this.render_body();
		});
	}

	inject_css() {
		if (document.getElementById('et-css')) return;
		$('<style id="et-css">').text(`
			.et-root { --et-accent:#3730a3; --et-red:#b91c1c; --et-amber:#b45309; --et-green:#047857; --et-blue:#1d4ed8; --et-grey:#475569; padding-bottom:40px; }
			.et-head { margin:6px 0 4px; } .et-h1 { font-size:20px; font-weight:700; }
			.et-muted { color:var(--text-muted); font-size:12.5px; font-weight:400; }
			.et-label { margin:16px 0 6px; font-size:12px; font-weight:700; letter-spacing:.05em; color:var(--text-muted); }
			.et-cards { display:grid; grid-template-columns:repeat(var(--n, 4), minmax(0,1fr)); gap:10px; }
			@media (max-width: 900px) { .et-cards { grid-template-columns:repeat(2, minmax(0,1fr)); } }
			.et-card { text-align:left; background:var(--card-bg); border:1px solid var(--border-color); border-top:4px solid var(--c);
				border-radius:8px; padding:10px 12px; cursor:pointer; transition:box-shadow .15s; }
			.et-card:hover { box-shadow:var(--shadow-md); }
			.et-card.is-active { box-shadow:0 0 0 2px var(--c); }
			.et-card-title { font-size:12.5px; font-weight:700; color:var(--text-muted); }
			.et-card-num { font-size:30px; font-weight:700; color:var(--c); line-height:1.2; }
			.et-card-sub { font-size:12px; color:var(--text-muted); }
			.et-card-hint { font-size:11px; color:var(--c); margin-top:4px; font-weight:600; }
			.et-showing { margin:16px 0 8px; display:flex; gap:10px; align-items:center; flex-wrap:wrap; }
			.et-chip { border-left:4px solid var(--c); background:var(--control-bg); padding:5px 10px; border-radius:6px; font-size:13px; }
			.et-filters { display:grid; grid-template-columns:2fr 1fr 1fr 1fr; gap:8px; margin-bottom:6px; }
			@media (max-width: 900px) { .et-filters { grid-template-columns:1fr; } }
			.et-section { margin:22px 0 4px; border-left:5px solid var(--c); padding-left:10px; }
			.et-section-title { font-size:16px; font-weight:700; color:var(--c); }
			.et-group-title { margin:14px 0 5px; font-weight:700; font-size:13.5px; }
			.et-scope { display:flex; flex-wrap:wrap; gap:10px; align-items:center; margin:12px 0 4px; padding:10px 12px; background:var(--card-bg); border:1px solid var(--border-color); border-radius:10px; }
			.et-daterange-wrap { width:250px; }
			.et-daterange-wrap .frappe-control, .et-daterange-wrap .form-group { margin:0; }
			.et-daterange-wrap .clearfix, .et-daterange-wrap .help-box { display:none; }
			.et-seg { display:inline-flex; gap:4px; }
			.et-table-wrap { overflow:auto; max-height:70vh; border:1px solid var(--border-color); border-radius:10px; box-shadow:0 1px 3px rgba(0,0,0,.04); }
			.et-table { width:100%; border-collapse:separate; border-spacing:0; font-size:12.5px; background:var(--card-bg); }
			.et-table thead th { position:sticky; top:0; z-index:2; background:var(--subtle-fg); color:var(--text-muted); font-weight:700; padding:9px 10px; text-align:left; white-space:nowrap; border-bottom:2px solid var(--border-color); }
			.et-table .et-lines thead th { position:static; }
			.et-table td { padding:8px 10px; border-bottom:1px solid var(--border-color); vertical-align:top; }
			.et-table .r { text-align:right; } .et-table .nw { white-space:nowrap; }
			.et-row { cursor:pointer; } .et-row:hover td { background:var(--subtle-accent); }
			.et-row.is-late td { background:rgba(254,226,226,.45); }
			.et-tog { width:18px; color:var(--text-muted); }
			.et-ref { font-weight:600; } .et-sub { font-size:11px; color:var(--text-muted); }
			.et-red { color:var(--et-red); } .et-amber { color:var(--et-amber); } .et-green { color:var(--et-green); }
			.et-pill { font-size:10.5px; margin-top:3px; }
			.et-detail td { background:var(--subtle-fg); }
			.et-detail-grid { display:grid; grid-template-columns:1fr 1fr; gap:4px 24px; margin:4px 0 10px; line-height:1.7; }
			.et-lines { max-width:900px; border:1px solid var(--border-color); }
			.et-empty { padding:20px; text-align:center; color:var(--text-muted); border:1px dashed var(--border-color); border-radius:8px; }
		`).appendTo('head');
	}
}
