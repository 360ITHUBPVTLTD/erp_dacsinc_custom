// Red Flags (docs/red-flags.md): what management should look at, by module. Data: red_flags.py — every flag, its texts
// and its columns come from there. Names are prefixed RF_ / rf- because page scripts share one global scope.

frappe.pages['red-flags'].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({ parent: wrapper, title: __('Red Flags'), single_column: true });
	new RedFlags(page);
};

const RF_API = 'erp_dacsinc_custom.red_flags.';
const RF_E = (s) => frappe.utils.escape_html(s == null ? '' : String(s));
const RF_N = (x) => flt(x, 2).toLocaleString('en-IN');
const RF_ROWS = 100;
const RF_FULL = (x) => `${flt(x) < 0 ? '−' : ''}₹${RF_N(Math.abs(flt(x)))}`;
// ₹1.33 Cr / ₹3.90 L on the cards, the full figure in the lists
const RF_SHORT = (x) => {
	const v = Math.abs(flt(x)), sign = flt(x) < 0 ? '−' : '';
	if (v >= 1e7) return `${sign}₹${(v / 1e7).toFixed(2)} Cr`;
	if (v >= 1e5) return `${sign}₹${(v / 1e5).toFixed(2)} L`;
	return `${sign}₹${Math.round(v).toLocaleString('en-IN')}`;
};

class RedFlags {
	constructor(page) {
		this.tab = 'summary';
		this.key = '';
		this.$root = $('<div class="rf-root"></div>').appendTo(page.main);
		page.set_primary_action(__('Refresh'), () => this.load(1), 'refresh');
		page.add_inner_button(__('Download all (Excel)'), () => window.open(`/api/method/${RF_API}export_excel`));
		this.css();
		this.bind();
		this.load();
	}

	load(refresh = 0) {
		frappe.call({ method: `${RF_API}get_summary`, args: { refresh }, freeze: true, freeze_message: __('Checking everything…') }).then((r) => {
			this.data = r.message;
			if (this.key && !this.data.flags.find((f) => f.key === this.key).count) this.key = '';
			this.render();
			if (this.key) this.open(this.key, false);
		});
	}

	flags(tab, level) {
		return this.data.flags.filter((f) => (!tab || f.tab === tab) && (!level || f.level === level) && f.count);
	}

	// ---------------------------------------------------------------- page
	render() {
		const tabs = [['summary', __('Summary')], ...Object.entries(this.data.tabs), ['reports', __('All reports')]];
		this.$root.html(`
			<div class="rf-tabs" role="tablist">${tabs.map(([k, t]) => {
				const red = k === 'reports' ? 0 : this.flags(k === 'summary' ? '' : k, 'red').length;
				return `<button class="rf-tab rf-m-${k} ${this.tab === k ? 'is-active' : ''}" role="tab" aria-selected="${this.tab === k}" data-tab="${k}">${RF_E(t)}${red ? `<span class="rf-badge">${red}</span>` : ''}</button>`;
			}).join('')}</div>
				<div class="rf-key"><span class="rf-dot rf-red"></span>${__('Act now')}<span class="rf-dot rf-amber"></span>${__('Watch')}
					<span class="text-muted">${__('Checked {0}', [RF_E(this.data.as_on)])}</span></div>
			${this.tab === 'summary' ? `${this.money_html()}<div class="rf-mods">${Object.keys(this.data.tabs).map((k) => this.panel(k, true)).join('')}</div>`
				: this.tab === 'reports' ? this.reports_html() : `<div class="rf-split rf-m-${this.tab}"><div class="rf-side">${this.panel(this.tab)}${this.side_reports(this.tab)}</div><div class="rf-list"></div></div>`}`);
		if (this.data.tabs[this.tab] && !this.key) {
			const first = this.flags(this.tab, 'red')[0] || this.flags(this.tab, 'amber')[0];
			if (first) this.open(first.key, false);
			else this.$root.find('.rf-list').html(`<div class="rf-clear">✓ ${__('No problem found here.')}</div>`);
		}
	}

	money_html() {
		return `<div class="rf-money">${this.data.money.map((m, i) => `<button class="rf-fig rf-f${i}" ${m.flag ? `data-key="${m.flag}"` : `data-report="${m.report}" data-options="${RF_E(JSON.stringify(m.options || {}))}"`}>
			<span>${RF_E(m.label)}</span><b class="${m.amount < 0 ? 'rf-late' : ''}">${RF_SHORT(m.amount)}</b><small>${m.late == null ? RF_E(m.note) : __('{0} is overdue', [RF_SHORT(m.late)])}</small></button>`).join('')}</div>`;
	}

