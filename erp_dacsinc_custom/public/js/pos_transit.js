// Send stock: POS store stock through the Transit warehouse — store → HO, store → store, HO → store (pos_transit.py,
// docs/pos-stock-transit.md). The dialogs and actions, used by the POS Stock Requests & Transfers page, the POS Requests Board (pos_requests_board.js) and the
// Stock Entry form (pos_stock.js), so all behave alike. What a user may do comes from the server (row.can); it checks again.
(function () {
	if (window.erp_pos_transit) return;
	const M = "erp_dacsinc_custom.pos_transit.";
	const esc = (v) => frappe.utils.escape_html(v == null ? "" : String(v));
	const num = (v) => format_number(flt(v), null, flt(v) % 1 ? 2 : 0);
	const STATUS = {
		"In Transit": ["orange", __("In Transit")], "Short": ["yellow", __("Short — part is still in Transit")],
		"Rejected": ["red", __("Rejected — the sender takes it back")], "Received": ["green", __("Received")],
		"Taken Back": ["blue", __("Taken back")], "Settled": ["gray", __("Settled")],
	};
	const LOG = { approve: __("Received by"), take_back: __("Taken back by"), write_off: __("Written off by") };

	const call = (method, args, msg) => frappe.call({ method: M + method, args, freeze: true, freeze_message: msg }).then((r) => r.message);
	const toast = (message, indicator) => frappe.show_alert({ message, indicator: indicator || "green" }, 7);
	// every action asks first: a clear title, what happens to the stock, and a button that says what it does
	function ask(title, message, button, yes, danger) {
		const dlg = new frappe.ui.Dialog({ title, fields: [{ fieldtype: "HTML", options: `<div style="font-size:14px;line-height:1.7">${message}</div>` }],
			primary_action_label: button, primary_action() { dlg.hide(); yes(); }, secondary_action_label: __("No, go back"), secondary_action() { dlg.hide(); } });
		if (danger) dlg.get_primary_btn().removeClass("btn-primary").addClass("btn-danger");
		dlg.show();
	}
	const list = (rows, f) => `<ul style="margin:6px 0 8px;padding-left:20px">${rows.slice(0, 8).map((i) => `<li>${esc(i.item_code)} × <b>${num(i[f])}</b></li>`).join("")}${
		rows.length > 8 ? `<li>${__("and {0} more", [rows.length - 8])}</li>` : ""}</ul>`;
	// documents always open in a new tab, so the list stays where it is
	const open_form = (doctype, name) => window.open(frappe.utils.get_form_link(doctype, name), "_blank");
	const total = (rows, f) => rows.reduce((a, r) => a + flt(r[f]), 0);

	const CSS = `<style>
		.ptr { font-size:13px; } .ptr-sub, .ptr-meta { color:var(--text-muted); font-size:12px; }
		.ptr-scroll { overflow-x:auto; border:1px solid var(--border-color); border-radius:8px; }
		.ptr table { width:100%; border-collapse:collapse; font-size:12.5px; }
		.ptr th { text-align:left; color:var(--text-muted); font-weight:600; padding:6px 12px; background:var(--subtle-fg); white-space:nowrap; }
		.ptr td { padding:6px 12px; border-top:1px solid var(--border-color); } .ptr .r { text-align:right; }
		.ptr-empty { text-align:center; color:var(--text-muted); padding:28px 12px; border:1px dashed var(--border-color); border-radius:10px; }
	</style>`;

	// ---------------------------------------------------------------- picking items, shared by Send stock and Ask HO
	const PICK = (source) => [
		{ fieldtype: "Section Break", label: __("Which items?") },
		{ fieldtype: "Data", fieldname: "barcode", label: __("Scan barcode"), description: __("Each scan adds 1") },
		{ fieldtype: "Column Break" },
		{ fieldtype: "Link", options: "Item", fieldname: "item", label: __("Or pick an item"), only_select: 1, get_query: source },
		{ fieldtype: "Section Break" },
		{ fieldtype: "HTML", fieldname: "lines" },
	];

	// o: ready() → message when something must be chosen first; fetch({item_code | barcode}) → the item;
	// cols: [[heading, (line) => html]]; max(line) → most that can be entered (null = no limit); none(line) → why it can't be added
	function item_lines(dlg, o) {
		const lines = [], $w = dlg.fields_dict.lines.$wrapper;
		const draw = () => $w.html(CSS + (!lines.length ? `<div class="ptr"><div class="ptr-empty">${__("No items yet. Scan a barcode or pick an item above.")}</div></div>`
			: `<div class="ptr"><div class="ptr-scroll"><table><thead><tr><th>${__("Item")}</th>${o.cols.map(([l]) => `<th class="r">${l}</th>`).join("")}<th class="r" style="width:130px">${__("Quantity")}</th><th></th></tr></thead>
				<tbody>${lines.map((l, n) => `<tr><td><b>${esc(l.item_code)}</b>${l.item_name && l.item_name !== l.item_code ? `<div class="ptr-sub">${esc(l.item_name)}</div>` : ""}</td>
					${o.cols.map(([, f]) => `<td class="r">${f(l)}</td>`).join("")}
					<td><input type="number" min="0" step="any" class="form-control input-sm r" data-n="${n}" value="${flt(l.qty)}"></td>
					<td><button class="btn btn-xs btn-default" data-del="${n}" title="${__("Remove")}">✕</button></td></tr>`).join("")}
					<tr><td><b>${__("Total")}</b></td>${o.cols.map(() => "<td></td>").join("")}<td class="r"><b class="ptr-sum">${num(total(lines, "qty"))}</b></td><td></td></tr></tbody></table></div></div>`));
		const add = (what) => {
			const wait = o.ready();
			if (wait) return Promise.resolve(frappe.msgprint(wait));
			return o.fetch(what).then((r) => {
				const i = r.message, had = lines.find((l) => l.item_code === i.item_code), max = o.max(i);
				if (o.none && o.none(i)) return frappe.msgprint(o.none(i));
				if (had && max != null && flt(had.qty) + 1 > max) return frappe.msgprint(__("{0}: only {1} can be sent.", [i.item_code.bold(), num(max)]));
				had ? (had.qty = flt(had.qty) + 1) : lines.push({ ...i, qty: 1 });
				draw();
			});
		};
		$w.on("input", "input[data-n]", (e) => { lines[e.target.dataset.n].qty = flt(e.target.value); $w.find(".ptr-sum").text(num(total(lines, "qty"))); });
		$w.on("click", "[data-del]", (e) => { lines.splice(e.currentTarget.dataset.del, 1); draw(); });
		dlg.fields_dict.item.df.change = () => { const v = dlg.get_value("item"); if (v) { dlg.set_value("item", ""); add({ item_code: v }); } };
		dlg.fields_dict.barcode.$input.on("keydown", (e) => {
			if (e.key !== "Enter") return;
			e.preventDefault(); e.stopPropagation();
			const barcode = e.target.value.trim();
			e.target.value = "";
			if (barcode) add({ barcode }).then(() => e.target.focus());
		});
		draw();
		return {
			lines, clear() { lines.length = 0; draw(); },
			ok() {  // the lines when they can be used, else says what is wrong
				if (!lines.length) return void frappe.msgprint(__("Scan or pick at least one item."));
				const bad = lines.find((l) => !(flt(l.qty) > 0) || (o.max(l) != null && flt(l.qty) > flt(o.max(l))));
				if (!bad) return lines;
				frappe.msgprint(o.max(bad) != null ? __("{0}: enter a quantity from 1 to {1}.", [bad.item_code.bold(), num(o.max(bad))]) : __("{0}: enter a quantity.", [bad.item_code.bold()]));
			},
		};
	}
	const close_asks = (dlg, items) => (items().lines.length ? ask(__("Close without saving?"), __("The items you added are lost."), __("Yes, close"), () => dlg.hide(), true) : dlg.hide());

	// ---------------------------------------------------------------- Send stock
	// d: pos_transit.send_options; d.only: "to_ho" / "to_store" offers only those places
	function send(d, done) {
		const from = d.only === "to_ho" ? d.from.filter((s) => s.value !== d.ho) : d.from;
		const one = from.length === 1;
		let items = null, last = null;
		const label = (w) => ((from.concat(d.to_store).find((s) => s.value === w)) || { label: w }).label;
		// where it can go from there: HO (Offline) / Online unless it comes from HO, and the other stores
		const places = (w) => [].concat(d.only === "to_store" || w === d.ho ? [] : d.to_ho.map((v) => ({ value: v, label: v })),
			d.only === "to_ho" ? [] : d.to_store.filter((s) => s.value !== w));
		const from_changed = () => {
			const now = dlg.get_value("store");
			if (!items || now === last) return;
			last = now;
			items.clear();
			const had = dlg.get_value("send_to"), list = places(now);
			dlg.set_df_property("send_to", "options", [""].concat(list));
			dlg.set_value("send_to", list.some((x) => x.value === had) ? had : "");
		};
		const dlg = new frappe.ui.Dialog({
			title: d.only === "to_ho" ? __("Send to HO (Stock Entry)") : d.only === "to_store" ? __("Send to a Store (Stock Entry)") : __("Send stock"),
			size: "large", static: true, // a scanned list isn't lost by a click outside
			fields: [
				{ fieldtype: "Select", fieldname: "store", label: __("From"), reqd: 1, read_only: one ? 1 : 0, options: from, default: one ? from[0].value : "", change: from_changed },
				{ fieldtype: "Column Break" },
				{ fieldtype: "Select", fieldname: "send_to", label: __("To"), reqd: 1, options: [""], description: __("They check it when it arrives and accept it") },
				...PICK(() => ({ query: M + "item_query", filters: { warehouse: dlg.get_value("store") } })),
				{ fieldtype: "Data", fieldname: "remarks", label: __("Note (optional)") },
			],
			secondary_action_label: __("Close"), // static dialogs have no ✕
			secondary_action: () => close_asks(dlg, () => items),
			primary_action_label: __("Send"),
			primary_action(v) {
				const lines = items.ok();
				if (!lines) return;
				ask(__("Send {0} pcs?", [num(total(lines, "qty"))]), `<b>${esc(label(v.store))} → ${esc(label(v.send_to))}</b>${list(lines, "qty")}`
					+ __("The stock leaves {0} now and waits in Transit until it is received.", [esc(label(v.store))]), __("Yes, send"), () =>
					call("send", { warehouse: v.store, send_to: v.send_to, remarks: v.remarks,
						items: lines.map((l) => ({ item_code: l.item_code, qty: l.qty })) }, __("Sending…")).then((r) => {
						dlg.hide();
						toast(__("{0} sent. It is in Transit to {1}.", [r.name, esc(label(v.send_to))]));
						done(v.send_to);
					}));
			},
		});
		items = item_lines(dlg, {
			ready: () => (dlg.get_value("store") ? null : __("Choose where it goes from first.")),
			fetch: (what) => frappe.call({ method: M + "item_stock", args: { warehouse: dlg.get_value("store"), ...what } }),
			cols: [[__("Can send"), (l) => `${num(l.available)} ${esc(l.uom)}`]], max: (l) => l.available,
			none: (i) => (i.available > 0 ? null : __("{0}: there is no stock to send.", [i.item_code.bold()])),
		});
		dlg.show();
		from_changed();
	}

	// ---------------------------------------------------------------- Ask HO for stock (a Material Request)
	function request(d, done) {
		const S = "erp_dacsinc_custom.pos_stock.", one = d.stores.length === 1;
		let items = null, last = null;
		const label = (w) => (d.stores.find((s) => s.value === w) || { label: w }).label;
		const save = (v, sending) => {
			const lines = items.ok();
			if (!lines) return;
			const go = () => frappe.call({ method: S + "create_request", freeze: true, freeze_message: __("Saving…"),
				args: { store: v.store, need_by: v.need_by, send: sending ? 1 : 0, items: lines.map((l) => ({ item_code: l.item_code, qty: l.qty })) } }).then((r) => {
				if (!r.message) return;
				dlg.hide();
				toast(sending ? __("Request {0} sent to HO.", [r.message.name]) : __("Request {0} saved. Send it to HO when it is ready.", [r.message.name]));
				done(r.message);
			});
			sending ? ask(__("Ask HO for {0} pcs?", [num(total(lines, "qty"))]), `<b>${esc(d.source)} → ${esc(label(v.store))}</b>${list(lines, "qty")}`
				+ __("HO is asked to approve it, then sends the stock. No stock moves yet."), __("Yes, ask HO"), go) : go();
		};
		const dlg = new frappe.ui.Dialog({
			title: __("New Request to HO (Material Request)"), size: "large", static: true,
			fields: [
				{ fieldtype: "Select", fieldname: "store", label: __("For which store?"), reqd: 1, read_only: one ? 1 : 0, options: one ? d.stores : [""].concat(d.stores), default: one ? d.stores[0].value : "",
					change() { const now = dlg.get_value("store"); if (items && now !== last) { last = now; items.clear(); } } },
				{ fieldtype: "Column Break" },
				{ fieldtype: "Date", fieldname: "need_by", label: __("Needed by"), reqd: 1, default: frappe.datetime.add_days(frappe.datetime.get_today(), 2) },
				...PICK(() => ({ filters: { is_stock_item: 1, disabled: 0, has_variants: 0 } })),
			],
			secondary_action_label: __("Close"),
			secondary_action: () => close_asks(dlg, () => items),
			primary_action_label: __("Ask HO"),
			primary_action: (v) => save(v, true),
		});
		items = item_lines(dlg, {
			ready: () => (dlg.get_value("store") ? null : __("Choose the store first.")),
			fetch: (what) => frappe.call({ method: S + "request_item", args: { store: dlg.get_value("store"), ...what } }),
			// what HO has is not for store logins (pos_item_view.py)
			cols: (frappe.boot.pos_limited_item_view ? [] : [[__("HO has"), (l) => `<span style="color:${l.free > 0 ? "var(--green-600)" : "var(--red-600)"}">${num(l.free)}</span>`]])
				.concat([[__("Store has"), (l) => num(l.at_store)]]),
			max: () => null,
		});
		last = dlg.get_value("store");
		dlg.add_custom_action(__("Save as draft"), () => { const v = dlg.get_values(); v && save(v, false); });
		dlg.show();
	}

	// ---------------------------------------------------------------- approve / take back: how many of each
	function quantities(r, o) {
		const rows = r.items.filter((i) => i.left > 0);
		const dlg = new frappe.ui.Dialog({
			title: o.title, size: "large", fields: [{ fieldtype: "HTML", fieldname: "body" }],
			primary_action_label: o.button,
			primary_action() {
				const qtys = {};
				let bad = null;
				$b.find("input[data-row]").each((n, el) => {
					const i = rows.find((x) => x.row === el.dataset.row), q = flt(el.value);
					if (el.value === "" || q < 0 || q > i.left) bad = bad || i;
					qtys[i.row] = q;
				});
				if (bad) return frappe.msgprint(__("{0}: enter a quantity from 0 to {1}.", [bad.item_code.bold(), num(bad.left)]));
				if (!Object.values(qtys).some((q) => q > 0)) return frappe.msgprint(o.none);
				const run = () => call(o.method, { name: r.name, qtys }, __("Saving…")).then((res) => { dlg.hide(); o.done(res); });
				const now = rows.map((i) => ({ item_code: i.item_code, qty: qtys[i.row] })).filter((i) => i.qty > 0);
				const less = total(rows, "left") - total(now, "qty");
				ask(o.ask(num(total(now, "qty"))), `${list(now, "qty")}${o.effect}${less > 0.0001 ? `<div style="margin-top:8px;color:#b45309"><b>${o.less(num(less))}</b></div>` : ""}`, o.yes, run);
			},
		});
		const $b = dlg.fields_dict.body.$wrapper;
		$b.html(`${CSS}<div class="ptr"><div class="ptr-meta" style="margin-bottom:8px">${esc(r.store)} → ${esc(r.to)} · ${__("sent by {0}", [esc(r.by)])}${r.remarks ? ` · ${esc(r.remarks)}` : ""}</div>
			<div class="ptr-scroll"><table><thead><tr><th>${__("Item")}</th><th class="r">${__("In Transit")}</th>
			<th class="r" style="width:140px">${o.column}</th></tr></thead><tbody>${rows.map((i) => `<tr><td><b>${esc(i.item_code)}</b></td><td class="r">${num(i.left)} ${esc(i.uom)}</td>
				<td><input type="number" min="0" max="${i.left}" step="any" class="form-control input-sm r" data-row="${esc(i.row)}" value="${i.left}"></td></tr>`).join("")}</tbody></table></div>
			<div class="ptr-sub" style="margin-top:8px">${o.hint}</div></div>`);
		dlg.show();
	}

	function reason(title, label, button, run) {
		frappe.prompt({ fieldtype: "Small Text", fieldname: "reason", label, reqd: 1 }, (v) => run(v.reason), title, button);
	}

	// ---------------------------------------------------------------- the actions of one transfer (r = its row; done = reload)
	const ACTS = {
		approve: (r, done) => quantities(r, { title: __("Check what arrived — {0}", [r.name]), button: r.to_store ? __("Accept") : __("Approve"), method: "approve", column: __("Arrived qty"),
			hint: __("Lower a quantity if less arrived. It goes into {0} now.", [esc(r.supply)]),
			none: __("Nothing arrived? Close this and press Reject."),
			ask: (n) => __("Receive {0} pcs?", [n]), effect: __("They go into {0} now.", [esc(r.supply)]), yes: r.to_store ? __("Yes, accept") : __("Yes, approve"),
			less: (n) => __("{0} pcs did not arrive. They stay in Transit as Short until you receive them, or the sender finds them and takes them back.", [n]),
			done: (res) => { toast(res.status === "Short" ? __("Received. The missing pieces are under Short / Rejected.") : __("Received."), res.status === "Short" ? "orange" : "green"); done(); } }),
		take_back: (r, done) => quantities(r, { title: __("Take back — {0}", [r.name]), button: __("Take back"), method: "take_back", column: __("Qty back"),
			hint: __("Count the pieces that are really in {0}. They go back into its stock now.", [esc(r.store)]), none: __("Enter how many are back."),
			ask: (n) => __("Take back {0} pcs?", [n]), effect: __("They go back into {0} now.", [esc(r.store)]), yes: __("Yes, take back"),
			less: (n) => __("{0} pcs stay in Transit as Short.", [n]), done: () => { toast(__("Taken back into {0}.", [esc(r.store)])); done(); } }),
		reject: (r, done) => reason(__("Reject {0}", [r.name]), __("Why? The sender sees this."), __("Next"), (v) => ask(__("Reject {0}?", [r.name]),
			`<b>${esc(r.store)} → ${esc(r.to)}</b><br>${__("Reason")}: ${esc(v)}<br>${list(r.items.filter((i) => i.left > 0), "left")}${__("No stock moves now. The pieces stay in Transit, and {0} must press Take back to get them into its stock again.", [`<b>${esc(r.store)}</b>`])}`, __("Yes, reject"), () =>
			call("reject", { name: r.name, reason: v }, __("Saving…")).then(() => { toast(__("Rejected. The sender takes it back."), "orange"); done(); }), true)),
		cancel: (r, done) => ask(__("Cancel {0}?", [r.name]), `<b>${esc(r.store)} → ${esc(r.to)}</b>${list(r.items, "sent")}${__("The stock goes back into {0} now.", [esc(r.store)])}`, __("Yes, cancel it"), () =>
			call("cancel_send", { name: r.name }, __("Cancelling…")).then(() => { toast(__("Cancelled. The stock is back in {0}.", [esc(r.store)])); done(); }), true),
	};

	ACTS.change_send_to = (r, done) => {
		const other = r.send_to === "Online" ? "HO (Offline)" : "Online";
		ask(__("Change to {0}?", [other]), __("{0} moves from {1} to {2}. The {2} approvers check it then.", [`<b>${esc(r.name)}</b>`, r.send_to, other]), __("Yes, change"), () =>
			call("change_send_to", { name: r.name, send_to: other }, __("Saving…")).then(() => { toast(__("Changed to {0}.", [other])); done(); }));
	};
	const LABELS = { approve: __("Check & approve"), reject: __("Reject"), take_back: __("Take back"),
		cancel: __("Cancel, sent by mistake") };
	// what this user may do now: [[action, label], …], the main one first
	const actions = (r) => ["approve", "take_back", "reject", "change_send_to", "cancel"].filter((a) => r.can[a])
		.map((a) => [a, a === "approve" ? (r.status === "Short" ? __("Receive the rest") : r.to_store ? __("Check & accept") : LABELS[a])
			: a === "change_send_to" ? (r.send_to === "Online" ? __("Change to HO (Offline)") : __("Change to Online")) : LABELS[a]]);

	window.erp_pos_transit = {
		ask, STATUS, LOG, actions,
		run: (action, r, done) => ACTS[action] && ACTS[action](r, done || (() => {})),
		// only: "to_ho" / "to_store" for one direction
		send(options, done, only) {
			if (options) return send({ ...options, only }, done || (() => {}));
			return call("get_send_options").then((o) => (o ? send({ ...o, only }, done || (() => {})) : frappe.msgprint(__("You can't send POS stock."))));
		},
		request(options, done) {
			if (options) return request(options, done || (() => {}));
			return frappe.call("erp_dacsinc_custom.pos_stock.request_options").then((r) => (r.message ? request(r.message, done || (() => {})) : frappe.msgprint(__("You can't ask for stock."))));
		},
		// HO's transfer(s) for a store's request: receive the open one, else open its form (a draft from before Transit)
		receive(name, done) {
			return call("get_transfer", { name }).then((r) => (r && r.can.approve ? ACTS.approve(r, done || (() => {})) : open_form("Stock Entry", name)));
		},
		open_form,
		// an old draft from before Transit: into Transit, or away
		delete_draft(name, done) {
			ask(__("Delete {0}?", [name]), __("The draft is deleted for good. No stock moves."), __("Yes, delete"), () =>
				frappe.call({ method: "frappe.client.delete", args: { doctype: "Stock Entry", name }, freeze: true }).then(() => { toast(__("{0} deleted.", [name])); done && done(); }), true);
		},
		move_draft(name, done) {
			ask(__("Move {0} to Transit?", [name]), __("Their stock leaves the sender now and waits in Transit. Pieces the sender no longer has are taken off and listed. Nobody gets a mail."), __("Yes, move"), () =>
				call("move_drafts", { name }, __("Moving…")).then((r) => {
					const row = (x, t) => `<li><b>${esc(x.name)}</b>: ${esc(t)}</li>`;
					frappe.msgprint({ title: __("Old drafts"), indicator: r.left.length ? "orange" : "green", message:
						`<p>${__("{0} moved to Transit.", [r.moved.length + r.less.length])}</p>`
						+ (r.less.length ? `<p><b>${__("Moved with less, the sender no longer had all of it")}</b></p><ul>${r.less.map((x) => row(x, x.less.join("; "))).join("")}</ul>` : "")
						+ (r.left.length ? `<p><b>${__("Still drafts: correct or delete them")}</b></p><ul>${r.left.map((x) => row(x, x.why)).join("")}</ul>` : "") });
					done && done();
				}));
		},
	};
})();
