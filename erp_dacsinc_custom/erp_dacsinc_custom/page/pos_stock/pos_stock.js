// POS Stock (pos_stock.py, docs/pos-stock-transit.md): everything about POS store stock, for the stores and HO.
//   1. What do you want to do? — ask HO for stock (a Material Request), send to another store, send to HO.
//   2. One list: Your turn / Waiting for others / Finished. Each entry says who → who, the step it is at, what
//      happens next, and has the buttons for it.
// The dialogs and actions are public/js/pos_transit.js and pos_requests_board.js, shared with the workspace board and
// the forms. The Page has no roles: pos_stock.get_page decides what a user sees; every action is checked again.
// Every link opens in a new tab.
frappe.pages['pos-stock'].on_page_load = function (wrapper) {
	wrapper.pos_stock = new PosStock(frappe.ui.make_app_page({ parent: wrapper, title: __('POS Stock'), single_column: true }));
	wrapper.on_page_show = () => wrapper.pos_stock.show(frappe.utils.get_query_params().name);
};

const PST_E = (v) => frappe.utils.escape_html(v == null ? '' : String(v));
const PST_N = (v) => format_number(flt(v), null, flt(v) % 1 ? 2 : 0);

class PosStock {
	constructor(page) {
		this.page = page;
		this.state = { view: null, kind: '', store: '', search: '', limit: 30 };
		this.seq = 0;
		this.open_rows = new Set();
		page.set_secondary_action(__('Refresh'), () => this.load(), 'refresh');
		this.$root = $(`<div class="pst">
			<div class="pst-create"></div>
			<div class="pst-bar"><input type="search" class="form-control pst-q" placeholder="${__('Search number, item, barcode, store, person…')}"><select class="form-control pst-store"></select></div>
			<div class="pst-views"></div><div class="pst-kinds"></div><div class="pst-list"></div></div>`).appendTo(page.main);
		this.css();
		this.bind();
	}

	// name: the document of a mail / notification link
	show(name) {
		if (name && name !== this.linked) {
			this.linked = name;
			this.state.search = name;
			this.$root.find('.pst-q').val(name);
		}
		this.load();
	}

	load() {
		const seq = ++this.seq;
		return frappe.call({ method: 'erp_dacsinc_custom.pos_stock.get_page', args: this.state }).then((r) => {
			if (seq !== this.seq || !r.message) return;
			this.data = r.message;
			this.state.view = this.data.view;
			this.render();
		});
	}

	// ---------------------------------------------------------------- draw
	render() {
		const d = this.data, $r = this.$root;
		if (!d.allowed) {
			$r.html(`<div class="pst-empty">${__('This page is for POS stores and the approvers chosen in Admin Settings › POS.')}</div>`);
			return;
		}
		$r.find('.pst-create').html(this.create_html());
		const $s = $r.find('.pst-store');
		if ($s.children().length !== d.stores.length + 1) {
			$s.html(`<option value="">${__('All stores')}</option>${d.stores.map((s) => `<option value="${PST_E(s.value)}">${PST_E(s.label)}</option>`).join('')}`).val(this.state.store);
		}
		$s.toggle(d.stores.length > 1);
		const views = [['mine', __('Your turn'), __('You do the next step')], ['others', __('Waiting for others'), __('Someone else does the next step')],
			['done', __('Finished'), this.state.search ? __('Any time') : __('Last {0} days', [d.done_days])]];
		$r.find('.pst-views').html(views.map(([k, l, h]) => `<button data-view="${k}" class="${k === d.view ? 'active' : ''} ${k === 'mine' && d.views.mine ? 'hot' : ''}">
			<span>${d.views[k]}</span><div><b>${l}</b><small>${h}</small></div></button>`).join(''));
		const kinds = [['', __('All')], ['request', __('Asked from HO')], ['store', __('Store to store')], ['ho', __('Sent to HO')]];
		const all = Object.values(d.kinds).reduce((a, n) => a + n, 0);
		$r.find('.pst-kinds').html(`<span>${__('Show')}:</span>` + kinds.map(([k, l]) => `<button data-kind="${k}" class="${(d.kind || '') === k ? 'active' : ''}">${l} (${k ? d.kinds[k] : all})</button>`).join(''));
		$r.find('.pst-list').html(d.rows.length ? d.rows.map((r) => this.row(r)).join('') + (d.more ? `<button class="btn btn-default pst-more">${__('Show {0} more', [d.more])}</button>` : '')
			: `<div class="pst-empty">${this.state.search ? __('Nothing found for “{0}”.', [PST_E(this.state.search)])
				: { mine: __('Nothing needs you now. 👍'), others: __('Nothing is waiting for others.'), done: __('Nothing finished yet.') }[d.view]}</div>`);
	}