	// ---------------------------------------------------------------- reports and pages behind the flags
	report_link(key, options) {
		const r = this.data.reports.find((x) => x.key === key);
		return r ? `<button class="rf-link" data-report="${key}" data-options="${RF_E(JSON.stringify(options || {}))}" title="${RF_E(r.about)}">${RF_E(r.label)} ↗</button>` : '';
	}

	side_reports(tab) {
		const list = this.data.reports.filter((r) => r.tab === tab);
		return list.length ? `<section class="rf-panel rf-sreports"><div class="rf-shead">${__('Reports')}</div>${list.map((r) => this.report_link(r.key)).join('')}</section>` : '';
	}

	reports_html() {
		return `<div class="rf-mods">${Object.entries(this.data.tabs).map(([tab, title]) => {
			const list = this.data.reports.filter((r) => r.tab === tab);
			return list.length ? `<section class="rf-panel rf-m-${tab}"><div class="rf-shead">${RF_E(title)}</div>${list.map((r) =>
				`<button class="rf-rep" data-report="${r.key}"><b>${RF_E(r.label)} ↗</b><span>${RF_E(r.about)}</span></button>`).join('')}</section>` : '';
		}).join('')}</div>`;
	}

	open_report(key, options) {
		const r = this.data.reports.find((x) => x.key === key);
		if (!r) return;
		frappe.route_options = options && Object.keys(options).length ? options : null;
		frappe.open_in_new_tab = true;   // Frappe hands the filters to the new tab
		frappe.set_route(r.route.split('/'));
	}

	// one module: its flags as compact rows, the ones to act on first
	panel(tab, titled) {
		const list = [...this.flags(tab, 'red'), ...this.flags(tab, 'amber')];
		const clear = this.data.flags.filter((f) => f.tab === tab && !f.count);
		return `<section class="rf-panel rf-m-${tab}">
			${titled ? `<button class="rf-ptitle" data-tab="${tab}">${RF_E(this.data.tabs[tab])}<span class="text-muted">${__('{0} to act on', [this.flags(tab, 'red').length])}</span></button>` : ''}
			${list.map((f) => this.row(f)).join('')}
			${clear.length ? `<div class="rf-ok">✓ ${__('No problem')}: ${clear.map((f) => RF_E(f.title)).join(' · ')}</div>` : ''}</section>`;
	}

	row(f) {
		const extra = f.grouped ? __('{0} records', [RF_N(f.records)]) : (f.amount == null ? '' : RF_SHORT(f.amount));
		return `<button class="rf-row rf-l-${f.level} ${this.key === f.key ? 'is-active' : ''}" data-key="${f.key}" ${this.tab === 'summary' ? `title="${RF_E(f.why)}"` : ''}>
			<span class="rf-count-pill">${RF_N(f.count)}</span>
			<span class="rf-title">${RF_E(f.title)}</span>
			<span class="rf-extra">${extra}</span></button>`;
	}

	// ---------------------------------------------------------------- the list of one flag
	open(key, scroll = true) {
		this.key = key;
		const tab = this.data.flags.find((x) => x.key === key).tab;
		if (this.tab !== tab) { this.tab = tab; this.render(); }   // opened from the Summary
		this.$root.find('.rf-row').removeClass('is-active').filter(`[data-key="${key}"]`).addClass('is-active');
		return frappe.call({ method: `${RF_API}get_flag`, args: { key }, freeze: true }).then((r) => {
			if (this.key !== key) return;
			this.list = r.message;
			this.q = '';
			this.person = '';
			this.shown = RF_ROWS;
			const f = this.data.flags.find((x) => x.key === key);
			const who = this.list.cols.find((c) => c[2] === 'user');
			const count = {};
			if (who) this.list.rows.forEach((x) => { const p = x[who[0]] || __('(nobody)'); count[p] = (count[p] || 0) + 1; });
			this.who = who && who[0];
			const see = (this.data.see[key] || []).map(([k, o]) => this.report_link(k, o)).join('');
			this.$root.find('.rf-list').html(`
				<div class="rf-lhead rf-l-${f.level}">
					<div class="rf-lt"><h3>${RF_E(f.title)} <span class="rf-count-pill">${RF_N(f.count)}</span></h3>${see ? `<div class="rf-see">${see}</div>` : ''}</div>
					<div class="text-muted rf-means">${RF_E(f.why)}</div>
					${this.list.hint ? `<div class="rf-hint">${RF_E(this.list.hint)}</div>` : ''}
					<div class="rf-do"><span>${RF_E(f.do)}</span><span class="rf-team" title="${__('Who should act')}">${RF_E(f.who)}</span></div>
				</div>
				<div class="rf-tools">
					<input class="form-control rf-q" placeholder="${__('Search in this list…')}" aria-label="${__('Search in this list')}">
					${who ? `<select class="form-control rf-who" aria-label="${RF_E(who[1])}"><option value="">${RF_E(who[1])}: ${__('All')}</option>
						${Object.entries(count).sort((a, b) => b[1] - a[1]).map(([p, n]) => `<option value="${RF_E(p)}">${RF_E(p)} (${n})</option>`).join('')}</select>` : ''}
					<button class="btn btn-default btn-sm rf-xl">${__('Excel')}</button>
					<span class="rf-count text-muted"></span>
				</div>
				<div class="rf-table"></div>`);
			this.table();
			if (scroll && window.innerWidth < 992) this.$root.find('.rf-list')[0].scrollIntoView({ behavior: 'smooth', block: 'start' });
		});
	}