	create_html() {
		const d = this.data, s = d.send, cards = [];
		if (d.request) cards.push(['request', '📥', __('Ask HO for stock'), __('Makes a Material Request. HO approves it and sends the stock.')]);
		if (s && s.from.some((f) => f.value !== s.ho)) cards.push(['to_store', '🔁', __('Send to another store'), __('The other store checks it and accepts it.')]);
		else if (s) cards.push(['to_store', '🚚', __('Send stock to a store'), __('From HO. The store checks it and accepts it.')]);
		if (s && s.from.some((f) => f.value !== s.ho)) cards.push(['to_ho', '📤', __('Send stock to HO'), __('To HO (Offline) or Online. HO checks it and accepts it.')]);
		return !cards.length ? '' : `<h4>${__('What do you want to do?')}</h4><div>${cards.map(([k, i, t, h]) =>
			`<button data-create="${k}"><i>${i}</i><div><b>${t}</b><small>${h}</small></div></button>`).join('')}</div>`;
	}

	link(doctype, name) {
		return `<a href="${frappe.utils.get_form_link(doctype, name)}" target="_blank">${PST_E(name)} ↗</a>`;
	}

	row(r) {
		const pcs = r.items.reduce((a, i) => a + flt(i.qty), 0), open = this.open_rows.has(r.name);
		const steps = r.steps.map((s, n) => `<li class="${n < r.step ? 'ok' : n === r.step ? 'now' : ''}"><em>${n < r.step ? '✓' : n + 1}</em>${s}</li>`).join('');
		const one = (r.moving || []).length === 1 ? r.moving[0] : null;
		const acts = this.buttons(r.actions, r.name) + (one ? this.buttons(one.actions, one.name) : '');
		const more = r.items.length > 3 && !open;
		const part = (i) => [[i.got, __('received')], [i.back, __('taken back')], [i.off, __('written off')]].filter(([q]) => flt(q) > 0).map(([q, l]) => `${PST_N(q)} ${l}`).join(', ');
		return `<div class="pst-row tone-${r.tone}" data-name="${PST_E(r.name)}">
			<div class="pst-main">
				<div class="pst-title">${PST_E(r.title)} <span>${PST_N(pcs)} ${__('pcs')}</span></div>
				<div class="pst-now">${PST_E((one || r).now)}${r.late || (one && one.late) ? ` <mark>${__('waiting {0} days', [(one || r).days])}</mark>` : ''}</div>
				${r.reason || (one && one.reason) ? `<div class="pst-reason">${__('Reason')}: ${PST_E(r.reason || one.reason)}</div>` : ''}
				<ol class="pst-steps">${steps}</ol>
				<ul class="pst-items">${r.items.slice(0, open ? undefined : 3).map((i) => `<li>${PST_E(i.item_code)} <b>× ${PST_N(i.qty)}</b>${part(i) && !(r.done && flt(i.got) === flt(i.qty)) ? ` <span>(${part(i)})</span>` : ''}</li>`).join('')}
					${more ? `<li><a class="pst-all">${__('+ {0} more items', [r.items.length - 3])}</a></li>` : ''}</ul>
				${r.note ? `<div class="pst-meta">${__('Note')}: ${PST_E(r.note)}</div>` : ''}
				${r.own ? `<div class="pst-meta">${__('You sent this, so someone else checks it.')}</div>` : ''}
				<div class="pst-meta">${this.link(r.doctype, r.name)} · ${PST_E(r.by)}, ${frappe.datetime.str_to_user(r.on).slice(0, 16)}
					${r.need_by ? ` · ${__('needed by {0}', [frappe.datetime.str_to_user(r.need_by)])}` : ''}
					${(r.moving || []).map((m) => ` · ${__('sent with')} ${this.link('Stock Entry', m.name)}`).join('')}
					${r.links.map(([dt, n]) => ` · ${__(dt)} ${this.link(dt, n)}`).join('')}
					${(r.history || []).map((h) => ` · ${{ approve: __('received by'), take_back: __('taken back by'), write_off: __('written off by') }[h.kind]} ${PST_E(h.by)} ${this.link('Stock Entry', h.name)}`).join('')}</div>
				${!one ? (r.moving || []).map((m) => `<div class="pst-sub"><span>${this.link('Stock Entry', m.name)} ${PST_E(m.now)}</span><div>${this.buttons(m.actions, m.name)}</div></div>`).join('') : ''}
			</div>
			${acts ? `<div class="pst-acts">${acts}</div>` : ''}</div>`;
	}