	table() {
		const { cols, rows, grouped } = this.list, words = this.q.toLowerCase().split(/\s+/).filter(Boolean);
		let list = rows.filter((r) => {
			if (this.person && (r[this.who] || __('(nobody)')) !== this.person) return false;
			const text = cols.map((c) => r[c[0]]).join(' ').toLowerCase();
			return words.every((w) => text.includes(w));
		});
		if (grouped && list.length < rows.length) {   // keep the whole set together: one half of a duplicate is no use
			const keep = new Set(list.map((r) => r.grp));
			list = rows.filter((r) => keep.has(r.grp));
		}
		const amount = cols.some((c) => c[0] === 'amount') && !grouped ? ` · ${__('Total')} ${RF_FULL(list.reduce((a, r) => a + flt(r.amount), 0))}` : '';
		this.$root.find('.rf-count').text((list.length < rows.length ? __('{0} of {1} rows', [RF_N(list.length), RF_N(rows.length)]) : rows.length === 1 ? __('1 row') : __('{0} rows', [RF_N(rows.length)])) + amount);
		if (!list.length) { this.$root.find('.rf-table').html(`<div class="rf-clear">${__('Nothing here.')}</div>`); return; }
		const num = (t) => ['money', 'qty', 'days', 'count'].includes(t);
		let band = 0, last = null;
		const body = list.slice(0, this.shown).map((r) => {
			if (grouped && r.grp !== last) { band += 1; last = r.grp; }
			return `<tr class="${grouped && band % 2 ? 'rf-band' : ''} ${r.name === __('TOTAL') ? 'rf-total' : ''}">${cols.map((c) => `<td class="${num(c[2]) ? 'rf-r' : ''}${['title', 'party', 'subject', 'item'].includes(c[0]) ? ' rf-wide' : ''}">${this.cell(r, c)}</td>`).join('')}</tr>`;
		}).join('');
		this.$root.find('.rf-table').html(`<div class="rf-scroll"><table class="table"><thead><tr>${cols.map((c) => `<th class="${num(c[2]) ? 'rf-r' : ''}">${RF_E(c[1])}</th>`).join('')}</tr></thead><tbody>${body}</tbody></table></div>
			${list.length > this.shown ? `<button class="btn btn-default btn-sm rf-more">${__('Show {0} more', [RF_N(Math.min(RF_ROWS, list.length - this.shown))])}</button>` : ''}`);
	}