	// the first is the next step; the rest are smaller, so it is clear what to press
	buttons(actions, name) {
		const quiet = ['cancel', 'change_send_to', 'purchase', 'edit', 'delete_draft'];
		return actions.map(([a, label, target], n) => `<button class="btn btn-sm ${a === 'reject' ? 'btn-outline-danger pst-no' : n === 0 && !quiet.includes(a) ? 'btn-primary' : 'btn-default'}"
			data-act="${a}" data-for="${PST_E(target || name)}">${label}</button>`).join('');
	}

	// ---------------------------------------------------------------- do
	act(action, name) {
		const T = erp_pos_transit, R = erp_pos_requests, done = () => this.load();
		const find = (rows) => rows.reduce((hit, r) => hit || (r.name === name ? r : find(r.moving || [])), null);
		const own = { send: R.send, review: R.review, dispatch: R.dispatch, purchase: R.purchase, edit: (n) => T.open_form('Material Request', n),
			open_old: (n) => T.open_form('Stock Entry', n), move_draft: T.move_draft, delete_draft: T.delete_draft };
		return own[action] ? own[action](name, done) : T.run(action, find(this.data.rows).raw, done);
	}

	create(what) {
		const show = (kind) => { Object.assign(this.state, { view: null, kind, search: '', limit: 30 }); this.$root.find('.pst-q').val(''); this.load(); };
		if (what === 'request') return erp_pos_transit.request(this.data.request, () => show('request'));
		return erp_pos_transit.send(this.data.send, () => { show(what === 'to_ho' ? 'ho' : 'store'); }, what);
	}

	bind() {
		const $r = this.$root, set = (o) => { Object.assign(this.state, { limit: 30 }, o); this.load(); };
		$r.on('click', '[data-create]', (e) => this.create(e.currentTarget.dataset.create));
		$r.on('click', '[data-view]', (e) => set({ view: e.currentTarget.dataset.view }));
		$r.on('click', '[data-kind]', (e) => set({ kind: e.currentTarget.dataset.kind }));
		$r.on('change', '.pst-store', (e) => set({ store: e.target.value }));
		$r.on('input', '.pst-q', frappe.utils.debounce((e) => set({ search: e.target.value.trim(), ...(e.target.value.trim() ? {} : { view: null }) }), 400));
		$r.on('click', '.pst-more', () => set({ limit: this.state.limit + 50 }));
		$r.on('click', '.pst-all', (e) => { this.open_rows.add($(e.currentTarget).closest('.pst-row').attr('data-name')); this.render(); });
		$r.on('click', '[data-act]', (e) => this.act(e.currentTarget.dataset.act, e.currentTarget.dataset.for));
		// another user's step shows up without a reload
		frappe.realtime.on('list_update', (m) => {
			if (!m || !['Stock Entry', 'Material Request'].includes(m.doctype) || !$r.is(':visible')) return;
			clearTimeout(this.timer);
			this.timer = setTimeout(() => this.load(), 1500);
		});
	}