	cell(r, [field, , type]) {
		const v = r[field];
		if (v == null || v === '') return '<span class="text-muted">—</span>';
		if (type === 'date') return `<span class="rf-nw">${RF_E(frappe.datetime.str_to_user(String(v).slice(0, 10)))}</span>`;
		if (type === 'money') return `<span class="${field === 'amount' ? 'rf-amt' : ''} ${v < 0 ? 'rf-late' : ''}">${RF_FULL(v)}</span>`;
		if (type === 'qty') return RF_N(v);
		if (type === 'count') return v ? `<span class="rf-pill rf-p-mod">${RF_N(v)}</span>` : '<span class="text-muted">0</span>';
		if (type === 'suggest') return `<span class="rf-pill ${v.startsWith(__('Keep')) ? 'rf-p-green' : v.startsWith(__('Combine')) || v.startsWith(__('Extra copy')) ? 'rf-p-amber' : 'rf-p-grey'}">${RF_E(v)}</span>`;
		if (type === 'days') return `<span class="rf-pill ${v > 30 ? 'rf-p-red' : v > 7 ? 'rf-p-amber' : 'rf-p-grey'}">${RF_N(v)}</span>`;
		if (type.startsWith('link:') || type.startsWith('dyn:')) {
			const dt = type.startsWith('dyn:') ? r[type.slice(4)] : type.slice(5);
			return `<a href="${RF_E(frappe.utils.get_form_link(dt, v))}" target="_blank" rel="noopener">${RF_E(v)}</a>`;
		}
		if (['status', 'kind', 'category', 'note', 'is_now'].includes(field) && String(v).length <= 40) return `<span class="rf-pill ${this.tone(String(v))}">${RF_E(v)}</span>`;
		return RF_E(v);
	}

	// colour of a status word
	tone(v) {
		if (/failed|check|credit note|overdue|cancel|igst|cgst/i.test(v)) return 'rf-p-red';
		if (/pending|to bill|to deliver|draft|partial|extra copy|unreconciled|enquiry/i.test(v)) return 'rf-p-amber';
		if (/completed|received|approved|pipeline|reconciled/i.test(v)) return 'rf-p-green';
		return 'rf-p-blue';
	}

	// ---------------------------------------------------------------- events
	bind() {
		const $r = this.$root;
		$r.on('click', '[data-tab]', (e) => { this.tab = $(e.currentTarget).data('tab'); this.key = ''; this.render(); });
		$r.on('click', '.rf-row, .rf-fig[data-key]', (e) => this.open($(e.currentTarget).data('key')));
		$r.on('click', '[data-report]', (e) => this.open_report($(e.currentTarget).data('report'), $(e.currentTarget).data('options')));
		$r.on('input', '.rf-q', frappe.utils.debounce((e) => { this.q = e.target.value; this.shown = RF_ROWS; this.table(); }, 200));
		$r.on('change', '.rf-who', (e) => { this.person = e.target.value; this.shown = RF_ROWS; this.table(); });
		$r.on('click', '.rf-more', () => { this.shown += RF_ROWS; this.table(); });
		$r.on('click', '.rf-xl', () => window.open(`/api/method/${RF_API}export_excel?key=${encodeURIComponent(this.key)}`));
	}