	css() {
		$('<style>').text(`
			.pst { padding:4px 0 50px; font-size:13.5px; }
			.pst h4 { font-size:15px; margin:4px 0 10px; }
			.pst-create { margin-bottom:22px; } .pst-create > div { display:grid; grid-template-columns:repeat(auto-fit, minmax(240px,1fr)); gap:12px; }
			.pst-create button { display:flex; gap:14px; align-items:center; text-align:left; padding:16px; border:1px solid var(--border-color); border-radius:12px; background:var(--card-bg); color:inherit; }
			.pst-create button:hover { border-color:var(--primary); box-shadow:var(--shadow-sm); }
			.pst-create i { font-style:normal; font-size:26px; line-height:1; } .pst-create b { font-size:15px; }
			.pst small { display:block; color:var(--text-muted); font-size:12px; margin-top:2px; }
			.pst-bar { display:flex; gap:10px; margin-bottom:12px; } .pst-bar .pst-q { flex:1; height:36px; } .pst-bar .pst-store { width:240px; height:36px; }
			.pst-views { display:grid; grid-template-columns:repeat(3, minmax(0,1fr)); gap:0; border:1px solid var(--border-color); border-radius:12px; overflow:hidden; margin-bottom:12px; }
			.pst-views button { display:flex; gap:12px; align-items:center; text-align:left; padding:12px 16px; border:0; border-right:1px solid var(--border-color); background:var(--card-bg); color:inherit; }
			.pst-views button:last-child { border-right:0; } .pst-views span { font-size:24px; font-weight:700; min-width:28px; color:var(--text-muted); }
			.pst-views b { font-size:14.5px; } .pst-views .active { background:var(--subtle-fg); box-shadow:inset 0 -3px 0 var(--primary); } .pst-views .hot span { color:#c2410c; }
			.pst-kinds { display:flex; flex-wrap:wrap; gap:6px; align-items:center; margin-bottom:14px; color:var(--text-muted); }
			.pst-kinds button { border:1px solid var(--border-color); border-radius:20px; padding:4px 12px; background:var(--card-bg); color:inherit; font-size:12.5px; }
			.pst-kinds .active { background:var(--primary); border-color:var(--primary); color:var(--neutral, #fff); }
			.pst-row { display:flex; gap:16px; justify-content:space-between; padding:14px 16px; border:1px solid var(--border-color); border-left:5px solid var(--t); border-radius:12px; background:var(--card-bg); margin-bottom:10px; }
			.tone-orange { --t:#ea8a0b; } .tone-blue { --t:#2563eb; } .tone-red { --t:#dc2626; } .tone-green { --t:#16a34a; } .tone-grey { --t:#9ca3af; }
			.pst-main { flex:1; min-width:0; } .pst-title { font-size:15px; font-weight:600; } .pst-title span { color:var(--text-muted); font-weight:400; font-size:13px; margin-left:6px; }
			.pst-now { color:var(--t); font-weight:600; margin-top:3px; } .pst-now mark { background:#fff7ed; color:#c2410c; border:1px solid #fed7aa; border-radius:6px; padding:0 6px; font-size:11.5px; margin-left:4px; }
			.pst-reason { color:#b91c1c; margin-top:3px; }
			.pst-steps { list-style:none; display:flex; flex-wrap:wrap; gap:4px 18px; padding:0; margin:10px 0; font-size:12.5px; color:var(--text-muted); }
			.pst-steps li { display:flex; gap:6px; align-items:center; } .pst-steps em { font-style:normal; width:20px; height:20px; border-radius:50%; border:1px solid var(--border-color); display:inline-flex; align-items:center; justify-content:center; font-size:11px; }
			.pst-steps .ok { color:var(--text-color); } .pst-steps .ok em { background:#16a34a; border-color:#16a34a; color:#fff; }
			.pst-steps .now { color:var(--text-color); font-weight:700; } .pst-steps .now em { background:var(--t); border-color:var(--t); color:#fff; }
			.pst-items { list-style:none; padding:0; margin:0 0 8px; } .pst-items li { display:inline-block; margin:0 6px 4px 0; padding:2px 9px; border-radius:6px; background:var(--subtle-fg); font-size:12.5px; } .pst-items span { color:var(--text-muted); }
			.pst-meta { color:var(--text-muted); font-size:12px; margin-top:3px; } .pst-meta a, .pst-sub a { font-weight:600; text-decoration:underline; }
			.pst-sub { display:flex; flex-wrap:wrap; gap:8px; justify-content:space-between; align-items:center; margin-top:8px; padding-top:8px; border-top:1px dashed var(--border-color); font-size:12.5px; } .pst-sub .btn { margin-left:4px; }
			.pst-acts { display:flex; flex-direction:column; gap:7px; min-width:165px; } .pst-no { color:#b91c1c; border:1px solid #fca5a5; background:var(--card-bg); }
			.pst-empty { text-align:center; color:var(--text-muted); padding:36px 12px; border:1px dashed var(--border-color); border-radius:12px; }
			@media (max-width:700px) { .pst-row { flex-direction:column; } .pst-acts { flex-direction:row; flex-wrap:wrap; } .pst-views { grid-template-columns:1fr; } .pst-views button { border-right:0; border-bottom:1px solid var(--border-color); } .pst-bar { flex-direction:column; } .pst-bar .pst-store { width:100%; } }
		`).appendTo('head');
	}
}