	css() {
		if (document.getElementById('rf-css')) return;
		$(`<style id="rf-css">
			.rf-root { --rf-blue: #245f9e; --rf-blue-bg: #e6f0fa; --rf-grey-bg: #eef0f3; --m: #33485f; --mb: #e9eef4; }
			.rf-m-summary, .rf-m-reports { --m: #33485f; --mb: #e9eef4; } .rf-m-crm { --m: #245f9e; --mb: #e4effa; } .rf-m-operations { --m: #6a4a9c; --mb: #efe8f9; }
			.rf-m-accounts { --m: #1f6f5c; --mb: #e0f2ec; } .rf-m-bank { --m: #9a4a1c; --mb: #fbeadf; } .rf-m-stores { --m: #96336a; --mb: #fae5f0; } .rf-m-master { --m: #4c5f1e; --mb: #edf3dc; }
			[data-theme="dark"] .rf-root { --rf-blue: #9cc6f0; --rf-blue-bg: #1d344a; --rf-grey-bg: #30343a; }
			[data-theme="dark"] .rf-m-summary, [data-theme="dark"] .rf-m-reports { --m: #b9c8d8; --mb: #27313c; } [data-theme="dark"] .rf-m-crm { --m: #9cc6f0; --mb: #1d3044; } [data-theme="dark"] .rf-m-operations { --m: #cdb6f2; --mb: #33284a; }
			[data-theme="dark"] .rf-m-accounts { --m: #93d6c2; --mb: #1b3a32; } [data-theme="dark"] .rf-m-bank { --m: #f0b48f; --mb: #452a1b; } [data-theme="dark"] .rf-m-stores { --m: #eda8cd; --mb: #42233a; } [data-theme="dark"] .rf-m-master { --m: #c6d892; --mb: #323b1c; }
			.rf-root { --rf-red: #b4483f; --rf-red-bg: #fbeeec; --rf-amber: #8a6116; --rf-amber-bg: #fbf4e4; --rf-green: #2f7a53; --rf-green-bg: #eaf5ef; padding: 4px 0 40px; }
			[data-theme="dark"] .rf-root { --rf-red: #f0a39b; --rf-red-bg: #43292680; --rf-amber: #e3c07a; --rf-amber-bg: #40351d80; --rf-green: #8fd0ac; --rf-green-bg: #1f3a2c80; }
			.rf-root button { text-align: left; color: var(--text-color); }
			.rf-dot { display: inline-block; width: 8px; height: 8px; border-radius: 50%; margin-right: 6px; } .rf-dot.rf-amber { margin-left: 12px; }
			.rf-dot.rf-red { background: var(--rf-red); } .rf-dot.rf-amber { background: var(--rf-amber); }
			.rf-tabs { display: flex; align-items: center; gap: 2px; overflow-x: auto; border-bottom: 1px solid var(--border-color); margin-bottom: 14px; }
			.rf-tab { background: none; border: 0; border-bottom: 2px solid transparent; padding: 9px 12px; white-space: nowrap; }
			.rf-root .rf-tab.is-active { border-bottom-color: var(--m); color: var(--m); background: var(--mb); border-radius: 8px 8px 0 0; font-weight: 600; }
			.rf-badge { background: var(--rf-red-bg); color: var(--rf-red); border-radius: 9px; padding: 1px 7px; font-size: 11.5px; font-weight: 600; margin-left: 6px; }
			.rf-nw { white-space: nowrap; }
			.rf-key { text-align: right; margin: -6px 0 8px; font-size: 12.5px; } .rf-key .text-muted { margin-left: 12px; }
			.rf-mods { columns: 340px; column-gap: 14px; } .rf-mods .rf-panel { break-inside: avoid; margin-bottom: 14px; }
			.rf-panel { background: var(--card-bg); border: 1px solid var(--border-color); border-radius: 10px; padding: 6px; }
			.rf-ptitle { display: flex; justify-content: space-between; align-items: baseline; width: 100%; background: var(--mb); border: 0; border-radius: 7px; margin-bottom: 4px; padding: 8px 10px; font-size: 15px; font-weight: 600; }
			.rf-root .rf-ptitle { color: var(--m); }
			.rf-ptitle span { font-size: 12px; font-weight: 400; }
			.rf-row { display: grid; grid-template-columns: 48px 1fr auto; align-items: center; gap: 8px; width: 100%; background: none; border: 0; border-radius: 7px; padding: 6px 10px 6px 6px; font-size: 13.5px; }
			.rf-row:hover { background: var(--control-bg); } .rf-row.is-active { background: var(--mb); font-weight: 600; }
			.rf-count-pill { display: inline-block; min-width: 40px; text-align: center; border-radius: 7px; padding: 2px 7px; font-weight: 600; font-variant-numeric: tabular-nums; }
			.rf-l-red .rf-count-pill { background: var(--rf-red-bg); color: var(--rf-red); } .rf-l-amber .rf-count-pill { background: var(--rf-amber-bg); color: var(--rf-amber); }
			.rf-extra { font-size: 12.5px; font-weight: 400; color: var(--text-muted); white-space: nowrap; }
			.rf-money { display: grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); gap: 12px; margin-bottom: 14px; }
			.rf-fig { display: flex; flex-direction: column; background: var(--card-bg); border: 1px solid var(--border-color); border-radius: 10px; padding: 10px 14px; }
			.rf-f0 { --m: #1f6f5c; --mb: #e0f2ec; } .rf-f1 { --m: #9a4a1c; --mb: #fbeadf; } .rf-f2 { --m: #245f9e; --mb: #e4effa; } .rf-f3 { --m: #6a4a9c; --mb: #efe8f9; }
			[data-theme="dark"] .rf-f0 { --m: #93d6c2; --mb: #1b3a32; } [data-theme="dark"] .rf-f1 { --m: #f0b48f; --mb: #452a1b; } [data-theme="dark"] .rf-f2 { --m: #9cc6f0; --mb: #1d3044; } [data-theme="dark"] .rf-f3 { --m: #cdb6f2; --mb: #33284a; }
			.rf-root .rf-fig { background: var(--mb); border-color: transparent; } .rf-fig span, .rf-fig b { color: var(--m); } .rf-fig:hover { border-color: var(--m) !important; } .rf-rep:hover { background: var(--mb); } .rf-fig span { font-size: 13px; } .rf-fig b { font-size: 20px; font-weight: 600; } .rf-fig small { color: var(--text-muted); font-size: 12px; }
			.rf-shead { padding: 7px 10px; margin-bottom: 4px; font-weight: 600; font-size: 14px; background: var(--mb); color: var(--m); border-radius: 7px; align-self: stretch; }
			.rf-sreports { margin-top: 12px; display: flex; flex-direction: column; align-items: flex-start; }
			.rf-root .rf-link { background: none; border: 0; padding: 4px 10px; font-size: 13px; color: var(--text-color); text-decoration: underline; text-underline-offset: 3px; text-decoration-color: var(--border-color); }
			.rf-root .rf-link:hover { text-decoration-color: currentColor; }
			.rf-see .rf-link { padding: 2px 0 2px 12px; }
			.rf-rep { display: flex; flex-direction: column; width: 100%; background: none; border: 0; border-radius: 7px; padding: 7px 10px; font-size: 13.5px; } .rf-rep b { font-weight: 600; color: var(--m); } .rf-rep span { color: var(--text-muted); font-size: 12.5px; }
			.rf-ok { padding: 8px 10px; font-size: 12.5px; color: var(--rf-green); }
			.rf-clear { padding: 14px; border-radius: 10px; background: var(--card-bg); border: 1px solid var(--border-color); }
			.rf-split { display: grid; grid-template-columns: 300px minmax(0, 1fr); gap: 16px; align-items: start; }
			.rf-side { position: sticky; top: 110px; }
			.rf-list { min-width: 0; scroll-margin-top: 110px; }
			.rf-lhead h3 { margin: 4px 0 4px; font-size: 17px; color: var(--m); } .rf-lhead h3 .rf-count-pill { font-size: 13px; margin-left: 6px; }
			.rf-lt { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: baseline; gap: 2px 16px; }
			.rf-hint { margin-top: 6px; color: var(--rf-amber); font-weight: 600; }
			.rf-means { max-width: 100ch; }
			.rf-do { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 4px 16px; margin-top: 8px; padding: 7px 12px; border-radius: 8px; background: var(--rf-blue-bg); }
			.rf-do > span:first-child { flex: 1 1 300px; } .rf-team { color: var(--rf-blue); font-size: 12.5px; font-weight: 600; }
			.rf-tools { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; margin: 12px 0; }
			.rf-tools .rf-q { width: 230px; } .rf-tools .rf-who { width: 210px; }
			.rf-scroll { overflow: auto; max-height: 68vh; border: 1px solid var(--border-color); border-radius: 10px; background: var(--card-bg); }
			.rf-scroll table { margin: 0; font-size: 13px; } .rf-scroll th, .rf-scroll td { padding: 7px 8px !important; }
			.rf-scroll th { position: sticky; top: 0; background: var(--mb); color: var(--m); font-weight: 600; border-top: 0; z-index: 1; vertical-align: bottom; }
			.rf-scroll td { max-width: 320px; min-width: 70px; vertical-align: top; overflow-wrap: anywhere; } .rf-scroll td a { white-space: nowrap; font-weight: 600; }
			.rf-scroll td.rf-wide { min-width: 230px; }
			.rf-scroll .rf-r { text-align: right; font-variant-numeric: tabular-nums; } .rf-scroll td.rf-r { white-space: nowrap; }
			.rf-band td { background: color-mix(in srgb, var(--mb) 45%, var(--card-bg)); }
			.rf-scroll tbody tr:hover td { background: var(--mb); } .rf-scroll td a { color: var(--m); }
			.rf-pill { display: inline-block; border-radius: 6px; padding: 1px 7px; font-weight: 600; font-size: 12px; white-space: nowrap; }
			.rf-p-red { background: var(--rf-red-bg); color: var(--rf-red); } .rf-p-amber { background: var(--rf-amber-bg); color: var(--rf-amber); } .rf-p-green { background: var(--rf-green-bg); color: var(--rf-green); }
			.rf-p-blue { background: var(--rf-blue-bg); color: var(--rf-blue); } .rf-p-grey { background: var(--rf-grey-bg); color: var(--text-color); } .rf-p-mod { background: var(--mb); color: var(--m); }
			.rf-amt { font-weight: 600; }
			.rf-total td { background: var(--mb); font-weight: 600; }
			.rf-late { color: var(--rf-red); }
			.rf-more { margin-top: 10px; }
			@media (max-width: 991px) { .rf-split { grid-template-columns: minmax(0, 1fr); } .rf-side { position: static; } }
			@media (max-width: 600px) { .rf-tools .rf-q, .rf-tools .rf-who { width: 100%; } }
		</style>`).appendTo(document.head);
	}
}
